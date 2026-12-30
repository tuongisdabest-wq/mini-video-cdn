"""Tạm: so hai cách tách người nói. Sub chỉ in ra log ở dạng MÃ HÓA (repo công khai)."""
import base64, hashlib, io, os, subprocess, tarfile, time
import autosub, speakers
from fetch import dash_base

REV = "52a432672732425e4c19765b9fec9b5810e6f4ba"


def nemotron(samples, models):
    import torch
    from transformers import AutoModelForAudioFrameClassification, AutoProcessor
    proc = AutoProcessor.from_pretrained("nvidia/Nemotron-3-Diarization", revision=REV)
    model = AutoModelForAudioFrameClassification.from_pretrained("nvidia/Nemotron-3-Diarization", revision=REV).eval()
    inputs = proc(samples, sampling_rate=16000, return_tensors="pt")
    with torch.inference_mode():
        logits = model(**inputs).logits
    segs = proc.extract_speaker_dict(logits, inputs.get("attention_mask"))[0]
    return sorted((float(s["Start"]), float(s["End"]), int(s["Speaker"])) for s in segs)


def clock(t):
    ms = round(t * 1000)
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"


dash = autosub.Dash(dash_base(), os.environ["DASH_PASSWORD"])
video = next(v for v in dash.get("/api/library")["videos"].values()
             if hashlib.sha256("/".join(str(v.get("master", "")).split("/")[-3:-1]).encode()).hexdigest() == os.environ["TARGET"])
master = video["master"]
print(f"::add-mask::{master}")
wav = "/tmp/audio.wav"
autosub.extract_audio(autosub.audio_url(master, autosub.http(master)[1].decode()), wav)
words = speakers.words_of(wav)
speakers.words_of = lambda _: words
current = speakers.diarize
buf = io.BytesIO()
with tarfile.open(fileobj=buf, mode="w:gz") as tar:
    for name, fn in (("cu", current), ("nemotron", nemotron)):
        def timed(samples, models, fn=fn, name=name):
            t = time.monotonic()
            try:
                turns = fn(samples, models)
            except Exception as e:
                print(f"{name} LỖI: {type(e).__name__}: {str(e)[:300]}")   # lỗi thư viện, không có lời thoại
                raise
            print(f"{name}: {len({x[2] for x in turns})} người, {len(turns)} lượt, {time.monotonic() - t:.0f}s", flush=True)
            return turns
        speakers.diarize = timed
        _, rows = speakers.raw_rows(wav)
        data = "".join(f"{i + 1}\n{clock(a)} --> {clock(b)}\n{t}\n\n" for i, (a, b, t) in enumerate(rows)).encode()
        info = tarfile.TarInfo(name + ".srt")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
open("/tmp/out.tgz", "wb").write(buf.getvalue())
enc = subprocess.check_output(["openssl", "cms", "-encrypt", "-binary", "-aes256", "-in", "/tmp/out.tgz", "-outform", "DER", "scripts/tmp_cert.pem"])
for line in base64.encodebytes(enc).decode().split():
    print("ENC:" + line)
