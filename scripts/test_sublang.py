#!/usr/bin/env python3
"""Thử chính sách phụ đề chỉ Việt/Anh: sublang, hls.tracks + write_master, magnet.keep_vi_en, subedit.local_subs.
Chạy: python3 scripts/test_sublang.py   (không cần ffmpeg, không cần mạng)"""
import io, json, os, sys, tempfile
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import hls, magnet, sublang, subedit   # noqa: E402

fails = []


def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  {extra}" if extra and not cond else ""))
    if not cond:
        fails.append(name)


# ---- thẻ metadata (phụ đề nhúng)
for raw, want in [("vi", "vi"), ("vie", "vi"), ("Vietnamese", "vi"), ("vi-VN", "vi"), ("en", "en"), ("eng", "en"),
                  ("English", "en"), ("en-US", "en"), ("jpn", None), ("Danish", None), ("fre", None), ("und", None),
                  ("", None), (None, None)]:
    check(f"from_tag({raw!r}) -> {want}", sublang.from_tag(raw)[0] == want)
check("tag ngoài phạm vi báo 'bị lọc'", "bị lọc do ngôn ngữ ngoài phạm vi" in sublang.from_tag("jpn")[1])
check("tag thiếu báo 'không rõ', không lẫn với 'bị lọc'",
      "không rõ ngôn ngữ" in sublang.from_tag("und")[1] and "bị lọc" not in sublang.from_tag("und")[1])

# ---- tên file (sub rời)
for path, want in [("Subs/2_English.srt", "en"), ("Subs/10_Vietnamese.srt", "vi"), ("Show.S01E01.vie.srt", "vi"),
                   ("Movie.en.srt", "en"), ("Movie.2020.English.SDH.srt", "en"), ("Subs/Vietnamese/ep01.srt", "vi"),
                   ("Subs/en/ep01.srt", "en"), ("Subs/9_Danish.srt", None), ("Movie_jpn.srt", None),
                   ("Rocky VI.srt", None), ("English.Teacher.S01E01.srt", None), ("Subs/Show/ep1.srt", None)]:
    check(f"from_path({path!r}) -> {want}", sublang.from_path(path)[0] == want)
check("Danish = ngoài phạm vi", "bị lọc do ngôn ngữ ngoài phạm vi: Danish" in sublang.from_path("Subs/9_Danish.srt")[1])
check("tên mơ hồ = không rõ", "bỏ qua vì không rõ ngôn ngữ" in sublang.from_path("Subs/Show/ep1.srt")[1])


# ---- hls.tracks: phụ đề nhúng
def sub(idx, lang, codec="subrip", forced=0, title=None):
    tags = {"language": lang} if lang is not None else {}
    if title:
        tags["title"] = title
    return {"index": idx, "codec_type": "subtitle", "codec_name": codec, "tags": tags, "disposition": {"forced": forced}}


info = {"streams": [
    {"index": 0, "codec_type": "video", "codec_name": "h264"},
    {"index": 1, "codec_type": "audio", "codec_name": "aac", "channels": 2, "profile": "LC", "tags": {"language": "jpn"}},
    sub(2, "eng"), sub(3, "jpn"), sub(4, "dan"), sub(5, "vie"), sub(6, "fre"), sub(7, None), sub(8, "und"),
    sub(9, "Vietnamese", forced=1), sub(10, "hdmv_pgs", codec="hdmv_pgs_subtitle"), sub(11, "eng", codec="hdmv_pgs_subtitle"),
]}
audio, subs, skipped = hls.tracks(info)
check("giữ đúng track Việt/Anh nhúng (đủ codec)", sorted(t.index for t in subs) == [2, 5, 9], [t.index for t in subs])
check("Việt đứng trước Anh", [t.lang for t in subs] == ["vi", "vi", "en"], [t.lang for t in subs])
check("bản đủ đứng trước bản forced trong cùng ngôn ngữ", [t.index for t in subs][:2] == [5, 9])
check("đúng một mặc định, là tiếng Việt (bản đủ)", [t.index for t in subs if t.default] == [5])
check("thư mục chuẩn hóa vi / vi-2 / en", [t.dir for t in subs] == ["subtitles/vi", "subtitles/vi-2", "subtitles/en"], [t.dir for t in subs])
txt = "\n".join(skipped)
check("Japanese/Danish/French bị lọc có lý do", txt.count("bị lọc do ngôn ngữ ngoài phạm vi") == 4, txt)   # jpn, dan, fre và mã lạ hdmv_pgs
check("thiếu thẻ/und: báo không rõ ngôn ngữ", txt.count("bỏ qua vì không rõ ngôn ngữ") == 2, txt)
check("phụ đề ảnh Anh vẫn giữ lý do codec cũ", "KHÔNG chuyển được sang WebVTT" in txt, txt)
check("audio không bị ảnh hưởng", len(audio) == 1 and audio[0].lang == "ja" and audio[0].default)

