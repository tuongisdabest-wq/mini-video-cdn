#!/usr/bin/env python3
"""Cắt HLS song song (mode slice) cho phim COPY được (không mã hóa lại hình).

Cùng khuôn với chunkenc.py (mã hóa song song), nhưng việc chia ra nhiều máy là việc CẮT MẢNH HLS:

  slicecut.py split  <input> [--max-height 1080] [--slice-mb 500] [--max-slices 24]
        dò keyframe, xẻ phim thành các lát theo keyframe (stream copy, tiếng AAC đưa về một lần cho cả phim),
        ghi work/slices/s000.mkv... + plan.json (mốc thời gian từng lát) + subs.mkv (phụ đề chữ).
        In staged=true|false (false: phim nhỏ, hình không copy được... thì đi đường một job như cũ)
  slicecut.py cut    <lát>        cắt lát ra HLS fMP4 (copy), vá mốc thời gian về đúng vị trí trong phim -> work/sout/h<lát>.tar
  slicecut.py merge              nối các lát: đánh số lại mảnh, dựng playlist/master/phụ đề -> work/hls + work/meta.json

Lệnh cho GitHub Actions (kho tạm riêng: release 'enc-work', tên file <mã>.<run>-<lần>.<phần>, dùng lại hàm của chunkenc.py):
  slicecut.py stage <mã> <ver>        đẩy lát + plan + subs + estimate + thumb + ids lên kho, xóa bản trên đĩa
  slicecut.py work  <mã> <ver> <lát>  tải lát, cắt, đẩy kết quả (h<lát>.tar), xóa lát nguồn
  slicecut.py matrix <ver>            gom mọi phim cắt lát của lần chạy -> đầu ra chunks/films cho matrix
  slicecut.py fetch-merge <mã> <ver>  tải kết quả các lát + plan + subs + estimate + thumb về work/
  slicecut.py clean <ver> [--vid]     xóa file của lần chạy khỏi kho

Vì sao phải vá mốc thời gian: ffmpeg luôn đưa tfdt (và sidx) của mảnh đầu tiên mỗi lần chạy về 0, nên lát thứ i cắt riêng sẽ
bắt đầu ở 0. split đo vị trí thật của từng track ở đầu mỗi lát (so với nguồn) và ghi vào plan.json; cut cộng đúng mức đó vào
tfdt, sidx và số thứ tự moof của từng mảnh. Kết quả giống hệt cắt một lần (tfdt = dts của mẫu đầu mảnh - dts của mẫu đầu phim,
tính riêng từng track), nên không cần EXT-X-DISCONTINUITY.
Thư mục làm việc: biến WORK (mặc định work)."""
import argparse, dataclasses, hashlib, json, math, os, re, shutil, struct, subprocess, sys, tarfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hls
import chunkenc as ce

WORK = ce.WORK
SL = WORK / "slices"      # lát nguồn + plan.json
SOUT = WORK / "sout"      # kết quả cắt của một lát (tar)
PARTS = WORK / "sparts"   # job ghép: tar của mọi lát tải về
CUT_BACK = 0.001          # lùi mốc cắt 1ms: pts in ra 6 số lẻ có thể lớn hơn pts thật chút ít, khi đó muxer sẽ bỏ lỡ keyframe
MAX_CHUNK_BYTES = 1_400_000_000   # mỗi lát và mỗi kết quả phải lọt giới hạn 2 GiB của release


def note(msg):
    print(msg, flush=True)


# ----------------------------------------------------------------------------- dò nguồn
def scan_video(src, index):
    """[(pts, key)] của mọi gói hình theo thứ tự trong file (pts thiếu thì lấy dts)."""
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", str(index), "-show_entries",
                        "packet=pts_time,dts_time,flags", "-of", "csv=p=0", str(src)], capture_output=True, text=True, check=True)
    out = []
    for row in r.stdout.splitlines():
        p = row.split(",")
        if len(p) < 3:
            continue
        t = None
        for x in p[:2]:
            try:
                t = float(x)
                break
            except ValueError:
                pass
        out.append((t, "K" in p[2]))
    return out


