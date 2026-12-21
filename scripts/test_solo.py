#!/usr/bin/env python3
"""So fastcut đường cũ (SOLO_AUDIO=off) với đường tiếng song song trên clip tổng hợp: cùng gói (pts, độ dài), cùng playlist/meta.
Clip có 1 tiếng AAC stereo (copy), 1 AC3 5.1 và 1 EAC3 vào trễ 0,5s, 1 phụ đề. Cần ffmpeg + ffprobe."""
import json, os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "cần ffmpeg")
class Solo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        (cls.tmp / "vi.srt").write_text("1\n00:00:01,000 --> 00:00:03,000\nXin chao\n")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def make(self, name, rate=48000):
        src = self.tmp / name
        sine = lambda f: ["-f", "lavfi", "-i", f"sine=frequency={f}:sample_rate={rate}:duration=40"]
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                        "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=24000/1001:duration=40", *sine(300), *sine(500),
                        "-itsoffset", "0.5", *sine(700), "-i", str(self.tmp / "vi.srt"),
                        "-map", "0:v", "-map", "1:a", "-map", "2:a", "-map", "3:a", "-map", "4",
                        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-g", "48", "-sc_threshold", "0",
                        "-c:a:0", "aac", "-ac:a:0", "2", "-c:a:1", "ac3", "-ac:a:1", "6", "-c:a:2", "eac3", "-ac:a:2", "6",
                        "-c:s", "srt", "-metadata:s:a:0", "language=eng", "-metadata:s:a:1", "language=jpn",
                        "-metadata:s:a:2", "language=eng", "-metadata:s:s:0", "language=vie", "-f", "matroska", str(src)], check=True)
        return src

    def cut(self, src, work, solo):
        r = subprocess.run([sys.executable, str(HERE / "fastcut.py"), str(src), str(work / "hls")],
                           env=dict(os.environ, SOLO_AUDIO=solo), capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])
        return r.stdout

    def packets(self, playlist):
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "packet=pts,duration,size", "-of", "csv=p=0", str(playlist)],
                           capture_output=True, text=True, check=True)
        return r.stdout.split()

    def test_same_as_old(self):
        src = self.make("input.mp4")
        old, new = self.tmp / "old", self.tmp / "new"
        self.cut(src, old, "off")
        log = self.cut(src, new, "")
        self.assertIn("ĐO solo: 2 tiếng song song", log)
        self.assertNotIn("::warning title=Ghép", log)
        a = sorted(p.relative_to(old / "hls") for p in (old / "hls").rglob("*") if p.is_file())
        b = sorted(p.relative_to(new / "hls") for p in (new / "hls").rglob("*") if p.is_file())
        self.assertEqual(a, b)
        for p in a:
            if p.suffix in (".m3u8", ".vtt"):
                self.assertEqual((old / "hls" / p).read_text(), (new / "hls" / p).read_text(), str(p))
                if p.name == "index.m3u8" and p.parts[0] != "subtitles":
                    self.assertEqual(self.packets(old / "hls" / p), self.packets(new / "hls" / p), str(p))
        m0, m1 = (json.loads((w / "meta.json").read_text()) for w in (old, new))
        m0.pop("bytes"), m1.pop("bytes")
        self.assertEqual(m0, m1)
        self.assertEqual(list(new.glob("solo-a*")), [])
        v = subprocess.run([sys.executable, str(HERE / "verify.py"), "--dir", str(new / "hls")], capture_output=True, text=True)
        self.assertEqual(v.returncode, 0, v.stdout[-800:])

    def test_fallback_when_parallel_encode_fails(self):
        src = self.make("fb.mp4")
        b = self.tmp / "bin"; b.mkdir(exist_ok=True)
        real = shutil.which("ffmpeg")
        (b / "ffmpeg").write_text(f'#!/bin/sh\ncase "$*" in *-movie_timescale*) exit 1;; esac\nexec {real} "$@"\n')
        (b / "ffmpeg").chmod(0o755)
        work = self.tmp / "fb"
        r = subprocess.run([sys.executable, str(HERE / "fastcut.py"), str(src), str(work / "hls")],
                           env=dict(os.environ, PATH=f"{b}:{os.environ['PATH']}", SOLO_AUDIO=""), capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout[-1500:] + r.stderr[-1500:])
        self.assertIn("::warning title=Tiếng song song lỗi", r.stdout)
        self.assertTrue((work / "hls" / "master.m3u8").exists())

    def pcm(self, playlist):
        import array
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(playlist), "-ac", "1", "-f", "f32le", "-"], capture_output=True, check=True).stdout
        return array.array("f", raw)

    def test_split_matches_track_mode(self):
        self.split_vs_old("sp.mp4", 48000)

    def test_split_44100_source(self):
        self.split_vs_old("sp441.mp4", 44100)

    def split_vs_old(self, name, rate):
        src = self.make(name, rate)
        old, new = self.tmp / (name + "-old"), self.tmp / (name + "-new")
        self.cut(src, old, "off")
        r = subprocess.run([sys.executable, str(HERE / "fastcut.py"), str(src), str(new / "hls")],
                           env=dict(os.environ, SOLO_AUDIO="split", SPLIT_MIN_MIN="0.1"), capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout[-1500:])
        self.assertIn("NGHE THỬ", r.stdout)
        self.assertNotIn("::warning title=Chia", r.stdout)
        self.assertNotIn("::warning title=Ghép", r.stdout)
        for d in ("audio/ja", "audio/en-2"):
            a, b = (self.packets(w / "hls" / d / "index.m3u8") for w in (old, new))
            ts = lambda rows: [int(x.split(",")[0]) for x in rows]
            self.assertEqual(len(a), len(b), d)   # cùng số khung
            if rate == 48000:
                self.assertEqual(ts(a), ts(b), d)   # cùng mốc từng khung
            else:   # nguồn 44,1k: đường cũ lệch +8 mẫu (0,17 ms) so với bội của 1024 do bộ lấy mẫu lại; đường chia tròn khung
                self.assertLessEqual(max(abs(u - v) for u, v in zip(ts(a), ts(b))), 16, d)
            x, y = (self.pcm(w / "hls" / d / "index.m3u8") for w in (old, new))
            n = min(len(x), len(y))
            self.assertLess(abs(len(x) - len(y)), 2048)
            for i in range(0, n - 4800, 4800):   # mỗi 0,1s: sai khác nhỏ so với bản không chia (không lệch, không click)
                err = sum((x[k] - y[k]) ** 2 for k in range(i, i + 4800)) / 4800
                sig = sum(x[k] ** 2 for k in range(i, i + 4800)) / 4800
                self.assertLess(err, 0.05 * sig + 1e-5, f"{d} giây {i / 48000:.1f}")
        for d in ("video", "audio/en"):   # luồng copy cũng phải đứng đúng mốc so với tiếng
            self.assertEqual(self.packets(old / "hls" / d / "index.m3u8"), self.packets(new / "hls" / d / "index.m3u8"), d)
        self.assertEqual(list(new.glob("solo-a*")), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
