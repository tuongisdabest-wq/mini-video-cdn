#!/usr/bin/env python3
"""Máy khách của bộ điều phối D1 (Worker dashboard, /api/runner/coord).
D1 giữ: phim chờ đăng (films), khóa đăng từng site (site_locks), số lần tự đăng phần dư của đợt (batch_ctl).
Gói phim vẫn nằm ở release GitHub. Chế độ thường (PARALLEL_DEPLOY khác true): D1 chỉ theo dõi, lỗi D1 chỉ cảnh báo,
khóa chung vcdn-deploy vẫn là thứ chặn deploy trùng. Chế độ song song (PARALLEL_DEPLOY=true): D1 cấp phim và khóa từng site,
lỗi D1 thì dừng job (gói vẫn nằm kho tạm, chạy lại sau)."""
import json, os, time, urllib.request

def parallel():
    return os.environ.get("PARALLEL_DEPLOY") == "true"

def enabled():
    return bool(os.environ.get("DASH_PASSWORD"))

def owner():
    return f"{os.environ.get('GITHUB_RUN_ID', '0')}-{os.environ.get('GITHUB_RUN_ATTEMPT', '1')}"

def call(op, **data):
    from fetch import dash_base
    req = urllib.request.Request(
        f"{dash_base()}/api/runner/coord", data=json.dumps({"op": op, **data}).encode(),
        headers={"Authorization": f"Bearer {os.environ.get('DASH_PASSWORD', '')}",
                 "content-type": "application/json", "User-Agent": "vcdn-runner"})
    for i in range(4):   # mọi thao tác đều an toàn khi gửi lặp lại
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except OSError as e:
            if i == 3 or getattr(e, "code", 500) < 429:
                raise
            time.sleep(2 ** i)

def soft(op, **data):
    """Theo dõi: lỗi D1 không làm hỏng việc đăng phim. Trả None khi lỗi."""
    if not enabled():
        return None
    try:
        return call(op, **data)
    except Exception as e:   # noqa: BLE001
        print(f"::warning::D1 điều phối ({op}) lỗi, bỏ qua: {e}")
        return None

def hard(op, **data):
    """Chế độ song song: không có D1 thì không được đăng."""
    if not enabled():
        raise RuntimeError("thiếu DASH_PASSWORD")
    return call(op, **data)

def lock_wait(site, wait_s=150 * 60, every=15):
    """Giành khóa đăng của site (chỉ chế độ song song). Chờ đến wait_s giây; hết hạn trả False."""
    end, shown = time.time() + wait_s, 0.0
    while True:
        r = hard("lock", owner=owner(), site=int(site))
        if r.get("granted"):
            return True
        if time.time() >= end:
            return False
        if time.time() - shown > 120:
            print(f"Site {site} đang được '{r.get('holder')}' đăng, chờ...", flush=True)
            shown = time.time()
        time.sleep(every)

def busy_sites():
    """Site đang bị lần deploy KHÁC giữ khóa (chỉ chế độ song song). Lỗi D1 thì coi như không site nào bận
    (khóa vẫn là chốt chặn cuối, chỉ mất khả năng né)."""
    if not (parallel() and enabled()):
        return set()
    try:
        return {int(x["site"]) for x in call("locks", owner=owner()).get("locks", [])}
    except Exception as e:   # noqa: BLE001
        print(f"::warning::Không đọc được khóa site từ D1, không né site bận: {e}")
        return set()
