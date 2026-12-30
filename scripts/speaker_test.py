#!/usr/bin/env python3
"""BẢN TEST: sub gốc có mốc theo từng từ, nhãn người nói và giọng nam/nữ. Lưu thành bản nháp sub gốc.
Repo công khai: KHÔNG in lời thoại, tên phim hay link."""
import hashlib, json, os, subprocess, sys, time, urllib.request
import numpy as np
import autosub
from autosub import Fail

NOSPACE = {"ja", "zh", "th", "yue"}
MAX_GAP, MAX_LEN, MAX_CHARS, TAIL = 0.6, 6.0, 80, 0.15
MIN_VOICE, MIN_PROB = 3.0, 0.8   # ít tiếng hoặc điểm thấp hơn thì "Không rõ"
ENDS = (".", "?", "!", "。", "？", "！", "…")


def pieces(text, words):
    """Cắt chữ của đoạn theo từng từ để giữ nguyên dấu câu. words: [(đầu, cuối, từ)]."""
    at, ptr = [], 0
    for _, _, w in words:
        i = text.find(w.strip(), ptr)
        at.append(i)
        if i >= 0:
            ptr = i + len(w.strip())
    out = []
    for n, (a, b, w) in enumerate(words):
        if at[n] < 0:
            out.append((a, b, w.strip()))
            continue
        nxt = next((i for i in at[n + 1:] if i >= 0), len(text))
        head = text[:at[n]] if not out else ""
        out.append((a, b, (head + text[at[n]:nxt]).strip()))
    return out


def split_words(segments, words):
    """Gán từ vào đoạn theo điểm giữa, bỏ đoạn im lặng bị bịa chữ."""
    out, k = [], 0
    words = sorted(words)
    for n, s in enumerate(segments):
        end = float(segments[n + 1]["start"]) if n + 1 < len(segments) else 1e12
        mine = []
        while k < len(words) and (words[k][0] + words[k][1]) / 2 < max(end, float(s["start"])):
            mine.append(words[k])
            k += 1
        if s.get("no_speech_prob", 0) > 0.6 and s.get("avg_logprob", 0) < -1:
            continue
        out += pieces(str(s.get("text", "")).strip(), mine)
    return [w for w in out if w[2]]


def groq_words(wav, key):
    mp3 = wav + ".mp3"
    r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", wav, "-b:a", "32k", mp3], capture_output=True)
    if r.returncode or os.path.getsize(mp3) > 24_000_000:
        raise Fail("Tiếng quá dài cho Groq")
    edge = "vcdn" + os.urandom(12).hex()
    fields = [("model", "whisper-large-v3"), ("response_format", "verbose_json"), ("temperature", "0"),
              ("timestamp_granularities[]", "word"), ("timestamp_granularities[]", "segment")]
    body = "".join(f'--{edge}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n' for k, v in fields).encode()
    with open(mp3, "rb") as fh:
        body += (f'--{edge}\r\nContent-Disposition: form-data; name="file"; filename="a.mp3"\r\nContent-Type: audio/mpeg\r\n\r\n'.encode()
                 + fh.read() + f"\r\n--{edge}--\r\n".encode())
    req = urllib.request.Request(autosub.GROQ + "audio/transcriptions", data=body, headers={
        "authorization": "Bearer " + key, "content-type": "multipart/form-data; boundary=" + edge, "user-agent": "vcdn-autosub"})
    with urllib.request.urlopen(req, timeout=300) as res:
        d = json.loads(res.read())
    words = [(float(w["start"]), float(w["end"]), str(w["word"])) for w in d.get("words") or []]
    return autosub.LANGS.get(str(d.get("language", "")).lower(), "und"), split_words(d.get("segments") or [], words)


def local_words(wav):
    from faster_whisper import WhisperModel
    model = WhisperModel("small", device="cpu", compute_type="int8", cpu_threads=os.cpu_count() or 4)
    segments, info = model.transcribe(autosub.load_wav(wav), vad_filter=True, condition_on_previous_text=False,
                                      word_timestamps=True)
    out = []
    for s in segments:
        out += pieces(s.text.strip(), [(w.start, w.end, w.word) for w in s.words or []])
    return info.language, [w for w in out if w[2]]


def diarize(samples, models):
    import sherpa_onnx as so
    config = so.OfflineSpeakerDiarizationConfig(
        segmentation=so.OfflineSpeakerSegmentationModelConfig(
            pyannote=so.OfflineSpeakerSegmentationPyannoteModelConfig(
                model=f"{models}/sherpa-onnx-pyannote-segmentation-3-0/model.onnx"), num_threads=4),
        embedding=so.SpeakerEmbeddingExtractorConfig(model=f"{models}/emb.onnx", num_threads=4),
        clustering=so.FastClusteringConfig(num_clusters=-1, threshold=float(os.environ.get("THRESHOLD") or 0.7)),
        min_duration_on=0.3, min_duration_off=0.5)
    result = so.OfflineSpeakerDiarization(config).process(samples).sort_by_start_time()
    return [(r.start, r.end, r.speaker) for r in result]


def speaker_of(word, turns):
    """Người nói trùng nhiều nhất với từ; không trùng ai thì lấy lượt gần nhất."""
    a, b, _ = word
    best, over = None, 0.0
    for x, y, who in turns:
        o = min(b, y) - max(a, x)
        if o > over:
            best, over = who, o
    if best is None and turns:
        mid = (a + b) / 2
        best = min(turns, key=lambda t: max(t[0] - mid, mid - t[1], 0))[2]
    return best


