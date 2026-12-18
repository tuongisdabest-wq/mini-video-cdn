#!/usr/bin/env python3
"""Mã hóa lại sang H.264 (libx264) + AAC, HLS fMP4. Chỉ dùng khi fastcut.py không copy được hình.

Giữ nguyên: trần 1080p (theo cạnh ngắn), không upscale, giữ tỉ lệ khung hình, preset mặc định như cũ.
Mới: giữ MỌI luồng tiếng (AAC), phụ đề chữ -> WebVTT, ghi rõ LÝ DO phải mã hóa lại."""
import argparse, json, subprocess, sys
from pathlib import Path
from hls import (AUDIO_KBPS, BadInput, Unsuitable, check, describe, finalize, hls_run, main_video, probe,  # noqa: F401
                 tracks, duration_of, fps_of, SEG_TRY)

SEG = 6  # giây
# (tên, cạnh ngắn, CRF, maxrate kbps, audio kbps - chỉ để tương thích tên cũ)
LADDER = [("720p", 720, 21, 4000, 160), ("1080p", 1080, 21, 6500, 160)]


CAP_MBPS = 5.0   # trần bitrate xem (đường một job); cùng công thức với cách B trong chunkenc.py / seg_lab.py


def cap_kbps(cap_mbps=CAP_MBPS):
    """maxrate x264 từ trần Mbps của cả luồng: cap 5 -> 3840k."""
    return int(max(500, (cap_mbps - 0.2) / 1.25 * 1000))


def pick(short_side, max_height, keep=False, rate=None):
    """keep=True (đường một job): nguồn không cao hơn max_height thì GIỮ cỡ gốc, không ép về 720/1080
    (file 1920x800 giữ nguyên thay vì bị hạ xuống 720). rate = maxrate kbps; mặc định theo CAP_MBPS."""
    rate = rate or cap_kbps()
    if keep and short_side <= max_height:
        s = short_side - short_side % 2
        return [(f"{s}p", s, 21, rate, 160)]
    chosen = [r for r in LADDER if r[1] <= min(short_side, max_height)]
    if not chosen:  # video nhỏ hơn 720p: giữ cỡ gốc, không upscale
        s = short_side - short_side % 2
        chosen = [(f"{s}p", s, 21, 3000, 160)]
    return chosen


def why(info, max_height, forced):
    """Lý do phải mã hóa lại hình, để ghi vào log."""
    if forced:
        return forced
    try:
        check(info, max_height)
    except Unsuitable as e:
        return str(e)
    except BadInput as e:
        return str(e)
    return "fastcut đã thử nhưng ffmpeg lỗi khi copy (xem log bước trước), nên mã hóa lại để chắc chắn phát được"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input")
    ap.add_argument("outdir")
    ap.add_argument("--max-height", type=int, default=1080)
    ap.add_argument("--single", action="store_true", help="chỉ làm mức cao nhất")
    ap.add_argument("--cap-mbps", type=float, default=CAP_MBPS, help="trần bitrate cho --single (mặc định 5 Mbps)")
    ap.add_argument("--preset", default="fast", help="preset x264 (veryfast = nhanh hơn, file nặng hơn chút)")
    ap.add_argument("--reason", default="", help="lý do mã hóa lại (mặc định tự suy ra)")
    a = ap.parse_args()

    try:
        info = probe(a.input)
        duration = duration_of(info)
    except BadInput as e:
        print(f"::error title=File nguồn hỏng::{e}")
        sys.exit(f"File nguồn hỏng: {e}")
    video = main_video(info)
    if not video:
        sys.exit("File không có luồng video")
    out = Path(a.outdir)
    if out.exists() and any(out.iterdir()):
        sys.exit("Thư mục output phải trống")
    out.mkdir(parents=True, exist_ok=True)

    note = Path(a.outdir).parent / "fastcut_reason.txt"
    from_fastcut = note.read_text().strip() if note.exists() else ""
    note.unlink(missing_ok=True)
    forced = a.reason or ("" if a.single else "chế độ multi: luôn tạo nhiều mức chất lượng")
    if from_fastcut and a.single:
        forced = forced or f"fastcut không copy được: {from_fastcut}"
    reason = why(info, a.max_height, forced)
    audio, subs, skipped = tracks(info)
    ladder = pick(min(video["width"], video["height"]), a.max_height, keep=a.single, rate=cap_kbps(a.cap_mbps))
    if a.single:   # một mức: giữ cỡ gốc (nếu <= max_height), maxrate theo trần --cap-mbps
        ladder = [(n, sd, crf, min(r, cap_kbps(a.cap_mbps)), ab) for n, sd, crf, r, ab in ladder[-1:]]
    fps = fps_of(video) or 24.0
    print("== Quyết định xử lý (transcode) ==")
    print(f"  Hình: {video.get('codec_name')} {video.get('profile')} {video['width']}x{video['height']} "
          f"{video.get('pix_fmt')} -> MÃ HÓA LẠI sang H.264 (libx264, preset {a.preset}), "
          f"{', '.join(r[0] for r in ladder)}")
    print(f"  Lý do mã hóa lại: {reason}")
    print(f"::notice title=Mã hóa lại H.264::{reason}")
    describe(audio, subs, skipped)

    multi = len(ladder) > 1
    # Scale theo cạnh ngắn nên video quay dọc vẫn đúng; một lần giải mã cho mọi mức
    branches, chains, videos = [], [], []
    for i, (name, side, crf, maxrate, _abr) in enumerate(ladder):
        chains.append(f"[b{i}]scale=w='if(gt(iw,ih),-2,{side})':h='if(gt(iw,ih),{side},-2)',"
                      f"setsar=1,format=yuv420p[v{i}]")
        branches.append(f"[b{i}]")
        videos.append({"dir": f"video/{name}" if multi else "video", "map": f"[v{i}]",
                       "opts": [("c", "libx264"), ("crf", crf), ("maxrate", f"{maxrate}k"),
                                ("bufsize", f"{maxrate * 2}k")]})
    head = f"[0:{video['index']}]split={len(ladder)}{''.join(branches)}" if multi \
        else f"[0:{video['index']}]null[b0]"
    fc = ";".join([head] + chains)
    hls_run(a.input, out, SEG, videos, audio, filter_complex=fc,
            extra=["-preset", a.preset, "-profile:v", "high",
                   # keyframe cùng mốc ở mọi mức để đổi chất lượng mượt
                   "-force_key_frames", f"expr:gte(t,n_forced*{SEG})", "-sc_threshold", "0"])
    vdirs = [v["dir"] for v in reversed(videos)]   # mức cao nhất đứng đầu
    meta, _ = finalize(a.input, out, info, video, fps, vdirs, audio, subs, skipped, duration,
                       {"mode": "transcode", "segment": SEG,
                        "video": {"codec": "h264", "action": "encode", "reason": reason}})
    meta["renditions"] = [r[0] for r in ladder]
    (out.parent / "meta.json").write_text(json.dumps(meta))
    print(json.dumps(meta, ensure_ascii=False))


if __name__ == "__main__":
    main()
