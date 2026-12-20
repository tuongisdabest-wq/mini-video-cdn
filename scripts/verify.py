#!/usr/bin/env python3
"""Kiểm tra HLS (fMP4 hoặc MPEG-TS cũ), gồm tiếng và phụ đề.

  verify.py https://ten.pages.dev [video_id]   sau khi deploy: chỉ kiểm tra HTTP (không chạy ffmpeg)
  verify.py --dir thu_muc_hls                  trước khi deploy: cấu trúc + ffmpeg trên đĩa

Sau deploy: playlist, init, mảnh đầu mỗi luồng, rồi HEAD song song MỌI mảnh.
Trên đĩa: đọc lướt cả video (-c copy) và giải mã 3 đoạn 10 giây; đặt VERIFY_FULL=1 để giải mã hết."""
import http.client, json, os, re, subprocess, sys, threading, time, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urljoin, urlparse, urlsplit

ATTR = re.compile(r'([A-Z0-9-]+)=("[^"]*"|[^,]*)')


def get(url, rng=None):
    h = {"User-Agent": "vcdn-verify/1"}
    if rng:
        h["Range"] = rng
    with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=30) as r:
        return r.status or 200, r.headers, r.read()


_TL = threading.local()


def head_fast(url):
    """HEAD qua kết nối giữ sẵn của luồng (không bắt tay TLS lại cho từng mảnh). Chỉ để xác nhận mảnh ổn:
    None = ổn; mọi trường hợp khác trả về chuỗi, và head() hỏi lại bằng urllib để có kết luận chắc chắn."""
    u = urlsplit(url)
    key = (u.scheme, u.netloc)
    conns = _TL.__dict__.setdefault("conns", {})
    path = (u.path or "/") + (f"?{u.query}" if u.query else "")
    for attempt in (0, 1):   # kết nối giữ sẵn có thể bị server đóng: mở lại một lần
        c = conns.get(key)
        if c is None:
            cls = http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection
            c = conns[key] = cls(u.netloc, timeout=30)
        try:
            c.request("HEAD", path, headers={"User-Agent": "vcdn-verify/1"})
            r = c.getresponse()
            r.read()
            ctype = (r.getheader("content-type") or "").lower()
            return None if r.status == 200 and "text/html" not in ctype else f"HTTP {r.status}"
        except Exception:   # noqa: BLE001
            c.close()
            conns.pop(key, None)
    return "lỗi kết nối"


def head(url):
    """HEAD một mảnh. Trả về None nếu ổn, ngược lại là lý do lỗi."""
    if head_fast(url) is None:
        return None
    return head_slow(url)


def head_slow(url):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "vcdn-verify/1"}, method="HEAD")
        with urllib.request.urlopen(req, timeout=30) as r:
            if "text/html" in (r.headers.get("content-type") or "").lower():
                return "trả về HTML"
            return None if r.status == 200 else f"HTTP {r.status}"
    except Exception as e:
        return str(e)


def head_all(urls, rounds=4, workers=int(os.environ.get("VERIFY_WORKERS") or 48)):
    """HEAD song song; mảnh lỗi được thử lại (Pages có thể chưa lan truyền xong)."""
    bad = {u: None for u in urls}
    with ThreadPoolExecutor(workers) as pool:
        for i in range(rounds):
            if i:
                time.sleep(5 * i)
            todo = list(bad)
            bad = {u: why for u, why in zip(todo, pool.map(head, todo)) if why}
            if not bad:
                break
    return bad


