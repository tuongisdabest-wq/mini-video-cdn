#!/usr/bin/env python3
"""Smart route: bộ điều phối tự động. KHÔNG phải tùy chọn cắt: chạy cho mọi phim mode=auto, dò nguồn rồi chọn đường nhanh nhất.

  smartroute.py [input=work/input.mp4]

Chất lượng: GIỮ CHẤT LƯỢNG GỐC, trần cố định 1080p (theo cạnh ngắn, không upscale) và trần bitrate hình CAP_MBPS (mặc định 16).
Không còn lựa chọn 720p/1080p. Nguồn cao hơn 1080p tự hạ xuống 1080p; hình nặng hơn CAP_MBPS tự mã hóa xuống trần đó.
Đầu vào (biến môi trường): CAP_MBPS (mặc định 16), ON_REENCODE, SMART_SLICE_MIN (mặc định 0 = tắt), SMART_SHORT_MIN (20), SMART_FLASH_MIN (40),
SMART_FLASH_HEVC (mặc định bật, đặt 0 để HEVC luôn đi một job), SMART_FLASH_HEVC_MIN (mặc định = SMART_FLASH_MIN).
Đầu ra: work/smartplan.json, step output route = copy | slice | flash | single, và một dòng log 'VCDN_SMARTROUTE {json}' cho dashboard.

  copy    chạy fastcut (copy nếu được; không được thì theo on_reencode: ask / auto / skip)
  slice   cắt HLS song song nhiều máy (slicecut.py), không mã hóa lại. Chỉ chọn khi copy được và SMART_SLICE_MIN > 0 (mặc định tắt);
          phim nhỏ hoặc không chia an toàn được thì job encode tự lùi về cắt nhanh như copy
  flash   mã hóa song song nhiều máy (cách B: chunkenc.py). Không chia an toàn được thì tự lùi về single trong job encode
  single  một job: transcode.py --preset veryfast, trần CAP_MBPS

Quy tắc, xét từ trên xuống (slice là nhánh con của quy tắc 2):
  0. nguồn hỏng                                                  -> dừng, mã 3
  1. không copy được vì lý do KHÁC chiều cao (codec, profile, 10-bit, xen kẽ...) mà on_reencode != auto
                                                                  -> copy (fastcut dừng, báo 'Cần quyết định' hoặc bỏ qua theo on_reencode)
  2. copy được và hình <= CAP_MBPS                               -> copy (giữ nguyên chất lượng gốc, nhanh nhất)
  3. còn lại là phải mã hóa lại (hình > CAP_MBPS, nguồn cao hơn 1080p, hoặc on_reencode=auto): < 20 phút -> single
  4. HEVC và SMART_FLASH_HEVC=0                                  -> single (công tắc tắt)
  5. H.264 >= 40 phút, hoặc HEVC >= SMART_FLASH_HEVC_MIN phút    -> flash (GOP hở/CRA: đoạn rơi khung được gối đầu một GOP)
  6. còn lại (codec khác, phim chưa đủ dài)                      -> single
Nguồn cao hơn 1080p không bao giờ hỏi: luôn tự mã hóa xuống 1080p."""
import json, math, os, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hls
from hls import BadInput, Unsuitable

LABEL = {"copy": "Cắt nhanh", "flash": "Siêu tốc", "single": "Một job", "slice": "Cắt song song"}
MAX_HEIGHT = 1080   # trần cố định theo cạnh ngắn (hls.check cho dung sai +16 px)
REENCODE_X = 4.4   # như fastcut.py: tốc độ mã hóa so với thời gian thực, chỉ là gần đúng


def fenv(env, name, default):
    try:
        return float(env.get(name) or default)
    except ValueError:
        return float(default)


def video_mbps(info, v, dur, path):
    """Bitrate hình (Mbps): ưu tiên bit_rate của luồng; thiếu (mkv...) thì lấy cả file trừ ~192 kbps mỗi tiếng."""
    br = int(v.get("bit_rate") or 0)
    if not br and dur:
        audio = [s for s in info.get("streams", []) if s.get("codec_type") == "audio"]
        br = max(0, Path(path).stat().st_size * 8 / dur - 192_000 * len(audio))
    return br / 1e6


