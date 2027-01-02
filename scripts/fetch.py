#!/usr/bin/env python3
"""Tải nguồn từ link (Drive, Yandex Disk, PikPak, M3U8, DASH, trang xem (yt-dlp), link trực tiếp, magnet/.torrent) về work/input.mp4.

Chỉ dùng cho nội dung bạn sở hữu hoặc có quyền sao chép. Không xử lý DRM.
Link và header không bao giờ được in ra log (chỉ in tên máy chủ).
"""
import base64, functools, hashlib, http.client, ipaddress, json, os, re, shutil, socket, subprocess, sys, tempfile, threading, time, traceback
import urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlencode, urljoin, urlsplit, unquote

WORK = Path("work")
OUT = WORK / "input.mp4"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/131.0.0.0 Safari/537.36")
THREADS = max(1, min(32, int(os.environ.get("HLS_THREADS") or 16)))
BASE_HEADERS = {}     # Referer/Origin kiểu trình duyệt, gửi cho MỌI tên miền (kể cả CDN của mảnh)
COOKIE_JAR = {}       # tên máy chủ -> cookie do app gửi; chỉ gửi đúng tên máy chủ đó, chỉ qua https
HEADER_JAR = {}       # tên máy chủ -> header đăng nhập do app gửi; cùng quy tắc như cookie
STAGE = "playlist"    # bước đang chạy, để báo lỗi 403 rõ ràng
MAX_BYTES = int(os.environ.get("MAX_SOURCE_BYTES") or 30_000_000_000)
RESERVE = 5_000_000_000


class Fail(Exception):
    pass


def host(url):
    return (urlsplit(url).hostname or "?").lower()


@functools.lru_cache(maxsize=256)
def _public_host(hostname, port):
    """Phân giải DNS và chặn địa chỉ nội bộ; kết quả được nhớ để không tra lại cho từng mảnh."""
    try:
        infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except OSError:
        raise Fail(f"Không phân giải được tên miền {hostname}")
    if not all(ipaddress.ip_address(i[4][0]).is_global for i in infos):
        raise Fail(f"Không cho phép địa chỉ nội bộ: {hostname}")
    return True


def check_url(url):
    """Chặn SSRF: chỉ http(s) tới địa chỉ công khai. Gọi lại cho từng redirect."""
    p = urlsplit(url)
    if p.scheme not in ("http", "https") or not p.hostname or p.username:
        raise Fail("Link phải là http(s), không kèm tài khoản trong link")
    if os.environ.get("FETCH_ALLOW_PRIVATE") == "1":   # chỉ để test trên máy
        return
    _public_host(p.hostname, p.port or (80 if p.scheme == "http" else 443))


def auth_headers(url):
    """Header của đúng tên miền này: secret SOURCE_HEADERS = {"ten.mien.com": {"Authorization": "..."}},
    cộng header app gửi kèm job (chỉ qua https, ưu tiên hơn secret)."""
    sent = HEADER_JAR.get(bare(host(url)), {}) if urlsplit(url).scheme == "https" else {}
    raw = os.environ.get("SOURCE_HEADERS")
    if not raw:
        return dict(sent)
    try:
        return {**dict(json.loads(raw).get(host(url), {})), **sent}
    except (ValueError, AttributeError):
        raise Fail("Secret SOURCE_HEADERS không phải JSON đúng dạng")


def bare(h):
    return h[4:] if h.startswith("www.") else h


def cookie_headers(url):
    value = COOKIE_JAR.get(bare(host(url))) if urlsplit(url).scheme == "https" else None
    return {"Cookie": value} if value else {}


def cookie_key(raw):
    m = re.search(r"(?<!\S)ck:([a-f0-9]{32})(?!\S)", raw or "")
    return m.group(1) if m else None


