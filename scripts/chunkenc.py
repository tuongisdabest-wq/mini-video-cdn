#!/usr/bin/env python3
"""Mã hóa cách B song song: chia phim thành nhiều đoạn, mỗi đoạn một runner, rồi ghép lại.

  chunkenc.py plan   <input> [--chunk-min 10] [--min-total-min 20] [--max-chunks 40] [--max-chunk-bytes 1.5e9]
        dò keyframe, chọn điểm chia; ghi work/chunks/plan.json; in n=<số đoạn> (n=1: phim ngắn, đừng chia)
  chunkenc.py split  <input>
        xẻ HÌNH thành đoạn c000.mp4... bằng stream copy tại keyframe sẵn có (nhanh);
        tiếng + phụ đề chữ làm MỘT lần cho cả phim ra side.mkv (không mã hóa tiếng riêng từng đoạn)
  chunkenc.py encode <i> [--cap-mbps 8] [--target 2]
        mã hóa đoạn i theo cách B (x264 8-bit, hoặc x265 10-bit khi VCODEC=h265; veryfast CRF21 + VBV, keyframe mỗi 2s) -> work/enc/e<i>.mp4
  chunkenc.py merge  [--target 2]
        nối các đoạn (copy) + side.mkv -> full.mkv, rồi dựng HLS bằng fastcut.py (copy, mảnh 2s) -> work/hls, work/meta.json

Lệnh cho GitHub Actions (kho tạm riêng: release 'enc-work', tên file <mã>.<run>-<lần>.<phần>):
  chunkenc.py stage-split <mã> <ver>      đẩy đoạn + side + plan + estimate + thumb + ids lên kho, xóa bản trên đĩa
  chunkenc.py flash-split <nguồn> <mã> <ver>   split + stage-split trong MỘT tiến trình: tiếng/phụ đề làm NỀN (mỗi tiếng một ffmpeg) trong lúc
        xẻ hình, kiểm đầu đoạn và đẩy đoạn lên kho bằng nhiều luồng (CHUNK_PUSH_WORKERS, mặc định 8). Đơn phim thì ghi thêm films/chunks
        vào GITHUB_OUTPUT để workflow bỏ job bplan.
  chunkenc.py work <mã> <ver> <i>         tải đoạn i, mã hóa, đẩy kết quả, xóa đoạn nguồn
  chunkenc.py matrix <ver>                gom mọi phim của lần chạy -> đầu ra chunks/films cho matrix
  chunkenc.py fetch-merge <mã> <ver>      tải đoạn đã mã hóa + side + estimate + thumb về work/
  chunkenc.py clean <ver>                 xóa mọi file của lần chạy khỏi kho

Mốc thời gian: mỗi đoạn được xẻ với mốc bắt đầu từ 0 (reset_timestamps), bộ nối concat cộng dồn đúng thời lượng
từng đoạn nên mốc liền mạch, KHÔNG có EXT-X-DISCONTINUITY. Số khung hình đầu ra của từng đoạn phải bằng đầu vào,
lệch là dừng. split kiểm khung đầu mỗi đoạn. Nguồn GOP hở (HEVC CRA...) làm decoder rơi khung ở đầu đoạn: đoạn đó được xẻ lại
có thêm phần cuối của đoạn trước làm "gối đầu" (từ một keyframe, plan.json ghi warm[i] = số gói gối đầu); encode giải mã cả phần gối đầu rồi cắt bỏ nó
bằng trim, và kiểm số khung ra = số gói - warm. Không xẻ được an toàn thì staged=false (đi đường một job).
Thư mục làm việc: biến WORK (mặc định work)."""
import argparse, json, math, os, re, shutil, subprocess, sys, threading, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hls

FLASH_SEG = float(os.environ.get("FLASH_SEG") or 2)   # độ dài mảnh HLS/khoảng keyframe (giây); mặc định 2, site.py ước tính số file theo cùng biến
WORK = Path(os.environ.get("WORK") or "work")
CH = WORK / "chunks"
ENC = WORK / "enc"


def sh(cmd, **kw):
    print("+", " ".join(map(str, cmd)), flush=True)
    return subprocess.run(cmd, **kw)


def _key_times(csv_text):
    out = []
    for row in csv_text.splitlines():
        p = row.split(",")
        if len(p) >= 3 and "K" in p[2]:
            t = p[0] if p[0] not in ("", "N/A") else p[1]
            try:
                out.append(float(t))
            except ValueError:
                pass
    return sorted(out)


def keyframes(src):
    """Mốc (giây) của mọi keyframe hình, tăng dần. Quét cả file: chỉ dùng khi dò cục bộ không được."""
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts_time,dts_time,flags",
                        "-of", "csv=p=0", str(src)], capture_output=True, text=True, check=True)
    return _key_times(r.stdout)


def keys_between(src, begin, end):
    """Mốc keyframe hình trong [begin, end] (mốc tuyệt đối). Chỉ đọc đoạn đó, không quét cả file."""
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-read_intervals",
                        f"{max(0.0, begin):.3f}%{end:.3f}", "-show_entries", "packet=pts_time,dts_time,flags",
                        "-of", "csv=p=0", str(src)], capture_output=True, text=True, check=True)
    return _key_times(r.stdout)


def first_key(src):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-read_intervals", "%+30", "-show_entries",
                        "packet=pts_time,dts_time,flags", "-of", "csv=p=0", str(src)], capture_output=True, text=True, check=True)
    keys = _key_times(r.stdout)
    return keys[0] if keys else None


def find_cut(src, want, reach, codec, stream, start):
    """(mốc keyframe để cắt gần `want` nhất, có sạch không). Dò bán kính hẹp trước, không thấy mới nới tới `reach`:
    keyframe IDR gần nhất trong bán kính r cũng là IDR gần nhất toàn phim. Không có IDR trong `reach` thì trả keyframe gần nhất
    (sạch=False). Trả (None, False) khi không thấy keyframe nào (GOP quá dài hoặc nguồn không seek được)."""
    near = None
    for r in [x for x in (5.0, 20.0) if x < reach] + [reach]:
        keys = [x for x in keys_between(src, want - r - 2, want + r + 2) if abs(x - want) <= r]
        if not keys:
            continue
        near = min(keys, key=lambda x: abs(x - want))
        if codec not in ("h264", "hevc"):
            return near, True
        found = idr_times(src, codec, stream, want - start - r - 2, 2 * r + 4)   # dò dư 2s mỗi đầu vì seek bám keyframe
        clean = [x for x in keys if any(abs(x - y) < 0.02 for y in found)]
        if clean:
            return min(clean, key=lambda x: abs(x - want)), True
    return near, False


