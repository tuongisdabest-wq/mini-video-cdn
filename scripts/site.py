#!/usr/bin/env python3
"""pack: đóng gói 1 video đã chuyển mã. build: dựng lại toàn bộ site từ các gói."""
import argparse, json, os, shutil, sys, tarfile
from pathlib import Path

MAX_FILE = 25 * 1024 * 1024   # giới hạn Cloudflare Pages
MAX_FILES = 20000             # giới hạn Cloudflare Pages Free

def pack(video_id, version, work, out):
    work = Path(work)
    meta = json.loads((work / "meta.json").read_text())
    meta.update(id=video_id, version=version)
    (work / "meta.json").write_text(json.dumps(meta))
    with tarfile.open(out, "w") as t:
        t.add(work / "meta.json", "meta.json")
        t.add(work / "hls", "hls")

def build(store, web, site, max_mb):
    site = Path(site)
    shutil.rmtree(site, ignore_errors=True)
    shutil.copytree(web, site)
    videos = {}
    for tar in sorted(Path(store).glob("*.tar")):
        tmp = site.parent / "unpack"
        shutil.rmtree(tmp, ignore_errors=True)
        with tarfile.open(tar) as t:
            t.extractall(tmp, filter="data")
        meta = json.loads((tmp / "meta.json").read_text())
        rel = f"videos/{meta['id']}/{meta['version']}"
        (site / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.move(tmp / "hls", site / rel)
        shutil.rmtree(tmp)
        videos[meta["id"]] = {"status": "ready", "master": f"{rel}/master.m3u8",
                              "duration": meta["duration"], "renditions": meta["renditions"]}
    (site / "catalog").mkdir(exist_ok=True)
    (site / "catalog/index.json").write_text(json.dumps({"videos": videos}, indent=1))

    files = [p for p in site.rglob("*") if p.is_file()]
    total = sum(p.stat().st_size for p in files)
    big = [str(p) for p in files if p.stat().st_size > MAX_FILE]
    if big:
        sys.exit(f"File vượt 25 MiB: {big[:3]}")
    if len(files) > MAX_FILES:
        sys.exit(f"{len(files)} file, vượt {MAX_FILES}")
    if total > max_mb * 1e6:
        sys.exit(f"Site {total/1e6:.0f} MB, vượt ngưỡng {max_mb:.0f} MB")
    print(f"Site: {len(videos)} video, {len(files)} file, {total/1e6:.1f} MB")

def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pack")
    for n in ("video_id", "version", "work", "out"):
        p.add_argument(n)
    sub.add_parser("build")
    a = ap.parse_args()
    if a.cmd == "pack":
        pack(a.video_id, a.version, a.work, a.out)
    else:
        build("work/store", "web", "site", float(os.environ.get("MAX_SITE_MB") or 900))

if __name__ == "__main__":
    main()