def cookie_call(key, done=False):
    base, password = os.environ.get("DASH_URL") or "", os.environ.get("DASH_PASSWORD") or ""
    if not password:
        raise Fail("Thiếu secret DASH_PASSWORD để lấy cookie")
    base = (base or dash_base()).rstrip("/")
    req = urllib.request.Request(f"{base}/api/runner/cookie?key={key}" + ("&done=1" if done else ""),
                                 headers={"authorization": f"Bearer {password}", "user-agent": "vcdn-runner"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def load_cookies(key):
    """Lấy cookie từ dashboard. Che mọi giá trị trước khi làm gì khác. Lỗi thì tải không cookie."""
    global UA
    try:
        data = cookie_call(key)
    except Fail:
        raise
    except Exception as e:  # noqa: BLE001
        print(f"Không lấy được cookie ({type(e).__name__}), tải không kèm cookie", flush=True)
        return
    for e in data.get("jar") or []:
        value = e.get("cookie") or ""
        headers = e.get("headers") or {}
        secrets = [value] + [part.partition("=")[2].strip() for part in value.split(";")]
        for v in headers.values():
            secrets += [v, v.partition(" ")[2].strip()]   # "Bearer xxx": che cả phần token
        for v in secrets:
            if len(v) >= 6:
                print(f"::add-mask::{v}")
        if value:
            COOKIE_JAR[bare(e["host"])] = value
        if headers:
            HEADER_JAR[bare(e["host"])] = dict(headers)
    UA = data.get("ua") or UA
    print(f"Từ app: cookie cho {len(COOKIE_JAR)} tên miền, header cho {len(HEADER_JAR)} tên miền", flush=True)


def cookie_file():
    """Cookie dạng cookies.txt cho yt-dlp (yt-dlp tự chỉ gửi đúng tên miền). Không có cookie thì None."""
    if not COOKIE_JAR:
        return None
    rows = ["# Netscape HTTP Cookie File"]
    for h, value in COOKIE_JAR.items():
        for name in (h, "www." + h):
            for part in value.split(";"):
                k, eq, v = part.strip().partition("=")
                if eq and k and "\t" not in part:
                    rows.append("\t".join([name, "FALSE", "/", "TRUE", "2147483647", k, v]))
    fd, path = tempfile.mkstemp(suffix=".txt")
    with os.fdopen(fd, "w") as f:
        f.write("\n".join(rows) + "\n")
    return path


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a):
        return None


OPENER = urllib.request.build_opener(NoRedirect)


def open_url(url, extra=None):
    for _ in range(8):
        check_url(url)
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*",
                                                   "Accept-Language": "en-US,en;q=0.9", **BASE_HEADERS,
                                                   **auth_headers(url), **cookie_headers(url), **(extra or {})})
        try:
            r = OPENER.open(req, timeout=60)
            r.final_url = url
            return r
        except urllib.error.HTTPError as e:
            if e.code in (301, 302, 303, 307, 308) and e.headers.get("Location"):
                url = urljoin(url, e.headers["Location"])
                continue
            if e.code in (401, 403, 410):
                raise Fail(f"{host(url)} từ chối (HTTP {e.code}) ở bước: {STAGE}. Link có thể đã hết hạn, "
                           "hoặc server cần Referer (dán link trang xem sau link m3u8, cách nhau dấu cách)")
            if e.code == 404:
                raise Fail(f"{host(url)}: không tìm thấy (HTTP 404)")
            raise
    raise Fail("Quá nhiều redirect")


def retry(fn, tries=6):
    for n in range(tries):
        try:
            return fn()
        except Fail:
            raise
        except (OSError, http.client.HTTPException) as e:
            if n == tries - 1:
                raise Fail(f"Lỗi mạng sau {tries} lần thử ({type(e).__name__})")
            print(f"Thử lại lần {n + 1} ({type(e).__name__})", flush=True)
            time.sleep(min(2 ** n, 20))


def push_progress(obj):
    """Gửi tiến độ tải về dashboard. Lỗi mạng thì bỏ qua, không làm hỏng job."""
    url, key, vid = (os.environ.get(k) or "" for k in ("DASH_URL", "DASH_PASSWORD", "VIDEO_ID"))
    if not (url and key and vid):
        return
    try:
        urllib.request.urlopen(urllib.request.Request(f"{url.rstrip('/')}/api/runner/progress?id={vid}", headers={
            "authorization": f"Bearer {key}", "user-agent": "vcdn-runner",
            "x-progress": json.dumps({"src": "fetch", "stage": "download", **obj})}), timeout=10).close()
    except Exception:  # noqa: BLE001
        pass


class Meter:
    def __init__(self):
        self.bytes, self.start, self.last = 0, time.time(), time.time()
        self.provider, self.total = "", 0
        self.sent, self.sender = (time.time(), 0), None

    def report(self, done):
        now, (t, d) = time.time(), self.sent
        if not self.provider or now - t < 2 or (self.sender and self.sender.is_alive()):
            return
        speed = max(done - d, 0) / (now - t) if d else done / max(now - self.start, 1)
        self.sent = (now, done)
        obj = {"provider": self.provider, "done": done, "total": self.total, "speed": round(speed)}
        self.sender = threading.Thread(target=push_progress, args=(obj,), daemon=True)   # không chặn luồng tải
        self.sender.start()

    def add(self, n):
        self.bytes += n
        if self.bytes > MAX_BYTES:
            raise Fail(f"Nguồn lớn hơn giới hạn {MAX_BYTES / 1e9:.1f} GB (biến MAX_SOURCE_BYTES)")
        self.report(self.bytes)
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
                if size > 5e7 and not byterange:   # file đơn: biết tổng để tính thời gian còn lại
                    meter.total = size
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
    """Master playlist: lấy bản cao nhất không vượt max_h; kèm MỌI playlist tiếng và phụ đề của nhóm đó."""
    lines = [s.strip() for s in text.splitlines() if s.strip()]
    variants, media = [], []
    for i, s in enumerate(lines):
        if s.startswith("#EXT-X-MEDIA:"):
            a = attrs(s)
            if a.get("TYPE") in ("AUDIO", "SUBTITLES") and a.get("URI"):
                media.append({"type": a["TYPE"], "group": a.get("GROUP-ID", ""), "url": urljoin(base, a["URI"]),
                              "lang": a.get("LANGUAGE", ""), "name": a.get("NAME", ""),
                              "default": a.get("DEFAULT") == "YES", "forced": a.get("FORCED") == "YES"})
        elif s.startswith("#EXT-X-STREAM-INF:"):
            a = attrs(s)
            uri = next((x for x in lines[i + 1:] if not x.startswith("#")), None)
            res = a.get("RESOLUTION", "0x0").lower().split("x")
            if uri:
                variants.append((min(int(res[0]), int(res[1])), int(a.get("BANDWIDTH") or 0),
                                 urljoin(base, uri), a.get("AUDIO"), a.get("SUBTITLES")))
    if not variants:
        raise Fail("Master playlist không có biến thể nào")
    ok = [v for v in variants if v[0] <= max_h]
    best = max(ok, key=lambda v: v[:2]) if ok else min(variants, key=lambda v: v[:2])

    def pick(kind, group):
        items = [m for m in media if m["type"] == kind]
        groups = {m["group"] for m in items}
        if group is None and len(groups) == 1:      # variant không khai báo nhóm nhưng chỉ có một nhóm
            group = next(iter(groups))
        seen, out = set(), []
        for m in items:
            if m["group"] == group and m["url"] not in seen:
                seen.add(m["url"])
                out.append(m)
        return out
    audio, subs = pick("AUDIO", best[3]), pick("SUBTITLES", best[4])
    print(f"{len(variants)} biến thể, chọn {best[0] or '?'}p, {best[1] // 1000} kbps; "
          f"{len(audio)} tiếng riêng, {len(subs)} phụ đề", flush=True)
    return best[2], audio, subs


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
            s = local(s, rng, ext if ext in (".ts", ".m4s", ".mp4", ".aac", ".m4a", ".vtt", ".webvtt") else ".ts")
            byterange = None
        out.append(s)

    if not jobs or len(jobs) > 20000:
        raise Fail("Playlist rỗng hoặc quá nhiều mảnh")
    global STAGE
    STAGE = f"tải mảnh ({folder.name})"
    print(f"Tải {len(jobs)} mảnh, {THREADS} luồng", flush=True)
    with ThreadPoolExecutor(THREADS) as pool:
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