def count_packets(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-count_packets", "-select_streams", "v:0", "-show_entries",
                        "stream=nb_read_packets", "-of", "csv=p=0", str(path)], capture_output=True, text=True, check=True)
    return int(r.stdout.strip().split(",")[0])


def src_mbps(info, src, dur):
    """Bitrate hình của cả phim nguồn, ghi vào plan.json cho chế độ giữ bitrate."""
    from smartroute import video_mbps
    v = hls.main_video(info)
    return video_mbps(info, v, dur, src) if v else 0


def idr_times(src, codec, stream, begin, length):
    """Mốc pts (giây) của các khung IDR H.264/HEVC trong khoảng [begin, begin+length] (tính từ đầu file). Cắt tại IDR thì không rơi khung.
    Lọc NAL ngay trên dòng copy nên mốc lấy từ chính gói IDR, không phụ thuộc việc seek rơi vào keyframe nào."""
    r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-copyts", "-ss", f"{max(0.0, begin):.3f}",
                        "-t", f"{length:.3f}", "-i", str(src), "-map", f"0:{stream}", "-c", "copy", "-bsf:v",
                        f"{codec}_mp4toannexb,filter_units=pass_types={'5' if codec == 'h264' else '19-20'}",
                        "-avoid_negative_ts", "disabled", "-f", "framecrc", "pipe:1"], capture_output=True, text=True)
    tb, out = 0.0, []
    for row in r.stdout.splitlines():
        if row.startswith("#tb"):
            num, den = row.split()[-1].split("/")
            tb = int(num) / int(den)
        elif row and row[0] != "#":
            out.append(int(row.split(",")[2]) * tb)
    return out