# không có tiếng Việt -> mặc định tiếng Anh
_, subs_en, _ = hls.tracks({"streams": info["streams"][:3] + [sub(3, "jpn")]})
check("chỉ có Anh: Anh là mặc định", [(t.lang, t.default) for t in subs_en] == [("en", True)])
# không có Việt/Anh -> không có phụ đề nào
_, subs_none, sk = hls.tracks({"streams": [info["streams"][0], sub(2, "jpn"), sub(3, "fra")]})
check("chỉ ngôn ngữ khác: không có phụ đề", subs_none == [] and len(sk) == 2)
# nhiều hơn 12 track Việt/Anh: không bị loại vì giới hạn
many = {"streams": [info["streams"][0]] + [sub(i + 2, "eng" if i % 2 else "vie") for i in range(20)]}
_, subs_many, _ = hls.tracks(many)
check("20 track Việt/Anh đều giữ (không còn trần 12)", len(subs_many) == 20 and len({t.dir for t in subs_many}) == 20)
# NO_SUBS vẫn thắng
os.environ["NO_SUBS"] = "true"
check("NO_SUBS=true vẫn bỏ hết", hls.tracks(many)[1] == [])
del os.environ["NO_SUBS"]

# ---- master: cả hai ngôn ngữ xuất hiện, đúng một DEFAULT=YES là tiếng Việt
with tempfile.TemporaryDirectory() as d:
    out = Path(d)
    (out / "video").mkdir()
    (out / "video" / "index.m3u8").write_text("#EXTM3U\n#EXT-X-MAP:URI=\"init.mp4\"\n#EXTINF:6.0,\nsegment_00000.m4s\n#EXT-X-ENDLIST\n")
    (out / "video" / "segment_00000.m4s").write_bytes(b"x" * 100)
    (out / "video" / "init.mp4").write_bytes(b"x")
    r = [{"dir": "video", "w": 1280, "h": 720, "fps": 24.0, "peak": 1e6, "avg": 1e6, "codec": "avc1.640028"}]
    hls.write_master(out, r, [], [t for t in subs if t.index != 9], muxed=True)
    m = (out / "master.m3u8").read_text()
    lines = [l for l in m.splitlines() if "TYPE=SUBTITLES" in l]
    check("master có cả vi và en", any('LANGUAGE="vi"' in l for l in lines) and any('LANGUAGE="en"' in l for l in lines), m)
    check("master: chỉ sub Việt DEFAULT=YES", [("vi" in l.split('LANGUAGE="')[1][:2], "DEFAULT=YES" in l) for l in lines] == [(True, True), (False, False)], m)
    check("master: không có ngôn ngữ khác", not any(f'LANGUAGE="{x}"' in m for x in ("ja", "da", "fr")))
    check("master: DEFAULT=YES kèm AUTOSELECT=YES", all("AUTOSELECT=YES" in l for l in lines if "DEFAULT=YES" in l))

# ---- magnet.keep_vi_en (sub rời, trước khi tải)
files = [{"i": i, "path": p, "size": 100} for i, p in enumerate(
    ["Subs/2_English.srt", "Subs/9_Danish.srt", "Subs/10_Vietnamese.srt", "Subs/3_Japanese.srt", "Subs/ep1.srt"])]
buf = io.StringIO()
with redirect_stdout(buf):
    kept = magnet.keep_vi_en(files)
log = buf.getvalue()
check("magnet: chỉ tải Anh + Việt", [x["i"] for x in kept] == [0, 2], [x["i"] for x in kept])
check("magnet: Danish/Japanese chỉ ghi log lọc, không cảnh báo", log.count("LỌC sub") == 2 and "::warning" in log and log.count("::warning") == 1, log)

# ---- subedit.local_subs
with tempfile.TemporaryDirectory() as d:
    f = Path(d)
    for k, (p, ext) in enumerate([("Subs/2_English.srt", ".srt"), ("Subs/9_Danish.srt", ".srt"), ("Subs/5_Vietnamese.srt", ".srt"), ("Subs/x.srt", ".srt")]):
        (f / f"{k}{ext}").write_bytes(b"1\n00:00:01,000 --> 00:00:02,000\nhi\n")
        (f / f"{k}.name").write_text(p, encoding="utf-8")
    buf = io.StringIO()
    with redirect_stdout(buf):
        items, fl = subedit.local_subs(f)
    check("local_subs: chỉ Việt + Anh, Việt trước", [(i["lang"], i["default"]) for i in items] == [("vi", True), ("en", False)], items)
    check("local_subs: không đọc file ngoài phạm vi", set(fl) == {"0", "2"}, set(fl))

print("\nTẤT CẢ ĐẠT" if not fails else f"\nLỖI: {len(fails)} mục: {fails}")
sys.exit(1 if fails else 0)
