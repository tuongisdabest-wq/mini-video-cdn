#!/usr/bin/env python3
"""Đo mạng cho bản cắt A/B (cuta-NNN, cutb-NNN) sau khi deploy, rồi gộp với log lúc cắt thành MỘT log chuẩn.

  cut_probe.py <base_url> <id> [--upload] [--out cutlog] [--build FILE] [--max-segs 40] [--cap-mbps 8]
  cut_probe.py --master <url master.m3u8> <id> ...      (đo trực tiếp một URL, dùng khi thử cục bộ)
  cut_probe.py compare <a.log.json> <b.log.json> [-o file.md]

Đo (như một trình phát, tuần tự, qua URL công khai):
  - phản hồi: TTFB và thời gian tải master, playlist, init, từng mảnh mẫu;
  - khởi động: master + playlist + init + mảnh đầu (thời gian tới khi có khung hình đầu, chưa tính giải mã);
  - tốc độ: Mbps tải thật của từng mảnh, so với bitrate mảnh -> tỉ lệ realtime (>1 là tải nhanh hơn phát);
  - tua: nhảy tới 8 vị trí (mảnh chưa tải trước đó = tua lạnh, rồi tải lại = tua nóng); Pages không có Range nên
    phải tải trọn mảnh mới phát được, mảnh càng nặng tua càng chậm;
  - Range và cache: status 206 hay 200, cf-cache-status.
Ghi <out>/<id>.net.json, <id>.log.json (gộp), <id>.log.md; --upload đưa lên release 'cutlab' và chép bảng vào
$GITHUB_STEP_SUMMARY. Chỉ dùng thư viện chuẩn. Chỉ ĐỌC (GET), không ghi gì lên site."""
import argparse, json, os, random, re, statistics, subprocess, sys, time, urllib.error, urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin

SCHEMA = "vcdn-cutlog/1"
UA = {"User-Agent": "vcdn-cutprobe/1"}


# ----------------------------------------------------------------------------- HTTP
def fetch(url, rng=None, timeout=60):
    """GET một URL. Trả về (thông tin đo, body). TTFB = từ lúc gửi tới khi nhận xong header (gồm DNS/TLS)."""
    h = dict(UA)
    if rng:
        h["Range"] = rng
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=timeout) as r:
            ttfb = time.perf_counter() - t0
            body = r.read()
            total = time.perf_counter() - t0
            hd = r.headers
            st = r.status or 200
    except urllib.error.HTTPError as e:
        return {"url": url, "status": e.code, "error": f"HTTP {e.code}", "ttfb_ms": None, "total_ms": None, "bytes": 0}, b""
    except Exception as e:  # noqa: BLE001 - mạng lỗi chỉ ghi vào log, không làm hỏng deploy
        return {"url": url, "status": 0, "error": str(e)[:120], "ttfb_ms": None, "total_ms": None, "bytes": 0}, b""
    n = len(body)
    return ({"url": url, "status": st, "ttfb_ms": round(ttfb * 1000, 1), "total_ms": round(total * 1000, 1),
             "bytes": n, "mbps": round(n * 8 / max(total, 1e-6) / 1e6, 2),
             "cache": hd.get("cf-cache-status") or hd.get("x-cache") or "-",
             "content_type": hd.get("content-type"), "cache_control": hd.get("cache-control"),
             "content_range": hd.get("content-range"), "age": hd.get("age")}, body)


def wait_ok(url, tries=20):
    """Pages có thể chưa lan truyền xong ngay sau deploy: thử lại tới khi có playlist."""
    for i in range(tries):
        m, body = fetch(url)
        if m["status"] == 200 and body.startswith(b"#EXTM3U"):
            return m, body
        time.sleep(3)
    sys.exit(f"Không tải được playlist sau {tries} lần: {url}")


def pct(vals, p):
    if not vals:
        return None
    s = sorted(vals)
    return s[min(len(s) - 1, int(len(s) * p / 100))]


def stats(vals, nd=1):
    vals = [v for v in vals if v is not None]
    if not vals:
        return None
    return {"n": len(vals), "min": round(min(vals), nd), "p50": round(statistics.median(vals), nd),
            "p95": round(pct(vals, 95), nd), "max": round(max(vals), nd), "avg": round(statistics.mean(vals), nd)}


