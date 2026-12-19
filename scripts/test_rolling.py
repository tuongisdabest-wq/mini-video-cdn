#!/usr/bin/env python3
"""Thử claim_batch: (1) file lỗi không chặn cả đợt (đăng dần); (2) site không đủ chỗ thì lấy phần vừa, phần dư để lại;
(3) site trống nhận phim đầu dù lớn hơn trần, phim sau để lại.
Chạy: python3 scripts/test_rolling.py"""
import json, os, sys, tempfile, unittest
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import site as _unused  # noqa: F401  (tránh nhầm với module site của Python: nạp bằng đường dẫn bên dưới)
import importlib.util
spec = importlib.util.spec_from_file_location("vsite", HERE / "site.py")
vs = importlib.util.module_from_spec(spec); spec.loader.exec_module(vs)

def entry(i, size=10):
    return {"id": i, "ver": "1-1", "size": size, "parts": [f"{i}.tar"], "side": []}

class Roll(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(); os.chdir(self.d)
        Path("work").mkdir()
        self.calls = []
        vs.registry.call = self.fake
        vs.set_env = lambda **kv: self.calls.append(("env", kv))
        self.rows = []
        for k in ("PARALLEL_DEPLOY", "DASH_PASSWORD", "NOOP"):
            os.environ.pop(k, None)
        os.environ["MAX_SITE_MB"] = "100"   # 100 MB
        os.environ.pop("GITHUB_ENV", None)

    def fake(self, op, **kw):
        self.calls.append((op, kw))
        return {"files": self.rows}

    def run_claim(self, ents, est, rows):
        self.rows = rows
        return vs.claim_batch("7", {}, {}, ents, est)

    def row(self, i, status="ready"):
        return {"file_id": i, "video_id": f"v{i}", "status": status, "output_ref": f"v{i}.1-1" if status == "ready" else None}

    def test_missing_does_not_block(self):
        ents = [entry("v0"), entry("v1")]
        est = {e["id"]: {"batch": "7", "new": 1_000_000, "new_files": 100} for e in ents}
        self.run_claim(ents, est, [self.row(0), self.row(1), self.row(2, "failed")])
        env = [c[1] for c in self.calls if c[0] == "env"][-1]
        self.assertEqual(env["BATCH_IDS"], "v0,v1")
        self.assertFalse(Path("work/leftover.json").exists())

    def test_split_leftover(self):
        ents = [entry("v0"), entry("v1"), entry("v2")]
        est = {e["id"]: {"batch": "7", "new": 40_000_000, "new_files": 100} for e in ents}   # 3x40MB > 100MB
        self.run_claim(ents, est, [self.row(i) for i in range(3)])
        env = [c[1] for c in self.calls if c[0] == "env"][-1]
        self.assertEqual(env["BATCH_IDS"], "v0,v1")
        self.assertEqual(json.loads(Path("work/leftover.json").read_text()), ["v2"])
        b = json.loads(Path("work/batch.json").read_text())
        self.assertEqual(b["new"], 80_000_000)

    def test_empty_site_takes_big_first(self):
        ents = [entry("v0"), entry("v1")]
        est = {e["id"]: {"batch": "7", "new": 200_000_000, "new_files": 100} for e in ents}   # mỗi phim > trần
        self.run_claim(ents, est, [self.row(0), self.row(1)])
        env = [c[1] for c in self.calls if c[0] == "env"][-1]
        self.assertEqual(env["BATCH_IDS"], "v0")
        self.assertEqual(json.loads(Path("work/leftover.json").read_text()), ["v1"])

class Coord(unittest.TestCase):
    """Điều phối D1 phía runner, với D1 giả."""
    def setUp(self):
        self.d = tempfile.mkdtemp(); os.chdir(self.d); Path("work").mkdir()
        os.environ.update(DASH_PASSWORD="pw", GITHUB_RUN_ID="42", GITHUB_RUN_ATTEMPT="1")
        for k in ("PARALLEL_DEPLOY", "NOOP", "COORD_SITE", "BATCH_ID"):
            os.environ.pop(k, None)
        os.environ.pop("GITHUB_ENV", None)
        self.log, self.grant, self.boom = [], None, False
        vs.coord.call = self.call
        vs.coord.time.sleep = lambda s: None
        self.b = [{"id": i, "ver": "1-1", "size": 10, "new": 5, "new_files": 2} for i in ("a", "b", "c")]

    def tearDown(self):
        for k in ("PARALLEL_DEPLOY", "NOOP", "COORD_SITE", "BATCH_ID", "DASH_PASSWORD", "ACTION"):
            os.environ.pop(k, None)

    def call(self, op, **kw):
        self.log.append((op, kw))
        if self.boom:
            raise OSError("D1 chết")
        if op == "claim":
            return {"granted": [{"id": i, "ver": "1-1"} for i in (self.grant if self.grant is not None else [x["id"] for x in kw["items"]])]}
        if op == "lock":
            return {"granted": self.locked.pop(0) if getattr(self, "locked", None) else True, "holder": "khac"}
        return {"ok": True, "dispatched": True}

    def test_normal_mode_keeps_batch_even_if_d1_denies(self):
        self.grant = ["a"]   # chế độ thường: khóa chung đã chặn trùng, D1 chỉ theo dõi
        self.assertEqual(len(vs.coord_grant(self.b)), 3)

    def test_normal_mode_d1_down_is_ok(self):
        self.boom = True
        self.assertEqual(len(vs.coord_grant(self.b)), 3)

    def test_parallel_drops_ungranted(self):
        os.environ["PARALLEL_DEPLOY"] = "true"; self.grant = ["a", "c"]
        self.assertEqual([x["id"] for x in vs.coord_grant(self.b)], ["a", "c"])
        self.assertEqual(self.log[0][0], "unclaim")   # nhả lô chọn trước rồi mới nhận lại

    def test_parallel_d1_down_stops(self):
        os.environ["PARALLEL_DEPLOY"] = "true"; self.boom = True
        with self.assertRaises(SystemExit):
            vs.coord_grant(self.b)

    def test_write_batch_all_taken_is_noop(self):
        os.environ["PARALLEL_DEPLOY"] = "true"; self.grant = []
        vs.set_env = lambda **kv: os.environ.update({k: str(v) for k, v in kv.items()})
        vs.write_batch(1, "a", self.b, 0, 0, 0)
        self.assertEqual(os.environ["NOOP"], "true")
        self.assertFalse(Path("work/batch.json").exists())

    def test_finish_done_and_unclaim(self):
        Path("work/batch.json").write_text(json.dumps({"site": 3, "items": self.b}))
        vs.coord_finish("success")
        done = [c for c in self.log if c[0] == "done"][0][1]
        self.assertEqual((done["site"], len(done["items"])), (3, 3))
        self.log.clear()
        vs.coord_finish("failure")
        self.assertEqual([c[0] for c in self.log], ["unclaim"])   # lỗi: trả phim về hàng chờ
        self.log.clear(); os.environ["PARALLEL_DEPLOY"] = "true"
        vs.coord_finish("failure")
        self.assertEqual([c[0] for c in self.log], ["unclaim", "unlock"])

    def test_leftover_only_with_progress(self):
        os.environ["BATCH_ID"] = "9"
        vs.coord_leftover()
        self.assertEqual(self.log, [])   # không có leftover.json
        Path("work/leftover.json").write_text('["v2"]')
        Path("work/batch.json").write_text(json.dumps({"site": 1, "items": self.b}))
        vs.coord_leftover()
        self.assertEqual(self.log[-1], ("leftover", {"batch_id": "9", "progress": True}))

    def test_lock_waits_then_rechecks(self):
        os.environ["PARALLEL_DEPLOY"] = "true"; os.environ["ACTION"] = "add"
        Path("work/batch.json").write_text(json.dumps({"site": 2, "items": self.b}))
        self.locked = [False, False, True]   # hai lần bị giữ, lần ba được
        runs = []
        vs.claim = lambda v, r: runs.append(1)   # chọn lại dưới khóa; site vẫn là 2
        vs.set_env = lambda **kv: os.environ.update({k: str(v) for k, v in kv.items()})
        vs.coord_lock("a", "1-1")
        self.assertEqual([c[0] for c in self.log].count("lock"), 3)
        self.assertEqual(runs, [1]); self.assertEqual(os.environ["COORD_SITE"], "2")

    def test_lock_changes_site_after_recheck(self):
        os.environ["PARALLEL_DEPLOY"] = "true"; os.environ["ACTION"] = "add"
        Path("work/batch.json").write_text(json.dumps({"site": 1, "items": self.b}))
        def reclaim(v, r):   # site 1 đã đầy trong lúc chờ: chọn lại ra site 2
            Path("work/batch.json").write_text(json.dumps({"site": 2, "items": self.b}))
        vs.claim = reclaim
        vs.set_env = lambda **kv: os.environ.update({k: str(v) for k, v in kv.items()})
        vs.coord_lock("a", "1-1")
        ops = [(c[0], c[1].get("site")) for c in self.log if c[0] in ("lock", "unlock")]
        self.assertIn(("unlock", 1), ops); self.assertEqual(ops[-1], ("lock", 2))

if __name__ == "__main__":
    unittest.main(verbosity=2)
