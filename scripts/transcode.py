#!/usr/bin/env python3
"""Mã hóa lại sang H.264 8-bit (libx264, mặc định) hoặc H.265 10-bit (libx265, khi VCODEC=h265) + AAC, HLS fMP4. Dùng khi fastcut.py không copy được hình, hình nặng hơn trần Mbps hoặc nguồn cao hơn 1080p.

Giữ nguyên: trần 1080p (theo cạnh ngắn), không upscale, giữ tỉ lệ khung hình, preset mặc định như cũ.
Mới: giữ MỌI luồng tiếng (AAC), phụ đề chữ -> WebVTT, ghi rõ LÝ DO phải mã hóa lại."""
import argparse, json, os, subprocess, sys
from pathlib import Path
from hls import (AUDIO_KBPS, BadInput, Unsuitable, check, describe, finalize, hls_run, main_video, probe,  # noqa: F401
                 tracks, duration_of, fps_of, SEG_TRY)

SEG = int(os.environ.get("HLS_SEG") or 6)  # giây
MAX_SIDE = 1080   # trần cố định theo cạnh ngắn; nguồn nhỏ hơn giữ nguyên cỡ gốc, không upscale
CAP_MBPS = 16.0   # ngưỡng copy: hình nặng hơn mức này mới mã hóa lại
CRF = 21
MAX_KBPS = 15000  # trần hình khi mã hóa lại


def cap_kbps(cap_mbps=CAP_MBPS):
    """maxrate hình khi mã hóa lại: thấp hơn ngưỡng 1 Mbps, tối đa 15 Mbps (cap 16 -> 15000k). Ngưỡng nhỏ (<8) giữ công thức cũ."""
    if cap_mbps < 8:
        return int(max(500, (cap_mbps - 0.2) / 1.25 * 1000))
    return int(min(MAX_KBPS, (cap_mbps - 1) * 1000))


def video_codec(env=os.environ):
    """Codec khi PHẢI mã hóa lại: h264 (mặc định) hoặc h265 (chỉ khi chọn, biến VCODEC của workflow)."""
    return "h265" if (env.get("VCODEC") or "").strip().lower() in ("h265", "hevc") else "h264"


def codec_label(codec=None):
    return "H.265 10-bit (libx265)" if (codec or video_codec()) == "h265" else "H.264 8-bit (libx264)"


def meta_codec(codec=None):
    """Tên codec ghi vào meta.json (theo kiểu ffprobe)."""
    return "hevc" if (codec or video_codec()) == "h265" else "h264"


def pix_fmt(codec=None):
    return "yuv420p10le" if (codec or video_codec()) == "h265" else "yuv420p"


def warn_hdr(video, codec=None):
    """Nguồn HDR ra H.264 8-bit (không tone map) dễ nhạt màu: chỉ cảnh báo, không tự đổi codec."""
    if (codec or video_codec()) == "h264" and video.get("color_transfer") in ("smpte2084", "arib-std-b67"):
        print("::warning title=Nguồn HDR::Đang mã hóa H.264 8-bit nên màu có thể bị nhạt. Muốn giữ HDR thì chọn codec H.265.")


def video_opts(rate_kbps=None, crf=CRF, bitrate=False, codec=None):
    """Tùy chọn bộ mã hóa hình, dùng chung cho một job và cho từng đoạn chia máy. GOP đóng để cắt/nối được."""
    rate = [("b", f"{rate_kbps}k"), ("maxrate", f"{rate_kbps * 3 // 2}k"), ("bufsize", f"{rate_kbps * 3}k")] if bitrate \
        else [("crf", crf), ("maxrate", f"{rate_kbps}k"), ("bufsize", f"{rate_kbps}k")]
    if (codec or video_codec()) == "h265":
        return [("c", "libx265"), *rate, ("profile", "main10"), ("tag", "hvc1"), ("forced-idr", 1),
                ("x265-params", "open-gop=0:scenecut=0:log-level=warning")]
    return [("c", "libx264"), *rate, ("profile", "high"), ("forced-idr", 1), ("x264-params", "open-gop=0:scenecut=0")]


