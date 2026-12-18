#!/usr/bin/env python3
"""Smart route: bộ điều phối tự động. KHÔNG phải tùy chọn cắt: chạy cho mọi phim mode=auto, dò nguồn rồi chọn đường nhanh nhất.

  smartroute.py [input=work/input.mp4]

Đầu vào (biến môi trường): MAX_HEIGHT, CAP_MBPS (mặc định 5), ON_REENCODE, SMART_COPY_MBPS (6), SMART_SHORT_MIN (20),
SMART_FLASH_MIN (40), SMART_FLASH_HEVC (0).
Đầu ra: work/smartplan.json, step output route = copy | flash | single, và một dòng log 'VCDN_SMARTROUTE {json}' cho dashboard.

  copy    chạy fastcut như cũ (copy nếu được; không được thì theo on_reencode: ask / auto / skip)
  flash   mã hóa song song nhiều máy (cách B: chunkenc.py). Không chia an toàn được thì tự lùi về single trong job encode
  single  một job: transcode.py --single --preset veryfast, trần CAP_MBPS

Quy tắc, xét từ trên xuống:
  0. nguồn hỏng                                  -> dừng, mã 3
  1. max_height=native (người dùng muốn giữ gốc) -> copy
  2. nguồn cao hơn trần max_height               -> copy (fastcut dừng, báo 'Cần quyết định' theo on_reencode)
  3. fastcut copy được và hình <= ~6 Mbps        -> copy
  4. không copy được mà on_reencode != auto      -> copy (giữ đúng hành vi hỏi / bỏ qua)
  5. còn lại là phải mã hóa lại: < 20 phút       -> single
  6. HEVC (nghi GOP hở)                          -> single (SMART_FLASH_HEVC=1 để cho đi flash khi đã kiểm chứng trên phim thật)
  7. H.264 và >= 40 phút                         -> flash
  8. còn lại                                     -> single"""
import json, math, os, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hls
from hls import BadInput, Unsuitable, NATIVE_HEIGHT

LABEL = {"copy": "Cắt nhanh", "flash": "Siêu tốc", "single": "Một job"}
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
    mh = env.get("MAX_HEIGHT") or "1080"
    max_height = NATIVE_HEIGHT if mh in ("native", "0") else int(float(mh))
    cap = fenv(env, "CAP_MBPS", 5) or 5
    copy_mbps = fenv(env, "SMART_COPY_MBPS", 6)
    reencode = env.get("ON_REENCODE") or "ask"
    mbps = video_mbps(info, v, dur, path)

    blockers, copy_ok = [], True
    try:
        hls.check(info, max_height)
    except Unsuitable as e:
        copy_ok = False
        blockers.append({"code": getattr(e, "code", "other"), "detail": str(e)})

    warnings = []
    if min(w, h) > 1080 and max_height >= NATIVE_HEIGHT:
        warnings.append(f"nguồn {w}x{h} cao hơn 1080p, đang giữ gốc (native)")

    if max_height >= NATIVE_HEIGHT:
        route, why = "copy", "max_height=native: giữ chất lượng gốc, để fastcut xử lý"
    elif blockers and blockers[0]["code"] == "height":
        route, why = "copy", f"nguồn {w}x{h} cao hơn trần {max_height}p: để fastcut dừng và báo theo on_reencode ({reencode})"
    elif copy_ok and mbps <= copy_mbps:
        route, why = "copy", f"copy được, hình {mbps:.1f} Mbps <= {copy_mbps:g} Mbps: giữ nguyên chất lượng gốc, nhanh nhất"
    elif not copy_ok and reencode != "auto":
        route, why = "copy", f"không copy được ({blockers[0]['detail']}): làm theo on_reencode={reencode}"
    else:
        need = f"hình {mbps:.1f} Mbps nặng hơn {copy_mbps:g} Mbps, mã hóa lại xuống trần {cap:g} Mbps" if copy_ok \
            else f"không copy được ({blockers[0]['detail']}), mã hóa lại"
        if dur_min < fenv(env, "SMART_SHORT_MIN", 20):
            route, why = "single", f"{need}; phim {dur_min:.0f} phút quá ngắn để chia song song"
        elif codec == "hevc" and env.get("SMART_FLASH_HEVC") != "1":
            route, why = "single", f"{need}; HEVC có nguy cơ GOP hở làm rơi khung nên đi một job"
        elif codec == "h264" and dur_min >= fenv(env, "SMART_FLASH_MIN", 40):
            route, why = "flash", f"{need}; H.264 dài {dur_min:.0f} phút nên chia song song nhiều máy"
        elif codec == "hevc":
            route, why = "flash", f"{need}; HEVC dài {dur_min:.0f} phút, chia song song (có kiểm khung, lỗi thì tự lùi một job)"
        else:
            route, why = "single", f"{need}; một job đơn giản và ít lỗi"

    maxrate = int(max(500, (cap - 0.2) / 1.25 * 1000))
    if route == "copy":
        size = Path(path).stat().st_size * 1.06
        minutes = max(1, round(dur_min / 40))   # copy: chủ yếu chờ tải + đóng gói, thô
    else:
        size = dur * maxrate * 1000 / 8 * 1.05
        minutes = round(dur_min / REENCODE_X) if route == "single" else round(17 + max(10, dur_min / 12) / REENCODE_X)
    return {
        "video_id": env.get("VIDEO_ID", ""), "route": route, "label": LABEL[route], "cap_mbps": cap, "max_height": max_height,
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
