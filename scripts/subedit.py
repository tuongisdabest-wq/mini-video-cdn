#!/usr/bin/env python3
"""Sửa phụ đề của MỘT phim HLS (đã đăng hoặc vừa cắt xong), KHÔNG mã hóa lại, KHÔNG cần file gốc.

ops (JSON, biến SUB_OPS):
  {"remove": "all" | ["subtitles/vi", ...],                      xóa hết hoặc xóa từng sub
   "add": [{"key": <mã file sub ở dashboard>, "name": "Tiếng Việt", "lang": "vi",
            "offset": 0.0 (giây, dương = sub hiện muộn hơn), "default": false}]}

  subedit.py apply <thư mục hls> <meta.json>   sửa tại chỗ khi phim vừa cắt xong (bước "Gắn sub mới" của job add).
                                                Sub lỗi chỉ bị bỏ kèm cảnh báo, phim vẫn được đăng.
Phía site.py (action repack + sub_ops) gọi edit_subs() trực tiếp trên cây HLS đã giải nén.
Sub mới: .srt/.vtt tự đọc bằng Python, .ass/.ssa nhờ ffmpeg; đoán bảng mã; dời đúng mốc thời gian của hình.
"""
import base64, json, math, os, re, shutil, subprocess, sys, tempfile, unicodedata, urllib.request
from pathlib import Path

SUBDIR = re.compile(r"^subtitles/[A-Za-z0-9_-]{1,40}$")
LANG = re.compile(r"^[a-zA-Z]{2,3}(-[A-Za-z0-9]{2,8})?$")
KEY = re.compile(r"^[a-f0-9]{32}$")
EXTS = (".srt", ".vtt", ".ass", ".ssa")
MAX_BYTES = 5_000_000   # khớp SUBFILE_MAX_B64 của dashboard/worker.js
# bảng mã thử theo ngôn ngữ khi file không phải UTF-8
LEGACY = {"vi": ["cp1258", "cp1252"], "zh": ["gb18030", "big5"], "ko": ["cp949"], "ja": ["cp932"],
          "th": ["cp874"], "ru": ["cp1251"], "ar": ["cp1256"]}


class Nothing(Exception):
    """Không có gì để đổi (phim không có sub để xóa, hoặc ops rỗng)."""


class BadSub(Exception):
    """File sub không đọc được."""


def clean_name(s):
    return re.sub(r'["\r\n\\]', " ", str(s or "")).strip()[:60]


def check_ops(ops):
    """Kiểm tra và chuẩn hóa ops; ném ValueError nếu sai."""
    if not isinstance(ops, dict):
        raise ValueError("sub_ops phải là JSON object")
    out = {}
    rm = ops.get("remove")
    if rm is not None:
        if rm == "all":
            out["remove"] = "all"
        elif isinstance(rm, list) and len(rm) <= 30 and all(isinstance(d, str) and SUBDIR.match(d) for d in rm):
            out["remove"] = sorted(set(rm))
        else:
            raise ValueError("danh sách sub cần xóa không hợp lệ")
    add = ops.get("add")
    if add is not None:
        if not isinstance(add, list) or len(add) > 5:
            raise ValueError("tối đa 5 sub mới một lần")
        items = []
        for a in add:
            if not isinstance(a, dict) or not KEY.match(str(a.get("key", ""))):
                raise ValueError("mã file sub không hợp lệ")
            lang = str(a.get("lang") or "")
            off = a.get("offset", 0)
            if not isinstance(off, (int, float)) or isinstance(off, bool) or abs(off) > 600:
                raise ValueError("lệch giờ phải trong khoảng ±600 giây")
            name = clean_name(a.get("name"))
            if name in ("", "Phụ đề"):   # không đặt tên: lấy theo ngôn ngữ
                name = {"vi": "Tiếng Việt", "en": "Tiếng Anh"}.get(lang.lower().split("-")[0], "Phụ đề")
            items.append({"key": a["key"], "name": name,
                          "lang": lang.lower() if LANG.match(lang) else "", "offset": round(float(off), 3),
                          "default": bool(a.get("default"))})
        out["add"] = items
    if not out.get("remove") and not out.get("add"):
        raise ValueError("chưa có thay đổi nào")
    return out


