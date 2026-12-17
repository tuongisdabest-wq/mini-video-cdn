#!/usr/bin/env python3
"""Lấy metadata của NHIỀU magnet trong một runner (workflow magnet-scan).

Mỗi magnet chạy một aria2 --bt-metadata-only riêng (song song, tối đa SCAN_PARALLEL cái), có giới hạn 5 phút riêng.
Xong magnet nào thì gửi ngay về dashboard: danh sách file + file .torrent (dashboard lưu ở KV 7 ngày,
để các job tải tập dùng lại, không phải lấy metadata thêm lần nữa).

Biến môi trường: SCAN_LINKS (mỗi dòng một magnet), SCAN_REQ, DASH_URL, DASH_PASSWORD, SCAN_PARALLEL (mặc định 12).
Magnet không bao giờ được in ra log: chỉ in số thứ tự.
"""
import base64, json, os, re, shutil, subprocess, sys, threading, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import magnet  # noqa: E402

ROOT = Path("work") / "scan"
MAX_LINKS = 40
MAX_B64 = 2_800_000          # khớp giới hạn của worker (~2 MB sau khi giải mã)
_lock = threading.Lock()
_done = [0, 0]               # [số magnet đã xong, số magnet lấy được]


def links(raw):
    """Mỗi magnet một dòng (hoặc ngăn bằng '|'). Phải giống hệt thứ tự worker đã gửi: số thứ tự là khóa."""
    return list(dict.fromkeys(x.strip() for x in re.split(r"[\n|]+", raw or "") if x.strip()))


def post(item):
    base, key = os.environ.get("DASH_URL") or "", os.environ.get("DASH_PASSWORD") or ""
    if not (base and key):
        sys.exit("::error::Thiếu biến DASH_URL hoặc secret DASH_PASSWORD")
    req = urllib.request.Request(f"{base.rstrip('/')}/api/runner/meta", data=json.dumps(item).encode(), method="POST",
                                 headers={"Authorization": f"Bearer {key}", "content-type": "application/json",
                                          "User-Agent": "vcdn-runner"})
    for i in range(4):   # ghi lặp lại vẫn an toàn: cùng (req, n) thì đè lên nhau
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except OSError as e:
            if i == 3 or 400 <= getattr(e, "code", 500) < 429:
                raise
            time.sleep(2 ** i)


def fetch_meta(n, url):
    """Trả về (tên, danh sách file, byte của file .torrent). Lỗi thì ném MagnetFail."""
    d = ROOT / str(n)
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    cmd = [magnet.aria2_bin(), "--bt-metadata-only=true", "--bt-save-metadata=true", f"--dir={d}", "--seed-time=0",
           "--console-log-level=error", f"--bt-tracker={magnet.TRACKERS}", "--enable-dht=true",
           "--enable-peer-exchange=true",
           # nhiều aria2 cùng một máy: mỗi cái một cổng và một file DHT riêng để không tranh nhau
           f"--listen-port={7000 + n}", f"--dht-listen-port={7100 + n}",
           f"--dht-file-path={d / 'dht.dat'}", f"--dht-file-path6={d / 'dht6.dat'}", url]
    p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        p.wait(timeout=magnet.t(300))
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()
        raise magnet.MagnetFail("Không lấy được metadata sau 5 phút: không có peer hoặc DHT/tracker không kết nối được")
    found = sorted(d.glob("*.torrent"))
    if p.returncode or not found:
        raise magnet.MagnetFail("Không lấy được metadata của magnet")
    raw = found[0].read_bytes()
    if raw[:1] != b"d":
        raise magnet.MagnetFail("File metadata không hợp lệ")
    name, files = magnet.list_files(found[0])
    return name, files, raw


def scan_one(req, n, url):
    try:
        try:
            name, files, raw = fetch_meta(n, url)
        except magnet.MagnetFail:
            name, files, raw = fetch_meta(n, url)  # thử lại 1 lần
        b64 = base64.b64encode(raw).decode()
        if len(b64) > MAX_B64:
            raise magnet.MagnetFail("File .torrent quá lớn")
        total = sum(f["size"] for f in files)
        post({"req": req, "n": n, "ok": True, "name": name[:200], "total": total, "count": len(files), "torrent": b64,
              "files": [{"i": f["i"], "path": f["path"][:200], "size": f["size"], "video": f["video"]}
                        for f in sorted(files, key=lambda f: not (f["video"] or f["path"].lower().endswith((".srt", ".vtt", ".ass", ".ssa"))))[:300]]})
        ok, msg = True, f"{len(files)} file, {total / 1e6:.0f} MB"
    except (magnet.MagnetFail, subprocess.TimeoutExpired) as e:
        ok, msg = False, str(e)
        post({"req": req, "n": n, "ok": False, "error": msg})
    except Exception as e:  # noqa: BLE001  một magnet lỗi lạ không được làm hỏng cả đợt
        ok, msg = False, f"Lỗi không rõ ({type(e).__name__})"
        try:
            post({"req": req, "n": n, "ok": False, "error": msg})
        except Exception:  # noqa: BLE001
            pass
    shutil.rmtree(ROOT / str(n), ignore_errors=True)
    with _lock:
        _done[0] += 1
        _done[1] += ok
        print(f"Magnet #{n + 1}: {'OK' if ok else 'LỖI'} - {msg} ({_done[0]} đã xong)", flush=True)
    return ok


def main():
    req = os.environ.get("SCAN_REQ", "")
    found = links(os.environ.get("SCAN_LINKS"))
    if not re.fullmatch(r"[a-f0-9]{8}", req):
        sys.exit("::error::SCAN_REQ không hợp lệ")
    if not 1 <= len(found) <= MAX_LINKS:
        sys.exit(f"::error::Cần từ 1 đến {MAX_LINKS} magnet, đang có {len(found)}")
    for u in found:   # log công khai: che magnet và mã hash
        print(f"::add-mask::{u}")
        for h in re.findall(r"(?i)btih:([a-z0-9]{32,40})", u):
            print(f"::add-mask::{h}")
    if shutil.which(magnet.aria2_bin()) is None:
        sys.exit("::error::Runner chưa cài aria2")
    par = min(max(int(os.environ.get("SCAN_PARALLEL") or 12), 1), 20)
    shard = os.environ.get("SHARD")  # trống (workflow cũ) = quét tất cả
    mine = [(n, u) for n, u in enumerate(found) if not shard or n // 12 == int(shard)]  # số thứ tự gốc là khóa
    print(f"Lấy metadata {len(mine)} magnet, chạy song song {par}", flush=True)
    ROOT.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=par) as ex:
        results = list(ex.map(lambda a: scan_one(req, *a), mine))
    print(f"Xong: {sum(results)}/{len(mine)} magnet lấy được metadata", flush=True)
    sys.exit(0 if any(results) else 1)


if __name__ == "__main__":
    main()
