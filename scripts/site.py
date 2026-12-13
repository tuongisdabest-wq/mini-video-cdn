#!/usr/bin/env python3
"""fetch: kiểm tra quá tải rồi tải kho gói. pack: đóng gói (tự chia phần). build: dựng site.
publish: cập nhật kho gói sau khi deploy."""
import argparse, json, os, re, shutil, subprocess, sys, tarfile
from pathlib import Path
from transcode import pick, probe

MAX_FILE = 25 * 1024 * 1024   # giới hạn Cloudflare Pages
MAX_FILES = 20000             # giới hạn Cloudflare Pages Free
PART = int(os.environ.get("PART_BYTES") or 1_900_000_000)     # GitHub Release: mỗi file phải dưới 2 GiB
RESERVE = int(os.environ.get("RESERVE_BYTES") or 2_000_000_000)  # đĩa dự phòng
# tên gói: <id>.<run>-<lần>.<i>of<n>.tar ; gói cũ: <id>.tar
NAME = re.compile(r"^([a-z0-9-]+)(?:\.(\d+)-(\d+)\.(\d+)of(\d+))?\.tar$")

def groups(names):
    """{id: (phiên bản, [tên phần theo thứ tự])} - lấy bản mới nhất có ĐỦ phần."""
    found = {}
    for name in names:
        m = NAME.match(name)
        if m:
            vid, run, att, i, n = m.groups()
            key = (vid, (int(run or 0), int(att or 0)), int(n or 1))
            found.setdefault(key, {})[int(i or 1)] = name
    best = {}
    for (vid, ver, n), parts in sorted(found.items()):
        if len(parts) == n:
            best[vid] = (ver, [parts[i] for i in range(1, n + 1)])
    return best

def gh(*args):
    return subprocess.check_output(["gh", "release", *args], text=True)

def assets(tag):
    return {a["name"]: a["size"] for a in json.loads(gh("view", tag, "--json", "assets"))["assets"]}

def free():
    return int(os.environ.get("FREE_BYTES") or shutil.disk_usage(".").free)

def gb(n):
    return f"{n/1e9:.2f} GB"

def fail(msg):
    print(f"::error::{msg}")
    sys.exit(1)

def fetch():
    action, vid = os.environ["ACTION"], os.environ.get("VIDEO_ID", "")
    store = Path("work/store")
    store.mkdir(parents=True, exist_ok=True)
    have = assets("hls-store")
    best = groups(have)
    if action == "delete" and not any(NAME.match(n) and NAME.match(n)[1] == vid for n in have):
        fail(f"Không có video '{vid}' trong kho")
    # không tải gói sắp xoá / sắp thay
    keep = {k: v[1] for k, v in best.items() if not (action != "redeploy" and k == vid)}
    sizes = [sum(have[n] for n in parts) for parts in keep.values()]
    old, overlap = sum(sizes), min(max(sizes, default=0), PART)
    new = 0
    if action == "add":
        if os.environ.get("SOURCE_URL"):   # file đã được tải sẵn từ Google Drive
            if not Path("work/input.mp4").exists():
                fail("Chưa có work/input.mp4 (bước tải từ link bị lỗi?)")
            if RESERVE > free():
                fail(f"Quá tải đĩa: sau khi tải file gốc chỉ còn {gb(free())}. Hãy nén hoặc cắt video.")
        else:
            name = os.environ["SOURCE_FILE"]
            src = assets("source").get(name)
            if src is None:
                fail(f"Không thấy '{name}' trong release 'source'")
            if src + RESERVE > free():
                fail(f"Quá tải đĩa: file gốc {gb(src)}, đĩa trống {gb(free())}. Hãy nén hoặc cắt video.")
            gh("download", "source", "-p", name, "-O", "work/input.mp4")
        info = probe("work/input.mp4")
        v = next((s for s in info["streams"] if s["codec_type"] == "video"), None)
        if not v:
            fail("File không có luồng video")
        ladder = pick(min(v["width"], v["height"]), int(os.environ.get("MAX_HEIGHT") or 1080))
        dur = float(info["format"]["duration"])
        if os.environ.get("MODE") == "multi":
            kbps = sum(r[3] + r[4] for r in ladder)
            new = int(dur * kbps * 1000 / 8 * 1.05)
        else:  # auto: cắt nhanh (dung lượng ≈ file gốc) hoặc mã hóa 1 mức cao nhất
            top = ladder[-1]
            new = int(max(dur * (top[3] + top[4]) * 1000 / 8 * 1.05, Path("work/input.mp4").stat().st_size * 1.06))
    avail = free()
    need = old + 2 * new + overlap + RESERVE
    auto = max(avail - new - overlap - RESERVE, 0)
    user = os.environ.get("MAX_SITE_MB")
    limit = int(float(user) * 1e6) if user else auto
    print(f"Kho cũ {gb(old)}, video mới (ước tính tối đa) {gb(new)}, đĩa trống {gb(avail)}, trần site {gb(limit)}")
    hint = "Hãy xoá bớt video, chọn max_height=720 hoặc dùng video ngắn hơn."
    if need > avail:
        fail(f"Quá tải đĩa: cần {gb(need)}, chỉ còn {gb(avail)}. {hint}")
    if action != "delete" and old + new > limit:
        fail(f"Quá tải site: cần {gb(old + new)}, trần {gb(limit)}. {hint}")
    Path("work/limit").write_text(str(limit))
    names = [n for parts in keep.values() for n in parts]
    if names:
        gh("download", "hls-store", "-D", str(store), *[x for n in names for x in ("-p", n)])

