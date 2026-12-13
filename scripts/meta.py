"""Nhãn (tên, loại, ngày thêm) và thumbnail, lưu ở release 'meta' (không nằm trong gói .tar)."""
import json, os, re, shutil, subprocess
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

def set_label(vid):
    labels = load()
    old = labels.get(vid, {})
    title = os.environ.get("TITLE", "").strip()[:150]
    cat = os.environ.get("CATEGORY", "")
    labels[vid] = {
        "title": title or old.get("title") or vid,
        "category": cat if cat in CATS else old.get("category", "normal"),
        "added_at": old.get("added_at") or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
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
