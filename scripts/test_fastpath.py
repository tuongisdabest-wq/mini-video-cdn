#!/usr/bin/env python3
"""Thử cục bộ đường deploy nhanh: gh giả (thư mục thay cho GitHub Release) + Cloudflare giả (từ test_pagesdeploy.py).
Chạy: python3 scripts/test_fastpath.py   (cần pip install blake3)
Chứng minh: (1) site chưa có hash -> đường cũ, sau đó có hashes.json; (2) lần sau FAST, KHÔNG tải gói cũ;
(3) catalog + state + manifest của đường nhanh GIỐNG HỆT đường cũ dựng lại từ đầu; (4) deploy bằng pagesdeploy chạy được với
máy chủ giả; (5) hash lệch phiên bản thì tự rơi về đường cũ; (6) lỗi hết chỗ không tính vào fails."""
import json, os, shutil, stat, subprocess, sys, tempfile, threading, unittest
from http.server import HTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_pagesdeploy as tp

GH = r'''#!/usr/bin/env python3
import json, os, shutil, sys
from pathlib import Path
root = Path(os.environ["FAKE_GH"]); a = sys.argv[1:]
log = root / "_calls.log"
with open(log, "a") as f: f.write(" ".join(a) + "\n")
assert a[0] == "release", a
cmd, rest = a[1], a[2:]
def tags(): return sorted(p.name for p in root.iterdir() if p.is_dir())
if cmd == "list":
    print(json.dumps([{"tagName": t} for t in tags()]))
elif cmd == "view":
    t = rest[0]
    if t not in tags(): sys.exit(1)
    if "assets" in rest[-1]: print(json.dumps({"assets": [{"name": x.name, "size": x.stat().st_size} for x in sorted((root / t).iterdir())]}))
    else: print(json.dumps({"tagName": t}))
elif cmd == "create":
    (root / rest[0]).mkdir(exist_ok=True)
elif cmd == "download":
    t, pats, dest, out = rest[0], [], ".", None
    i = 1
    while i < len(rest):
        if rest[i] == "-p": pats.append(rest[i + 1]); i += 2
        elif rest[i] == "-D": dest = rest[i + 1]; i += 2
        elif rest[i] == "-O": out = rest[i + 1]; i += 2
        else: i += 1
    for n in pats:
        src = root / t / n
        if not src.exists(): sys.exit(f"khong co {n}")
        if out: Path(out).parent.mkdir(parents=True, exist_ok=True); shutil.copy(src, out)
        else: Path(dest).mkdir(parents=True, exist_ok=True); shutil.copy(src, Path(dest) / n)
elif cmd == "upload":
    t = rest[0]; (root / t).mkdir(exist_ok=True)
    for x in rest[1:]:
        if not x.startswith("--"): shutil.copy(x, root / t / Path(x).name)
elif cmd == "delete-asset":
    (root / rest[0] / rest[1]).unlink(missing_ok=True)
else:
    sys.exit("lenh gia chua ho tro: " + cmd)
'''