def _lang3(code):
    """ffmpeg/mkv muốn mã ngôn ngữ ISO 639-2; mã 2 chữ thì để nguyên, hls.py tự chuẩn hóa khi đọc lại."""
    return re.sub(r"[^A-Za-z0-9-]", "", code or "")[:12]


def fetch_hls(url, meter):
    """Bộ tải tự viết: hình + TẤT CẢ tiếng + TẤT CẢ phụ đề của master -> work/input.mp4 (thực chất là MKV)."""
    global STAGE
    max_h = int(os.environ.get("MAX_HEIGHT") or 1080)
    STAGE = "playlist chính"
    text, base = get_text(url)
    if not text.startswith("#EXTM3U"):
        raise Fail("Link không trả về playlist HLS hợp lệ")
    audio, subs = [], []
    if "#EXT-X-STREAM-INF" in text:
        video_url, audio, subs = pick_variant(text, base, max_h)
        STAGE = "playlist hình"
        text, base = get_text(video_url)
    tmp = WORK / "hlssrc"
    shutil.rmtree(tmp, ignore_errors=True)
    inputs = [fetch_media(text, base, tmp / "v", meter)]          # input 0 = hình
    a_meta, s_meta = [], []
    for i, m in enumerate(audio):
        STAGE = f"playlist tiếng {i + 1}"
        inputs.append(fetch_media(*get_text(m["url"]), tmp / f"a{i}", meter))
        a_meta.append(m)
    if not a_meta:
        print("Không có playlist tiếng riêng: dùng tiếng nằm sẵn trong luồng hình (nếu có)", flush=True)
    for i, m in enumerate(subs):
        STAGE = f"phụ đề {i + 1}"
        try:      # một phụ đề lỗi không được làm hỏng cả video
            inputs.append(fetch_media(*get_text(m["url"]), tmp / f"s{i}", meter))
            s_meta.append(m)
        except Fail as e:
            print(f"Bỏ phụ đề '{m['name'] or i + 1}': {e}", flush=True)
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y"]
    for p in inputs:
        cmd += ["-allowed_extensions", "ALL", "-protocol_whitelist", "file,crypto,data", "-i", str(p)]
    cmd += ["-map", "0:v:0"]
    if a_meta:
        for i in range(len(a_meta)):
            cmd += ["-map", f"{1 + i}:a:0"]
    else:
        cmd += ["-map", "0:a?"]
    for i in range(len(s_meta)):
        cmd += ["-map", f"{1 + len(a_meta) + i}:s:0"]
    cmd += ["-c:v", "copy", "-c:a", "copy"]
    if s_meta:
        cmd += ["-c:s", "srt"]
    for n, m in enumerate(a_meta):
        cmd += [f"-metadata:s:a:{n}", f"language={_lang3(m['lang']) or 'und'}",
                f"-metadata:s:a:{n}", f"title={m['name']}",
                f"-disposition:a:{n}", "default" if m["default"] else "0"]
    for n, m in enumerate(s_meta):
        cmd += [f"-metadata:s:s:{n}", f"language={_lang3(m['lang']) or 'und'}",
                f"-metadata:s:s:{n}", f"title={m['name']}",
                f"-disposition:s:{n}", "forced" if m["forced"] else "0"]
    cmd += ["-map_metadata", "-1", "-f", "matroska", str(OUT)]     # MKV chứa được nhiều tiếng + sub; tên file giữ nguyên
    if subprocess.run(cmd).returncode:
        raise Fail("FFmpeg không ghép được playlist (codec hoặc mảnh lỗi)")
    print(f"Đã ghép: 1 hình, {len(a_meta)} tiếng riêng, {len(s_meta)} phụ đề", flush=True)
    shutil.rmtree(tmp, ignore_errors=True)


def _redact(line, secrets):
    for x in secrets:
        line = line.replace(x, "<link>")
    return re.sub(r"https?://[^\s\"']+", lambda m: f"<{host(m.group(0))}>", line)


