#!/usr/bin/env python3
"""Tải nguồn từ link (Drive, Yandex Disk, M3U8, link trực tiếp) về work/input.mp4.

Chỉ dùng cho nội dung bạn sở hữu hoặc có quyền sao chép. Không xử lý DRM.
Link và header không bao giờ được in ra log (chỉ in tên máy chủ).
"""
import hashlib, http.client, ipaddress, json, os, re, shutil, socket, subprocess, sys, time
import urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlencode, urljoin, urlsplit, unquote

WORK = Path("work")
OUT = WORK / "input.mp4"
UA = "mini-video-cdn/1.0"
MAX_BYTES = int(os.environ.get("MAX_SOURCE_BYTES") or 30_000_000_000)
RESERVE = 5_000_000_000


class Fail(Exception):
    pass


def host(url):
    return (urlsplit(url).hostname or "?").lower()


def check_url(url):
    """Chặn SSRF: chỉ http(s) tới địa chỉ công khai. Gọi lại cho từng redirect."""
    p = urlsplit(url)
    if p.scheme not in ("http", "https") or not p.hostname or p.username:
        raise Fail("Link phải là http(s), không kèm tài khoản trong link")
    if os.environ.get("FETCH_ALLOW_PRIVATE") == "1":   # chỉ để test trên máy
        return
    try:
        infos = socket.getaddrinfo(p.hostname, p.port or 443, type=socket.SOCK_STREAM)
    except OSError:
        raise Fail(f"Không phân giải được tên miền {p.hostname}")
    if not all(ipaddress.ip_address(i[4][0]).is_global for i in infos):
        raise Fail(f"Không cho phép địa chỉ nội bộ: {p.hostname}")


def auth_headers(url):
    """Secret SOURCE_HEADERS = {"ten.mien.com": {"Authorization": "..."}}; chỉ gửi đúng tên miền đó."""
    raw = os.environ.get("SOURCE_HEADERS")
    if not raw:
        return {}
    try:
        return dict(json.loads(raw).get(host(url), {}))
    except (ValueError, AttributeError):
        raise Fail("Secret SOURCE_HEADERS không phải JSON đúng dạng")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a):
        return None


OPENER = urllib.request.build_opener(NoRedirect)


def open_url(url, extra=None):
    for _ in range(8):
        check_url(url)
        req = urllib.request.Request(url, headers={"User-Agent": UA, **auth_headers(url), **(extra or {})})
        try:
            r = OPENER.open(req, timeout=60)
            r.final_url = url
            return r
        except urllib.error.HTTPError as e:
            if e.code in (301, 302, 303, 307, 308) and e.headers.get("Location"):
                url = urljoin(url, e.headers["Location"])
                continue
            if e.code in (401, 403, 410):
                raise Fail(f"{host(url)} từ chối truy cập (HTTP {e.code}): link hết hạn hoặc cần quyền")
            if e.code == 404:
                raise Fail(f"{host(url)}: không tìm thấy (HTTP 404)")
            raise
    raise Fail("Quá nhiều redirect")


def retry(fn, tries=4):
    for n in range(tries):
        try:
            return fn()
        except Fail:
            raise
        except (OSError, http.client.HTTPException) as e:
            if n == tries - 1:
                raise Fail(f"Lỗi mạng sau {tries} lần thử ({type(e).__name__})")
            print(f"Thử lại lần {n + 1} ({type(e).__name__})", flush=True)
            time.sleep(2 ** n)


class Meter:
    def __init__(self):
        self.bytes, self.start, self.last = 0, time.time(), time.time()

    def add(self, n):
        self.bytes += n
        if self.bytes > MAX_BYTES:
            raise Fail(f"Nguồn lớn hơn giới hạn {MAX_BYTES / 1e9:.1f} GB (biến MAX_SOURCE_BYTES)")
        if time.time() - self.last > 10:
            self.last = time.time()
            if shutil.disk_usage(WORK).free < RESERVE:
                raise Fail("Sắp hết đĩa trên runner")
            print(f"  đã tải {self.bytes / 1e6:.0f} MB, {self.speed():.1f} MB/s", flush=True)

    def speed(self):
        return self.bytes / 1e6 / max(time.time() - self.start, 0.001)


