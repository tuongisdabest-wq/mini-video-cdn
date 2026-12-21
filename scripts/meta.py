"""Nhãn (tên, loại, ngày thêm) và thumbnail, lưu ở release 'meta' (không nằm trong gói .tar)."""
import json, os, re, shutil, subprocess, unicodedata
from datetime import datetime, timezone
from pathlib import Path

TAG = "meta"
CATS = ("long", "normal", "sensitive")
DIR = Path("work/meta")

def gh(*args):
    return subprocess.check_output(["gh", "release", *args], text=True)

LIMIT = 900   # GitHub cho tối đa 1.000 file mỗi release
STORE = re.compile(r"^meta(?:-\d+)?$")

def releases():
    # lỗi mạng phải làm job dừng, không được coi như "chưa có nhãn"
    tags = [r["tagName"] for r in json.loads(gh("list", "--limit", "1000", "--json", "tagName"))]
    return {t: [a["name"] for a in json.loads(gh("view", t, "--json", "assets"))["assets"]]
            for t in sorted(tags) if STORE.match(t)}

def assets():
    """{tên file: release chứa nó}; None nếu chưa có release meta nào."""
    rel = releases()
    return {n: t for t, names in rel.items() for n in names} if rel else None

def load():
    have = assets() or ()
    name = next((n for n in ("labels.json", "labels.bak.json") if n in have), None)
    if not name:
        return {}
    DIR.mkdir(parents=True, exist_ok=True)
    gh("download", have[name], "-p", name, "-D", str(DIR), "--clobber")
    return json.loads((DIR / name).read_text(encoding="utf-8"))

def upload(path):
    rel, name = releases(), Path(path).name
    tag = (next((t for t, names in rel.items() if name in names), None)
           or next((t for t, names in rel.items() if len(names) < LIMIT), None))
    if not tag:
        tag = f"{TAG}-{len(rel) + 1}" if TAG in rel else TAG
        gh("create", tag, "--prerelease", "--notes", "Nhan va thumbnail")
    gh("upload", tag, str(path), "--clobber")

def save(labels):
    DIR.mkdir(parents=True, exist_ok=True)
    if old := load():   # giữ bản trước khi ghi đè
        (DIR / "labels.bak.json").write_text(json.dumps(old, ensure_ascii=False), encoding="utf-8")
        upload(DIR / "labels.bak.json")
    (DIR / "labels.json").write_text(json.dumps(labels, ensure_ascii=False, indent=1), encoding="utf-8")
    upload(DIR / "labels.json")

GROUPS = ("series", "album")

def slug(s):
    s = unicodedata.normalize("NFKD", s.replace("đ", "d").replace("Đ", "D")).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:64].strip("-")

def stem(name):
    return unicodedata.normalize("NFC", os.path.splitext(name)[0]).strip()

def parse_episode(name):
    """(season, tập) đọc từ tên file hoặc tên phim; phần nào không nhận ra là None."""
    s = re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", unicodedata.normalize("NFC", name)).strip()
    if m := re.search(r"(?<![a-z])s(\d{1,2})[ ._-]*ep?(\d{1,4})(?!\d)", s, re.I):
        return int(m[1]), int(m[2])
    season = None
    if m := re.search(r"(?<![a-z])(?:season|mùa|phần)[ ._-]*(\d{1,2})(?!\d)", s, re.I):
        season, s = int(m[1]), (s[:m.start()] + " " + s[m.end():]).strip()
    m = (re.search(r"(?<![a-zà-ỹ])(?:tập|tap|episode|ep)[ ._#-]*(\d{1,4})(?!\d)", s, re.I)
         or re.search(r"(?:^|[ ._#-])(\d{1,3})$", s))
    return season, int(m[1]) if m else None

def classify(name):
    """Đoán loại từ tên: ("series", tên, phần, tập) | ("movie", tên, năm) | ("video",)."""
    s = re.sub(r"\[[^\]]*\]", " ", unicodedata.normalize("NFC", name)).strip()
    clean = lambda x: " ".join(re.sub(r"[._]+", " ", x).split()).strip(" -#")
    season, rest = 1, s
    if m := re.search(r"(?<![a-z])s(\d{1,2})[ ._-]*ep?(\d{1,4})(?!\d)", s, re.I):
        season, ep = int(m[1]), int(m[2])
    else:
        if p := re.search(r"(?<![a-z])(?:season|mùa|phần)[ ._-]*(\d{1,2})(?!\d)", s, re.I):
            season, rest = int(p[1]), s[:p.start()] + " " + s[p.end():]
        m = re.search(r"(?<![a-zà-ỹ])(?:tập|tap|episode|ep)[ ._#-]*(\d{1,4})(?!\d)", rest, re.I)
        ep = int(m[1]) if m else None
    if m and (show := clean(rest[:m.start()]) or clean(rest[m.end():])):
        return "series", show, season, ep
    years = list(re.finditer(r"\((19\d\d|20\d\d)\)|[ ._](19\d\d|20\d\d)(?=$|[ ._](?:2160p|1080p|720p|bluray|web))", s, re.I))
    if years and (title := clean(s[:years[-1].start()])):
        return "movie", title, int(years[-1][1] or years[-1][2])
    return ("video",)

