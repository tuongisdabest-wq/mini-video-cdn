#!/usr/bin/env python3
"""Thử LOGIC của pagesdeploy.py với máy chủ giả (không cần mạng, không cần blake3).
Chỉ chứng minh luồng gọi, chia lô, mã thoát, manifest. KHÔNG chứng minh hash khớp Cloudflare:
việc đó do workflow pages-direct-test.yml kiểm với dự án Pages thật."""
import base64, hashlib, json, os, subprocess, sys, tempfile, threading, unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import pagesdeploy as pd


class Fake:
    def __init__(self):
        self.have, self.uploads, self.deployments, self.calls = set(), [], [], []
        self.fail_on = None   # khóa (hash) mà nhóm chứa nó sẽ bị trả 403


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def reply(self, result):
        b = json.dumps({"success": True, "errors": [], "result": result}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def body(self):
        return self.rfile.read(int(self.headers.get("Content-Length") or 0))

    def do_GET(self):
        self.server.f.calls.append(("GET", self.path))
        no_project = getattr(self.server.f, "no_project", False)
        self.reply({"jwt": "JWT"}) if self.path.endswith("/upload-token") and not no_project else self.send_error(404)

    def do_POST(self):
        f, raw = self.server.f, self.body()
        f.calls.append(("POST", self.path))
        if self.path.endswith("/check-missing"):
            self.reply([h for h in json.loads(raw)["hashes"] if h not in f.have])
        elif self.path.endswith("/pages/assets/upload"):
            items = json.loads(raw)
            if f.fail_on and f.fail_on in [i["key"] for i in items]:
                return self.send_error(403)
            f.uploads.append([i["key"] for i in items])
            f.have.update(i["key"] for i in items); self.reply(None)
        elif self.path.endswith("/pages/projects"):
            f.no_project = False; self.reply({"name": json.loads(raw)["name"]})
        elif self.path.endswith("/upsert-hashes"):
            self.reply(None)
        elif self.path.endswith("/deployments"):
            f.deployments.append(raw); self.reply({"url": "https://x.pages.dev"})
        else:
            self.send_error(404)


class T(unittest.TestCase):
    def setUp(self):
        self.srv = HTTPServer(("127.0.0.1", 0), H); self.srv.f = Fake()
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        pd.API = f"http://127.0.0.1:{self.srv.server_port}"
        os.environ.update(CLOUDFLARE_ACCOUNT_ID="acct", CLOUDFLARE_API_TOKEN="tok")
        # thay hàm băm bằng blake2b CHỈ trong test này
        pd.new_hasher = lambda: hashlib.blake2b(digest_size=32)
        self.tmp = Path(tempfile.mkdtemp()); os.chdir(self.tmp)

    def tearDown(self): self.srv.shutdown()

    def tree(self, name, files):
        root = self.tmp / name
        for rel, data in files.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True); (root / rel).write_bytes(data)
        return root

    def args(self, manifests, local, specials=None):
        class A: pass
        a = A(); a.project, a.manifest, a.local, a.specials, a.branch = "p", manifests, local, specials, "main"
        return a

    def test_hash_skips_special_and_prefix(self):
        r = self.tree("s", {"index.html": b"x", "_headers": b"h", "v/a.m4s": b"1"})
        m = pd.hash_dir(r)
        self.assertEqual(sorted(m), ["/index.html", "/v/a.m4s"])
        self.assertEqual(sorted(pd.hash_dir(r / "v", "/videos/id/1")), ["/videos/id/1/a.m4s"])

    def test_second_deploy_uploads_only_new(self):
        old = self.tree("old", {"index.html": b"i", "_headers": b"/*\n  X: 1", "videos/a/1/s0.m4s": b"A" * 10, "videos/a/1/master.m3u8": b"m"})
        Path("m_old.json").write_text(json.dumps(pd.hash_dir(old)))
        pd.deploy(self.args(["m_old.json"], [str(old)], str(old)))
        self.assertEqual(sum(map(len, self.srv.f.uploads)), 3)
        # đợt 2: phim cũ chỉ có manifest (KHÔNG có file cục bộ), phim mới có file
        new = self.tree("new", {"videos/b/1/s0.m4s": b"B" * 10, "videos/b/1/master.m3u8": b"mb"})
        Path("m_new.json").write_text(json.dumps(pd.hash_dir(new)))
        before = len(self.srv.f.uploads)
        pd.deploy(self.args(["m_old.json", "m_new.json"], [str(new)], str(old)))
        sent = [k for b in self.srv.f.uploads[before:] for k in b]
        self.assertEqual(len(sent), 2)
        dep = self.srv.f.deployments[-1]
        self.assertIn(b'name="manifest"', dep); self.assertIn(b'name="_headers"', dep)
        self.assertIn(b"/videos/a/1/s0.m4s", dep); self.assertIn(b"/videos/b/1/s0.m4s", dep)

    def test_missing_old_file_exits_3(self):
        old = self.tree("old", {"videos/a/1/s0.m4s": b"A"})
        Path("m.json").write_text(json.dumps(pd.hash_dir(old)))   # Cloudflare chưa có, máy cũng không có file
        with self.assertRaises(SystemExit) as c:
            pd.deploy(self.args(["m.json"], [str(self.tmp / "none")]))
        self.assertEqual(c.exception.code, 3)
        self.assertEqual(json.loads(Path("need.json").read_text()), ["/videos/a/1/s0.m4s"])
        self.assertEqual(self.srv.f.deployments, [])   # không được deploy dở

    def test_prefetch_then_deploy_uploads_nothing(self):
        r = self.tree("hls", {"master.m3u8": b"m", "video/s0.m4s": b"A" * 9, "audio/ja/s0.m4s": b"B" * 9})
        pd.prefetch("acct", "p", "tok", str(r))
        self.assertEqual(sum(map(len, self.srv.f.uploads)), 3)
        self.assertEqual(self.srv.f.deployments, [])   # chỉ đẩy file, không đổi site
        site = self.tree("site", {"videos/a/1/master.m3u8": b"m", "videos/a/1/video/s0.m4s": b"A" * 9, "videos/a/1/audio/ja/s0.m4s": b"B" * 9})
        Path("m.json").write_text(json.dumps(pd.hash_dir(site)))
        pd.deploy(self.args(["m.json"], [str(site)]))
        self.assertEqual(sum(map(len, self.srv.f.uploads)), 3)   # không upload lại
        self.assertEqual(len(self.srv.f.deployments), 1)

    def test_prefetch_skips_missing_project(self):
        self.srv.f.no_project = True
        pd.prefetch("acct", "p-s11", "tok", str(self.tree("hls", {"video/s0.m4s": b"A"})))
        self.assertEqual(self.srv.f.uploads, [])   # không upload, không tạo project mồ côi
        self.assertTrue(self.srv.f.no_project)

    def test_buckets_split(self):
        r = self.tree("s", {f"f{i}.m4s": bytes([i]) * 5 for i in range(5)})
        pd.BUCKET_FILES = 2
        try:
            Path("m.json").write_text(json.dumps(pd.hash_dir(r)))
            pd.deploy(self.args(["m.json"], [str(r)]))
        finally:
            pd.BUCKET_FILES = 2000
        self.assertEqual(sorted(len(b) for b in self.srv.f.uploads), [1, 2, 2])   # upload song song nên thứ tự nhóm không cố định

    def test_parallel_upload_sends_every_file_once(self):
        r = self.tree("s", {f"f{i}.m4s": bytes([i]) * 7 for i in range(20)})
        pd.BUCKET_FILES = 3   # 7 nhóm, 4 luồng
        os.environ["UPLOAD_WORKERS"] = "4"
        try:
            m = pd.hash_dir(r)
            Path("m.json").write_text(json.dumps(m))
            pd.deploy(self.args(["m.json"], [str(r)]))
        finally:
            pd.BUCKET_FILES = 2000; os.environ.pop("UPLOAD_WORKERS")
        sent = [k for b in self.srv.f.uploads for k in b]
        self.assertEqual(len(self.srv.f.uploads), 7)
        self.assertEqual(sorted(sent), sorted(set(m.values())))   # đủ hết, không trùng, không sót
        self.assertEqual(len(self.srv.f.deployments), 1)

    def test_one_failed_bucket_aborts_before_deployment(self):
        r = self.tree("s", {f"f{i}.m4s": bytes([i]) * 7 for i in range(9)})
        m = pd.hash_dir(r)
        pd.BUCKET_FILES = 3
        self.srv.f.fail_on = sorted(m.values())[4]   # một nhóm giữa bị từ chối
        try:
            Path("m.json").write_text(json.dumps(m))
            with self.assertRaises(RuntimeError):
                pd.deploy(self.args(["m.json"], [str(r)]))   # site.sh/pipeline thấy lỗi thì rơi về đường wrangler
        finally:
            pd.BUCKET_FILES = 2000
        self.assertEqual(self.srv.f.deployments, [])   # không tạo deployment dở


if __name__ == "__main__":
    unittest.main(verbosity=2)
