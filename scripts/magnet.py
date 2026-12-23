#!/usr/bin/env python3
"""Tải MỘT file video từ magnet hoặc link .torrent bằng aria2 về work/input.mp4.

Chỉ dùng cho nội dung bạn có quyền tải và phân phối. Magnet không bao giờ được in ra log.
Hai pha: (1) lấy metadata, in danh sách file; (2) tải đúng file đã chọn, có watchdog tự dừng khi kẹt hoặc quá chậm.
Dòng log có tiền tố cố định để dashboard đọc: VCDN_MAGNET_FILES {json} và VCDN_MAGNET {json}.
"""
import json, os, re, secrets, shutil, socket, subprocess, sys, time, urllib.request
from collections import deque
from pathlib import Path

import sublang

WORK = Path("work")
OUT = WORK / "input.mp4"
FILES_MARK = "VCDN_MAGNET_FILES"   # danh sách file của torrent
PROGRESS_MARK = "VCDN_MAGNET"      # tiến độ tải
MAGNET_RE = re.compile(r"^magnet:\?xt=urn:btih:([A-Fa-f0-9]{40}|[A-Za-z2-7]{32})(&\S*)?$")
VIDEO_EXT = (".mkv", ".mp4", ".m4v", ".mov", ".avi", ".webm", ".ts", ".m2ts", ".wmv", ".flv", ".mpg", ".mpeg")
TRACKERS = ",".join([
    "udp://tracker.opentrackr.org:1337/announce", "udp://open.tracker.cl:1337/announce",
    "udp://tracker.openbittorrent.com:6969/announce", "udp://open.stealth.si:80/announce",
    "udp://exodus.desync.com:6969/announce", "udp://tracker.torrent.eu.org:451/announce",
    "udp://explodie.org:6969/announce"])
SUBS = WORK / "extsubs"
SUB_EXT = (".srt", ".vtt", ".ass", ".ssa")
DISK_X = 2.1               # đỉnh dùng đĩa khi cắt nhanh + đóng gói: khoảng 2,1 lần dung lượng file
DISK_RESERVE = 5_000_000_000
SCALE = max(1.0, float(os.environ.get("MAGNET_TIME_SCALE") or 1))   # chỉ để test: chia nhỏ mọi mốc thời gian


class MagnetFail(Exception):
    pass


def t(seconds):
    return seconds / SCALE


def emit(mark, obj):
    print(f"{mark} {json.dumps(obj, ensure_ascii=False, separators=(',', ':'))}", flush=True)
    if mark == PROGRESS_MARK:
        push(obj)


_pushed = ["", 0.0]   # giai đoạn và lúc gửi gần nhất


def push(obj):
    """Gửi tiến độ về dashboard (tối đa 1 lần mỗi 2 giây cho một giai đoạn). Lỗi thì bỏ qua."""
    url, key, vid = (os.environ.get(k) or "" for k in ("DASH_URL", "DASH_PASSWORD", "VIDEO_ID"))
    stage = obj.get("stage", "")
    if not (url and key and vid) or (stage == _pushed[0] and time.time() - _pushed[1] < 2):
        return
    _pushed[:] = [stage, time.time()]
    try:
        urllib.request.urlopen(urllib.request.Request(f"{url.rstrip('/')}/api/runner/progress?id={vid}", headers={
            "authorization": f"Bearer {key}", "user-agent": "vcdn-runner", "x-progress": json.dumps(obj)}), timeout=3).close()
    except Exception:  # noqa: BLE001
        pass


def is_magnet(s):
    return bool(MAGNET_RE.match(s or ""))


def aria2_bin():
    return os.environ.get("ARIA2C") or "aria2c"


# ---------------------------------------------------------------- danh sách file

