#!/usr/bin/env python3
"""Cắt thẳng video thành HLS fMP4, KHÔNG mã hóa lại hình (rất nhanh, giữ nguyên chất lượng gốc).

H.264 và H.265/HEVC được COPY (HEVC gắn thẻ hvc1). Mọi luồng tiếng được giữ (AAC LC stereo copy thẳng,
còn lại đổi riêng luồng đó sang AAC), phụ đề chữ đổi sang WebVTT, phụ đề ảnh bị báo rõ là bỏ qua.
Tự chọn độ dài mảnh (6, 4, 3 rồi 2 giây) sao cho mọi mảnh dưới giới hạn 25 MiB của Cloudflare Pages.
Mã thoát: 0 = xong; 2 = hình không hợp để copy, hãy dùng transcode.py; 3 = file nguồn hỏng."""
import argparse, json, shutil, subprocess, sys
from pathlib import Path
from hls import (LIMIT, PROFILES, SEG_TRY, BadInput, Unsuitable, Plan, check, describe, finalize,  # noqa: F401
                 fix_inits, hls_run, probe, read_playlist, stats)


def decision_log(plan, copy_note):
    v = plan.v
    print("== Quyết định xử lý (fastcut) ==")
    print(f"  Hình: {plan.vcodec} {v.get('profile')} {v['width']}x{v['height']} {plan.fps:.3f}fps {v.get('pix_fmt')} "
          f"-> {copy_note}")
    describe(plan.audio, plan.subs, plan.skipped)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input")
    ap.add_argument("outdir")
    ap.add_argument("--max-height", type=int, default=1080)
    a = ap.parse_args()
    src, out = Path(a.input), Path(a.outdir)
    try:
        info = probe(src)
        plan = check(info, a.max_height)
        v = plan.v
        copy_note = "COPY (không mã hóa lại)" + (", gắn thẻ hvc1" if plan.vcodec == "hevc" else "")
        decision_log(plan, copy_note)
        avg = src.stat().st_size / max(plan.duration, 1)   # byte/giây, ước lượng độ dài mảnh ban đầu
        start = next((s for s in SEG_TRY if avg * s * 1.5 <= LIMIT), SEG_TRY[-1])
        opts = [("c", "copy")] + ([("tag", "hvc1")] if plan.vcodec == "hevc" else [])
        for seg in SEG_TRY[SEG_TRY.index(start):]:
            shutil.rmtree(out, ignore_errors=True)
            out.mkdir(parents=True)
            hls_run(src, out, seg, [{"dir": "video", "map": f"0:{v['index']}", "opts": opts}], plan.audio)
            fix_inits(out, ["video"] + [t.dir for t in plan.audio])
            biggest = max(max(s[2] for s in read_playlist(out / d)[1] or [(0, 0, 0)])
                          for d in ["video"] + [t.dir for t in plan.audio])
            print(f"Mảnh {seg} giây: mảnh nặng nhất {biggest/1e6:.1f} MB", flush=True)
            if biggest <= LIMIT:
                break
        else:
            raise Unsuitable(f"bitrate quá cao, mảnh 2 giây vẫn nặng {biggest/1e6:.1f} MB")
        meta, _ = finalize(src, out, info, v, plan.fps, ["video"], plan.audio, plan.subs, plan.skipped,
                           plan.duration, {"mode": "fastcut", "segment": seg,
                                           "video": {"codec": plan.vcodec, "action": "copy",
                                                     "reason": "codec/container/profile tương thích HLS fMP4"}})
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
        sys.exit(2)
    (out.parent / "fastcut_reason.txt").unlink(missing_ok=True)
    (out.parent / "meta.json").write_text(json.dumps(meta))
    print(json.dumps(meta, ensure_ascii=False))


if __name__ == "__main__":
    main()
