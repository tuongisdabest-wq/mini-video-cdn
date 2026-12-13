#!/usr/bin/env python3
"""fetch: kiểm tra quá tải rồi tải kho gói. pack: đóng gói (tự chia phần). build: dựng site.
publish: cập nhật kho gói sau khi deploy."""
import argparse, json, os, re, shutil, subprocess, sys, tarfile, time, urllib.request
from pathlib import Path
import meta
from fastcut import Unsuitable, check
from hls import AUDIO_KBPS, LIMIT, SEG_TRY, BadInput, duration_of, main_video, tracks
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

STORE = re.compile(r"^hls-store(?:-(\d+))?$")
SITE_FILES = 19000   # chừa dự phòng dưới 20.000
MAX_SITES = 99       # 100 dự án Pages, 1 dành cho hub

def tag_of(n):
    return "hls-store" if n == 1 else f"hls-store-{n}"

def stores():
    """{số site: {tên asset: dung lượng}} của mọi kho gói."""
    tags = [r["tagName"] for r in json.loads(gh("list", "--limit", "1000", "--json", "tagName"))]
    return {int(m[1] or 1): assets(t) for t in tags if (m := STORE.match(t))}

def state(n, have):
    if "state.json" not in have:
        if groups(have):   # có phim mà mất state.json: dừng, không được lặng lẽ bỏ cả site
            fail(f"Site {n} có phim nhưng thiếu state.json. Chạy action=redeploy với site={n}.")
        return {}
    d = Path(f"work/state/{n}")
    d.mkdir(parents=True, exist_ok=True)
    gh("download", tag_of(n), "-p", "state.json", "-D", str(d), "--clobber")
    return json.loads((d / "state.json").read_text())

def choose(all_, vid, new, new_files, cap):
    """Video trùng tên ở lại site cũ; không thì site đầu tiên còn chỗ; hết chỗ thì mở site mới."""
    off = {int(x) for x in re.findall(r"\d+", os.environ.get("DISABLED_SITES") or "")}
    for n, have in sorted(all_.items()):
        best = groups(have)
        used = sum(have[p] for k, (_, ps) in best.items() if k != vid for p in ps)
        files = sum(v["files"] for k, v in state(n, have).items() if k != vid)
        fits = used + new <= cap and files + new_files <= SITE_FILES
        owner = next((s for s, h in all_.items() if vid in groups(h)), None)
        if owner == n:
            if not fits and used:
                fail(f"'{vid}' đã có ở site {n} nhưng bản mới không vừa. Xoá bản cũ trước.")
            return n
        if owner is None and n not in off and (fits or not best):   # site trống nhận cả video lớn hơn trần
            return n
    if any(vid in groups(h) for h in all_.values()):
        return next(s for s, h in sorted(all_.items()) if vid in groups(h))
    n = max(all_, default=0) + 1
    if n > MAX_SITES:
        fail(f"Đã hết {MAX_SITES} site. Xoá bớt phim hoặc tăng MAX_SITE_MB.")
    return n

def select(n, all_):
    tag, project = tag_of(n), f"{os.environ.get('PROJECT', 'vcdn')}-s{n}"
    if n not in all_:
        gh("create", tag, "--prerelease", "--notes", f"Kho goi HLS cua site {n}")
    os.environ.update(STORE_TAG=tag)
    if env := os.environ.get("GITHUB_ENV"):
        with open(env, "a") as f:
            f.write(f"STORE_TAG={tag}\nSITE_PROJECT={project}\n")
    print(f"Dùng site {n}: {project}")
    return all_.get(n, {})

def source():
    """Đưa file gốc về work/input.mp4 (đã tải từ Drive, hoặc lấy ở release 'source') và kiểm tra đĩa."""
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

