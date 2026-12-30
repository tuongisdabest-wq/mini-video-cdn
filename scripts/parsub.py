"""Sub gốc chạy song song: chia tiếng thành nhiều đoạn, mỗi job nghe + tách người một đoạn, job cuối ghép.
    parsub.py plan          -> quyết định số job (ghi vào GITHUB_OUTPUT)
    parsub.py listen I N    -> nghe đoạn I trong N đoạn, ghi part-I.json
    parsub.py merge DIR     -> ghép các part, so giọng giữa các đoạn, lưu bản nháp
Không dùng API nghe. Repo công khai: KHÔNG in lời thoại, tên phim hay link; part-*.json phải mã hóa trước khi tải lên."""
import glob, json, math, os, sys, time
import numpy as np
import autosub, speakers
from autosub import Fail

RATE = 16000
PART = 450          # mỗi job khoảng 7,5 phút tiếng
MAX_JOBS = 18       # gói miễn phí chạy tối đa 20 job cùng lúc, chừa chỗ cho việc khác
ANCHOR = 5.0        # giọng nói ít hơn mức này (giây) trong một đoạn thì không được lập "người" mới
SAME = 0.5          # khoảng cách cosine tối đa để coi là cùng một người
MIN_PERSON = 20.0   # tự đoán: "người" nói tổng cộng ít hơn mức này được gộp vào giọng giống nhất
MAX_AUTO = 8        # tự đoán thì tối đa chừng này người


def open_video():
    """(dash, mã video, link master, link luồng tiếng)."""
    from fetch import dash_base
    vid = os.environ["VIDEO_ID"]
    dash = autosub.Dash(dash_base(), os.environ["DASH_PASSWORD"])
    video = dash.get("/api/library").get("videos", {}).get(vid)
    if not video or not video.get("master"):
        raise Fail("Không tìm thấy video")
    print(f"::add-mask::{video['master']}")
    playlist = autosub.http(video["master"])[1].decode("utf-8", "replace")
    return dash, vid, autosub.audio_url(video["master"], playlist)


def jobs_for(seconds):
    return max(1, min(MAX_JOBS, math.ceil(seconds / PART)))


def plan():
    import subprocess
    dash, vid, url = open_video()
    raw = bool(dash.get(f"/api/draftreq?id={vid}").get("raw")) or os.environ.get("BENCH") == "1"
    n = 0
    if raw:
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", url],
                           capture_output=True, text=True)
        n = jobs_for(float(r.stdout.split()[0]))
    print(f"Chế độ: {'sub gốc, ' + str(n) + ' job nghe' if raw else 'dịch'}")
    with open(os.environ["GITHUB_OUTPUT"], "a") as fh:
        fh.write(f"raw={'true' if raw else 'false'}\nparts={json.dumps(list(range(n)))}\ncount={n}\n")


def cut_points(spans, total, n):
    """Mốc cắt (giây): mỗi đoạn chứa lượng TIẾNG NÓI gần bằng nhau (im lặng nghe rất nhanh), chỉ cắt giữa khoảng lặng."""
    gaps, spoken = [], 0.0   # (mốc giữa khoảng lặng, số giây nói trước mốc đó)
    for x, y in zip(spans, spans[1:]):
        spoken += x[1] - x[0]
        if y[0] - x[1] >= 0.3:
            gaps.append(((x[1] + y[0]) / 2, spoken))
    said = sum(b - a for a, b in spans)
    cuts = [0.0]
    for i in range(1, n):
        left = [g for g in gaps if g[0] > cuts[-1]]
        cuts.append(min(left, key=lambda g: abs(g[1] - said * i / n))[0] if left else total)
    return cuts + [total]