# ----------------------------------------------------------------------------- đọc và đổi file sub
def decode(data, lang=""):
    """Đoán bảng mã (UTF-8/UTF-16 có BOM, rồi bảng mã cũ theo ngôn ngữ), trả chuỗi chuẩn NFC."""
    text = None
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    elif data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        text = data.decode("utf-16")
    if text is None:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            for enc in LEGACY.get((lang or "").split("-")[0], []) + ["cp1258", "cp1252"]:
                try:
                    text = data.decode(enc)
                    break
                except (UnicodeDecodeError, LookupError):
                    continue
    if text is None:
        text = data.decode("latin-1")
    return unicodedata.normalize("NFC", text.replace("\x00", ""))


TS = r"(?:(\d+):)?(\d{1,2}):(\d{2})[,.](\d{1,3})"
TIMING = re.compile(rf"^\s*{TS}\s*-->\s*{TS}(.*)$")


def _secs(h, m, s, ms):
    return int(h or 0) * 3600 + int(m) * 60 + int(s) + int(ms.ljust(3, "0")) / 1000


def _fmt(t):
    t = max(0.0, t)
    ms = round(t * 1000)
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d}.{ms % 1000:03d}"


def cues_from_text(text):
    """srt hoặc vtt -> [(bắt đầu, kết thúc, [dòng chữ], phần thừa sau dấu thời gian)]."""
    cues, cur = [], None
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        m = TIMING.match(raw)
        if m:
            g = m.groups()
            cur = (_secs(*g[0:4]), _secs(*g[4:8]), [], g[8].strip() if g[8] else "")
            cues.append(cur)
        elif not raw.strip():
            cur = None
        elif cur is not None:
            cur[2].append(raw)
        # dòng ngoài cue (WEBVTT, số thứ tự, NOTE, STYLE) bỏ
    return cues


def ass_to_vtt_text(text, work):
    p = Path(work) / "in.ass"
    p.write_text(text, encoding="utf-8")
    out = Path(work) / "out.vtt"
    r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-i", str(p),
                        "-c:s", "webvtt", "-f", "webvtt", str(out)], capture_output=True, text=True)
    if r.returncode or not out.exists():
        raise BadSub("ffmpeg không đổi được file .ass/.ssa: " + (r.stderr or "")[-200:])
    return out.read_text(encoding="utf-8")


def to_vtt(data, filename, lang, shift, work):
    """Trả (nội dung WebVTT đã dời shift giây, số cue, thời điểm cuối)."""
    text = decode(data, lang)
    ext = Path(filename).suffix.lower()
    if ext in (".ass", ".ssa"):
        text = ass_to_vtt_text(text, work)
    cues = cues_from_text(text)
    if not cues:
        raise BadSub("không thấy dòng thời gian nào, đúng định dạng .srt/.vtt/.ass chưa?")
    out, last = ["WEBVTT", ""], 0.0
    for a, b, lines, extra in cues:
        a, b = a + shift, b + shift
        if b <= 0 or not any(l.strip() for l in lines):
            continue
        last = max(last, b)
        out += [f"{_fmt(a)} --> {_fmt(b)}" + (f" {extra}" if extra else ""), *lines, ""]
    if len(out) <= 2:
        raise BadSub("sau khi dời giờ không còn dòng phụ đề nào")
    return "\n".join(out), len(cues), last


# ----------------------------------------------------------------------------- master
def attr(line, key):
    m = re.search(rf'(?<![-A-Z]){key}=("[^"]*"|[^,]*)', line)
    return m.group(1).strip('"') if m else None


def sub_lines(lines):
    return [l for l in lines if l.startswith("#EXT-X-MEDIA:") and "TYPE=SUBTITLES" in l]


def sub_dir_of(line):
    return (attr(line, "URI") or "").rsplit("/", 1)[0]


