#!/usr/bin/env python3
"""Sổ đăng ký đợt (D1, qua Worker dashboard). Chỉ dùng cho đợt nhiều link (source_urls).

manifest            tạo manifest, in danh sách số thứ tự cho matrix
report <trạng thái> báo trạng thái một file (FILE_INDEX)
Không lưu link: chỉ lưu tên miền và mã băm."""
import hashlib, json, os, re, sys, time, urllib.request
from pathlib import Path
from urllib.parse import urlsplit

MAX_FILES = 40

def links(raw):
    """Mỗi link một dòng, hoặc ngăn bằng '|' (ô nhập trên web GitHub chỉ có một dòng). Bỏ dòng trùng."""
    return list(dict.fromkeys(x.strip() for x in re.split(r"[\n|]+", raw or "") if x.strip()))

def event_links():
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    return links(event.get("inputs", {}).get("source_urls"))

def event_title(i):
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    try:
        return str(json.loads(event.get("inputs", {}).get("titles") or "[]")[i])
    except (ValueError, IndexError, TypeError):
        return ""

def digest(link):
    return hashlib.sha1(link.encode()).hexdigest()

def label(link):
    host = urlsplit((re.findall(r"https?://\S+", link) or [""])[0]).hostname
    return f"{host or link.split(':')[0][:12]} #{digest(link)[:8]}"

def call(op, **data):
    from fetch import dash_base
    req = urllib.request.Request(
        f"{dash_base()}/api/runner/registry", data=json.dumps({"op": op, **data}).encode(),
        headers={"Authorization": f"Bearer {os.environ.get('DASH_PASSWORD', '')}",
                 "content-type": "application/json", "User-Agent": "vcdn-runner"})
    for i in range(4):   # ghi lặp lại vẫn an toàn (khóa batch_id + file_id)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except OSError as e:
            if i == 3 or getattr(e, "code", 500) < 429:
                raise
            time.sleep(2 ** i)

def manifest():
    found = event_links()
    if not 1 <= len(found) <= MAX_FILES:
        sys.exit(f"::error::Cần từ 1 đến {MAX_FILES} link, đang có {len(found)}")
    call("create", batch_id=os.environ["BATCH_ID"],
         files=[{"file_id": str(i), "source": label(x)} for i, x in enumerate(found)])
    with open(os.environ["GITHUB_OUTPUT"], "a") as f:
        f.write(f"idx={json.dumps(list(range(len(found))))}\n")
    print(f"Manifest đợt {os.environ['BATCH_ID']}: {len(found)} file")

def report(status, **extra):
    call("update", batch_id=os.environ["BATCH_ID"],
         items=[{"file_id": os.environ["FILE_INDEX"], "status": status, **extra}])

if __name__ == "__main__":
    if sys.argv[1] == "manifest":
        manifest()
    elif sys.argv[1] == "report":
        url = f"https://github.com/{os.environ.get('GH_REPO')}/actions/runs/{os.environ.get('GITHUB_RUN_ID')}"
        report(sys.argv[2], **({"error": f"Xem log: {url}"} if sys.argv[2] == "failed" else {}))
    else:
        sys.exit("lệnh không hợp lệ")