def estimate_new():
    """Ước tính dung lượng và số file của video mới từ work/input.mp4. Trả về (new, new_files, fast)."""
    new = new_files = 0
    fast = False   # cắt nhanh: file gốc bị xoá sau khi cắt, chỉ cần thêm 1 lần dung lượng
    try:
        info = probe("work/input.mp4")
        dur = duration_of(info)
    except BadInput as e:
        fail(f"File nguồn hỏng hoặc không đọc được: {e}")
    v = main_video(info)
    if not v:
        fail("File không có luồng video")
    ladder = pick(min(v["width"], v["height"]), int(os.environ.get("MAX_HEIGHT") or 1080))
    t_audio, t_subs, _ = tracks(info)   # mỗi tiếng ≈ 192 kbps, mỗi phụ đề chỉ vài chục KB
    n_audio, n_sub = max(1, len(t_audio)), len(t_subs)
    if os.environ.get("MODE") == "multi":
        kbps = sum(r[3] for r in ladder) + AUDIO_KBPS * n_audio
        new = int(dur * kbps * 1000 / 8 * 1.05)
    else:  # auto: cắt nhanh (dung lượng ≈ file gốc) hoặc mã hóa 1 mức cao nhất
        top = ladder[-1]
        try:   # cắt nhanh được: dung lượng ≈ file gốc (cộng phần tiếng có thể mã hóa lại)
            check(info, int(os.environ.get("MAX_HEIGHT") or 1080))
            new = int(Path("work/input.mp4").stat().st_size * 1.06 + dur * 24000 * n_audio)
            fast = True
        except Unsuitable:   # sẽ mã hóa lại: lấy mức tối đa
            new = int(dur * (top[3] + AUDIO_KBPS * n_audio) * 1000 / 8 * 1.05)
        except BadInput as e:
            fail(f"File nguồn hỏng hoặc không đọc được: {e}")
    seg_len, n_video = 6, 1   # auto chỉ tạo 1 mức hình
    if os.environ.get("MODE") == "multi":
        n_video = len(ladder)
    elif fast:   # cùng cách chọn độ dài mảnh như fastcut.py
        avg = Path("work/input.mp4").stat().st_size / max(dur, 1)
        seg_len = next((x for x in SEG_TRY if avg * x * 1.5 <= LIMIT), SEG_TRY[-1])
    streams = n_video + n_audio
    # phụ đề chỉ có 1 file .vtt + 1 playlist, không chia mảnh
    new_files = (int(dur / seg_len) + 4) * streams + 2 * n_sub + 10
    print(f"Ước tính số file của video mới: {new_files} (mảnh {seg_len} giây)")
    return new, new_files, fast

