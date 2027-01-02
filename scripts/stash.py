#!/usr/bin/env python3
"""Lưu file nguồn đã tải vào release 'source' khi job dừng chờ quyết định, để chạy tiếp mà KHÔNG phải tải lại.

save    đẩy work/input.mp4 lên release 'source' (tên <video_id>.mp4; từ ~1,9 GB trở lên chia <video_id>.part001, .part002...).
join    ghép <video_id>.part001... về work/input.mp4 (sao chép byte, không mã hóa), mỗi phần xong là xóa ngay khỏi đĩa.
notice  đọc work/decision.json, in dòng VCDN_DECISION {json} (dashboard đọc từ log job) và thẻ ::notice; --skip: in lỗi "bỏ qua phim".
clean   xóa file đã lưu của video này sau khi job tiếp theo thành công.
sweep   xóa file đã lưu quá STASH_DAYS ngày (mặc định 3) mà không ai bấm tiếp.

Chỉ đụng tới file đặt tên theo quy ước lưu nguồn; file tự up tay vào release 'source' không bị xóa (trừ khi trùng quy ước)."""
import argparse, json, os, re, shutil, subprocess, sys, time
from datetime import datetime, timezone
from pathlib import Path

TAG = "source"
PART = min(int(os.environ.get("STASH_PART_BYTES") or 1_900_000_000), 2_000_000_000)   # GitHub: mỗi file dưới 2 GiB
RESERVE = int(os.environ.get("RESERVE_BYTES") or 2_000_000_000)
ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
# quy ước tên dùng cho dọn tự động: mã video (đuôi 6 ký tự hex do dashboard thêm) + .mp4 hoặc .partNNN
SWEEP = re.compile(r"^(?:[a-z0-9][a-z0-9-]*-[0-9a-f]{6}|x[0-9a-f]{20})\.(?:mp4|part\d{3})$")
TITLE = "Cần quyết định"
MARK = "VCDN_DECISION"   # tiền tố dòng log chứa quyết định (worker.js tìm đúng chuỗi này)
ENCODE_X = 4.4

REASON_VI = {
    "height": "độ phân giải cao hơn mức đã chọn", "profile": "profile hình không phát được khi copy",
    "pixfmt": "định dạng điểm ảnh không hợp", "interlaced": "video xen kẽ", "rotation": "video bị xoay bằng metadata",
    "fps": "khung hình/giây không hợp", "bitrate": "bitrate quá cao so với giới hạn mảnh", "codec": "codec không copy được",
    "copy": "ffmpeg lỗi khi copy", "other": "không cắt nhanh được",
}


def gh(*args, check=True):
    return subprocess.run(["gh", "release", *args], text=True, capture_output=True, check=check).stdout


def retry(fn, tries=3):
    for i in range(tries):
        try:
            return fn()
        except subprocess.CalledProcessError as e:
            print(f"Lần {i + 1}/{tries} lỗi: {(e.stderr or '').strip()[:300]}", file=sys.stderr)
            if i == tries - 1:
                raise
            time.sleep(5 * (i + 1))


def fail(msg):
    print(f"::error::{msg}")
    sys.exit(1)


def gb(n):
    return f"{n / 1e9:.2f} GB"


def out_var(k, v):
    if f := os.environ.get("GITHUB_OUTPUT"):
        with open(f, "a") as fh:
            fh.write(f"{k}={v}\n")


def assets():
    try:
        return json.loads(gh("view", TAG, "--json", "assets"))["assets"]
    except subprocess.CalledProcessError:
        return None   # chưa có release


def ensure_release():
    if assets() is None:
        try:
            gh("create", TAG, "--prerelease", "--notes", "Kho file nguon tam: file da tai, cho quyet dinh (tu xoa sau vai ngay)")
        except subprocess.CalledProcessError:
            if assets() is None:
                raise


def group_names(vid, have):
    """Tên asset của một lần lưu: <vid>.mp4 hoặc <vid>.partNNN."""
    rx = re.compile(rf"^{re.escape(vid)}\.(?:mp4|part\d{{3}})$")
    return [a["name"] for a in have if rx.match(a["name"])]


def purge(vid):
    for n in group_names(vid, assets() or []):
        gh("delete-asset", TAG, n, "-y")


def env_vid():
    vid = os.environ.get("VIDEO_ID", "")
    if not ID.match(vid):
        fail(f"video_id '{vid}' không hợp lệ, không lưu được nguồn")
    return vid


