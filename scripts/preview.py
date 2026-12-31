"""Bản mờ để tua nhanh, CHỈ cho phim loại sensitive (0001): hls/preview/ gồm 144p, keyframe mỗi giây, mảnh 4 giây.

Tạo từ chính HLS đã dựng xong nên mọi đường xử lý (cắt nhanh, chia đoạn, một job, đóng gói lại) dùng chung.
Lỗi thì chỉ cảnh báo: phim vẫn đăng bình thường, trình phát tự bỏ qua khi không có bản mờ."""
import os, shutil, subprocess
from pathlib import Path

import meta


def wanted(video_id):
    cat = os.environ.get("CATEGORY") or "auto"
    if cat != "auto":
        return cat == "sensitive"
    return meta.load().get(video_id, {}).get("category") == "sensitive"   # auto = giữ loại cũ


def video_playlist(hls):
    lines = [l.strip() for l in (hls / "master.m3u8").read_text().splitlines()]
    for i, line in enumerate(lines):
        if line.startswith("#EXT-X-STREAM-INF"):
            return hls / next(l for l in lines[i + 1:] if l and not l.startswith("#"))
    raise ValueError("master.m3u8 không có luồng hình")


def make(hls):
    hls = Path(hls)
    out = hls / "preview"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir()
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-i", str(video_playlist(hls)),
                    "-map", "0:v:0", "-vf", "scale=-2:144,format=yuv420p", "-c:v", "libx264", "-preset", "veryfast",
                    "-b:v", "100k", "-maxrate", "150k", "-bufsize", "200k",
                    "-force_key_frames", "expr:gte(t,n_forced*1)", "-sc_threshold", "0",
                    "-f", "hls", "-hls_time", "4", "-hls_playlist_type", "vod", "-hls_segment_type", "fmp4",
                    "-hls_segment_filename", str(out / "p_%05d.m4s"), str(out / "index.m3u8")], check=True)


def add(video_id, hls):
    try:
        if not wanted(video_id):
            return
        make(hls)
        files = list((Path(hls) / "preview").iterdir())
        print(f"Bản mờ: {len(files)} file, {sum(p.stat().st_size for p in files) / 1e6:.1f} MB", flush=True)
    except (Exception, SystemExit) as e:
        shutil.rmtree(Path(hls) / "preview", ignore_errors=True)
        print(f"::warning title=Không tạo được bản mờ::{e}", flush=True)