def plan(src, chunk_min, min_total_min, max_chunks, max_chunk_bytes, slots=0, films=1):
    info = hls.probe(src)
    dur = hls.duration_of(info)
    n = 1 if dur < min_total_min * 60 else max(1, min(max_chunks, math.ceil(dur / (chunk_min * 60))))
    if slots and n > 1:   # chia theo số máy rảnh: cả đợt chỉ cần ~slots đoạn là mọi máy đều bận một lượt, chia nhỏ hơn chỉ tốn phần cố định
        n = max(1, min(n, slots // max(1, films)))
    need = math.ceil(Path(src).stat().st_size / max_chunk_bytes)   # mỗi đoạn phải lọt giới hạn 2 GiB của release
    if need > n:
        share = max(1, slots // max(1, films)) if slots else 0
        if share and need > share:   # quá một đợt máy: làm tròn lên cho đầy đợt (27 -> 40), không để đợt cuối bỏ trống máy
            n = max(need, min(max_chunks, math.ceil(need / share) * share))
        else:
            n = need
    cuts = []
    if n > 1:
        t0 = first_key(src)
        if t0 is None:
            t0 = 0.0
        v = hls.main_video(info) or {}
        codec, stream = v.get("codec_name"), v.get("index", 0)
        start = float((info.get("format") or {}).get("start_time") or 0) if isinstance(info, dict) else 0.0
        spacing = dur / n
        # cửa sổ tìm IDR: tối đa ±25% độ dài đoạn, hẹp hơn nếu đoạn trung bình đã gần trần 2 GiB
        room = max(0.05, min(0.25, (MAX_ASSET / (Path(src).stat().st_size / n) - 1) / 2))
        wants = [t0 + dur * i / n for i in range(1, n)]
        t_scan = time.time()
        with ThreadPoolExecutor(max_workers=4) as ex:   # mỗi điểm chỉ đọc vài giây quanh nó, dò song song
            points = list(ex.map(lambda w: find_cut(src, w, spacing * room, codec, stream, start), wants))
        if any(k is None for k, _ in points):   # không thấy keyframe quanh điểm cắt: quét cả file như cũ
            keys = keyframes(src)
            points = [(min(keys, key=lambda x: abs(x - w)), False) if k is None else (k, ok) for w, (k, ok) in zip(wants, points)]
        print(f"ĐO dò điểm cắt: {len(wants)} điểm trong {time.time() - t_scan:.0f}s", flush=True)
        # Điểm không có IDR gần đó: bỏ luôn (gộp hai đoạn) nếu đoạn gộp vẫn lọt trần release. Chỉ làm khi phim có IDR ở nơi khác,
        # nếu không thì giữ như cũ để đường vá gối đầu vẫn chạy được.
        rate = Path(src).stat().st_size / dur
        any_clean = any(ok for _, ok in points)
        dirty = dropped = 0
        for j, (k, ok) in enumerate(points):
            if not ok:
                after = points[j + 1][0] if j + 1 < len(points) else t0 + dur
                if any_clean and (after - (cuts[-1] if cuts else t0)) * rate * 1.25 < MAX_ASSET:
                    dropped += 1
                    continue
                dirty += 1
            if k > t0 and (not cuts or k > cuts[-1] + 30):   # mỗi đoạn ít nhất 30 giây
                cuts.append(k)
        n = len(cuts) + 1
        if dirty or dropped:
            print(f"Không có keyframe IDR ở gần: bỏ {dropped} điểm chia, giữ {dirty} điểm (sẽ vá gối đầu)")
    CH.mkdir(parents=True, exist_ok=True)
    (CH / "plan.json").write_text(json.dumps({"n": n, "cuts": cuts, "duration": dur, "src_mbps": src_mbps(info, src, dur)}))
    print(f"Phim {dur / 60:.1f} phút -> {n} đoạn, điểm chia: {[round(c, 2) for c in cuts]}")
    return n


def side_cmd(src, info):
    """Tiếng + phụ đề chữ -> side.mkv: tiếng đưa về AAC đúng một lần cho cả phim (giống hls.tracks())."""
    audio, subs, skipped = hls.tracks(info)
    hls.describe(audio, subs, skipped)
    if not audio and not subs:
        return None, audio, subs
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "warning", "-nostdin", "-y", "-i", str(src)]
    for t in audio:
        cmd += ["-map", f"0:{t.index}"]
    for t in subs:
        cmd += ["-map", f"0:{t.index}"]
    for j, t in enumerate(audio):
        if t.action == "copy":
            cmd += [f"-c:a:{j}", "copy"]
        else:
            cmd += [f"-c:a:{j}", "aac", f"-b:a:{j}", f"{hls.AUDIO_KBPS}k", f"-ac:a:{j}", "2", f"-ar:a:{j}", "48000"]
    if subs:
        cmd += ["-c:s", "srt"]
    cmd += ["-map_chapters", "-1", str(WORK / "side.mkv")]
    return cmd, audio, subs


class SideJob:
    """Tiếng + phụ đề -> side.mkv, chạy NỀN trong lúc xẻ hình và đẩy đoạn. Mỗi tiếng một tiến trình ffmpeg (tiếng nào cũng giải mã +
    đổi AAC một lần như cũ, chỉ là các tiếng chạy cùng lúc thay vì nối đuôi nhau), phụ đề một tiến trình; xong thì ghép copy
    theo đúng thứ tự cũ (mọi tiếng, rồi mọi phụ đề) nên side.mkv giống cách làm một lệnh. Đo trên runner: 2 tiếng song song nhanh gấp ~1,7 lần."""

    def __init__(self, src, info):
        self.audio, self.subs, skipped = hls.tracks(info)
        hls.describe(self.audio, self.subs, skipped)
        self.has = bool(self.audio or self.subs)
        self.jobs = []   # [(Popen, out_path, log_file)]
        if not self.has:
            return
        base = ["ffmpeg", "-hide_banner", "-loglevel", "warning", "-nostdin", "-y", "-i", str(src)]
        for j, t in enumerate(self.audio):
            cmd = base + ["-map", f"0:{t.index}"]
            if t.action == "copy":
                cmd += ["-c:a:0", "copy"]
            else:
                cmd += ["-c:a:0", "aac", "-b:a:0", f"{hls.AUDIO_KBPS}k", "-ac:a:0", "2", "-ar:a:0", "48000"]
            self._start(cmd, WORK / f"side-a{j}.mkv")
        if self.subs:
            cmd = base + [x for t in self.subs for x in ("-map", f"0:{t.index}")] + ["-c:s", "srt"]
            self._start(cmd, WORK / "side-s.mkv")

    def _start(self, cmd, out):
        out.unlink(missing_ok=True)
        cmd = cmd + ["-map_chapters", "-1", str(out)]
        print("+ (nền)", " ".join(map(str, cmd)), flush=True)
        log = open(str(out) + ".log", "wb")
        self.jobs.append((subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT), out, log))

    def kill(self):
        for pr, out, log in self.jobs:
            if pr.poll() is None:
                pr.kill()
                pr.wait()
            log.close()
            out.unlink(missing_ok=True)
            Path(str(out) + ".log").unlink(missing_ok=True)

    def finish(self):
        """Chờ các tiến trình nền, ghép thành work/side.mkv. Lỗi thì dừng (như sh(check=True) của cách cũ)."""
        outs = []
        for pr, out, log in self.jobs:
            rc = pr.wait()
            log.close()
            logp = Path(str(out) + ".log")
            txt = logp.read_text(errors="replace")[-1500:] if logp.exists() else ""
            if txt.strip():
                print(txt, flush=True)
            if rc:
                self.kill()
                sys.exit(f"::error::ffmpeg làm tiếng/phụ đề ({out.name}) lỗi, mã {rc}")
            outs.append(out)
            logp.unlink(missing_ok=True)
        if not outs:
            return False
        cmd = ["ffmpeg", "-hide_banner", "-loglevel", "warning", "-nostdin", "-y"]
        for o in outs:
            cmd += ["-i", str(o)]
        for k in range(len(outs)):
            cmd += ["-map", str(k)]
        cmd += ["-c", "copy", "-map_chapters", "-1", str(WORK / "side.mkv")]
        sh(cmd, check=True)
        for o in outs:
            o.unlink(missing_ok=True)
        return True



HEAD_SEC = 10      # chỉ đầu đoạn mới rơi khung (khung RASL sau CRA), nên chỉ cần kiểm vài giây đầu
SEEK_TRIES = (0.0, 0.002)   # độ lệch (giây) của -ss khi lấy phần gối đầu: thử lần lượt nếu lần đầu rơi nhầm keyframe
WARM_MIN = 48      # phần gối đầu dài tối thiểu (gói): đủ cho khung B đầu đoạn tham chiếu ngược về GOP trước (DPB tối đa 16 khung)


def packets(src):
    """[(pts, dts, key, size)] của mọi gói hình theo THỨ TỰ GIẢI MÃ (pts/dts là None nếu thiếu)."""
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "packet=pts_time,dts_time,flags,size", "-of", "json", str(src)],
                       capture_output=True, text=True, check=True)
    out = []
    for x in json.loads(r.stdout).get("packets", []):
        def f(k):
            try:
                return float(x[k])
            except (KeyError, ValueError):
                return None
        out.append((f("pts_time"), f("dts_time"), "K" in x.get("flags", ""), int(x.get("size") or 0)))
    return out


def sizes(path):
    return [x[3] for x in packets(path)]


def decoded_frames(path):
    """Số khung decoder giải mã được (khung RASL ở đầu file bắt đầu từ CRA sẽ bị rơi, không tính)."""
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames", "-show_entries",
                        "stream=nb_read_frames", "-of", "csv=p=0", str(path)], capture_output=True, text=True, check=True)
    return int(r.stdout.strip().split(",")[0])


def even_step(path):
    """Khoảng cách giữa hai khung (giây) nếu các khung của `path` cách đều nhau (phim CFR), ngược lại None.
    Đoạn gối đầu dựng lại mốc thời gian theo bước này vì mốc sau khi ghép bị rối (nguồn mkv không có DTS)."""
    ts = sorted(x[0] if x[0] is not None else x[1] for x in packets(path))
    if len(ts) < 3 or ts[0] is None:
        return None
    step = (ts[-1] - ts[0]) / (len(ts) - 1)
    if step <= 0 or any(abs((b - a) - step) > max(0.0025, step * 0.1) for a, b in zip(ts, ts[1:])):
        return None
    return step


