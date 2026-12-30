"""Sub gốc: mốc theo từng từ, nhãn người nói và giọng nam/nữ. Dùng cho chế độ "lấy sub gốc" của autosub.py.
Repo công khai: KHÔNG in lời thoại, tên phim hay link."""
import json, os, re, subprocess, sys, time, urllib.request
import numpy as np
import autosub
from autosub import Fail

NOSPACE = {"ja", "zh", "th", "yue"}
MAX_GAP, MAX_LEN, MAX_CHARS, TAIL, LEAD = 0.6, 6.0, 80, 0.15, 0.1
MIN_VOICE, MIN_PROB = 3.0, 0.8   # ít tiếng hoặc điểm thấp hơn thì "Không rõ"
TINY, CLEAN = 2.0, 1.0   # "người" nói ít hơn TINY giây thì gộp; đoán giọng ưu tiên đoạn sạch dài từ CLEAN giây
ENDS = (".", "?", "!", "。", "？", "！", "…")
GENDER_REV = "db1222153bd60337e900be22add7af180452adc0"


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
    model = WhisperModel(os.environ.get("WHISPER_MODEL") or "large-v3", device="cpu", compute_type="int8", cpu_threads=os.cpu_count() or 4)
    segments, info = model.transcribe(autosub.load_wav(wav), vad_filter=True, condition_on_previous_text=False,
                                      word_timestamps=True)
    out = []
    for s in segments:
        out += pieces(s.text.strip(), [(w.start, w.end, w.word) for w in s.words or []])
    return info.language, [w for w in out if w[2]]


def diarize(samples, models, count=0):
    """count > 0: người dùng cho biết số người; 0: tự đoán."""
    import sherpa_onnx as so
    config = so.OfflineSpeakerDiarizationConfig(
        segmentation=so.OfflineSpeakerSegmentationModelConfig(
            pyannote=so.OfflineSpeakerSegmentationPyannoteModelConfig(
                model=f"{models}/sherpa-onnx-pyannote-segmentation-3-0/model.onnx"), num_threads=4),
        embedding=so.SpeakerEmbeddingExtractorConfig(model=f"{models}/emb.onnx", num_threads=4),
        clustering=so.FastClusteringConfig(num_clusters=count if count > 0 else -1, threshold=float(os.environ.get("THRESHOLD") or 0.7)),
        min_duration_on=0.3, min_duration_off=0.5)
    result = so.OfflineSpeakerDiarization(config).process(samples).sort_by_start_time()
    return [(r.start, r.end, r.speaker) for r in result]


def embedder(samples, models):
    """Hàm lấy đặc trưng giọng (vector dài 1) của một người từ các lượt nói."""
    import sherpa_onnx as so
    extractor = so.SpeakerEmbeddingExtractor(so.SpeakerEmbeddingExtractorConfig(model=f"{models}/emb.onnx", num_threads=4))

    def embed(spans):
        stream = extractor.create_stream()
        stream.accept_waveform(16000, np.concatenate([samples[int(a * 16000):int(b * 16000)] for a, b in spans]))
        stream.input_finished()
        if not extractor.is_ready(stream):
            return None
        v = np.array(extractor.compute(stream))
        return v / (np.linalg.norm(v) or 1)

    return embed


def merge_tiny(turns, embed):
    """"Người" chỉ nói dưới TINY giây (thường là tiếng cười, nhiễu) được gộp vào giọng giống nhất."""
    spans = {}
    for a, b, who in turns:
        spans.setdefault(who, []).append((a, b))
    total = {who: sum(b - a for a, b in x) for who, x in spans.items()}
    big = {who: v for who in spans if total[who] >= TINY and (v := embed(spans[who])) is not None}
    if not big:
        return turns
    to = {}
    for who in spans:
        if total[who] < TINY:
            v = embed(spans[who])
            if v is None:   # ngắn quá không lấy được đặc trưng: theo người nói gần nhất về thời gian
                a, b = spans[who][0]
                to[who] = min((t for t in turns if t[2] in big), key=lambda t: max(t[0] - b, a - t[1], 0))[2]
            else:
                to[who] = max(big, key=lambda k: float(np.dot(big[k], v)))
    return [(a, b, to.get(who, who)) for a, b, who in turns]


def clean_spans(turns, who):
    """Các đoạn chỉ có một mình người này nói (đã trừ chỗ chồng tiếng), đoạn dài trước."""
    spans = [(a, b) for a, b, s in turns if s == who]
    for x, y, s in turns:
        if s != who:
            spans = [p for a, b in spans for p in ((a, min(b, x)), (max(a, y), b)) if p[1] > p[0]]
    return sorted((p for p in spans if p[1] - p[0] >= CLEAN), key=lambda p: p[0] - p[1])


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