def ytdlp_ready():
    """Cài yt-dlp (kèm curl-cffi để giả vân tay TLS của trình duyệt nếu cài được). Trả về True nếu có impersonate."""
    env = {**os.environ, "PIP_BREAK_SYSTEM_PACKAGES": "1"}
    base = [sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "-U"]
    def pip(*pkgs):
        try:
            return subprocess.run(base + list(pkgs), env=env, capture_output=True, timeout=240).returncode == 0
        except subprocess.TimeoutExpired:
            return False
    if not pip("yt-dlp[default,curl-cffi]") and not pip("yt-dlp"):
        return None
    chk = subprocess.run([sys.executable, "-c", "import curl_cffi"], capture_output=True)
    return chk.returncode == 0


def run_ytdlp(url, referer, meter):
    """Tải HLS bằng yt-dlp. Trả về True nếu có file work/input.mp4; không in link ra log."""
    imp = ytdlp_ready()
    if imp is None:
        print("yt-dlp: không cài được, dùng cách tải dự phòng", flush=True)
        return False
    max_h = int(os.environ.get("MAX_HEIGHT") or 1080)
    out_dir = WORK / "ytdlp"
    secrets = [x for x in (url, referer) if x]
    for use_imp in ([True, False] if imp else [False]):
        shutil.rmtree(out_dir, ignore_errors=True)
        out_dir.mkdir(parents=True)
        cmd = [sys.executable, "-m", "yt_dlp", "--no-playlist", "--no-warnings", "--newline",
               "--concurrent-fragments", str(THREADS), "--retries", "10", "--fragment-retries", "30",
               "--retry-sleep", "fragment:exp=1:20", "--user-agent", UA,
               "-f", f"bv*[height<={max_h}]+mergeall[vcodec=none]/bv*[height<={max_h}]+ba/b[height<={max_h}]/bv*+ba/b",
               "--audio-multistreams", "--write-subs", "--sub-langs", "all,-live_chat", "--embed-subs",
               "--merge-output-format", "mkv", "--hls-prefer-native",
               "-o", str(out_dir / "video.%(ext)s")]
        for k, v in {**BASE_HEADERS, **auth_headers(url)}.items():
            if k.lower() != "user-agent":
                cmd += ["--add-header", f"{k}:{v}"]
        jar = cookie_file()
        if jar:
            cmd += ["--cookies", jar]
        if use_imp:
            cmd += ["--impersonate", "chrome"]
        cmd.append(url)
        print(f"yt-dlp: bắt đầu ({'giả trình duyệt' if use_imp else 'thường'}), {THREADS} luồng", flush=True)
        keep, last = [], 0.0
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
        for raw in proc.stdout:
            line = _redact(raw.rstrip(), secrets)
            keep = (keep + [line])[-12:]
            if "ERROR" in line or (line.startswith("[download]") and time.time() - last > 10):
                last = time.time()
                print("  " + line[:200], flush=True)
        proc.wait()
        if jar:
            os.unlink(jar)
        files = sorted((p for p in out_dir.iterdir() if p.is_file() and not p.name.endswith((".part", ".ytdl"))),
                       key=lambda p: p.stat().st_size, reverse=True)
        if proc.returncode == 0 and files:
            meter.bytes = files[0].stat().st_size
            if meter.bytes > MAX_BYTES:
                raise Fail(f"Nguồn lớn hơn giới hạn {MAX_BYTES / 1e9:.1f} GB (biến MAX_SOURCE_BYTES)")
            files[0].replace(OUT)
            shutil.rmtree(out_dir, ignore_errors=True)
            return True
        print("yt-dlp thất bại, những dòng cuối:", flush=True)
        for line in keep:
            print("  " + line[:200], flush=True)
    shutil.rmtree(out_dir, ignore_errors=True)
    return False


def _has_side_tracks(url):
    """True nếu master khai báo tiếng/phụ đề tách riêng (EXT-X-MEDIA có URI)."""
    try:
        text, _ = get_text(url)
    except Exception:
        return False
    return text.startswith("#EXTM3U") and bool(re.search(r"#EXT-X-MEDIA:[^\n]*URI=", text))


def fetch_m3u8(url, referer, meter):
    """Master có nhiều tiếng/phụ đề -> bộ tải tự viết (giữ đủ track) trước, yt-dlp dự phòng.
    Còn lại -> yt-dlp trước, bộ tải tự viết dự phòng.
    Có header đăng nhập -> chỉ bộ tải tự viết: yt-dlp gửi header thêm cho MỌI tên miền."""
    if HEADER_JAR or auth_headers(url):
        print("Nguồn cần header riêng: dùng bộ tải chỉ gửi header đúng tên miền", flush=True)
        fetch_hls(url, meter)
        return
    if _has_side_tracks(url):
        print("Master có tiếng/phụ đề tách riêng: dùng bộ tải giữ đủ track", flush=True)
        try:
            fetch_hls(url, meter)
            return
        except Fail as e:
            print(f"Bộ tải giữ đủ track thất bại ({e}); thử yt-dlp (có thể mất track)", flush=True)
            shutil.rmtree(WORK / "hlssrc", ignore_errors=True)
            if run_ytdlp(url, referer, meter):
                return
            raise
    try:
        if run_ytdlp(url, referer, meter):
            return
    except Fail:
        raise
    except Exception as e:
        print(f"yt-dlp lỗi ngoài dự kiến ({type(e).__name__}), dùng cách tải dự phòng", flush=True)
    print("Chuyển sang cách tải dự phòng (tự viết)", flush=True)
    fetch_hls(url, meter)