def copy_tail(prev, out):
    """Lấy phần cuối của đoạn `prev` (mp4 do segment muxer xẻ, mốc thời gian sạch) bắt đầu từ một keyframe, dài >= WARM_MIN gói,
    ghi ra `out` bằng stream copy. Trả số gói lấy được, hoặc None nếu không lấy đúng được.
    Kiểm bằng cách so TOÀN BỘ cỡ gói với phần cuối của `prev`: -ss rơi nhầm keyframe hoặc mất gói đều bị loại."""
    P = packets(prev)
    keys = [k for k, x in enumerate(P) if x[2] and len(P) - k >= WARM_MIN]
    if not keys:
        return None
    k = keys[-1]
    want = [x[3] for x in P[k:]]
    if k == 0:
        shutil.copyfile(prev, out)
        return len(P)
    t = P[k][0] if P[k][0] is not None else P[k][1]
    if t is None:
        return None
    v = hls.main_video(hls.probe(prev))
    for eps in SEEK_TRIES:
        cmd = ["ffmpeg", "-hide_banner", "-loglevel", "warning", "-nostdin", "-y", "-ss", f"{t + eps:.6f}", "-i", str(prev),
               "-map", f"0:{v['index']}", "-c", "copy", "-an", "-sn"]
        if v.get("codec_name") == "hevc":
            cmd += ["-tag:v", "hvc1"]
        cmd += ["-frames:v", str(len(want)), str(out)]
        if sh(cmd).returncode == 0 and sizes(out) == want:
            return len(want)
    return None


def join_copy(first, second, out):
    """Nối hai đoạn mp4 liền nhau (copy) thành `out`; đúng khi dãy cỡ gói = dãy của first rồi second."""
    lst = CH / "join.txt"
    lst.write_text(f"file '{Path(first).resolve()}'\nfile '{Path(second).resolve()}'\n")
    v = hls.main_video(hls.probe(second))
    # loglevel error: ghép hai đoạn có mốc thời gian chồng nhau sẽ in nhiều cảnh báo DTS vô hại (file này chỉ để decoder đọc, mốc dựng lại sau)
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-f", "concat", "-safe", "0", "-i", str(lst),
           "-map", "0:v:0", "-c", "copy"]
    if v.get("codec_name") == "hevc":
        cmd += ["-tag:v", "hvc1"]
    cmd += [str(out)]
    ok = sh(cmd).returncode == 0 and sizes(out) == sizes(first) + sizes(second)
    lst.unlink(missing_ok=True)
    return ok


def head_lost(path):
    """Số khung bị decoder bỏ trong HEAD_SEC giây đầu = gói đọc được - khung giải mã được. 0 là đạt."""
    r = subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-count_packets", "-select_streams", "v:0",
                        "-read_intervals", f"%+{HEAD_SEC}", "-show_entries", "stream=nb_read_packets,nb_read_frames",
                        "-of", "csv=p=0", str(path)], capture_output=True, text=True, check=True)
    fr, pk = (int(x) for x in r.stdout.strip().split(",")[:2])
    return max(0, pk - fr)


def cut_cmd(src, v, cuts, done_list=None):
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "warning", "-nostdin", "-y", "-i", str(src), "-map", f"0:{v['index']}",
           "-c", "copy", "-an", "-sn"]
    if v.get("codec_name") == "hevc":
        cmd += ["-tag:v", "hvc1"]
    if cuts:
        if done_list:   # ffmpeg ghi tên đoạn vào đây ngay khi đóng xong đoạn
            cmd += ["-segment_list", str(done_list), "-segment_list_type", "flat"]
        cmd += ["-f", "segment", "-segment_times", ",".join(f"{c:.6f}" for c in cuts), "-segment_format", "mp4",
                "-reset_timestamps", "1", str(CH / "c%03d.mp4")]
    else:
        cmd += [str(CH / "c000.mp4")]
    return cmd


def cut_stream(src, v, cuts):
    """Xẻ hình và trả lần lượt số thứ tự các đoạn NGAY KHI ffmpeg đóng xong đoạn đó (ffmpeg vẫn đang cắt đoạn sau)."""
    done = CH / "done.txt"
    done.unlink(missing_ok=True)
    cmd = cut_cmd(src, v, cuts, done)
    print("+", " ".join(map(str, cmd)), flush=True)
    proc = subprocess.Popen(cmd)
    seen = 0
    try:
        while True:
            rc = proc.poll()   # đọc trạng thái TRƯỚC danh sách để không sót dòng cuối
            if cuts:
                names = done.read_text().split("\n")[:-1] if done.exists() else []   # chỉ tính dòng đã ghi trọn
            else:
                names = ["c000.mp4"] if rc == 0 else []
            while seen < len(names):
                yield seen
                seen += 1
            if rc is not None:
                break
            time.sleep(0.2)
        if rc:
            raise subprocess.CalledProcessError(rc, cmd)
        if seen != len(cuts) + 1:
            sys.exit(f"Xẻ ra {seen} đoạn, kế hoạch là {len(cuts) + 1}")
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        done.unlink(missing_ok=True)


