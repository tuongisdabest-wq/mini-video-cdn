"""Tải link trang xem và DASH (.mpd) bằng yt-dlp, tối đa 1080p. Được scripts/fetch.py gọi.

Chỉ dùng cho nội dung bạn sở hữu hoặc có quyền sao chép. Không xử lý DRM. Không in link ra log.
"""
import json, os, re, shutil, subprocess, sys, tempfile, time
from urllib.parse import urlsplit

MAX_RES = 1080
EXTRA_LANGS = ("vi", "en")   # ngoài tiếng gốc, giữ thêm lồng tiếng của các ngôn ngữ này
COOKIES = None   # file cookie tạm, chỉ có khi tải YouTube và có secret YT_COOKIES


class PageFail(Exception):
    pass


# (loại, mẫu nhận diện trong lỗi yt-dlp, thông báo). Thứ tự quan trọng: cái cụ thể đứng trước.
ERRORS = [
    ("drm", r"drm", "Video có DRM, không tải được"),
    ("bot", r"not a bot|captcha|cloudflare anti-bot", "Trang chặn IP máy chủ (đòi xác minh không phải bot)"),
    ("login", r"log(ged)?[ -]?in|sign ?in|--cookies|private video|members?[- ]only|registered users",
     "Video cần đăng nhập hoặc để riêng tư, chưa hỗ trợ"),
    ("geo", r"not available (in|from) your (country|location)|geo.?restrict", "Video bị chặn theo quốc gia của máy chủ"),
    ("gone", r"video (is )?(unavailable|not available)|has been removed|HTTP Error (404|410)",
     "Video không tồn tại hoặc đã bị gỡ"),
    ("unsupported", r"unsupported url|no video formats|no video could be found",
     "Trang này chưa được hỗ trợ (yt-dlp không tìm thấy video)"),
    ("blocked", r"HTTP Error (401|403|429)|forbidden|too many requests",
     "Trang từ chối máy chủ (403/429). Thử dán thêm link trang xem làm Referer"),
    ("network", r"timed out|connection (reset|refused|aborted)|temporary failure|HTTP Error 5\d\d|incomplete|SSL",
     "Lỗi mạng khi tải, thử chạy lại sau"),
]


def classify(text):
    for kind, pattern, message in ERRORS:
        if re.search(pattern, text, re.I):
            return kind, message
    return "extractor", "yt-dlp không đọc được trang này (có thể trang vừa đổi cấu trúc)"


def install(nightly=False):
    """Cài yt-dlp mới nhất + deno (YouTube cần trình chạy JS). Trả về True nếu cài được."""
    env = {**os.environ, "PIP_BREAK_SYSTEM_PACKAGES": "1"}
    base = [sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "-U"]
    if nightly:
        base.append("--pre")
    for pkgs in (["yt-dlp[default,curl-cffi]", "deno"], ["yt-dlp[default]"], ["yt-dlp"]):
        try:
            if subprocess.run(base + pkgs, env=env, capture_output=True, timeout=300).returncode == 0:
                return True
        except subprocess.TimeoutExpired:
            pass
    return False


def versions():
    def first(cmd):
        try:
            return subprocess.run(cmd, capture_output=True, text=True, timeout=60).stdout.split("\n")[0].strip()
        except (OSError, subprocess.TimeoutExpired):
            return ""
    print(f"yt-dlp {first([sys.executable, '-m', 'yt_dlp', '--version']) or '?'}; "
          f"{first(['ffmpeg', '-version'])[:60] or 'CHƯA CÓ FFmpeg'}", flush=True)


def can_impersonate():
    return subprocess.run([sys.executable, "-c", "import curl_cffi"], capture_output=True).returncode == 0


def redact(line, secrets):
    for s in secrets:
        line = line.replace(s, "<link>")
    return re.sub(r"https?://[^\s\"']+", "<link>", line)