def head_info(path, n_audio):
    """Đầu một lát: (pts khung hình đầu, [pts gói tiếng đầu của từng tiếng]). pts tính trong lát (đã reset về gần 0)."""
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "packet=stream_index,pts_time,dts_time,flags",
                        "-read_intervals", "%+#400", "-of", "csv=p=0", str(path)], capture_output=True, text=True, check=True)
    vfirst, afirst = None, [None] * n_audio
    for row in r.stdout.splitlines():
        p = row.split(",")
        if len(p) < 4:
            continue
        try:
            s = int(p[0])
        except ValueError:
            continue
        t = None
        for x in p[1:3]:
            try:
                t = float(x)
                break
            except ValueError:
                pass
        if t is None:
            continue
        if s == 0 and vfirst is None:
            vfirst = t
        elif 1 <= s <= n_audio:
            a = afirst[s - 1]
            afirst[s - 1] = t if a is None else min(a, t)
    return vfirst, afirst


def count_video_packets(path):
    return ce.count_packets(path)


# ----------------------------------------------------------------------------- kế hoạch + xẻ lát
def pick_cuts(keys, n, dur, min_sec):
    """Chọn tối đa n-1 điểm cắt (chỉ số trong keys) gần đều nhau về thời gian, cách nhau ít nhất min_sec."""
    t0 = keys[0][1]
    chosen, last = [], t0
    for i in range(1, n):
        want = t0 + dur * i / n
        k = min(range(len(keys)), key=lambda x: abs(keys[x][1] - want))
        if keys[k][1] > last + min_sec:
            chosen.append(k)
            last = keys[k][1]
    return chosen


def split_cmd(src, pl, cuts, pattern):
    v = pl.v
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "warning", "-nostdin", "-y", "-i", str(src), "-map", f"0:{v['index']}"]
    for t in pl.audio:
        cmd += ["-map", f"0:{t.index}"]
    cmd += ["-c:v", "copy"]
    for j, t in enumerate(pl.audio):   # tiếng chỉ đưa về AAC MỘT lần cho cả phim: bộ mã hóa chạy liền mạch qua ranh giới lát
        if t.action == "copy":
            cmd += [f"-c:a:{j}", "copy"]
        else:
            cmd += [f"-c:a:{j}", "aac", f"-b:a:{j}", f"{hls.AUDIO_KBPS}k", f"-ac:a:{j}", "2", f"-ar:a:{j}", "48000"]
    cmd += ["-sn", "-dn", "-map_metadata", "-1", "-map_chapters", "-1", "-f", "segment",
            "-segment_times", ",".join(f"{c - CUT_BACK:.6f}" for c in cuts), "-segment_format", "matroska",
            "-reset_timestamps", "1", str(pattern)]
    return cmd


def cmd_split(src, max_height, slice_mb, max_slices, min_sec):
    src = Path(src)
    staged = False
    try:
        staged = _split(src, max_height, slice_mb, max_slices, min_sec)
    finally:
        if out := os.environ.get("GITHUB_OUTPUT"):
            with open(out, "a") as f:
                f.write(f"staged={'true' if staged else 'false'}\n")
    return staged


def no(reason):
    note(f"::notice title=Cắt song song::{reason}. Phim này đi đường một job.")
    return False


