#!/usr/bin/env python3
"""Cắt thẳng video thành HLS fMP4, KHÔNG mã hóa lại hình (rất nhanh, giữ nguyên chất lượng gốc).

H.264, H.265/HEVC và AV1 được COPY (HEVC gắn thẻ hvc1). Mọi luồng tiếng được giữ (AAC LC stereo copy thẳng,
còn lại đổi riêng luồng đó sang AAC), phụ đề chữ đổi sang WebVTT, phụ đề ảnh bị báo rõ là bỏ qua.
Tự chọn độ dài mảnh (6, 4, 3 rồi 2 giây) nhắm mảnh vài MB (SEG_TARGET_BYTES), tuyệt đối dưới 25 MiB của Cloudflare Pages.\nPhim chỉ có 1 tiếng: tiếng được gộp vào mảnh hình (ít file, ít request); lỗi thì tự quay về cách tách riêng.
Mã thoát: 0 = xong; 2 = hình không hợp để copy, hãy dùng transcode.py; 3 = file nguồn hỏng.
Khi thoát mã 2, ghi thêm <thư mục cha của outdir>/decision.json (lý do, cờ giữ nguyên khả thi, ước tính phút mã hóa)."""
import argparse, json, os, shutil, subprocess, sys, time
from pathlib import Path
import splitaac
from hls import (AUDIO_KBPS, LIMIT, MUX_AUDIO, NATIVE_HEIGHT, PROFILES, SEG_TRY, BadInput, Unsuitable, Plan, check,  # noqa: F401
                 describe, duration_of, finalize, fix_inits, hls_run, main_video, pick_seg, probe, read_playlist,
                 stats)

REENCODE_X = 4.4   # tốc độ mã hóa tham chiếu so với thời gian thực (AV1 10-bit 1080p -> H.264 720p, veryfast, runner GitHub)


def height_arg(v):
    return NATIVE_HEIGHT if str(v).lower() == "native" else int(v)


def write_decision(path, src, info, max_height, exc):
    """Ghi lý do không cắt nhanh được. keep luôn False: không còn đường 'giữ nguyên' vì chiều cao (nguồn cao hơn 1080p tự hạ xuống)."""
    code = getattr(exc, "code", "other")
    reasons = [{"code": code, "detail": str(exc) or type(exc).__name__}]
    keep = False
    d = {"codec": None, "profile": None, "pix_fmt": None, "width": None, "height": None,
         "duration": None}
    try:
        v = main_video(info)
        d.update(codec=v.get("codec_name"), profile=v.get("profile"), pix_fmt=v.get("pix_fmt"),
                 width=v.get("width"), height=v.get("height"), duration=round(duration_of(info), 1))
    except Exception:  # noqa: BLE001 - thiếu thông tin thì để trống, không làm hỏng việc ghi quyết định
        pass
    dur = d["duration"] or 0
    try:
        size = Path(src).stat().st_size
    except OSError:
        size = 0
    d.update(reasons=reasons, keep=keep, bytes=size, max_height=max_height,
             est_min=max(1, round(dur / (REENCODE_X * 60))) if dur else None)
    Path(path).write_text(json.dumps(d, ensure_ascii=False))
    return d


def decision_log(plan, copy_note):
    v = plan.v
    print("== Quyết định xử lý (fastcut) ==")
    print(f"  Hình: {plan.vcodec} {v.get('profile')} {v['width']}x{v['height']} {plan.fps:.3f}fps {v.get('pix_fmt')} "
          f"-> {copy_note}")
    describe(plan.audio, plan.subs, plan.skipped)