def gender_probs(samples, turns, repo):
    """{người: ([xác suất nam, nữ], số giây đã nghe)}. Gộp tiếng sạch của từng người (tối đa 60 giây)."""
    import torch
    sys.path.insert(0, repo)
    from model import ECAPA_gender
    model = ECAPA_gender.from_pretrained("JaesungHuh/voice-gender-classifier", revision=GENDER_REV).eval()
    out = {}
    for who in sorted({t[2] for t in turns}):
        spans = clean_spans(turns, who)
        if sum(b - a for a, b in spans) < MIN_VOICE:   # không đủ đoạn sạch thì dùng tất cả
            spans = [(a, b) for a, b, s in turns if s == who]
        mine = [samples[int(a * 16000):int(b * 16000)] for a, b in spans]
        voice = np.concatenate(mine)[:60 * 16000]
        if len(voice) < 16000:
            continue
        chunks = [voice[i:i + 160000] for i in range(0, len(voice), 160000)]
        chunks = [c for c in chunks if len(c) >= 16000]
        with torch.no_grad():
            probs = [torch.softmax(model(torch.from_numpy(c.copy()).unsqueeze(0)), 1)[0] * len(c) for c in chunks]
        p = sum(probs) / sum(len(c) for c in chunks)
        out[who] = (p.tolist(), len(voice) / 16000)
    return out


def genders(samples, turns, repo):
    """{người: (nhãn, điểm)}."""
    probs = gender_probs(samples, turns, repo)
    out = {}
    for who in {t[2] for t in turns}:
        p, seconds = probs.get(who, ([0.0, 0.0], 0))
        score = max(p)
        out[who] = (("Nam", "Nữ")[p.index(score)] if seconds >= MIN_VOICE and score >= MIN_PROB else "Không rõ", score)
    return out


def units(words, language):
    """Đơn vị không được cắt đôi: một từ; tiếng Nhật/Trung/Thái (không có dấu cách) thì một cụm từ (budoux)."""
    if language not in NOSPACE:
        return list(words)
    import budoux
    parser = {"ja": budoux.load_default_japanese_parser, "th": budoux.load_default_thai_parser,
              "zh": budoux.load_default_simplified_chinese_parser,
              "yue": budoux.load_default_traditional_chinese_parser}[language]()
    runs = []
    for w in words:
        if runs and w[0] - runs[-1][-1][1] <= MAX_GAP:
            runs[-1].append(w)
        else:
            runs.append([w])
    out = []
    for run in runs:
        chars = []   # (đầu, cuối) của từng ký tự, chia đều trong từ
        for a, b, t in run:
            step = (b - a) / len(t)
            chars += [(a + step * i, a + step * (i + 1)) for i in range(len(t))]
        text, at = "".join(t for _, _, t in run), 0
        for phrase in parser.parse(text):
            out.append((chars[at][0], chars[at + len(phrase) - 1][1], phrase))
            at += len(phrase)
    return out


def smooth(items, who):
    """Một mẩu rất ngắn kẹt giữa hai mẩu cùng một người khác thì trả về người đó."""
    for i in range(1, len(who) - 1):
        a, b, _ = items[i]
        if who[i - 1] == who[i + 1] != who[i] and b - a < 0.5 \
                and a - items[i - 1][1] < 0.3 and items[i + 1][0] - b < 0.3:
            who[i] = who[i - 1]
    return who


def split_long(run, sep):
    """Câu quá dài: cắt ở chỗ ngừng lâu nhất hoặc sau dấu phẩy, ưu tiên gần giữa."""
    length = len(sep.join(t for _, _, t in run))
    if len(run) < 2 or (run[-1][1] - run[0][0] <= MAX_LEN and length <= MAX_CHARS):
        return [run]

    def score(i):
        gap = max(0, run[i][0] - run[i - 1][1])
        comma = run[i - 1][2].endswith((",", "、", "，"))
        middle = abs(len(sep.join(t for _, _, t in run[:i])) / max(length, 1) - 0.5)
        return gap * 4 + comma - middle * 2

    i = max(range(1, len(run)), key=score)
    return split_long(run[:i], sep) + split_long(run[i:], sep)


def join(texts, language):
    """Nối các mẩu. Tiếng Nhật/Trung/Thái không chèn dấu cách, trừ giữa hai mẩu chữ Latin."""
    if language not in NOSPACE:
        return " ".join(texts)
    out = ""
    for t in texts:
        if out and t and out[-1].isascii() and t[0].isascii() and t[0].isalnum():
            out += " "
        out += t
    return out