def build_cues(words, who, language):
    """Gộp từ thành câu, ngắt khi đổi người, ngừng lâu, hết câu hoặc quá dài. -> [[đầu, cuối, chữ, người]]"""
    sep = "" if language in NOSPACE else " "
    cues = []
    for (a, b, t), s in zip(words, who):
        c = cues[-1] if cues else None
        if c and c[3] == s and a - c[1] <= MAX_GAP and b - c[0] <= MAX_LEN and len(c[2]) + len(t) <= MAX_CHARS \
                and not c[2].endswith(ENDS):
            c[1], c[2] = max(b, c[1]), c[2] + sep + t
        else:
            cues.append([a, b, t, s])
    for i, c in enumerate(cues):
        limit = cues[i + 1][0] if i + 1 < len(cues) else 1e12
        c[1] = max(c[0] + 0.1, min(c[1] + TAIL, max(limit, c[1])))
    return cues


def genders(samples, turns, repo):
    """{người: (nhãn, điểm)}. Gộp tiếng của từng người (tối đa 60 giây) rồi đoán theo từng khúc."""
    import torch
    sys.path.insert(0, repo)
    from model import ECAPA_gender
    model = ECAPA_gender.from_pretrained("JaesungHuh/voice-gender-classifier").eval()
    out = {}
    for who in sorted({t[2] for t in turns}):
        mine = [samples[int(a * 16000):int(b * 16000)] for a, b, s in turns if s == who]
        voice = np.concatenate(mine)[:60 * 16000]
        if len(voice) < MIN_VOICE * 16000:
            out[who] = ("Không rõ", 0.0)
            continue
        chunks = [voice[i:i + 160000] for i in range(0, len(voice), 160000)]
        chunks = [c for c in chunks if len(c) >= 16000]
        with torch.no_grad():
            probs = [torch.softmax(model(torch.from_numpy(c.copy()).unsqueeze(0)), 1)[0] * len(c) for c in chunks]
        p = sum(probs) / sum(len(c) for c in chunks)
        score, k = float(p.max()), int(p.argmax())
        out[who] = (("Nam", "Nữ")[k] if score >= MIN_PROB else "Không rõ", score)
    return out


def labelled(cues, sex):
    """Đánh số người theo thứ tự xuất hiện. -> [[đầu, cuối, "[Nam 1] chữ"]]"""
    number = {}
    out = []
    for a, b, t, s in cues:
        if s is None:
            out.append([a, b, "[Không rõ] " + t])
            continue
        n = number.setdefault(s, len(number) + 1)
        out.append([a, b, f"[{sex.get(s, ('Không rõ', 0))[0]} {n}] {t}"])
    return out


def main():
    from fetch import dash_base
    dash = autosub.Dash(dash_base(), os.environ.get("DASH_PASSWORD") or "")
    videos = dash.get("/api/library").get("videos", {})
    want = os.environ["TARGET"]   # băm của "<thư mục>/<bản>" trong link, để link không nằm trong repo
    hit = [(k, v) for k, v in videos.items()
           if hashlib.sha256("/".join(str(v.get("master", "")).split("/")[-3:-1]).encode()).hexdigest() == want]
    if not hit:
        raise Fail("Không tìm thấy video")
    vid, video = hit[0]
    old = dash.get(f"/api/draft?id={vid}").get("draft")
    if old and not old.get("raw"):
        raise Fail("Video này đang có bản dịch chờ duyệt: hãy gắn hoặc bỏ nó trước")
    master = video["master"]
    print(f"::add-mask::{master}")
    playlist = autosub.http(master)[1].decode("utf-8", "replace")
    url = autosub.audio_url(master, playlist)
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,start_time", "-of", "csv=p=0", url],
                       capture_output=True, text=True)
    print("Mốc bắt đầu của luồng tiếng:", " ".join(r.stdout.split()))
    wav = "/tmp/audio.wav"
    autosub.extract_audio(url, wav)
    samples = autosub.load_wav(wav)
    print(f"Độ dài: {len(samples) / 16000:.0f}s")
    t = time.monotonic()
    try:
        language, words = groq_words(wav, os.environ["GROQ_API_KEY"].strip())
        engine = "Groq"
        if not words:
            raise Fail("Groq không trả mốc từng từ")
    except Exception as e:  # noqa: BLE001
        print(f"::warning::Groq lỗi ({type(e).__name__}), nghe trên runner")
        language, words = local_words(wav)
        engine = "Whisper small"
    if not words:
        raise Fail("Không nghe thấy lời nói")
    print(f"{engine}: {language}, {len(words)} từ, {time.monotonic() - t:.0f}s")
    t = time.monotonic()
    turns = diarize(samples, os.environ["MODELS"])
    print(f"Tách người nói: {len({x[2] for x in turns})} người, {len(turns)} lượt, {time.monotonic() - t:.0f}s")
    t = time.monotonic()
    sex = genders(samples, turns, os.environ["GENDER_REPO"])
    for who, (name, score) in sex.items():
        secs = sum(b - a for a, b, s in turns if s == who)
        print(f"  giọng {who}: {name}, điểm {score:.2f}, {secs:.0f}s")
    print(f"Đoán giọng: {time.monotonic() - t:.0f}s")
    cues = labelled(build_cues(words, [speaker_of(w, turns) for w in words], language), sex)
    doubt = autosub.unspoken([tuple(c) for c in cues], autosub.speech_spans(wav))
    dash.post("/api/draft", {"id": vid, "language": language, "raw": True,
                             "rows": [[round(a, 3), round(b, 3), x, x, int(i in doubt)] for i, (a, b, x) in enumerate(cues)]})
    print(f"Đã lưu bản nháp sub gốc: {len(cues)} câu, nghi không ai nói: {len(doubt)}")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # noqa: BLE001 - không để traceback lộ link hay lời thoại
        print(f"::error::{e if type(e).__name__ == 'Fail' else type(e).__name__}")
        sys.exit(1)
