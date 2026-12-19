#!/usr/bin/env python3
"""Thử chia đoạn mã hóa song song (chunkenc.py) với nguồn GOP hở và GOP đóng, chạy thật bằng ffmpeg.
Chạy: python3 scripts/test_overlap.py   (cần ffmpeg có libx265 và libx264; thiếu thì bỏ qua)

Chứng minh:
 (1) HEVC Main 10 GOP hở (CRA), nguồn mp4 và mkv: split KHÔNG còn lùi về một job, đoạn rơi khung có gối đầu (warm > 0);
 (2) mỗi đoạn sau encode có đúng số khung = số gói - warm, tổng các đoạn = tổng gói của nguồn (không mất, không thừa khung);
 (3) merge dựng được HLS từ các đoạn;
 (4) H.264 GOP đóng vẫn đi đường cũ (warm toàn 0), không đổi hành vi."""
import json, os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))


def has(enc):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True)
    return enc in r.stdout


def make_src(path, codec):
    """100 giây, 25 fps, 640x360, có tiếng. HEVC: Main 10, open-gop, GOP 4 giây, 4 khung B."""
    vin = ["-f", "lavfi", "-i", "testsrc2=size=640x360:rate=25:duration=100",
           "-f", "lavfi", "-i", "sine=frequency=440:duration=100"]
    if codec == "hevc":
        v = ["-vf", "format=yuv420p10le", "-c:v", "libx265", "-preset", "fast", "-tag:v", "hvc1", "-x265-params",
             "open-gop=1:keyint=100:min-keyint=100:bframes=4:rc-lookahead=20:scenecut=0:log-level=error"]
    else:
        v = ["-vf", "format=yuv420p", "-c:v", "libx264", "-preset", "veryfast", "-g", "100", "-keyint_min", "100",
             "-sc_threshold", "0", "-bf", "3"]
    subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *vin, *v, "-c:a", "aac", "-shortest", str(path)], check=True)


class Overlap(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (shutil.which("ffmpeg") and has("libx265") and has("libx264")):
            raise unittest.SkipTest("thiếu ffmpeg/libx265/libx264")
        cls.tmp = Path(tempfile.mkdtemp(prefix="overlap-"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def run_case(self, codec, container="mp4"):
        work = self.tmp / f"{codec}-{container}"
        work.mkdir()
        os.environ["WORK"] = str(work)
        for m in [m for m in sys.modules if m in ("chunkenc",)]:
            del sys.modules[m]
        import chunkenc as c
        src = self.tmp / f"{codec}-{container}.mp4"
        make_src(src, codec)
        if container == "mkv":   # mkv không có DTS: ffmpeg phải đoán, hay làm rối mốc thời gian khi xẻ/ghép
            mkv = src.with_suffix(".mkv")
            subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(src), "-c", "copy", str(mkv)], check=True)
            src = mkv
        c.CH.mkdir(parents=True, exist_ok=True)
        n = c.plan(src, 0.5, 0.5, 40, 1.5e9)   # đoạn ~30 giây
        self.assertGreater(n, 2)
        self.assertTrue(c.split(src), "split phải xẻ được, không lùi về một job")
        plan = json.loads((c.CH / "plan.json").read_text())
        total = len(c.packets(src))
        out = 0
        for i in range(plan["n"]):
            c.encode(i, 8, 2)
            out += c.count_packets(c.ENC / f"e{i:03d}.mp4")
        self.assertEqual(out, total, "tổng khung các đoạn phải bằng tổng gói nguồn")
        c.merge(2)
        self.assertTrue((work / "hls").exists())
        meta = json.loads((work / "meta.json").read_text())
        self.assertEqual(meta["chunks"], plan["n"])
        return plan

    def test_hevc_open_gop(self):
        plan = self.run_case("hevc")
        self.assertTrue(any(w > 0 for w in plan["warm"]), "nguồn hở: phải có đoạn gối đầu")
        self.assertNotIn("fallback", plan)

    def test_hevc_open_gop_mkv(self):
        plan = self.run_case("hevc", "mkv")
        self.assertTrue(any(w > 0 for w in plan["warm"]))
        self.assertNotIn("fallback", plan)

    def test_h264_closed_gop(self):
        plan = self.run_case("h264")
        self.assertEqual(sum(plan["warm"]), 0, "GOP đóng: không cần gối đầu")


if __name__ == "__main__":
    unittest.main(verbosity=2)