class Fast(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.bin = cls.tmp / "bin"; cls.bin.mkdir()
        (cls.bin / "gh").write_text(GH); (cls.bin / "gh").chmod(0o755)
        cls.gh = cls.tmp / "gh"; cls.gh.mkdir()
        cls.srv = tp.HTTPServer(("127.0.0.1", 0), tp.H); cls.srv.f = tp.Fake()
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.api = f"http://127.0.0.1:{cls.srv.server_port}"
        cls.run_no = 0

    @classmethod
    def tearDownClass(cls): cls.srv.shutdown()

    def env(self, d, **kw):
        e = dict(os.environ, PATH=f"{self.bin}:{os.environ['PATH']}", FAKE_GH=str(self.gh), PROJECT="vcdn",
                 MAX_SITE_MB="5000", CF_API_BASE=self.api, CLOUDFLARE_ACCOUNT_ID="acct", CLOUDFLARE_API_TOKEN="tok",
                 GITHUB_ENV=str(d / "ghenv"), TITLE="t", CATEGORY="normal", ALBUM="", SRC_NAME="x.mp4")
        for k in ("FAST", "FORCE_SLOW", "BATCH_IDS", "BATCH_VERS", "VIDEO_ID", "NOOP", "BATCH_ID"):
            e.pop(k, None)
        env_file = d / "ghenv"
        if env_file.exists():   # giả lập GITHUB_ENV: các bước sau thấy biến của bước trước
            for line in env_file.read_text().splitlines():
                if "=" in line: k, v = line.split("=", 1); e[k] = v
        e.update(kw); return e

    def sh(self, d, *args, ok=True, **kw):
        r = subprocess.run([sys.executable, str(HERE / "site.py"), *args], cwd=d, env=self.env(d, **kw),
                           text=True, capture_output=True)
        if ok and r.returncode: self.fail(f"{args} lỗi:\n{r.stdout}\n{r.stderr}")
        return r

    def tree(self, d, vid, nseg, tag):
        w = d / "work"; (w / "hls").mkdir(parents=True)
        for i in range(nseg): (w / "hls" / f"seg{i}.m4s").write_bytes((f"{vid}{tag}{i}" * 20).encode())
        (w / "hls" / "master.m3u8").write_text(f"#EXTM3U {vid} {tag}")
        (w / "meta.json").write_text(json.dumps({"duration": 10, "renditions": ["1080p"], "muxed": True, "segment": 2}))
        (w / "estimate.json").write_text(json.dumps({"new": 10**6, "new_files": 999, "fast": True}))

    def dirs(self, name):
        d = self.tmp / name; shutil.rmtree(d, ignore_errors=True); d.mkdir()
        shutil.copytree(HERE.parent / "web", d / "web"); shutil.copytree(HERE, d / "scripts")
        return d

    def encode(self, vid, nseg, tag="a"):
        Fast.run_no += 1; ver = f"{Fast.run_no}-1"
        d = self.dirs(f"enc-{vid}-{Fast.run_no}")
        self.tree(d, vid, nseg, tag)
        self.sh(d, "pack", vid, ver, "work", f"work/store/{vid}.tar", ACTION="add", GITHUB_ACTIONS="")
        est = json.loads((d / "work/estimate.json").read_text())
        self.sh(d, "stage-up", vid, ver, ACTION="add", VIDEO_ID=vid, GITHUB_RUN_ID=str(Fast.run_no))
        return ver, est

    def deploy(self, vid, ver, name, fast_expected=None, **kw):
        d = self.dirs(name); kw.update(ACTION="add", VIDEO_ID=vid, GITHUB_RUN_ID=ver.split("-")[0], GITHUB_RUN_ATTEMPT="1")
        self.sh(d, "claim", vid, ver, **kw)
        self.sh(d, "stage-down", vid, ver, **kw)
        (self.gh / "_calls.log").write_text("")
        r = self.sh(d, "fetch", **kw)
        calls = (self.gh / "_calls.log").read_text()
        tar_dl = [l for l in calls.splitlines() if l.startswith("release download hls-store") and ".tar" in l]
        self.sh(d, "build", **kw)
        return d, r.stdout, tar_dl, kw

    def publish(self, d, kw):
        self.sh(d, "publish", **kw)

    def test_flow(self):
        # --- phim a: site trống, đường cũ, sau đó có hashes.json
        ver_a, est = self.encode("a", 6)
        self.assertEqual(est["new_files"], 7)               # đếm số thật: 6 mảnh + master (không còn 999 ước tính)
        self.assertEqual(est["est_files"], 999)
        d, out, dl, kw = self.deploy("a", ver_a, "dep-a")
        self.assertEqual(env_of(d).get("FAST"), "false")
        self.publish(d, kw)
        self.assertTrue((self.gh / "hls-store" / "hashes.json").exists())
        # gói kiểu cũ <id>.tar (không mang số run, như phim 'demo' ở site thật) vẫn phải đi đường nhanh
        self.sh(d, "stage-clean", "a", ver_a, **kw)   # như workflow: dọn kho tạm sau khi đăng
        pk = next((self.gh / "hls-store").glob("a.*of*.tar")); pk.rename(self.gh / "hls-store" / "a.tar")
        # --- phim b: site đã có hash -> đường nhanh, KHÔNG tải gói cũ
        ver_b, _ = self.encode("b", 4)
        d, out, dl, kw = self.deploy("b", ver_b, "dep-b")
        self.assertEqual(env_of(d).get("FAST"), "true", out)
        self.assertEqual(dl, [], f"đường nhanh không được tải gói cũ: {dl}")
        fast_cat = (d / "site/catalog/index.json").read_text()
        fast_state = json.loads((d / "work/state.json").read_text())
        fast_hashes = json.loads((d / "work/hashes.json").read_text())
        mo, ml = json.loads((d / "work/manifest-old.json").read_text()), json.loads((d / "work/manifest-local.json").read_text())
        # --- so với đường cũ dựng lại từ đầu trên cùng dữ liệu
        slow = self.dirs("dep-b-slow")
        shutil.copytree(d / "work/stage", slow / "work/stage"); shutil.copytree(d / "work/store", slow / "work/store")
        shutil.copy(d / "work/batch.json", slow / "work/batch.json") if (d / "work/batch.json").exists() else None
        r = self.sh(slow, "fetch", FORCE_SLOW="true", **kw)
        self.sh(slow, "build", **kw)
        self.assertEqual(fast_cat, (slow / "site/catalog/index.json").read_text())
        self.assertEqual(fast_state, json.loads((slow / "work/state.json").read_text()))
        self.assertEqual(fast_hashes, json.loads((slow / "work/hashes.json").read_text()))
        full = tp.pd.hash_dir(slow / "site")
        self.assertEqual({**mo, **ml}, full)                 # manifest gộp == băm cả site đầy đủ
        # --- deploy thật bằng pagesdeploy với Cloudflare giả (đã có file phim a từ lần deploy cũ)
        tp.pd.API = self.api
        os.environ.update(CLOUDFLARE_ACCOUNT_ID="acct", CLOUDFLARE_API_TOKEN="tok")
        old_site = slow / "site"
        r = subprocess.run([sys.executable, str(HERE / "pagesdeploy.py"), "deploy", "--project", "p", "--manifest",
                            str(d / "work/manifest-old.json"), str(d / "work/manifest-local.json"), "--local", str(old_site),
                            "--specials", str(old_site)], cwd=d, env=self.env(d), text=True, capture_output=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        # --- publish rồi phim c: vẫn nhanh, state/hashes nối tiếp
        self.publish(d, kw)
        ver_c, _ = self.encode("c", 3)
        d2, out, dl, kw2 = self.deploy("c", ver_c, "dep-c")
        self.assertEqual(env_of(d2).get("FAST"), "true", out)
        self.assertEqual(dl, [])
        self.assertEqual(sorted(json.loads((d2 / "work/state.json").read_text())), ["a", "b", "c"])
        self.publish(d2, kw2)
        # --- hash lệch phiên bản -> tự rơi về đường cũ
        hp = self.gh / "hls-store" / "hashes.json"; h = json.loads(hp.read_text()); h["a"]["version"] = "0-0"; hp.write_text(json.dumps(h))
        ver_d, _ = self.encode("d", 2)
        d3, out, dl, kw3 = self.deploy("d", ver_d, "dep-d")
        self.assertEqual(env_of(d3).get("FAST"), "false")
        self.assertTrue(dl, "đường cũ phải tải gói")
        # --- lỗi hết chỗ không tính fails
        d4 = self.dirs("cap"); (d4 / "work").mkdir(); (d4 / "work/limit").write_text("10")   # trần 10 byte: build phải báo hết chỗ
        r = self.sh(d4, "build", ok=False, ACTION="add", VIDEO_ID="x")
        self.assertNotEqual(r.returncode, 0)
        self.assertTrue((d4 / "work/capacity.flag").exists())
        self.sh(d4, "stage-fail", ACTION="add", VIDEO_ID="d", BATCH_VERS=f"d:{ver_d}")
        self.assertFalse(list((self.gh / "hls-stage").glob("*.fail*.json")))


def env_of(d):
    out = {}
    f = d / "ghenv"
    if f.exists():
        for line in f.read_text().splitlines():
            if "=" in line: k, v = line.split("=", 1); out[k] = v
    return out

if __name__ == "__main__":
    unittest.main(verbosity=2)
