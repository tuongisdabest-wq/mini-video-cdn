#!/usr/bin/env python3
"""Thử cắt HLS song song (slicecut.py) trên phim mẫu thật. Chạy: python3 scripts/test_slicecut.py (cần ffmpeg, libx264).

Mỗi trường hợp: cắt một job bằng fastcut.py (chuẩn), cắt lát bằng slicecut.py (split -> cut từng lát -> merge), rồi so:
  - mọi gói hình và gói tiếng đọc lại qua master.m3u8 có cùng số lượng và cùng mốc pts (lệch dưới 2ms)
  - mốc tfdt liền mạch từng mảnh (tfdt mảnh sau = tfdt mảnh trước + độ dài mảnh)
  - verify.py --dir đạt, mọi mảnh dưới giới hạn, mfhd tăng liên tục"""
import json, os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import hls, slicecut  # noqa: E402


def ff(*args):
    subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-nostdin", *args], check=True)


def run(script, *args, env=None, cwd=None):
    e = {**os.environ, **(env or {})}
    r = subprocess.run([sys.executable, str(HERE / script), *map(str, args)], env=e, cwd=cwd, capture_output=True, text=True)
    if r.returncode:
        raise AssertionError(f"{script} {args} thoát {r.returncode}\n{r.stdout[-1500:]}\n{r.stderr[-1500:]}")
    return r.stdout


def packets(master):
    """{stream: [pts...]} đọc qua HLS (ffmpeg dùng tfdt để dựng mốc)."""
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "packet=codec_type,pts_time", "-of", "csv=p=0", str(master)],
                       capture_output=True, text=True, check=True)
    out = {}
    for row in r.stdout.splitlines():
        kind, _, t = row.partition(",")
        try:
            out.setdefault(kind, []).append(float(t))
        except ValueError:
            pass
    return {k: sorted(v) for k, v in out.items()}


def tfdt_chain(d):
    """Với mỗi (thư mục, track): lệch lớn nhất giữa tfdt mảnh sau và (tfdt mảnh trước + độ dài mảnh trước theo EXTINF), giây."""
    worst = 0.0
    for idx in Path(d).rglob("index.m3u8"):
        if "subtitles" in str(idx):
            continue
        init, segs = hls.read_playlist(idx.parent)
        ts = slicecut.init_tracks(idx.parent / init)
        firsts = [slicecut.first_tfdts(idx.parent / s[0]) for s in segs]
        for k in range(len(segs) - 1):
            for tid, (kind, scale) in ts.items():
                if kind != "vide":
                    continue   # tiếng: độ dài mảnh theo EXTINF của hình, chỉ so hình
                gap = (firsts[k + 1][tid] - firsts[k][tid]) / scale - segs[k][1]
                worst = max(worst, abs(gap))
    return worst


def mfhd_seqs(d):
    out = []
    for p in sorted(Path(d).glob("segment_*.m4s")):
        b = p.read_bytes()
        for t, s, e in slicecut.boxes(b):
            if t == "moof":
                for t2, s2, _ in slicecut.boxes(b, s, e):
                    if t2 == "mfhd":
                        out.append(int.from_bytes(b[s2 + 4:s2 + 8], "big"))
    return out