def pick_sample(urls, frac):
    """VERIFY_SAMPLE (0-1, mặc định tắt = HEAD mọi mảnh): chỉ HEAD một phần mảnh. Luôn giữ 10 mảnh đầu + 10 mảnh cuối của MỖI thư mục luồng
    (mất file thường mất ở đầu/cuối lô upload), mọi file không phải mảnh hình/tiếng (vtt...), và cứ mỗi k mảnh lấy một. Phim ngắn (<200 mảnh) kiểm hết."""
    if not 0 < frac < 1 or len(urls) < 200:
        return urls
    step = max(2, round(1 / frac))
    keep, by_dir = set(), {}
    for i, u in enumerate(urls):
        path = u.split("?")[0]
        if i % step == 0 or not path.endswith((".m4s", ".ts", ".mp4")):
            keep.add(u)
        by_dir.setdefault(path.rsplit("/", 1)[0], []).append(u)
    for lst in by_dir.values():
        keep.update(lst[:10] + lst[-10:])
    return [u for u in urls if u in keep]


def peek(url, n=16):
    """Đọc vài byte đầu rồi đóng (Pages bỏ qua Range và trả cả file)."""
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "vcdn-verify/1"}), timeout=30) as r:
        return r.status or 200, r.read(n)


def wait(url, tries=100):   # hỏi mỗi 1,5s (trước 5s x 30): playlist thường lên sau vài giây
    for _ in range(tries):
        try:
            st, h, body = get(url)
            if body.startswith(b"#EXTM3U"):
                return st, h, body
        except urllib.error.URLError as e:
            print("chờ:", e)
        time.sleep(1.5)
    sys.exit(f"Không tải được playlist: {url}")


RETRY_S = float(os.environ.get("VERIFY_RETRY_S") or 60)   # tổng thời gian thử lại một playlist/init/mảnh đầu bị 404/5xx


def retry(fn, url, is_http, warns, label):
    """fn(url); với URL công khai thì 404/5xx/lỗi mạng được thử lại tới RETRY_S giây (file vừa deploy có thể chưa lan
    truyền xong; trước đây chỉ master được chờ, playlist con chỉ thử đúng một lần). Hết hạn vẫn lỗi thì ném lỗi như cũ.
    Nếu phải thử lại mới được thì ghi CẢNH BÁO (kèm số giây): đó là bằng chứng lan truyền chậm, không bị giấu."""
    t0, delay, first = time.time(), 2.0, None
    while True:
        try:
            out = fn(url)
            if first:
                warns.append(f"{label}: lần đầu {first}, tải được sau {time.time() - t0:.0f}s (file mới deploy chưa lan truyền xong)")
            return out
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:   # HTTPError là con của URLError
            code = getattr(e, "code", None)
            if not (is_http and (code is None or code in (404, 429, 500, 502, 503, 504))) or time.time() - t0 >= RETRY_S:
                raise
            first = first or (f"HTTP {code}" if code else type(e).__name__)
        time.sleep(delay)
        delay = min(delay * 1.5, 8)


def diag(url):
    """Chẩn đoán lỗi 404: hỏi CÙNG đường dẫn trên URL deployment riêng (biến DEPLOY_URL). Hai URL khác nhau là manh mối
    (alias/lan truyền), không tự chứng minh nguyên nhân; cả hai cùng 404 thì nghi manifest/upload/cấu trúc gói."""
    base = (os.environ.get("DEPLOY_URL") or "").rstrip("/")
    u, b = urlsplit(url), urlsplit(base)
    if not base or u.netloc == b.netloc:
        return ""
    try:
        req = urllib.request.Request(f"{base}{u.path}", headers={"User-Agent": "vcdn-verify/1"}, method="HEAD")
        with urllib.request.urlopen(req, timeout=30) as r:
            code = r.status
    except urllib.error.HTTPError as e:
        code = e.code
    except Exception as e:   # noqa: BLE001
        return f" [URL deployment {b.netloc}: lỗi {type(e).__name__}]"
    return f" [cùng đường dẫn trên URL deployment {b.netloc}: HTTP {code}]"


def attrs(line):
    return {k: v.strip('"') for k, v in ATTR.findall(line.split(":", 1)[1])}


