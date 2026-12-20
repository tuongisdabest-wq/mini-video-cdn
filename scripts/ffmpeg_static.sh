#!/usr/bin/env bash
# Cài ffmpeg + ffprobe NHANH cho job bchunks/bmerge (apt update + install tốn ~30s mỗi máy trên runner).
# Thứ tự: (1) bản tĩnh đã cất trong release 'tools' của chính repo (cùng trung tâm dữ liệu GitHub, nhanh, ghim phiên bản);
#         (2) chưa có thì tải bản BtbN, cất lại vào release 'tools' cho các lần sau (cố gắng hết sức, lỗi cũng không sao);
#         (3) lỗi hết thì apt như cũ. Đo trên runner: tải 0,9s + giải nén 3,7s, tốc độ mã hóa x264 ngang bản apt (+2%).
# Kết quả: ffmpeg/ffprobe nằm trong PATH của các bước sau (qua GITHUB_PATH). Muốn đổi bản: xóa asset trong release 'tools'.
set -u
TAG="${FFMPEG_TAG:-tools}"
ASSET="ffmpeg-static-linux64.tar.xz"
DEST="${FFMPEG_DIR:-$HOME/ffs}"
BTBN="${FFMPEG_URL:-https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-linux64-gpl.tar.xz}"
T0=$(date +%s)

use_dir() {   # $1 = thư mục chứa ffmpeg/ffprobe
  [ -x "$1/ffmpeg" ] && [ -x "$1/ffprobe" ] || return 1
  "$1/ffmpeg" -hide_banner -version >/dev/null 2>&1 || return 1
  "$1/ffmpeg" -hide_banner -encoders 2>/dev/null | grep -q libx264 || return 1
  echo "$1" >> "${GITHUB_PATH:-/dev/null}"
  export PATH="$1:$PATH"
  return 0
}

unpack() {   # $1 = file .tar.xz
  rm -rf "$DEST" && mkdir -p "$DEST" && tar -xJf "$1" -C "$DEST" --strip-components=1 && use_dir "$DEST/bin"
}

fallback_apt() {
  echo "::warning::Không dùng được ffmpeg tĩnh, cài bằng apt"
  sudo apt-get update -qq && sudo apt-get install -y -qq ffmpeg
}

if gh release download "$TAG" -p "$ASSET" -D /tmp --clobber >/dev/null 2>&1 && unpack "/tmp/$ASSET"; then
  echo "ffmpeg tĩnh từ release '$TAG' sau $(( $(date +%s) - T0 ))s"
elif curl -fsSL --retry 3 -o /tmp/ff.tar.xz "$BTBN" && unpack /tmp/ff.tar.xz; then
  echo "ffmpeg tĩnh (BtbN) sau $(( $(date +%s) - T0 ))s; cất vào release '$TAG' cho các lần sau"
  ( gh release view "$TAG" >/dev/null 2>&1 || gh release create "$TAG" --prerelease --notes "Cong cu: ffmpeg tinh cho job CI" >/dev/null 2>&1
    cp /tmp/ff.tar.xz "/tmp/$ASSET" && gh release upload "$TAG" "/tmp/$ASSET" --clobber >/dev/null 2>&1 ) || true
else
  fallback_apt
fi
ffmpeg -version | head -1