def decide(info, path, env=os.environ):
    v = hls.main_video(info)
    if not v:
        raise BadInput("file không có luồng video")
    dur = hls.duration_of(info)
    dur_min = dur / 60
    codec = v.get("codec_name")
    w, h = int(v.get("width") or 0), int(v.get("height") or 0)
    cap = 16 if env.get("CAP_MBPS") == "source" else fenv(env, "CAP_MBPS", 16) or 16
    reencode = env.get("ON_REENCODE") or "ask"
    mbps = video_mbps(info, v, dur, path)

    keep = env.get("CAP_MBPS") == "source"   # giữ bitrate gốc
    if keep:
        cap = -int(-mbps * 10 // 1) / 10

    blockers, copy_ok = [], True
    try:
        hls.check(info, MAX_HEIGHT)
    except Unsuitable as e:
        copy_ok = False
        blockers.append({"code": getattr(e, "code", "other"), "detail": str(e)})

    warnings = []
    tall = bool(blockers) and blockers[0]["code"] == "height"     # cao hơn 1080p: luôn tự hạ xuống, không hỏi
    other = bool(blockers) and not tall                            # lý do khác chiều cao: theo on_reencode

    if other and reencode != "auto":
        route, why = "copy", f"không copy được ({blockers[0]['detail']}): làm theo on_reencode={reencode}"
    elif copy_ok and mbps <= cap:
        route, why = "copy", f"copy được, hình {mbps:.1f} Mbps <= {cap:g} Mbps: giữ nguyên chất lượng gốc, nhanh nhất"
        slice_min = fenv(env, "SMART_SLICE_MIN", 0)
        if slice_min > 0 and dur_min >= slice_min:
            route, why = "slice", f"{why}; phim dài {dur_min:.0f} phút nên chia lát cắt HLS song song nhiều máy"
    else:
        if tall:
            need = f"nguồn {w}x{h} cao hơn trần {MAX_HEIGHT}p: hạ xuống {MAX_HEIGHT}p, mã hóa lại (trần {cap:g} Mbps)"
        elif not copy_ok:
            need = f"không copy được ({blockers[0]['detail']}), mã hóa lại"
        else:
            need = f"hình {mbps:.1f} Mbps nặng hơn trần {cap:g} Mbps, mã hóa lại xuống trần này"
        if dur_min < fenv(env, "SMART_SHORT_MIN", 20):
            route, why = "single", f"{need}; phim {dur_min:.0f} phút quá ngắn để chia song song"
        elif codec == "hevc" and env.get("SMART_FLASH_HEVC") == "0":
            route, why = "single", f"{need}; HEVC: SMART_FLASH_HEVC=0 nên đi một job"
        elif codec == "h264" and dur_min >= fenv(env, "SMART_FLASH_MIN", 40):
            route, why = "flash", f"{need}; H.264 dài {dur_min:.0f} phút nên chia song song nhiều máy"
        elif codec == "hevc" and dur_min >= fenv(env, "SMART_FLASH_HEVC_MIN", fenv(env, "SMART_FLASH_MIN", 40)):
            route, why = "flash", f"{need}; HEVC dài {dur_min:.0f} phút, chia song song (GOP hở thì gối đầu một GOP, không xẻ đúng chỗ được thì tự lùi một job)"
        else:
            route, why = "single", f"{need}; một job đơn giản và ít lỗi"

    from transcode import cap_kbps   # nhập muộn: transcode cũng nhập smartroute
    maxrate = int(mbps * 1000) if keep else cap_kbps(cap)
    if route in ("copy", "slice"):
        size = Path(path).stat().st_size * 1.06
        minutes = max(1, round(dur_min / 40))   # copy: chủ yếu chờ tải + đóng gói, thô
    else:
        size = dur * maxrate * 1000 / 8 * 1.05
        minutes = round(dur_min / REENCODE_X) if route == "single" else round(17 + max(10, dur_min / 12) / REENCODE_X)
    return {
        "video_id": env.get("VIDEO_ID", ""), "route": route, "label": LABEL[route], "cap_mbps": cap, "max_height": MAX_HEIGHT,
        "source": {"codec": codec, "profile": v.get("profile"), "pix_fmt": v.get("pix_fmt"), "width": w, "height": h,
                   "duration_min": round(dur_min, 1), "video_mbps": round(mbps, 1)},
        "copy_ok": copy_ok, "copy_blockers": blockers, "reasons": [why], "warnings": warnings,
        "est": {"minutes": minutes, "size_gb": round(size / 1e9, 2), "note": "ước tính thô, chưa đo trên runner thật"},
    }


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "work/input.mp4"
    try:
        plan = decide(hls.probe(path), path)
    except BadInput as e:
        print(f"::error title=File nguồn hỏng::{e}")
        sys.exit(3)
    Path("work").mkdir(exist_ok=True)
    Path("work/smartplan.json").write_text(json.dumps(plan, ensure_ascii=False))
    s = plan["source"]
    print("== Smart route ==")
    print(f"  Nguồn: {s['codec']} {s['width']}x{s['height']} {s['video_mbps']} Mbps, {s['duration_min']} phút")
    print(f"  Đường đi: {plan['label']} ({plan['route']}). Lý do: {plan['reasons'][0]}")
    print(f"  Ước tính: ~{plan['est']['minutes']} phút, ~{plan['est']['size_gb']} GB ({plan['est']['note']})")
    for w in plan["warnings"]:
        print(f"::warning title=Smart route::{w}")
    print(f"::notice title=Smart route::{plan['label']}: {plan['reasons'][0]}")
    brief = {"id": plan["video_id"], "route": plan["route"], "codec": s["codec"], "w": s["width"], "h": s["height"],
             "dur": s["duration_min"], "mbps": s["video_mbps"], "min": plan["est"]["minutes"], "gb": plan["est"]["size_gb"],
             "why": plan["reasons"][0]}
    print("VCDN_SMARTROUTE " + json.dumps(brief, ensure_ascii=False))
    if out := os.environ.get("GITHUB_OUTPUT"):
        with open(out, "a") as f:
            f.write(f"route={plan['route']}\n")


if __name__ == "__main__":
    main()