def parse_media(text, base):
    init = re.search(r'#EXT-X-MAP:URI="([^"]+)"', text)
    segs, dur = [], None
    for line in text.splitlines():
        if line.startswith("#EXTINF:"):
            dur = float(line[8:].split(",")[0])
        elif line and not line.startswith("#"):
            segs.append((urljoin(base, line), dur))
    return (urljoin(base, init.group(1)) if init else None), segs


# ----------------------------------------------------------------------------- đo
def pick_sample(n, k, heavy):
    """k mảnh mẫu: đầu, cuối, các mảnh nặng nhất (theo log cắt), còn lại rải đều."""
    if n <= k:
        return list(range(n))
    chosen = {0, n - 1, *heavy[:3]}
    step = n / max(1, k - len(chosen))
    i = 0.0
    while len(chosen) < k and i < n:
        chosen.add(int(i))
        i += step
    return sorted(chosen)


def probe(master_url, cid, build, max_segs, cap, seed):
    m_master, body = wait_ok(master_url)
    variants = [l for l in body.decode().splitlines() if l and not l.startswith("#")]
    pl_url = urljoin(master_url, variants[0])
    m_pl, pl_body = fetch(pl_url)
    init_url, segs = parse_media(pl_body.decode(), pl_url)
    if not segs:
        sys.exit("Playlist không có mảnh nào")
    m_init, _ = fetch(init_url) if init_url else ({}, b"")
    heavy = []
    if build:
        det = build.get("segments_detail") or []
        heavy = [d["i"] for d in sorted(det, key=lambda d: -d["bytes"])]
    sample = pick_sample(len(segs), max_segs, heavy)
    rows, t_cursor = [], 0.0
    starts = []
    for _, d in segs:
        starts.append(t_cursor)
        t_cursor += d
    total_dur = t_cursor
    for i in sample:
        url, dur = segs[i]
        m, _ = fetch(url)
        m.update(i=i, start_s=round(starts[i], 2), dur_s=dur, url=url.rsplit("/", 1)[-1])
        if m.get("bytes"):
            m["bitrate_mbps"] = round(m["bytes"] * 8 / dur / 1e6, 2)
            m["realtime_x"] = round(dur / (m["total_ms"] / 1000), 2)   # >1: tải nhanh hơn thời gian phát
        rows.append(m)
    first = next((r for r in rows if r["i"] == 0), rows[0])
    startup = sum(x.get("total_ms") or 0 for x in (m_master, m_pl, m_init, first))
    # --- tua: ưu tiên mảnh CHƯA tải ở vòng mẫu (lạnh), rồi tải lại đúng mảnh đó (nóng)
    rnd = random.Random(seed)
    seen = {r["i"] for r in rows}
    seeks = []
    for frac in (0.05, 0.2, 0.35, 0.5, 0.65, 0.8, 0.95, rnd.random()):
        pos = frac * total_dur
        i = max(j for j, s0 in enumerate(starts) if s0 <= pos)
        fresh = False
        for off in range(len(segs)):   # mảnh gần vị trí nhất mà chưa nằm trong mẫu (tua lạnh thật)
            cand = next((c for c in (i + off, i - off) if 0 <= c < len(segs) and c not in seen), None)
            if cand is not None:
                i, fresh = cand, True
                break
        seen.add(i)
        url, dur = segs[i]
        cold, _ = fetch(url)
        warm, _ = fetch(url)
        seeks.append({"at_s": round(pos, 1), "seg": i, "fresh": fresh, "seg_kb": round(cold.get("bytes", 0) / 1e3),
                      "cold_ttfb_ms": cold["ttfb_ms"], "cold_ready_ms": cold["total_ms"], "cold_cache": cold.get("cache"),
                      "warm_ttfb_ms": warm["ttfb_ms"], "warm_ready_ms": warm["total_ms"], "warm_cache": warm.get("cache"),
                      "status": cold["status"]})
    rng, _ = fetch(segs[0][0], rng="bytes=0-1023")
    ok = [r for r in rows if r.get("bytes")]
    bad = [r for r in rows if not r.get("bytes")]
    net = {
        "schema": SCHEMA, "kind": "net", "id": cid, "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "master_url": master_url, "from": "GitHub runner (không phải mạng người xem; dùng để so A với B, không phải tốc độ thật của người xem)",
        "ci": {"run_id": os.environ.get("GITHUB_RUN_ID")},
        "playlist": {"master": {k: m_master.get(k) for k in ("status", "ttfb_ms", "total_ms", "bytes", "cache")},
                     "media": {k: m_pl.get(k) for k in ("status", "ttfb_ms", "total_ms", "bytes", "cache")},
                     "init": {k: m_init.get(k) for k in ("status", "ttfb_ms", "total_ms", "bytes", "cache")}},
        "startup_ms": round(startup),
        "sampled": len(rows), "failed": len(bad),
        "response_ttfb_ms": stats([r["ttfb_ms"] for r in ok]),
        "segment_total_ms": stats([r["total_ms"] for r in ok]),
        "download_mbps": stats([r["mbps"] for r in ok], 2),
        "bitrate_mbps": stats([r["bitrate_mbps"] for r in ok], 2),
        "realtime_x": stats([r["realtime_x"] for r in ok], 2),
        "seg_over_cap": sum(1 for r in ok if r["bitrate_mbps"] > cap),
        "seek_cold_ready_ms": stats([s["cold_ready_ms"] for s in seeks]),
        "seek_warm_ready_ms": stats([s["warm_ready_ms"] for s in seeks]),
        "seek_cold_ttfb_ms": stats([s["cold_ttfb_ms"] for s in seeks]),
        "range": {"status": rng.get("status"), "content_range": rng.get("content_range"),
                  "supported": rng.get("status") == 206},
        "cache_hits": {"first_round": sum(1 for r in ok if r.get("cache") == "HIT"), "of": len(ok)},
        "seeks": seeks, "segments_sampled": rows,
    }
    return net