def _split_video(src, on_ready=None):
    """Phần HÌNH của split (không đụng tới tiếng): trả về (ok, p, info, v, made, warm). Xẻ hình thành đoạn và KIỂM từng đoạn ngay khi
    đoạn đó cắt xong: đoạn nào bắt đầu ở keyframe hở (CRA) làm decoder rơi khung thì dựng lại có thêm phần cuối của đoạn trước (gối đầu,
    từ một keyframe, tối thiểu WARM_MIN gói; plan.json ghi warm[i]); encode sẽ cắt phần gối đầu đi. Không xẻ lại được đúng chỗ thì trả
    False: phim này phải đi đường một job (nguồn còn trên đĩa nên làm ngay trong job encode, không cần tải lại).
    on_ready(đường_dẫn) được gọi khi một đoạn đã ở dạng cuối cùng: đoạn i chỉ giao sau khi đoạn i+1 đã lấy xong gối đầu từ nó."""
    p = json.loads((CH / "plan.json").read_text())
    info = hls.probe(src)
    v = hls.main_video(info)
    if not v:
        sys.exit("File không có luồng video")
    cuts = list(p["cuts"])
    for f in CH.glob("c*.mp4"):
        f.unlink()
    total = len(cuts) + 1
    made = [CH / f"c{i:03d}.mp4" for i in range(total)]
    warm, skips, steps = [0] * total, [0] * total, [0.0] * total
    built, bad, ok = {}, [], True

    def release(i):   # đoạn i đã xong hẳn
        if i in built:
            wf, warm[i], skips[i], steps[i] = built.pop(i)
            wf.replace(made[i])
        if on_ready:
            on_ready(made[i])

    stream = cut_stream(src, v, cuts)
    try:
        for i in stream:
            if i == 0:
                continue
            if head_lost(made[i]) > 0:
                bad.append(i)
                print(f"Đoạn {i} rơi khung ở đầu (keyframe hở): ghép thêm phần cuối đoạn trước làm gối đầu", flush=True)
                pad, wf = CH / f"pad{i:03d}.mp4", CH / f"w{i:03d}.mp4"
                w = copy_tail(made[i - 1], pad)   # made[i-1] còn là đoạn gốc: chưa thay bằng bản đã ghép
                step = even_step(made[i])   # nhịp khung của chính đoạn này (đoạn gốc, mốc sạch)
                if w is not None and step and join_copy(pad, made[i], wf):
                    built[i] = (wf, w, decoded_frames(pad), step)   # decoded_frames(pad): khung gối đầu thật sự ra khỏi decoder
                else:
                    ok = False
                pad.unlink(missing_ok=True)
                if not ok:
                    break
            release(i - 1)
        if ok:
            release(total - 1)
    finally:
        stream.close()
    if not ok:
        for f in CH.glob("*.mp4"):
            f.unlink()
        p.update(n=1, cuts=[], warm=[0], skip=[0], step=[0.0], fallback=True)
        (CH / "plan.json").write_text(json.dumps(p))
        print(f"::warning::Không xẻ đoạn gối đầu đúng chỗ được (nguồn {v.get('codec_name')} GOP hở): phim này đi đường một job")
        return False, p, info, v, [], []
    p.update(n=total, cuts=cuts, warm=warm, skip=skips, step=steps)
    return True, p, info, v, made, warm


def split(src):
    """Cách cũ (một tiến trình): xẻ hình rồi làm side.mkv tuần tự. flash-split dùng _split_video + tiếng chạy nền."""
    res = _split_video(src)
    if not res[0]:
        return False
    _, p, info, v, made, warm = res
    sc, audio, subs = side_cmd(src, info)
    if sc:
        sh(sc, check=True)
    p.update(has_side=bool(sc), width=v.get("width"), height=v.get("height"))
    (CH / "plan.json").write_text(json.dumps(p))
    print(f"Đã xẻ {len(made)} đoạn" + (f" (gối đầu: {warm})" if any(warm) else ", kiểm khung đầu đoạn đạt")
          + (", tiếng/phụ đề ra side.mkv" if sc else ", phim không có tiếng/phụ đề"))
    return True


def encode(i, cap, target):
    src = CH / f"c{i:03d}.mp4"
    ENC.mkdir(parents=True, exist_ok=True)
    out = ENC / f"e{i:03d}.mp4"
    info = hls.probe(src)
    v = hls.main_video(info)
    warm = skip = 0
    step = 0.0
    try:   # đoạn gối đầu: warm gói đầu chỉ để decoder có tham chiếu, không thuộc đoạn này
        pl = json.loads((CH / "plan.json").read_text())
        warm, skip, step = int(pl.get("warm", [])[i]), int(pl.get("skip", [])[i]), float(pl.get("step", [])[i])
    except (OSError, ValueError, IndexError, TypeError):
        warm = 0
    short = min(int(v.get("width") or 0), int(v.get("height") or 0)) or 1080
    from transcode import cap_kbps, pix_fmt, video_opts, warn_hdr   # cùng cài đặt với đường một job
    warn_hdr(v)
    # trần 1080p theo cạnh ngắn (như transcode.py), video dọc 1080x1920 không bị ép nhỏ đi
    vf = (f"scale=w='if(gt(iw,ih),-2,1080)':h='if(gt(iw,ih),1080,-2)',setsar=1,format={pix_fmt()}"
          if short > 1080 else f"format={pix_fmt()}")
    if warm:   # bỏ phần gối đầu: các khung của đoạn là `a - warm` khung CUỐI theo thứ tự hiển thị, nên bỏ `skip` khung đầu
        if not step:
            sys.exit(f"::error::Đoạn {i}: thiếu nhịp khung trong plan.json để dựng lại mốc thời gian")
        vf = f"select=gte(n\\,{skip}),setpts=N*{step:.9f}/TB," + vf   # mốc sau khi ghép bị rối nên dựng lại theo nhịp đều
    if cap == "source":   # giữ bitrate gốc
        opts = video_opts(int(json.loads((CH / "plan.json").read_text())["src_mbps"] * 1000), bitrate=True)
    else:
        opts = video_opts(cap_kbps(float(cap)))
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "warning", "-nostdin", "-y", "-i", str(src), "-map", f"0:{v['index']}",
           "-an", "-sn", "-vf", vf, "-preset", "veryfast", *[y for k, val in opts for y in (f"-{k}:v", str(val))],
           "-force_key_frames", f"expr:gte(t,n_forced*{target:g})",
           "-fps_mode", "passthrough", "-video_track_timescale", "90000", str(out)]
    t0 = time.time()
    sh(cmd, check=True)
    took = time.time() - t0
    a, b = count_packets(src) - warm, count_packets(out)
    print(f"ĐO encode đoạn {i}: {took:.0f}s, {b / max(took, 0.001):.1f} khung/giây, {os.cpu_count()} CPU", flush=True)
    print(f"Đoạn {i}: {a} gói vào" + (f" (đã trừ {warm} gói gối đầu)" if warm else "") + f", {b} khung ra")
    if a != b:
        sys.exit(f"::error::Đoạn {i} lệch số khung hình ({a} vào, {b} ra): nguồn GOP hở hoặc lỗi giải mã. "
                 "Chạy phim này bằng cách một job như cũ.")
    src.unlink(missing_ok=True)   # giải phóng đĩa