def fetch():
    action, vid = os.environ["ACTION"], os.environ.get("VIDEO_ID", "")
    d = shutil.disk_usage(".")
    print(f"Đĩa runner (shutil.disk_usage '.', {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}): "
          f"tổng {gb(d.total)}, đã dùng {gb(d.used)}, trống {gb(d.free)}")
    store = Path("work/store")
    store.mkdir(parents=True, exist_ok=True)
    all_ = stores()
    new = new_files = 0
    fast = False   # cắt nhanh: file gốc bị xoá sau khi cắt, chỉ cần thêm 1 lần dung lượng
    staged = False   # gói đã được job mã hóa làm sẵn (work/store + work/estimate.json), máy này không có file gốc
    if action == "add":
        est = Path("work/estimate.json")
        if est.exists():
            d = json.loads(est.read_text())
            new, new_files, fast, staged = int(d["new"]), int(d["new_files"]), bool(d["fast"]), True
            print(f"Dùng ước tính của job mã hóa: {gb(new)}, {new_files} file")
        else:   # chạy cả quy trình trên một máy (cách cũ)
            source()
            new, new_files, fast = estimate_new()
    cap = int(float(os.environ.get("MAX_SITE_MB") or 5000) * 1e6)   # trần MỖI site
    if action == "add":
        n = choose(all_, vid, new, new_files, cap)
    elif action == "delete":
        n = next((s for s, h in all_.items() if vid in groups(h)), None)
        if n is None:
            fail(f"Không có video '{vid}' trong kho")
    else:
        n = int(os.environ.get("SITE") or 1)
    have = select(n, all_)
    # không tải gói sắp xoá / sắp thay
    keep = {k: v[1] for k, v in groups(have).items() if not (action != "redeploy" and k == vid)}
    sizes = [sum(have[p] for p in parts) for parts in keep.values()]
    old, overlap = sum(sizes), min(max(sizes, default=0), PART)
    avail = free()
    need = old + (1 if fast or staged else 2) * new + overlap + RESERVE   # staged: gói mới đã nằm trên đĩa, đã trừ khỏi chỗ trống
    limit = max(cap, int(new * 1.02)) if not old else cap
    print(f"Site cũ {gb(old)}, video mới (ước tính tối đa) {gb(new)}, đĩa trống {gb(avail)}, trần mỗi site {gb(limit)}")
    hint = "Hãy xoá bớt video, chọn max_height=720 hoặc dùng video ngắn hơn."
    if need > avail:
        fail(f"Quá tải đĩa: cần {gb(need)}, chỉ còn {gb(avail)}. {hint}")
    if action != "delete" and old + new > limit:
        fail(f"Quá tải site: cần {gb(old + new)}, trần {gb(limit)}. {hint}")
    Path("work/limit").write_text(str(limit))
    names = [n for parts in keep.values() for n in parts]
    if names:
        gh("download", tag_of(n), "-D", str(store), *[x for n in names for x in ("-p", n)])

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
    tag = os.environ["STORE_TAG"]
    old = [n for n in assets(tag) if NAME.match(n) and NAME.match(n)[1] == vid]
    new = []
    if action == "add":  # tải bản mới lên đủ rồi mới xoá bản cũ
        new = sorted(p for p in Path("work/store").glob("*.tar") if NAME.match(p.name)[1] == vid)
        for p in new:
            gh("upload", tag, str(p), "--clobber")
    for n in old:
        if n not in {p.name for p in new}:
            gh("delete-asset", tag, n, "-y")
    gh("upload", tag, "work/state.json", "--clobber")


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
    videos, stats = {}, {}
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
        own = [p for p in (site / rel).rglob("*") if p.is_file()]
        stats[meta["id"]] = {"files": len(own), "bytes": sum(p.stat().st_size for p in own),
                             "version": meta["version"], "duration": meta["duration"], "renditions": meta["renditions"]}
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
    (site.parent / "work").mkdir(exist_ok=True)
    (site.parent / "work/state.json").write_text(json.dumps(stats))
    print(f"Site: {len(videos)} video, {len(files)} file, {total/1e6:.1f} MB")

def subdomain(project):
    url = (f"https://api.cloudflare.com/client/v4/accounts/{os.environ['CLOUDFLARE_ACCOUNT_ID']}"
           f"/pages/projects/{project}")
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {os.environ['CLOUDFLARE_API_TOKEN']}"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)["result"]["subdomain"]