def save(url, dest, meter, byterange=None):
    """Tải một file, kiểm tra đủ byte theo Content-Length."""
    def once():
        extra = {}
        if byterange:
            extra["Range"] = f"bytes={byterange[1]}-{byterange[1] + byterange[0] - 1}"
        before, got = meter.bytes, 0
        try:
            with open_url(url, extra) as r, open(dest, "wb") as f:
                if byterange and r.status != 206:
                    raise Fail("Máy chủ không hỗ trợ Range cho playlist dùng BYTERANGE")
                if "text/html" in (r.headers.get("Content-Type") or ""):
                    raise Fail(f"{host(url)} trả về trang web, không phải file (cần link tải trực tiếp)")
                size = int(r.headers.get("Content-Length") or 0)
                if size > MAX_BYTES:
                    raise Fail("File lớn hơn giới hạn MAX_SOURCE_BYTES")
                if size + RESERVE > shutil.disk_usage(WORK).free:
                    raise Fail("Không đủ đĩa trên runner cho file này")
                while chunk := r.read(1 << 20):
                    f.write(chunk)
                    got += len(chunk)
                    meter.add(len(chunk))
                if size and got != size:
                    raise OSError("thiếu dữ liệu")
                return r.final_url, r.headers.get("Content-Disposition") or ""
        except (OSError, http.client.HTTPException):
            meter.bytes = before
            raise
    return retry(once)


def get_text(url):
    def once():
        with open_url(url) as r:
            data = r.read(5_000_001)
            if len(data) > 5_000_000:
                raise Fail("Playlist quá lớn")
            return data.decode("utf-8-sig", "replace"), r.final_url
    return retry(once)


def attrs(line):
    return {k: v.strip('"') for k, v in re.findall(r'([A-Z0-9-]+)=("[^"]*"|[^,]*)', line.split(":", 1)[1])}


def pick_variant(text, base, max_h):
    """Master playlist: lấy bản cao nhất không vượt max_h; kèm playlist tiếng nếu tách riêng."""
    lines = [s.strip() for s in text.splitlines() if s.strip()]
    variants, audio = [], {}
    for i, s in enumerate(lines):
        if s.startswith("#EXT-X-MEDIA:"):
            a = attrs(s)
            if a.get("TYPE") == "AUDIO" and a.get("URI") and (a.get("DEFAULT") == "YES" or a["GROUP-ID"] not in audio):
                audio[a["GROUP-ID"]] = urljoin(base, a["URI"])
        elif s.startswith("#EXT-X-STREAM-INF:"):
            a = attrs(s)
            uri = next((x for x in lines[i + 1:] if not x.startswith("#")), None)
            res = a.get("RESOLUTION", "0x0").lower().split("x")
            if uri:
                variants.append((min(int(res[0]), int(res[1])), int(a.get("BANDWIDTH") or 0),
                                 urljoin(base, uri), a.get("AUDIO")))
    if not variants:
        raise Fail("Master playlist không có biến thể nào")
    ok = [v for v in variants if v[0] <= max_h]
    best = max(ok, key=lambda v: v[:2]) if ok else min(variants, key=lambda v: v[:2])
    print(f"{len(variants)} biến thể, chọn {best[0] or '?'}p, {best[1] // 1000} kbps")
    return best[2], audio.get(best[3])


