#!/usr/bin/env python3
"""MP4 -> HLS đa bitrate (H.264 + AAC, segment MPEG-TS)."""
import argparse, json, math, subprocess, sys
from pathlib import Path

SEG = 6  # giây
# (tên, cạnh ngắn, CRF, maxrate kbps, audio kbps)
LADDER = [("720p", 720, 21, 4000, 160), ("1080p", 1080, 21, 6500, 160)]

def run(cmd):
    print("+", " ".join(map(str, cmd)), flush=True)
    subprocess.run(cmd, check=True)

def probe(path):
    out = subprocess.check_output(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)])
    return json.loads(out)

def pick(short_side, max_height):
    chosen = [r for r in LADDER if r[1] <= min(short_side, max_height)]
    if not chosen:  # video nhỏ hơn 720p: giữ cỡ gốc, không upscale
        s = short_side - short_side % 2
        chosen = [(f"{s}p", s, 21, 3000, 160)]
    return chosen

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input")
    ap.add_argument("outdir")
    ap.add_argument("--max-height", type=int, default=1080)
    ap.add_argument("--single", action="store_true", help="chỉ làm mức cao nhất")
    ap.add_argument("--preset", default="fast", help="preset x264 (veryfast = nhanh hơn, file nặng hơn chút)")
    a = ap.parse_args()

    info = probe(a.input)
    video = next((s for s in info["streams"] if s["codec_type"] == "video"), None)
    if not video:
        sys.exit("File không có luồng video")
    has_audio = any(s["codec_type"] == "audio" for s in info["streams"])
    duration = float(info["format"]["duration"])
    out = Path(a.outdir)
    if out.exists() and any(out.iterdir()):
        sys.exit("Thư mục output phải trống")

    master = ["#EXTM3U", "#EXT-X-VERSION:6", "#EXT-X-INDEPENDENT-SEGMENTS"]
    variants = []
    renditions = []
    ladder = pick(min(video["width"], video["height"]), a.max_height)
    if a.single:
        ladder = ladder[-1:]
    for name, side, crf, maxrate, abr in ladder:
        d = out / name
        d.mkdir(parents=True)
        # Scale theo cạnh ngắn nên video quay dọc vẫn đúng
        vf = (f"scale=w='if(gt(iw,ih),-2,{side})':h='if(gt(iw,ih),{side},-2)',"
              "setsar=1,format=yuv420p")
        cmd = ["ffmpeg", "-hide_banner", "-loglevel", "warning", "-nostdin", "-i", a.input,
               "-map", "0:v:0", "-map", "0:a:0?", "-sn", "-dn", "-vf", vf,
               "-c:v", "libx264", "-preset", a.preset, "-profile:v", "high",
               "-crf", str(crf), "-maxrate", f"{maxrate}k", "-bufsize", f"{maxrate*2}k",
               # keyframe cùng mốc ở mọi mức để đổi chất lượng mượt
               "-force_key_frames", f"expr:gte(t,n_forced*{SEG})", "-sc_threshold", "0",
               "-c:a", "aac", "-b:a", f"{abr}k", "-ac", "2", "-ar", "48000",
               "-f", "hls", "-hls_time", str(SEG), "-hls_playlist_type", "vod",
               "-hls_flags", "independent_segments",
               "-hls_segment_filename", str(d / "seg_%05d.ts"), str(d / "index.m3u8")]
        run(cmd)

        # BANDWIDTH lấy từ kích thước segment thật
        peak, total_bytes, total_dur, dur = 0, 0, 0.0, None
        for line in (d / "index.m3u8").read_text().splitlines():
            if line.startswith("#EXTINF:"):
                dur = float(line[8:].split(",")[0])
            elif line and not line.startswith("#"):
                size = (d / line).stat().st_size
                peak = max(peak, size * 8 / max(dur, 0.5))
                total_bytes += size
                total_dur += dur
        v = next(s for s in probe(d / "seg_00000.ts")["streams"] if s["codec_type"] == "video")
        codecs = f"avc1.6400{v['level']:02x}" + (",mp4a.40.2" if has_audio else "")
        variants.append([f"#EXT-X-STREAM-INF:BANDWIDTH={math.ceil(peak)},"
                      f"AVERAGE-BANDWIDTH={math.ceil(total_bytes*8/total_dur)},"
                      f"RESOLUTION={v['width']}x{v['height']},CODECS=\"{codecs}\"",
                         f"{name}/index.m3u8"])
        renditions.append(name)

    # mức cao nhất đứng đầu: trình phát HLS gốc (Safari/iOS) thường bắt đầu từ mức đầu tiên
    for pair in reversed(variants):
        master.extend(pair)
    (out / "master.m3u8").write_text("\n".join(master) + "\n")
    size = sum(p.stat().st_size for p in out.rglob("*") if p.is_file())
    meta = {"duration": round(duration, 2), "renditions": renditions, "bytes": size}
    (out.parent / "meta.json").write_text(json.dumps(meta))
    print(json.dumps(meta))

if __name__ == "__main__":
    main()
