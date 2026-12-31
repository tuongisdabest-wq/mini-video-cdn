#!/usr/bin/env python3
"""claim: gom các gói đã mã hóa xong thành một lô deploy. fetch: kiểm tra quá tải rồi tải kho gói.
pack: đóng gói (tự chia phần). build: dựng site. publish: cập nhật kho gói sau khi deploy.
plan-repack / repack-prepare: đóng gói lại phim cũ (gộp tiếng, mảnh nhỏ) không mã hóa lại.
Cùng đường đi đó, khi có SUB_OPS thì xóa/thêm phụ đề của phim (scripts/subedit.py)."""
import argparse, contextlib, json, os, re, shutil, subprocess, sys, tarfile, threading, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import coord
import meta
import pagesdeploy
import registry
from fastcut import Unsuitable, check
import preview
from hls import AUDIO_KBPS, LIMIT, MUX_AUDIO, SEG_TRY, BadInput, duration_of, main_video, pick_seg, tracks
from transcode import cap_kbps, pick, probe
from smartroute import video_mbps

MAX_FILE = 25 * 1024 * 1024   # giới hạn Cloudflare Pages
MAX_FILES = 20000             # giới hạn Cloudflare Pages Free
PART = int(os.environ.get("PART_BYTES") or 400_000_000)       # GitHub Release: mỗi file phải dưới 2 GiB. Nhỏ thì nhiều phần => đẩy/tải song song nhiều luồng (đo: 2 luồng ~66 MB/s, 8 luồng ~177 MB/s); gói cũ phần to vẫn đọc bình thường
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

ADD_LIKE = ("add", "repack")   # hành động đưa gói mới vào site
SUB_OPS = os.environ.get("SUB_OPS") or ""   # repack kiểu "sửa phụ đề" (xóa/thêm sub từ dashboard), xem scripts/subedit.py

GH_STAT, GH_LOCK = {}, threading.Lock()   # {lệnh: [số lần, tổng giây]}

def gh(*args):
    t0 = time.time()
    try:
        return subprocess.check_output(["gh", "release", *args], text=True)
    finally:
        with GH_LOCK:
            s = GH_STAT.setdefault(args[0], [0, 0.0])
            s[0] += 1
            s[1] += time.time() - t0

@contextlib.contextmanager
def timed(label):
    t0 = time.time()
    try:
        yield
    finally:
        print(f"ĐO {label}: {time.time() - t0:.1f}s", flush=True)

def gh_report(cmd, t0):
    """Giây của từng lệnh là CỘNG DỒN: chạy song song thì có thể lớn hơn thời gian thật."""
    if GH_STAT:
        detail = ", ".join(f"{k} {n} lần {s:.1f}s" for k, (n, s) in sorted(GH_STAT.items()))
        print(f"ĐO gh ({cmd}, cả lệnh {time.time() - t0:.1f}s): {detail}", flush=True)

def set_env(**kv):
    """Ghi biến cho các bước sau của job (GITHUB_ENV) và cho chính tiến trình này."""
    if env := os.environ.get("GITHUB_ENV"):
        with open(env, "a") as f:
            for k, v in kv.items():
                f.write(f"{k}={v}\n")
    os.environ.update({k: str(v) for k, v in kv.items()})

def batch_ids():
    return [i for i in (os.environ.get("BATCH_IDS") or "").split(",") if i]

def read_batch():
    f = Path("work/batch.json")
    return json.loads(f.read_text()) if f.exists() else None

def assets(tag):
    return {a["name"]: a["size"] for a in json.loads(gh("view", tag, "--json", "assets"))["assets"]}

def free():
    return int(os.environ.get("FREE_BYTES") or shutil.disk_usage(".").free)

def gb(n):
    return f"{n/1e9:.2f} GB"

def fail(msg):
    print(f"::error::{msg}")
    sys.exit(1)

def capacity(msg):
    """Lỗi hết chỗ (đĩa/site/file): đánh dấu để stage_fail KHÔNG tính vào số lần lỗi của gói, gói không bị kẹt kho tạm."""
    Path("work").mkdir(exist_ok=True)
    Path("work/capacity.flag").write_text(msg)
    fail(msg)

STORE = re.compile(r"^hls-store(?:-(\d+))?$")
SITE_FILES = 19000   # chừa dự phòng dưới 20.000
TEST_SITE = 99       # site cuối, dành riêng cho video test của HLS Segment Lab (cuta-NNN / cutb-NNN)
FLASH_SEG = float(os.environ.get("FLASH_SEG") or 2)   # độ dài mảnh HLS (giây) của đường chia đoạn song song (mode b / route flash); chunkenc.py dùng cùng biến
MAX_SITES = TEST_SITE - 1   # 100 dự án Pages: 1 hub + 1 site test + tối đa 98 site phim thật

def is_test(vid):
    return bool(re.fullmatch(r"cut[ab]-\d+", vid or ""))

def tag_of(n):
    return "hls-store" if n == 1 else f"hls-store-{n}"

def stores():
    """{số site: {tên asset: dung lượng}} của mọi kho gói."""
    tags = [r["tagName"] for r in json.loads(gh("list", "--limit", "1000", "--json", "tagName"))]
    found = [(int(m[1] or 1), t) for t in tags if (m := STORE.match(t))]
    with ThreadPoolExecutor(max_workers=8) as pool:   # mỗi site một lệnh gh: hỏi song song
        return dict(zip((n for n, _ in found), pool.map(assets, (t for _, t in found))))

def state(n, have):
    if "state.json" not in have:
        if groups(have):   # có phim mà mất state.json: dừng, không được lặng lẽ bỏ cả site
            fail(f"Site {n} có phim nhưng thiếu state.json. Chạy action=redeploy với site={n}.")
        return {}
    d = Path(f"work/state/{n}")
    d.mkdir(parents=True, exist_ok=True)
    gh("download", tag_of(n), "-p", "state.json", "-D", str(d), "--clobber")
    return json.loads((d / "state.json").read_text())

def avoid_sites():
    """Site không nên chọn cho phim MỚI: đang có lần deploy khác giữ khóa (D1), hoặc job này vừa giành khóa không được.
    Phim mới chưa thuộc site nào nên đăng ở site rảnh luôn, khỏi xếp hàng sau deploy khác. SPREAD_DEPLOY=false để tắt."""
    if os.environ.get("SPREAD_DEPLOY") == "false":
        return set()
    return coord.busy_sites() | {int(x) for x in re.findall(r"\d+", os.environ.get("AVOID_SITES") or "")}