def build_cues(items, who, language):
    """Gộp thành câu, ngắt khi đổi người, ngừng lâu hoặc hết câu. -> [[đầu, cuối, chữ, người]]"""
    sep = "" if language in NOSPACE else " "
    runs = []
    for item, s in zip(items, who):
        last = runs[-1] if runs else None
        if last and last[0] == s and item[0] - last[1][-1][1] <= MAX_GAP and not last[1][-1][2].endswith(ENDS):
            last[1].append(item)
        else:
            runs.append((s, [item]))
    return [[part[0][0], max(x[1] for x in part), join([x[2] for x in part], language), s]
            for s, run in runs for part in split_long(run, sep)]


def onsets(samples):
    """Các thời điểm bắt đầu có tiếng người (không đệm thêm)."""
    from faster_whisper.vad import VadOptions, get_speech_timestamps
    found = get_speech_timestamps(samples, VadOptions(threshold=0.35, speech_pad_ms=0, min_silence_duration_ms=200))
    return [x["start"] / 16000 for x in found]


def retime(cues, starts):
    """Kéo đầu câu về lúc bắt đầu phát âm (chỉ kéo sớm hơn), cho hiện sớm một chút, giữ đuôi ngắn."""
    out = []
    for a, b, t, s in cues:
        near = [x for x in starts if a - 0.4 <= x < a]
        out.append([max(0.0, (min(near) if near else a) - LEAD), b + TAIL, t, s])
    return out


def no_overlap(cues):
    """cues: [[đầu, cuối, chữ, người]] đã gắn nhãn. Hai người nói chồng lâu thì gộp hai dòng, còn lại cắt đuôi câu trước."""
    out = []
    for c in sorted(cues, key=lambda c: c[0]):
        p = out[-1] if out else None
        if p and c[0] < p[1]:
            both = min(p[1], c[1]) - c[0]
            if p[3] != c[3] and both > 0.5 and "\n" not in p[2]:
                p[2], p[1] = f"- {p[2]}\n- {c[2]}", max(p[1], c[1])
                continue
            if c[0] - 0.02 >= p[0] + 0.3:
                p[1] = c[0] - 0.02
            else:   # hai câu gần như cùng lúc bắt đầu: nối lại
                p[2], p[1] = f"{p[2]}\n{c[2]}", max(p[1], c[1])
                continue
        out.append(list(c))
    for c in out:
        c[1] = max(c[1], c[0] + 0.1)
    return out


def words_of(wav):
    """(mã ngôn ngữ, [(đầu, cuối, từ)]). Groq trước, lỗi thì Whisper large-v3 trên runner."""
    t = time.monotonic()
    try:
        language, words = groq_words(wav, os.environ["GROQ_API_KEY"].strip())
        if not words:
            raise Fail("Groq không trả mốc từng từ")
        engine = "Groq whisper-large-v3"
    except Exception as e:  # noqa: BLE001
        print(f"::warning::Groq không nghe được ({type(e).__name__}), dùng Whisper large-v3 trên runner")
        language, words = local_words(wav)
        engine = "Whisper large-v3 trên runner"
    print(f"{engine}: {language}, {len(words)} từ, {time.monotonic() - t:.0f}s", flush=True)
    return language, words


def raw_rows(wav, count=0):
    """(mã ngôn ngữ, [[đầu, cuối, chữ có nhãn]]). Tách giọng hoặc đoán nam/nữ lỗi thì vẫn ra sub."""
    language, words = words_of(wav)
    if not words:
        raise Fail("Không nghe thấy lời nói nên không tạo phụ đề")
    samples = autosub.load_wav(wav)
    try:
        turns = diarize(samples, os.environ["MODELS"], count)
    except Exception as e:  # noqa: BLE001
        print(f"::warning::Không tách được người nói ({type(e).__name__})")
        turns = []
    if turns and not count:
        try:
            turns = merge_tiny(turns, embedder(samples, os.environ["MODELS"]))
        except Exception as e:  # noqa: BLE001
            print(f"::warning::Không gộp được giọng ngắn ({type(e).__name__})")
    sex = {}
    if turns:
        try:
            sex = genders(samples, turns, os.environ["GENDER_REPO"])
        except Exception as e:  # noqa: BLE001
            print(f"::warning::Không đoán được giọng nam/nữ ({type(e).__name__})")
    print(f"Người nói: {len({t[2] for t in turns})}", flush=True)
    items = units(words, language)
    who = smooth(items, [speaker_of(w, turns) for w in items])
    cues = retime(build_cues(items, who, language), onsets(samples))
    number = {}
    for c in cues:
        s = c[3]
        if s is None:
            c[2] = "[Không rõ] " + c[2]
        else:
            n = number.setdefault(s, len(number) + 1)
            c[2] = f"[{sex.get(s, ('Không rõ', 0))[0]} {n}] {c[2]}"
    return language, [c[:3] for c in no_overlap(cues)]