def clean_tmdb(t):
    """{"id": số nguyên dương, "type": movie|tv, "season"?: 0..99}; sai thì trả None."""
    if not isinstance(t, dict) or type(t.get("id")) is not int or t["id"] <= 0 or t.get("type") not in ("movie", "tv"):
        return None
    out = {"id": t["id"], "type": t["type"]}
    s = t.get("season")
    if out["type"] == "tv" and type(s) is int and 0 <= s <= 99:
        out["season"] = s
    return out

def apply(labels, vid, opts, title="", category="", src_name=""):
    """Cập nhật nhãn của một video trong labels (chưa lưu).
    opts: type = series | album | none (không có = giữ nguyên), name, season, episode, cover."""
    old = labels.get(vid, {})
    new = dict(old)
    kind = opts.get("type")
    guess = classify(stem(src_name) if src_name else title) if src_name or title else ("video",)
    if not opts and not old:   # video mới, người dùng để "Tự nhận diện"
        if guess[0] == "series" and slug(guess[1]):
            kind, opts = "series", {"name": guess[1], "season": guess[2], "episode": guess[3]}
        elif guess[0] == "movie":
            kind = "movie"
    if kind == "movie":
        new["movie"] = True
        if guess[0] == "movie":
            new["year"] = guess[2]
    elif kind:
        new.pop("movie", None)
        new.pop("year", None)
    if kind in ("none", "single", "movie", "video"):
        for k in ("group", "season", "episode", "cover"):
            new.pop(k, None)
    elif kind in GROUPS:
        name = " ".join(str(opts.get("name") or "").split())[:100]
        if slug(name):
            gid = f"{kind}-{slug(name)}"
            if old.get("group", {}).get("id") != gid:
                for k in ("season", "episode", "cover"):
                    new.pop(k, None)
            same = next((v["group"]["name"] for v in labels.values() if v.get("group", {}).get("id") == gid), name)
            new["group"] = {"type": kind, "id": gid, "name": same}
    group = new.get("group")
    title = " ".join(title.split())[:150]
    if group and group["type"] == "series":
        found_season, found_ep = parse_episode(stem(src_name) if src_name else title or old.get("title", ""))
        season = opts.get("season") or new.get("season") or found_season or 1
        episode = opts.get("episode") or new.get("episode") or found_ep
        if not episode:   # không đọc được số: xếp sau tập lớn nhất của season
            episode = 1 + max((v.get("episode", 0) for k, v in labels.items()
                               if k != vid and v.get("group", {}).get("id") == group["id"]
                               and v.get("season") == season), default=0)
        new["season"], new["episode"] = int(season), int(episode)
    else:
        new.pop("season", None)
        new.pop("episode", None)
    if opts.get("cover") and group:
        for v in labels.values():
            if v.get("group", {}).get("id") == group["id"]:
                v.pop("cover", None)
        new["cover"] = True
    if not title and not old.get("title"):
        if group and group["type"] == "series":
            mid = f"S{new['season']} " if new["season"] > 1 else ""
            title = f"{group['name']} - {mid}Tập {new['episode']}"
        else:
            title = stem(src_name)[:150]
    new["title"] = title or old.get("title") or vid
    new["category"] = category if category in CATS else old.get("category", "normal")
    new["added_at"] = old.get("added_at") or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if "tmdb" in opts:   # null = gỡ; dữ liệu sai = giữ nguyên
        if opts["tmdb"] is None:
            new.pop("tmdb", None)
        elif clean_tmdb(opts["tmdb"]):
            new["tmdb"] = clean_tmdb(opts["tmdb"])
    if new["category"] == "sensitive":
        new.pop("tmdb", None)
    labels[vid] = new

def options():
    try:
        o = json.loads(os.environ.get("ALBUM") or "{}")
    except ValueError:
        return {}
    return o if isinstance(o, dict) else {}

def targets(vid):
    """Danh sách video cần gắn nhãn: nhiều mã trong ALBUM.ids, không thì chính vid."""
    return [str(i) for i in options().get("ids") or []] or [vid]

def set_label(vid):
    labels, opts = load(), options()
    title, cat = os.environ.get("TITLE", ""), os.environ.get("CATEGORY", "")
    for i in targets(vid):
        apply(labels, i, opts, title, cat, os.environ.get("SRC_NAME", ""))
    save(labels)

def upload_thumb(vid, jpg):
    DIR.mkdir(parents=True, exist_ok=True)
    named = DIR / f"thumb-{vid}.jpg"
    shutil.copy(jpg, named)
    upload(named)

def remove(vid):
    labels = load()
    if labels.pop(vid, None) is not None:
        save(labels)
    name = f"thumb-{vid}.jpg"
    if tag := (assets() or {}).get(name):
        gh("delete-asset", tag, name, "-y")

def capture(src, duration, out):
    """Chụp 1 khung ở 10% thời lượng, rộng 480. Lỗi thì trả False, không làm hỏng job."""
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.unlink(missing_ok=True)
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-y", "-ss", f"{duration * 0.1:.2f}", "-i", str(src),
           "-map", "0:v:0", "-frames:v", "1", "-vf", "scale=480:-2", str(out)]
    try:
        subprocess.run(cmd, check=True, timeout=180)
    except (subprocess.SubprocessError, OSError) as e:
        print(f"::warning::Không chụp được thumbnail: {e}")
        return False
    return out.exists() and out.stat().st_size > 0