def choose(all_, vid, new, new_files, cap):
    """Video trùng tên ở lại site cũ; không thì site đầu tiên còn chỗ VÀ đang rảnh; hết chỗ/đều bận thì mở site mới."""
    off = {int(x) for x in re.findall(r"\d+", os.environ.get("DISABLED_SITES") or "")}
    if is_test(vid):
        return TEST_SITE   # video test luôn ở site riêng, không đụng site phim thật
    has_owner = any(vid in groups(h) for h in all_.values())
    busy = set() if has_owner else avoid_sites()
    with ThreadPoolExecutor(max_workers=8) as pool:   # tải state.json của các site cùng lúc; lỗi chỉ ném ra khi vòng dưới dùng tới
        states = {n: pool.submit(state, n, have) for n, have in all_.items() if n != TEST_SITE}
    for n, have in sorted(all_.items()):
        if n == TEST_SITE:
            continue   # phim thật không bao giờ vào site test
        best = groups(have)
        used = sum(have[p] for k, (_, ps) in best.items() if k != vid for p in ps)
        files = sum(v["files"] for k, v in states[n].result().items() if k != vid)
        fits = used + new <= cap and files + new_files <= SITE_FILES
        owner = next((s for s, h in all_.items() if vid in groups(h)), None)
        if owner == n:
            if not fits and used:
                fail(f"'{vid}' đã có ở site {n} nhưng bản mới không vừa. Xoá bản cũ trước.")
            return n
        if owner is None and n not in off and n not in busy and (fits or not best):   # site trống nhận cả video lớn hơn trần
            return n
    if any(vid in groups(h) for h in all_.values()):
        return next(s for s, h in sorted(all_.items()) if vid in groups(h))
    # số site mới phải lớn hơn cả site đang bị khóa mà chưa có kho (lần deploy khác sắp tạo), kẻo hai job cùng mở một site
    n = max([k for k in all_ if k != TEST_SITE] + [b for b in busy if b != TEST_SITE], default=0) + 1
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
    if os.environ.get("HAS_SOURCE_URL") == "true":   # file đã được scripts/fetch.py tải sẵn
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
    if os.environ.get("CAP_MBPS") == "source":   # giữ bitrate gốc: đổi ra số để ước lượng dung lượng
        os.environ["CAP_MBPS"] = str(video_mbps(info, v, dur, "work/input.mp4") * 1.25 + 0.2)
    cap_auto = float(os.environ.get("CAP_MBPS") or 16) or 16
    ladder = pick(min(v["width"], v["height"]), rate=cap_kbps(cap_auto))   # một mức: giữ cỡ gốc, trần 1080p
    t_audio, t_subs, _ = tracks(info)   # mỗi tiếng ≈ 192 kbps, mỗi phụ đề chỉ vài chục KB
    n_audio, n_sub = max(1, len(t_audio)), len(t_subs)
    mode = os.environ.get("MODE")
    if mode in ("cut-a", "cut-b"):   # HLS Segment Lab: A = copy (≈ file gốc), B = encode lại, bị chặn bởi trần Mbps
        cap = float(os.environ.get("CAP_MBPS") or 8)
        new = int(Path("work/input.mp4").stat().st_size * 1.06) if mode == "cut-a" else int(dur * cap * 1e6 / 8 * 1.05)
        new += int(dur * 24000)   # tiếng
        fast = True
    elif mode == "b":   # mã hóa cách B song song (chunkenc.py): hình bị chặn bởi trần Mbps, thường nhỏ hơn nguồn
        cap = float(os.environ.get("CAP_MBPS") or 16)
        ceil_v = dur * cap_kbps(cap) * 1e3 / 8 * 1.05   # trần: mọi mảnh ở mức maxrate
        new = int(min(ceil_v, Path("work/input.mp4").stat().st_size * 1.3)) + int(dur * 24000 * n_audio)
        fast = True   # nguồn bị xóa sau khi xẻ đoạn
    else:  # auto: cắt nhanh (dung lượng ≈ file gốc) hoặc mã hóa 1 mức, trần CAP_MBPS
        top = ladder[-1]
        try:   # cắt nhanh được: dung lượng ≈ file gốc (cộng phần tiếng có thể mã hóa lại)
            check(info, 1080)
            if video_mbps(info, v, dur, "work/input.mp4") > cap_auto:   # hình nặng hơn trần: smartroute sẽ mã hóa lại
                raise Unsuitable("hình nặng hơn trần Mbps", "bitrate")
            new = int(Path("work/input.mp4").stat().st_size * 1.06 + dur * 24000 * n_audio)
            fast = True
        except Unsuitable:   # sẽ mã hóa lại: lấy mức tối đa
            new = int(dur * (top[3] + AUDIO_KBPS * n_audio) * 1000 / 8 * 1.05)
        except BadInput as e:
            fail(f"File nguồn hỏng hoặc không đọc được: {e}")
    seg_len, n_video, muxed = 6, 1, False   # auto chỉ tạo 1 mức hình
    if mode in ("cut-a", "cut-b"):   # mảnh 2 giây, tiếng gộp trong mảnh hình (seg_lab.py)
        seg_len, muxed = 2, True
    elif mode == "b":   # mảnh FLASH_SEG giây (chunkenc.py -> fastcut --seg), tiếng gộp nếu chỉ có 1 tiếng
        seg_len, muxed = FLASH_SEG, MUX_AUDIO and len(t_audio) == 1
    elif fast:   # cùng cách chọn độ dài mảnh và gộp tiếng như fastcut.py
        avg = Path("work/input.mp4").stat().st_size / max(dur, 1)
        seg_len = pick_seg(avg)
        muxed = MUX_AUDIO and len(t_audio) == 1
    streams = n_video + (0 if muxed else n_audio)
    # phụ đề chỉ có 1 file .vtt + 1 playlist, không chia mảnh
    new_files = (int(dur / seg_len) + 4) * streams + 2 * n_sub + 10
    flash_min = float(os.environ.get("SMART_FLASH_MIN") or 40)
    if mode == "auto" and dur >= flash_min * 60:
        # Smart route (chạy SAU bước này) có thể chọn flash: HLS mảnh FLASH_SEG giây, nhiều file hơn hẳn mảnh 6s ở trên.
        # Run thật: ước tính 3757 file, thực tế 11217 (3 luồng x 3735 mảnh) nên choose() xếp phim vào site đã gần đầy.
        # Lấy mức cao hơn của hai đường để chọn site không bao giờ thiếu chỗ.
        f_muxed = MUX_AUDIO and len(t_audio) == 1
        flash_files = (int(dur / FLASH_SEG) + 4) * (n_video + (0 if f_muxed else n_audio)) + 2 * n_sub + 10
        if flash_files > new_files:
            print(f"Dự phòng nếu smart route chọn flash (mảnh {FLASH_SEG:g} giây): {flash_files} file (đường cắt nhanh: {new_files})")
            new_files = flash_files
    print(f"Ước tính số file của video mới: {new_files} (mảnh {seg_len} giây{', tiếng gộp vào hình' if muxed else ''})")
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
    batch = read_batch() if action in ADD_LIKE else None   # nhiều phim gom một lần deploy
    ids = {i["id"] for i in batch["items"]} if batch else {vid}
    if batch:
        new, new_files, fast, staged = int(batch["new"]), int(batch["new_files"]), True, True
        print(f"Lô {len(ids)} phim: {gb(new)}, {new_files} file, site {batch['site']}")
    elif action == "add":
        est = Path("work/estimate.json")
        if est.exists():
            d = json.loads(est.read_text())
            new, new_files, fast, staged = int(d["new"]), int(d["new_files"]), bool(d["fast"]), True
            print(f"Dùng ước tính của job mã hóa: {gb(new)}, {new_files} file")
        else:   # chạy cả quy trình trên một máy (cách cũ)
            source()
            new, new_files, fast = estimate_new()
    cap = int(float(os.environ.get("MAX_SITE_MB") or 5000) * 1e6)   # trần MỖI site
    if batch:
        n = int(batch["site"])
    elif action == "add":
        n = choose(all_, vid, new, new_files, cap)
    elif action == "delete":
        n = next((s for s, h in all_.items() if vid in groups(h)), None)
        if n is None:
            fail(f"Không có video '{vid}' trong kho")
    else:
        n = int(os.environ.get("SITE") or 1)
    have = select(n, all_)
    # không tải gói sắp xoá / sắp thay
    keep = {k: v[1] for k, v in groups(have).items() if not (action != "redeploy" and k in ids)}
    sizes = [sum(have[p] for p in parts) for parts in keep.values()]
    old, overlap = sum(sizes), min(max(sizes, default=0), PART)
    avail = free()
    need = old + (1 if fast or staged else 2) * new + overlap + RESERVE   # staged: gói mới đã nằm trên đĩa, đã trừ khỏi chỗ trống
    limit = max(cap, int(new * 1.02)) if not old else cap
    print(f"Site cũ {gb(old)}, video mới (ước tính tối đa) {gb(new)}, đĩa trống {gb(avail)}, trần mỗi site {gb(limit)}")
    hint = "Hãy xoá bớt video cũ hoặc dùng video ngắn hơn."
    if need > avail:
        capacity(f"Quá tải đĩa: cần {gb(need)}, chỉ còn {gb(avail)}. {hint}")
    if action != "delete" and old + new > limit:
        capacity(f"Quá tải site: cần {gb(old + new)}, trần {gb(limit)}. {hint}")
    Path("work/limit").write_text(str(limit))
    names = [n for parts in keep.values() for n in parts]
    Path("work/fast.json").unlink(missing_ok=True)
    fast_ok = bool(names) and os.environ.get("FORCE_SLOW") != "true" and fast_plan(n, have, keep, ids, action)
    if fast_ok:   # deploy nhanh: không tải kho cũ, gộp manifest hash của phim cũ (state) + file mới
        Path("work/fast.json").write_text(json.dumps({"site": n, "keep": sorted(keep)}))
        print(f"Deploy nhanh: bỏ qua tải {len(names)} gói cũ ({gb(old)})")
        names = []
    set_env(FAST="true" if fast_ok else "false")
    if names:
        started = time.time()
        # Mạng GitHub thỉnh thoảng ngắt giữa chừng ("connection reset by peer"): thử lại, chỉ tải phần còn thiếu/dở dang
        for attempt in range(4):
            todo = [x for x in names if not (store / x).is_file() or (store / x).stat().st_size != have[x]]
            if not todo:
                break
            try:
                download_parallel(tag_of(n), store, todo)
            except subprocess.CalledProcessError:
                if attempt == 3:
                    raise
                print(f"Tải kho gói lỗi (lần {attempt + 1}/4), thử lại sau {10 * (attempt + 1)}s...", flush=True)
                time.sleep(10 * (attempt + 1))
        print(f"ĐO fetch: {len(names)} gói, {gb(old)} trong {time.time() - started:.1f}s")

def download_parallel(tag, dest, names, per_call=10, workers=4):
    """Tải nhiều gói cùng lúc (trước đây một lệnh gh tuần tự). Lỗi một nhóm thì ném lỗi, vòng thử lại ở fetch chỉ tải phần thiếu."""
    groups_ = [names[i:i + per_call] for i in range(0, len(names), per_call)]
    def one(g):
        gh("download", tag, "-D", str(dest), "--clobber", *[y for x in g for y in ("-p", x)])
    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(one, groups_))

