#!/usr/bin/env python3
"""HLS Segment Lab - Giai đoạn 1 (chạy riêng, KHÔNG đụng pipeline/CDN production).

  python seg_lab.py <file | URL> [--out lab_out] [--target 2] [--cap-mbps 8] [--modes A,B] [--seq N | --id cuta-001]

Làm 4 việc:
  1. ĐO bitrate nguồn: trung bình, đỉnh theo cửa sổ 2s, khoảng cách keyframe (GOP).
  2. Cắt thử hai cách, mỗi cách một thư mục riêng:
       A = remux/stream copy, mảnh căn theo keyframe sẵn có (không encode lại)
       B = encode lại H.264, ép keyframe mỗi <target>s, giới hạn bitrate bằng maxrate/bufsize
  3. ĐO output thật từng mảnh (từ playlist + kích thước file) và in bảng A/B + khuyến nghị.
  4. Mỗi cách xuất ra ĐÚNG cấu trúc HLS của phim thường (master.m3u8, video/index.m3u8, init.mp4, meta.json)
     nên phát được như HLS bình thường và đăng được qua pipeline. Tên: cuta-NNN (cách A), cutb-NNN (cách B);
     NNN tăng theo từng lần test (--seq). Mỗi cách có một log JSON <id>.build.json (bitrate, từng mảnh, tua cục bộ).

Chỉ dùng thư viện chuẩn + ffmpeg/ffprobe. Chỉ đọc nguồn, không ghi đè/xóa gì ngoài thư mục --out.
"""
import argparse, csv, io, ipaddress, json, os, random, re, shutil, socket, statistics, subprocess, sys, time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hls   # dùng lại finalize/Track của pipeline để ra đúng cấu trúc HLS

LOG_SCHEMA = "vcdn-cutlog/1"
PAGES_LIMIT = 24 * 1024 * 1024   # Cloudflare Pages: file dưới 25 MiB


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
def cut_id(mode, seq):
    return f"cut{mode.lower()}-{seq:03d}"


def parse_id(cid):
    m = re.fullmatch(r"cut([ab])-(\d{3,})", cid or "")
    if not m:
        sys.exit(f"--id phải có dạng cuta-001 hoặc cutb-001, nhận được '{cid}'")
    return m[1].upper(), int(m[2])


def next_local_seq(root):
    """Chạy tay (không có CI): đếm theo file .seq trong thư mục --out."""
    f = root / ".seq"
    n = int(f.read_text().strip() or 0) + 1 if f.exists() else 1
    f.write_text(str(n))
    return n


def hls_cmd(src, vdir, target, vopts, aopts):
    """Một lần ffmpeg: hình + tiếng gộp chung trong mảnh fMP4, ghi thẳng vào <hls>/video/ như pipeline."""
    return (["ffmpeg", "-hide_banner", "-loglevel", "warning", "-nostdin", "-y", "-i", src,
             "-map", "0:v:0", "-map", "0:a:0?", "-map_metadata", "-1", "-map_chapters", "-1", "-sn"]
            + vopts + aopts +
            ["-f", "hls", "-hls_time", str(target), "-hls_playlist_type", "vod",
             "-hls_segment_type", "fmp4", *hls.NO_EDITLIST, "-hls_flags", "independent_segments",
             "-hls_fmp4_init_filename", "init.mp4",
             "-hls_segment_filename", str(vdir / "segment_%05d.m4s"), str(vdir / "index.m3u8")])


def ffmpeg_version():
    r = sh(["ffmpeg", "-version"])
    return (r.stdout.splitlines() or [""])[0][:80]


def audio_track(audio, aac_ok):
    """Track giả lập như hls.tracks() để finalize() ghi meta + CODECS; tiếng luôn gộp trong mảnh hình."""
    if not audio:
        return []
    a = audio[0]
    ch = int(a.get("channels") or 2)
    t = hls.Track("audio", a["index"], a.get("codec_name") or "aac", hls.lang_code({k.lower(): v for k, v in (a.get("tags") or {}).items()}),
                  "Âm thanh", "audio/a1", default=True, channels=ch)
    t.action = "copy" if aac_ok else "aac"
    t.note = "AAC copy" if aac_ok else f"{t.codec} -> AAC stereo 128k"
    return [t]