# ---------------------------------------------------------------- PikPak (CLI chính thức)
PK = None
VIDEO_EXT = (".mkv", ".mp4", ".m4v", ".mov", ".avi", ".ts", ".webm", ".wmv", ".flv", ".mpg", ".mpeg")


def _pk_bin():
    global PK
    if PK:
        return PK
    def find():
        for c in (shutil.which("pikpak"), Path.home() / ".local/bin/pikpak", Path.home() / ".pikpak/bin/pikpak"):
            if c and Path(c).exists():
                return str(c)
    PK = find()
    if not PK:   # cài CLI chính thức (cùng cách đã dùng trong workflow probe)
        sh = WORK / "pikpak-install.sh"
        print("Cài PikPak CLI chính thức", flush=True)
        subprocess.run(["curl", "-fsSL", "https://download.mypikpak.com/cli/install.sh", "-o", str(sh)],
                       capture_output=True, timeout=120)
        subprocess.run(["bash", str(sh)], capture_output=True, timeout=300)
        PK = find()
    if not PK:
        raise Fail("Không cài được PikPak CLI trên runner")
    return PK


def pk(args, timeout=300):
    """Chạy một lệnh pikpak, trả về (mã thoát, JSON hoặc None). Lỗi của CLI cũng là JSON, in ra stderr."""
    r = subprocess.run([_pk_bin(), "-F", "json", *args], capture_output=True, text=True, errors="replace", timeout=timeout)
    for text in (r.stdout, r.stderr):
        try:
            return r.returncode, json.loads(text)
        except ValueError:
            continue
    return r.returncode, None


def pk_error(data):
    e = data.get("error") if isinstance(data, dict) else None
    return (e.get("code", ""), e.get("reason") or e.get("message") or "") if isinstance(e, dict) else ("", "")


def _size(v):
    if isinstance(v, (int, float)):
        return int(v)
    m = re.match(r"^\s*([0-9]*\.?[0-9]+)\s*([KMGT]?)I?B?\s*$", str(v or ""), re.I)
    if not m:
        return 0
    return int(float(m.group(1)) * (1024 ** ("KMGT".find(m.group(2).upper()) + 1) if m.group(2) else 1))


def pk_items(o):
    """Mọi object có id và name trong JSON (không phụ thuộc cấu trúc cụ thể)."""
    if isinstance(o, dict):
        if "id" in o and "name" in o:
            yield {"id": str(o["id"]), "name": str(o["name"]), "folder": "folder" in str(o.get("kind", "")),
                   "size": _size(o.get("size"))}
        for v in o.values():
            yield from pk_items(v)
    elif isinstance(o, list):
        for v in o:
            yield from pk_items(v)


def pk_ls(folder_id=None):
    rc, data = pk(["ls"] + ([folder_id] if folder_id else []) + ["-l", "200"])
    if rc or pk_error(data)[0]:
        return []
    return list(pk_items(data))


def pk_share_files(sid, password, parent=None, depth=0):
    """Mọi file trong share (đi vào thư mục con tối đa 3 tầng). Không ghi gì vào drive."""
    args = ["share", "get", sid, "-l", "200"] + (["--parent", parent] if parent else []) + (["-p", password] if password else [])
    rc, data = pk(args)
    code, reason = pk_error(data)
    if rc or code or not isinstance(data, dict) or (data.get("status") not in (None, "OK")):
        why = reason or code or (data.get("status") if isinstance(data, dict) else "") or "không rõ lý do"
        raise Fail(f"PikPak không đọc được link chia sẻ: {why}")
    out = []
    for it in pk_items(data.get("file_list", data)):
        if it["folder"]:
            if depth < 3:
                out += pk_share_files(sid, password, it["id"], depth + 1)
        else:
            out.append(it)
    return out


def pk_pick(files):
    """Ưu tiên file video lớn nhất; không có thì file lớn nhất."""
    videos = [f for f in files if f["name"].lower().endswith(VIDEO_EXT)]
    pool = videos or files
    return max(pool, key=lambda f: f["size"]) if pool else None


def pk_find(name, roots, top=None, depth=0, budget=None):
    """Tìm file theo tên trong cây drive. Trả về (id file, id mục cấp trên cùng chứa nó)."""
    budget = budget if budget is not None else [60]
    for it in roots:
        if not it["folder"] and it["name"] == name:
            return it["id"], top or it["id"]
    if depth >= 3:
        return None
    for it in roots:
        if it["folder"] and budget[0] > 0:
            budget[0] -= 1
            hit = pk_find(name, pk_ls(it["id"]), top or it["id"], depth + 1, budget)
            if hit:
                return hit
    return None