def parse_listing(text):
    """Đọc kết quả `aria2c -S file.torrent`. Số thứ tự file là số của aria2, dùng đúng cho --select-file."""
    name = (re.search(r"^Name:\s*(.+)$", text, re.M) or [None, ""])[1].strip()
    files, cur = [], None
    for line in text.splitlines():
        m = re.match(r"^\s*(\d+)\|(.*)$", line)
        if m:
            cur = {"i": int(m.group(1)), "path": re.sub(r"^\./", "", m.group(2).strip()), "size": 0}
            files.append(cur)
            continue
        m = re.match(r"^\s*\|\s*(.*)$", line)
        if m and cur is not None and not cur["size"]:
            n = re.search(r"\(([\d,]+)\)", m.group(1)) or re.match(r"^\s*([\d,]+)\s*B", m.group(1))
            if n:
                cur["size"] = int(n.group(1).replace(",", ""))
    if not files:
        raise MagnetFail("Không đọc được danh sách file của torrent")
    for f in files:
        f["video"] = f["path"].lower().endswith(VIDEO_EXT)
    return name, files


def list_files(torrent):
    r = subprocess.run([aria2_bin(), "-S", str(torrent)], capture_output=True, text=True, timeout=60)
    if r.returncode:
        raise MagnetFail("aria2 không đọc được file .torrent")
    return parse_listing(r.stdout)


def pick(files, wanted):
    """wanted = số thứ tự file (chuỗi) hoặc rỗng = file video lớn nhất."""
    wanted = (wanted or "").strip()
    if wanted:
        if not re.fullmatch(r"\d{1,4}", wanted):
            raise MagnetFail("magnet_files chỉ nhận MỘT số thứ tự file (mỗi job một video)")
        hit = next((f for f in files if f["i"] == int(wanted)), None)
        if not hit:
            raise MagnetFail(f"Torrent không có file số {wanted} (có {len(files)} file)")
        return hit
    vids = [f for f in files if f["video"]]
    if not vids:
        raise MagnetFail(f"Torrent có {len(files)} file nhưng không file nào là video. "
                         "Hãy lấy danh sách file rồi chọn số thứ tự file cần tải")
    return max(vids, key=lambda f: f["size"])


def show_files(name, files):
    shown = files[:300]
    total = sum(f["size"] for f in files)
    emit(FILES_MARK, {"name": name[:200], "total": total, "count": len(files),
                      "files": [{"i": f["i"], "path": f["path"][:200], "size": f["size"], "video": f["video"]} for f in shown]})
    print(f"Torrent: {name[:100]} ({len(files)} file, {total / 1e6:.0f} MB)", flush=True)


# ---------------------------------------------------------------- pha 1: metadata

def get_metadata(src, get_torrent):
    d = WORK / "meta"
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    if get_torrent:   # link .torrent: do fetch.py tải (đã chặn SSRF)
        dest = d / "source.torrent"
        get_torrent(src, dest)
        if dest.read_bytes()[:1] != b"d":
            raise MagnetFail("Link không phải file .torrent hợp lệ")
        return dest
    emit(PROGRESS_MARK, {"stage": "metadata"})
    print("Đang lấy metadata (tối đa 5 phút)...", flush=True)
    cmd = [aria2_bin(), "--bt-metadata-only=true", "--bt-save-metadata=true", f"--dir={d}", "--seed-time=0",
           "--console-log-level=error", f"--bt-tracker={TRACKERS}", "--enable-dht=true", "--enable-peer-exchange=true", src]
    p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        p.wait(timeout=t(300))
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()
        raise MagnetFail("Không lấy được metadata sau 5 phút: không có peer hoặc DHT/tracker không kết nối được")
    found = sorted(d.glob("*.torrent"))
    if p.returncode or not found:
        raise MagnetFail("Không lấy được metadata của magnet")
    return found[0]


# ---------------------------------------------------------------- watchdog

