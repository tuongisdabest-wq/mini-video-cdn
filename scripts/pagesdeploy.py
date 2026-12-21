#!/usr/bin/env python3
"""Deploy Cloudflare Pages kiểu "chỉ gửi manifest": KHÔNG cần có file cũ trên máy.

Wrangler làm: quét + băm MỌI file của site -> hỏi Cloudflare file nào thiếu -> upload file thiếu -> tạo deployment.
Ở đây phần băm làm sẵn một lần lúc đóng gói (hash), nên lúc deploy chỉ còn:
  upload-token -> check-missing (hash) -> upload phần thiếu (thường chỉ phim mới) -> upsert-hashes -> deployments(manifest)

Lệnh:
  hash DIR [--prefix /videos/id/ver] -o out.json
      băm mọi file trong DIR, ghi {"/đường/dẫn": "hash"} (bỏ _headers, _redirects, _routes.json, _worker.js ở gốc)
  deploy --project P --manifest a.json [b.json ...] --local DIR [DIR ...] [--specials DIR] [--branch main]
      gộp các manifest (cái sau đè cái trước), chỉ upload hash Cloudflare còn thiếu, lấy nội dung từ --local.
      Hash thiếu mà không có file cục bộ -> ghi need.json, thoát mã 3 (để pipeline tải gói đó rồi chạy lại).
  verify-hashes --project P --local DIR
      băm DIR rồi hỏi check-missing: thoát 0 chỉ khi KHÔNG thiếu hash nào (chứng minh cách băm khớp wrangler).

Cần: pip install blake3. Biến: CLOUDFLARE_API_TOKEN (quyền Pages: Edit), CLOUDFLARE_ACCOUNT_ID.
Các endpoint upload-token/check-missing/upload/upsert-hashes là loại bán chính thức, wrangler dùng nội bộ:
chạy workflow pages-direct-test.yml để kiểm tra trước khi dùng thật.
"""
from concurrent.futures import ThreadPoolExecutor
import argparse, base64, json, mimetypes, os, sys, time, urllib.error, urllib.request, uuid
from pathlib import Path

API = os.environ.get("CF_API_BASE", "https://api.cloudflare.com/client/v4")
SPECIAL = {"_headers", "_redirects", "_routes.json", "_worker.js", "_worker.bundle"}
SKIP_DIRS = {".git", "node_modules", ".wrangler", "functions"}
MAX_FILES, MAX_FILE = 20000, 25 * 1024 * 1024
BUCKET_BYTES = int(float(os.environ.get("PAGES_BUCKET_MB") or 8) * 1024 * 1024)   # wrangler: 50 MiB / 5000; chừa đệm vì base64 phình 4/3. Đo: nhóm 5-10 MB x 16-32 luồng ~85-93 MB/s, nhóm 40 MB chỉ có ~11 nhóm nên ~43 MB/s
BUCKET_FILES = 2000
UPLOAD_WORKERS_DEFAULT = 16   # đo: 4-8 luồng ~43 MB/s, 16+ luồng ~85-93 MB/s, không lỗi 429; ~55 MB RAM mỗi luồng nên 16 luồng ~1 GB (runner 16 GB)
MIME = {".m3u8": "application/vnd.apple.mpegurl", ".m4s": "video/mp4", ".ts": "video/mp2t",
        ".vtt": "text/vtt; charset=utf-8", ".mp4": "video/mp4", ".json": "application/json", ".js": "application/javascript"}


def new_hasher():
    from blake3 import blake3   # nhập muộn để chạy thử logic được khi chưa cài
    return blake3()


def file_hash(path):
    """blake3(base64(nội dung) + đuôi không chấm), 32 ký tự hex đầu. Băm theo khối bội số của 3 để base64 không lệch."""
    h = new_hasher()
    with open(path, "rb") as f:
        while chunk := f.read(3 * 1024 * 1024):
            h.update(base64.b64encode(chunk))
    h.update(Path(path).suffix.lstrip(".").encode())
    return h.hexdigest()[:32]


def walk(root):
    root = Path(root)
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root)
        if not p.is_file() or p.name == ".DS_Store" or SKIP_DIRS & set(rel.parts[:-1]):
            continue
        if len(rel.parts) == 1 and p.name in SPECIAL:
            continue
        yield rel.as_posix(), p


