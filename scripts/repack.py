#!/usr/bin/env python3
"""Đóng gói lại MỘT phim cũ, KHÔNG mã hóa lại và KHÔNG cần file gốc.

Đọc cây HLS cũ (master.m3u8, video/, audio/<x>/, subtitles/) rồi dùng ffmpeg -c copy để:
  - gộp tiếng vào mảnh hình (phim chỉ có 1 hình + 1 tiếng): một nửa số file, bớt request khi khởi động;
  - cắt lại mảnh ngắn hơn nếu mảnh cũ nặng hơn SEG_TARGET_BYTES (chỉ cắt được ở keyframe sẵn có).
Phụ đề giữ nguyên. Cái gì không hợp (nhiều tiếng, nhiều mức hình, đã gộp rồi, mốc thời gian lệch) thì
ném Skip: phim cũ được giữ nguyên.

  repack.py <thư mục hls cũ> <thư mục hls mới> [độ dài mảnh cũ]   mã thoát: 0 = xong, 10 = bỏ qua (Skip)
"""
import json, os, re, shutil, subprocess, sys
from pathlib import Path
from hls import MUX_AUDIO, NO_EDITLIST, first_is_keyframe, first_pts, fix_inits, pick_seg, read_playlist, run, stats

MAX_SKEW = 0.30      # giây: lệch mốc thời gian hình so với bản cũ (phụ đề dựa vào mốc này)
MAX_DUR_DIFF = 0.02  # lệch thời lượng tối đa so với bản cũ (2%)


class Skip(Exception):
    """Phim này không cần hoặc không thể đóng gói lại; giữ nguyên bản cũ."""


def parse_master(text):
    lines = text.splitlines()
    audio, variants, rest = [], [], []
    i = 0
    while i < len(lines):
        l = lines[i]
        if l.startswith("#EXT-X-MEDIA:") and "TYPE=AUDIO" in l:
            audio.append(l)
        elif l.startswith("#EXT-X-STREAM-INF:"):
            variants.append((l, lines[i + 1] if i + 1 < len(lines) else ""))
            i += 1
        else:
            rest.append(l)
        i += 1
    return audio, variants, rest


def attr(line, key):
    m = re.search(rf'(?<![-A-Z]){key}=("[^"]*"|[^,]*)', line)
    return m.group(1).strip('"') if m else None