# ----------------------------------------------------------------------------- báo cáo
def fmt(d, key="p50", suffix=""):
    return "-" if not d else f"{d[key]}{suffix}"


def summary_md(log):
    b, n = log.get("output", {}), log.get("net") or {}
    br = log.get("bitrate_mbps", {})
    lines = [f"### {log['id']} (cách {log.get('mode', '?')})", "",
             "| Nhóm | Chỉ số | Giá trị |", "|---|---|---|"]
    add = lambda g, k, v: lines.append(f"| {g} | {k} | {v} |")
    add("Cắt", "Xử lý (giây)", log.get("params", {}).get("process_s"))
    add("Cắt", "Số mảnh / độ dài TB (s) / dài nhất (s)", f"{b.get('segments')} / {b.get('dur_avg_s')} / {b.get('dur_max_s')}")
    add("Cắt", "Dung lượng (MB) / mảnh TB / mảnh max (KB)", f"{b.get('total_mb')} / {b.get('seg_kb_avg')} / {b.get('seg_kb_max')}")
    add("Bitrate (Mbps)", "Cả luồng / mảnh p50 / p95 / đỉnh", f"{br.get('stream_avg')} / {br.get('seg_p50')} / {br.get('seg_p95')} / {br.get('seg_peak')}")
    add("Bitrate (Mbps)", f"Mảnh vượt trần {br.get('cap')} Mbps", f"{br.get('segs_over_cap')} ({br.get('segs_over_cap_pct')}%)")
    ig = log.get("integrity", {})
    add("Toàn vẹn", "Mảnh không keyframe / lỗi giải mã / cảnh báo dts (mẫu)", f"{ig.get('no_keyframe_start')} / {ig.get('decode_errors')} / {ig.get('dts_warnings')} (trên {ig.get('sampled')})")
    ls = log.get("local_seek") or []
    if ls:
        add("Tua cục bộ", "Giải mã khung đầu p50 / max (ms)", f"{round(statistics.median(x['first_frame_ms'] for x in ls))} / {max(x['first_frame_ms'] for x in ls)}")
    if n:
        p = n.get("playlist", {})
        add("Phản hồi (mạng)", "TTFB master / playlist / init (ms)", f"{p['master']['ttfb_ms']} / {p['media']['ttfb_ms']} / {p['init']['ttfb_ms']}")
        add("Phản hồi (mạng)", "TTFB mảnh p50 / p95 (ms)", f"{fmt(n.get('response_ttfb_ms'))} / {fmt(n.get('response_ttfb_ms'), 'p95')}")
        add("Khởi động", "Tới khi có mảnh đầu (ms)", n.get("startup_ms"))
        add("Tốc độ tải (Mbps)", "p50 / thấp nhất", f"{fmt(n.get('download_mbps'))} / {fmt(n.get('download_mbps'), 'min')}")
        add("Tốc độ tải", "Realtime x (p50 / thấp nhất; <1 là giật)", f"{fmt(n.get('realtime_x'))} / {fmt(n.get('realtime_x'), 'min')}")
        add("Tua", "Lạnh sẵn sàng p50 / p95 / max (ms)", f"{fmt(n.get('seek_cold_ready_ms'))} / {fmt(n.get('seek_cold_ready_ms'), 'p95')} / {fmt(n.get('seek_cold_ready_ms'), 'max')}")
        add("Tua", "Nóng (đã cache) p50 (ms)", fmt(n.get("seek_warm_ready_ms")))
        add("Range", "HTTP trả về", f"{n['range']['status']} ({'206 có Range' if n['range']['supported'] else 'không Range, tải trọn mảnh'})")
        add("Cache", "Mảnh HIT vòng đầu", f"{n['cache_hits']['first_round']}/{n['cache_hits']['of']}")
        if n.get("failed"):
            add("LỖI", "Mảnh mẫu tải lỗi", n["failed"])
    return "\n".join(lines) + "\n"


