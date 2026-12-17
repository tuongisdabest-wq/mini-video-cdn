#!/usr/bin/env python3
"""HLS Segment Lab - Giai đoạn 1 (chạy riêng, KHÔNG đụng pipeline/CDN production).

  python seg_lab.py <file | URL> [--out lab_out] [--target 2] [--cap-mbps 8] [--modes A,B]

Làm 3 việc:
  1. ĐO bitrate nguồn: trung bình, đỉnh theo cửa sổ 2s, khoảng cách keyframe (GOP).
  2. Cắt thử hai cách, mỗi cách một thư mục riêng:
       A = remux/stream copy, mảnh căn theo keyframe sẵn có (không encode lại)
       B = encode lại H.264, ép keyframe mỗi <target>s, giới hạn bitrate bằng maxrate/bufsize
  3. ĐO output thật từng mảnh (từ playlist + kích thước file) và in bảng A/B + khuyến nghị.

Chỉ dùng thư viện chuẩn + ffmpeg/ffprobe. Chỉ đọc nguồn, không ghi đè/xóa gì ngoài thư mục --out.
"""
import argparse, csv, io, ipaddress, json, re, shutil, socket, statistics, subprocess, sys, time
from pathlib import Path
from urllib.parse import urlparse


# ----------------------------------------------------------------------------- an toàn nguồn
def check_source(src):
    """Chặn mạng nội bộ (SSRF) khi nguồn là URL."""
    if not re.match(r"^https?://", src, re.I):
        if not Path(src).is_file():
            sys.exit(f"Không thấy file: {src}")
        return
    host = urlparse(src).hostname
    if not host:
        sys.exit("URL không hợp lệ")
    for fam, _, _, _, sa in socket.getaddrinfo(host, None):
        ip = ipaddress.ip_address(sa[0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            sys.exit(f"Chặn: {host} trỏ vào mạng nội bộ/riêng ({ip})")


def sh(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


# ----------------------------------------------------------------------------- đo nguồn
def probe_source(src):
    r = sh(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", src])
    if r.returncode:
        sys.exit("ffprobe không đọc được nguồn: " + r.stderr.strip()[:300])
    info = json.loads(r.stdout)
    v = next((s for s in info["streams"] if s["codec_type"] == "video"
              and not (s.get("disposition") or {}).get("attached_pic")), None)
    if not v:
        sys.exit("Nguồn không có luồng video")
    audio = [s for s in info["streams"] if s["codec_type"] == "audio"]
    return info, v, audio


def video_packets(src):
    """[(pts_giây, byte, là_keyframe)] của luồng hình, sắp theo thời gian."""
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "packet=pts_time,dts_time,size,flags", "-of", "csv=p=0", src],
                       capture_output=True, text=True)
    pk = []
    for row in csv.reader(io.StringIO(r.stdout)):
        if len(row) < 4:
            continue
        t = row[0] if row[0] not in ("", "N/A") else row[1]
        try:
            pk.append((float(t), int(row[2]), "K" in row[3]))
        except ValueError:
            pass
    pk.sort()
    return pk


def window_stats(pk, win):
    """Bitrate Mbps của từng cửa sổ <win> giây (chỉ phần hình)."""
    if not pk:
        return []
    t0, buckets = pk[0][0], {}
    for t, size, _ in pk:
        buckets[int((t - t0) // win)] = buckets.get(int((t - t0) // win), 0) + size
    return [b * 8 / win / 1e6 for _, b in sorted(buckets.items())]


def pct(vals, p):
    if not vals:
        return 0.0
    s = sorted(vals)
    return s[min(len(s) - 1, int(len(s) * p / 100))]


def source_report(src, win):
    info, v, audio = probe_source(src)
    dur = float(info["format"].get("duration") or 0)
    pk = video_packets(src)
    vbytes = sum(p[1] for p in pk)
    span = (pk[-1][0] - pk[0][0]) if len(pk) > 1 else dur
    keys = [p[0] for p in pk if p[2]]
    gops = [b - a for a, b in zip(keys, keys[1:])]
    w = window_stats(pk, win)
    fbytes = int(info["format"].get("size") or 0)
    rep = {
        "codec": v.get("codec_name"), "profile": v.get("profile"), "pix_fmt": v.get("pix_fmt"),
        "size": f"{v.get('width')}x{v.get('height')}", "fps": v.get("avg_frame_rate"),
        "duration_s": round(dur, 1),
        "container_avg_mbps": round(fbytes * 8 / dur / 1e6, 2) if dur and fbytes else None,
        "video_avg_mbps": round(vbytes * 8 / max(span, 1) / 1e6, 2),
        f"video_peak_{win:g}s_mbps": round(max(w), 2) if w else None,
        f"video_p95_{win:g}s_mbps": round(pct(w, 95), 2),
        "audio": [f"{a.get('codec_name')} {a.get('channels')}ch {int(a.get('bit_rate') or 0)//1000}k" for a in audio],
        "keyframes": len(keys),
        "gop_min_s": round(min(gops), 2) if gops else None,
        "gop_avg_s": round(statistics.mean(gops), 2) if gops else None,
        "gop_max_s": round(max(gops), 2) if gops else None,
    }
    return rep, v, audio, gops


# ----------------------------------------------------------------------------- cắt
def hls_cmd(src, outdir, target, vopts, aopts):
    return (["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-i", src,
             "-map", "0:v:0", "-map", "0:a:0?", "-map_metadata", "-1", "-map_chapters", "-1", "-sn"]
            + vopts + aopts +
            ["-f", "hls", "-hls_time", str(target), "-hls_playlist_type", "vod",
             "-hls_segment_type", "fmp4", "-hls_flags", "independent_segments",
             "-hls_fmp4_init_filename", "init.mp4",
             "-hls_segment_filename", str(outdir / "segment_%05d.m4s"), str(outdir / "index.m3u8")])


def run_mode(mode, src, root, target, cap, v, audio):
    out = root / f"mode_{mode}_{target:g}s"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    aac_ok = audio and audio[0].get("codec_name") == "aac" and int(audio[0].get("channels") or 2) <= 2
    aopts = [] if not audio else (["-c:a", "copy"] if aac_ok else
                                  ["-c:a", "aac", "-b:a", "128k", "-ac", "2", "-ar", "48000"])
    if mode == "A":
        vopts = ["-c:v", "copy"] + (["-tag:v", "hvc1"] if v.get("codec_name") == "hevc" else [])
        note = "stream copy, cắt theo keyframe có sẵn"
    else:
        h = int(v.get("height") or 1080)
        vf = ["-vf", "scale=-2:1080,format=yuv420p"] if h > 1080 else ["-vf", "format=yuv420p"]
        # VBV: trong cửa sổ T giây, hình tối đa ~ maxrate*T + bufsize. Với mảnh 2s và bufsize = 0,5s*maxrate
        # thì mảnh <= ~1,25*maxrate. Trừ ~0,2 Mbps cho tiếng + overhead mp4 để cả mảnh vẫn dưới trần.
        maxr = int(max(500, (cap - 0.2) / 1.25 * 1000))
        vopts = ["-c:v", "libx264", "-preset", "veryfast", "-profile:v", "high", "-crf", "20",
                 "-maxrate", f"{maxr}k", "-bufsize", f"{maxr // 2}k",
                 "-force_key_frames", f"expr:gte(t,n_forced*{target})", "-sc_threshold", "0"] + vf
        note = f"encode lại x264 veryfast CRF20, maxrate {maxr}k, bufsize {maxr // 2}k, keyframe mỗi {target:g}s (mục tiêu mảnh <= {cap:g} Mbps)"
    t0 = time.time()
    r = sh(hls_cmd(src, out, target, vopts, aopts))
    elapsed = time.time() - t0
    if r.returncode:
        return {"mode": mode, "error": r.stderr.strip()[-400:]}
    return {"mode": mode, "dir": str(out), "note": note, "process_s": round(elapsed, 1)}


# ----------------------------------------------------------------------------- đo output
def read_playlist(d):
    segs, dur = [], None
    for line in (d / "index.m3u8").read_text().splitlines():
        if line.startswith("#EXTINF:"):
            dur = float(line[8:].split(",")[0])
        elif line and not line.startswith("#"):
            segs.append((line, dur, (d / line).stat().st_size))
    return segs


def decodable_sample(d, segs, n=20):
    """Ghép init.mp4 + mảnh, kiểm tra mảnh bắt đầu bằng keyframe và giải mã sạch (lấy mẫu n mảnh)."""
    if not segs:
        return 0, 0, 0, 0
    step = max(1, len(segs) // n)
    chosen = segs[::step][:n]
    bad_key = bad_dec = ts_warn = 0
    tmp = d / "_chk.mp4"
    for name, _, _ in chosen:
        with open(tmp, "wb") as o:
            o.write((d / "init.mp4").read_bytes())
            o.write((d / name).read_bytes())
        k = sh(["ffprobe", "-v", "error", "-select_streams", "v:0", "-read_intervals", "%+#1",
                "-show_entries", "packet=flags", "-of", "csv=p=0", str(tmp)])
        if not k.stdout.strip().startswith("K"):
            bad_key += 1
        dec = sh(["ffmpeg", "-v", "error", "-nostdin", "-i", str(tmp), "-map", "0:v:0", "-f", "null", "-"])
        errs = [l for l in dec.stderr.splitlines() if l.strip()]
        ts = [l for l in errs if "non monotonically increasing dts" in l]
        ts_warn += bool(ts)
        if dec.returncode or len(errs) > len(ts):   # chỉ tính lỗi giải mã thật, cảnh báo dts tách riêng
            bad_dec += 1
    tmp.unlink(missing_ok=True)
    return len(chosen), bad_key, bad_dec, ts_warn


def measure(res, cap, target):
    d = Path(res["dir"])
    segs = read_playlist(d)
    stat = segs[:-1] if len(segs) > 1 and segs[-1][1] < 0.5 * target else segs   # mảnh đuôi quá ngắn làm sai số đo
    sizes = [s[2] for s in stat]
    durs = [s[1] for s in stat]
    mbps = [s[2] * 8 / s[1] / 1e6 for s in stat if s[1]]
    n_chk, bad_key, bad_dec, ts_warn = decodable_sample(d, segs)
    res.update({
        "segments": len(segs), "tail_skipped": len(segs) - len(stat),
        "total_mb": round((sum(sizes) + (d / "init.mp4").stat().st_size) / 1e6, 1),
        "seg_kb_avg": round(statistics.mean(sizes) / 1e3) if sizes else 0,
        "seg_kb_max": round(max(sizes) / 1e3) if sizes else 0,
        "dur_min": round(min(durs), 2), "dur_avg": round(statistics.mean(durs), 2), "dur_max": round(max(durs), 2),
        "within_target_pct": round(100 * sum(abs(x - target) <= 0.35 * target for x in durs) / len(durs)),
        "avg_mbps": round(statistics.mean(mbps), 2), "p95_mbps": round(pct(mbps, 95), 2),
        "peak_mbps": round(max(mbps), 2),
        "segs_over_cap": sum(m > cap for m in mbps), "segs_over_cap_pct": round(100 * sum(m > cap for m in mbps) / len(mbps), 1),
        "checked": n_chk, "no_keyframe_start": bad_key, "decode_errors": bad_dec, "dts_warnings": ts_warn,
    })
    return res


# ----------------------------------------------------------------------------- báo cáo
def verdict(src_rep, results, cap, win):
    peak = src_rep.get(f"video_peak_{win:g}s_mbps") or 0
    a = next((r for r in results if r["mode"] == "A" and "error" not in r), None)
    b = next((r for r in results if r["mode"] == "B" and "error" not in r), None)
    lines = []
    if a:
        if a["dur_max"] > 1.5 * 2:
            lines.append(f"A: GOP nguồn dài (max {src_rep['gop_max_s']}s) nên mảnh thực tế tới {a['dur_max']}s, "
                         "không còn là 2s thật.")
        if a["peak_mbps"] > cap:
            lines.append(f"A: {a['segs_over_cap']} mảnh ({a['segs_over_cap_pct']}%) vượt {cap:g} Mbps, đỉnh {a['peak_mbps']} Mbps "
                         "-> dễ giật trên CDN yếu. Remux KHÔNG giảm được bitrate.")
        else:
            lines.append(f"A: mọi mảnh ≤ {cap:g} Mbps (đỉnh {a['peak_mbps']}) -> remux là đủ, không cần encode lại.")
        if a["no_keyframe_start"] or a["decode_errors"]:
            lines.append(f"A: CẢNH BÁO {a['no_keyframe_start']} mảnh không bắt đầu bằng keyframe, "
                         f"{a['decode_errors']} mảnh lỗi giải mã (trên {a['checked']} mảnh lấy mẫu).")
    if b:
        lines.append(f"B: {b['segments']} mảnh, {b['within_target_pct']}% đúng ~2s, đỉnh {b['peak_mbps']} Mbps, "
                     f"tốn {b['process_s']}s xử lý, dung lượng {b['total_mb']} MB.")
    if a and b and a["peak_mbps"] <= cap:
        lines.append("=> Đề xuất: giữ A (remux), nhưng chỉ khi GOP nguồn ≈ 2s.")
    elif b:
        lines.append(f"=> Đề xuất: dùng B cho phim vượt trần {cap:g} Mbps; phim dưới trần cứ remux (A)."
                     + ("" if b["peak_mbps"] <= cap else f" Lưu ý B vẫn có {b['segs_over_cap']} mảnh > {cap:g}M: hạ --cap-mbps hoặc dùng thang nhiều mức."))
    lines.append("(Đây mới là số đo cục bộ. Quyết định cuối cần đo phát thật qua CDN nhiều lượt, xem cdn_test.py.)")
    return lines


def table(src_rep, results, cap, win):
    keys = [("segments", "Số mảnh"), ("dur_min", "Ngắn nhất / dài nhất (s)"), ("dur_avg", "Trung bình (s)"),
            ("within_target_pct", "% mảnh ~2s"), ("seg_kb_avg", "KB/mảnh TB"), ("seg_kb_max", "KB/mảnh max"),
            ("avg_mbps", "Mbps TB"), ("p95_mbps", "Mbps p95"), ("peak_mbps", "Mbps đỉnh"),
            ("segs_over_cap_pct", f"% mảnh > {cap:g}M"), ("total_mb", "Tổng MB"), ("process_s", "Xử lý (s)"),
            ("no_keyframe_start", "Mảnh không bắt đầu keyframe"), ("decode_errors", "Mảnh lỗi giải mã"),
            ("dts_warnings", "Mảnh có cảnh báo dts (nhẹ)")]
    ok = [r for r in results if "error" not in r]
    out = ["| Chỉ số | " + " | ".join(f"Cách {r['mode']}" for r in ok) + " |", "|---|" + "---|" * len(ok)]
    for k, lab in keys:
        cells = []
        for r in ok:
            val = r.get(k)
            if k == "dur_min":
                val = f"{r['dur_min']} / {r['dur_max']}"
            cells.append(str(val))
        out.append(f"| {lab} | " + " | ".join(cells) + " |")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source")
    ap.add_argument("--out", default="lab_out")
    ap.add_argument("--target", type=float, default=2.0)
    ap.add_argument("--cap-mbps", type=float, default=8.0, help="trần bitrate muốn giữ (CDN chạy tốt dưới ~10 Mbps)")
    ap.add_argument("--modes", default="A,B")
    a = ap.parse_args()

    check_source(a.source)
    root = Path(a.out)
    root.mkdir(parents=True, exist_ok=True)

    print("== 1. ĐO NGUỒN ==", flush=True)
    rep, v, audio, gops = source_report(a.source, a.target)
    for k, val in rep.items():
        print(f"  {k}: {val}")
    peak = rep.get(f"video_peak_{a.target:g}s_mbps") or 0
    if peak > a.cap_mbps:
        print(f"  !! Đỉnh {peak} Mbps vượt trần {a.cap_mbps:g} Mbps -> remux không đủ, cần B để giảm bitrate")

    results = []
    for m in a.modes.upper().split(","):
        m = m.strip()
        if m not in ("A", "B"):
            continue
        print(f"\n== 2{m}. CẮT CÁCH {m} ==", flush=True)
        res = run_mode(m, a.source, root, a.target, a.cap_mbps, v, audio)
        if "error" in res:
            print("  LỖI:", res["error"])
        else:
            measure(res, a.cap_mbps, a.target)
            print(f"  {res['note']} -> {res['segments']} mảnh, {res['process_s']}s")
        results.append(res)

    md = ["# HLS Segment Lab - báo cáo", "", "## Nguồn", "```", json.dumps(rep, ensure_ascii=False, indent=1), "```",
          "", "## So sánh A/B", "", table(rep, results, a.cap_mbps, a.target), "", "## Kết luận sơ bộ", ""]
    md += [f"- {l}" for l in verdict(rep, results, a.cap_mbps, a.target)]
    (root / "report.md").write_text("\n".join(md) + "\n")
    (root / "report.json").write_text(json.dumps({"source": rep, "results": results,
                                                  "verdict": verdict(rep, results, a.cap_mbps, a.target)}, ensure_ascii=False, indent=1))
    print("\n" + "\n".join(md[md.index("## So sánh A/B"):]))
    print(f"\nĐã ghi {root}/report.md và report.json. Output thử nằm trong {root}/mode_*; production không bị đổi.")


if __name__ == "__main__":
    main()
