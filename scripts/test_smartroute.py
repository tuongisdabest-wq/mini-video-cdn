#!/usr/bin/env python3
"""Thử bộ chọn đường của smartroute.py (copy / flash / single). Chạy: python3 scripts/test_smartroute.py (cần ffmpeg).
Tạo hai clip ngắn thật (HEVC Main 10 và H.264), rồi giả thời lượng phim để thử các ngưỡng."""
import shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import hls, smartroute


def enc(name):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True)
    return name in r.stdout


class Route(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (shutil.which("ffmpeg") and enc("libx265") and enc("libx264")):
            raise unittest.SkipTest("thiếu ffmpeg/libx265/libx264")
        cls.tmp = Path(tempfile.mkdtemp(prefix="route-"))
        base = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=25:duration=2"]
        subprocess.run(base + ["-vf", "format=yuv420p10le", "-c:v", "libx265", "-tag:v", "hvc1", "-x265-params", "log-level=error",
                               str(cls.tmp / "hevc.mp4")], check=True)
        subprocess.run(base + ["-vf", "format=yuv420p", "-c:v", "libx264", str(cls.tmp / "h264.mp4")], check=True)
        cls.info = {k: hls.probe(str(cls.tmp / f"{k}.mp4")) for k in ("hevc", "h264")}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def route(self, codec, minutes, **env):
        """Giả phim dài `minutes` phút, trần bitrate rất thấp để buộc phải mã hóa lại."""
        orig = hls.duration_of
        hls.duration_of = lambda info: minutes * 60.0
        try:
            e = {"CAP_MBPS": "0.1", "ON_REENCODE": "auto", **env}
            return smartroute.decide(self.info[codec], str(self.tmp / f"{codec}.mp4"), e)["route"]
        finally:
            hls.duration_of = orig

    def test_hevc_10bit_long_is_flash(self):
        self.assertEqual(self.route("hevc", 90), "flash")

    def test_hevc_short_is_single(self):
        self.assertEqual(self.route("hevc", 10), "single")
        self.assertEqual(self.route("hevc", 30), "single")   # dưới 40 phút: một job

    def test_hevc_switch_off(self):
        self.assertEqual(self.route("hevc", 90, SMART_FLASH_HEVC="0"), "single")
        self.assertEqual(self.route("hevc", 90, SMART_FLASH_HEVC="1"), "flash")

    def test_hevc_own_threshold(self):
        self.assertEqual(self.route("hevc", 30, SMART_FLASH_HEVC_MIN="25"), "flash")
        self.assertEqual(self.route("hevc", 90, SMART_FLASH_HEVC_MIN="120"), "single")

    def test_h264_thresholds_unchanged(self):
        self.assertEqual(self.route("h264", 90), "flash")
        self.assertEqual(self.route("h264", 30), "single")
        self.assertEqual(self.route("h264", 10), "single")
        self.assertEqual(self.route("h264", 30, SMART_FLASH_MIN="25"), "flash")

    def test_copy_still_wins_when_no_reencode_needed(self):
        orig = hls.duration_of
        hls.duration_of = lambda info: 90 * 60.0
        try:
            d = smartroute.decide(self.info["h264"], str(self.tmp / "h264.mp4"), {"CAP_MBPS": "50", "ON_REENCODE": "ask"})
        finally:
            hls.duration_of = orig
        self.assertEqual(d["route"], "copy")

    def test_slice_route_off_by_default_and_threshold(self):
        orig = hls.duration_of
        hls.duration_of = lambda info: 90 * 60.0
        try:
            run = lambda **env: smartroute.decide(self.info["h264"], str(self.tmp / "h264.mp4"), {"CAP_MBPS": "1000", **env})["route"]
            self.assertEqual(run(), "copy")
            self.assertEqual(run(SMART_SLICE_MIN="0"), "copy")
            self.assertEqual(run(SMART_SLICE_MIN="60"), "slice")
            self.assertEqual(run(SMART_SLICE_MIN="120"), "copy")
        finally:
            hls.duration_of = orig


if __name__ == "__main__":
    unittest.main(verbosity=2)