class Watchdog:
    """Quyết định hủy theo tín hiệu. feed() trả về None hoặc (mã, lý do)."""

    def __init__(self, total, budget, now=0.0):
        self.total, self.budget, self.t0 = total, budget, now
        self.samples = deque()         # (giờ, byte đã tải)
        self.best, self.best_at = 0, now
        self.strikes, self.next_check = 0, now + t(600)

    def feed(self, now, done):
        el = now - self.t0
        if done > self.best:
            self.best, self.best_at = done, now
        if el >= self.budget:
            return "budget", f"Hết ngân sách thời gian ({self.budget / 60 * SCALE:.0f} phút), mới tải {done / 1e6:.0f}/{self.total / 1e6:.0f} MB"
        if done == 0 and el >= t(300):
            return "no_peer", "Không có peer (CN:0 SD:0): 5 phút không nhận được byte nào"
        if done > 0 and now - self.best_at >= t(300):
            return "stalled", "Đứng giữa chừng: 5 phút liên tục không có dữ liệu mới"
        self.samples.append((now, done))
        while len(self.samples) > 2 and self.samples[1][0] <= now - t(600):
            self.samples.popleft()
        if el >= t(600) and now >= self.next_check:
            self.next_check = now + t(60)
            t0, d0 = self.samples[0]
            speed = (done - d0) / max(now - t0, 0.001)
            left = self.budget - el
            eta = (self.total - done) / speed if speed > 0 else float("inf")
            self.strikes = self.strikes + 1 if eta > left else 0
            if self.strikes >= 5:
                return "slow", (f"Quá chậm: {speed / 1e6 * 1:.2f} MB/s, ước tính cần "
                                f"{'vô hạn' if speed <= 0 else f'{eta / 60 * SCALE:.0f} phút'} nhưng chỉ còn {max(left, 0) / 60 * SCALE:.0f} phút")
        return None


# ---------------------------------------------------------------- pha 2: tải

class Rpc:
    def __init__(self, port, secret):
        self.url, self.secret = f"http://127.0.0.1:{port}/jsonrpc", secret
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def call(self, method, *params):
        body = json.dumps({"jsonrpc": "2.0", "id": "v", "method": method, "params": [f"token:{self.secret}", *params]}).encode()
        req = urllib.request.Request(self.url, body, {"Content-Type": "application/json"})
        with self.opener.open(req, timeout=10) as r:
            out = json.loads(r.read())
        if "error" in out:
            raise MagnetFail(f"aria2 RPC lỗi: {out['error'].get('message', '?')[:80]}")
        return out["result"]


KEYS = ["status", "completedLength", "totalLength", "downloadSpeed", "numSeeders", "connections", "errorCode"]


def snapshot(rpc):
    for m, args in (("aria2.tellActive", (KEYS,)), ("aria2.tellWaiting", (0, 5, KEYS)), ("aria2.tellStopped", (0, 5, KEYS))):
        res = rpc.call(m, *args)
        if res:
            return res[0]
    return None


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def locate(d, rel, size):
    target = d / rel
    if target.is_file():
        return target
    # aria2 có thể đặt file ở chỗ khác một chút: lấy file có đúng dung lượng
    hits = [p for p in d.rglob("*") if p.is_file() and not p.name.endswith(".aria2") and p.stat().st_size == size]
    return hits[0] if hits else None


