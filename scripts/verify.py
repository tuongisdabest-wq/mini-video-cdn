#!/usr/bin/env python3
"""Kiểm tra URL công khai sau khi deploy:  verify.py https://ten.pages.dev [video_id]"""
import json, os, subprocess, sys, time, urllib.error, urllib.request
from pathlib import Path
from urllib.parse import urljoin

def get(url, rng=None):
    h = {"User-Agent": "vcdn-verify/1"}
    if rng:
        h["Range"] = rng
    with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=30) as r:
        return r.status, r.headers, r.read()

def wait(url, tries=30):
    for i in range(tries):
        try:
            st, h, body = get(url)
            if body.startswith(b"#EXTM3U"):
                return st, h, body
        except urllib.error.URLError as e:
            print("chờ:", e)
        time.sleep(5)
    sys.exit(f"Không tải được playlist: {url}")

def first_uri(body):
    return [l for l in body.decode().splitlines() if l and not l.startswith("#")][-1]

def main():
    base = sys.argv[1].rstrip("/") + "/"
    videos = json.loads(Path("site/catalog/index.json").read_text())["videos"]
    vid = sys.argv[2] if len(sys.argv) > 2 and sys.argv[2] else next(iter(videos), None)
    if not vid:
        print("Không còn video nào để kiểm tra")
        return
    master = urljoin(base, videos[vid]["master"])
    _, mh, mbody = wait(master)
    variant = urljoin(master, first_uri(mbody))
    _, vh, vbody = wait(variant)
    seg = urljoin(variant, first_uri(vbody))
    st, sh, sbody = get(seg)
    if st != 200 or sbody[:1] != b"\x47":   # byte đồng bộ của MPEG-TS
        sys.exit(f"Segment không hợp lệ: HTTP {st}")
    rst, *_ = get(seg, "bytes=0-1023")
    # Giải mã trọn vẹn mọi mức chất lượng, đọc từ URL công khai
    ok = subprocess.run(["ffmpeg", "-v", "error", "-xerror", "-i", master, "-map", "0", "-f", "null", "-"]).returncode == 0
    lines = [f"## Kiểm tra công khai: {'ĐẠT' if ok else 'LỖI'}", "",
             f"- Trình phát: {base}", f"- HLS: {master}",
             f"- Content-Type playlist: `{mh.get('content-type')}`",
             f"- Content-Type segment: `{sh.get('content-type')}`",
             "- Content-Type: " + ("ĐÚNG" if "mpegurl" in (mh.get("content-type") or "").lower()
                                  and "video/mp2t" in (sh.get("content-type") or "").lower() else "CẢNH BÁO, sai kiểu"),
             f"- Cache-Control segment: `{sh.get('cache-control')}`",
             f"- Range: HTTP {rst} ({'hỗ trợ' if rst == 206 else 'không hỗ trợ'})"]
    print("\n".join(lines))
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a").write("\n".join(lines) + "\n")
    if not ok:
        sys.exit(1)

if __name__ == "__main__":
    main()
