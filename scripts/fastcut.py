#!/usr/bin/env python3
"""Cắt thẳng video thành HLS, KHÔNG mã hóa lại hình (rất nhanh, giữ nguyên chất lượng gốc).

Tự chọn độ dài mảnh (12, 10, 6, 4, 3 rồi 2 giây) sao cho mọi mảnh dưới giới hạn 25 MiB của Cloudflare Pages.
Mã thoát: 0 = xong; 2 = video không hợp để cắt thẳng, hãy dùng transcode.py."""
import argparse, json, math, os, shutil, subprocess, sys
from pathlib import Path
from transcode import probe

SEG_TRY = [12, 10, 6, 4, 3, 2]  # giây, thử từ dài đến ngắn
LIMIT = int(os.environ.get("FASTCUT_LIMIT_BYTES") or 24 * 1024 * 1024)  # dưới 25 MiB, chừa dự phòng
# profile H.264 mà trình duyệt phát được -> phần đầu của chuỗi CODECS
PROFILES = {"Constrained Baseline": "42c0", "Baseline": "4200", "Main": "4d00", "High": "6400"}

class Unsuitable(Exception):
    pass

def check(info, max_height):
    """Trả về (video, audio hoặc None, có thể chép nguyên tiếng không). Ném Unsuitable nếu không hợp."""
    v = next((s for s in info["streams"] if s["codec_type"] == "video"), None)
    a = next((s for s in info["streams"] if s["codec_type"] == "audio"), None)
    if not v:
        raise Unsuitable("file không có luồng video")
    if v.get("codec_name") != "h264":
        raise Unsuitable(f"hình là {v.get('codec_name')}, không phải H.264")
    if v.get("pix_fmt") != "yuv420p":
        raise Unsuitable(f"định dạng điểm ảnh {v.get('pix_fmt')} (trình duyệt cần yuv420p 8-bit)")
    if v.get("profile") not in PROFILES:
        raise Unsuitable(f"profile H.264 '{v.get('profile')}' trình duyệt không phát được")
    rot = [sd.get("rotation", 0) for sd in v.get("side_data_list", []) if "rotation" in sd]
    rot.append(float(v.get("tags", {}).get("rotate", 0)))
    if any(int(r) % 360 for r in rot):
        raise Unsuitable("video bị xoay bằng metadata, HLS sẽ mất thông tin xoay")
    if min(v["width"], v["height"]) > max_height + 16:
        raise Unsuitable(f"video {v['width']}x{v['height']} lớn hơn max_height={max_height}")
    copy_audio = bool(a) and a.get("codec_name") == "aac" and a.get("profile") == "LC" and int(a.get("channels", 2)) <= 2
    return v, a, copy_audio

def attempt(src, out, seg, name, has_audio, copy_audio):
    shutil.rmtree(out, ignore_errors=True)
    d = out / name
    d.mkdir(parents=True)
    audio = ["-c:a", "copy"] if copy_audio else ["-c:a", "aac", "-b:a", "192k", "-ac", "2", "-ar", "48000"]
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "warning", "-nostdin", "-y", "-i", str(src),
           "-map", "0:v:0", "-map", "0:a:0?", "-sn", "-dn", "-c:v", "copy", *audio,
           "-f", "hls", "-hls_time", str(seg), "-hls_playlist_type", "vod",
           "-hls_flags", "independent_segments",
           "-hls_segment_filename", str(d / "seg_%05d.ts"), str(d / "index.m3u8")]
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, check=True)
    segs, dur = [], None
    for line in (d / "index.m3u8").read_text().splitlines():
        if line.startswith("#EXTINF:"):
            dur = float(line[8:].split(",")[0])
        elif line and not line.startswith("#"):
            segs.append((line, (d / line).stat().st_size, dur))
    if not segs:
        raise Unsuitable("không cắt ra được mảnh nào")
    return d, segs

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input")
    ap.add_argument("outdir")
    ap.add_argument("--max-height", type=int, default=1080)
    a = ap.parse_args()
    src, out = Path(a.input), Path(a.outdir)
    try:
        info = probe(src)
        v, au, copy_audio = check(info, a.max_height)
        duration = float(info["format"]["duration"])
        avg = src.stat().st_size / max(duration, 1)   # byte/giây, ước lượng để chọn độ dài mảnh ban đầu
        start = next((s for s in SEG_TRY if avg * s * 1.5 <= LIMIT), SEG_TRY[-1])
        name = f"{min(v['width'], v['height'])}p"
        for seg in SEG_TRY[SEG_TRY.index(start):]:
            d, segs = attempt(src, out, seg, name, bool(au), copy_audio)
            biggest = max(s[1] for s in segs)
            print(f"Mảnh {seg} giây: {len(segs)} mảnh, mảnh nặng nhất {biggest/1e6:.1f} MB", flush=True)
            if biggest <= LIMIT:
                break
        else:
            raise Unsuitable(f"bitrate quá cao, mảnh 2 giây vẫn nặng {biggest/1e6:.1f} MB")
        got = [s for s in probe(d / segs[0][0])["streams"]]
        if not any(s["codec_type"] == "video" for s in got) or (au and not any(s["codec_type"] == "audio" for s in got)):
            raise Unsuitable("mảnh cắt ra thiếu hình hoặc tiếng")
    except (Unsuitable, subprocess.CalledProcessError, KeyError, ValueError) as e:
        shutil.rmtree(out, ignore_errors=True)
        (out.parent / "meta.json").unlink(missing_ok=True)
        print(f"Cắt nhanh không dùng được: {e}. Chuyển sang mã hóa lại.")
        sys.exit(2)

    peak = max(s[1] * 8 / max(s[2], 0.5) for s in segs)
    total_bytes, total_dur = sum(s[1] for s in segs), sum(s[2] for s in segs)
    codecs = f"avc1.{PROFILES[v['profile']]}{int(v.get('level') or 40):02x}" + (",mp4a.40.2" if au else "")
    (out / "master.m3u8").write_text("\n".join([
        "#EXTM3U", "#EXT-X-VERSION:6", "#EXT-X-INDEPENDENT-SEGMENTS",
        f"#EXT-X-STREAM-INF:BANDWIDTH={math.ceil(peak)},AVERAGE-BANDWIDTH={math.ceil(total_bytes*8/total_dur)},"
        f"RESOLUTION={v['width']}x{v['height']},CODECS=\"{codecs}\"",
        f"{name}/index.m3u8"]) + "\n")
    size = sum(p.stat().st_size for p in out.rglob("*") if p.is_file())
    meta = {"duration": round(duration, 2), "renditions": [name], "bytes": size, "mode": "fastcut", "segment": seg}
    (out.parent / "meta.json").write_text(json.dumps(meta))
    print(json.dumps(meta))

if __name__ == "__main__":
    main()