def parse_master(text):
    media, variants, lines = [], [], text.splitlines()
    for i, l in enumerate(lines):
        if l.startswith("#EXT-X-MEDIA:"):
            media.append(attrs(l))
        elif l.startswith("#EXT-X-STREAM-INF:"):
            a = attrs(l)
            nxt = lines[i + 1] if i + 1 < len(lines) else ""
            a["URI"] = nxt if nxt and not nxt.startswith("#") else None
            variants.append(a)
    return media, variants


def check_media(url, is_http, errs, warns, label, pending):
    """Kiểm tra một media playlist cùng init và mảnh. Trả về tổng thời lượng."""
    try:
        _, h, body = retry(get, url, is_http, warns, label)
    except Exception as e:
        errs.append(f"{label}: không tải được playlist ({e}){diag(url) if is_http else ''}")
        return 0
    text = body.decode(errors="replace")
    if not text.startswith("#EXTM3U"):
        errs.append(f"{label}: không phải playlist HLS")
        return 0
    if is_http and "mpegurl" not in (h.get("content-type") or "").lower():
        warns.append(f"{label}: Content-Type playlist là {h.get('content-type')}")
    if "#EXT-X-ENDLIST" not in text:
        errs.append(f"{label}: thiếu EXT-X-ENDLIST (không phải VOD)")
    segs, total, dur = [], 0.0, 0.0
    m = re.search(r'#EXT-X-MAP:URI="([^"]+)"', text)
    for l in text.splitlines():
        if l.startswith("#EXTINF:"):
            dur = float(l[8:].split(",")[0])
            total += dur
        elif l and not l.startswith("#"):
            segs.append(l)
    if not segs:
        errs.append(f"{label}: không có mảnh nào")
        return 0
    if is_http:   # tồn tại: HEAD tất cả sau; định dạng: chỉ xem mảnh đầu
        pending.extend(urljoin(url, s) for s in segs)
    todo = segs[:1] if is_http else segs
    kinds = {Path(urlparse(s).path).suffix for s in segs}
    if m:
        try:
            _, ih, ib = retry(get, urljoin(url, m.group(1)), is_http, warns, f"{label} init")
            if ib[4:8] != b"ftyp":
                errs.append(f"{label}: init segment không phải MP4 (thiếu ftyp)")
            if is_http and "mp4" not in (ih.get("content-type") or "").lower():
                warns.append(f"{label}: Content-Type init là {ih.get('content-type')}")
        except Exception as e:
            errs.append(f"{label}: không tải được init ({e}){diag(urljoin(url, m.group(1))) if is_http else ''}")
    elif ".m4s" in kinds:
        errs.append(f"{label}: có .m4s nhưng thiếu EXT-X-MAP (init)")
    for s in todo:
        try:
            if is_http:
                st, sb = retry(peek, urljoin(url, s), is_http, warns, f"{label} {s}")
            else:
                st, _, sb = get(urljoin(url, s))
        except Exception as e:
            errs.append(f"{label}: không tải được {s} ({e}){diag(urljoin(url, s)) if is_http else ''}")
            continue
        ext = Path(urlparse(s).path).suffix
        ok = {".m4s": sb[4:8] in (b"moof", b"styp", b"sidx"), ".ts": sb[:1] == b"\x47",
              ".vtt": sb.lstrip(b"\xef\xbb\xbf").startswith(b"WEBVTT"), ".mp4": sb[4:8] == b"ftyp"}.get(ext)
        if ok is None:
            warns.append(f"{label}: đuôi file lạ {ext}")
        elif not ok or st != 200:
            errs.append(f"{label}: {s} không đúng định dạng ({ext}, HTTP {st})")
    return total