def list_subs(master_text):
    return [{"dir": sub_dir_of(l), "name": attr(l, "NAME") or "", "lang": attr(l, "LANGUAGE") or "",
             "default": attr(l, "DEFAULT") == "YES"} for l in sub_lines(master_text.splitlines())]


def video_dir(lines):
    for i, l in enumerate(lines):
        if l.startswith("#EXT-X-STREAM-INF:") and i + 1 < len(lines):
            return lines[i + 1].rsplit("/", 1)[0]
    return "video"


def uniq(base, used):
    name, i = base, 2
    while name in used:
        name, i = f"{base}-{i}", i + 1
    used.add(name)
    return name


def delta_of(hls, meta):
    """Mốc dời thời gian của hình so với file gốc: phim mới đã lưu ts_delta; phim cũ lấy mốc hình đầu tiên."""
    if meta.get("ts_delta") is not None:
        return float(meta["ts_delta"])
    from hls import first_pts
    lines = (hls / "master.m3u8").read_text().splitlines()
    got = first_pts(hls / video_dir(lines) / "index.m3u8")
    return float(got) if got is not None and abs(got) < 5 else 0.0


def edit_subs(hls, ops, files, meta, strict=True, checked=False):
    """Sửa TẠI CHỖ cây HLS `hls`. files: {key: (tên file, bytes)}. Trả dict cập nhật cho meta.json.
    strict=False: sub mới lỗi thì bỏ qua (có cảnh báo) thay vì ném BadSub. Ném Nothing nếu không đổi gì."""
    hls = Path(hls)
    ops = ops if checked else check_ops(ops)   # checked: sub từ dashboard đã kiểm tra, sub torrent nằm sẵn trên máy
    lines = (hls / "master.m3u8").read_text().splitlines()
    old_subs = sub_lines(lines)
    rm = ops.get("remove")
    if rm == "all":
        gone = {sub_dir_of(l) for l in old_subs} | ({f"subtitles/{p.name}" for p in (hls / "subtitles").iterdir()}
                                                    if (hls / "subtitles").is_dir() else set())
    else:
        gone = set(rm or [])
    present = {sub_dir_of(l) for l in old_subs}
    if rm and rm != "all" and not gone & present:
        raise Nothing("các sub đã chọn không còn trong phim")
    if rm == "all" and not gone and not ops.get("add"):
        raise Nothing("phim này không có phụ đề")
    # xóa
    for d in gone:
        if SUBDIR.match(d):
            shutil.rmtree(hls / d, ignore_errors=True)
    keep = [l for l in lines if not (l in old_subs and sub_dir_of(l) in gone)]
    kept_subs = [l for l in keep if l in old_subs]
    # thêm
    new_lines, added = [], []
    if ops.get("add"):
        meta_dur = float(meta.get("duration") or 0)
        delta = None
        used_dirs = {sub_dir_of(l).split("/", 1)[-1] for l in kept_subs} | (
            {p.name for p in (hls / "subtitles").iterdir()} if (hls / "subtitles").is_dir() else set())
        used_names = {attr(l, "NAME") for l in kept_subs}
        with tempfile.TemporaryDirectory() as work:
            for a in ops["add"]:
                try:
                    if a["key"] not in files:
                        raise BadSub("không có file sub (đã hết hạn 7 ngày hoặc tải về lỗi)")
                    fname, data = files[a["key"]]
                    if delta is None:
                        delta = delta_of(hls, meta)
                    vtt, n, last = to_vtt(data, fname, a["lang"], delta + a["offset"], work)
                except BadSub as e:
                    if strict:
                        raise BadSub(f"{a['name']}: {e}") from None
                    print(f"::warning title=Bỏ qua sub mới::{a['name']}: {e}")
                    continue
                d = uniq(a["lang"] or "s", used_dirs)
                (hls / "subtitles" / d).mkdir(parents=True, exist_ok=True)
                (hls / "subtitles" / d / "subtitles.vtt").write_text(vtt, encoding="utf-8")
                dur = max(meta_dur, last)
                (hls / "subtitles" / d / "index.m3u8").write_text("\n".join([
                    "#EXTM3U", "#EXT-X-VERSION:7", f"#EXT-X-TARGETDURATION:{math.ceil(dur)}",
                    "#EXT-X-MEDIA-SEQUENCE:0", "#EXT-X-PLAYLIST-TYPE:VOD",
                    f"#EXTINF:{dur:.3f},", "subtitles.vtt", "#EXT-X-ENDLIST"]) + "\n")
                name = uniq(a["name"], used_names)
                at = [f'TYPE=SUBTITLES,GROUP-ID="subs",NAME="{name}"']
                if a["lang"]:
                    at.append(f'LANGUAGE="{a["lang"]}"')
                at += [f"DEFAULT={'YES' if a['default'] else 'NO'}", "AUTOSELECT=YES", "FORCED=NO",
                       f'URI="subtitles/{d}/index.m3u8"']
                new_lines.append("#EXT-X-MEDIA:" + ",".join(at))
                added.append({"lang": a["lang"] or None, "name": name, "dir": f"subtitles/{d}", "codec": "external",
                              "action": "webvtt", "default": a["default"]})
                print(f"  Sub mới: [{a['lang'] or '?'}] \"{name}\" {n} dòng, dời {delta + a['offset']:+.3f}s -> subtitles/{d}")
    if not added and not gone:
        raise Nothing("không có thay đổi nào được áp dụng")
    if added and not any(a["default"] for a in added) and not any("DEFAULT=YES" in l for l in kept_subs):
        # không còn sub mặc định nào thì player không tự bật sub: lấy sub mới đầu tiên làm mặc định
        new_lines[0] = new_lines[0].replace("DEFAULT=NO", "DEFAULT=YES")
        added[0]["default"] = True
        print(f"  Không còn sub mặc định: đặt \"{added[0]['name']}\" làm mặc định")
    if any(a["default"] for a in added):   # chỉ một sub mặc định
        keep = [re.sub(r"DEFAULT=YES", "DEFAULT=NO", l) if l in kept_subs else l for l in keep]
        kept_subs = [re.sub(r"DEFAULT=YES", "DEFAULT=NO", l) for l in kept_subs]
    # ghép lại master: sub mới đứng sau sub còn lại, trước STREAM-INF đầu tiên
    out, placed = [], False
    for l in keep:
        if l.startswith("#EXT-X-STREAM-INF:") and not placed:
            out += new_lines
            placed = True
        out.append(l)
    if not placed:
        out += new_lines
    has_subs = bool(kept_subs or new_lines)
    fixed = []
    for l in out:
        if l.startswith("#EXT-X-STREAM-INF:"):
            l = re.sub(r',?SUBTITLES="[^"]*"', "", l)
            if has_subs:
                l += ',SUBTITLES="subs"'
        fixed.append(l)
    (hls / "master.m3u8").write_text("\n".join(fixed) + "\n")
    # thư mục subtitles/ mồ côi hoặc rỗng
    if (hls / "subtitles").is_dir() and not any((hls / "subtitles").iterdir()):
        (hls / "subtitles").rmdir()
    old_meta = {m.get("dir"): m for m in (meta.get("subtitles") or []) if isinstance(m, dict)}
    final = []
    for s in list_subs("\n".join(fixed)):
        a = next((x for x in added if x["dir"] == s["dir"]), None)
        final.append(a or {**old_meta.get(s["dir"], {}), "lang": s["lang"] or None, "name": s["name"],
                           "dir": s["dir"], "default": s["default"]})
    size = sum(p.stat().st_size for p in hls.rglob("*") if p.is_file())
    return {"subtitles": final, "bytes": size}


