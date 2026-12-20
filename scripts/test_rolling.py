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
ORIG = {k: getattr(vs, k) for k in ("claim", "movable_batch", "set_env", "gh", "stores", "stage_assets", "state")}   # test ghi đè rồi trả lại

def restore():
    for k, v in ORIG.items():
        setattr(vs, k, v)

def entry(i, size=10):
    return {"id": i, "ver": "1-1", "size": size, "parts": [f"{i}.tar"], "side": []}

class Roll(unittest.TestCase):
    def tearDown(self):
        restore()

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
        restore()
        for k in ("PARALLEL_DEPLOY", "NOOP", "COORD_SITE", "BATCH_ID", "DASH_PASSWORD", "ACTION", "AVOID_SITES"):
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
        vs.movable_batch = lambda: False   # phim đã nằm ở site 2: buộc chờ khóa
        vs.claim = lambda v, r: runs.append(1)   # chọn lại dưới khóa; site vẫn là 2
        vs.set_env = lambda **kv: os.environ.update({k: str(v) for k, v in kv.items()})
        vs.coord_lock("a", "1-1")
        self.assertEqual([c[0] for c in self.log].count("lock"), 3)
        self.assertEqual(runs, [1]); self.assertEqual(os.environ["COORD_SITE"], "2")

    def test_lock_changes_site_after_recheck(self):
        os.environ["PARALLEL_DEPLOY"] = "true"; os.environ["ACTION"] = "add"
        Path("work/batch.json").write_text(json.dumps({"site": 1, "items": self.b}))
        vs.movable_batch = lambda: False
        def reclaim(v, r):   # site 1 đã đầy trong lúc chờ: chọn lại ra site 2
            Path("work/batch.json").write_text(json.dumps({"site": 2, "items": self.b}))
        vs.claim = reclaim
        vs.set_env = lambda **kv: os.environ.update({k: str(v) for k, v in kv.items()})
        vs.coord_lock("a", "1-1")
        ops = [(c[0], c[1].get("site")) for c in self.log if c[0] in ("lock", "unlock")]
        self.assertIn(("unlock", 1), ops); self.assertEqual(ops[-1], ("lock", 2))

    def test_new_film_moves_when_site_busy(self):
        """Phim mới, site đã chọn đang bị lần deploy khác khóa: không chờ, né sang site rảnh."""
        os.environ["PARALLEL_DEPLOY"] = "true"; os.environ["ACTION"] = "add"; os.environ.pop("AVOID_SITES", None)
        Path("work/batch.json").write_text(json.dumps({"site": 1, "items": self.b}))
        self.locked = [False, True]   # site 1 bận, site 2 được
        vs.movable_batch = lambda: True
        vs.set_env = lambda **kv: os.environ.update({k: str(v) for k, v in kv.items()})
        seen = []
        def reclaim(v, r):
            seen.append(os.environ.get("AVOID_SITES"))
            Path("work/batch.json").write_text(json.dumps({"site": 2, "items": self.b}))
        vs.claim = reclaim
        vs.coord_lock("a", "1-1")
        self.assertEqual(seen[0], "1")   # claim lần đầu chạy sau khi đã ghi site bận
        self.assertEqual(os.environ["COORD_SITE"], "2")
        self.assertEqual([c[1].get("site") for c in self.log if c[0] == "lock"], [1, 2])
        self.assertNotIn("unlock", [c[0] for c in self.log])   # chưa giữ khóa site 1 nên không phải nhả

    def test_new_film_move_gives_up_after_8_rounds(self):
        os.environ["PARALLEL_DEPLOY"] = "true"; os.environ["ACTION"] = "add"; os.environ.pop("AVOID_SITES", None)
        Path("work/batch.json").write_text(json.dumps({"site": 1, "items": self.b}))
        self.locked = [False] * 20
        vs.movable_batch = lambda: True
        vs.set_env = lambda **kv: os.environ.update({k: str(v) for k, v in kv.items()})
        vs.claim = lambda v, r: None   # luôn ra site 1
        with self.assertRaises(SystemExit):
            vs.coord_lock("a", "1-1")
        self.assertEqual([c[0] for c in self.log].count("lock"), 8)