def solo_encode(src, work, plan):
    """Đổi AAC mỗi tiếng bằng một tiến trình ffmpeg chạy song song, ra work/solo-a{j}.mp4. Chỉ khi có từ 2 tiếng cần đổi.
    SOLO_AUDIO=split: chia thêm theo thời gian (scripts/splitaac.py), chạy cả khi chỉ có 1 tiếng cần đổi.
    Lỗi thì xóa file phụ và trả về False: hls_run tự đổi tiếng như cũ."""
    todo = [(j, t) for j, t in enumerate(plan.audio) if t.action != "copy"]
    mode = os.environ.get("SOLO_AUDIO")
    if mode == "off" or not todo:
        return False
    if mode == "split":
        work.mkdir(parents=True, exist_ok=True)
        try:
            splitaac.encode(src, work, todo)
            return True
        except (OSError, RuntimeError, ValueError, IndexError, TypeError, subprocess.CalledProcessError) as e:
            solo_clean(work, plan)
            print(f"::warning title=Chia tiếng theo thời gian lỗi::{e}. Quay về mỗi tiếng một tiến trình.", flush=True)
    if len(todo) < 2:
        return False
    work.mkdir(parents=True, exist_ok=True)
    jobs, t0 = [], time.time()
    try:
        for j, t in todo:
            path = work / f"solo-a{j}.mp4"
            cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-i", str(src), "-map", f"0:{t.index}",
                   "-c:a", "aac", "-b:a", f"{AUDIO_KBPS}k", "-ac", "2", "-ar", "48000",
                   "-map_metadata", "-1", "-map_chapters", "-1", "-movie_timescale", "48000", str(path)]
            print("+ (song song)", " ".join(cmd), flush=True)
            jobs.append((subprocess.Popen(cmd), j, t, path))
        left = list(jobs)
        while left:
            for job in list(left):
                pr, j, t, path = job
                if pr.poll() is None:
                    continue
                left.remove(job)
                if pr.returncode:
                    raise RuntimeError(f"ffmpeg đổi tiếng #{j + 1} lỗi, mã {pr.returncode}")
                print(f"ĐO solo: tiếng {t.dir} xong sau {time.time() - t0:.1f}s", flush=True)
            time.sleep(0.5)
        for _, j, t, path in jobs:
            r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=start_time", "-of", "csv=p=0", str(path)],
                               capture_output=True, text=True, check=True)
            t.side, t.side_start = path, float(r.stdout.strip())
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as e:
        for pr, *_ in jobs:
            if pr.poll() is None:
                pr.kill()
                pr.wait()
        solo_clean(work, plan)
        print(f"::warning title=Tiếng song song lỗi::{e}. Đổi tiếng theo cách cũ.", flush=True)
        return False
    print(f"ĐO solo: {len(jobs)} tiếng song song hết {time.time() - t0:.1f}s, nproc={os.cpu_count()}", flush=True)
    return True


def solo_clean(work, plan):
    for t in plan.audio:
        t.side = None
    for p in [*work.glob("solo-a*.mp4"), *work.glob("solo-a*.aac")]:
        p.unlink(missing_ok=True)