def run_mode(mode, src, root, target, cap, info, v, audio, cid):
    """Cắt một cách vào <root>/<cid>/hls (cấu trúc y hệt phim thường). Trả về dict kết quả, lỗi thì có 'error'."""
    base = root / cid
    shutil.rmtree(base, ignore_errors=True)
    out = base / "hls"
    vdir = out / "video"
    vdir.mkdir(parents=True)
    aac_ok = bool(audio) and audio[0].get("codec_name") == "aac" and int(audio[0].get("channels") or 2) <= 2 \
        and audio[0].get("profile") == "LC"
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
    cmd = hls_cmd(src, vdir, target, vopts, aopts)
    t0 = time.time()
    r = sh(cmd)
    elapsed = time.time() - t0
    if r.returncode:
        return {"mode": mode, "id": cid, "error": r.stderr.strip()[-400:]}
    res = {"mode": mode, "id": cid, "dir": str(vdir), "hls": str(out), "base": str(base), "note": note,
           "process_s": round(elapsed, 1), "ffmpeg_cmd": cmd, "ffmpeg_warnings": r.stderr.strip().splitlines()[-10:]}
    try:   # master.m3u8 + kiểm tra init/keyframe đầu + meta, đúng như fastcut.py/transcode.py
        fps = hls.fps_of(v)
        duration = float(info["format"].get("duration") or 0)
        tracks = audio_track(audio, aac_ok)
        meta, _ = hls.finalize(Path(src), out, info, v, fps, ["video"], tracks, [], [], duration,
                               {"mode": f"cut-{mode.lower()}", "segment": target, "lab_id": cid,
                                "video": {"action": "copy" if mode == "A" else "encode", "note": note}}, muxed=True)
        (base / "meta.json").write_text(json.dumps(meta))
        res["meta"] = meta
    except (hls.Unsuitable, hls.BadInput, subprocess.CalledProcessError, KeyError, ValueError) as e:
        res["error"] = f"Không dựng được master/meta: {e}"
    return res


# ----------------------------------------------------------------------------- đo output
def read_playlist(d):
    segs, dur = [], None
    for line in (d / "index.m3u8").read_text().splitlines():
        if line.startswith("#EXTINF:"):
            dur = float(line[8:].split(",")[0])
        elif line and not line.startswith("#"):
            segs.append((line, dur, (d / line).stat().st_size))
    return segs


def assemble(d, name, tmp):
    with open(tmp, "wb") as o:
        o.write((d / "init.mp4").read_bytes())
        o.write((d / name).read_bytes())