class Slice(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        r = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True)
        if not (shutil.which("ffmpeg") and "libx264" in r.stdout):
            raise unittest.SkipTest("thiếu ffmpeg/libx264")
        cls.tmp = Path(tempfile.mkdtemp(prefix="slice-"))
        (cls.tmp / "s.srt").write_text("1\n00:00:01,000 --> 00:00:03,000\nXin chao\n\n2\n00:01:30,000 --> 00:01:33,000\nGiua phim\n")
        base = ["-f", "lavfi", "-i", "testsrc2=size=640x360:rate=24000/1001:duration=170"]
        sine = lambda f: ["-f", "lavfi", "-i", f"sine=frequency={f}:sample_rate=48000:duration=170"]
        v = ["-c:v", "libx264", "-preset", "ultrafast", "-bf", "3", "-g", "96", "-keyint_min", "96", "-sc_threshold", "0", "-b:v", "900k"]
        # 1) mkv, một tiếng AAC (tiếng gộp vào mảnh hình)
        ff(*base, *sine(440), "-map", "0:v", "-map", "1:a", *v, "-c:a", "aac", "-b:a", "128k", str(cls.tmp / "one.mkv"))
        # 2) mp4, hai tiếng (AAC copy + AC3 phải đổi sang AAC), tiếng tách riêng
        ff(*base, *sine(440), *sine(880), "-map", "0:v", "-map", "1:a", "-map", "2:a", *v, "-c:a:0", "aac", "-c:a:1", "ac3",
           "-metadata:s:a:0", "language=eng", "-metadata:s:a:1", "language=vie", str(cls.tmp / "two.mp4"))
        # 3) mkv, hai tiếng + phụ đề chữ
        ff(*base, *sine(440), *sine(880), "-i", str(cls.tmp / "s.srt"), "-map", "0:v", "-map", "1:a", "-map", "2:a", "-map", "3:s",
           *v, "-c:a", "aac", "-c:s", "srt", "-metadata:s:a:0", "language=eng", "-metadata:s:a:1", "language=vie",
           "-metadata:s:s:0", "language=vie", str(cls.tmp / "subs.mkv"))
        # 4) mkv không tiếng
        ff(*base, "-map", "0:v", *v, str(cls.tmp / "mute.mkv"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def check(self, name, expect_slices=2, subs=False):
        src = self.tmp / name
        ref = self.tmp / f"ref-{name}" / "hls"
        run("fastcut.py", src, ref, "--max-height", "1080")
        w = self.tmp / f"w-{name}"
        w.mkdir()
        env = {"WORK": str(w / "work"), "GITHUB_OUTPUT": str(w / "out.txt")}
        run("slicecut.py", "split", src, "--slice-mb", "0.6", "--min-slice-sec", "20", env=env, cwd=w)
        self.assertIn("staged=true", (w / "out.txt").read_text())
        plan = json.loads((w / "work/slices/plan.json").read_text())
        self.assertGreaterEqual(plan["n"], expect_slices)
        for i in range(plan["n"]):
            run("slicecut.py", "cut", i, env=env, cwd=w)
        (w / "work/sparts").mkdir()
        for t in (w / "work/sout").glob("h*.tar"):
            t.rename(w / "work/sparts" / t.name)
        run("slicecut.py", "merge", env=env, cwd=w)
        got = w / "work/hls"
        self.assertTrue((w / "work/meta.json").exists())
        meta = json.loads((w / "work/meta.json").read_text())
        self.assertEqual(meta["mode"], "slice")
        # mọi gói đọc lại qua HLS phải khớp bản cắt một job
        a, b = packets(ref / "master.m3u8"), packets(got / "master.m3u8")
        self.assertEqual(sorted(a), sorted(b))
        for kind in a:
            self.assertEqual(len(a[kind]), len(b[kind]), f"{kind}: số gói lệch")
            worst = max(abs(x - y) for x, y in zip(a[kind], b[kind]))
            self.assertLess(worst, 0.002, f"{kind}: pts lệch {worst * 1000:.2f}ms so với cắt một job")
        self.assertLess(tfdt_chain(got), 0.002)
        for d in got.rglob("index.m3u8"):
            if "subtitles" not in str(d):
                seqs = mfhd_seqs(d.parent)
                self.assertEqual(seqs, list(range(1, len(seqs) + 1)), f"mfhd của {d.parent.name} không liên tục")
        self.assertTrue(all(p.stat().st_size <= hls.LIMIT for p in got.rglob("*.m4s")))
        if subs:
            self.assertTrue(list(got.glob("subtitles/*/subtitles.vtt")))
        run("verify.py", "--dir", got)
        a_pl = (ref / "master.m3u8").read_text().count("EXT-X-MEDIA")
        self.assertEqual(a_pl, (got / "master.m3u8").read_text().count("EXT-X-MEDIA"))

    def test_one_audio_muxed(self):
        self.check("one.mkv")

    def test_two_audio_mp4_with_ac3(self):
        self.check("two.mp4")

    def test_two_audio_with_subs(self):
        self.check("subs.mkv", subs=True)

    def test_no_audio(self):
        self.check("mute.mkv")

    def test_short_film_not_sliced(self):
        w = self.tmp / "w-short"
        w.mkdir()
        env = {"WORK": str(w / "work"), "GITHUB_OUTPUT": str(w / "out.txt")}
        run("slicecut.py", "split", self.tmp / "one.mkv", "--slice-mb", "500", env=env, cwd=w)
        self.assertIn("staged=false", (w / "out.txt").read_text())

    def test_not_copyable_falls_back(self):
        w = self.tmp / "w-hi"
        w.mkdir()
        ff("-f", "lavfi", "-i", "testsrc2=size=320x240:rate=25:duration=3", "-pix_fmt", "yuv444p", "-c:v", "libx264", str(w / "x.mkv"))
        env = {"WORK": str(w / "work"), "GITHUB_OUTPUT": str(w / "out.txt")}
        run("slicecut.py", "split", w / "x.mkv", "--slice-mb", "0.001", env=env, cwd=w)
        self.assertIn("staged=false", (w / "out.txt").read_text())


if __name__ == "__main__":
    unittest.main()
