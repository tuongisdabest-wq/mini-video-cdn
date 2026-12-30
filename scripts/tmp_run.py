import hashlib, os, subprocess, time
import autosub, speakers
from fetch import dash_base
dash = autosub.Dash(dash_base(), os.environ["DASH_PASSWORD"])
vid, v = next((k, v) for k, v in dash.get("/api/library")["videos"].items()
              if hashlib.sha256("/".join(str(v.get("master", "")).split("/")[-3:-1]).encode()).hexdigest() == os.environ["TARGET"])
master = v["master"]
print(f"::add-mask::{master}")
wav = "/tmp/audio.wav"
autosub.extract_audio(autosub.audio_url(master, autosub.http(master)[1].decode()), wav)
t = time.monotonic()
_, w = speakers.local_words(wav)
print(f"large-v3 trên runner: {len(w)} từ, {time.monotonic() - t:.0f}s")
old = dash.get(f"/api/draft?id={vid}").get("draft")
assert not old or old.get("raw")
autosub.raw_draft(dash, vid, wav)
rows = dash.get(f"/api/draft?id={vid}")["draft"]["rows"]
print("Số chỗ chồng giờ:", sum(rows[i][1] > rows[i + 1][0] for i in range(len(rows) - 1)))