def pk_download(fid, meter, secrets):
    dst, log = WORK / "pikpak.bin", WORK / "pikpak-dl.log"
    with open(log, "w") as lf:
        proc = subprocess.Popen([_pk_bin(), "download", fid, "--parallel", "8", "-o", str(dst)],
                                stdout=lf, stderr=subprocess.STDOUT)
        last = time.time()
        while proc.poll() is None:
            time.sleep(2)
            meter.report(sum(f.stat().st_size for f in WORK.glob("pikpak.bin*") if f.is_file()))
            if time.time() - last > 10:
                last = time.time()
                got = sum(f.stat().st_size for f in WORK.glob("pikpak.bin*") if f.is_file())
                print(f"  PikPak: {got / 1e6:.0f} MB, {got / 1e6 / max(time.time() - meter.start, 1):.1f} MB/s", flush=True)
                if got > MAX_BYTES:
                    proc.kill()
                    raise Fail(f"Nguồn lớn hơn giới hạn {MAX_BYTES / 1e9:.1f} GB (biến MAX_SOURCE_BYTES)")
    if proc.returncode or not dst.exists():
        print("PikPak tải thất bại, những dòng cuối:", flush=True)
        for line in log.read_text(errors="replace").replace("\r", "\n").splitlines()[-8:]:
            print("  " + _redact(line, secrets)[:200], flush=True)
        raise Fail("PikPak tải thất bại (xem các dòng trên)")
    meter.bytes = dst.stat().st_size
    dst.replace(OUT)


def dash_base():
    """Địa chỉ Worker dashboard: biến DASH_URL, không có thì hỏi Cloudflare tên miền workers.dev của tài khoản."""
    if os.environ.get("DASH_URL"):
        return os.environ["DASH_URL"].rstrip("/")
    acct, tok = os.environ.get("CLOUDFLARE_ACCOUNT_ID"), os.environ.get("CLOUDFLARE_API_TOKEN")
    if not (acct and tok):
        raise Fail("Không biết địa chỉ dashboard: đặt biến DASH_URL (Settings → Variables), ví dụ https://vcdn-dash.<tên>.workers.dev")
    req = urllib.request.Request(f"https://api.cloudflare.com/client/v4/accounts/{acct}/workers/subdomain",
                                 headers={"Authorization": f"Bearer {tok}"})
    try:
        sub = json.load(urllib.request.urlopen(req, timeout=30))["result"]["subdomain"]
    except Exception:
        raise Fail("Không tự tìm được địa chỉ dashboard: đặt biến DASH_URL (Settings → Variables)")
    return f"https://vcdn-dash.{sub}.workers.dev"


def use_pikpak_account():
    """Có chọn tài khoản trên dashboard thì lấy token của tài khoản đó thay cho secret PIKPAK_TOKEN."""
    name = (os.environ.get("PIKPAK_ACCOUNT") or "").strip()
    if not name:
        return
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,31}", name):
        raise Fail("Tên tài khoản PikPak không hợp lệ")
    key = os.environ.get("DASH_PASSWORD")
    if not key:
        raise Fail("Thiếu secret DASH_PASSWORD để lấy token PikPak từ dashboard")
    req = urllib.request.Request(f"{dash_base()}/api/runner/pikpak?account={name}",
                                 headers={"Authorization": f"Bearer {key}", "User-Agent": "vcdn-runner"})
    try:
        data = json.load(urllib.request.urlopen(req, timeout=30))
    except urllib.error.HTTPError as e:
        try:
            why = json.load(e).get("error", "")
        except Exception:
            why = ""
        raise Fail(f"Dashboard không đưa token PikPak (HTTP {e.code}): {why}")
    except Exception as e:
        raise Fail(f"Không gọi được dashboard để lấy token PikPak ({type(e).__name__})")
    token = data.get("token") or ""
    if not token:
        raise Fail("Dashboard trả token rỗng")
    print(f"::add-mask::{token}", flush=True)   # log của repo public ai cũng xem được
    exp = data.get("exp")
    if exp and exp < time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime()):
        raise Fail(f"Token PikPak của tài khoản \"{name}\" đã hết hạn ({exp[:10]}). Lấy token mới và đổi ở dashboard → Cài đặt")
    os.environ["PIKPAK_TOKEN"] = token
    print(f"PikPak: dùng tài khoản \"{name}\" từ dashboard", flush=True)


def fetch_pikpak(url, password, meter):
    global STAGE
    use_pikpak_account()
    if not os.environ.get("PIKPAK_TOKEN"):
        raise Fail("Cần secret PIKPAK_TOKEN (Settings → Secrets and variables → Actions)")
    m = re.search(r"/s/([A-Za-z0-9_-]+)", urlsplit(url).path)
    if not m:
        raise Fail("Không đọc được mã chia sẻ trong link PikPak")
    sid = m.group(1)
    secrets = [x for x in (url, sid, password) if x]
    STAGE = "đọc link chia sẻ PikPak"
    files = pk_share_files(sid, password)
    best = pk_pick(files)
    if not best:
        raise Fail("Link PikPak không có file nào")
    print(f"PikPak: {len(files)} file trong link, chọn file video lớn nhất ({best['size'] / 1e6:.0f} MB)", flush=True)
    if best["size"] > MAX_BYTES:
        raise Fail(f"File lớn hơn giới hạn {MAX_BYTES / 1e9:.1f} GB (biến MAX_SOURCE_BYTES)")

    STAGE = "tìm file trong drive của bạn"
    rc, data = pk(["get", best["id"]])
    own_id = best["id"] if rc == 0 and not pk_error(data)[0] else None
    if not own_id:
        hit = pk_find(best["name"], pk_ls())
        own_id = hit[0] if hit else None
    if own_id:
        print("PikPak: file đã có trong drive của bạn, tải thẳng (không restore, không xoá gì)", flush=True)
        STAGE = "tải file từ PikPak"
        pk_download(own_id, meter, secrets)
        return best["name"]

    STAGE = "restore link chia sẻ vào drive"
    before = {i["id"] for i in pk_ls()}
    rc, data = pk(["share", "restore", sid, "-f", best["id"]] + (["-p", password] if password else []))
    code, reason = pk_error(data)
    if rc or code:
        if code == "FILE_RESTORE_OWN":
            raise Fail("Link là của chính bạn nhưng không tìm thấy file trong drive; hãy chạy workflow PikPak test để kiểm tra")
        raise Fail(f"PikPak restore lỗi: {reason or code or 'không rõ lý do'}")
    time.sleep(5)
    new = [i for i in pk_ls() if i["id"] not in before]
    hit = pk_find(best["name"], new)
    if not hit:
        raise Fail("Đã restore nhưng không thấy file trong drive; kiểm tra thùng rác và dung lượng PikPak")
    try:
        STAGE = "tải file từ PikPak"
        pk_download(hit[0], meter, secrets)
    finally:   # chỉ dọn đúng mục cấp trên cùng chứa file vừa restore
        pk(["rm", hit[1]])
    return best["name"]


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


