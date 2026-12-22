"""estimate_new() phải chạy được cả khi CAP_MBPS là số lẫn "source" (từng lỗi UnboundLocalError)."""
import os
import sys
from pathlib import Path
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import importlib.util

spec = importlib.util.spec_from_file_location("vsite", Path(__file__).resolve().parent / "site.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

m.probe = lambda p: {}
m.duration_of = lambda i: 600.0
m.main_video = lambda i: {"width": 1920, "height": 1080}
m.tracks = lambda i: ([1], [], [])
m.check = lambda i, h: None
m.video_mbps = lambda *a: 4.0
import smartroute
smartroute.video_mbps = m.video_mbps

with tempfile.TemporaryDirectory() as d:
    os.chdir(d)
    Path("work").mkdir()
    Path("work/input.mp4").write_bytes(b"0" * 1000)
    os.environ["MODE"] = "auto"
    for cap in ("16", "source", ""):
        os.environ["CAP_MBPS"] = cap
        new, files, fast = m.estimate_new()
        assert fast and new > 0 and files > 0, cap
        print("OK CAP_MBPS=%r" % cap)
    os.chdir("/")