def fast_plan(n, have, keep, ids, action):
    """Đường deploy nhanh chỉ khi MỌI phim còn lại của site đã có hash khớp phiên bản trong state.json + hashes.json.
    Thiếu gì thì trả False và đi đường cũ (tải kho, wrangler); sau lần đó site tự có đủ hash."""
    if action not in ("add", "repack", "delete") or not keep:
        return False
    try:
        pagesdeploy.new_hasher()
    except ImportError:
        print("::notice title=Deploy nhanh tắt::chưa cài blake3, dùng đường cũ")
        return False
    if "state.json" not in have or "hashes.json" not in have:
        print("Deploy nhanh tắt: site chưa có hashes.json (đường cũ lần này, lần sau sẽ nhanh)")
        return False
    try:
        st = state(n, have)
        d = Path(f"work/state/{n}")
        gh("download", tag_of(n), "-p", "hashes.json", "-D", str(d), "--clobber")
        hs = json.loads((d / "hashes.json").read_text())
    except (subprocess.CalledProcessError, ValueError, OSError) as e:
        print(f"::warning::Đọc hashes.json lỗi, dùng đường cũ: {e}")
        return False
    best = groups(have)
    if set(st) - set(ids) != set(keep):
        print(f"Deploy nhanh tắt: state.json lệch với kho gói ({sorted(set(st) - set(ids) ^ set(keep))[:5]})")
        return False
    for k in keep:
        ver = best[k][0]
        h = hs.get(k) or {}
        sv, hv = st[k].get("version"), h.get("version")
        # state.json và hashes.json do CÙNG một lần build ghi nên phải trùng phiên bản. Gói kiểu cũ (<id>.tar, ver 0-0)
        # không mang số run nên không so với tên gói; phim mới hơn thì so thêm.
        if sv != hv or not h.get("files") or (tuple(ver) != (0, 0) and sv != f"{ver[0]}-{ver[1]}"):
            print(f"Deploy nhanh tắt: '{k}' không khớp (state {sv!r}, hash {hv!r}, gói {ver}, {len(h.get('files') or {})} hash)")
            return False
    return True

def hash_tree(root):
    """{"/đường/dẫn": hash} của mọi file trong root, cùng cách băm với wrangler (scripts/pagesdeploy.py)."""
    pagesdeploy.new_hasher()   # ImportError nếu thiếu blake3
    items = list(pagesdeploy.walk(root))
    with ThreadPoolExecutor(max_workers=4) as pool:
        hs = list(pool.map(lambda it: pagesdeploy.file_hash(it[1]), items))
    return {"/" + rel: h for (rel, _), h in zip(items, hs)}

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
    action = os.environ["ACTION"]
    ids = batch_ids() or [os.environ.get("VIDEO_ID", "")]
    tag = os.environ["STORE_TAG"]
    have = assets(tag)
    uploads, deletes = [], []
    for vid in ids:
        old = [n for n in have if NAME.match(n) and NAME.match(n)[1] == vid]
        new = []
        if action in ADD_LIKE:   # tải bản mới lên đủ rồi mới xoá bản cũ
            new = sorted(p for p in Path("work/store").glob("*.tar") if NAME.match(p.name)[1] == vid)
            uploads += new
        deletes += [n for n in old if n not in {p.name for p in new}]
    for i in range(0, len(uploads), 8):
        gh("upload", tag, *[str(p) for p in uploads[i:i + 8]], "--clobber")
    for n in deletes:
        gh("delete-asset", tag, n, "-y")
    if Path("work/hashes.json").exists():   # trước state.json: lệch phiên bản thì fast_plan tự rơi về đường cũ
        gh("upload", tag, "work/hashes.json", "--clobber")
    gh("upload", tag, "work/state.json", "--clobber")
    stale_clean(ids, action)

def pack(video_id, version, work, out):
    work = Path(work)
    meta = json.loads((work / "meta.json").read_text())
    meta.update(id=video_id, version=version)
    (work / "meta.json").write_text(json.dumps(meta))
    preview.add(video_id, work / "hls")   # chỉ phim 0001; phải trước khi đếm file
    real = [p for p in (work / "hls").rglob("*") if p.is_file()]
    est = work / "estimate.json"
    if est.exists():   # thay ước tính bằng số THẬT (đếm trên cây HLS trước khi đóng gói)
        d = json.loads(est.read_text())
        d["est_new"], d["est_files"] = d.get("new"), d.get("new_files")
        d["new"] = sum(p.stat().st_size for p in real) + 1024 * len(real) + 4096   # + phần đệm của tar
        d["new_files"] = len(real)
        est.write_text(json.dumps(d))
        print(f"Số thật: {len(real)} file, {gb(d['new'])} (ước tính trước đó {d['est_files']} file)")
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.parent / "packing"
    with tarfile.open(tmp, "w") as t:
        t.add(work / "meta.json", "meta.json")
        t.add(work / "hls", "hls")
    if os.environ.get("GITHUB_ACTIONS") and os.environ.get("KEEP_HLS") != "true":  # giải phóng đĩa
        shutil.rmtree(work / "hls")   # KEEP_HLS=true: verify đang đọc song song, workflow tự xóa sau khi verify xong
        (work / "input.mp4").unlink(missing_ok=True)
    split(tmp, out.parent / f"{video_id}.{version}")

def build(store, web, site, max_bytes):
    site = Path(site)
    shutil.rmtree(site, ignore_errors=True)
    shutil.copytree(web, site)
    videos, stats = {}, {}
    names = [p.name for p in Path(store).glob("*.tar")]
    def unpack(item):
        vid, (_, parts) = item
        tmp = site.parent / f"unpack-{vid}"
        shutil.rmtree(tmp, ignore_errors=True)
        # Trên CI: xoá phần đã đọc (trừ video mới vì còn phải upload)
        keep_ids = set(batch_ids()) or {os.environ.get("VIDEO_ID")}
        delete = bool(os.environ.get("GITHUB_ACTIONS")) and not (
            os.environ.get("ACTION") in ADD_LIKE and vid in keep_ids)
        with tarfile.open(fileobj=Parts([Path(store) / n for n in parts], delete), mode="r|") as t:
            t.extractall(tmp, filter="data")
        meta = json.loads((tmp / "meta.json").read_text())
        rel = f"videos/{meta['id']}/{meta['version']}"
        (site / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.move(tmp / "hls", site / rel)
        own = [p for p in (site / rel).rglob("*") if p.is_file()]
        stats[meta["id"]] = {"files": len(own), "bytes": sum(p.stat().st_size for p in own),
                             "version": meta["version"], "duration": meta["duration"], "renditions": meta["renditions"],
                             "muxed": bool(meta.get("muxed")), "segment": meta.get("segment")}
        shutil.rmtree(tmp)
        videos[meta["id"]] = {"status": "ready", "master": f"{rel}/master.m3u8",
                              "duration": meta["duration"], "renditions": meta["renditions"]}

    started = time.time()
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(unpack, sorted(groups(names).items())))
    built = set(stats)   # phim vừa giải nén (mới); phim cũ ở đường nhanh lấy từ state.json
    print(f"ĐO build: giải nén {len(built)} phim trong {time.time() - started:.1f}s")
    fast = os.environ.get("FAST") == "true" and Path("work/fast.json").exists()
    old_hashes = {}
    if fast:   # deploy nhanh: phim cũ không có trên đĩa, lấy số liệu từ state.json + hashes.json đã tải ở fetch
        info = json.loads(Path("work/fast.json").read_text())
        d = Path(f"work/state/{info['site']}")
        old_st, old_h = json.loads((d / "state.json").read_text()), json.loads((d / "hashes.json").read_text())
        for k in info["keep"]:
            if k in stats:
                continue
            v = old_st[k]
            stats[k] = v
            videos[k] = {"status": "ready", "master": f"videos/{k}/{v['version']}/master.m3u8",
                         "duration": v["duration"], "renditions": v["renditions"]}
            old_hashes[k] = old_h[k]
        print(f"Deploy nhanh: {len(old_hashes)} phim cũ lấy từ state.json (không giải nén)")
    videos, stats = dict(sorted(videos.items())), dict(sorted(stats.items()))
    (site / "catalog").mkdir(exist_ok=True)
    (site / "catalog/index.json").write_text(json.dumps({"videos": videos}, indent=1))

    files = [p for p in site.rglob("*") if p.is_file()]
    old_files = sum(stats[k]["files"] for k in old_hashes)
    total = sum(p.stat().st_size for p in files) + sum(stats[k].get("bytes", 0) for k in old_hashes)
    n_files = len(files) + old_files
    big = [str(p) for p in files if p.stat().st_size > MAX_FILE]
    if big:
        capacity(f"File vượt 25 MiB: {big[:3]}")
    if n_files > MAX_FILES:
        capacity(f"{n_files} file, vượt {MAX_FILES}")
    if max_bytes is not None and total > max_bytes and os.environ.get("ACTION") != "delete":
        capacity(f"Quá tải site: {total/1e6:.0f} MB, trần {max_bytes/1e6:.0f} MB")
    (site.parent / "work").mkdir(exist_ok=True)
    (site.parent / "work/state.json").write_text(json.dumps(stats))
    # hash từng file (cùng cách băm với wrangler): lưu vào hashes.json để lần deploy sau không phải tải kho cũ
    hashes_out = site.parent / "work/hashes.json"
    hashes_out.unlink(missing_ok=True)
    try:
        started = time.time()
        local = hash_tree(site)
        allh = dict(old_hashes)
        for k in sorted(built):
            ver = stats[k]["version"]
            pre = f"/videos/{k}/{ver}/"
            allh[k] = {"version": ver, "files": {x[len(pre):]: h for x, h in local.items() if x.startswith(pre)}}
        hashes_out.write_text(json.dumps(dict(sorted(allh.items()))))
        if fast:   # manifest của deploy nhanh: phim cũ (từ hash đã lưu) + mọi file đang có trên đĩa (web, catalog, phim mới)
            (site.parent / "work/manifest-old.json").write_text(json.dumps(
                {f"/videos/{k}/{h['version']}/{rel}": x for k, h in old_hashes.items() for rel, x in h["files"].items()}))
            (site.parent / "work/manifest-local.json").write_text(json.dumps(local))
        print(f"ĐO băm: {len(local)} file trong {time.time() - started:.1f}s")
    except Exception as e:   # noqa: BLE001 - đường cũ vẫn chạy được khi không băm được; đường nhanh thì phải dừng
        if fast:
            raise
        print(f"::warning::Không băm được file (thiếu blake3?): {e}. Lần sau vẫn đi đường cũ.")
    print(f"Site: {len(videos)} video, {n_files} file, {total/1e6:.1f} MB")