def fetch_media(text, base, folder, meter):
    """Tải segment về đĩa và viết playlist cục bộ, để FFmpeg không tự ra mạng."""
    if "#EXT-X-ENDLIST" not in text:
        raise Fail("Playlist đang phát trực tiếp (không có ENDLIST), chỉ nhận VOD")
    folder.mkdir(parents=True, exist_ok=True)
    out, jobs, files, byterange, offsets = [], [], {}, None, {}

    def local(uri, rng, ext):
        url = urljoin(base, uri)
        if (url, rng) not in files:
            files[url, rng] = f"f{len(files):05d}{ext}"
            jobs.append((url, folder / files[url, rng], rng))
        return files[url, rng]

    def parse_range(value, url):
        n, _, off = value.partition("@")
        rng = (int(n), int(off) if off else offsets.get(url, 0))
        offsets[url] = rng[0] + rng[1]
        return rng

    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith(("#EXT-X-KEY:", "#EXT-X-SESSION-KEY:")):
            a = attrs(s)
            if a.get("METHOD") != "NONE":
                if a.get("METHOD") != "AES-128" or a.get("KEYFORMAT", "identity") != "identity":
                    raise Fail("Nguồn có DRM hoặc kiểu mã hóa không hỗ trợ")
                s = s.replace(f'URI="{a["URI"]}"', f'URI="{local(a["URI"], None, ".key")}"')
        elif s.startswith("#EXT-X-MAP:"):
            a = attrs(s)
            rng = parse_range(a["BYTERANGE"], urljoin(base, a["URI"])) if a.get("BYTERANGE") else None
            s = f'#EXT-X-MAP:URI="{local(a["URI"], rng, ".mp4")}"'
        elif s.startswith("#EXT-X-BYTERANGE:"):
            byterange = s.split(":", 1)[1]
            continue
        elif not s.startswith("#"):
            url = urljoin(base, s)
            ext = Path(urlsplit(url).path).suffix.lower()
            rng = parse_range(byterange, url) if byterange else None
            s = local(s, rng, ext if ext in (".ts", ".m4s", ".mp4", ".aac", ".m4a") else ".ts")
            byterange = None
        out.append(s)

    if not jobs or len(jobs) > 20000:
        raise Fail("Playlist rỗng hoặc quá nhiều mảnh")
    print(f"Tải {len(jobs)} mảnh", flush=True)
    with ThreadPoolExecutor(8) as pool:
        futures = [pool.submit(save, url, dest, meter, rng) for url, dest, rng in jobs]
        try:
            for f in futures:
                f.result()
        except BaseException:
            pool.shutdown(cancel_futures=True)
            raise
    playlist = folder / "local.m3u8"
    playlist.write_text("\n".join(out) + "\n")
    return playlist


def fetch_hls(url, meter):
    max_h = int(os.environ.get("MAX_HEIGHT") or 1080)
    text, base = get_text(url)
    if not text.startswith("#EXTM3U"):
        raise Fail("Link không trả về playlist HLS hợp lệ")
    audio_url = None
    if "#EXT-X-STREAM-INF" in text:
        video_url, audio_url = pick_variant(text, base, max_h)
        text, base = get_text(video_url)
    tmp = WORK / "hlssrc"
    playlists = [fetch_media(text, base, tmp / "v", meter)]
    if audio_url:
        playlists.append(fetch_media(*get_text(audio_url), tmp / "a", meter))
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y"]
    for p in playlists:
        cmd += ["-allowed_extensions", "ALL", "-protocol_whitelist", "file,crypto,data", "-i", str(p)]
    cmd += ["-map", "0:v:0", "-map", "1:a:0" if audio_url else "0:a?", "-c", "copy",
            "-movflags", "+faststart", str(OUT)]
    if subprocess.run(cmd).returncode:
        raise Fail("FFmpeg không ghép được playlist (codec hoặc mảnh lỗi)")
    shutil.rmtree(tmp)


def fetch_yandex(url, meter):
    api = "https://cloud-api.yandex.net/v1/disk/public/resources"
    query = urlencode({"public_key": url})
    info = json.loads(get_text(f"{api}?{query}&limit=0")[0])
    if info.get("type") != "file":
        raise Fail("Link Yandex là thư mục: hãy chia sẻ từng file")
    if info.get("size", 0) > MAX_BYTES:
        raise Fail("File lớn hơn giới hạn MAX_SOURCE_BYTES")
    href = json.loads(get_text(f"{api}/download?{query}")[0])["href"]
    save(href, OUT, meter)
    if info.get("size") and OUT.stat().st_size != info["size"]:
        raise Fail("Dung lượng file tải về không khớp metadata Yandex")
    for algo in ("sha256", "md5"):
        if info.get(algo):
            h = hashlib.new(algo)
            with open(OUT, "rb") as f:
                while chunk := f.read(1 << 22):
                    h.update(chunk)
            if h.hexdigest() != info[algo]:
                raise Fail(f"Sai checksum {algo}")
            print(f"Checksum {algo} khớp")
            break
    return info.get("name")


