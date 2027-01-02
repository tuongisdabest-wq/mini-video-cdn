#!/usr/bin/env python3
"""Cookie chỉ được gửi đúng tên máy chủ, qua https; mã ck: đọc đúng."""
import os, sys
sys.path.insert(0, os.path.dirname(__file__))
import fetch

fetch.COOKIE_JAR.update({"example.com": "sid=abcdef123; t=1"})
assert fetch.cookie_headers("https://example.com/a")["Cookie"].startswith("sid=")
assert fetch.cookie_headers("https://www.example.com/a")
assert not fetch.cookie_headers("http://example.com/a")
assert not fetch.cookie_headers("https://evil-example.com/a")
assert not fetch.cookie_headers("https://example.com.evil.net/a")
assert not fetch.cookie_headers("https://cdn.example.com/a")
assert fetch.cookie_key("https://a/x https://b/ ck:" + "a" * 32) == "a" * 32
assert fetch.cookie_key("https://a/ck:" + "a" * 32) is None
path = fetch.cookie_file()
text = open(path).read()
os.unlink(path)
assert "example.com\tFALSE\t/\tTRUE\t2147483647\tsid\tabcdef123" in text

# Header app gửi: đúng tên miền, chỉ https, và không bao giờ đi qua yt-dlp
os.environ.pop("SOURCE_HEADERS", None)
fetch.HEADER_JAR.update({"example.com": {"authorization": "Bearer abcdef123"}})
assert fetch.auth_headers("https://www.example.com/a")["authorization"] == "Bearer abcdef123"
assert fetch.auth_headers("http://example.com/a") == {}
assert fetch.auth_headers("https://cdn.other.net/a") == {}
calls = []
fetch.fetch_hls = lambda url, meter: calls.append("own")
fetch.run_ytdlp = lambda *a: calls.append("ytdlp") or True
fetch._has_side_tracks = lambda url: False
fetch.fetch_m3u8("https://example.com/v.m3u8", None, None)
assert calls == ["own"]
print("OK")