def merge(target):
    p = json.loads((CH / "plan.json").read_text())
    parts = [ENC / f"e{i:03d}.mp4" for i in range(p["n"])]
    miss = [x.name for x in parts if not x.exists()]
    if miss:
        sys.exit(f"Thiếu đoạn đã mã hóa: {miss}")
    lst = WORK / "concat.txt"
    lst.write_text("".join(f"file '{x.resolve()}'\n" for x in parts))
    full = WORK / "full.mkv"
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "warning", "-nostdin", "-y", "-f", "concat", "-safe", "0", "-i", str(lst)]
    if p.get("has_side"):
        cmd += ["-i", str(WORK / "side.mkv")]
    cmd += ["-map", "0:v:0"] + (["-map", "1"] if p.get("has_side") else []) + ["-c", "copy", str(full)]
    sh(cmd, check=True)
    for x in parts:
        x.unlink(missing_ok=True)
    out = WORK / "hls"
    # fastcut: hình đã mã hóa chuẩn nên chỉ đóng gói (copy); ép mảnh = target giây, giữ nguyên độ phân giải
    r = sh([sys.executable, str(Path(__file__).resolve().parent / "fastcut.py"), str(full), str(out),
            "--max-height", "native", "--seg", f"{target:g}"])
    if r.returncode:
        sys.exit(f"::error::Dựng HLS từ bản ghép lỗi (mã {r.returncode})")
    meta = json.loads((WORK / "meta.json").read_text())
    meta.update(mode="chunk-b", chunks=p["n"])
    from transcode import meta_codec
    meta["video"] = {"codec": meta_codec(), "action": "encode", "reason": f"cách B song song, {p['n']} đoạn"}
    (WORK / "meta.json").write_text(json.dumps(meta))
    full.unlink(missing_ok=True)
    (WORK / "side.mkv").unlink(missing_ok=True)
    print(json.dumps(meta, ensure_ascii=False))


# ----------------------------------------------------------------------------- kho tạm enc-work (chỉ dùng trong CI)
TAG = "enc-work"
MAX_ASSET = 1_900_000_000   # release chỉ nhận file dưới 2 GiB


def gh(*args, check=True):
    """gh release ...; kho lấy từ biến GH_REPO (workflow đã đặt)."""
    return subprocess.run(["gh", "release", *args], check=check, capture_output=True, text=True)


def gh_retry(*args, tries=4):
    for i in range(tries):
        try:
            return gh(*args)
        except subprocess.CalledProcessError as e:
            if i == tries - 1:
                sys.exit(f"::error::gh release {args[0]} lỗi: {(e.stderr or '').strip()[-300:]}")
            print(f"gh release {args[0]} lỗi (lần {i + 1}/{tries}), thử lại...", flush=True)
            time.sleep(10 * (i + 1))


def ensure_release():
    if gh("view", TAG, check=False).returncode:
        gh("create", TAG, "--prerelease", "--notes", "Kho tam: doan phim cho ma hoa song song (tu xoa)",
           check=False)   # job khác vừa tạo xong thì bỏ qua lỗi


def listing():
    r = gh_retry("view", TAG, "--json", "assets")
    return {a["name"]: a["size"] for a in json.loads(r.stdout)["assets"]}


def put(paths):
    for p in paths:
        p = Path(p)
        if p.stat().st_size > MAX_ASSET:
            sys.exit(f"::error::{p.name} nặng {p.stat().st_size / 1e9:.2f} GB, vượt giới hạn 2 GiB của release")
        gh_retry("upload", TAG, str(p), "--clobber")


def get(names, dest):
    """Tải nhiều file từ kho tạm: chia nhóm, vài nhóm cùng lúc (FETCH_GROUPS, mặc định 2; gh mỗi nhóm đã tải song song vài file).
    Đo: tải xuống GitHub lên tới ~400 MB/s ở 8 luồng nhưng tụt còn ~170 ở 16 luồng, nên không đặt cao."""
    Path(dest).mkdir(parents=True, exist_ok=True)
    groups_ = [names[i:i + 8] for i in range(0, len(names), 8)]
    if not groups_:
        return
    def one(g):
        gh_retry("download", TAG, "-D", str(dest), "--clobber", *[y for n in g for y in ("-p", n)])
    with ThreadPoolExecutor(max(1, min(len(groups_), int(os.environ.get("FETCH_GROUPS") or 2)))) as pool:
        list(pool.map(one, groups_))


def drop(names):
    for n in names:
        gh("delete-asset", TAG, n, "-y", check=False)


def cmd_stage_split(vid, ver):
    ensure_release()
    ids = {"file_index": os.environ.get("FILE_INDEX", ""), "video_id": vid, "src_name": os.environ.get("SRC_NAME", "")}
    (WORK / "ids.json").write_text(json.dumps(ids, ensure_ascii=False), encoding="utf-8")
    pre = f"{vid}.{ver}."
    parts = sorted(CH.glob("c*.mp4"))
    for c in parts:   # đoạn trước, file chỉ dẫn sau cùng: có ids.json nghĩa là phim đã đủ
        put([_copy_named(c, pre + c.name)])
        c.unlink()
        _cleanup_up()
    for src, name in ((WORK / "side.mkv", "side.mkv"), (CH / "plan.json", "plan.json"), (WORK / "estimate.json", "estimate.json"),
                      (WORK / "thumb.jpg", "thumb.jpg")):
        if src.exists():
            put([_copy_named(src, pre + name)])
            _cleanup_up()
    put([_copy_named(WORK / "ids.json", pre + "ids.json")])
    _cleanup_up()
    print(f"Đã đẩy {len(parts)} đoạn của {vid} lên kho {TAG}")


def _push(src, name):
    """Đẩy MỘT file lên kho với tên `name` bằng liên kết cứng riêng của luồng này (an toàn khi nhiều luồng cùng đẩy)."""
    tmp = WORK / "up" / f"t{threading.get_ident()}"
    tmp.mkdir(parents=True, exist_ok=True)
    dst = tmp / name
    dst.unlink(missing_ok=True)
    os.link(src, dst)
    try:
        if dst.stat().st_size > MAX_ASSET:
            sys.exit(f"::error::{name} nặng {dst.stat().st_size / 1e9:.2f} GB, vượt giới hạn 2 GiB của release")
        gh_retry("upload", TAG, str(dst), "--clobber")
    finally:
        dst.unlink(missing_ok=True)