def fetch_drive(url):
    dl = WORK / "dl"
    dl.mkdir(exist_ok=True)
    subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "gdown"], check=True)
    # không in output của gdown vì có chứa link
    r = subprocess.run(["gdown", url, "-O", f"{dl}/"], capture_output=True)
    files = [p for p in dl.iterdir() if p.is_file()]
    if r.returncode or not files:
        raise Fail("Không tải được từ Drive. Kiểm tra link đã chia sẻ 'Bất kỳ ai có liên kết' chưa.")
    name = files[0].name
    files[0].rename(OUT)
    return name


def fetch_direct(url, meter):
    """Link file trực tiếp; nếu nội dung hóa ra là playlist thì chuyển sang HLS."""
    final, disposition = save(url, OUT, meter)
    with open(OUT, "rb") as f:
        head = f.read(16).lstrip(b"\xef\xbb\xbf")
    if head.startswith(b"#EXTM3U"):
        OUT.unlink()
        fetch_hls(url, meter)
        return None
    m = re.search(r"filename\*=(?:UTF-8'')?([^;]+)|filename=\"?([^\";]+)", disposition, re.I)
    name = unquote(m.group(1) or m.group(2)) if m else unquote(Path(urlsplit(final).path).name)
    return name


def detect(url):
    h = host(url)
    if h in ("drive.google.com", "docs.google.com"):
        return "drive"
    if h == "yadi.sk" or re.fullmatch(r"disk\.(360\.)?yandex\.[a-z.]+", h):
        return "yandex"
    if re.fullmatch(r"(.+\.)?(mypikpak\.(com|net)|pikpak\.me)", h) and urlsplit(url).path.startswith("/s/"):
        return "pikpak"
    if urlsplit(url).path.lower().endswith(".m3u8"):
        return "m3u8"
    return "direct"


def slug(name):
    import unicodedata
    n = os.path.splitext(name)[0].replace("đ", "d").replace("Đ", "D")
    n = unicodedata.normalize("NFKD", n).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", n).strip("-")[:64].strip("-")


def source_url():
    """Đọc link từ file sự kiện thay vì env, để link không lộ ở phần env trong log."""
    if os.environ.get("FETCH_URL"):
        return os.environ["FETCH_URL"].strip()
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    return (event.get("inputs", {}).get("source_url") or "").strip()


def main():
    url = source_url()
    print(f"::add-mask::{url}")
    WORK.mkdir(exist_ok=True)
    provider, meter = detect(url), Meter()
    print(f"Nguồn: {provider} ({host(url)})", flush=True)
    if provider == "pikpak":
        raise Fail("Link chia sẻ PikPak chưa hỗ trợ. Lấy link tải trực tiếp của file trong PikPak rồi dán vào.")
    if provider == "drive":
        name = fetch_drive(url)
        meter.bytes = OUT.stat().st_size
    elif provider == "yandex":
        name = fetch_yandex(url, meter)
    elif provider == "m3u8":
        fetch_hls(url, meter)
        name = None
    else:
        name = fetch_direct(url, meter)

    if not OUT.exists() or not OUT.stat().st_size:
        raise Fail("File tải về rỗng")
    name = (name or os.environ.get("TITLE") or f"video-{os.environ.get('GITHUB_RUN_ID', '0')}.mp4")
    name = re.sub(r"[\x00-\x1f/\\]", " ", name).strip()[:200]
    seconds = time.time() - meter.start
    report = (f"Nguồn {provider}: {meter.bytes / 1e6:.0f} MB, {seconds:.0f}s, {meter.speed():.1f} MB/s; "
              f"file đầu vào {OUT.stat().st_size / 1e6:.0f} MB")
    print(report)
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a") as f:
            f.write(report + "\n")
    if env := os.environ.get("GITHUB_ENV"):
        with open(env, "a") as f:
            f.write(f"SRC_NAME={name}\n")
            if not os.environ.get("VIDEO_ID_INPUT"):
                f.write(f"VIDEO_ID={slug(name) or 'video-' + os.environ.get('GITHUB_RUN_ID', '0')}\n")


if __name__ == "__main__":
    try:
        main()
    except Fail as e:
        print(f"::error::{e}")
        sys.exit(1)
    except Exception as e:   # không in chi tiết vì có thể chứa link có token
        print(f"::error::Lỗi khi tải nguồn ({type(e).__name__})")
        sys.exit(1)