def subdomain(project):
    url = (f"https://api.cloudflare.com/client/v4/accounts/{os.environ['CLOUDFLARE_ACCOUNT_ID']}"
           f"/pages/projects/{project}")
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {os.environ['CLOUDFLARE_API_TOKEN']}"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)["result"]["subdomain"]

def catalog(sites=None):
    """Danh sách video của mọi site; nếu đưa sites thì ghi thêm số liệu từng site."""
    videos = {}
    def load(nh):   # mỗi site một luồng: thư mục work/state/<n> riêng nên không đụng nhau
        n, have = nh
        items = state(n, have)
        return n, items, (subdomain(f"{os.environ['PROJECT']}-s{n}") if items else None)
    with ThreadPoolExecutor(max_workers=8) as pool:
        loaded = list(pool.map(load, sorted(stores().items())))   # giữ thứ tự site; lỗi một site thì ném lỗi như trước
    for n, items, host in loaded:
        project = f"{os.environ['PROJECT']}-s{n}"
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
                           "bytes": v.get("bytes"), "muxed": v.get("muxed"),
                           "master": f"https://{host}/videos/{vid}/{v['version']}/master.m3u8"}
    return videos

def dash_post(url, data, ctype):
    """POST lên Worker dashboard bằng mật khẩu dashboard; lỗi mạng/5xx/429 thử lại, lỗi 4xx khác thì ném ngay."""
    req = urllib.request.Request(url, data=data, method="POST", headers={
        "Authorization": f"Bearer {os.environ['DASH_PASSWORD']}", "content-type": ctype, "User-Agent": "vcdn-runner"})
    for i in range(4):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except OSError as e:
            if i == 3 or getattr(e, "code", 500) < 429:
                raise
            time.sleep(2 ** i)

def sens_push(sens, thumbs, fresh):
    """Phim loại sensitive (nhãn 0001) không có trong trang công khai: danh sách và ảnh bìa đẩy vào kho riêng của dashboard.
    Trả về địa chỉ dashboard (để trang công khai hiện nút 0001), hoặc "" khi chưa cấu hình dashboard và cũng không có phim loại này.
    Có phim sensitive mà không đẩy được thì DỪNG, để không đăng phim ra trang công khai mà mất danh sách."""
    configured = os.environ.get("DASH_PASSWORD") and (os.environ.get("DASH_URL") or (
        os.environ.get("CLOUDFLARE_ACCOUNT_ID") and os.environ.get("CLOUDFLARE_API_TOKEN")))
    if not configured:
        if sens:
            fail("Có phim loại sensitive nhưng thiếu DASH_PASSWORD hoặc DASH_URL để cất vào dashboard. Dừng, không đăng ra trang công khai")
        return ""
    from fetch import dash_base
    base = dash_base()
    res = dash_post(f"{base}/api/runner/sens", json.dumps({"videos": sens, "fresh": sorted(fresh)}, ensure_ascii=False).encode(),
                    "application/json")
    for vid in res.get("need", []):   # ảnh còn thiếu (hoặc vừa đổi) trong kho riêng
        if vid in thumbs:
            dash_post(f"{base}/api/runner/sthumb/{vid}", Path(thumbs[vid]).read_bytes(), "image/jpeg")
    print(f"Kho riêng dashboard: {len(sens)} video, gửi {sum(1 for v in res.get('need', []) if v in thumbs)} ảnh")
    return base

def hub():
    """Trang chính: một danh sách gộp video của mọi site, thêm tên, loại, thumbnail."""
    out = Path("hub")
    shutil.rmtree(out, ignore_errors=True)
    shutil.copytree("web", out)
    sites = []
    for i in range(3):   # hub chạy ngoài khóa deploy: kho có thể đang được ghi
        try:
            sites.clear()
            videos = catalog(sites)
            break
        except (SystemExit, subprocess.CalledProcessError):
            if i == 2:
                raise
            time.sleep(20)
    labels, have = meta.load(), meta.assets() or set()
    try:
        base = f"https://{subdomain(os.environ['PROJECT'])}/"
    except OSError:   # lần đầu, dự án chính chưa tồn tại
        base = ""
    (out / "thumbs").mkdir(exist_ok=True)
    sthumbs = {}   # ảnh phim loại sensitive: KHÔNG vào trang công khai
    for vid, v in videos.items():
        label = labels.get(vid, {})
        v.update(title=label.get("title", vid), category=label.get("category", "normal"),
                 added_at=label.get("added_at"))
        v.pop("tmdb", None)   # để lệnh gỡ TMDB có hiệu lực
        v.update({k: label[k] for k in ("group", "season", "episode", "cover", "movie", "year", "tmdb") if k in label})
        if f"thumb-{vid}.jpg" in have:
            cached = Path("thumbcache") / f"{vid}.jpg"
            if not cached.exists() or vid == os.environ.get("VIDEO_ID") or vid in batch_ids():
                cached.parent.mkdir(exist_ok=True)
                meta.gh("download", have[f"thumb-{vid}.jpg"], "-p", f"thumb-{vid}.jpg", "-O",
                        str(cached), "--clobber")
            if v["category"] == "sensitive":
                sthumbs[vid] = cached
                v["sthumb"] = True
            else:
                shutil.copy(cached, out / "thumbs" / f"{vid}.jpg")
                v["thumb"] = f"{base}thumbs/{vid}.jpg"
    (out / "catalog/cat").mkdir(parents=True, exist_ok=True)
    def write(path, items):
        (out / path).write_text(json.dumps({"videos": items}, ensure_ascii=False, indent=1), encoding="utf-8")
    sens = {k: v for k, v in videos.items() if v["category"] == "sensitive"}
    public = {k: v for k, v in videos.items() if k not in sens}
    write("catalog/index.json", public)
    (out / "catalog/sites.json").write_text(json.dumps({"sites": sites}))
    for cat in meta.CATS:
        if cat != "sensitive":   # loại sensitive không có file công khai
            write(f"catalog/cat/{cat}.json", {k: v for k, v in public.items() if v["category"] == cat})
    fresh = ({os.environ.get("VIDEO_ID", "")} | set(batch_ids())) & set(sens)
    dash = sens_push(sens, sthumbs, fresh)   # phải xong trước khi trang công khai được deploy
    if dash:   # trang công khai chỉ cần địa chỉ này để hiện nút 0001 (đăng nhập bằng mật khẩu dashboard)
        (out / "catalog/cfg.json").write_text(json.dumps({"dash": dash}))
    print(f"Trang chính: {len(public)} video công khai, {len(sens)} video riêng (0001)")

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