def pick(short_side, rate=None):
    """Một mức duy nhất: giữ cỡ gốc nếu cạnh ngắn không cao hơn MAX_SIDE, ngược lại hạ xuống MAX_SIDE.
    (name, cạnh ngắn, CRF, maxrate kbps, audio kbps - chỉ để tương thích tên cũ). rate mặc định theo CAP_MBPS."""
    s = min(short_side, MAX_SIDE)
    s -= s % 2
    return [(f"{s}p", s, CRF, rate or cap_kbps(), 160)]


def why(info, forced, path=None, cap_mbps=CAP_MBPS):
    """Lý do phải mã hóa lại hình, để ghi vào log."""
    if forced:
        return forced
    try:
        check(info, MAX_SIDE)
    except Unsuitable as e:
        return str(e)
    except BadInput as e:
        return str(e)
    if path:
        from smartroute import video_mbps   # nhập muộn: smartroute chỉ cần hls
        v = main_video(info)
        mbps = video_mbps(info, v, duration_of(info), path)
        if mbps > cap_mbps:
            return f"hình {mbps:.1f} Mbps nặng hơn trần {cap_mbps:g} Mbps, mã hóa lại xuống trần này"
    return "fastcut đã thử nhưng ffmpeg lỗi khi copy (xem log bước trước), nên mã hóa lại để chắc chắn phát được"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input")
    ap.add_argument("outdir")
    ap.add_argument("--cap-mbps", default=CAP_MBPS, help="ngưỡng bitrate hình (mặc định 16 Mbps)")
    ap.add_argument("--preset", default="fast", help="preset x265 (veryfast = nhanh hơn, file nặng hơn chút)")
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
    forced = a.reason
    if from_fastcut:
        forced = forced or f"fastcut không copy được: {from_fastcut}"
    keep = a.cap_mbps == "source"   # giữ bitrate gốc: mã hóa theo bitrate hình của nguồn
    if keep:
        from smartroute import video_mbps
        cap = video_mbps(info, video, float(info["format"]["duration"]), a.input)
    else:
        cap = float(a.cap_mbps)
    reason = why(info, forced, a.input, cap)
    audio, subs, skipped = tracks(info)
    ladder = pick(min(video["width"], video["height"]), rate=int(cap * 1000) if keep else cap_kbps(cap))   # một mức, maxrate theo --cap-mbps
    fps = fps_of(video) or 24.0
    print("== Quyết định xử lý (transcode) ==")
    print(f"  Hình: {video.get('codec_name')} {video.get('profile')} {video['width']}x{video['height']} "
          f"{video.get('pix_fmt')} -> MÃ HÓA LẠI sang {codec_label()}, preset {a.preset}, "
          f"{', '.join(r[0] for r in ladder)}")
    print(f"  Lý do mã hóa lại: {reason}")
    print(f"::notice title=Mã hóa lại {'H.265' if video_codec() == 'h265' else 'H.264'}::{reason}")
    warn_hdr(video)
    describe(audio, subs, skipped)

    # Scale theo cạnh ngắn nên video quay dọc vẫn đúng
    branches, chains, videos = [], [], []
    for i, (name, side, crf, maxrate, _abr) in enumerate(ladder):
        chains.append(f"[b{i}]scale=w='if(gt(iw,ih),-2,{side})':h='if(gt(iw,ih),{side},-2)',"
                      f"setsar=1,format={pix_fmt()}[v{i}]")
        branches.append(f"[b{i}]")
        videos.append({"dir": "video", "map": f"[v{i}]", "opts": video_opts(maxrate, crf, bitrate=keep)})
    head = f"[0:{video['index']}]null[b0]"
    fc = ";".join([head] + chains)
    hls_run(a.input, out, SEG, videos, audio, filter_complex=fc,
            extra=["-preset", a.preset,
                   # keyframe cùng mốc ở mọi mức để đổi chất lượng mượt
                   "-force_key_frames", f"expr:gte(t,n_forced*{SEG})"])
    vdirs = [v["dir"] for v in reversed(videos)]   # mức cao nhất đứng đầu
    meta, _ = finalize(a.input, out, info, video, fps, vdirs, audio, subs, skipped, duration,
                       {"mode": "transcode", "segment": SEG,
                        "video": {"codec": meta_codec(), "action": "encode", "reason": reason}})
    meta["renditions"] = [r[0] for r in ladder]
    (out.parent / "meta.json").write_text(json.dumps(meta))
    print(json.dumps(meta, ensure_ascii=False))


if __name__ == "__main__":
    main()
