#!/usr/bin/env python3
"""Mở trang xem bằng Chromium, tìm link m3u8/MP4 mà trang gửi đi. Chỉ dò link, không tải.

Chỉ dùng cho nội dung bạn có quyền tải. Gặp màn xác minh của Cloudflare thì dừng, không bấm vào.
Vào: JSON {"url", "cookies"} qua stdin. Ra: một dòng JSON ở stdout. Không in link ra log.
"""
import json, sys, time
from urllib.parse import urlsplit

from playwright.sync_api import Error, sync_playwright

from fetch import Fail, check_url


def guard(route):
    """Chặn request tới địa chỉ nội bộ."""
    url = route.request.url
    try:
        if urlsplit(url).scheme in ("http", "https"):
            check_url(url)
        route.continue_()
    except Fail:
        route.abort()


def kind_of(resp):
    path = urlsplit(resp.url).path.lower()
    ctype = resp.headers.get("content-type", "").lower()
    if resp.status not in (200, 206):
        return None
    if path.endswith(".m3u8") or "mpegurl" in ctype:
        return "hls"
    if path.endswith(".mp4") or ctype.startswith("video/mp4"):
        return "mp4"
    return None


def score(resp):
    """Master playlist > playlist thường > MP4 lớn nhất."""
    if kind_of(resp) == "hls":
        try:
            return (3 if "#EXT-X-STREAM-INF" in resp.text() else 2, 0)
        except Error:
            return (2, 0)
    total = resp.headers.get("content-range", "").rpartition("/")[2] or resp.headers.get("content-length", "")
    return (1, int(total) if total.isdigit() else 0)


def press_play(page):
    for frame in page.frames:
        try:
            frame.locator("video").first.click(timeout=1000)
            return
        except Error:
            pass


def launch(p):
    try:
        return p.chromium.launch(chromium_sandbox=True)
    except Error:
        print("Không bật được sandbox Chromium, chạy không sandbox", file=sys.stderr)
        return p.chromium.launch()


def probe(page_url, cookies, wait=45):
    check_url(page_url)
    media, blocked = [], []

    def on_response(resp):
        if resp.headers.get("cf-mitigated") == "challenge" and resp.request.resource_type == "document":
            blocked.append(True)
        elif kind_of(resp):
            media.append(resp)

    with sync_playwright() as p:
        browser = launch(p)
        try:
            ctx = browser.new_context(service_workers="block")
            for host, value in cookies.items():     # cookie app gửi, chỉ cho đúng tên máy chủ
                pairs = (part.strip().partition("=") for part in value.split(";"))
                jar = [{"name": k, "value": v, "url": f"https://{h}/"}
                       for k, eq, v in pairs if eq and k for h in (host, "www." + host)]
                if jar:
                    ctx.add_cookies(jar)
            ctx.route("**/*", guard)
            ctx.on("response", on_response)
            page = ctx.new_page()
            page.goto(page_url, wait_until="domcontentloaded", timeout=60_000)
            end, pressed = time.time() + wait, False
            while time.time() < end and not blocked:
                page.wait_for_timeout(2000)
                if media:
                    page.wait_for_timeout(3000)    # chờ thêm để thấy master hoặc file chính
                    break
                if not pressed:
                    press_play(page)
                    pressed = True
            if blocked:
                return {"error": "challenge"}
            if not media:
                return {"error": "no_media"}
            best = max(media, key=score)
            h = best.request.all_headers()
            return {"url": best.url, "kind": kind_of(best), "title": page.title(),
                    "headers": {k: h[k] for k in ("referer", "origin", "user-agent") if k in h},
                    "cookie": "; ".join(f"{c['name']}={c['value']}" for c in ctx.cookies(best.url))}
        finally:
            browser.close()


if __name__ == "__main__":
    data = json.load(sys.stdin)
    try:
        print(json.dumps(probe(data["url"], data.get("cookies") or {})))
    except Exception as e:  # noqa: BLE001  (không in nội dung lỗi vì có thể chứa link)
        print(json.dumps({"error": type(e).__name__}))
