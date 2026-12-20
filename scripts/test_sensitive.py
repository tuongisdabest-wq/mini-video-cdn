#!/usr/bin/env python3
"""Thử sens_push (site.py): đẩy phim loại sensitive lên Worker dashboard giả bằng máy chủ HTTP cục bộ.
Chạy: python3 scripts/test_sensitive.py"""
import json, os, sys, tempfile, threading, unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import importlib.util
spec = importlib.util.spec_from_file_location("vsite", Path(__file__).parent / "site.py")
vsite = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vsite)

LOG, THUMBS_HAVE = [], set()
FAIL_ONCE = {"n": 0}

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("content-length") or 0))
        LOG.append((self.path, self.headers.get("authorization"), self.headers.get("content-type"), body))
        if self.headers.get("authorization") != "Bearer mk":
            self.send_response(401); self.end_headers(); self.wfile.write(b"{}"); return
        if self.path == "/api/runner/sens" and FAIL_ONCE["n"] > 0:
            FAIL_ONCE["n"] -= 1
            self.send_response(503); self.end_headers(); self.wfile.write(b"{}"); return
        if self.path == "/api/runner/sens":
            d = json.loads(body)
            out = {"ok": True, "need": [k for k, v in d["videos"].items() if v.get("sthumb") and (k not in THUMBS_HAVE or k in d["fresh"])]}
        else:
            THUMBS_HAVE.add(self.path.rsplit("/", 1)[1]); out = {"ok": True}
        data = json.dumps(out).encode()
        self.send_response(200); self.send_header("content-type", "application/json"); self.end_headers(); self.wfile.write(data)

class T(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_port}"
        cls.tmp = Path(tempfile.mkdtemp())
        (cls.tmp / "a.jpg").write_bytes(b"\xff\xd8\xff-anh-a")
        vsite.time.sleep = lambda s: None   # không chờ khi thử lại

    def setUp(self):
        LOG.clear(); THUMBS_HAVE.clear(); FAIL_ONCE["n"] = 0
        for k in ("DASH_PASSWORD", "DASH_URL", "CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_TOKEN"):
            os.environ.pop(k, None)

    def cfg(self):
        os.environ.update(DASH_PASSWORD="mk", DASH_URL=self.url)

    def test_push_list_and_thumb(self):
        self.cfg()
        sens = {"x1": {"title": "A", "category": "sensitive", "sthumb": True}, "x2": {"title": "B", "category": "sensitive"}}
        base = vsite.sens_push(sens, {"x1": self.tmp / "a.jpg"}, {"x1"})
        self.assertEqual(base, self.url)
        self.assertEqual([p for p, *_ in LOG], ["/api/runner/sens", "/api/runner/sthumb/x1"])
        self.assertEqual(LOG[1][2], "image/jpeg")
        self.assertEqual(LOG[1][3], b"\xff\xd8\xff-anh-a")
        self.assertEqual(json.loads(LOG[0][3])["fresh"], ["x1"])

    def test_second_run_skips_known_thumb(self):
        self.cfg()
        sens = {"x1": {"title": "A", "category": "sensitive", "sthumb": True}}
        vsite.sens_push(sens, {"x1": self.tmp / "a.jpg"}, set())
        LOG.clear()
        vsite.sens_push(sens, {"x1": self.tmp / "a.jpg"}, set())
        self.assertEqual([p for p, *_ in LOG], ["/api/runner/sens"], "đã có ảnh thì không gửi lại")

    def test_empty_still_pushes_to_clear(self):
        self.cfg()
        vsite.sens_push({}, {}, set())
        self.assertEqual(json.loads(LOG[0][3])["videos"], {}, "không còn phim 0001 vẫn đẩy danh sách rỗng để xóa kho cũ")

    def test_retry_on_503(self):
        self.cfg(); FAIL_ONCE["n"] = 2
        vsite.sens_push({"x2": {"category": "sensitive"}}, {}, set())
        self.assertEqual(len(LOG), 3)

    def test_wrong_password_stops(self):
        os.environ.update(DASH_PASSWORD="sai", DASH_URL=self.url)
        with self.assertRaises(OSError):
            vsite.sens_push({"x2": {"category": "sensitive"}}, {}, set())
        self.assertEqual(len(LOG), 1, "401 không thử lại")

    def test_not_configured(self):
        self.assertEqual(vsite.sens_push({}, {}, set()), "", "không có phim 0001 và chưa có dashboard thì bỏ qua")
        with self.assertRaises(SystemExit):
            vsite.sens_push({"x2": {"category": "sensitive"}}, {}, set())

if __name__ == "__main__":
    unittest.main(verbosity=2)