def audit(master, is_http):
    """Trả về (lỗi, cảnh báo, dòng tóm tắt, tổng thời lượng, URL mảnh cần HEAD)."""
    errs, warns, info, pending = [], [], [], []
    st, mh, body = (wait(master) if is_http else get(master))
    text = body.decode(errors="replace")
    if not text.startswith("#EXTM3U"):
        return ["master.m3u8 không phải playlist HLS"], warns, info, 0, []
    if is_http and "mpegurl" not in (mh.get("content-type") or "").lower():
        warns.append(f"master: Content-Type là {mh.get('content-type')}")
    media, variants = parse_master(text)
    if not variants:
        errs.append("master không có EXT-X-STREAM-INF")
    groups = {}
    for m in media:
        t, g = m.get("TYPE"), m.get("GROUP-ID")
        if not m.get("URI") or not m.get("NAME") or not g:
            errs.append(f"EXT-X-MEDIA thiếu URI/NAME/GROUP-ID: {m}")
            continue
        groups.setdefault((t, g), []).append(m)
    for (t, g), items in groups.items():
        names = [i["NAME"] for i in items]
        if len(set(names)) != len(names):
            errs.append(f"nhóm {t}/{g} có NAME trùng nhau")
        if t == "AUDIO" and sum(i.get("DEFAULT") == "YES" for i in items) != 1:
            errs.append(f"nhóm tiếng {g} phải có đúng một DEFAULT=YES")
        if any(i.get("DEFAULT") == "YES" and i.get("AUTOSELECT") != "YES" for i in items):
            errs.append(f"nhóm {g}: DEFAULT=YES phải kèm AUTOSELECT=YES")
        if t == "SUBTITLES" and not all(".m3u8" in i["URI"] for i in items):
            errs.append(f"nhóm phụ đề {g}: URI phải là playlist")
    dur = 0
    for v in variants:
        if not v["URI"]:
            errs.append("EXT-X-STREAM-INF không có dòng URI ngay bên dưới")
            continue
        for key, typ in (("AUDIO", "AUDIO"), ("SUBTITLES", "SUBTITLES")):
            if v.get(key) and (typ, v[key]) not in groups:
                errs.append(f"STREAM-INF tham chiếu nhóm {key}={v[key]} không tồn tại")
        for need in ("BANDWIDTH", "RESOLUTION", "CODECS"):
            if need not in v:
                warns.append(f"STREAM-INF thiếu {need}")
        dur = max(dur, check_media(urljoin(master, v["URI"]), is_http, errs, warns, f"hình {v['URI']}", pending))
    for (t, g), items in groups.items():
        for i in items:
            d = check_media(urljoin(master, i["URI"]), is_http, errs, warns, f"{t.lower()} {i['NAME']}", pending)
            if t == "AUDIO" and dur and abs(d - dur) > max(2.0, dur * 0.02):
                warns.append(f"tiếng {i['NAME']} dài {d:.1f}s, lệch so với hình {dur:.1f}s")
    info.append(f"- Hình: {len(variants)} mức ({', '.join(v.get('RESOLUTION', '?') for v in variants)})")
    for t, label in (("AUDIO", "Tiếng"), ("SUBTITLES", "Phụ đề")):
        items = [i for (tt, _), its in groups.items() if tt == t for i in its]
        info.append(f"- {label}: " + (", ".join(f"{i['NAME']}[{i.get('LANGUAGE', '?')}]"
                                              + ("*" if i.get("DEFAULT") == "YES" else "") for i in items) or "không có"))
    return errs, warns, info, dur, list(dict.fromkeys(pending))


def decode(master, dur, full):
    base = ["ffmpeg", "-v", "error", "-xerror", "-nostdin"]
    tail = ["-i", master, "-map", "0:v?", "-map", "0:a?"]
    null = ["-f", "null", "-"]
    if full or dur <= 60:
        return subprocess.run(base + tail + null).returncode == 0
    if subprocess.run(base + tail + ["-c", "copy"] + null).returncode != 0:   # đọc lướt cả video
        return False
    ok = True
    for start in (0, max(dur / 2 - 5, 0), max(dur - 10, 0)):   # đầu, giữa, cuối
        ok &= subprocess.run(base + ["-ss", f"{start:.0f}", "-t", "10"] + tail + null).returncode == 0
    return ok