# ----------------------------------------------------------------------------- save
def save():
    vid = env_vid()
    src = Path("work/input.mp4")
    if not src.exists():
        fail("Không thấy work/input.mp4 để lưu")
    size = src.stat().st_size
    if not SWEEP.match(f"{vid}.mp4"):
        print(f"::warning::video_id '{vid}' không có đuôi 6 ký tự hex nên workflow dọn tự động sẽ KHÔNG xóa file lưu này; "
              f"hãy xóa tay '{vid}.*' trong release '{TAG}' nếu bỏ phim.")
    ensure_release()
    purge(vid)   # bỏ phần cũ còn sót của cùng mã video (lần lưu trước nhiều phần hơn lần này)
    tmp = Path("work/stash")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    names = []
    if size <= PART:
        name = f"{vid}.mp4"
        dst = tmp / name
        os.replace(src, dst)   # cùng ổ đĩa: không tốn thêm chỗ
        retry(lambda: gh("upload", TAG, str(dst), "--clobber"))
        names.append((name, size))
        dst.unlink()
    else:
        n = -(-size // PART)
        if n > 999:
            fail("File quá lớn để chia phần")
        with open(src, "rb") as f:
            for i in range(1, n + 1):
                name = f"{vid}.part{i:03d}"
                dst = tmp / name
                left = min(PART, size - (i - 1) * PART)
                with open(dst, "wb") as o:
                    while left:
                        buf = f.read(min(left, 16 << 20))
                        if not buf:
                            fail("Đọc file nguồn bị cụt")
                        o.write(buf)
                        left -= len(buf)
                retry(lambda: gh("upload", TAG, str(dst), "--clobber"))
                names.append((name, dst.stat().st_size))
                dst.unlink()   # up xong xóa ngay, đĩa chỉ giữ thêm 1 phần
                print(f"Đã lưu phần {i}/{n}", flush=True)
    have = {a["name"]: a["size"] for a in assets() or []}
    for name, sz in names:
        if have.get(name) != sz:
            fail(f"Asset '{name}' trên release có {have.get(name)} byte, cần {sz}")
    Path("work/stash.json").write_text(json.dumps({"src": names[0][0], "parts": len(names), "bytes": size}))
    print(f"Đã lưu nguồn {gb(size)} vào release '{TAG}': {', '.join(n for n, _ in names)}")


# ----------------------------------------------------------------------------- join
def join(name):
    m = re.fullmatch(r"([A-Za-z0-9._-]+)\.part001", name)
    if not m:
        fail(f"'{name}' không phải phần đầu (.part001)")
    base = m[1]
    parts = {}
    for a in assets() or []:
        mm = re.fullmatch(rf"{re.escape(base)}\.part(\d{{3}})", a["name"])
        if mm:
            parts[int(mm[1])] = a
    n = max(parts, default=0)
    missing = [i for i in range(1, n + 1) if i not in parts]
    if n == 0 or missing:
        fail(f"Thiếu phần {missing or 1} của '{base}' trong release '{TAG}' (file có thể đã bị dọn sau 3 ngày)")
    total = sum(a["size"] for a in parts.values())
    big = max(a["size"] for a in parts.values())
    free = shutil.disk_usage(".").free
    if total + big + RESERVE > free:
        fail(f"Quá tải đĩa: cần {gb(total + big + RESERVE)} để ghép {n} phần, đĩa trống {gb(free)}")
    work = Path("work")
    work.mkdir(exist_ok=True)
    dl = work / "stash_dl"
    shutil.rmtree(dl, ignore_errors=True)
    dl.mkdir()
    dst = work / "input.mp4"
    dst.unlink(missing_ok=True)
    written = 0
    with open(dst, "wb") as o:
        for i in range(1, n + 1):
            pn = parts[i]["name"]
            retry(lambda: gh("download", TAG, "-p", pn, "-D", str(dl), "--clobber"))
            p = dl / pn
            if p.stat().st_size != parts[i]["size"]:
                fail(f"Phần '{pn}' tải về sai kích thước")
            with open(p, "rb") as f:
                shutil.copyfileobj(f, o, 16 << 20)
            written += p.stat().st_size
            p.unlink()
            print(f"Đã ghép phần {i}/{n}", flush=True)
    shutil.rmtree(dl, ignore_errors=True)
    if written != total or dst.stat().st_size != total:
        fail(f"Ghép xong {dst.stat().st_size} byte, cần {total}")
    out_var("joined", "true")
    print(f"Đã ghép {n} phần thành work/input.mp4 ({gb(total)})")


# ----------------------------------------------------------------------------- notice
def esc_cmd(s):
    return s.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def reason_text(d):
    return "; ".join(f"{REASON_VI.get(r['code'], r['code'])} ({r['detail']})" for r in d["reasons"])


def notice(skip=False):
    f = Path("work/decision.json")
    if not f.exists():
        fail("Không có work/decision.json")
    d = json.loads(f.read_text())
    est = d.get("est_min")
    est_txt = f"khoảng {est} phút" if est else "chưa ước tính được"
    if skip:
        print(f"::error title=Bỏ qua phim::Phải mã hóa lại nhưng đã chọn Bỏ qua: {reason_text(d)}")
        return
    st = json.loads(Path("work/stash.json").read_text()) if Path("work/stash.json").exists() else {}
    payload = {
        "v": 1, "id": os.environ.get("VIDEO_ID", ""), "src": st.get("src", ""), "keep": bool(d.get("keep")) and bool(st.get("src")),
        "est_min": est, "reasons": d["reasons"], "codec": d.get("codec"), "profile": d.get("profile"),
        "pix_fmt": d.get("pix_fmt"), "w": d.get("width"), "h": d.get("height"), "dur": d.get("duration"),
        "bytes": d.get("bytes"), "title": os.environ.get("TITLE", ""), "category": os.environ.get("CATEGORY", "auto"),
        "album": os.environ.get("ALBUM", ""),
        "no_subs": os.environ.get("NO_SUBS") == "true", "sub_ops": os.environ.get("SUB_OPS", ""),
    }
    print("== Cần quyết định ==")
    print(f"  Không cắt nhanh được: {reason_text(d)}")
    print(f"  Mã hóa lại sẽ mất {est_txt} (ước tính theo ~{ENCODE_X:g} lần thời gian thực, nguồn khác sẽ khác).")
    print("  Giữ nguyên khả thi: " + ("có, bấm Giữ nguyên trên dashboard" if payload["keep"]
                                       else "không, gửi lại link với 'Tự mã hóa' nếu muốn mã hóa"))
    print(f"  File nguồn đã lưu: {st.get('src') or '(chưa lưu)'}")
    line = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    print(f"{MARK} {line}")   # dashboard đọc dòng này từ log của job (chỉ cần quyền Actions: Read)
    print(f"::notice title={TITLE}::" + esc_cmd(line))   # thẻ hiện trên trang GitHub Actions cho người xem trực tiếp


# ----------------------------------------------------------------------------- clean / sweep
def clean():
    vid, src = os.environ.get("VIDEO_ID", ""), os.environ.get("SOURCE_FILE", "")
    if not ID.match(vid) or not src.startswith(vid + "."):
        print("Nguồn này không phải file do dashboard lưu, giữ nguyên.")
        return
    names = group_names(vid, assets() or [])
    for n in names:
        gh("delete-asset", TAG, n, "-y")
    print(f"Đã xóa nguồn đã lưu: {', '.join(names) or '(không có)'}")


def sweep():
    days = float(os.environ.get("STASH_DAYS") or 3)
    cutoff = time.time() - days * 86400
    have = assets()
    if have is None:
        print("Chưa có release 'source'.")
        return
    gone = 0
    for a in have:
        if not SWEEP.match(a["name"]):
            continue
        t = datetime.fromisoformat(a["createdAt"].replace("Z", "+00:00")).timestamp()
        if t < cutoff:
            gh("delete-asset", TAG, a["name"], "-y")
            gone += 1
            print(f"Xóa {a['name']} ({gb(a['size'])}, quá {days:g} ngày)")
    print(f"Đã dọn {gone} file")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("save")
    sub.add_parser("clean")
    sub.add_parser("sweep")
    j = sub.add_parser("join")
    j.add_argument("name")
    n = sub.add_parser("notice")
    n.add_argument("--skip", action="store_true")
    a = ap.parse_args()
    if a.cmd == "join":
        join(a.name)
    elif a.cmd == "notice":
        notice(a.skip)
    else:
        {"save": save, "clean": clean, "sweep": sweep}[a.cmd]()


if __name__ == "__main__":
    main()
