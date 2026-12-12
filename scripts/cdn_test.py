#!/usr/bin/env python3
"""Đo CDN từ máy của bạn (Termux). Chỉ dùng thư viện chuẩn.
   python cdn_test.py https://media.example.com/videos/demo/1-1/master.m3u8 [số_segment]
"""
import csv, sys, time, urllib.request
from urllib.parse import urljoin

FIELDS = ["round", "status", "cf_cache", "ttfb_ms", "total_ms", "kbytes", "mbps", "content_type", "cache_control", "url"]

def get(url, rng=None):
    h = {"User-Agent": "vcdn-test/1"}
    if rng:
        h["Range"] = rng
    t0 = time.perf_counter()
    with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=30) as r:
        ttfb = time.perf_counter() - t0
        body = r.read()
        total = time.perf_counter() - t0
        return r.status, r.headers, body, ttfb, total

def lines(body):
    return [l for l in body.decode().splitlines() if l and not l.startswith("#")]

def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    master = sys.argv[1]
    count = int(sys.argv[2]) if len(sys.argv) > 2 else 5
    variant = urljoin(master, lines(get(master)[2])[-1])  # mức cao nhất
    segs = [urljoin(variant, s) for s in lines(get(variant)[2])][:count]
    rows = []
    for rnd in (1, 2):
        for url in [master, variant, *segs]:
            st, h, body, ttfb, total = get(url)
            rows.append(dict(zip(FIELDS, [rnd, st, h.get("cf-cache-status", "-"), round(ttfb*1000), round(total*1000),
                        round(len(body)/1024), round(len(body)*8/total/1e6, 2), h.get("content-type"),
                        h.get("cache-control"), url])))
            r = rows[-1]
            print(f"#{rnd} {st} {r['cf_cache']:8} ttfb={r['ttfb_ms']}ms {r['mbps']}Mbps {url.rsplit('/', 2)[-2]}/{url.rsplit('/', 1)[-1]}")
    st, h, body, *_ = get(segs[0], "bytes=0-1023")
    ok = st == 206 and len(body) == 1024
    print(f"\nRange: HTTP {st}, {h.get('content-range')} -> {'ĐẠT' if ok else 'KHÔNG ĐẠT'}")
    second = [r for r in rows if r["round"] == 2]
    hits = sum(r["cf_cache"] == "HIT" for r in second)
    print(f"Cache HIT lượt 2: {hits}/{len(second)}")
    with open("cdn_result.csv", "w", newline="") as f:
        w = csv.DictWriter(f, FIELDS); w.writeheader(); w.writerows(rows)
    print("Đã ghi cdn_result.csv")

if __name__ == "__main__":
    main()