def fetch_drive(url, meter):
    dl = WORK / "dl"
    dl.mkdir(exist_ok=True)
    subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "gdown"], check=True)
    # không in output của gdown vì có chứa link
    stop = threading.Event()

    def watch():   # gdown không cho biết tiến độ nên đo dung lượng đã ghi xuống đĩa
        while not stop.wait(2):
            try:
                meter.report(sum(p.stat().st_size for p in dl.iterdir() if p.is_file()))
            except OSError:
                pass

    threading.Thread(target=watch, daemon=True).start()
    try:
        r = subprocess.run(["gdown", url, "-O", f"{dl}/"], capture_output=True)
    finally:
        stop.set()
    files = [p for p in dl.iterdir() if p.is_file()]
    if r.returncode or not files:
        raise Fail("Không tải được từ Drive. Kiểm tra link đã chia sẻ 'Bất kỳ ai có liên kết' chưa.")
    name = files[0].name
    files[0].rename(OUT)
    return name


def fetch_direct(url, meter, referer=None):
    """Link file trực tiếp; nếu nội dung hóa ra là playlist thì chuyển sang HLS."""
    final, disposition = save(url, OUT, meter)
    with open(OUT, "rb") as f:
        head = f.read(16).lstrip(b"\xef\xbb\xbf")
    if head.startswith(b"#EXTM3U"):
        OUT.unlink()
        fetch_m3u8(url, referer, meter)
        return None
    m = re.search(r"filename\*=(?:UTF-8'')?([^;]+)|filename=\"?([^\";]+)", disposition, re.I)
    name = unquote(m.group(1) or m.group(2)) if m else unquote(Path(urlsplit(final).path).name)
    return name