# ----------------------------------------------------------------------------- lấy file sub từ dashboard
def dash_get_subfile(key):
    base = (os.environ.get("DASH_URL") or "").rstrip("/")
    pw = os.environ.get("DASH_PASSWORD")
    if not pw:
        raise BadSub("thiếu secret DASH_PASSWORD để lấy file sub từ dashboard")
    if not base:
        acct, tok = os.environ.get("CLOUDFLARE_ACCOUNT_ID"), os.environ.get("CLOUDFLARE_API_TOKEN")
        if not (acct and tok):
            raise BadSub("không biết địa chỉ dashboard: đặt biến DASH_URL")
        req = urllib.request.Request(f"https://api.cloudflare.com/client/v4/accounts/{acct}/workers/subdomain",
                                     headers={"Authorization": f"Bearer {tok}"})
        try:
            base = f"https://vcdn-dash.{json.load(urllib.request.urlopen(req, timeout=30))['result']['subdomain']}.workers.dev"
        except Exception:
            raise BadSub("không tự tìm được địa chỉ dashboard: đặt biến DASH_URL") from None
    req = urllib.request.Request(f"{base}/api/runner/subfile?key={key}",
                                 headers={"Authorization": f"Bearer {pw}", "User-Agent": "vcdn-runner"})
    try:
        d = json.load(urllib.request.urlopen(req, timeout=30))
        data = base64.b64decode(d["data"])
    except Exception as e:
        raise BadSub(f"dashboard không đưa file sub ({type(e).__name__}); file chỉ giữ 7 ngày") from None
    if not data or len(data) > MAX_BYTES:
        raise BadSub("file sub rỗng hoặc quá lớn")
    return str(d.get("name") or "sub.srt"), data