def cookie_file(url):
    """Secret YT_COOKIES -> file tạm chỉ giữ cookie YouTube/Google. Link trang khác không dùng."""
    raw = os.environ.get("YT_COOKIES") or ""
    host = (urlsplit(url).hostname or "").lower()
    if not raw.strip() or not re.fullmatch(r"(.+\.)?(youtube\.com|youtu\.be)", host):
        return None
    rows = []
    for line in raw.splitlines():
        cols = line.split("\t")
        if len(cols) == 7 and re.search(r"(^|\.)(youtube|google)\.com$", cols[0].replace("#HttpOnly_", "")):
            rows.append(line)
    if not rows:
        print("YT_COOKIES sai định dạng cookies.txt, bỏ qua", flush=True)
        return None
    fd, path = tempfile.mkstemp(suffix=".txt")
    with os.fdopen(fd, "w") as f:
        f.write("# Netscape HTTP Cookie File\n" + "\n".join(rows) + "\n")
    print("yt-dlp: dùng cookie YouTube", flush=True)
    return path


def base_cmd(referer, impersonate):
    cmd = [sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-playlist", "--no-warnings"]
    if COOKIES:
        cmd += ["--cookies", COOKIES]
    if referer:
        cmd += ["--referer", referer]
    if impersonate:
        cmd += ["--impersonate", "chrome"]
    return cmd


def probe(url, referer, impersonate):
    """Đọc thông tin video, chưa tải. Trả về (info, lỗi)."""
    cmd = base_cmd(referer, impersonate) + ["--flat-playlist", "-J", "--", url]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=300)
    except subprocess.TimeoutExpired:
        return None, "ERROR: timed out"
    if p.returncode:
        return None, p.stderr[-2000:]
    try:
        return json.loads(p.stdout), ""
    except ValueError:
        return None, p.stderr[-2000:] or "ERROR: unsupported url"


def pick_format(info):
    """Hình tốt nhất + tiếng gốc, thêm lồng tiếng vi/en nếu trang tách riêng."""
    best = {}   # ngôn ngữ -> format tiếng tốt nhất (yt-dlp xếp formats từ kém đến tốt)
    for f in info.get("formats") or []:
        if f.get("vcodec") == "none" and f.get("acodec") not in (None, "none") and not f.get("has_drm"):
            best[(f.get("language") or "").split("-")[0].lower()] = f
    extra = [best[lang] for lang in EXTRA_LANGS if lang in best]
    if len(best) < 2 or not extra:
        return "bv*+ba/b"
    main = max(best.values(), key=lambda f: f.get("language_preference") or 0)
    ids = [main["format_id"]] + [f["format_id"] for f in extra if f["format_id"] != main["format_id"]]
    return "bv*+" + "+".join(ids) + "/bv*+ba/b"


def download(url, referer, impersonate, fmt, subs, out_dir, max_bytes, threads, secrets, progress):
    cmd = base_cmd(referer, impersonate) + [
        "--newline", "--concurrent-fragments", str(threads), "--retries", "10", "--fragment-retries", "30",
        "--retry-sleep", "http:exp=1:20", "--retry-sleep", "fragment:exp=1:20",
        "--abort-on-unavailable-fragments", "--max-filesize", str(max_bytes),
        "-f", fmt, "-S", f"res:{MAX_RES},vcodec:h264,fps,acodec:aac", "--audio-multistreams",
        "--merge-output-format", "mkv", "--remux-video", "mkv", "--progress",
        "--progress-template",
        "download:PROG %(progress.downloaded_bytes)s %(progress.total_bytes,progress.total_bytes_estimate)s "
        "%(progress.speed)s",
        "-o", str(out_dir / "video.%(ext)s")]
    if subs:
        cmd += ["--write-subs", "--sub-langs", "all,-live_chat", "--embed-subs"]
    cmd += ["--", url]
    keep, sent, logged = [], 0.0, 0.0
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    for raw in proc.stdout:
        line = raw.rstrip()
        if line.startswith("PROG "):
            done, total, speed = (int(float(x)) if re.fullmatch(r"[\d.]+", x) else 0 for x in line.split()[1:4])
            now = time.time()
            if progress and now - sent >= 3:
                sent = now
                progress({"provider": "yt-dlp", "done": done, "total": total, "speed": speed})
            if now - logged >= 15:
                logged = now
                print(f"  đã tải {done / 1e6:.0f} MB, {speed / 1e6:.1f} MB/s", flush=True)
            continue
        line = redact(line, secrets)
        keep = (keep + [line])[-15:]
        if "ERROR" in line:
            print("  " + line[:200], flush=True)
    proc.wait()
    done = out_dir / "video.mkv"     # mọi nguồn đều được gộp/đổi vỏ sang MKV
    if not done.exists():
        done = None
    errors = "\n".join(line for line in keep if "ERROR" in line)
    if proc.returncode == 0 and done:
        return done, ""
    if proc.returncode == 0 and any("max-filesize" in line for line in keep):
        raise PageFail(f"Nguồn lớn hơn giới hạn {max_bytes / 1e9:.1f} GB (biến MAX_SOURCE_BYTES)")
    return None, errors or "ERROR: incomplete, không có file kết quả"