def catalog(sites=None):
    """Danh sách video của mọi site; nếu đưa sites thì ghi thêm số liệu từng site."""
    videos = {}
    for n, have in sorted(stores().items()):
        items = state(n, have)
        project = f"{os.environ['PROJECT']}-s{n}"
        host = subdomain(project) if items else None
        if sites is not None:
            cap = int(float(os.environ.get("MAX_SITE_MB") or 5000) * 1e6)
            used = sum(v.get("bytes", 0) for v in items.values())
            files = sum(v["files"] for v in items.values())
            ratio = max(used / cap, files / SITE_FILES)
            off = str(n) in re.findall(r"\d+", os.environ.get("DISABLED_SITES") or "")
            status = "disabled" if off else "full" if ratio >= 1 else "near_limit" if ratio >= 0.85 else "active"
            sites.append({"site": n, "project": project, "url": host and f"https://{host}", "status": status,
                          "bytes": used, "cap": cap, "files": files, "movies": len(items),
                          "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
        for vid, v in items.items():
            videos[vid] = {"status": "ready", "site": n, "duration": v["duration"], "renditions": v["renditions"],
                           "bytes": v.get("bytes"),
                           "master": f"https://{host}/videos/{vid}/{v['version']}/master.m3u8"}
    return videos

def hub():
    """Trang chính: một danh sách gộp video của mọi site, thêm tên, loại, thumbnail."""
    out = Path("hub")
    shutil.rmtree(out, ignore_errors=True)
    shutil.copytree("web", out)
    sites = []
    videos = catalog(sites)
    labels, have = meta.load(), meta.assets() or set()
    try:
        base = f"https://{subdomain(os.environ['PROJECT'])}/"
    except OSError:   # lần đầu, dự án chính chưa tồn tại
        base = ""
    (out / "thumbs").mkdir(exist_ok=True)
    for vid, v in videos.items():
        label = labels.get(vid, {})
        v.update(title=label.get("title", vid), category=label.get("category", "normal"),
                 added_at=label.get("added_at"))
        v.update({k: label[k] for k in ("group", "season", "episode", "cover") if k in label})
        if f"thumb-{vid}.jpg" in have:
            cached = Path("thumbcache") / f"{vid}.jpg"
            if not cached.exists() or vid == os.environ.get("VIDEO_ID"):
                cached.parent.mkdir(exist_ok=True)
                meta.gh("download", have[f"thumb-{vid}.jpg"], "-p", f"thumb-{vid}.jpg", "-O",
                        str(cached), "--clobber")
            shutil.copy(cached, out / "thumbs" / f"{vid}.jpg")
            v["thumb"] = f"{base}thumbs/{vid}.jpg"
    (out / "catalog/cat").mkdir(parents=True, exist_ok=True)
    def write(path, items):
        (out / path).write_text(json.dumps({"videos": items}, ensure_ascii=False, indent=1), encoding="utf-8")
    write("catalog/index.json", videos)
    (out / "catalog/sites.json").write_text(json.dumps({"sites": sites}))
    for cat in meta.CATS:
        write(f"catalog/cat/{cat}.json", {k: v for k, v in videos.items() if v["category"] == cat})
    print(f"Trang chính: {len(videos)} video")

def backfill():
    """Chụp bù ảnh cho phim cũ, đọc thẳng từ URL công khai (không tải .tar)."""
    have = meta.assets() or set()
    for vid, v in catalog().items():
        if f"thumb-{vid}.jpg" not in have and meta.capture(v["master"], v["duration"], "work/thumb.jpg"):
            meta.upload_thumb(vid, "work/thumb.jpg")
            print(f"Đã chụp: {vid}")

def thumb():
    info = probe("work/input.mp4")
    meta.capture("work/input.mp4", float(info["format"]["duration"]), "work/thumb.jpg")

def label():
    action, vid = os.environ["ACTION"], os.environ["VIDEO_ID"]
    if action == "delete":
        meta.remove(vid)
        return
    if action == "relabel":
        known = {i for h in stores().values() for i in groups(h)}
        if missing := [i for i in meta.targets(vid) if i not in known]:
            fail(f"Không có video trong kho: {', '.join(missing[:5])}")
    meta.set_label(vid)
    if action == "add" and Path("work/thumb.jpg").exists():
        meta.upload_thumb(vid, "work/thumb.jpg")


# ----------------------------------------------------------------------------- kho tạm giữa job mã hóa và job deploy
STAGE = "hls-stage"   # không khớp STORE (hls-store*) và meta* nên không lẫn với kho thật

def stage_files(vid, ver):
    """Gói + thumbnail + ước tính của MỘT lần chạy, đặt tên <id>.<run>-<lần>.<đuôi> để lần chạy khác không đụng."""
    return Path("work/store").glob(f"{vid}.{ver}.*of*.tar"), Path(f"work/stage/{vid}.{ver}.thumb.jpg"), Path(f"work/stage/{vid}.{ver}.estimate.json")

def stage_up(vid, ver):
    parts, thumb_out, est_out = stage_files(vid, ver)
    parts = sorted(parts)
    if not parts:
        fail(f"Không thấy gói {vid}.{ver} trong work/store để đẩy lên kho tạm")
    try:
        gh("view", STAGE, "--json", "tagName")
    except subprocess.CalledProcessError:
        try:
            gh("create", STAGE, "--prerelease", "--notes", "Kho tam: goi vua ma hoa, cho job deploy")
        except subprocess.CalledProcessError:   # job khác vừa tạo xong trong lúc ta tạo
            gh("view", STAGE, "--json", "tagName")
    est_out.parent.mkdir(parents=True, exist_ok=True)
    cur = json.loads(Path("work/estimate.json").read_text())
    est_out.write_text(json.dumps(cur))
    for p in parts:
        gh("upload", STAGE, str(p), "--clobber")
    if Path("work/thumb.jpg").exists():
        shutil.copy("work/thumb.jpg", thumb_out)
        gh("upload", STAGE, str(thumb_out), "--clobber")
    gh("upload", STAGE, str(est_out), "--clobber")   # đẩy sau cùng: có file này nghĩa là gói đã đủ
    print(f"Đã đẩy {len(parts)} phần ({gb(sum(p.stat().st_size for p in parts))}) lên kho tạm")

def stage_down(vid, ver):
    have = assets(STAGE) if any(r["tagName"] == STAGE for r in json.loads(gh("list", "--limit", "1000", "--json", "tagName"))) else {}
    mine = {n: sz for n, sz in have.items() if n.startswith(f"{vid}.{ver}.")}
    est, thumb = f"{vid}.{ver}.estimate.json", f"{vid}.{ver}.thumb.jpg"
    if est not in mine:
        fail(f"Kho tạm không có gói {vid}.{ver} (đã dọn hoặc job mã hóa chưa xong). "
             "Nếu chạy lại riêng job deploy thì hãy chạy lại cả workflow.")
    names = [n for n in mine if NAME.match(n)]
    if vid not in groups(names):
        fail(f"Kho tạm thiếu phần của gói {vid}.{ver}")
    Path("work/store").mkdir(parents=True, exist_ok=True)
    Path("work/stage").mkdir(parents=True, exist_ok=True)
    for n in names:
        gh("download", STAGE, "-p", n, "-D", "work/store", "--clobber")
    gh("download", STAGE, "-p", est, "-D", "work/stage", "--clobber")
    shutil.copy(f"work/stage/{est}", "work/estimate.json")
    if thumb in mine:
        gh("download", STAGE, "-p", thumb, "-D", "work/stage", "--clobber")
        shutil.copy(f"work/stage/{thumb}", "work/thumb.jpg")
    print(f"Đã tải {len(names)} phần ({gb(sum(mine[n] for n in names))}) từ kho tạm")

def stage_clean(vid, ver):
    """Dọn kho tạm; không bao giờ làm hỏng job."""
    try:
        for n in [n for n in assets(STAGE) if n.startswith(f"{vid}.{ver}.")]:
            gh("delete-asset", STAGE, n, "-y")
    except Exception as e:   # noqa: BLE001
        print(f"::warning::Không dọn được kho tạm: {e}")

def estimate_cmd():
    source()
    new, new_files, fast = estimate_new()
    Path("work/estimate.json").write_text(json.dumps({"new": new, "new_files": new_files, "fast": fast}))

def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pack")
    for n in ("video_id", "version", "work", "out"):
        p.add_argument(n)
    for n in ("build", "fetch", "publish", "hub", "thumb", "label", "backfill", "estimate"):
        sub.add_parser(n)
    for n in ("stage-up", "stage-down", "stage-clean"):
        q = sub.add_parser(n)
        q.add_argument("video_id")
        q.add_argument("version")
    a = ap.parse_args()
    if a.cmd == "pack":
        pack(a.video_id, a.version, a.work, a.out)
    elif a.cmd == "fetch":
        fetch()
    elif a.cmd == "estimate":
        estimate_cmd()
    elif a.cmd in ("stage-up", "stage-down", "stage-clean"):
        {"stage-up": stage_up, "stage-down": stage_down, "stage-clean": stage_clean}[a.cmd](a.video_id, a.version)
    elif a.cmd in ("hub", "thumb", "label", "backfill"):
        {"hub": hub, "thumb": thumb, "label": label, "backfill": backfill}[a.cmd]()
    elif a.cmd == "publish":
        publish()
    else:
        f = Path("work/limit")
        build("work/store", "web", "site", int(f.read_text()) if f.exists() else None)

if __name__ == "__main__":
    main()