def label_batch(batch):
    """Gắn nhãn và thumbnail cho cả lô: nhãn đọc từ file kèm của từng gói (ghi lúc mã hóa), lưu một lần."""
    labels, changed = meta.load(), False
    for it in batch["items"]:
        side = Path(f"work/stage/{it['id']}.{it['ver']}.label.json")
        if not side.exists():   # đóng gói lại: giữ nhãn cũ
            continue
        d = json.loads(side.read_text(encoding="utf-8"))
        try:
            opts = json.loads(d.get("album") or "{}")
        except ValueError:
            opts = {}
        meta.apply(labels, it["id"], opts if isinstance(opts, dict) else {}, d.get("title", ""),
                   d.get("category", ""), d.get("src_name", ""))
        changed = True
    if changed:
        meta.save(labels)
    for it in batch["items"]:
        jpg = Path(f"work/stage/{it['id']}.{it['ver']}.thumb.jpg")
        if jpg.exists():
            meta.upload_thumb(it["id"], jpg)

def label():
    action, vid = os.environ["ACTION"], os.environ["VIDEO_ID"]
    if action in ADD_LIKE and (batch := read_batch()):
        return label_batch(batch)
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
    if os.environ.get("BATCH_ID"):
        cur["batch"] = os.environ["BATCH_ID"]
    est_out.write_text(json.dumps(cur))
    ups = [str(p) for p in parts]
    if Path("work/thumb.jpg").exists():
        shutil.copy("work/thumb.jpg", thumb_out)
        ups.append(str(thumb_out))
    if os.environ.get("ACTION") == "add":   # nhãn của phim này, job deploy gom lô sẽ áp dụng
        label_out = Path(f"work/stage/{vid}.{ver}.label.json")
        if os.environ.get("FILE_INDEX"):   # đợt: tên riêng của file này
            os.environ["TITLE"] = registry.event_title(int(os.environ["FILE_INDEX"]))
        label_out.write_text(json.dumps({k: os.environ.get(v, "") for k, v in (
            ("title", "TITLE"), ("category", "CATEGORY"), ("album", "ALBUM"), ("src_name", "SRC_NAME"))},
            ensure_ascii=False), encoding="utf-8")
        ups.append(str(label_out))
    with ThreadPoolExecutor(max_workers=max(1, int(os.environ.get("STAGE_UP_WORKERS") or 8))) as pool:
        list(pool.map(lambda f: gh("upload", STAGE, f, "--clobber"), ups))   # lỗi một file thì ném lỗi, estimate.json chưa được đẩy
    gh("upload", STAGE, str(est_out), "--clobber")   # đẩy sau cùng: có file này nghĩa là gói đã đủ
    if os.environ.get("BATCH_ID"):   # chỉ báo ready khi gói đã nằm đủ trên kho tạm
        registry.report("ready", video_id=vid, output_ref=f"{vid}.{ver}", size_bytes=sum(p.stat().st_size for p in parts))
    coord.soft("ready", items=[{"id": vid, "ver": ver, "size": sum(p.stat().st_size for p in parts), "new": int(cur["new"]),
                                "new_files": int(cur["new_files"]), "batch": cur.get("batch", "")}])
    print(f"Đã đẩy {len(parts)} phần ({gb(sum(p.stat().st_size for p in parts))}) lên kho tạm")

def stage_down(vid, ver):
    batch = read_batch()
    if batch:   # tải gói + file kèm của cả lô (estimate.json đã tải lúc claim)
        Path("work/store").mkdir(parents=True, exist_ok=True)
        Path("work/stage").mkdir(parents=True, exist_ok=True)
        parts = [p for it in batch["items"] for p in it["parts"]]
        side = [n for it in batch["items"] for n in it["side"] if not EST.match(n)]
        t0 = time.time()
        with ThreadPoolExecutor(max_workers=max(1, int(os.environ.get("STAGE_DOWN_WORKERS") or 8))) as pool:
            list(pool.map(lambda p: gh("download", STAGE, "-p", p, "-D", "work/store", "--clobber"), parts))
        print(f"ĐO stage-down: {len(parts)} phần trong {time.time() - t0:.1f}s", flush=True)
        for i in range(0, len(side), 20):
            gh("download", STAGE, *[x for n in side[i:i + 20] for x in ("-p", n)], "-D", "work/stage", "--clobber")
        print(f"Đã tải lô {len(batch['items'])} phim, {len(parts)} phần từ kho tạm")
        return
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
    """Dọn kho tạm; không bao giờ làm hỏng job. Gói của phim khác trong lô mà CHƯA đăng thì giữ lại."""
    try:
        vers = [tuple(x.split(":", 1)) for x in (os.environ.get("BATCH_VERS") or "").split(",") if ":" in x]
        all_ = stores()
        have = assets(STAGE)
        for i, v in vers or [(vid, ver)]:
            if is_published(i, v, all_):
                for n in [n for n in have if n.startswith(f"{i}.{v}.")]:
                    gh("delete-asset", STAGE, n, "-y")
    except Exception as e:   # noqa: BLE001
        print(f"::warning::Không dọn được kho tạm: {e}")

# ----------------------------------------------------------------------------- gom lô: một lần deploy cho nhiều phim
EST = re.compile(r"^([a-z0-9-]+)\.(\d+-\d+)\.estimate\.json$")
BATCH_MAX = int(os.environ.get("BATCH_MAX") or 40)                  # tối đa số phim gom vào một lần deploy
BATCH_BYTES = int(os.environ.get("BATCH_BYTES") or 8_000_000_000)   # tổng dung lượng gói gom mỗi lần (đĩa runner)

def vt(ver):
    a, b = ver.split("-")
    return int(a), int(b)

def stage_assets():
    tags = {r["tagName"] for r in json.loads(gh("list", "--limit", "1000", "--json", "tagName"))}
    return assets(STAGE) if STAGE in tags else {}

def stage_entries(have):
    """Gói trong kho tạm đã ĐỦ (có estimate.json và đủ các phần); mỗi phim chỉ lấy lần chạy mới nhất; theo thứ tự run."""
    found = {}
    for name in have:
        m = EST.match(name)
        if not m:
            continue
        vid, ver = m.groups()
        mine = [n for n in have if n.startswith(f"{vid}.{ver}.")]
        got = groups([n for n in mine if NAME.match(n)]).get(vid)
        if not got or got[0] != vt(ver):
            continue
        e = {"id": vid, "ver": ver, "parts": got[1], "size": sum(have[p] for p in got[1]),
             "side": [n for n in mine if not NAME.match(n)]}
        if vid not in found or vt(ver) > vt(found[vid]["ver"]):
            found[vid] = e
    return sorted(found.values(), key=lambda e: (vt(e["ver"]), e["id"]))

def is_published(vid, ver, all_):
    return any(groups(h).get(vid, (None,))[0] == vt(ver) for h in all_.values())

def superseded(vid, ver, all_):
    """Kho đã có bản này hoặc bản mới hơn."""
    return any((g := groups(h).get(vid)) and g[0] >= vt(ver) for h in all_.values())

def fails(e):
    return max((int(m[1]) for n in e["side"] if (m := re.search(r"\.fail(\d+)\.json$", n))), default=0)

def stage_fail():
    """Deploy lỗi: đếm số lần cho từng gói chưa đăng. Gói lỗi 2 lần không bị lượt khác tự gom nữa.
    Lỗi hết chỗ (work/capacity.flag) không phải lỗi của gói: không đếm."""
    if Path("work/capacity.flag").exists():
        print("::notice title=Lỗi hết chỗ::không tính vào số lần lỗi của gói")
        return
    try:
        all_, entries = stores(), {(e["id"], e["ver"]): e for e in stage_entries(stage_assets())}
        for x in (os.environ.get("BATCH_VERS") or "").split(","):
            if ":" not in x:
                continue
            i, v = x.split(":", 1)
            if (i, v) in entries and not superseded(i, v, all_):
                f = Path(f"work/stage/{i}.{v}.fail{fails(entries[i, v]) + 1}.json")
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text("{}")
                gh("upload", STAGE, str(f), "--clobber")
    except Exception as e:   # noqa: BLE001
        print(f"::warning::Không ghi được dấu lỗi: {e}")

def stale_clean(ids, action):
    """Sau khi đăng/xoá: bỏ gói tạm CŨ HƠN để không bị đăng đè về sau."""
    try:
        have, run = stage_assets(), int(os.environ.get("GITHUB_RUN_ID") or 0)
        vers = dict(x.split(":", 1) for x in (os.environ.get("BATCH_VERS") or "").split(",") if ":" in x)
        for vid in ids:
            limit = (run, 0) if action == "delete" else vt(vers[vid]) if vid in vers else None
            if not limit:
                continue
            for n in have:
                m = re.match(rf"{re.escape(vid)}\.(\d+-\d+)\.", n)
                if m and vt(m[1]) < limit:
                    gh("delete-asset", STAGE, n, "-y")
    except Exception as e:   # noqa: BLE001
        print(f"::warning::Không dọn được gói cũ: {e}")

def registry_done():
    """Sau khi verify + publish thành công."""
    if bid := os.environ.get("BATCH_ID"):
        ids = set(batch_ids())
        rows = registry.call("get", batch_id=bid)["files"]
        registry.call("update", batch_id=bid, items=[
            {"file_id": r["file_id"], "status": "deployed"} for r in rows if r["video_id"] in ids])