class Choose(unittest.TestCase):
    """choose(): phim mới né site đang bị khóa; phim đã có site thì ở nguyên."""
    def setUp(self):
        self._busy, self._state = vs.coord.busy_sites, vs.state
        os.environ.pop("DISABLED_SITES", None); os.environ.pop("AVOID_SITES", None); os.environ.pop("SPREAD_DEPLOY", None)
        vs.state = lambda n, have: {}
        self.all = {1: {"old.1-1.1of1.tar": 10}, 2: {"other.1-1.1of1.tar": 10}}

    def tearDown(self):
        vs.coord.busy_sites, vs.state = self._busy, self._state
        for k in ("AVOID_SITES", "SPREAD_DEPLOY"):
            os.environ.pop(k, None)

    def test_skips_busy_site(self):
        vs.coord.busy_sites = lambda: {1}
        self.assertEqual(vs.choose(self.all, "new", 5, 1, 100), 2)

    def test_all_busy_opens_site_above_busy(self):
        vs.coord.busy_sites = lambda: {1, 2, 3}   # site 3 chưa có kho: lần deploy khác sắp tạo
        self.assertEqual(vs.choose(self.all, "new", 5, 1, 100), 4)

    def test_existing_film_stays_even_if_busy(self):
        vs.coord.busy_sites = lambda: {1}
        self.assertEqual(vs.choose(self.all, "old", 5, 1, 100), 1)

    def test_spread_off_restores_old_behaviour(self):
        vs.coord.busy_sites = lambda: {1}; os.environ["SPREAD_DEPLOY"] = "false"
        self.assertEqual(vs.choose(self.all, "new", 5, 1, 100), 1)
        os.environ.pop("SPREAD_DEPLOY")

    def test_env_avoid_sites(self):
        vs.coord.busy_sites = lambda: set(); os.environ["AVOID_SITES"] = "1"
        self.assertEqual(vs.choose(self.all, "new", 5, 1, 100), 2)
        os.environ.pop("AVOID_SITES")

