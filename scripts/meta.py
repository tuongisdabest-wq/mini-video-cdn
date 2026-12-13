"""Nhãn (tên, loại, ngày thêm) và thumbnail, lưu ở release 'meta' (không nằm trong gói .tar)."""
import json, os, shutil, subprocess
from datetime import datetime, timezone
from pathlib import Path

TAG = "meta"
CATS = ("long", "normal", "sensitive")
DIR = Path("work/meta")

def gh(*args):
    return subprocess.check_output(["gh", "release", *args], text=True)

def assets():
    # hỏi danh sách trước: lỗi mạng phải làm job dừng, không được coi như "chưa có nhãn"
    tags = [r["tagName"] for r in json.loads(gh("list", "--limit", "1000", "--json", "tagName"))]
    if TAG not in tags:
        return None
    return {a["name"] for a in json.loads(gh("view", TAG, "--json", "assets"))["assets"]}

def load():
    if "labels.json" not in (assets() or ()):
        return {}
    DIR.mkdir(parents=True, exist_ok=True)
    gh("download", TAG, "-p", "labels.json", "-D", str(DIR), "--clobber")
    return json.loads((DIR / "labels.json").read_text(encoding="utf-8"))

def upload(path):
    if assets() is None:
        gh("create", TAG, "--prerelease", "--notes", "Nhan va thumbnail")
    gh("upload", TAG, str(path), "--clobber")

def save(labels):
    DIR.mkdir(parents=True, exist_ok=True)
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
    if f"thumb-{vid}.jpg" in (assets() or ()):
        gh("delete-asset", TAG, f"thumb-{vid}.jpg", "-y")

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