def fetch_files(ops):
    files = {}
    for a in ops.get("add") or []:
        if a["key"] not in files:
            try:
                files[a["key"]] = dash_get_subfile(a["key"])
            except BadSub as e:
                print(f"::warning title=Không lấy được file sub::{a['name']}: {e}")
    return files


def local_subs(folder=Path("work/extsubs")):
    """Sub rời tải kèm từ torrent: (ops add, files). Chỉ nhận tiếng Việt/Anh (nhận diện từ tên file, không đoán);
    Việt đứng trước Anh, mặc định là sub Việt đầu tiên, không có Việt thì Anh."""
    import sublang
    items, files = [], {}
    for n in sorted(folder.glob("*.name")) if folder.is_dir() else []:
        src = n.read_text(encoding="utf-8")
        lang, why = sublang.from_path(src)
        if not lang:   # magnet.py đã lọc từ trước; đây là chốt chặn cho file đặt sẵn bằng đường khác
            print(f"::warning title=Bỏ qua sub::{Path(src).name[:100]}: {why}")
            continue
        data = folder / (n.stem + Path(src).suffix.lower())
        files[n.stem] = (data.name, data.read_bytes())
        items.append({"key": n.stem, "name": sublang.KEEP_NAMES[lang], "lang": lang, "offset": 0.0, "default": False})
    items.sort(key=lambda i: sublang.rank(i["lang"]))
    d = sublang.pick_default([(i["lang"], False) for i in items])
    if d is not None:
        items[d]["default"] = True
    return items, files


def apply_cmd(hls, meta_path):
    """Dùng trong job add: gắn sub mới vào work/hls vừa cắt xong, cập nhật work/meta.json."""
    raw = os.environ.get("SUB_OPS") or ""
    add, files = local_subs()
    if raw:
        ops = check_ops(json.loads(raw))
        add += ops.get("add") or []
        files.update(fetch_files(ops))
    if not add:
        return
    meta = json.loads(Path(meta_path).read_text())
    try:
        update = edit_subs(hls, {"add": add}, files, meta, strict=False, checked=True)
    except Nothing as e:
        print(f"::warning title=Không gắn được sub mới::{e}")
        return
    meta.update(update)
    Path(meta_path).write_text(json.dumps(meta))
    print(f"Đã gắn sub mới: {len(update['subtitles'])} sub trong phim")


def main():
    if len(sys.argv) == 4 and sys.argv[1] == "apply":
        apply_cmd(sys.argv[2], sys.argv[3])
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