def hash_dir(root, prefix=""):
    prefix = "/" + prefix.strip("/") if prefix.strip("/") else ""
    out = {}
    for rel, p in walk(root):
        if p.stat().st_size > MAX_FILE:
            sys.exit(f"File vượt 25 MiB: {rel}")
        out[f"{prefix}/{rel}"] = file_hash(p)
    return out


# ----------------------------------------------------------------------------- HTTP
def call(method, url, token, body=None, ctype="application/json"):
    data = body if isinstance(body, (bytes, type(None))) else json.dumps(body).encode()
    for i in range(5):
        req = urllib.request.Request(url, data=data, method=method, headers={
            "Authorization": f"Bearer {token}", "Content-Type": ctype, "User-Agent": "vcdn-pagesdeploy/1"})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                out = json.load(r)
            if out.get("success") is False:
                raise RuntimeError(f"{method} {url}: {out.get('errors')}")
            return out.get("result")
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504) and i < 4:
                time.sleep(2 ** i)
                continue
            raise RuntimeError(f"{method} {url} -> {e.code} {e.read()[:300]!r}") from e
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if i == 4:
                raise
            time.sleep(2 ** i)


def upload_token(acct, project, token):
    url = f"{API}/accounts/{acct}/pages/projects/{project}/upload-token"
    err = None
    for method in ("GET", "POST"):   # tài liệu bên thứ ba ghi không thống nhất, thử cả hai
        try:
            return call(method, url, token)["jwt"]
        except RuntimeError as e:
            err = e
            if " 404 " not in str(e) and " 405 " not in str(e):
                raise
    raise err


def check_missing(jwt, hashes):
    out = []
    for i in range(0, len(hashes), 5000):
        out += call("POST", f"{API}/pages/assets/check-missing", jwt, {"hashes": hashes[i:i + 5000]}) or []
    return out