def repack(old, out, old_seg=6):
    """Trả về dict cập nhật cho meta.json. Ném Skip nếu không làm được/không cần."""
    old, out = Path(old), Path(out)
    if not MUX_AUDIO:
        raise Skip("MUX_AUDIO=0: đang tắt gộp tiếng")
    master = (old / "master.m3u8").read_text()
    audio, variants, rest = parse_master(master)
    force = int(os.environ.get("HLS_SEG") or 0)   # 0001: ép mảnh ngắn, kể cả phim đã gộp tiếng
    muxed = not audio and len(variants) == 1
    if not audio and variants and not (force and muxed):
        raise Skip("phim đã gộp tiếng, không cần đóng gói lại")
    if force and int(old_seg or 6) <= force and len(audio) != 1:
        raise Skip(f"mảnh đã là {old_seg}s, không cần cắt lại")
    if not muxed and (len(audio) != 1 or len(variants) != 1):
        raise Skip(f"{len(audio)} luồng tiếng, {len(variants)} mức hình: chỉ gộp được phim 1 hình + 1 tiếng")
    vline, vuri = variants[0]
    vdir = Path(vuri).parent
    adir = vdir if muxed else Path(attr(audio[0], "URI")).parent
    for d in (vdir, adir):
        if not (old / d / "index.m3u8").exists():
            raise Skip(f"thiếu {d}/index.m3u8")
    vinit, vsegs = read_playlist(old / vdir)
    ainit, asegs = (None, []) if muxed else read_playlist(old / adir)
    if not vsegs or not (asegs or muxed) or not all(s[0].endswith(".m4s") for s in vsegs + asegs):
        raise Skip("không phải HLS fMP4 (.m4s)")
    vdur = sum(s[1] for s in vsegs)
    total = sum(s[2] for s in vsegs + asegs)
    avg = total / max(vdur, 1)
    seg = min(force or pick_seg(avg), int(old_seg or 6))   # chỉ rút ngắn, không kéo dài hơn mảnh cũ
    print(f"Phim cũ: {len(vsegs)} mảnh hình + {len(asegs)} mảnh tiếng, mảnh cũ {old_seg}s, "
          f"{avg * 8 / 1e6:.1f} Mbps -> mảnh mới {seg}s", flush=True)

    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    hevc = b"hvcC" in (old / vdir / vinit).read_bytes()
    # -copyts giữ nguyên mốc thời gian hình/tiếng như bản cũ (đã đo: lệch tối đa 0,7 ms, phụ đề vẫn khớp).
    # Cảnh báo "Packet duration" ở cuối mỗi mảnh khi đọc lại HLS là vô hại nên chỉ hiện từ mức lỗi trở lên.
    # hls_time trừ 0,1 s: keyframe cách nhau đúng 3,000 s hay bị tính 2,999 s do làm tròn mốc thời gian,
    # lỡ nhịp cắt và cả mảnh dài gấp đôi.
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-copyts",
           "-i", str(old / vdir / "index.m3u8"), *([] if muxed else ["-i", str(old / adir / "index.m3u8")]),
           "-map", "0:v:0", "-map", "0:a:0" if muxed else "1:a:0", "-c", "copy", *(["-tag:v", "hvc1"] if hevc else []),
           "-map_metadata", "-1", "-map_chapters", "-1",
           "-f", "hls", "-hls_time", f"{seg - 0.1:.1f}", "-hls_playlist_type", "vod", "-hls_segment_type", "fmp4", *NO_EDITLIST,
           "-hls_flags", "independent_segments", "-hls_fmp4_init_filename", "init.mp4",
           "-hls_segment_filename", f"{out}/%v/segment_%05d.m4s",
           "-var_stream_map", "v:0,a:0,name:video", f"{out}/%v/index.m3u8"]
    try:
        run(cmd)
        fix_inits(out, ["video"])
    except Exception as e:   # noqa: BLE001 - mọi lỗi đều giữ bản cũ
        shutil.rmtree(out, ignore_errors=True)
        raise Skip(f"ffmpeg không gộp được: {e}") from None

    # kiểm tra: đủ thời lượng, mốc thời gian không lệch, mảnh đầu là keyframe, mảnh dưới trần
    _, nsegs = read_playlist(out / "video")
    if not nsegs:
        shutil.rmtree(out, ignore_errors=True)
        raise Skip("không cắt ra được mảnh nào")
    if muxed and len(nsegs) <= len(vsegs):
        shutil.rmtree(out, ignore_errors=True)
        raise Skip("keyframe quá thưa, cắt lại không ngắn hơn được")
    ndur = sum(s[1] for s in nsegs)
    if abs(ndur - vdur) > max(1.0, vdur * MAX_DUR_DIFF):
        shutil.rmtree(out, ignore_errors=True)
        raise Skip(f"thời lượng lệch: cũ {vdur:.1f}s, mới {ndur:.1f}s")
    if not first_is_keyframe(out / "video" / "index.m3u8"):
        shutil.rmtree(out, ignore_errors=True)
        raise Skip("mảnh đầu không bắt đầu bằng keyframe")
    p_old, p_new = first_pts(old / vdir / "index.m3u8"), first_pts(out / "video" / "index.m3u8")
    if p_old is not None and p_new is not None and abs(p_old - p_new) > MAX_SKEW:
        shutil.rmtree(out, ignore_errors=True)
        raise Skip(f"mốc thời gian hình lệch {p_new - p_old:+.2f}s so với bản cũ (phụ đề sẽ lệch)")
    biggest = max(s[2] for s in nsegs)
    print(f"Mảnh mới: {len(nsegs)} mảnh, nặng nhất {biggest / 1e6:.1f} MB; mốc hình cũ {p_old} mới {p_new}", flush=True)

    # phụ đề giữ nguyên
    if (old / "subtitles").exists():
        shutil.copytree(old / "subtitles", out / "subtitles")

    # master mới: bỏ nhóm tiếng riêng, tính lại băng thông, giữ CODECS (có mp4a) và phụ đề
    st = stats(out / "video")
    new_v = vline
    new_v = re.sub(r',AUDIO="[^"]*"', "", new_v)
    new_v = re.sub(r"(?<![-A-Z])BANDWIDTH=\d+", f"BANDWIDTH={int(st['peak']) + 1}", new_v)
    new_v = re.sub(r"AVERAGE-BANDWIDTH=\d+", f"AVERAGE-BANDWIDTH={int(st['avg']) + 1}", new_v)
    if "mp4a" not in new_v:
        new_v = re.sub(r'CODECS="([^"]*)"', r'CODECS="\1,mp4a.40.2"', new_v)
    lines = [l for l in rest if l.strip()] + [new_v, "video/index.m3u8"]
    # giữ thứ tự: #EXTM3U trước, rồi các dòng khác (EXT-X-MEDIA phụ đề...), cuối cùng STREAM-INF
    head = [l for l in lines if l.startswith("#EXTM3U")]
    body = [l for l in lines if not l.startswith("#EXTM3U")]
    (out / "master.m3u8").write_text("\n".join(head + body) + "\n")

    size = sum(p.stat().st_size for p in out.rglob("*") if p.is_file())
    return {"muxed": True, "segment": seg, "bytes": size, "repacked": True}


def main():
    old, out = sys.argv[1], sys.argv[2]
    old_seg = int(sys.argv[3]) if len(sys.argv) > 3 else 6
    try:
        update = repack(old, out, old_seg)
    except Skip as e:
        print(f"::notice title=Bỏ qua, giữ bản cũ::{e}")
        sys.exit(10)
    print(json.dumps(update))


if __name__ == "__main__":
    main()
