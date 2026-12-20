#!/usr/bin/env python3
"""Thử chunkenc.py flash-split cả chuỗi: plan -> flash-split -> work -> fetch-merge -> merge, trên clip tổng hợp (ffmpeg lavfi) và `gh` giả
(thư mục cục bộ). Kiểm: đoạn + side.mkv lên kho đủ, ids.json đẩy sau cùng, GITHUB_OUTPUT có films/chunks, HLS ghép ra đúng thời lượng,
tiếng/phụ đề đủ và đúng ngôn ngữ, và VERIFY_SAMPLE giữ đầu/cuối mỗi luồng. Cần ffmpeg + ffprobe (có libx264, aac, ac3)."""
import json, os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import verify  # noqa: E402

GH = r'''#!/usr/bin/env python3
import json, os, shutil, sys
from pathlib import Path
R = Path(os.environ["FAKE_GH"]); a = sys.argv[1:]; cmd, rest = a[1], a[2:]
td = lambda t: R / t
if cmd == "view":
    if not td(rest[0]).is_dir(): sys.exit(1)
    if "--json" in rest: print(json.dumps({"assets": [{"name": f.name, "size": f.stat().st_size} for f in sorted(td(rest[0]).iterdir())]}))
elif cmd == "create": td(rest[0]).mkdir(parents=True, exist_ok=True)
elif cmd == "upload":
    for f in [x for x in rest[1:] if not x.startswith("--")]: shutil.copyfile(f, td(rest[0]) / Path(f).name)
elif cmd == "download":
    dest = Path(rest[rest.index("-D") + 1]); dest.mkdir(parents=True, exist_ok=True)
    for i, x in enumerate(rest):
        if x == "-p":
            s = td(rest[0]) / rest[i + 1]
            if not s.is_file(): sys.exit(1)
            shutil.copyfile(s, dest / rest[i + 1])
elif cmd == "delete-asset": (td(rest[0]) / rest[1]).unlink(missing_ok=True)
else: sys.exit(2)
'''


def have(tool):
    return shutil.which(tool) is not None