def noop(why):
    print(f"::notice title=Không có gì để đăng::{why}")
    set_env(NOOP="true")

def claim(vid, ver):
    """Chạy khi đã giữ khóa deploy. Gom MỌI gói đã mã hóa xong (không chỉ của run này) vào một lần deploy;
    run nào xếp sau mà phim đã được đăng thì thoát ngay (NOOP)."""
    action = os.environ["ACTION"]
    with timed("claim: đọc kho gói"):
        all_ = stores()
    with timed("claim: đọc kho tạm"):
        entries = stage_entries(stage_assets())
    pending = [e for e in entries if not superseded(e["id"], e["ver"], all_)]
    owner = {i: s for s, h in all_.items() for i in groups(h)}
    if action == "add" and not os.environ.get("BATCH_ID"):
        bad = [e for e in pending if fails(e) >= 2 and e["id"] != vid]   # trước đây tải estimate rồi mới bỏ: tốn vài giây
        for e in bad:
            print(f"::warning::'{e['id']}' đã deploy lỗi 2 lần, giữ trong kho tạm, không tự gom")
        pending = [e for e in pending if e not in bad]
    Path("work/stage").mkdir(parents=True, exist_ok=True)
    names = [f"{e['id']}.{e['ver']}.estimate.json" for e in pending]
    for i in range(0, len(names), 20):
        gh("download", STAGE, *[x for n in names[i:i + 20] for x in ("-p", n)], "-D", "work/stage", "--clobber")
    est = {e["id"]: json.loads(Path(f"work/stage/{e['id']}.{e['ver']}.estimate.json").read_text()) for e in pending}
    if bid := os.environ.get("BATCH_ID"):
        return claim_batch(bid, all_, owner, pending, est)
    pending = [e for e in pending if not est[e["id"]].get("batch")]   # gói của đợt chỉ do đợt đó đăng
    prio = lambda e: bool(est[e["id"]].get("prio"))
    pending.sort(key=lambda e: 0 if prio(e) else 1)   # sắp ổn định: gói sửa sub đứng trước
    if action == "add":
        leader = next((e for e in pending if e["id"] == vid), None)
        if leader is None:
            if is_published(vid, ver, all_) or any(vid in groups(h) for h in all_.values()):
                return noop(f"'{vid}' đã được lần deploy trước đăng cùng lô")
            fail(f"Kho tạm không có gói {vid}.{ver} (đã dọn hoặc job mã hóa chưa xong). "
                 "Nếu chạy lại riêng job deploy thì hãy chạy lại cả workflow.")
    else:   # repack: dựng lại các phim của một site
        site = int(os.environ.get("SITE") or 1)
        # gói của chính run này luôn được đăng trước (trước đây có thể bị phim khác của run khác chiếm lô rồi bị bỏ lại kho tạm)
        leader = (next((e for e in pending if e["id"] == vid and owner.get(vid) == site), None)
                  or next((e for e in pending if owner.get(e["id"]) == site), None))
        if leader is None:
            return noop(f"không còn phim nào chờ đăng ở site {site}")
    cap = int(float(os.environ.get("MAX_SITE_MB") or 5000) * 1e6)
    off = {int(x) for x in re.findall(r"\d+", os.environ.get("DISABLED_SITES") or "")}
    L = est[leader["id"]]
    with timed("claim: chọn site"):
        n = choose(all_, leader["id"], int(L["new"]), int(L["new_files"]), cap) if action == "add" else site
    have_n = all_.get(n, {})
    here = {e["id"] for e in pending if owner.get(e["id"]) == n}   # phim của site này sẽ được thay: không tính vào chỗ đã dùng
    base_used = sum(have_n[x] for k, (_, ps) in groups(have_n).items() if k not in here for x in ps)
    base_files = sum(v["files"] for k, v in (state(n, have_n) if have_n else {}).items() if k not in here)
    batch, acc_new, acc_files, acc_bytes = [], 0, 0, 0
    for e in [leader] + [e for e in pending if e is not leader]:
        x = est[e["id"]]
        new, nf = int(x["new"]), int(x["new_files"])
        if e is not leader:
            o = owner.get(e["id"])
            if is_test(e["id"]) != is_test(leader["id"]):
                continue   # test và phim thật không chung một lần deploy (khác site)
            if fails(e) >= 2:
                print(f"::warning::'{e['id']}' đã deploy lỗi 2 lần, giữ trong kho tạm, không tự gom")
                continue
            if (len(batch) >= BATCH_MAX and not prio(e)) or acc_bytes + e["size"] > BATCH_BYTES:
                print(f"Lô đầy ({len(batch)}/{BATCH_MAX} phim): '{e['id']}' để lần deploy sau")
                continue
            if o is not None and o != n:
                continue   # phim của site khác: để lần deploy khác
            if o is None and n in off:
                continue
            if base_used + acc_new + new > cap or base_files + acc_files + nf > SITE_FILES:
                print(f"Lô đầy: '{e['id']}' để lần deploy sau")
                continue
        batch.append({"id": e["id"], "ver": e["ver"], "new": new, "new_files": nf, "parts": e["parts"],
                      "side": e["side"], "size": e["size"]})
        acc_new, acc_files, acc_bytes = acc_new + new, acc_files + nf, acc_bytes + e["size"]
    write_batch(n, leader["id"], batch, acc_new, acc_files, acc_bytes)

def coord_grant(batch):
    """Nhận phim của lô qua D1 (nguyên tử, bỏ phim người khác đã nhận). Chế độ thường: chỉ ghi nhận để theo dõi, giữ nguyên lô
    vì khóa chung vcdn-deploy đã chặn trùng. Chế độ song song: D1 lỗi thì dừng, phim bị nhận trước thì bỏ khỏi lô."""
    if not batch or not (coord.enabled() or coord.parallel()):
        if coord.parallel():
            fail("Chế độ song song cần D1 (secret DASH_PASSWORD và biến DASH_URL)")
        return batch
    me = coord.owner()
    items = [{"id": b["id"], "ver": b["ver"], "size": b["size"], "new": b["new"], "new_files": b["new_files"],
              "batch": os.environ.get("BATCH_ID", "")} for b in batch]
    try:
        coord.call("unclaim", owner=me)   # chọn lại lô thì nhả lần chọn trước
        granted = {(g["id"], g["ver"]) for g in coord.call("claim", owner=me, items=items)["granted"]}
    except Exception as e:   # noqa: BLE001
        if coord.parallel():
            fail(f"D1 điều phối lỗi, chưa đăng gì (gói vẫn ở kho tạm): {e}")
        print(f"::warning::D1 điều phối lỗi, bỏ qua (khóa chung vẫn bảo vệ): {e}")
        return batch
    if not coord.parallel():
        return batch
    skipped = [b["id"] for b in batch if (b["id"], b["ver"]) not in granted]
    if skipped:
        print(f"D1: {len(skipped)} phim đã có lần deploy khác nhận, bỏ khỏi lô: " + ", ".join(skipped[:12]))
    return [b for b in batch if (b["id"], b["ver"]) in granted]

def write_batch(n, leader, batch, new=None, files=None, size=None):
    with timed("claim: D1 nhận phim"):
        batch = coord_grant(batch)
    if not batch:
        return noop("mọi phim của lô đã có lần deploy khác nhận")
    new, files, size = (sum(b[k] for b in batch) for k in ("new", "new_files", "size"))
    leader = batch[0]["id"] if all(b["id"] != leader for b in batch) else leader
    Path("work/batch.json").write_text(json.dumps({"site": n, "leader": leader, "items": batch,
                                                   "new": new, "new_files": files}))
    set_env(NOOP="false", VIDEO_ID=leader, BATCH_IDS=",".join(b["id"] for b in batch),
            BATCH_VERS=",".join(f"{b['id']}:{b['ver']}" for b in batch))
    print(f"Lô {len(batch)} phim vào site {n} ({gb(size)}): " + ", ".join(b["id"] for b in batch[:12])
          + ("..." if len(batch) > 12 else ""))