def push_many(items, drop_src=False):
    """items: [(đường dẫn, tên trên kho)]. Đẩy song song; drop_src=True thì xóa file gốc ngay khi đẩy xong (giải phóng đĩa)."""
    if not items:
        return
    workers = max(1, min(len(items), int(os.environ.get("CHUNK_PUSH_WORKERS") or 8)))
    def one(it):
        _push(*it)
        if drop_src:
            Path(it[0]).unlink(missing_ok=True)
    with ThreadPoolExecutor(workers) as pool:
        for f in [pool.submit(one, it) for it in items]:
            f.result()   # lỗi một file thì ném lỗi: ids.json (dấu "phim đã đủ") chưa được đẩy


def _out(**kv):
    if out := os.environ.get("GITHUB_OUTPUT"):
        with open(out, "a", encoding="utf-8") as f:
            for k, v in kv.items():
                f.write(f"{k}={v}\n")


def cmd_flash_split(src, vid, ver):
    """split + stage-split trong một tiến trình, có chồng việc: tiếng/phụ đề làm nền (CPU) song song với xẻ hình + kiểm đầu đoạn +
    đẩy đoạn (mạng). Đo thật trước đây: tiếng 269s chạy TRƯỚC rồi đẩy 13 đoạn tuần tự 190s (33 MB/s một luồng) = 492s cho cả job."""
    t0 = time.time()
    CH.mkdir(parents=True, exist_ok=True)
    pre = f"{vid}.{ver}."
    ensure_release()
    side = SideJob(src, hls.probe(src))
    workers = max(1, int(os.environ.get("CHUNK_PUSH_WORKERS") or 8))
    pool, pushes, sent = ThreadPoolExecutor(workers), [], []

    def push_one(c):
        _push(c, pre + c.name)
        c.unlink(missing_ok=True)   # đẩy xong thì xóa ngay (giải phóng đĩa)

    def ready(c):
        for f in pushes:
            if f.done():
                f.result()   # một đoạn đẩy lỗi thì dừng ngay, không cắt tiếp
        sent.append(pre + c.name)
        pushes.append(pool.submit(push_one, c))

    try:
        ok, p, info, v, made, warm = _split_video(src, ready)
        t_cut = time.time() - t0
        t1 = time.time()
        if ok:
            for f in pushes:
                f.result()   # lỗi một file thì ném lỗi: ids.json (dấu "phim đã đủ") chưa được đẩy
        t_push = time.time() - t1
    except BaseException:   # cắt hoặc đẩy lỗi: dừng tiếng chạy nền rồi báo lỗi như cũ
        pool.shutdown(cancel_futures=True)
        side.kill()
        raise
    pool.shutdown(cancel_futures=True)
    if not ok:
        side.kill()
        drop(sent)   # dọn các đoạn đã đẩy trước khi phát hiện không chia được
        _out(staged="false")
        return False
    t2 = time.time()
    has = side.finish()
    t_wait = time.time() - t2
    p.update(has_side=has, width=v.get("width"), height=v.get("height"))
    (CH / "plan.json").write_text(json.dumps(p))
    ids = {"file_index": os.environ.get("FILE_INDEX", ""), "video_id": vid, "src_name": os.environ.get("SRC_NAME", "")}
    (WORK / "ids.json").write_text(json.dumps(ids, ensure_ascii=False), encoding="utf-8")
    extra = [(WORK / "side.mkv", "side.mkv"), (CH / "plan.json", "plan.json"), (WORK / "estimate.json", "estimate.json"),
             (WORK / "thumb.jpg", "thumb.jpg")]
    push_many([(a, pre + b) for a, b in extra if a.exists()])
    push_many([(WORK / "ids.json", pre + "ids.json")])   # sau cùng: có ids.json nghĩa là phim đã đủ
    shutil.rmtree(WORK / "up", ignore_errors=True)
    n = len(made)
    print(f"ĐO flash-split: xẻ + kiểm {t_cut:.0f}s (vừa cắt vừa đẩy, tiếng chạy nền), đẩy nốt sau khi cắt xong {t_push:.0f}s ({n} đoạn), chờ tiếng thêm {t_wait:.0f}s, "
          f"đẩy phần còn lại {time.time() - t2 - t_wait:.0f}s, tổng {time.time() - t0:.0f}s")
    print(f"Đã xẻ {n} đoạn" + (f" (gối đầu: {warm})" if any(warm) else ", kiểm khung đầu đoạn đạt")
          + (", tiếng/phụ đề ra side.mkv" if has else ", phim không có tiếng/phụ đề") + f"; đã đẩy lên kho {TAG}")
    films = chunks = ""
    if not os.environ.get("FILE_INDEX"):   # phim lẻ: job encode tự đưa danh sách đoạn cho bchunks/bmerge, khỏi chạy job bplan
        films = json.dumps([{"f": ids["file_index"], "vid": vid, "src": ids["src_name"], "n": n}], ensure_ascii=False)
        chunks = json.dumps([{"vid": vid, "i": i, "f": ids["file_index"]} for i in range(n)])
    _out(staged="true", films=films, chunks=chunks)
    return True


def _copy_named(src, name):
    """Liên kết cứng (không tốn thêm đĩa) với tên trên kho; trả về đường dẫn để upload."""
    tmp = WORK / "up"
    tmp.mkdir(parents=True, exist_ok=True)
    dst = tmp / name
    dst.unlink(missing_ok=True)
    os.link(src, dst)
    return dst


def _cleanup_up():
    for f in (WORK / "up").glob("*"):
        f.unlink(missing_ok=True)


def cmd_work(vid, ver, i, cap, target):
    pre = f"{vid}.{ver}."
    name = f"{pre}c{i:03d}.mp4"
    CH.mkdir(parents=True, exist_ok=True)
    get([name, pre + "plan.json"], CH)   # plan.json: encode cần warm[i] (số gói gối đầu của đoạn)
    (CH / name).rename(CH / f"c{i:03d}.mp4")
    (CH / (pre + "plan.json")).replace(CH / "plan.json")
    encode(i, cap, target)
    out = ENC / f"e{i:03d}.mp4"
    put([_copy_named(out, f"{pre}e{i:03d}.mp4")])
    _cleanup_up()
    drop([name])
    print(f"Đoạn {i} của {vid}: đã mã hóa và đẩy lên kho")


