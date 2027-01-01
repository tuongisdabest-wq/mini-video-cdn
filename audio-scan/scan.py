#!/usr/bin/env python3
"""Quét tiếng của một file/link bằng YAMNet, ghi mốc thời gian + nhãn + điểm.
Chỉ đọc luồng âm thanh (ffmpeg -vn). Dùng: AUDIO_URL=<link hoặc file> python scan.py
"""
import csv, json, os, subprocess, sys
import numpy as np

RATE, HOP, WIN = 16000, 7680, 15360      # YAMNet: cửa sổ 0,96 s, bước 0,48 s
FRAMES = 125                             # mỗi lượt 60 s
GROUPS = {
    "tho":      ["Breathing", "Gasp", "Pant", "Sigh"],
    "ren":      ["Wail, moan", "Groan", "Whimper"],
    "la":       ["Screaming", "Shout"],
    "va_cham":  ["Slap, smack"],
    "thi_tham": ["Whispering"],
    "noi":      ["Speech"],
    "cuoi":     ["Giggle"],
}
MIN_SCORE = float(os.environ.get("MIN_SCORE", "0.2"))


def blocks(src):
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-i", src, "-vn",
           "-ac", "1", "-ar", str(RATE), "-f", "f32le", "pipe:1"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    step, need = FRAMES * HOP, FRAMES * HOP + WIN - HOP
    buf = np.zeros(0, np.float32)
    while True:
        raw = p.stdout.read(step * 4)
        buf = np.concatenate([buf, np.frombuffer(raw[:len(raw) // 4 * 4], np.float32)])
        while len(buf) >= need:
            yield buf[:need], FRAMES
            buf = buf[step:]
        if not raw:
            break
    if len(buf):
        yield buf, int(np.ceil(len(buf) / HOP))
    if p.wait() != 0:
        # không in link ra log
        sys.exit("ffmpeg lỗi: không đọc được nguồn (kiểm tra link, quyền truy cập, có luồng tiếng không)")


def segments(scores, names):
    """scores: [số khung, số lớp] -> các đoạn liền nhau theo nhóm."""
    missing = [n for g in GROUPS.values() for n in g if n not in names]
    if missing:
        sys.exit(f"Mô hình không có nhãn: {missing}")
    out = []
    for group, labels in GROUPS.items():
        s = scores[:, [names.index(n) for n in labels]].max(axis=1)
        start = None
        for i in range(len(s) + 1):
            on = i < len(s) and s[i] >= MIN_SCORE
            if on and start is None:
                start = i
            elif not on and start is not None:
                out.append({"start": round(start * HOP / RATE, 2),
                            "end": round(((i - 1) * HOP + WIN) / RATE, 2),
                            "label": group,
                            "score": round(float(s[start:i].max()), 2)})
                start = None
    return sorted(out, key=lambda x: (x["start"], x["label"]))


def clock(t):
    return f"{int(t // 3600):02d}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"


def main():
    src = os.environ.get("AUDIO_URL", "").strip()
    if not src:
        sys.exit("Thiếu AUDIO_URL")
    import tensorflow_hub as hub
    model = hub.load("https://tfhub.dev/google/yamnet/1")
    with open(model.class_map_path().numpy().decode()) as f:
        names = [r["display_name"] for r in csv.DictReader(f)]
    parts, levels = [], []
    for wave, n in blocks(src):
        scores = model(wave)[0].numpy()[:n]
        parts.append(scores)
        for i in range(len(scores)):
            x = wave[i * HOP:i * HOP + WIN]
            rms = float(np.sqrt(np.mean(x ** 2))) if len(x) else 0.0
            levels.append(round(20 * np.log10(rms + 1e-9), 1))
    if not parts:
        sys.exit("Không có dữ liệu âm thanh")
    segs = segments(np.concatenate(parts), names)
    for s in segs:
        i = int(s["start"] * RATE // HOP)
        j = max(i + 1, int(s["end"] * RATE // HOP) - 1)
        s["db"] = round(float(np.mean(levels[i:j])), 1)
    os.makedirs("out", exist_ok=True)
    with open("out/marks.json", "w") as f:
        json.dump({"version": 1, "segments": segs}, f, ensure_ascii=False)
    with open("out/scan.log", "w") as f:
        for s in segs:
            f.write(f"{clock(s['start'])} - {clock(s['end'])}  {s['label']:<9} "
                    f"{s['score']:.2f}  {s['db']} dB\n")
    print(f"Xong: {len(segs)} đoạn. Xem out/scan.log và out/marks.json")


if __name__ == "__main__":
    main()
