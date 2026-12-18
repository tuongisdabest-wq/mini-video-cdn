#!/usr/bin/env python3
"""Sổ test và kho log của HLS Segment Lab (release 'cutlab'). Chỉ đụng file do chính nó tạo.

  cutlab.py seq                 cấp số thứ tự test mới (001, 002, ...), in ra và ghi `seq=NNN` vào $GITHUB_OUTPUT.
                                Số tăng mãi, không dùng lại, kể cả khi bản cắt cũ đã bị xóa khỏi thư viện.
  cutlab.py release NNN         trả lại số vừa cấp nếu test hỏng (chỉ xóa seq-NNN khi chưa có log nào mang số đó)
  cutlab.py upload FILE...      đưa file log lên release 'cutlab' (ghi đè nếu trùng tên)
  cutlab.py download NAME [-D]  tải một file log về thư mục -D (mặc định .)
  cutlab.py exists NAME         thoát 0 nếu release đã có file đó

Release 'cutlab' chứa: seq-NNN (file 2 byte, đánh dấu số đã cấp), cuta-NNN.build.json, cuta-NNN.log.json,
cuta-NNN.log.md, cutb-NNN.*, cutlab-NNN.compare.md."""
import argparse, json, os, re, subprocess, sys, time
from pathlib import Path

TAG = "cutlab"


def gh(*args, check=True):
    return subprocess.run(["gh", "release", *args], text=True, capture_output=True, check=check)


def assets():
    r = gh("view", TAG, "--json", "assets", check=False)
    if r.returncode:
        return None
    return {a["name"]: a["size"] for a in json.loads(r.stdout)["assets"]}


def ensure_release():
    if assets() is None:
        gh("create", TAG, "--prerelease", "--notes", "Log va so thu tu test HLS Segment Lab (cuta-NNN / cutb-NNN)", check=False)
        if assets() is None:
            sys.exit("Không tạo được release 'cutlab'")


def out_var(k, v):
    if f := os.environ.get("GITHUB_OUTPUT"):
        with open(f, "a") as fh:
            fh.write(f"{k}={v}\n")


def top_seq(have):
    nums = [int(m[1]) for n in (have or {}) if (m := re.match(r"^(?:seq-|cut[ab]-|cutlab-)(\d{3,})", n))]
    return max(nums, default=0)


def seq():
    """Cấp số bằng cách upload seq-NNN KHÔNG ghi đè: GitHub từ chối tên asset trùng, nên hai lần test chạy
    cùng lúc không bao giờ nhận cùng một số (bên thua sẽ thử số kế tiếp)."""
    ensure_release()
    n = top_seq(assets()) + 1
    for _ in range(10):
        mark = Path(f"seq-{n:03d}")
        mark.write_bytes(b"1\n")   # KHÔNG được rỗng: uploads.github.com trả HTTP 400 'Bad Content-Length' với file 0 byte
        r = gh("upload", TAG, str(mark), check=False)
        mark.unlink()
        if r.returncode == 0:
            print(f"{n:03d}")
            out_var("seq", f"{n:03d}")
            return
        if "already exists" not in (r.stderr or "").lower():
            sys.exit("Không cấp được số thứ tự test: " + (r.stderr or "").strip()[:300])
        n = top_seq(assets()) + 1
    sys.exit("Không cấp được số thứ tự test (tranh chấp quá nhiều)")


def release(n):
    n = f"{int(n):03d}"
    have = assets() or {}
    if any(re.match(rf"^(?:cut[ab]-|cutlab-){n}\.", x) for x in have):
        print(f"Số {n} đã có log, giữ nguyên")
        return
    if f"seq-{n}" in have:
        gh("delete-asset", TAG, f"seq-{n}", "-y", check=False)
        print(f"Đã trả lại số {n}")


def upload(files):
    ensure_release()
    for f in files:
        if not Path(f).is_file():
            sys.exit(f"Không thấy file: {f}")
    for i in range(0, len(files), 8):
        for attempt in range(3):
            r = gh("upload", TAG, *files[i:i + 8], "--clobber", check=False)
            if r.returncode == 0:
                break
            time.sleep(3 * (attempt + 1))
        else:
            sys.exit("Upload log lỗi: " + r.stderr.strip()[:300])
    print("Đã lưu log vào release 'cutlab': " + ", ".join(Path(f).name for f in files))


def download(name, d):
    Path(d).mkdir(parents=True, exist_ok=True)
    r = gh("download", TAG, "-p", name, "-D", d, "--clobber", check=False)
    if r.returncode or not (Path(d) / name).exists():
        sys.exit(f"Không tải được {name} từ release 'cutlab'")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("seq")
    u = sub.add_parser("upload")
    u.add_argument("files", nargs="+")
    d = sub.add_parser("download")
    d.add_argument("name")
    d.add_argument("-D", default=".")
    r = sub.add_parser("release")
    r.add_argument("n")
    e = sub.add_parser("exists")
    e.add_argument("name")
    a = ap.parse_args()
    if a.cmd == "seq":
        seq()
    elif a.cmd == "upload":
        upload(a.files)
    elif a.cmd == "release":
        release(a.n)
    elif a.cmd == "download":
        download(a.name, a.D)
    else:
        sys.exit(0 if a.name in (assets() or {}) else 1)


if __name__ == "__main__":
    main()