def multipart(fields, files):
    b = uuid.uuid4().hex
    parts = [f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in fields.items()]
    for name, content in files.items():
        parts.append(f'--{b}\r\nContent-Disposition: form-data; name="{name}"; filename="{name}"\r\n'
                     f'Content-Type: application/octet-stream\r\n\r\n'.encode() + content + b"\r\n")
    parts.append(f"--{b}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={b}"


# ----------------------------------------------------------------------------- lệnh
def load_manifest(paths):
    m = {}
    for p in paths:
        m.update(json.loads(Path(p).read_text()))
    return m


def find_local(path, roots):
    for r in roots:
        f = Path(r) / path.lstrip("/")
        if f.is_file():
            return f
    return None


def buckets(items):   # items: [(hash, Path)]
    cur, size = [], 0
    for h, p in items:
        s = p.stat().st_size
        if cur and (size + s > BUCKET_BYTES or len(cur) >= BUCKET_FILES):
            yield cur
            cur, size = [], 0
        cur.append((h, p))
        size += s
    if cur:
        yield cur


def upload(jwt, src):
    """src: {hash: đường dẫn}. Đọc + gửi theo nhóm, nhiều luồng."""
    t1, bks = time.time(), list(buckets(sorted(src.items())))
    def put(bucket):   # mỗi nhóm đọc + base64 + gửi trong luồng riêng: bộ nhớ ~ UPLOAD_WORKERS x 55 MB
        payload = [{"key": h, "value": base64.b64encode(p.read_bytes()).decode(),
                    "metadata": {"contentType": MIME.get(p.suffix.lower()) or mimetypes.guess_type(p.name)[0] or "application/octet-stream"},
                    "base64": True} for h, p in bucket]
        call("POST", f"{API}/pages/assets/upload", jwt, payload)
        return len(bucket)
    workers = max(1, min(int(os.environ.get("UPLOAD_WORKERS") or UPLOAD_WORKERS_DEFAULT), len(bks)))
    with ThreadPoolExecutor(workers) as pool:   # lỗi một nhóm thì ném lỗi, deploy.sh rơi về đường cũ như trước
        up = sum(pool.map(put, bks))
    print(f"Đã upload {up} file mới ({len(bks)} nhóm, {workers} luồng song song, {time.time() - t1:.1f}s)")


def prefetch(acct, project, token, root):
    """Đẩy trước file Cloudflare còn thiếu (theo hash). KHÔNG tạo deployment nên site đang chạy không đổi."""
    t0 = time.time()
    by_hash = {}
    for rel, p in walk(root):
        if p.stat().st_size <= MAX_FILE:
            by_hash[file_hash(p)] = p
    try:
        jwt = upload_token(acct, project, token)
    except RuntimeError as e:
        if " 404 " not in str(e):
            raise
        # project chưa có: KHÔNG tạo (đoán sai sẽ để lại project rỗng). Job deploy sẽ tự tạo và upload.
        print(f"::warning::Prefetch bỏ qua: project {project} chưa có, job deploy sẽ tự upload")
        return
    hashes = sorted(by_hash)
    missing = check_missing(jwt, hashes)
    print(f"ĐO prefetch: {len(hashes)} hash, Cloudflare thiếu {len(missing)} ({time.time() - t0:.1f}s)", flush=True)
    upload(jwt, {h: by_hash[h] for h in sorted(missing)})
    for i in range(0, len(hashes), 5000):
        call("POST", f"{API}/pages/assets/upsert-hashes", jwt, {"hashes": hashes[i:i + 5000]})
    print(f"ĐO prefetch: xong lên {project} sau {time.time() - t0:.1f}s", flush=True)


def deploy(a):
    acct, tok = os.environ["CLOUDFLARE_ACCOUNT_ID"], os.environ["CLOUDFLARE_API_TOKEN"]
    manifest = load_manifest(a.manifest)
    if len(manifest) > MAX_FILES:
        sys.exit(f"{len(manifest)} file vượt {MAX_FILES}")
    t0 = time.time()
    jwt = upload_token(acct, a.project, tok)
    hashes = sorted(set(manifest.values()))
    missing = set(check_missing(jwt, hashes))
    src, need = {}, []
    for path, h in manifest.items():
        if h in missing and h not in src:
            if f := find_local(path, a.local):
                src[h] = f
            else:
                need.append(path)
    need = sorted(p for p in need if manifest[p] not in src)   # cùng hash có nơi khác có file thì không cần
    print(f"Manifest {len(manifest)} file, {len(hashes)} hash, thiếu {len(missing)} ({time.time() - t0:.1f}s)")
    if need:
        Path("need.json").write_text(json.dumps(sorted(need)))
        print(f"::warning::{len(need)} file Cloudflare chưa có mà không có bản cục bộ: ghi need.json, thoát 3")
        sys.exit(3)
    upload(jwt, src)
    for i in range(0, len(hashes), 5000):
        call("POST", f"{API}/pages/assets/upsert-hashes", jwt, {"hashes": hashes[i:i + 5000]})
    files = {n: (Path(a.specials) / n).read_bytes() for n in sorted(SPECIAL - {"_worker.js", "_worker.bundle"})
             if a.specials and (Path(a.specials) / n).is_file()}
    body, ctype = multipart({"manifest": json.dumps(manifest), "branch": a.branch}, files)
    res = call("POST", f"{API}/accounts/{acct}/pages/projects/{a.project}/deployments", tok, body, ctype)
    print(f"Deploy xong trong {time.time() - t0:.1f}s")
    url = (res or {}).get("url", "")
    print(f"DEPLOY_URL={url}")
    if url and os.environ.get("GITHUB_ENV"):   # để bước verify so sánh URL deployment riêng với domain ổn định khi gặp 404
        with open(os.environ["GITHUB_ENV"], "a") as f:
            f.write(f"DEPLOY_URL={url}\n")


def verify_hashes(a):
    acct, tok = os.environ["CLOUDFLARE_ACCOUNT_ID"], os.environ["CLOUDFLARE_API_TOKEN"]
    m = hash_dir(a.local[0])
    jwt = upload_token(acct, a.project, tok)
    miss = check_missing(jwt, sorted(set(m.values())))
    print(f"{len(m)} file, thiếu {len(miss)}")
    sys.exit(0 if not miss and m else 1)


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    h = sp.add_parser("hash"); h.add_argument("dir"); h.add_argument("--prefix", default=""); h.add_argument("-o", required=True)
    d = sp.add_parser("deploy"); d.add_argument("--project", required=True); d.add_argument("--manifest", nargs="+", required=True)
    d.add_argument("--local", nargs="+", default=[]); d.add_argument("--specials"); d.add_argument("--branch", default="main")
    v = sp.add_parser("verify-hashes"); v.add_argument("--project", required=True); v.add_argument("--local", nargs=1, required=True)
    a = ap.parse_args()
    if a.cmd == "hash":
        m = hash_dir(a.dir, a.prefix)
        Path(a.o).write_text(json.dumps(m))
        print(f"{len(m)} file -> {a.o}")
    elif a.cmd == "deploy":
        deploy(a)
    else:
        verify_hashes(a)


if __name__ == "__main__":
    main()