def attempt(src, out, info, plan, mux, force_seg=None):
    """Cắt một lần (thử mảnh dài trước, ngắn dần cho tới khi mọi mảnh dưới LIMIT). Trả về meta."""
    v = plan.v
    avg = src.stat().st_size / max(plan.duration, 1)   # byte/giây, ước lượng độ dài mảnh ban đầu
    start = force_seg or pick_seg(avg)   # nhắm mảnh vài MB cho lên hình và tua nhanh; LIMIT chỉ là trần cứng (force_seg: ép độ dài mảnh)
    opts = [("c", "copy")] + ([("tag", "hvc1")] if plan.vcodec == "hevc" else [])
    adirs = [] if mux else [t.dir for t in plan.audio]   # gộp tiếng thì không có thư mục tiếng riêng
    for seg in SEG_TRY[SEG_TRY.index(start):]:
        shutil.rmtree(out, ignore_errors=True)
        out.mkdir(parents=True)
        t0 = time.time()
        hls_run(src, out, seg, [{"dir": "video", "map": f"0:{v['index']}", "opts": opts}], plan.audio, mux=mux)
        print(f"ĐO fastcut: ffmpeg cắt HLS {time.time() - t0:.1f}s", flush=True)
        fix_inits(out, ["video"] + adirs)
        biggest = max(max(s[2] for s in read_playlist(out / d)[1] or [(0, 0, 0)]) for d in ["video"] + adirs)
        print(f"Mảnh {seg} giây{' (đã gộp tiếng)' if mux else ''}: mảnh nặng nhất {biggest/1e6:.1f} MB", flush=True)
        if biggest <= LIMIT:
            break
    else:
        raise Unsuitable(f"bitrate quá cao, mảnh 2 giây vẫn nặng {biggest/1e6:.1f} MB", "bitrate")
    t0 = time.time()
    meta, _ = finalize(src, out, info, v, plan.fps, ["video"], plan.audio, plan.subs, plan.skipped,
                       plan.duration, {"mode": "fastcut", "segment": seg,
                                       "video": {"codec": plan.vcodec, "action": "copy",
                                                 "reason": "codec/container/profile tương thích HLS fMP4"}},
                       muxed=mux)
    print(f"ĐO fastcut: phụ đề + master + kiểm tra {time.time() - t0:.1f}s", flush=True)
    return meta


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input")
    ap.add_argument("outdir")
    ap.add_argument("--max-height", type=height_arg, default=1080, help="số hoặc 'native' (không giới hạn chiều cao)")
    ap.add_argument("--seg", type=int, choices=SEG_TRY, default=int(os.environ.get("HLS_SEG") or 0) or None,
                    help="ép độ dài mảnh (giây) thay vì tự chọn theo bitrate; mặc định lấy HLS_SEG")
    a = ap.parse_args()
    src, out = Path(a.input), Path(a.outdir)
    info = None
    try:
        info = probe(src)
        plan = check(info, a.max_height)
        v = plan.v
        copy_note = "COPY (không mã hóa lại)" + (", gắn thẻ hvc1" if plan.vcodec == "hevc" else "")
        decision_log(plan, copy_note)
        # phim 1 tiếng: gộp tiếng vào mảnh hình; lỗi thì tự quay lại cách tách riêng như cũ
        mux = MUX_AUDIO and len(plan.audio) == 1
        try:
            meta = None
            if solo_encode(src, out.parent, plan):
                try:
                    meta = attempt(src, out, info, plan, mux, a.seg)
                except (Unsuitable, subprocess.CalledProcessError, KeyError, ValueError) as e:
                    print(f"::warning title=Ghép tiếng song song lỗi::{e}. Làm lại theo cách cũ.", flush=True)
                finally:
                    solo_clean(out.parent, plan)
            if meta is None:
                meta = attempt(src, out, info, plan, mux, a.seg)
        except (Unsuitable, subprocess.CalledProcessError, KeyError, ValueError) as e:
            if not mux:
                raise
            print(f"::warning title=Gộp tiếng lỗi::{e}. Quay lại cách tách tiếng riêng.", flush=True)
            meta = attempt(src, out, info, plan, False, a.seg)
    except BadInput as e:
        shutil.rmtree(out, ignore_errors=True)
        (out.parent / "meta.json").unlink(missing_ok=True)
        print(f"::error title=File nguồn hỏng::{e}")
        print(f"File nguồn hỏng: {e}", file=sys.stderr)
        sys.exit(3)
    except (Unsuitable, subprocess.CalledProcessError, KeyError, ValueError) as e:
        shutil.rmtree(out, ignore_errors=True)
        (out.parent / "meta.json").unlink(missing_ok=True)
        print(f"Cắt nhanh không dùng được: {e}. Chuyển sang mã hóa lại.")
        # để transcode.py ghi đúng lý do vào log
        out.parent.mkdir(parents=True, exist_ok=True)
        (out.parent / "fastcut_reason.txt").write_text(str(e) or type(e).__name__)
        # lỗi ffmpeg khi copy (không phải lý do về hình) vẫn cần mã lý do để dashboard hiển thị
        exc = e if isinstance(e, Unsuitable) else Unsuitable(str(e) or type(e).__name__, "copy")
        write_decision(out.parent / "decision.json", src, info, a.max_height, exc)
        sys.exit(2)
    (out.parent / "fastcut_reason.txt").unlink(missing_ok=True)
    (out.parent / "decision.json").unlink(missing_ok=True)
    (out.parent / "meta.json").write_text(json.dumps(meta))
    print(json.dumps(meta, ensure_ascii=False))


if __name__ == "__main__":
    main()