def cmd_matrix(ver):
    have = listing()
    films, chunks = [], []
    for name in sorted(have):
        m = re.fullmatch(rf"(.+)\.{re.escape(ver)}\.ids\.json", name)
        if not m:
            continue
        vid = m[1]
        get([name, f"{vid}.{ver}.plan.json"], WORK / "m")
        ids = json.loads((WORK / "m" / name).read_text(encoding="utf-8"))
        n = json.loads((WORK / "m" / f"{vid}.{ver}.plan.json").read_text())["n"]
        films.append({"f": ids["file_index"], "vid": vid, "src": ids["src_name"], "n": n})
        chunks += [{"vid": vid, "i": i, "f": ids["file_index"]} for i in range(n)]
    films.sort(key=lambda x: (int(x["f"]) if str(x["f"]).isdigit() else 0, x["vid"]))
    order = {x["vid"]: k for k, x in enumerate(films)}
    chunks.sort(key=lambda c: (order[c["vid"]], c["i"]))   # hết phim này mới tới phim sau: cả đội xúm vào một phim
    if len(chunks) > 256:
        sys.exit(f"::error::Tổng {len(chunks)} đoạn vượt giới hạn 256 job của matrix. Giảm số phim trong đợt.")
    print(f"{len(films)} phim, {len(chunks)} đoạn")
    if out := os.environ.get("GITHUB_OUTPUT"):
        with open(out, "a") as f:
            f.write(f"films={json.dumps(films, ensure_ascii=False)}\nchunks={json.dumps(chunks)}\n")


def cmd_fetch_merge(vid, ver):
    have = listing()
    pre = f"{vid}.{ver}."
    plan_name = pre + "plan.json"
    if plan_name not in have:
        sys.exit(f"::error::Kho {TAG} không có kế hoạch của {vid}.{ver}")
    get([plan_name], WORK / "m")
    n = json.loads((WORK / "m" / plan_name).read_text())["n"]
    need = [f"{pre}e{i:03d}.mp4" for i in range(n)]
    miss = [x for x in need if x not in have]
    if miss:
        sys.exit(f"::error::Thiếu {len(miss)}/{n} đoạn đã mã hóa của {vid} (job mã hóa đoạn lỗi?)")
    get(need, ENC)
    for i in range(n):
        (ENC / f"{pre}e{i:03d}.mp4").rename(ENC / f"e{i:03d}.mp4")
    extra = [pre + x for x in ("side.mkv", "estimate.json", "thumb.jpg") if pre + x in have]
    get(extra, WORK / "m")
    CH.mkdir(parents=True, exist_ok=True)
    (WORK / "m" / plan_name).rename(CH / "plan.json")
    for x in ("side.mkv", "estimate.json", "thumb.jpg"):
        if (WORK / "m" / (pre + x)).exists():
            (WORK / "m" / (pre + x)).rename(WORK / x)
    print(f"Đã tải {n} đoạn đã mã hóa của {vid}")


def cmd_clean(ver, vid=None):
    try:
        have = listing()
    except SystemExit:
        return
    drop([n for n in have if (n.startswith(f"{vid}.{ver}.") if vid else f".{ver}." in n)])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    a = sp.add_parser("plan")
    a.add_argument("input")
    a.add_argument("--chunk-min", type=float, default=10)
    a.add_argument("--min-total-min", type=float, default=20)
    a.add_argument("--max-chunks", type=int, default=40)
    a.add_argument("--max-chunk-bytes", type=int, default=1_500_000_000)
    a.add_argument("--slots", type=int, default=0, help="số máy chạy đoạn cùng lúc (bchunks max-parallel); 0 = không giới hạn")
    a.add_argument("--films", type=int, default=1, help="số phim trong đợt, để chia slots")
    b = sp.add_parser("split")
    b.add_argument("input")
    c = sp.add_parser("encode")
    c.add_argument("index", type=int)
    c.add_argument("--cap-mbps", default="16")
    c.add_argument("--target", type=float, default=FLASH_SEG)
    d = sp.add_parser("merge")
    d.add_argument("--target", type=float, default=FLASH_SEG)
    e = sp.add_parser("stage-split")
    e.add_argument("video_id")
    e.add_argument("version")
    f = sp.add_parser("work")
    f.add_argument("video_id")
    f.add_argument("version")
    f.add_argument("index", type=int)
    f.add_argument("--cap-mbps", default="16")
    f.add_argument("--target", type=float, default=FLASH_SEG)
    fs = sp.add_parser("flash-split")
    fs.add_argument("input")
    fs.add_argument("video_id")
    fs.add_argument("version")
    g = sp.add_parser("matrix")
    g.add_argument("version")
    h = sp.add_parser("fetch-merge")
    h.add_argument("video_id")
    h.add_argument("version")
    k = sp.add_parser("clean")
    k.add_argument("version")
    k.add_argument("--vid", help="chỉ xóa file của phim này (mặc định: cả lần chạy)")
    x = ap.parse_args()
    if x.cmd == "plan":
        n = plan(x.input, x.chunk_min, x.min_total_min, x.max_chunks, x.max_chunk_bytes, x.slots, x.films)
        if out := os.environ.get("GITHUB_OUTPUT"):
            with open(out, "a") as f:
                f.write(f"n={n}\nidx={json.dumps(list(range(n)))}\n")
    elif x.cmd == "split":
        ok = split(x.input)
        if out := os.environ.get("GITHUB_OUTPUT"):
            with open(out, "a") as f:
                f.write(f"staged={'true' if ok else 'false'}\n")
    elif x.cmd == "flash-split":
        cmd_flash_split(x.input, x.video_id, x.version)
    elif x.cmd == "stage-split":
        cmd_stage_split(x.video_id, x.version)
    elif x.cmd == "work":
        cmd_work(x.video_id, x.version, x.index, x.cap_mbps, x.target)
    elif x.cmd == "matrix":
        cmd_matrix(x.version)
    elif x.cmd == "fetch-merge":
        cmd_fetch_merge(x.video_id, x.version)
    elif x.cmd == "clean":
        cmd_clean(x.version, x.vid)
    elif x.cmd == "encode":
        encode(x.index, x.cap_mbps, x.target)
    else:
        merge(x.target)


if __name__ == "__main__":
    try:
        main()
    except hls.BadInput as e:
        print(f"::error title=File nguồn hỏng::{e}")
        sys.exit(3)
