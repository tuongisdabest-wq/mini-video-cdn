#!/usr/bin/env bash
# Tạo video giả: bản chính 720p (mảnh 6s và 2s) và bản nháp 144p (mảnh 1s, keyframe mỗi giây)
set -euo pipefail
OUT=${1:?thư mục ra}; DUR=${DUR:-300}
mkdir -p "$OUT"/{main6,main2,proxy}
ffmpeg -v error -y -f lavfi -i "testsrc2=size=1280x720:rate=30:duration=$DUR" -vf "noise=alls=12:allf=t" \
  -c:v libx264 -preset ultrafast -crf 16 -pix_fmt yuv420p "$OUT/src.mp4"
hls() { # tên, giây mỗi mảnh, bitrate, khung hình
  ffmpeg -v error -y -i "$OUT/src.mp4" -vf "scale=$4" -c:v libx264 -preset veryfast -pix_fmt yuv420p \
    -b:v "$3" -maxrate "$3" -bufsize "$3" -g $((30*$2)) -keyint_min $((30*$2)) -sc_threshold 0 \
    -f hls -hls_time "$2" -hls_playlist_type vod -hls_segment_type fmp4 \
    -hls_segment_filename "$OUT/$1/segment_%05d.m4s" "$OUT/$1/index.m3u8"
}
hls main6 6 2500k 1280:720
hls main2 2 2500k 1280:720
hls proxy 1 150k 256:144
rm "$OUT/src.mp4"
du -sb "$OUT"/main6 "$OUT"/main2 "$OUT"/proxy