def fetch(url, referer, out, work, max_bytes, threads, progress=None, cookies=None):
    """Như _fetch, có kèm cookie YouTube; file cookie tạm luôn bị xóa sau khi tải."""
    global COOKIES
    COOKIES = cookies or cookie_file(url)
    try:
        return _fetch(url, referer, out, work, max_bytes, threads, progress)
    finally:
        if COOKIES:
            os.unlink(COOKIES)
            COOKIES = None


def _fetch(url, referer, out, work, max_bytes, threads, progress):
    """Tải về `out`. Trả về tên file (theo tên video). Lỗi thì ném PageFail với lý do rõ ràng."""
    if not install():
        raise PageFail("Không cài được yt-dlp")
    versions()
    secrets = [x for x in (url, referer) if x]
    out_dir = work / "ytdlp"
    shutil.rmtree(out_dir, ignore_errors=True)
    out_dir.mkdir(parents=True)
    impersonate, nightly, subs, network_tries = False, False, True, 0
    while True:
        print(f"yt-dlp: đọc trang ({'giả trình duyệt' if impersonate else 'thường'}"
              f"{', bản nightly' if nightly else ''})", flush=True)
        info, error = probe(url, referer, impersonate)
        if info:
            if info.get("_type") in ("playlist", "multi_video"):
                raise PageFail("Link là playlist hoặc trang nhiều video, hãy dán link từng video")
            if info.get("is_live") or info.get("live_status") == "is_upcoming":
                raise PageFail("Video đang phát trực tiếp hoặc chưa chiếu, chỉ nhận video đã có sẵn")
            formats = info.get("formats") or [info]
            if all(f.get("has_drm") is True for f in formats):
                raise PageFail("Video có DRM, không tải được")
            done, error = download(url, referer, impersonate, pick_format(info), subs, out_dir,
                                   max_bytes, threads, secrets, progress)
            if done:
                done.replace(out)
                shutil.rmtree(out_dir, ignore_errors=True)
                title = re.sub(r" \(1\)$", "", info.get("title") or "")
                title = re.sub(r"[\x00-\x1f/\\.]", " ", title).strip()[:150]
                print(f"yt-dlp: xong ({info.get('extractor_key') or '?'})", flush=True)
                return f"{title or 'video'}.mp4"
        kind, message = classify(error)
        print(f"yt-dlp lỗi ({kind}): {redact(error, secrets).strip()[-300:]}", flush=True)
        # thử lại đúng theo loại lỗi; mỗi cách chỉ một lần
        if subs and re.search(r"ERROR[^\n]*subtitle", error, re.I):
            subs = False
            print("Phụ đề lỗi: tải lại không kèm phụ đề", flush=True)
        elif kind == "network" and network_tries < 2:
            network_tries += 1        # giữ file .part để tải tiếp
            time.sleep(10 * network_tries)
        elif kind in ("bot", "blocked", "unsupported", "extractor") and not impersonate and can_impersonate():
            impersonate = True
        elif kind in ("blocked", "extractor") and not nightly and install(nightly=True):
            nightly = True
            versions()
        else:
            shutil.rmtree(out_dir, ignore_errors=True)
            raise PageFail(message)