def listen(index, n):
    from faster_whisper import WhisperModel
    began = time.monotonic()
    _, _, url = open_video()
    autosub.extract_audio(url, "/tmp/audio.wav")
    full = autosub.load_wav("/tmp/audio.wav")
    spans = autosub.speech_spans("/tmp/audio.wav")
    if spans is None:
        raise Fail("Không dò được tiếng người")
    cuts = cut_points(spans, len(full) / RATE, n)
    start, end = cuts[index], cuts[index + 1]
    samples = full[int(start * RATE):int(end * RATE)]
    said = sum(min(b, end) - max(a, start) for a, b in spans if b > start and a < end)
    print(f"Đoạn {index + 1}/{n}: dài {end - start:.0f}s, có tiếng {said:.0f}s", flush=True)
    part = {"index": index, "n": n, "words": [], "turns": [], "voices": {}, "onsets": [], "language": "und",
            "spans": [[max(a, start), min(b, end)] for a, b in spans if b > start and a < end]}
    if part["spans"] and len(samples):
        model = WhisperModel("large-v3", device="cpu", compute_type="int8", cpu_threads=os.cpu_count() or 4)
        # mọi job đoán ngôn ngữ trên cùng một đoạn tiếng nên ra cùng một kết quả, không đoạn nào tự trôi sang tiếng khác
        head = np.concatenate([full[int(a * RATE):int(b * RATE)] for a, b in spans])[:120 * RATE]
        language = model.detect_language(head, language_detection_segments=4)[0]
        part["language"] = language
        segments, _ = model.transcribe(samples, language=language, vad_filter=True, condition_on_previous_text=False,
                                       word_timestamps=True)
        for s in segments:
            if s.no_speech_prob > 0.6 and s.avg_logprob < -1:
                continue
            words = speakers.pieces(s.text.strip(), [(w.start, w.end, w.word) for w in s.words or []])
            part["words"] += [[a + start, b + start, t] for a, b, t in words if t]
        print(f"Đoạn {index + 1}/{n}: nghe xong {len(part['words'])} từ, {time.monotonic() - began:.0f}s", flush=True)
        part["onsets"] = [x + start for x in speakers.onsets(samples)]
        # tách người chỉ trên phần có tiếng: đoạn im lặng dài không còn làm job chạy lâu
        voice, back = speech_only(samples, [(max(a, start) - start, min(b, end) - start) for a, b in spans if b > start and a < end])
        turns = speakers.diarize(voice, os.environ["MODELS"])
        if turns:
            embed = speakers.embedder(voice, os.environ["MODELS"])
            sex = speakers.gender_probs(voice, turns, os.environ["GENDER_REPO"])
            for who in sorted({t[2] for t in turns}):
                mine = [(a, b) for a, b, s in turns if s == who]
                vector = embed(mine)
                part["voices"][f"{index}:{who}"] = {
                    "seconds": sum(b - a for a, b in mine), "vector": None if vector is None else vector.tolist(),
                    "probs": sex.get(who, [None, 0])[0], "heard": sex.get(who, [None, 0])[1]}
            part["turns"] = [[a + start, b + start, f"{index}:{who}"] for a, b, who in back(turns)]
    print(f"Đoạn {index + 1}/{n}: xong sau {time.monotonic() - began:.0f}s", flush=True)
    with open(f"part-{index}.json", "w", encoding="utf-8") as fh:
        json.dump(part, fh, ensure_ascii=False)


def speech_only(samples, spans, pad=0.3):
    """Ghép riêng các khoảng có tiếng (spans theo giây trong samples) -> (tiếng đã ghép, hàm đổi lượt nói về mốc cũ)."""
    gap, chunks, table, at = np.zeros(int(pad * RATE), dtype=np.float32), [], [], 0.0
    for a, b in spans:
        x = samples[int(a * RATE):int(b * RATE)]
        chunks += [x, gap]
        table.append((at, at + len(x) / RATE, a))
        at += (len(x) + len(gap)) / RATE

    def back(turns):
        return [(a + max(x, s) - s, a + min(y, e) - s, who) for x, y, who in turns
                for s, e, a in table if min(y, e) - max(x, s) > 0.05]

    return np.concatenate(chunks) if chunks else samples[:0], back


def cluster(voices, count=0, same=SAME):
    """voices: {khóa: {seconds, vector}} của mọi đoạn -> {khóa: số người}. Gộp dần hai nhóm giống nhất."""
    known = {k: v for k, v in voices.items() if v["vector"] is not None}
    anchors = [k for k, v in known.items() if v["seconds"] >= ANCHOR] or list(known)
    groups = [([k], np.array(known[k]["vector"]) * known[k]["seconds"]) for k in anchors]
    unit = lambda v: v / (np.linalg.norm(v) or 1)
    limit = count or MAX_AUTO
    while len(groups) > 1:
        m = np.array([unit(g[1]) for g in groups])
        far = 1 - m @ m.T
        np.fill_diagonal(far, np.inf)
        i, j = sorted(divmod(int(far.argmin()), len(groups)))
        if len(groups) <= limit and (count or far[i, j] > same):
            break
        groups[i] = (groups[i][0] + groups[j][0], groups[i][1] + groups[j][1])
        del groups[j]
    if not count:
        seconds = lambda g: sum(voices[k]["seconds"] for k in g[0])
        big = [g for g in groups if seconds(g) >= MIN_PERSON]
        if big:
            for keys, v in [g for g in groups if seconds(g) < MIN_PERSON]:
                n = max(range(len(big)), key=lambda n: float(np.dot(unit(big[n][1]), unit(v))))
                big[n] = (big[n][0] + keys, big[n][1])
            groups = big
    out = {k: n for n, (keys, _) in enumerate(groups) for k in keys}
    for k in voices:
        if k not in out and groups:
            if k in known:
                out[k] = max(range(len(groups)), key=lambda n: float(np.dot(unit(groups[n][1]), known[k]["vector"])))
    return out