def _split(src, max_height, slice_mb, max_slices, min_sec):
    info = hls.probe(src)
    try:
        pl = hls.check(info, max_height)
    except hls.Unsuitable as e:
        return no(f"hình không copy được ({e})")
    v = pl.v
    size = src.stat().st_size
    need = math.ceil(size / MAX_CHUNK_BYTES)   # mỗi lát phải lọt giới hạn 2 GiB của release
    n = max(math.ceil(size / (slice_mb * 1e6)), need)
    n = min(n, max(max_slices, need))
    n = min(n, int(pl.duration // min_sec) or 1)
    if n < 2:
        return no(f"phim chỉ {size / 1e6:.0f} MB, {pl.duration / 60:.0f} phút: không đáng chia lát")
    note(f"Quét keyframe ({size / 1e9:.2f} GB, {pl.duration / 60:.1f} phút)...")
    pk = scan_video(src, v["index"])
    keys = [(i, t) for i, (t, k) in enumerate(pk) if k and t is not None]
    if not keys or keys[0][0] != 0:
        return no("gói hình đầu tiên không phải keyframe")
    sel = pick_cuts(keys, n, pl.duration, min_sec)
    if not sel:
        return no("không chọn được điểm cắt nào")
    cut_idx = [0] + [keys[k][0] for k in sel]
    T = [keys[0][1]] + [keys[k][1] for k in sel]
    n = len(T)
    vpk = [(cut_idx + [len(pk)])[i + 1] - cut_idx[i] for i in range(n)]
    note(f"Phim {pl.duration / 60:.1f} phút -> {n} lát, điểm cắt: {[round(x, 2) for x in T[1:]]}")
    shutil.rmtree(SL, ignore_errors=True)
    SL.mkdir(parents=True)
    subprocess.run(split_cmd(src, pl, T[1:], SL / "s%03d.mkv"), check=True)
    made = sorted(SL.glob("s*.mkv"))
    if len(made) != n:
        return no(f"xẻ ra {len(made)} lát, kế hoạch là {n}")
    with ThreadPoolExecutor(max_workers=max(1, os.cpu_count() or 1)) as ex:
        got = list(ex.map(count_video_packets, made))
        heads = list(ex.map(lambda p: head_info(p, len(pl.audio)), made))
    if got != vpk:
        return no(f"số gói hình từng lát lệch kế hoạch ({got} so với {vpk})")
    if any(h[0] is None for h in heads):
        return no("không đọc được gói hình đầu của một lát")
    # vị trí thật của từng track ở đầu mỗi lát: reset_timestamps trừ cùng một số R cho mọi track của lát
    base = []
    for i, (vf, af) in enumerate(heads):
        R = T[i] - vf
        base.append((T[i], [None if a is None else a + R for a in af]))
    off = []
    for i in range(n):
        ov = base[i][0] - base[0][0]
        oa = []
        for j in range(len(pl.audio)):
            a, a0 = base[i][1][j], base[0][1][j]
            oa.append(round(a - a0, 6) if a is not None and a0 is not None else round(ov, 6))
        off.append({"v": round(ov, 6), "a": oa})
    subs = [dataclasses.replace(t, index=j) for j, t in enumerate(pl.subs)]
    if pl.subs:
        cmd = ["ffmpeg", "-hide_banner", "-loglevel", "warning", "-nostdin", "-y", "-i", str(src)]
        for t in pl.subs:
            cmd += ["-map", f"0:{t.index}"]
        subprocess.run(cmd + ["-c:s", "srt", "-map_metadata", "-1", "-map_chapters", "-1", str(WORK / "subs.mkv")], check=True)
    plan = {"n": n, "T": T, "off": off, "vpk": vpk, "duration": pl.duration, "fps": pl.fps,
            "audio": [dataclasses.asdict(t) for t in pl.audio], "subs": [dataclasses.asdict(t) for t in subs],
            "skipped": pl.skipped, "muxed": bool(hls.MUX_AUDIO and len(pl.audio) == 1), "vcodec": pl.vcodec,
            "seg": int(os.environ.get("HLS_SEG") or 0) or hls.pick_seg(size / max(pl.duration, 1)), "has_subs": bool(subs),
            "v_start": float(v.get("start_time") or 0), "fmt_start": float(info["format"].get("start_time") or 0)}
    (SL / "plan.json").write_text(json.dumps(plan))
    hls.describe(pl.audio, pl.subs, pl.skipped)
    note(f"Đã xẻ {n} lát ({sum(p.stat().st_size for p in made) / 1e9:.2f} GB); lệch mốc đầu lát: "
         f"{[o['v'] for o in off][1:]}")
    return True


# ----------------------------------------------------------------------------- vá mốc thời gian trong fMP4
def boxes(b, s=0, e=None):
    e = len(b) if e is None else e
    while s + 8 <= e:
        sz, t = struct.unpack(">I4s", b[s:s + 8])
        h = 8
        if sz == 1:
            sz = struct.unpack(">Q", b[s + 8:s + 16])[0]
            h = 16
        elif sz == 0:
            sz = e - s
        if sz < h:
            return
        yield t.decode("latin1"), s + h, s + sz
        s += sz


def init_tracks(init):
    """{track_id: (loại 'vide'|'soun', timescale)} từ init.mp4."""
    b = Path(init).read_bytes()
    out, cur = {}, {}

    def walk(s, e):
        for t, a, z in boxes(b, s, e):
            if t in ("moov", "trak", "mdia"):
                walk(a, z)
            elif t == "tkhd":
                cur["id"] = struct.unpack(">I", b[a + 12:a + 16])[0] if b[a] == 0 else struct.unpack(">I", b[a + 20:a + 24])[0]
            elif t == "mdhd":
                cur["ts"] = struct.unpack(">I", b[a + 12:a + 16])[0] if b[a] == 0 else struct.unpack(">I", b[a + 20:a + 24])[0]
            elif t == "hdlr":
                out[cur["id"]] = (b[a + 8:a + 12].decode("latin1"), cur["ts"])
    walk(0, len(b))
    return out


def init_signature(init):
    """Băm phần cấu hình codec của init.mp4 (avcC/hvcC/av1C/esds + timescale + cỡ hình). Hai lát cùng nguồn phải trùng nhau;
    phần còn lại của init (ngày tạo, edit list...) có thể khác mà không ảnh hưởng việc phát."""
    b = Path(init).read_bytes()
    h = hashlib.sha256()

    def walk(s, e):
        for t, a, z in boxes(b, s, e):
            if t in ("moov", "trak", "mdia", "minf", "stbl"):
                walk(a, z)
            elif t == "stsd":
                walk(a + 8, z)
            elif t in ("avc1", "hvc1", "hev1", "av01", "mp4a"):
                walk(a + (78 if t != "mp4a" else 28), z)
            elif t in ("avcC", "hvcC", "av1C", "esds", "colr", "pasp"):
                h.update(t.encode() + b[a:z])
            elif t == "mdhd":
                h.update(b"mdhd" + b[a + 12:a + 16] if b[a] == 0 else b"mdhd" + b[a + 20:a + 24])
    walk(0, len(b))
    return h.hexdigest()


def patch_segment(path, deltas, seq_add):
    """Cộng deltas[track_id] (tick) vào tfdt và sidx, cộng seq_add vào số thứ tự moof. Sửa tại chỗ, chỉ ghi các byte đổi."""
    p = Path(path)
    b = p.read_bytes()
    patches = []

    def put(off, width, val):
        if val < 0 or val >= 1 << (8 * width):
            raise ValueError(f"{p.name}: mốc {val} không vừa {width} byte")
        patches.append((off, val.to_bytes(width, "big")))

    for t, s, e in boxes(b):
        if t == "sidx":
            ver = b[s]
            tid = struct.unpack(">I", b[s + 4:s + 8])[0]
            if ver:
                put(s + 12, 8, struct.unpack(">Q", b[s + 12:s + 20])[0] + deltas.get(tid, 0))
            else:
                put(s + 12, 4, struct.unpack(">I", b[s + 12:s + 16])[0] + deltas.get(tid, 0))
        elif t == "moof":
            for t2, s2, e2 in boxes(b, s, e):
                if t2 == "mfhd":
                    put(s2 + 4, 4, struct.unpack(">I", b[s2 + 4:s2 + 8])[0] + seq_add)
                elif t2 == "traf":
                    tid = None
                    for t3, s3, e3 in boxes(b, s2, e2):
                        if t3 == "tfhd":
                            tid = struct.unpack(">I", b[s3 + 4:s3 + 8])[0]
                        elif t3 == "tfdt":
                            if b[s3]:
                                put(s3 + 4, 8, struct.unpack(">Q", b[s3 + 4:s3 + 12])[0] + deltas.get(tid, 0))
                            else:
                                put(s3 + 4, 4, struct.unpack(">I", b[s3 + 4:s3 + 8])[0] + deltas.get(tid, 0))
    if not patches:
        raise ValueError(f"{p.name}: không thấy moof/sidx để vá")
    with open(p, "r+b") as f:
        for off, data in patches:
            f.seek(off)
            f.write(data)


def first_tfdts(path):
    """{track_id: tfdt đầu} của một mảnh."""
    b = Path(path).read_bytes()
    out = {}
    for t, s, e in boxes(b):
        if t != "moof":
            continue
        for t2, s2, e2 in boxes(b, s, e):
            if t2 != "traf":
                continue
            tid = None
            for t3, s3, e3 in boxes(b, s2, e2):
                if t3 == "tfhd":
                    tid = struct.unpack(">I", b[s3 + 4:s3 + 8])[0]
                elif t3 == "tfdt":
                    out.setdefault(tid, struct.unpack(">Q", b[s3 + 4:s3 + 12])[0] if b[s3] else struct.unpack(">I", b[s3 + 4:s3 + 8])[0])
    return out


# ----------------------------------------------------------------------------- cắt một lát
def load_plan():
    return json.loads((SL / "plan.json").read_text())


def cut_chunk(i):
    """Cắt lát i ra HLS (copy), vá mốc, đóng tar kết quả. Trả đường dẫn tar. Số thứ tự moof chưa biết lúc cắt song song
    (phụ thuộc số mảnh các lát trước), nên job ghép vá nó, xem merge."""
    p = load_plan()
    n = p["n"]
    src = SL / f"s{i:03d}.mkv"
    out = WORK / "shls" / f"h{i:03d}"
    shutil.rmtree(out, ignore_errors=True)
    v = {"dir": "video", "map": "0:0", "opts": [("c", "copy")] + ([("tag", "hvc1")] if p["vcodec"] == "hevc" else [])}
    audio = [dataclasses.replace(hls.Track(**d), index=1 + j, action="copy") for j, d in enumerate(p["audio"])]
    mux = p["muxed"]
    dirs = ["video"] + ([] if mux else [t.dir for t in audio])
    seg = p["seg"]
    for seg in hls.SEG_TRY[hls.SEG_TRY.index(p["seg"]):]:
        shutil.rmtree(out, ignore_errors=True)
        out.mkdir(parents=True)
        hls.hls_run(src, out, seg, [v], audio, mux=mux)
        hls.fix_inits(out, dirs)
        biggest = max(max(s[2] for s in hls.read_playlist(out / d)[1] or [(0, 0, 0)]) for d in dirs)
        note(f"Lát {i}: mảnh {seg} giây{' (đã gộp tiếng)' if mux else ''}, mảnh nặng nhất {biggest / 1e6:.1f} MB")
        if biggest <= hls.LIMIT:
            break
    else:
        raise hls.Unsuitable(f"bitrate quá cao, mảnh 2 giây vẫn nặng {biggest / 1e6:.1f} MB", "bitrate")
    if not hls.first_is_keyframe(out / "video" / "index.m3u8"):
        sys.exit(f"::error::Lát {i}: mảnh đầu không bắt đầu bằng keyframe")
    off = p["off"][i]
    man = {"i": i, "seg": seg, "dirs": {}}
    for d in dirs:
        init, segs = hls.read_playlist(out / d)
        tr = init_tracks(out / d / "init.mp4")
        j = None if d == "video" else next(k for k, t in enumerate(audio) if t.dir == d)
        want = {}
        for tid, (kind, ts) in tr.items():
            sec = off["v"] if kind == "vide" else off["a"][0 if d == "video" else j]
            want[tid] = round(sec * ts)
        if i:
            for name, _, _ in segs:
                patch_segment(out / d / name, want, 0)
        first = first_tfdts(out / d / segs[0][0])
        man["dirs"][d] = {"segs": [[a, b, c] for a, b, c in segs], "sig": init_signature(out / d / "init.mp4"),
                          "first": {str(k): v_ for k, v_ in first.items()}, "scale": {str(k): ts for k, (_, ts) in tr.items()}}
    dur = sum(s[1] for s in man["dirs"]["video"]["segs"])
    if i < n - 1:
        want_dur = p["T"][i + 1] - p["T"][i]
        if abs(dur - want_dur) > 0.5:
            sys.exit(f"::error::Lát {i} dài {dur:.2f}s, kế hoạch {want_dur:.2f}s")
    man["dur"] = dur
    (out / "part.json").write_text(json.dumps(man))
    SOUT.mkdir(parents=True, exist_ok=True)
    tarp = SOUT / f"h{i:03d}.tar"
    with tarfile.open(tarp, "w") as t:   # part.json đứng đầu: job ghép đọc nó trước khi đọc mảnh
        t.add(out / "part.json", "part.json")
        for d in dirs:
            for f in sorted((out / d).iterdir()):
                if f.name != "index.m3u8":
                    t.add(f, f"{d}/{f.name}")
    shutil.rmtree(out, ignore_errors=True)
    if tarp.stat().st_size > ce.MAX_ASSET:
        sys.exit(f"::error::Kết quả lát {i} nặng {tarp.stat().st_size / 1e9:.2f} GB, vượt giới hạn 2 GiB của release")
    note(f"Lát {i}: {sum(len(x['segs']) for x in man['dirs'].values())} mảnh, {dur:.1f}s, tar {tarp.stat().st_size / 1e6:.0f} MB")
    return tarp


# ----------------------------------------------------------------------------- ghép các lát
def merge():
    p = load_plan()
    n = p["n"]
    out = WORK / "hls"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    audio = [hls.Track(**d) for d in p["audio"]]
    dirs = ["video"] + ([] if p["muxed"] else [t.dir for t in audio])
    entries = {d: [] for d in dirs}
    sigs, durs = {}, []
    for i in range(n):
        tarp = PARTS / f"h{i:03d}.tar"
        with tarfile.open(tarp) as t:
            it = iter(t)
            man = json.load(t.extractfile(next(it)))
            if man["i"] != i:
                sys.exit(f"::error::{tarp.name} chứa lát {man['i']}")
            names = {}
            for d in dirs:
                info = man["dirs"][d]
                if sigs.setdefault(d, info["sig"]) != info["sig"]:
                    sys.exit(f"::error::Cấu hình codec của {d} ở lát {i} khác lát 0 (init không khớp), không ghép được")
                base = len(entries[d])
                segs = [list(x) for x in info["segs"]]
                if i < n - 1:   # EXTINF của mảnh cuối lát bị ffmpeg tính hụt (thiếu độ trễ B-frame/khung cuối): lấy theo mốc lát kế
                    key = "v" if d == "video" else None
                    j = 0 if d == "video" else next(k for k, t_ in enumerate(audio) if t_.dir == d)
                    o0, o1 = p["off"][i], p["off"][i + 1]
                    total = (o1["v"] - o0["v"]) if key else (o1["a"][j] - o0["a"][j])
                    fixed = total - sum(x[1] for x in segs[:-1])
                    if segs[-1][1] <= fixed <= segs[-1][1] + 0.5:
                        segs[-1][1] = fixed
                    info = {**info, "segs": segs}
                for k, (name, dur, size) in enumerate(info["segs"]):
                    names[f"{d}/{name}"] = f"segment_{base + k:05d}.m4s"
                    entries[d].append((names[f"{d}/{name}"], dur))
                (out / d).mkdir(parents=True, exist_ok=True)
            for m in it:
                if not m.isfile():
                    continue
                d, _, base_name = m.name.rpartition("/")
                if base_name == "init.mp4":
                    dst = out / d / "init.mp4" if i == 0 else None
                else:
                    dst = out / d / names[m.name]
                if dst is None:
                    continue
                with t.extractfile(m) as f, open(dst, "wb") as g:
                    shutil.copyfileobj(f, g, 1 << 20)
        tarp.unlink()
        # mfhd.sequence_number phải tăng liên tục như khi cắt một lần: cộng số mảnh hình đã có trước lát này
        if i:
            for d in dirs:
                info = man["dirs"][d]
                add = len(entries[d]) - len(info["segs"])
                for k in range(len(info["segs"])):
                    patch_seq(out / d / entries[d][add + k][0], add)
        durs.append(man["dur"])
    for i in range(n - 1):   # mốc đầu lát sau phải nối đúng cuối lát trước
        gap = (p["off"][i + 1]["v"] - p["off"][i]["v"]) - durs[i]
        if abs(gap) > 0.5:
            sys.exit(f"::error::Lát {i} và {i + 1} lệch nhau {gap:+.2f}s (tổng mảnh {durs[i]:.2f}s)")
    for d in dirs:
        ents = entries[d]
        target = max(1, math.ceil(max(e[1] for e in ents)))
        lines = ["#EXTM3U", "#EXT-X-VERSION:7", f"#EXT-X-TARGETDURATION:{target}", "#EXT-X-MEDIA-SEQUENCE:0",
                 "#EXT-X-PLAYLIST-TYPE:VOD", "#EXT-X-INDEPENDENT-SEGMENTS", '#EXT-X-MAP:URI="init.mp4"']
        for name, dur in ents:
            lines += [f"#EXTINF:{dur:.6f},", name]
        lines.append("#EXT-X-ENDLIST")
        (out / d / "index.m3u8").write_text("\n".join(lines) + "\n")
        total = sum(e[1] for e in ents)
        if abs(total - p["duration"]) > max(2.0, p["duration"] * 0.02):
            sys.exit(f"::error::{d}: tổng {total:.1f}s lệch thời lượng phim {p['duration']:.1f}s")
        note(f"{d}: {len(ents)} mảnh, {total:.1f}s")
    subs = [hls.Track(**d) for d in p["subs"]]
    stub_info, stub_v = {"format": {"start_time": p["fmt_start"]}}, {"start_time": p["v_start"]}
    extra = {"mode": "slice", "segment": p["seg"], "slices": n,
             "video": {"codec": p["vcodec"], "action": "copy", "reason": f"cắt HLS song song {n} lát"}}
    meta, _ = hls.finalize(WORK / "subs.mkv", out, stub_info, stub_v, p["fps"], ["video"], audio, subs, p["skipped"],
                           p["duration"], extra, muxed=p["muxed"])
    (WORK / "meta.json").write_text(json.dumps(meta))
    shutil.rmtree(SL, ignore_errors=True)
    (WORK / "subs.mkv").unlink(missing_ok=True)
    note(json.dumps(meta, ensure_ascii=False))


def patch_seq(path, add):
    """Chỉ cộng số thứ tự moof (mốc đã vá ở job cắt lát)."""
    p = Path(path)
    b = p.read_bytes()
    with open(p, "r+b") as f:
        for t, s, e in boxes(b):
            if t == "moof":
                for t2, s2, e2 in boxes(b, s, e):
                    if t2 == "mfhd":
                        f.seek(s2 + 4)
                        f.write((struct.unpack(">I", b[s2 + 4:s2 + 8])[0] + add).to_bytes(4, "big"))


# ----------------------------------------------------------------------------- kho tạm enc-work (chỉ dùng trong CI)
def link(src, name):
    """Liên kết cứng (không tốn thêm đĩa) với tên trên kho; mỗi file một đường dẫn riêng nên chạy song song được."""
    d = WORK / "sup"
    d.mkdir(parents=True, exist_ok=True)
    dst = d / name
    dst.unlink(missing_ok=True)
    os.link(src, dst)
    return dst


def upload(src, name):
    dst = link(src, name)
    try:
        ce.put([dst])
    finally:
        dst.unlink(missing_ok=True)


def cmd_stage(vid, ver):
    ce.ensure_release()
    pre = f"{vid}.{ver}."
    ids = {"file_index": os.environ.get("FILE_INDEX", ""), "video_id": vid, "src_name": os.environ.get("SRC_NAME", "")}
    (WORK / "sids.json").write_text(json.dumps(ids, ensure_ascii=False), encoding="utf-8")
    chunks = sorted(SL.glob("s*.mkv"))
    workers = max(1, int(os.environ.get("SLICE_UP_WORKERS") or 4))

    def one(c):
        upload(c, pre + c.name)
        c.unlink()
    with ThreadPoolExecutor(max_workers=workers) as ex:
        list(ex.map(one, chunks))   # lỗi một lát thì ném lỗi, sids.json chưa được đẩy
    for src, name in ((SL / "plan.json", "splan.json"), (WORK / "subs.mkv", "subs.mkv"), (WORK / "estimate.json", "estimate.json"),
                      (WORK / "thumb.jpg", "thumb.jpg")):
        if src.exists():
            upload(src, pre + name)
    upload(WORK / "sids.json", pre + "sids.json")   # đẩy sau cùng: có file này nghĩa là phim đã đủ
    note(f"Đã đẩy {len(chunks)} lát của {vid} lên kho {ce.TAG}")


def cmd_work(vid, ver, i):
    pre = f"{vid}.{ver}."
    name = f"{pre}s{i:03d}.mkv"
    SL.mkdir(parents=True, exist_ok=True)
    ce.get([name, pre + "splan.json"], SL)
    (SL / name).rename(SL / f"s{i:03d}.mkv")
    (SL / (pre + "splan.json")).replace(SL / "plan.json")
    tarp = cut_chunk(i)
    upload(tarp, f"{pre}h{i:03d}.tar")
    tarp.unlink()
    ce.drop([name])
    note(f"Lát {i} của {vid}: đã cắt và đẩy lên kho")


def cmd_matrix(ver):
    have = ce.listing()
    films, chunks = [], []
    for name in sorted(have):
        m = re.fullmatch(rf"(.+)\.{re.escape(ver)}\.sids\.json", name)
        if not m:
            continue
        vid = m[1]
        ce.get([name, f"{vid}.{ver}.splan.json"], WORK / "sm")
        ids = json.loads((WORK / "sm" / name).read_text(encoding="utf-8"))
        n = json.loads((WORK / "sm" / f"{vid}.{ver}.splan.json").read_text())["n"]
        films.append({"f": ids["file_index"], "vid": vid, "src": ids["src_name"], "n": n})
        chunks += [{"vid": vid, "i": i, "f": ids["file_index"]} for i in range(n)]
    films.sort(key=lambda x: (int(x["f"]) if str(x["f"]).isdigit() else 0, x["vid"]))
    order = {x["vid"]: k for k, x in enumerate(films)}
    chunks.sort(key=lambda c: (order[c["vid"]], c["i"]))
    if len(chunks) > 256:
        sys.exit(f"::error::Tổng {len(chunks)} lát vượt giới hạn 256 job của matrix. Giảm số phim trong đợt.")
    print(f"{len(films)} phim cắt lát, {len(chunks)} lát")
    if out := os.environ.get("GITHUB_OUTPUT"):
        with open(out, "a") as f:
            f.write(f"films={json.dumps(films, ensure_ascii=False)}\nchunks={json.dumps(chunks)}\n")


def cmd_fetch_merge(vid, ver):
    have = ce.listing()
    pre = f"{vid}.{ver}."
    if pre + "splan.json" not in have:
        sys.exit(f"::error::Kho {ce.TAG} không có kế hoạch cắt lát của {vid}.{ver}")
    ce.get([pre + "splan.json"], WORK / "m")
    n = json.loads((WORK / "m" / (pre + "splan.json")).read_text())["n"]
    need = [f"{pre}h{i:03d}.tar" for i in range(n)]
    miss = [x for x in need if x not in have]
    if miss:
        sys.exit(f"::error::Thiếu {len(miss)}/{n} lát đã cắt của {vid} (job cắt lát lỗi?)")
    PARTS.mkdir(parents=True, exist_ok=True)
    groups = [need[k:k + 3] for k in range(0, len(need), 3)]
    with ThreadPoolExecutor(max_workers=4) as ex:
        list(ex.map(lambda g: ce.get(g, PARTS), groups))
    for i in range(n):
        (PARTS / f"{pre}h{i:03d}.tar").rename(PARTS / f"h{i:03d}.tar")
    extra = [pre + x for x in ("subs.mkv", "estimate.json", "thumb.jpg") if pre + x in have]
    ce.get(extra, WORK / "m")
    SL.mkdir(parents=True, exist_ok=True)
    (WORK / "m" / (pre + "splan.json")).rename(SL / "plan.json")
    for x in ("subs.mkv", "estimate.json", "thumb.jpg"):
        if (WORK / "m" / (pre + x)).exists():
            (WORK / "m" / (pre + x)).rename(WORK / x)
    note(f"Đã tải {n} lát đã cắt của {vid}")



def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    a = sp.add_parser("split")
    a.add_argument("input")
    a.add_argument("--max-height", type=int, default=1080)
    a.add_argument("--slice-mb", type=float, default=500)
    a.add_argument("--max-slices", type=int, default=24)
    a.add_argument("--min-slice-sec", type=float, default=60)
    b = sp.add_parser("cut")
    b.add_argument("index", type=int)
    sp.add_parser("merge")
    c = sp.add_parser("stage")
    c.add_argument("video_id")
    c.add_argument("version")
    d = sp.add_parser("work")
    d.add_argument("video_id")
    d.add_argument("version")
    d.add_argument("index", type=int)
    e = sp.add_parser("matrix")
    e.add_argument("version")
    f = sp.add_parser("fetch-merge")
    f.add_argument("video_id")
    f.add_argument("version")
    g = sp.add_parser("clean")
    g.add_argument("version")
    g.add_argument("--vid")
    x = ap.parse_args()
    if x.cmd == "split":
        cmd_split(x.input, x.max_height, x.slice_mb, x.max_slices, x.min_slice_sec)
    elif x.cmd == "cut":
        cut_chunk(x.index)
    elif x.cmd == "merge":
        merge()
    elif x.cmd == "stage":
        cmd_stage(x.video_id, x.version)
    elif x.cmd == "work":
        cmd_work(x.video_id, x.version, x.index)
    elif x.cmd == "matrix":
        cmd_matrix(x.version)
    elif x.cmd == "fetch-merge":
        cmd_fetch_merge(x.video_id, x.version)
    else:
        ce.cmd_clean(x.version, x.vid)


if __name__ == "__main__":
    try:
        main()
    except hls.BadInput as e:
        print(f"::error title=File nguồn hỏng::{e}")
        sys.exit(3)