def claim_batch(bid, all_, owner, pending, est):
    """Đợt có manifest: đăng đúng và đủ các file của đợt, một lần. RELEASE=true: bỏ qua file lỗi/thiếu."""
    release = os.environ.get("RELEASE") == "true"
    rows = registry.call("get", batch_id=bid)["files"]
    if not rows:
        fail(f"Không có manifest cho đợt {bid}")
    mine = [e for e in pending if est[e["id"]].get("batch") == bid]
    have = {f"{e['id']}.{e['ver']}" for e in mine}
    done, missing = [], []
    for r in rows:
        ref = r.get("output_ref")
        if r["status"] in ("ready", "deploying", "deployed") and ref and ref not in have \
                and superseded(r["video_id"], ref.split(".", 1)[1], all_):
            done.append(r)
        elif r["status"] not in ("ready", "deploying", "deployed") or ref not in have:
            missing.append(r)
    if missing:   # chạy dần (rolling): file xong đăng ngay, file lỗi/chưa xong để lại, đăng sau bằng action=release
        print(f"::notice title=Đợt {bid} đăng dần::còn {len(missing)}/{len(rows)} file lỗi hoặc chưa xong, đăng phần đã xong trước")
    if done:
        registry.call("update", batch_id=bid, items=[{"file_id": r["file_id"], "status": "deployed"} for r in done])
    if not mine:
        return noop(f"đợt {bid} không còn file nào chờ đăng")
    cap = int(float(os.environ.get("MAX_SITE_MB") or 5000) * 1e6)
    off = {int(x) for x in re.findall(r"\d+", os.environ.get("DISABLED_SITES") or "")}
    # Số thật lúc pack (estimate.json do job mã hóa ghi) đã nằm trong est: new, new_files là số thật.
    # Phim đang nằm ở site nào thì phải đăng ở site đó (bản mới thay bản cũ): tách theo site, mỗi lần chỉ đăng một site.
    by_site = {}
    for e in mine:
        by_site.setdefault(owner.get(e["id"]), []).append(e)
    owned = sorted(k for k in by_site if k is not None)
    if owned:
        n = owned[0]
        group = by_site[n] + by_site.get(None, []) if n not in off else by_site[n]
    else:
        n = choose(all_, mine[0]["id"], sum(int(est[e["id"]]["new"]) for e in mine),
                   sum(int(est[e["id"]]["new_files"]) for e in mine), cap)
        group = by_site[None]
    h = all_.get(n, {})
    ids_here = {e["id"] for e in group}
    used = sum(h[p] for k, (_, ps) in groups(h).items() if k not in ids_here for p in ps)
    used_files = sum(v["files"] for k, v in (state(n, h) if h else {}).items() if k not in ids_here)
    take, acc_new, acc_files, acc_bytes = [], 0, 0, 0
    for e in group:   # lấy lần lượt đến khi site đầy; phim không vừa để lại cho lần sau (site khác/site mới)
        x = est[e["id"]]
        new, nf = int(x["new"]), int(x["new_files"])
        if len(take) >= BATCH_MAX or acc_bytes + e["size"] > BATCH_BYTES:
            continue
        if (take or used) and (used + acc_new + new > cap or used_files + acc_files + nf > SITE_FILES):
            continue   # site trống nhận cả phim lớn hơn trần (giống choose)
        take.append(e)
        acc_new, acc_files, acc_bytes = acc_new + new, acc_files + nf, acc_bytes + e["size"]
    if not take:
        capacity(f"Đợt {bid}: không phim nào vừa site {n} (trần {gb(cap)}, đã dùng {gb(used)}). "
                 "Tăng MAX_SITE_MB hoặc xóa bớt phim; phim vẫn nằm trong kho tạm.")
    left = [e["id"] for e in mine if e not in take]
    if left:
        print(f"::notice title=Đợt {bid} tách phần dư::đăng {len(take)} phim vào site {n}, còn {len(left)} phim "
              f"chờ lần sau (action=release batch_id={bid}): " + ", ".join(left[:12]))
        Path("work").mkdir(exist_ok=True)
        Path("work/leftover.json").write_text(json.dumps(left))
    mine, ids, new, files = take, {e["id"] for e in take}, acc_new, acc_files
    batch = [{"id": e["id"], "ver": e["ver"], "new": int(est[e["id"]]["new"]),
              "new_files": int(est[e["id"]]["new_files"]), "parts": e["parts"], "side": e["side"],
              "size": e["size"]} for e in mine]
    registry.call("update", batch_id=bid, items=[
        {"file_id": r["file_id"], "status": "deploying"} for r in rows if r.get("video_id") in ids])
    write_batch(n, batch[0]["id"], batch, new, files, sum(e["size"] for e in mine))

# ----------------------------------------------------------------------------- điều phối D1: khóa site, nhả, đăng phần dư
def job_site():
    """Site mà job deploy này sẽ sửa; None nếu không đụng site nào."""
    if b := read_batch():
        return int(b["site"])
    action = os.environ.get("ACTION")
    if action == "delete":
        vid = os.environ.get("VIDEO_ID_INPUT") or os.environ.get("VIDEO_ID", "")
        return next((s for s, h in stores().items() if vid in groups(h)), None)
    if os.environ.get("SITE_JOB") == "false":
        return None
    return int(os.environ.get("SITE") or 1)

def movable_batch():
    """Lô chỉ gồm phim MỚI (chưa nằm ở site nào) thì được đi sang site khác khi site đã chọn đang bận."""
    b = read_batch()
    if not b or os.environ.get("SPREAD_DEPLOY") == "false":
        return False
    all_ = stores()
    return not any(i["id"] in groups(h) for i in b["items"] for h in all_.values())

def coord_lock(vid, ver):
    """Chế độ song song: giành khóa đăng của site. Với add/repack, sau khi giữ khóa thì chọn lại lô bằng số liệu mới nhất
    (trong lúc chờ, lần deploy khác có thể đã thêm phim vào site).
    Phim MỚI mà site đã chọn đang bận thì KHÔNG chờ: đi sang site rảnh (hoặc mở site mới) và đăng ngay.
    Phim đã nằm sẵn ở một site (đăng đè bản mới, sửa sub, xóa...) thì buộc phải chờ khóa site đó."""
    if not coord.parallel() or os.environ.get("NOOP") == "true":
        return
    action, held = os.environ.get("ACTION"), None
    for _ in range(8):
        n = job_site()
        if n is None:
            return
        if held is not None and held != n:
            coord.soft("unlock", owner=coord.owner(), site=held)
            held = None
        move = action == "add" and held is None and movable_batch()
        with timed(f"coord-lock: khóa site {n}"):
            got = coord.lock_wait(n, wait_s=0 if move else 150 * 60)
        if not got:
            if not move:
                fail(f"Chờ khóa site {n} quá lâu, chưa đăng gì. Phim vẫn ở kho tạm, chạy lại sau.")
            avoid = {int(x) for x in re.findall(r"\d+", os.environ.get("AVOID_SITES") or "")} | {n}
            set_env(AVOID_SITES=",".join(map(str, sorted(avoid))))
            print(f"Site {n} đang có lần deploy khác, phim mới chuyển sang site rảnh (né: {sorted(avoid)})")
            claim(vid, ver)
            if os.environ.get("NOOP") == "true":
                return
            continue
        held = n
        set_env(COORD_SITE=n)
        if action not in ("add", "repack"):
            return
        claim(vid, ver)   # chọn lại dưới khóa
        if os.environ.get("NOOP") == "true" or job_site() == n:
            return
    fail("Không chốt được site để đăng sau 8 lần chọn lại, dừng để khỏi đăng nhầm. Chạy lại job deploy.")

def coord_finish(status):
    """Cuối job (luôn chạy): đăng xong thì ghi 'deployed', lỗi thì trả phim về hàng chờ; nhả khóa site."""
    if not coord.enabled():
        return
    me, b = coord.owner(), read_batch()
    site = int(os.environ.get("COORD_SITE") or (b or {}).get("site") or 0)
    if status == "success" and b and os.environ.get("NOOP") != "true":
        coord.soft("done", owner=me, site=site, items=[{"id": i["id"], "ver": i["ver"]} for i in b["items"]])
    else:
        coord.soft("unclaim", owner=me)
    if coord.parallel() and site:
        coord.soft("unlock", owner=me, site=site)

def coord_release():
    """EARLY_UNLOCK=true: ngay sau khi publish kho gói xong thì ghi 'done' vào D1 và nhả khóa site, để deploy khác vào sớm.
    Các việc còn lại (nhãn, sổ đăng ký, dọn kho tạm) không đụng site. coord_finish ở cuối job vẫn chạy lại, vô hại:
    'unclaim' chỉ đổi phim còn 'claimed', 'unlock' chỉ nhả khi đúng owner."""
    coord_finish("success")

def finish_parallel():
    """EARLY_UNLOCK=true: nhãn, đánh dấu sổ đăng ký, dọn kho tạm chạy cùng lúc (thay cho ba bước tuần tự). Một việc lỗi thì lỗi cả bước."""
    action, jobs = os.environ.get("ACTION"), []
    if action in ("add", "delete", "relabel", "repack"):
        jobs.append(("label", label))
    if os.environ.get("BATCH_ID"):
        jobs.append(("registry-done", registry_done))
    if action in ("add", "repack"):
        vid, ver = os.environ.get("VIDEO_ID", ""), f"{os.environ.get('GITHUB_RUN_ID')}-{os.environ.get('GITHUB_RUN_ATTEMPT')}"
        jobs.append(("stage-clean", lambda: stage_clean(vid, ver)))
    if not jobs:
        return
    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        futs = [(name, pool.submit(fn)) for name, fn in jobs]
    errs = []
    for name, f in futs:
        try:
            f.result()
        except BaseException as e:   # noqa: BLE001  (fail() gọi sys.exit nên bắt cả SystemExit)
            errs.append(f"{name}: {e}")
    if errs:
        fail("Việc sau khi nhả khóa lỗi: " + "; ".join(errs))