def fetch_torrent(url, provider, meter, list_only=False):
    """magnet hoặc link .torrent: lấy metadata, chọn file (MAGNET_FILES, mặc định video lớn nhất) rồi tải bằng aria2."""
    import magnet
    def get(u, dest):
        dest.parent.mkdir(parents=True, exist_ok=True)
        if provider != "upload":
            save(u, dest, Meter())
            return
        base, key = os.environ.get("DASH_URL") or "", os.environ.get("DASH_PASSWORD") or ""
        if not (base and key):
            raise Fail("Thiếu biến DASH_URL hoặc secret DASH_PASSWORD để lấy file torrent từ dashboard")
        req = urllib.request.Request(f"{base.rstrip('/')}/api/runner/torrent?key={u.split(':', 1)[1]}",
                                     headers={"authorization": f"Bearer {key}", "user-agent": "vcdn-runner"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                dest.write_bytes(base64.b64decode(json.load(r)["data"]))
        except (OSError, ValueError, KeyError) as e:
            raise Fail(f"Không lấy được file torrent từ dashboard ({type(e).__name__}); file chỉ lưu 7 ngày")
    try:
        name, size = magnet.run(url, os.environ.get("MAGNET_FILES", ""), get if provider in ("torrent", "upload") else None, list_only)
    except magnet.MagnetFail as e:
        raise Fail(str(e))
    meter.bytes = size
    return name


def detect(url):
    if url.startswith("torrent:"):
        return "upload"
    if url.lower().startswith("magnet:"):
        return "magnet"
    if urlsplit(url).path.lower().endswith(".torrent"):
        return "torrent"
    h = host(url)
    if h in ("drive.google.com", "docs.google.com"):
        return "drive"
    if h == "yadi.sk" or re.fullmatch(r"disk\.(360\.)?yandex\.[a-z.]+", h):
        return "yandex"
    if re.fullmatch(r"(.+\.)?(mypikpak\.(com|net)|pikpak\.me)", h) and urlsplit(url).path.startswith("/s/"):
        return "pikpak"
    path = urlsplit(url).path.lower()
    if path.endswith(".m3u8"):
        return "m3u8"
    if path.endswith(".mpd"):
        return "dash"
    return "direct"


def is_page(url):
    """Link không có đuôi video: hỏi máy chủ xem là file hay trang web. Trang web, DASH hoặc bị từ chối -> yt-dlp."""
    if urlsplit(url).path.lower().endswith(VIDEO_EXT):
        return False
    check_url(url)
    try:
        with open_url(url) as r:
            kind = (r.headers.get("Content-Type") or "").lower()
    except (Fail, urllib.error.HTTPError):
        return True
    except (OSError, http.client.HTTPException):
        return False          # lỗi mạng: để đường tải trực tiếp tự thử lại
    return "text/html" in kind or "dash+xml" in kind


def fetch_page(url, referer, meter):
    """Link trang xem hoặc DASH: giao cho yt-dlp. referer chỉ gửi khi người dùng tự dán."""
    import ytdlp_page
    check_url(url)
    try:
        name = ytdlp_page.fetch(url, referer, OUT, WORK, MAX_BYTES, THREADS, push_progress_ytdlp, cookie_file())
    except ytdlp_page.PageFail as e:
        raise Fail(f"{host(url)}: {e}")
    meter.bytes = OUT.stat().st_size
    return name


def push_progress_ytdlp(obj):
    threading.Thread(target=push_progress, args=(obj,), daemon=True).start()


def slug(name):
    import unicodedata
    n = os.path.splitext(name)[0].replace("đ", "d").replace("Đ", "D")
    n = unicodedata.normalize("NFKD", n).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", n).strip("-")[:64].strip("-")


def source_url():
    """Đọc link từ file sự kiện thay vì env, để link không lộ ở phần env trong log.
    Chấp nhận cả đoạn "Copy link" của app (link + tên file + lời nhắn): lấy link http(s) đầu tiên làm nguồn,
    link thứ hai (nếu có) làm Referer, và "pw:xxxx" làm mật khẩu. Trả về (link, referer, mật khẩu, nguyên văn)."""
    if os.environ.get("FETCH_URL"):
        raw = os.environ["FETCH_URL"].strip()
    else:
        event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
        raw = (event.get("inputs", {}).get("source_url") or "").strip()
        if os.environ.get("FILE_INDEX"):   # đợt nhiều link: lấy đúng link của máy này
            from registry import links
            raw = links(event.get("inputs", {}).get("source_urls"))[int(os.environ["FILE_INDEX"])]
    if not raw:
        return "", None, None, ""
    if re.fullmatch(r"torrent:[a-f0-9]{32}", raw):
        return raw, None, None, raw
    mag = re.search(r"(?i)\bmagnet:\?\S+", raw)   # magnet phải xét TRƯỚC: tham số tr=http://... sẽ bị nhặt nhầm làm link
    if mag:
        return mag.group(0), None, None, raw
    urls = [u.rstrip(".,;)") for u in re.findall(r"https?://[^\s]+", raw)]
    if not urls:
        raise Fail("Không thấy link http(s) trong ô source_url")
    pw = re.search(r"(?i)(?<![A-Za-z])(?:pw|pass|pwd|password)\s*[:=]\s*(\S+)", raw)
    return urls[0], (urls[1] if len(urls) > 1 else None), (pw.group(1) if pw else None), raw


def main():
    url, referer, password, raw = source_url()
    for x in (url, referer, password, raw if "\n" not in raw else None):
        if x:
            print(f"::add-mask::{x}")
    key = cookie_key(raw)
    if key:
        load_cookies(key)
    provider, meter = detect(url), Meter()
    if provider not in ("magnet", "torrent", "upload"):
        meter.provider = provider
    if provider == "magnet":   # che luôn mã hash 40 ký tự và tên hiển thị (dn=) vì aria2 hoặc ffmpeg có thể in ra
        for h in re.findall(r"(?i)btih:([a-z0-9]{32,40})", url):
            print(f"::add-mask::{h}")
    WORK.mkdir(exist_ok=True)
    if provider not in ("magnet", "upload"):
        ref = referer or f"{urlsplit(url).scheme}://{urlsplit(url).netloc}/"
        BASE_HEADERS.update({"Referer": ref, "Origin": ref.rstrip("/") if not referer else
                             f"{urlsplit(ref).scheme}://{urlsplit(ref).netloc}"})
    print(f"Nguồn: {provider}" + ("" if provider in ("magnet", "upload") else f" ({host(url)})"), flush=True)
    if len(sys.argv) > 1 and sys.argv[1] == "list":   # chỉ liệt kê file của torrent (workflow magnet-list)
        if provider not in ("magnet", "torrent"):
            raise Fail("Chế độ list chỉ dùng cho magnet hoặc link .torrent")
        fetch_torrent(url, provider, meter, list_only=True)
        return
    if provider in ("magnet", "torrent", "upload"):
        name = fetch_torrent(url, provider, meter)
    elif provider == "pikpak":
        name = fetch_pikpak(url, password, meter)
    elif provider == "drive":
        name = fetch_drive(url, meter)
        meter.bytes = OUT.stat().st_size
    elif provider == "yandex":
        name = fetch_yandex(url, meter)
    elif provider == "m3u8":
        check_url(url)
        fetch_m3u8(url, referer, meter)
        name = None
    elif provider == "dash" or is_page(url):
        meter.provider = provider = "yt-dlp"
        name = fetch_page(url, referer, meter)
    else:
        name = fetch_direct(url, meter, referer)

    if not OUT.exists() or not OUT.stat().st_size:
        raise Fail("File tải về rỗng")
    if key and (COOKIE_JAR or HEADER_JAR):
        try:
            cookie_call(key, done=True)
        except Exception:  # noqa: BLE001
            pass   # KV tự xóa sau 12 giờ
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
    except Exception as e:   # không in nội dung lỗi vì có thể chứa link có token; chỉ in loại lỗi và vị trí
        fr = traceback.extract_tb(e.__traceback__)[-1]
        print(f"::error::Lỗi khi tải nguồn ({type(e).__name__}) tại {fr.name}, dòng {fr.lineno}, bước: {STAGE}")
        sys.exit(1)