@unittest.skipUnless(have("ffmpeg") and have("ffprobe"), "cần ffmpeg")
class Flash(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.bin = cls.tmp / "bin"; cls.bin.mkdir()
        (cls.bin / "gh").write_text(GH); (cls.bin / "gh").chmod(0o755)
        cls.store = cls.tmp / "store"; cls.store.mkdir()
        (cls.tmp / "vi.srt").write_text("1\n00:00:01,000 --> 00:00:03,000\nXin chao\n")
        (cls.tmp / "en.srt").write_text("1\n00:00:01,000 --> 00:00:03,000\nHello\n")
        cls.src = cls.tmp / "input.mkv"
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                        "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=25", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000",
                        "-f", "lavfi", "-i", "sine=frequency=880:sample_rate=48000", "-i", str(cls.tmp / "vi.srt"), "-i", str(cls.tmp / "en.srt"),
                        "-t", "70", "-map", "0:v", "-map", "1:a", "-map", "2:a", "-map", "3", "-map", "4",
                        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-g", "50", "-keyint_min", "50", "-sc_threshold", "0",
                        "-c:a:0", "ac3", "-ac:a:0", "6", "-c:a:1", "aac", "-ac:a:1", "2", "-c:s", "srt",
                        "-metadata:s:a:0", "language=jpn", "-metadata:s:a:1", "language=eng",
                        "-metadata:s:s:0", "language=vie", "-metadata:s:s:1", "language=eng", str(cls.src)], check=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def run_cc(self, work, *args, **kw):
        env = dict(os.environ, PATH=f"{self.bin}:{os.environ['PATH']}", FAKE_GH=str(self.store), GH_REPO="x/y", WORK=str(work), **kw)
        r = subprocess.run([sys.executable, str(HERE / "chunkenc.py"), *args], env=env, text=True, capture_output=True)
        self.assertEqual(r.returncode, 0, f"{args} lỗi:\n{r.stdout[-1500:]}\n{r.stderr[-1500:]}")
        return r

    def test_chain(self):
        a, out = self.tmp / "a", self.tmp / "gout.txt"
        a.mkdir(); (a / "estimate.json").write_text(json.dumps({"new": 1, "new_files": 2, "fast": True}))
        self.run_cc(a, "plan", str(self.src), "--chunk-min", "0.4", "--min-total-min", "0.5", "--slots", "20")
        n = json.loads((a / "chunks" / "plan.json").read_text())["n"]
        self.assertGreaterEqual(n, 2)
        r = self.run_cc(a, "flash-split", str(self.src), "film1", "9-1", GITHUB_OUTPUT=str(out))
        self.assertIn("ĐO flash-split", r.stdout)
        names = sorted(p.name for p in (self.store / "enc-work").iterdir())
        for i in range(n):
            self.assertIn(f"film1.9-1.c{i:03d}.mp4", names)
        for x in ("side.mkv", "plan.json", "estimate.json", "ids.json"):
            self.assertIn(f"film1.9-1.{x}", names)
        self.assertEqual(list((a / "chunks").glob("c*.mp4")), [])   # đoạn đã xóa khỏi đĩa sau khi đẩy
        o = dict(l.split("=", 1) for l in out.read_text().splitlines())
        self.assertEqual(o["staged"], "true")
        self.assertEqual(len(json.loads(o["chunks"])), n)
        self.assertEqual(json.loads(o["films"])[0]["vid"], "film1")
        # side.mkv: 2 tiếng AAC (một đổi từ AC3, một copy) rồi 2 phụ đề, đúng ngôn ngữ và thứ tự
        side = self.tmp / "side.mkv"
        shutil.copyfile(self.store / "enc-work" / "film1.9-1.side.mkv", side)
        pr = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,channels:stream_tags=language",
                                        "-of", "json", str(side)], capture_output=True, text=True).stdout)["streams"]
        self.assertEqual([(s["codec_name"], s["tags"]["language"]) for s in pr],
                         [("aac", "jpn"), ("aac", "eng"), ("subrip", "vie"), ("subrip", "eng")])
        self.assertEqual(pr[0]["channels"], 2)
        # mã hóa từng đoạn, ghép, dựng HLS
        for i in range(n):
            self.run_cc(self.tmp / f"k{i}", "work", "film1", "9-1", str(i), "--cap-mbps", "5")
        m = self.tmp / "m"; m.mkdir()
        self.run_cc(m, "fetch-merge", "film1", "9-1")
        self.run_cc(m, "merge")
        meta = json.loads((m / "meta.json").read_text())
        self.assertAlmostEqual(meta["duration"], 70.0, delta=0.5)
        self.assertEqual(len(meta["audio"]), 2)
        v = subprocess.run([sys.executable, str(HERE / "verify.py"), "--dir", str(m / "hls")], capture_output=True, text=True)
        self.assertEqual(v.returncode, 0, v.stdout[-800:])

    def test_old_split_still_works(self):
        b = self.tmp / "b"; b.mkdir()
        self.run_cc(b, "plan", str(self.src), "--chunk-min", "0.4", "--min-total-min", "0.5")
        self.run_cc(b, "split", str(self.src))
        self.assertTrue((b / "side.mkv").exists())
        self.assertTrue(json.loads((b / "chunks" / "plan.json").read_text())["has_side"])

    def test_sample(self):
        urls = [f"https://x/v/video/s{i}.m4s" for i in range(3000)] + [f"https://x/v/audio/ja/s{i}.m4s" for i in range(3000)] + ["https://x/v/subtitles/vi/s.vtt"]
        s = verify.pick_sample(urls, 0.15)
        self.assertLess(len(s), len(urls) // 4)
        for u in (urls[0], urls[2999], urls[3000], urls[5999], urls[-1]):   # đầu/cuối mỗi luồng + vtt luôn có
            self.assertIn(u, s)
        self.assertEqual(verify.pick_sample(urls[:150], 0.15), urls[:150])   # ít mảnh thì kiểm hết
        self.assertEqual(verify.pick_sample(urls, 0), urls)                 # mặc định tắt


if __name__ == "__main__":
    unittest.main(verbosity=2)