def coord_leftover():
    """Đợt còn phim chưa đăng (tách phần dư): nhờ Worker tự chạy action=release. Chỉ khi lượt này đã đăng được phim."""
    left, bid = Path("work/leftover.json"), os.environ.get("BATCH_ID", "")
    if not left.exists() or not bid or os.environ.get("NOOP") == "true":
        return
    b = read_batch()
    r = coord.soft("leftover", batch_id=bid, progress=bool(b and b["items"]))
    if r is not None:
        print(f"Phần dư của đợt {bid}: " + ("đã tự chạy release" if r.get("dispatched") else f"không tự chạy ({r.get('reason')})"))

# ----------------------------------------------------------------------------- đóng gói lại phim cũ (gộp tiếng, mảnh nhỏ)
def plan_repack():
    """Liệt kê phim của site SITE còn kiểu cũ (1 hình + 1 tiếng tách riêng), đọc master công khai nên không phải tải gói."""
    site = int(os.environ.get("SITE") or 1)
    only = os.environ.get("VIDEO_ID_INPUT") or ""
    ids = []
    for vid, v in catalog().items():
        if v["site"] != site or (only and vid != only):
            continue
        if SUB_OPS:   # sửa sub: worker đã kiểm tra phim, nhận thẳng phim được chọn
            ids.append(vid)
            continue
        try:
            req = urllib.request.Request(v["master"], headers={"User-Agent": "vcdn-plan/1"})
            with urllib.request.urlopen(req, timeout=30) as r:
                text = r.read().decode(errors="replace")
        except OSError as e:
            print(f"::warning::Không đọc được master của {vid}: {e}")
            continue
        if text.count("TYPE=AUDIO") == 1 and text.count("#EXT-X-STREAM-INF") == 1:
            ids.append(vid)
    ids = ids[:250]   # giới hạn matrix của GitHub là 256
    print(f"Site {site}: {len(ids)} phim cần " + ("sửa phụ đề" if SUB_OPS else "đóng gói lại"))
    if out := os.environ.get("GITHUB_OUTPUT"):
        with open(out, "a") as f:
            f.write(f"ids={json.dumps(ids)}\n")

def repack_prepare():
    """Tải gói cũ của một phim, đóng gói lại (không mã hóa lại) vào work/hls + work/meta.json.
    Không hợp thì ghi SKIP=true và giữ nguyên bản cũ."""
    from repack import Skip, repack
    import subedit
    vid = os.environ["VIDEO_ID"]
    all_ = stores()
    n = next((s for s, h in all_.items() if vid in groups(h)), None)
    if n is None:
        fail(f"Không thấy phim '{vid}' trong kho")
    _, parts = groups(all_[n])[vid]
    size = sum(all_[n][p] for p in parts)
    if 3 * size + RESERVE > free():   # gói cũ + bản giải nén + bản mới
        print(f"::notice title=Bỏ qua {vid}, giữ bản cũ::phim {gb(size)} quá lớn cho đĩa runner ({gb(free())} trống)")
        set_env(SKIP="true")
        return
    dl, old = Path("work/dl"), Path("work/old")
    shutil.rmtree(dl, ignore_errors=True)
    shutil.rmtree(old, ignore_errors=True)
    dl.mkdir(parents=True)
    gh("download", tag_of(n), *[x for p in parts for x in ("-p", p)], "-D", str(dl), "--clobber")
    with tarfile.open(fileobj=Parts([dl / p for p in parts], True), mode="r|") as t:
        t.extractall(old, filter="data")
    old_meta = json.loads((old / "meta.json").read_text())
    try:
        if SUB_OPS:   # đổi chỗ cây HLS (không chép, đỡ đĩa), sửa tại chỗ
            ops = subedit.check_ops(json.loads(SUB_OPS))
            shutil.rmtree("work/hls", ignore_errors=True)
            shutil.move(str(old / "hls"), "work/hls")
            update = subedit.edit_subs(Path("work/hls"), ops, subedit.fetch_files(ops), old_meta)
        else:
            update = repack(old / "hls", Path("work/hls"), int(old_meta.get("segment") or 6))
    except (Skip, subedit.Nothing) as e:
        print(f"::notice title=Bỏ qua {vid}, giữ bản cũ::{e}")
        set_env(SKIP="true")
        shutil.rmtree("work/hls", ignore_errors=True)
        return
    except (subedit.BadSub, ValueError) as e:
        fail(f"Sửa sub '{vid}' không được: {e}")
    finally:
        shutil.rmtree(old, ignore_errors=True)
    Path("work/meta.json").write_text(json.dumps({**old_meta, **update}))
    files = [p for p in Path("work/hls").rglob("*") if p.is_file()]
    Path("work/estimate.json").write_text(json.dumps(
        {"new": sum(p.stat().st_size for p in files), "new_files": len(files), "fast": True,
         **({"prio": 1} if SUB_OPS else {})}))   # prio: sửa sub luôn được gom trước và không bị BATCH_MAX chặn
    print(f"Đã {'sửa phụ đề' if SUB_OPS else 'đóng gói lại'} {vid}: {len(files)} file ({gb(sum(p.stat().st_size for p in files))})")


def prefetch(vid):
    """Job encode: đoán site đích (không giữ khóa, không sửa gì) rồi đẩy trước mảnh HLS lên Cloudflare.
    Đoán sai chỉ phí lượt upload: job deploy vẫn hỏi Cloudflare thiếu gì."""
    files = [p for p in Path("work/hls").rglob("*") if p.is_file()]
    cap = int(float(os.environ.get("MAX_SITE_MB") or 5000) * 1e6)
    n = choose(stores(), vid, sum(p.stat().st_size for p in files), len(files), cap)
    project = f"{os.environ.get('PROJECT', 'vcdn')}-s{n}"
    print(f"ĐO prefetch: đoán site {n} ({project})", flush=True)
    pagesdeploy.prefetch(os.environ["CLOUDFLARE_ACCOUNT_ID"], project, os.environ["CLOUDFLARE_API_TOKEN"], "work/hls")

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
    for n in ("build", "fetch", "publish", "hub", "thumb", "label", "backfill", "estimate", "plan-repack",
              "repack-prepare",
              "stage-fail", "registry-done", "coord-leftover", "coord-release", "finish-parallel"):
        sub.add_parser(n)
    sub.add_parser("coord-finish").add_argument("status")
    sub.add_parser("prefetch").add_argument("video_id")
    k = sub.add_parser("coord-lock")
    k.add_argument("video_id")
    k.add_argument("version")
    c = sub.add_parser("claim")
    c.add_argument("video_id")
    c.add_argument("version")
    for n in ("stage-up", "stage-down", "stage-clean"):
        q = sub.add_parser(n)
        q.add_argument("video_id")
        q.add_argument("version")
    a = ap.parse_args()
    t0 = time.time()
    try:
        dispatch(a)
    finally:
        if a.cmd in ("claim", "coord-lock", "stage-down", "stage-clean", "finish-parallel"):
            gh_report(a.cmd, t0)

def dispatch(a):
    if a.cmd == "prefetch":
        prefetch(a.video_id)
    elif a.cmd == "pack":
        pack(a.video_id, a.version, a.work, a.out)
    elif a.cmd == "fetch":
        fetch()
    elif a.cmd == "estimate":
        estimate_cmd()
    elif a.cmd == "claim":
        claim(a.video_id, a.version)
    elif a.cmd == "plan-repack":
        plan_repack()
    elif a.cmd == "repack-prepare":
        repack_prepare()
    elif a.cmd in ("stage-up", "stage-down", "stage-clean"):
        {"stage-up": stage_up, "stage-down": stage_down, "stage-clean": stage_clean}[a.cmd](a.video_id, a.version)
    elif a.cmd in ("hub", "thumb", "label", "backfill"):
        {"hub": hub, "thumb": thumb, "label": label, "backfill": backfill}[a.cmd]()
    elif a.cmd == "coord-lock":
        coord_lock(a.video_id, a.version)
    elif a.cmd == "coord-finish":
        coord_finish(a.status)
    elif a.cmd == "coord-leftover":
        coord_leftover()
    elif a.cmd == "coord-release":
        coord_release()
    elif a.cmd == "finish-parallel":
        finish_parallel()
    elif a.cmd == "stage-fail":
        stage_fail()
    elif a.cmd == "registry-done":
        registry_done()
    elif a.cmd == "publish":
        publish()
    else:
        f = Path("work/limit")
        build("work/store", "web", "site", int(f.read_text()) if f.exists() else None)

if __name__ == "__main__":
    main()