def gender_of(voices, keys):
    """Gộp xác suất nam/nữ của một người qua các đoạn, theo số giây đã nghe."""
    have = [voices[k] for k in keys if voices[k]["probs"]]
    heard = sum(v["heard"] for v in have)
    if heard < speakers.MIN_VOICE:
        return "Không rõ"
    p = sum(np.array(v["probs"]) * v["heard"] for v in have) / heard
    return ("Nam", "Nữ")[int(p.argmax())] if p.max() >= speakers.MIN_PROB else "Không rõ"


def rows_from(parts, count=0):
    """Ghép các part -> (ngôn ngữ, [[đầu, cuối, chữ có nhãn]], số người)."""
    parts = sorted(parts, key=lambda p: p["index"])
    words = [tuple(w) for p in parts for w in p["words"]]
    if not words:
        raise Fail("Không nghe thấy lời nói nên không tạo phụ đề")
    language = next(p["language"] for p in parts if p["words"])
    voices = {k: v for p in parts for k, v in p["voices"].items()}
    person = cluster(voices, count)
    turns = [(a, b, person[k]) for p in parts for a, b, k in p["turns"] if k in person]
    sex = {n: gender_of(voices, [k for k in person if person[k] == n]) for n in set(person.values())}
    items = speakers.units(words, language)
    who = speakers.smooth(items, [speakers.speaker_of(w, turns) for w in items])
    cues = speakers.retime(speakers.build_cues(items, who, language), [x for p in parts for x in p["onsets"]])
    number = {}
    for c in cues:
        s = c[3]
        if s is None:
            c[2] = "[Không rõ] " + c[2]
        else:
            c[2] = f"[{sex[s]} {number.setdefault(s, len(number) + 1)}] {c[2]}"
    return language, [c[:3] for c in speakers.no_overlap(cues)], len(number)


def merge(folder):
    parts = []
    for path in glob.glob(f"{folder}/**/part-*.json", recursive=True):
        with open(path, encoding="utf-8") as fh:
            parts.append(json.load(fh))
    if not parts or len(parts) != parts[0]["n"]:
        raise Fail("Thiếu đoạn, có job nghe bị lỗi")
    dash, vid, _ = open_video()
    count = int(dash.get(f"/api/draftreq?id={vid}").get("speakers") or 0)
    language, cues, people = rows_from(parts, count)
    spans = [s for p in parts for s in p["spans"]]
    doubt = autosub.unspoken([tuple(c) for c in cues], spans)
    print(f"Ngôn ngữ: {language}; {len(cues)} câu; {people} người; nghi không ai nói: {len(doubt)}")
    if os.environ.get("BENCH") == "1":   # số liệu để chỉnh ngưỡng tách người (chỉ con số)
        voices = {k: v for p in parts for k, v in p["voices"].items()}
        for same in (0.3, 0.4, 0.5, 0.6, 0.7):
            person = cluster(voices, 0, same)
            groups = [[k for k in person if person[k] == g] for g in sorted(set(person.values()))]
            print(f"ngưỡng {same}: " + "; ".join(f"{sum(voices[k]['seconds'] for k in g):.0f}s {gender_of(voices, g)}" for g in groups))
        print("Chạy đo thử: không lưu bản nháp")
        return
    dash.post("/api/draft", {"id": vid, "language": language, "raw": True,
                             "rows": [[round(a, 3), round(b, 3), t, t, int(i in doubt)] for i, (a, b, t) in enumerate(cues)]})
    print("Sub gốc đã sẵn để tải trong app")


if __name__ == "__main__":
    try:
        cmd = sys.argv[1]
        if cmd == "plan":
            plan()
        elif cmd == "listen":
            listen(int(sys.argv[2]), int(sys.argv[3]))
        else:
            merge(sys.argv[2])
    except Exception as e:  # noqa: BLE001 - không để traceback lộ link hay lời thoại
        print(f"::error::{e if type(e).__name__ == 'Fail' else type(e).__name__}")
        sys.exit(1)
