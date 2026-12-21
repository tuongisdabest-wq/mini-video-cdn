#!/usr/bin/env python3
"""SOLO_AUDIO=split: chia MỖI tiếng cần đổi thành vài khúc theo thời gian, đổi AAC song song rồi nối khung ADTS.
Nối theo khung AAC: khúc i mã hóa mẫu từ (b_i - 3) x 1024 đến b_(i+1) x 1024, bỏ 3 khung đầu, giữ đúng b_(i+1) - b_i khung
(khúc cuối giữ hết). Ranh giới đặt ở khung lặng nhất trong ±5s. Mọi lỗi đều ném ra để nơi gọi quay về cách theo track."""
import array, os, subprocess, time
from hls import AUDIO_KBPS

RATE, FRAME, PAD, WIN = 48000, 1024, 3, 5.0
MIN_MIN = float(os.environ.get("SPLIT_MIN_MIN") or 40)   # phim ngắn hơn (phút) không chia


def probe_value(*args):
    return subprocess.run(["ffprobe", "-v", "error", *args], capture_output=True, text=True, check=True).stdout


def span(src, index):
    """(độ trễ của tiếng so với đầu file, độ dài), tính bằng giây. Có khoảng hở mốc thời gian thì ném lỗi: nối khúc sẽ lệch."""
    base = float(probe_value("-show_entries", "format=start_time", "-of", "csv=p=0", str(src)).strip() or 0)
    first = end = None
    for line in probe_value("-select_streams", str(index), "-show_entries", "packet=pts_time,duration_time",
                            "-of", "csv=p=0", str(src)).split():
        p = line.split(",")
        pts, dur = float(p[0]), float(p[1])
        if end is not None and abs(pts - end) > 0.05:
            raise RuntimeError(f"tiếng có khoảng hở {pts - end:.2f}s ở giây {pts - base:.0f}")
        first, end = pts if first is None else first, pts + dur
    return first - base, end - first


def quiet_frame(src, index, delay, t):
    """Số khung AAC lặng nhất trong ±WIN giây quanh giây t (tính từ đầu luồng tiếng)."""
    lo = max(PAD + 1, int((t - WIN) * RATE) // FRAME)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-ss", f"{max(0, delay + lo * FRAME / RATE):.6f}", "-i", str(src),
                          "-map", f"0:{index}", "-t", f"{2 * WIN}", "-ac", "1", "-ar", str(RATE), "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    a = array.array("f", raw[:len(raw) // 4 * 4])
    energy = [sum(x * x for x in a[i:i + FRAME]) for i in range(0, len(a) - FRAME + 1, FRAME)]
    if not energy:
        raise RuntimeError("không đọc được tiếng quanh điểm chia")
    return lo + min(range(len(energy)), key=energy.__getitem__)


def adts_frames(data):
    i, out = 0, []
    while i + 7 <= len(data):
        if data[i] != 0xFF or data[i + 1] & 0xF0 != 0xF0:
            raise RuntimeError("luồng ADTS lỗi")
        n = (data[i + 3] & 3) << 11 | data[i + 4] << 3 | data[i + 5] >> 5
        out.append(data[i:i + n])
        i += n
    return out


def encode(src, work, todo):
    """todo: [(j, Track)]. Gán t.side / t.side_start cho từng track. Trả về số khúc đã đổi."""
    t0 = time.time()
    pieces = max(2, (os.cpu_count() or 4) // len(todo))
    plans = []
    for j, t in todo:
        delay, length = span(src, t.index)
        if length < MIN_MIN * 60:
            raise RuntimeError(f"tiếng ngắn hơn {MIN_MIN:g} phút, không chia")
        bounds = [0] + [quiet_frame(src, t.index, delay, length * i / pieces) for i in range(1, pieces)] + [None]
        marks = ", ".join(f"{int(s // 60)}:{s % 60:06.3f}" for s in (delay + b * FRAME / RATE for b in bounds[1:-1]))
        print(f"ĐO split: tiếng {t.dir} {pieces} khúc, NGHE THỬ chỗ nối ở {marks}", flush=True)
        plans.append((j, t, bounds))
    print(f"ĐO split: dò điểm chia hết {time.time() - t0:.1f}s", flush=True)

    jobs, t1 = [], time.time()
    try:
        for j, t, b in plans:
            for i in range(pieces):
                cut = f"atrim=start_sample={(b[i] - PAD if i else 0) * FRAME}" + (f":end_sample={b[i + 1] * FRAME}" if b[i + 1] else "")
                out = work / f"solo-a{j}-p{i}.aac"
                cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-i", str(src), "-map", f"0:{t.index}",
                       "-af", f"aformat=sample_rates={RATE}:channel_layouts=stereo,{cut},asetpts=PTS-STARTPTS",
                       "-c:a", "aac", "-b:a", f"{AUDIO_KBPS}k", "-map_metadata", "-1", "-f", "adts", str(out)]
                jobs.append((subprocess.Popen(cmd), j, i, out))
        for pr, j, i, _ in jobs:
            if pr.wait():
                raise RuntimeError(f"ffmpeg khúc {i + 1} của tiếng #{j + 1} lỗi, mã {pr.returncode}")
    finally:
        for pr, *_ in jobs:
            if pr.poll() is None:
                pr.kill()
                pr.wait()
    print(f"ĐO split: {len(jobs)} khúc song song hết {time.time() - t1:.1f}s", flush=True)

    for j, t, b in plans:
        joined = work / f"solo-a{j}.aac"
        with open(joined, "wb") as f:
            for i in range(pieces):
                part = work / f"solo-a{j}-p{i}.aac"
                frames = adts_frames(part.read_bytes())
                skip = PAD if i else 0
                if b[i + 1]:
                    keep = b[i + 1] - b[i]
                    if len(frames) < skip + keep:
                        raise RuntimeError(f"khúc {i + 1} thiếu khung ({len(frames)} < {skip + keep})")
                    frames = frames[skip:skip + keep]
                else:
                    frames = frames[skip:]
                f.write(b"".join(frames))
                part.unlink()
        side = work / f"solo-a{j}.mp4"
        head = work / f"solo-a{j}-head.mp4"   # mã hóa thử vài khung để lấy đúng mốc bắt đầu như cách không chia
        common = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y"]
        subprocess.run(common + ["-i", str(joined), "-c", "copy", "-movie_timescale", str(RATE), str(side)], check=True)
        subprocess.run(common + ["-i", str(src), "-map", f"0:{t.index}", "-frames:a", "10", "-c:a", "aac", "-ac", "2", "-ar", str(RATE),
                                 "-movie_timescale", str(RATE), str(head)], check=True)
        # file nối bắt đầu ở 0, nên itsoffset = pts gói ĐẦU của cách mã hóa thường (gói priming, -1024/48000 + độ trễ)
        t.side_start = float(probe_value("-show_entries", "packet=pts_time", "-read_intervals", "%+#1", "-of", "csv=p=0",
                                         str(head)).split()[0].split(",")[0])
        t.side = side
        joined.unlink()
        head.unlink()
    print(f"ĐO split: tổng {time.time() - t0:.1f}s, nproc={os.cpu_count()}", flush=True)
    return len(jobs)