def download(torrent, f, budget, extra=()):
    d = WORK / "bt"
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    port, secret = free_port(), secrets.token_hex(16)
    cmd = [aria2_bin(), f"--dir={d}", "--seed-time=0", "--follow-torrent=true", "--file-allocation=none",
           "--check-integrity=true", "--bt-stop-timeout=300", "--bt-max-peers=100", 
           # torrent private: không chèn tracker công khai
           *([] if b"7:privatei1e" in Path(torrent).read_bytes() else [f"--bt-tracker={TRACKERS}"]),
           "--enable-dht=true", "--enable-peer-exchange=true", "--auto-file-renaming=false", "--allow-overwrite=true",
           "--console-log-level=error", "--summary-interval=0", "--enable-rpc", f"--rpc-listen-port={port}",
           f"--rpc-secret={secret}", "--select-file=" + ",".join(str(x["i"]) for x in (f, *extra)), str(torrent)]
    log = open(WORK / "aria2.log", "wb")   # không in ra log công khai vì có thể chứa mã hash
    proc = subprocess.Popen(cmd, stdout=log, stderr=log)
    rpc, wd, start = Rpc(port, secret), None, time.time()
    last_print, size = 0.0, f["size"] + sum(x["size"] for x in extra)
    try:
        for _ in range(60):   # chờ RPC sẵn sàng
            if proc.poll() is not None:
                raise MagnetFail("aria2 thoát ngay khi khởi động (xem lại link hoặc file .torrent)")
            try:
                rpc.call("aria2.getVersion")
                break
            except (OSError, ValueError):
                time.sleep(t(0.5))
        else:
            raise MagnetFail("Không kết nối được RPC của aria2")
        wd = Watchdog(size, budget, now=time.time())
        emit(PROGRESS_MARK, {"stage": "peers", "total": size})
        while True:
            time.sleep(t(5))
            now = time.time()
            try:
                st = snapshot(rpc)
            except (OSError, ValueError):
                st = None
            if st is None:
                if proc.poll() is not None:
                    raise MagnetFail("aria2 đã thoát giữa chừng")
                continue
            status, done = st["status"], int(st["completedLength"])
            if status == "complete":
                break
            if status in ("error", "removed"):
                code = st.get("errorCode", "?")
                raise MagnetFail("Hết đĩa trên runner (aria2 mã 9)" if code == "9" else f"aria2 báo lỗi (mã {code})")
            bad = wd.feed(now, done)
            speed = int(st["downloadSpeed"])
            free = shutil.disk_usage(WORK).free
            eta = (size - done) / speed if speed else None
            info = {"stage": "download" if done else "peers", "done": done, "total": size, "speed": speed,
                    "seeds": int(st["numSeeders"]), "conns": int(st["connections"]),
                    "eta": round(eta) if eta else None, "free": free, "elapsed": round(now - start)}
            push(info)   # realtime cho dashboard; log vẫn chỉ in 30 giây một lần
            if now - last_print >= t(30):
                last_print = now
                print(f"{PROGRESS_MARK} {json.dumps(info, separators=(',', ':'))}", flush=True)
                print(f"  đã tải {done / 1e6:.0f}/{size / 1e6:.0f} MB, {speed / 1e6:.1f} MB/s, seed {st['numSeeders']}, "
                      f"kết nối {st['connections']}", flush=True)
            if bad:
                emit(PROGRESS_MARK, {"stage": "cancelled", "reason": bad[0]})
                raise MagnetFail(bad[1])
    finally:
        try:
            rpc.call("aria2.forceShutdown")
        except Exception:  # noqa: BLE001
            pass
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        log.close()
    for x in extra:   # sub rời: chuyển sang work/extsubs cho bước gắn sub
        p = locate(d, x["path"], x["size"])
        if not p or p.stat().st_size != x["size"]:
            print(f"::warning title=Thiếu sub::{Path(x['path']).name[:100]}", flush=True)
            continue
        SUBS.mkdir(parents=True, exist_ok=True)
        os.replace(p, SUBS / f"{x['i']}{Path(x['path']).suffix.lower()}")
        (SUBS / f"{x['i']}.name").write_text(x["path"], encoding="utf-8")
    size = f["size"]
    target = locate(d, f["path"], size)
    if not target or Path(str(target) + ".aria2").exists():
        raise MagnetFail("Tải xong nhưng không thấy file đầy đủ trên đĩa")
    if target.stat().st_size != size:
        raise MagnetFail("Dung lượng file tải về không khớp với torrent")
    return target


# ---------------------------------------------------------------- điểm vào