def compare_md(a, b):
    ids = (a["id"], b["id"])
    na, nb = a.get("net") or {}, b.get("net") or {}
    g = lambda log, *path: _dig(log, path)
    rows = [
        ("Cắt: xử lý (giây)", ("params", "process_s")),
        ("Số mảnh", ("output", "segments")),
        ("Độ dài mảnh TB / dài nhất (s)", [("output", "dur_avg_s"), ("output", "dur_max_s")]),
        ("Dung lượng (MB)", ("output", "total_mb")),
        ("Mảnh TB / max (KB)", [("output", "seg_kb_avg"), ("output", "seg_kb_max")]),
        ("Bitrate cả luồng (Mbps)", ("bitrate_mbps", "stream_avg")),
        ("Bitrate mảnh p95 / đỉnh (Mbps)", [("bitrate_mbps", "seg_p95"), ("bitrate_mbps", "seg_peak")]),
        ("% mảnh vượt trần", ("bitrate_mbps", "segs_over_cap_pct")),
        ("TTFB mảnh p50 (ms)", ("net", "response_ttfb_ms", "p50")),
        ("Khởi động tới mảnh đầu (ms)", ("net", "startup_ms")),
        ("Tốc độ tải p50 (Mbps)", ("net", "download_mbps", "p50")),
        ("Realtime x thấp nhất", ("net", "realtime_x", "min")),
        ("Tua lạnh p50 (ms)", ("net", "seek_cold_ready_ms", "p50")),
        ("Tua lạnh max (ms)", ("net", "seek_cold_ready_ms", "max")),
        ("Tua nóng p50 (ms)", ("net", "seek_warm_ready_ms", "p50")),
        ("Lỗi giải mã (mẫu)", ("integrity", "decode_errors")),
    ]
    lines = [f"## So sánh {ids[0]} và {ids[1]}", "", f"| Chỉ số | {ids[0]} | {ids[1]} |", "|---|---|---|"]
    for lab, path in rows:
        paths = path if isinstance(path, list) else [path]
        cells = [" / ".join(str(_dig(x, p)) for p in paths) for x in (a, b)]
        lines.append(f"| {lab} | {cells[0]} | {cells[1]} |")
    return "\n".join(lines) + "\n"


def _dig(d, path):
    for k in path:
        d = d.get(k) if isinstance(d, dict) else None
    return "-" if d is None else d


# ----------------------------------------------------------------------------- chạy
def cutlab(*args):
    return subprocess.run([sys.executable, str(Path(__file__).with_name("cutlab.py")), *args], text=True, capture_output=True)