def decodable_sample(d, segs, n=20):
    """Ghép init.mp4 + mảnh, kiểm tra mảnh bắt đầu bằng keyframe và giải mã sạch (lấy mẫu n mảnh)."""
    if not segs:
        return 0, 0, 0, 0
    step = max(1, len(segs) // n)
    chosen = segs[::step][:n]
    bad_key = bad_dec = ts_warn = 0
    tmp = d / "_chk.mp4"
    for name, _, _ in chosen:
        assemble(d, name, tmp)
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


def local_seek(d, segs, seed):
    """Tua cục bộ: với vài vị trí, đo thời gian giải mã ra khung hình đầu tiên của mảnh chứa vị trí đó
    (đĩa cục bộ, không có mạng; gồm cả ~vài chục ms khởi động ffmpeg). Mạng thì do cut_probe.py đo sau khi deploy."""
    if not segs:
        return []
    starts, t = [], 0.0
    for _, dur, _ in segs:
        starts.append(t)
        t += dur
    total = t
    rnd = random.Random(seed)
    points = [0.0, 0.25, 0.5, 0.75, 0.97] + [rnd.random() for _ in range(3)]
    tmp = d / "_seek.mp4"
    out = []
    for frac in points:
        pos = frac * total
        i = max(j for j, s0 in enumerate(starts) if s0 <= pos)
        name, dur, size = segs[i]
        assemble(d, name, tmp)
        t0 = time.perf_counter()
        r = sh(["ffmpeg", "-v", "error", "-nostdin", "-i", str(tmp), "-map", "0:v:0", "-frames:v", "1", "-f", "null", "-"])
        ms = (time.perf_counter() - t0) * 1000
        out.append({"at_s": round(pos, 2), "seg": i, "seg_kb": round(size / 1e3), "seg_dur_s": dur,
                    "first_frame_ms": round(ms), "ok": r.returncode == 0 and not r.stderr.strip()})
    tmp.unlink(missing_ok=True)
    return out


def measure(res, cap, target, seed=0):
    d = Path(res["dir"])
    segs = read_playlist(d)
    stat = segs[:-1] if len(segs) > 1 and segs[-1][1] < 0.5 * target else segs   # mảnh đuôi quá ngắn làm sai số đo
    sizes = [s[2] for s in stat]
    durs = [s[1] for s in stat]
    mbps = [s[2] * 8 / s[1] / 1e6 for s in stat if s[1]]
    n_chk, bad_key, bad_dec, ts_warn = decodable_sample(d, segs)
    init_b = (d / "init.mp4").stat().st_size
    res.update({
        "segments": len(segs), "tail_skipped": len(segs) - len(stat),
        "total_mb": round((sum(s[2] for s in segs) + init_b) / 1e6, 1),
        "seg_kb_avg": round(statistics.mean(sizes) / 1e3) if sizes else 0,
        "seg_kb_max": round(max(sizes) / 1e3) if sizes else 0,
        "dur_min": round(min(durs), 2), "dur_avg": round(statistics.mean(durs), 2), "dur_max": round(max(durs), 2),
        "within_target_pct": round(100 * sum(abs(x - target) <= 0.35 * target for x in durs) / len(durs)),
        "avg_mbps": round(statistics.mean(mbps), 2), "p95_mbps": round(pct(mbps, 95), 2),
        "peak_mbps": round(max(mbps), 2),
        "segs_over_cap": sum(m > cap for m in mbps), "segs_over_cap_pct": round(100 * sum(m > cap for m in mbps) / len(mbps), 1),
        "checked": n_chk, "no_keyframe_start": bad_key, "decode_errors": bad_dec, "dts_warnings": ts_warn,
        "max_seg_over_pages_limit": any(s[2] > PAGES_LIMIT for s in segs),
    })
    # --- log chuẩn từng cách (JSON), ghi ra <base>/<id>.build.json
    t, rows = 0.0, []
    for i, (name, dur, size) in enumerate(segs):
        rows.append({"i": i, "file": name, "start_s": round(t, 3), "dur_s": dur, "bytes": size,
                     "mbps": round(size * 8 / dur / 1e6, 3) if dur else None})
        t += dur
    total_b, total_d = sum(s[2] for s in segs), sum(s[1] for s in segs)
    res["_log"] = {
        "schema": LOG_SCHEMA, "kind": "build", "id": res["id"], "mode": res["mode"],
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "ci": {"run_id": os.environ.get("GITHUB_RUN_ID"), "repo": os.environ.get("GITHUB_REPOSITORY"),
               "ffmpeg": ffmpeg_version()},
        "params": {"target_s": target, "cap_mbps": cap, "note": res["note"], "ffmpeg_cmd": res["ffmpeg_cmd"],
                   "process_s": res["process_s"]},
        "output": {"segments": len(segs), "duration_s": round(total_d, 2), "total_mb": res["total_mb"],
                   "init_kb": round(init_b / 1e3, 1), "seg_kb_avg": res["seg_kb_avg"], "seg_kb_max": res["seg_kb_max"],
                   "dur_min_s": res["dur_min"], "dur_avg_s": res["dur_avg"], "dur_max_s": res["dur_max"],
                   "within_target_pct": res["within_target_pct"], "over_pages_limit": res["max_seg_over_pages_limit"]},
        "bitrate_mbps": {"stream_avg": round(total_b * 8 / max(total_d, 0.001) / 1e6, 3),
                         "seg_avg": res["avg_mbps"], "seg_p50": round(pct(mbps, 50), 2), "seg_p95": res["p95_mbps"],
                         "seg_peak": res["peak_mbps"], "cap": cap, "segs_over_cap": res["segs_over_cap"],
                         "segs_over_cap_pct": res["segs_over_cap_pct"]},
        "integrity": {"sampled": n_chk, "no_keyframe_start": bad_key, "decode_errors": bad_dec, "dts_warnings": ts_warn},
        "ffmpeg_warnings": res.get("ffmpeg_warnings", []),
        "local_seek": local_seek(d, segs, seed),
        "segments_detail": rows,
    }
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
    keys = [("id", "Mã video (Thư viện)"), ("segments", "Số mảnh"), ("dur_min", "Ngắn nhất / dài nhất (s)"), ("dur_avg", "Trung bình (s)"),
            ("within_target_pct", "% mảnh ~2s"), ("seg_kb_avg", "KB/mảnh TB"), ("seg_kb_max", "KB/mảnh max"),
            ("avg_mbps", "Mbps TB"), ("p95_mbps", "Mbps p95"), ("peak_mbps", "Mbps đỉnh"),
            ("segs_over_cap_pct", f"% mảnh > {cap:g}M"), ("total_mb", "Tổng MB"), ("process_s", "Xử lý (s)"),
            ("seek_ms_p50", "Tua cục bộ p50 (ms, khung đầu)"),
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
    ap.add_argument("--seq", type=int, help="số thứ tự lần test -> cuta-NNN / cutb-NNN (bỏ trống: tự đếm trong --out/.seq)")
    ap.add_argument("--id", help="chỉ cắt đúng một bản, ví dụ cuta-001 (pipeline dùng); suy ra --modes và --seq")
    ap.add_argument("--export", help="chuyển bản cắt (chỉ khi --id) sang <thư mục>/hls và <thư mục>/meta.json để pipeline đóng gói")
    a = ap.parse_args()

    check_source(a.source)
    root = Path(a.out)
    root.mkdir(parents=True, exist_ok=True)
    if a.id:
        mode_one, seq = parse_id(a.id)
        a.modes = mode_one
    else:
        seq = a.seq if a.seq else next_local_seq(root)
    modes = [m.strip() for m in a.modes.upper().split(",") if m.strip() in ("A", "B")]
    print(f"Lần test #{seq:03d}: " + ", ".join(cut_id(m, seq) for m in modes), flush=True)

    print("== 1. ĐO NGUỒN ==", flush=True)
    rep, v, audio, gops = source_report(a.source, a.target)
    info = probe_source(a.source)[0]
    for k, val in rep.items():
        print(f"  {k}: {val}")
    peak = rep.get(f"video_peak_{a.target:g}s_mbps") or 0
    if peak > a.cap_mbps:
        print(f"  !! Đỉnh {peak} Mbps vượt trần {a.cap_mbps:g} Mbps -> remux không đủ, cần B để giảm bitrate")

    results = []
    for m in modes:
        cid = cut_id(m, seq)
        print(f"\n== 2{m}. CẮT CÁCH {m} -> {cid} ==", flush=True)
        res = run_mode(m, a.source, root, a.target, a.cap_mbps, info, v, audio, cid)
        if "error" not in res:
            measure(res, a.cap_mbps, a.target, seed=seq)
            if res["max_seg_over_pages_limit"]:
                res["error"] = "Có mảnh vượt 24 MiB, Cloudflare Pages sẽ từ chối. Giảm --target hoặc dùng cách B"
        if "error" in res:
            print("  LỖI:", res["error"])
        else:
            log = res.pop("_log")
            seeks = [x["first_frame_ms"] for x in log["local_seek"]]
            res["seek_ms_p50"] = round(statistics.median(seeks)) if seeks else None
            log["source"] = rep
            log["seq"] = seq
            (Path(res["base"]) / f"{cid}.build.json").write_text(json.dumps(log, ensure_ascii=False, indent=1))
            res["log"] = str(Path(res["base"]) / f"{cid}.build.json")
            print(f"  {res['note']} -> {res['segments']} mảnh, {res['process_s']}s, tua cục bộ p50 {res['seek_ms_p50']}ms")
            print(f"  Log: {res['log']}")
        results.append(res)

    md = [f"# HLS Segment Lab - báo cáo (test #{seq:03d})", "", "## Nguồn", "```", json.dumps(rep, ensure_ascii=False, indent=1), "```",
          "", "## So sánh A/B", "", table(rep, results, a.cap_mbps, a.target), "", "## Kết luận sơ bộ", ""]
    vd = verdict(rep, results, a.cap_mbps, a.target)
    md += [f"- {l}" for l in vd]
    ids = [r["id"] for r in results if "error" not in r]
    if ids:
        md += ["", f"Bản cắt phát được như HLS thường: {', '.join(ids)} (master.m3u8 + video/index.m3u8)."]
    (root / "report.md").write_text("\n".join(md) + "\n")
    slim = [{k: v2 for k, v2 in r.items() if k not in ("ffmpeg_cmd", "meta", "ffmpeg_warnings", "_log")} for r in results]
    (root / "report.json").write_text(json.dumps({"seq": seq, "ids": ids, "source": rep, "results": slim,
                                                  "verdict": vd}, ensure_ascii=False, indent=1))
    if a.export:
        ok = [r for r in results if "error" not in r]
        if not (a.id and ok):
            sys.exit("--export cần --id và bản cắt phải thành công")
        ex = Path(a.export)
        shutil.rmtree(ex / "hls", ignore_errors=True)
        ex.mkdir(parents=True, exist_ok=True)
        shutil.move(ok[0]["hls"], ex / "hls")
        shutil.copy(Path(ok[0]["base"]) / "meta.json", ex / "meta.json")
        print(f"Đã chuyển {a.id} sang {ex}/hls để đóng gói")
    print("\n" + "\n".join(md[md.index("## So sánh A/B"):]))
    print(f"\nĐã ghi {root}/report.md và report.json. Output nằm trong {root}/cut?-{seq:03d}/hls (phát được như HLS thường).")
    if a.id and any("error" in r for r in results):
        sys.exit(1)


if __name__ == "__main__":
    main()