def main():
    full = os.environ.get("VERIFY_FULL") == "1"
    if len(sys.argv) > 2 and sys.argv[1] == "--dir":
        master_path = Path(sys.argv[2]) / "master.m3u8"
        master, is_http, name = master_path.resolve().as_uri(), False, str(master_path)
        ff_in = str(master_path.resolve())
    else:
        base = sys.argv[1].rstrip("/") + "/"
        videos = json.loads(Path("site/catalog/index.json").read_text())["videos"]
        vid = sys.argv[2] if len(sys.argv) > 2 and sys.argv[2] else next(iter(videos), None)
        if not vid:
            print("Không còn video nào để kiểm tra")
            return
        master = urljoin(base, videos[vid]["master"])
        is_http, name, ff_in = True, master, master
    t0 = time.time()
    errs, warns, info, dur, pending = audit(master, is_http)
    if not is_http and not errs:   # tiếng gộp trong mảnh hình: phải thật sự có luồng tiếng
        text = Path(master_path).read_text()
        if "mp4a" in text and "TYPE=AUDIO" not in text:
            r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
                                "-of", "csv=p=0", ff_in], capture_output=True, text=True)
            if not r.stdout.strip():
                errs.append("master khai báo tiếng gộp trong mảnh hình nhưng mảnh không có luồng tiếng")
            else:
                info.append("- Tiếng: gộp trong mảnh hình")
    ok_decode = True
    if not is_http:
        ok_decode = False if errs else decode(ff_in, dur, full)
    elif not errs:
        total = len(pending)
        pending = pick_sample(pending, float(os.environ.get("VERIFY_SAMPLE") or 0))
        bad = head_all(pending)
        info.append(f"- Mảnh: {len(pending) - len(bad)}/{len(pending)} tải được (HEAD)"
                    + (f", lấy mẫu từ {total} mảnh (VERIFY_SAMPLE)" if len(pending) < total else ""))
        errs += [f"{u.split('/videos/')[-1]}: {why}" for u, why in list(bad.items())[:10]]
        if len(bad) > 10:
            errs.append(f"... và {len(bad) - 10} mảnh lỗi khác")
    extra = []
    if is_http and not errs:
        _, mh, mb = get(master)
        v = next(v for v in parse_master(mb.decode())[1] if v["URI"])
        vurl = urljoin(master, v["URI"])
        seg = urljoin(vurl, [l for l in get(vurl)[2].decode().splitlines() if l and not l.startswith("#")][0])
        req = urllib.request.Request(seg, headers={"User-Agent": "vcdn-verify/1"}, method="HEAD")
        with urllib.request.urlopen(req, timeout=30) as r:
            sh = r.headers
        extra = [f"- Content-Type segment: `{sh.get('content-type')}`",
                 f"- Cache-Control segment: `{sh.get('cache-control')}`"]
    ok = not errs and ok_decode
    lines = [f"## Kiểm tra {'công khai' if is_http else 'offline'}: {'ĐẠT' if ok else 'LỖI'}", ""]
    if is_http:
        lines += [f"- Trình phát: {base}"]
    lines += [f"- HLS: {name}", *info, *extra, f"- Thời gian kiểm tra: {time.time() - t0:.0f}s"]
    if not is_http:
        lines.append(f"- Giải mã bằng ffmpeg: {'ĐẠT' if ok_decode else 'LỖI/BỎ QUA do lỗi cấu trúc'}")
    lines += [f"- CẢNH BÁO: {w}" for w in warns] + [f"- LỖI: {e}" for e in errs]
    print("\n".join(lines))
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a").write("\n".join(lines) + "\n")
    if not ok:
        sys.exit(1)


if __name__ == "__main__":
    main()