class V3(unittest.TestCase):
    """Phần tối ưu v3: lọc phim lỗi trước khi tải estimate, stage_up song song, catalog song song, nhả khóa sớm."""
    def setUp(self):
        self.d = tempfile.mkdtemp(); os.chdir(self.d); Path("work").mkdir()
        for k in ("PARALLEL_DEPLOY", "DASH_PASSWORD", "NOOP", "BATCH_ID", "AVOID_SITES", "COORD_SITE"):
            os.environ.pop(k, None)
        os.environ.pop("GITHUB_ENV", None)
        self.saved = {k: getattr(vs, k) for k in ("gh", "stores", "stage_assets", "state", "subdomain", "set_env", "label",
                                                   "registry_done", "stage_clean")}
        self.saved_report, self.saved_soft = vs.registry.report, vs.coord.soft
        vs.set_env = lambda **kv: os.environ.update({k: str(v) for k, v in kv.items()})

    def tearDown(self):
        for k, v in self.saved.items():
            setattr(vs, k, v)
        restore()
        vs.registry.report, vs.coord.soft = self.saved_report, self.saved_soft
        for k in ("ACTION", "VIDEO_ID", "BATCH_ID", "FILE_INDEX"):
            os.environ.pop(k, None)

    def test_claim_does_not_download_estimate_of_twice_failed_film(self):
        os.environ.update(ACTION="add", MAX_SITE_MB="100")
        have = {"good.1-1.1of1.tar": 10, "good.1-1.estimate.json": 1,
                "bad.1-1.1of1.tar": 10, "bad.1-1.estimate.json": 1, "bad.1-1.fail2.json": 1}
        vs.stores = lambda: {}
        vs.stage_assets = lambda: have
        asked = []
        def gh(*a):
            names = [a[i + 1] for i, x in enumerate(a) if x == "-p"]
            asked.extend(names)
            Path("work/stage").mkdir(parents=True, exist_ok=True)
            for n in names:
                Path("work/stage", n).write_text(json.dumps({"new": 5, "new_files": 2}))
            return ""
        vs.gh = gh
        vs.claim("good", "1-1")
        self.assertEqual(asked, ["good.1-1.estimate.json"])
        self.assertEqual(json.loads(Path("work/batch.json").read_text())["leader"], "good")

    def test_claim_keeps_failed_film_when_it_is_the_leader(self):
        os.environ.update(ACTION="add", MAX_SITE_MB="100")
        have = {"bad.1-1.1of1.tar": 10, "bad.1-1.estimate.json": 1, "bad.1-1.fail2.json": 1}
        vs.stores = lambda: {}
        vs.stage_assets = lambda: have
        def gh(*a):
            Path("work/stage").mkdir(parents=True, exist_ok=True)
            for i, x in enumerate(a):
                if x == "-p":
                    Path("work/stage", a[i + 1]).write_text(json.dumps({"new": 5, "new_files": 2}))
            return ""
        vs.gh = gh
        vs.claim("bad", "1-1")   # người dùng chạy lại đúng phim này: vẫn phải đăng được
        self.assertEqual(json.loads(Path("work/batch.json").read_text())["leader"], "bad")

    def test_stage_up_estimate_is_uploaded_last(self):
        os.environ.update(ACTION="add", VIDEO_ID="x", TITLE="Phim X")
        Path("work/store").mkdir(); Path("work/store/x.1-1.1of2.tar").write_text("a"); Path("work/store/x.1-1.2of2.tar").write_text("b")
        Path("work/estimate.json").write_text(json.dumps({"new": 5, "new_files": 2}))
        Path("work/thumb.jpg").write_text("t")
        ups = []
        vs.gh = lambda *a: (ups.append(Path(a[2]).name) if a[0] == "upload" else None) or ""
        vs.registry.report = lambda *a, **k: None
        vs.coord.soft = lambda *a, **k: None
        vs.stage_up("x", "1-1")
        self.assertEqual(ups[-1], "x.1-1.estimate.json")
        self.assertEqual(sorted(ups[:-1]), ["x.1-1.1of2.tar", "x.1-1.2of2.tar", "x.1-1.label.json", "x.1-1.thumb.jpg"])

    def test_stage_up_failed_upload_does_not_publish_estimate(self):
        os.environ.update(ACTION="add", VIDEO_ID="x")
        Path("work/store").mkdir(); Path("work/store/x.1-1.1of1.tar").write_text("a")
        Path("work/estimate.json").write_text(json.dumps({"new": 5, "new_files": 2}))
        ups = []
        def gh(*a):
            if a[0] == "upload" and a[2].endswith(".tar"):
                raise OSError("mạng đứt")
            ups.append(Path(a[2]).name) if a[0] == "upload" else None
            return ""
        vs.gh = gh
        vs.registry.report = lambda *a, **k: None
        vs.coord.soft = lambda *a, **k: None
        with self.assertRaises(OSError):
            vs.stage_up("x", "1-1")
        self.assertNotIn("x.1-1.estimate.json", ups)   # không có estimate.json = gói chưa đủ, deploy không nhận

    def test_catalog_parallel_keeps_site_order(self):
        os.environ["PROJECT"] = "p"
        vs.stores = lambda: {3: {"c": 1}, 1: {"a": 1}, 2: {"b": 1}}
        vs.state = lambda n, have: {f"v{n}": {"duration": 9, "renditions": ["360p"], "files": 1, "version": "1-1"}}
        vs.subdomain = lambda proj: f"{proj}.pages.dev"
        self.assertEqual(list(vs.catalog()), ["v1", "v2", "v3"])
        self.assertTrue(vs.catalog()["v2"]["master"].startswith("https://p-s2.pages.dev/videos/v2/"))

    def test_finish_parallel_runs_everything_and_reports_errors(self):
        os.environ.update(ACTION="add", BATCH_ID="5", VIDEO_ID="x", GITHUB_RUN_ID="7", GITHUB_RUN_ATTEMPT="1")
        ran = []
        vs.label = lambda: ran.append("label")
        def boom():
            ran.append("registry"); raise SystemExit("sổ lỗi")
        vs.registry_done = boom
        vs.stage_clean = lambda v, r: ran.append(f"clean {v} {r}")
        with self.assertRaises(SystemExit):
            vs.finish_parallel()
        self.assertEqual(sorted(ran), ["clean x 7-1", "label", "registry"])   # một việc lỗi không làm bỏ việc khác

    def test_pack_keeps_hls_when_asked(self):
        for keep, expect in (("true", True), ("", False)):
            work = Path(tempfile.mkdtemp())
            (work / "hls").mkdir(); (work / "hls/a.ts").write_text("x"); (work / "meta.json").write_text("{}")
            os.environ["GITHUB_ACTIONS"] = "true"; os.environ["KEEP_HLS"] = keep
            vs.pack("v", "1-1", str(work), str(work / "store/v.tar"))
            self.assertEqual((work / "hls").exists(), expect)
        os.environ.pop("GITHUB_ACTIONS"); os.environ.pop("KEEP_HLS")

if __name__ == "__main__":
    unittest.main(verbosity=2)