def keep_vi_en(extra):
    """Chỉ tải sub rời tiếng Việt/Anh. Sub ngoài phạm vi ngôn ngữ chỉ ghi log (không phải lỗi); sub không rõ ngôn ngữ
    (tên file mơ hồ) bị bỏ kèm cảnh báo. Việc ghép sub vào đúng video/tập đã làm trước đó ở dashboard, nên đây
    KHÔNG báo lỗi kiểu 'không ghép được'."""
    keep = []
    for x in extra:
        code, why = sublang.from_path(x["path"])
        if code:
            keep.append(x)
        elif "bị lọc" in why:
            print(f"  LỌC sub {Path(x['path']).name[:100]}: {why}", flush=True)
        else:
            print(f"::warning title=Bỏ qua sub::{Path(x['path']).name[:100]}: {why}", flush=True)
    return keep


def run(src, wanted="", get_torrent=None, list_only=False):
    """Trả về (tên file, số byte). list_only: chỉ in danh sách file."""
    began = time.time()
    if not get_torrent and not is_magnet(src):
        raise MagnetFail("Magnet không hợp lệ (cần magnet:?xt=urn:btih:... với mã 40 hex hoặc 32 base32)")
    WORK.mkdir(exist_ok=True)
    if shutil.which(aria2_bin()) is None:
        raise MagnetFail("Runner chưa cài aria2 (thiếu bước apt-get install aria2 trong workflow)")
    torrent = get_metadata(src, get_torrent)
    name, files = list_files(torrent)
    show_files(name, files)
    if list_only:
        return name, 0
    wanted, _, subs = (wanted or "").partition(":")   # "5:12,13" = video số 5 kèm sub số 12, 13
    f = pick(files, wanted)
    ids = {int(x) for x in subs.split(",") if x.strip().isdigit()}
    extra = [x for x in files if x["i"] in ids and x["path"].lower().endswith(SUB_EXT) and 0 < x["size"] <= 5_000_000]
    extra = keep_vi_en(extra)
    shutil.rmtree(SUBS, ignore_errors=True)
    size, maxb = f["size"], int(os.environ.get("MAX_SOURCE_BYTES") or 30_000_000_000)
    print(f"Chọn file số {f['i']}: {f['path'][:120]} ({size / 1e6:.0f} MB)", flush=True)
    if size <= 0:
        raise MagnetFail("File được chọn có dung lượng 0")
    if size > maxb:
        raise MagnetFail(f"File lớn hơn giới hạn {maxb / 1e9:.1f} GB (biến MAX_SOURCE_BYTES)")
    free = shutil.disk_usage(WORK).free
    need = int(size * DISK_X) + DISK_RESERVE
    print(f"Đĩa runner: trống {free / 1e9:.1f} GB, cần khoảng {need / 1e9:.1f} GB "
          f"(torrent lớn nhất tải được khoảng {max(free - DISK_RESERVE, 0) / DISK_X / 1e9:.1f} GB)", flush=True)
    if need > free:
        raise MagnetFail(f"Không đủ đĩa trên runner: cần {need / 1e9:.1f} GB, chỉ còn {free / 1e9:.1f} GB. Chọn file nhỏ hơn")
    budget_min = min(300, max(10, int(os.environ.get("MAGNET_BUDGET_MIN") or 120)))
    budget = t(budget_min * 60) - (time.time() - began)
    if budget < t(300):
        raise MagnetFail("Hết ngân sách thời gian ngay từ pha metadata")
    target = download(torrent, f, budget, extra)
    OUT.unlink(missing_ok=True)
    os.replace(target, OUT)   # cùng ổ đĩa: đổi tên, không sao chép
    shutil.rmtree(WORK / "bt", ignore_errors=True)
    shutil.rmtree(WORK / "meta", ignore_errors=True)
    (WORK / "aria2.log").unlink(missing_ok=True)
    emit(PROGRESS_MARK, {"stage": "done", "total": size})
    return Path(f["path"]).name, size


if __name__ == "__main__":
    print("Dùng qua scripts/fetch.py", file=sys.stderr)
    sys.exit(2)