def run(a):
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    cid = a.id
    if not re.fullmatch(r"cut[ab]-\d{3,}", cid):
        sys.exit(f"id không phải bản cắt A/B: {cid}")
    # log lúc cắt (do seg_lab.py ghi, encode job đã đưa lên release 'cutlab')
    build = None
    if a.build and Path(a.build).exists():
        build = json.loads(Path(a.build).read_text())
    elif a.upload:
        r = cutlab("download", f"{cid}.build.json", "-D", str(out))
        if r.returncode == 0:
            build = json.loads((out / f"{cid}.build.json").read_text())
        else:
            print(f"::warning title=Thiếu log cắt::{cid}.build.json không có trong release 'cutlab'; chỉ ghi log mạng")
    if a.master:
        master = a.master
    else:
        cat = json.loads(Path("site/catalog/index.json").read_text())["videos"]
        if cid not in cat:
            sys.exit(f"Catalog của site không có {cid}")
        master = urljoin(a.base.rstrip("/") + "/", cat[cid]["master"])
    seq = int(re.search(r"(\d+)$", cid)[1])
    cap = a.cap_mbps or (build or {}).get("params", {}).get("cap_mbps") or 8.0
    net = probe(master, cid, build, a.max_segs, cap, seq)
    log = dict(build or {"schema": SCHEMA, "id": cid, "mode": cid[3].upper()})
    log["kind"] = "cutlog"
    log["net"] = net
    (out / f"{cid}.net.json").write_text(json.dumps(net, ensure_ascii=False, indent=1))
    (out / f"{cid}.log.json").write_text(json.dumps(log, ensure_ascii=False, indent=1))
    md = summary_md(log)
    (out / f"{cid}.log.md").write_text(md)
    print(md)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
            f.write(md + "\n")
    compact = {k: net[k] for k in ("startup_ms", "response_ttfb_ms", "download_mbps", "realtime_x",
                                   "seek_cold_ready_ms", "seek_warm_ready_ms", "range")}
    print("VCDN_CUTLOG " + json.dumps({"id": cid, **compact}, ensure_ascii=False, separators=(",", ":")))
    files = [str(out / f"{cid}.log.json"), str(out / f"{cid}.log.md")]
    # cặp A/B cùng số test: có đủ hai log thì ghi bảng so sánh
    pair = ("cutb-" if cid.startswith("cuta") else "cuta-") + cid[5:]
    other = out / f"{pair}.log.json"
    if not other.exists() and a.upload:
        cutlab("download", f"{pair}.log.json", "-D", str(out))
    if other.exists():
        o = json.loads(other.read_text())
        pa, pb = (log, o) if cid.startswith("cuta") else (o, log)
        cmp = compare_md(pa, pb)
        cf = out / f"cutlab-{cid[5:]}.compare.md"
        cf.write_text(cmp)
        files.append(str(cf))
        print(cmp)
        if os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
                f.write(cmp + "\n")
    if a.upload:
        r = cutlab("upload", *files)
        print(r.stdout.strip() or r.stderr.strip())
        if r.returncode:
            sys.exit(1)


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "compare":
        ap = argparse.ArgumentParser()
        ap.add_argument("cmd")
        ap.add_argument("a")
        ap.add_argument("b")
        ap.add_argument("-o")
        x = ap.parse_args()
        md = compare_md(json.loads(Path(x.a).read_text()), json.loads(Path(x.b).read_text()))
        Path(x.o).write_text(md) if x.o else print(md)
        return
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("base", nargs="?", help="URL site, ví dụ https://ten.pages.dev (bỏ trống khi dùng --master)")
    ap.add_argument("id", help="cuta-001 hoặc cutb-001")
    ap.add_argument("--master")
    ap.add_argument("--out", default="cutlog")
    ap.add_argument("--build", help="file <id>.build.json do seg_lab.py ghi")
    ap.add_argument("--max-segs", type=int, default=40)
    ap.add_argument("--cap-mbps", type=float)
    ap.add_argument("--upload", action="store_true", help="đưa log lên release 'cutlab' và đọc/ghi log của bản cặp")
    a = ap.parse_args()
    if not a.master and not a.base:
        sys.exit("Cần <base_url> hoặc --master")
    run(a)


if __name__ == "__main__":
    main()