def split(path, prefix):
    """Cắt từ cuối file rồi truncate, chỉ tốn thêm tối đa 1 phần trên đĩa."""
    size = path.stat().st_size
    n = max(1, -(-size // PART))
    for i in range(n, 1, -1):
        start = (i - 1) * PART
        with open(path, "r+b") as f, open(f"{prefix}.{i}of{n}.tar", "wb") as out:
            f.seek(start)
            while chunk := f.read(1 << 20):
                out.write(chunk)
            f.truncate(start)
    path.rename(f"{prefix}.1of{n}.tar")

class Parts:
    """Đọc nối tiếp các phần như một file; xoá phần đã đọc xong nếu được."""
    def __init__(self, paths, delete):
        self.paths, self.delete, self.f, self.cur = list(paths), delete, None, None
    def read(self, size):
        while True:
            if not self.f:
                if not self.paths:
                    return b""
                self.cur = self.paths.pop(0)
                self.f = open(self.cur, "rb")
            data = self.f.read(size)
            if data:
                return data
            self.f.close()
            self.f = None
            if self.delete:
                self.cur.unlink()

def publish():
    action, vid = os.environ["ACTION"], os.environ.get("VIDEO_ID", "")
    if action == "redeploy":
        return
    old = [n for n in assets("hls-store") if NAME.match(n) and NAME.match(n)[1] == vid]
    new = []
    if action == "add":  # tải bản mới lên đủ rồi mới xoá bản cũ
        new = sorted(p for p in Path("work/store").glob("*.tar") if NAME.match(p.name)[1] == vid)
        for p in new:
            gh("upload", "hls-store", str(p), "--clobber")
    for n in old:
        if n not in {p.name for p in new}:
            gh("delete-asset", "hls-store", n, "-y")


def pack(video_id, version, work, out):
    work = Path(work)
    meta = json.loads((work / "meta.json").read_text())
    meta.update(id=video_id, version=version)
    (work / "meta.json").write_text(json.dumps(meta))
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.parent / "packing"
    with tarfile.open(tmp, "w") as t:
        t.add(work / "meta.json", "meta.json")
        t.add(work / "hls", "hls")
    if os.environ.get("GITHUB_ACTIONS"):  # giải phóng đĩa
        shutil.rmtree(work / "hls")
        (work / "input.mp4").unlink(missing_ok=True)
    split(tmp, out.parent / f"{video_id}.{version}")

def build(store, web, site, max_bytes):
    site = Path(site)
    shutil.rmtree(site, ignore_errors=True)
    shutil.copytree(web, site)
    videos = {}
    names = [p.name for p in Path(store).glob("*.tar")]
    for vid, (_, parts) in sorted(groups(names).items()):
        tmp = site.parent / "unpack"
        shutil.rmtree(tmp, ignore_errors=True)
        # Trên CI: xoá phần đã đọc (trừ video mới vì còn phải upload)
        delete = bool(os.environ.get("GITHUB_ACTIONS")) and not (
            os.environ.get("ACTION") == "add" and vid == os.environ.get("VIDEO_ID"))
        with tarfile.open(fileobj=Parts([Path(store) / n for n in parts], delete), mode="r|") as t:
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
    if max_bytes is not None and total > max_bytes and os.environ.get("ACTION") != "delete":
        fail(f"Quá tải site: {total/1e6:.0f} MB, trần {max_bytes/1e6:.0f} MB")
    print(f"Site: {len(videos)} video, {len(files)} file, {total/1e6:.1f} MB")

def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pack")
    for n in ("video_id", "version", "work", "out"):
        p.add_argument(n)
    for n in ("build", "fetch", "publish"):
        sub.add_parser(n)
    a = ap.parse_args()
    if a.cmd == "pack":
        pack(a.video_id, a.version, a.work, a.out)
    elif a.cmd == "fetch":
        fetch()
    elif a.cmd == "publish":
        publish()
    else:
        f = Path("work/limit")
        build("work/store", "web", "site", int(f.read_text()) if f.exists() else None)

if __name__ == "__main__":
    main()
