#!/usr/bin/env python3
"""Phần dùng chung cho fastcut.py và transcode.py.

- dò luồng bằng ffprobe, quyết định COPY hay MÃ HÓA LẠI hình, chuẩn hóa tiếng và phụ đề;
- một lần chạy ffmpeg tạo HLS fMP4 gồm: hình, MỌI luồng tiếng (mỗi tiếng một rendition);
- phụ đề chữ -> WebVTT (mỗi phụ đề một rendition), phụ đề ảnh (PGS, VobSub...) bị báo rõ là không hỗ trợ;
- ghi master.m3u8 với EXT-X-MEDIA đúng chuẩn.

Cây thư mục:
  master.m3u8
  video/ (hoặc video/<720p|1080p>/ khi nhiều mức)   init.mp4, segment_00000.m4s, index.m3u8
  audio/<ngôn ngữ>/       init.mp4, segment_*.m4s, index.m3u8
  subtitles/<ngôn ngữ>/   subtitles.vtt, index.m3u8
"""
import json, math, os, re, shutil, subprocess
from dataclasses import dataclass, field
from pathlib import Path

import sublang

AUDIO_KBPS = 192
SEG_TRY = [6, 4, 3, 2]  # giây, thử từ dài đến ngắn
# Mảnh nhắm tới dưới ~4 MB: Pages không có Range nên player phải tải trọn mảnh mới phát/tua được.
SEG_TARGET = int(os.environ.get("SEG_TARGET_BYTES") or 4_000_000)
# Không ghi edit list vào init.mp4: ExoPlayer (Media3) bỏ qua edit list có 2 entry, nên mốc lệch giữa hình và tiếng
# nếu chỉ nằm trong edit list sẽ mất ở app. Để mốc nằm thẳng trong timestamp mảnh thì mọi trình phát đọc giống nhau.
NO_EDITLIST = ["-hls_segment_options", "use_editlist=0"]
MUX_AUDIO = os.environ.get("MUX_AUDIO", "1") != "0"   # phim chỉ 1 tiếng: gộp tiếng vào mảnh hình (đặt 0 để tắt)
LIMIT = int(os.environ.get("FASTCUT_LIMIT_BYTES") or 24 * 1024 * 1024)  # dưới 25 MiB của Cloudflare Pages
ALLOW_HEVC_10BIT = os.environ.get("HEVC_10BIT", "1") != "0"   # HEVC Main 10 (x265 10-bit rất phổ biến)
DEFAULT_AUDIO_LANG = (os.environ.get("DEFAULT_AUDIO_LANG") or "ja").strip().lower()
MAX_FPS = 60.5
NATIVE_HEIGHT = 4320   # max_height=native: không loại video vì chiều cao
# profile H.264 mà trình phát phát được
PROFILES = {"Constrained Baseline": "42c0", "Baseline": "4200", "Main": "4d00", "High": "6400"}

TEXT_SUBS = {"subrip", "srt", "ass", "ssa", "mov_text", "webvtt", "text", "subviewer", "subviewer1",
             "microdvd", "sami", "realtext", "jacosub", "mpl2", "vplayer", "pjs", "stl", "aqtitle"}
IMAGE_SUBS = {"hdmv_pgs_subtitle": "PGS", "dvd_subtitle": "VobSub", "dvb_subtitle": "DVB",
              "xsub": "XSUB", "dvb_teletext": "Teletext"}

LANG2 = {"jpn": "ja", "eng": "en", "vie": "vi", "kor": "ko", "chi": "zh", "zho": "zh", "cmn": "zh", "yue": "zh",
         "fre": "fr", "fra": "fr", "ger": "de", "deu": "de", "spa": "es", "por": "pt", "rus": "ru", "ita": "it",
         "tha": "th", "ind": "id", "may": "ms", "msa": "ms", "ara": "ar", "hin": "hi", "tur": "tr", "pol": "pl",
         "dut": "nl", "nld": "nl", "swe": "sv", "fil": "fil", "ukr": "uk", "heb": "he", "cze": "cs", "ces": "cs"}
VI_NAMES = {"ja": "Tiếng Nhật", "en": "Tiếng Anh", "vi": "Tiếng Việt", "ko": "Tiếng Hàn", "zh": "Tiếng Trung",
            "fr": "Tiếng Pháp", "de": "Tiếng Đức", "es": "Tiếng Tây Ban Nha", "pt": "Tiếng Bồ Đào Nha",
            "ru": "Tiếng Nga", "it": "Tiếng Ý", "th": "Tiếng Thái", "id": "Tiếng Indonesia", "ms": "Tiếng Mã Lai",
            "ar": "Tiếng Ả Rập", "hi": "Tiếng Hindi", "tr": "Tiếng Thổ Nhĩ Kỳ", "pl": "Tiếng Ba Lan",
            "nl": "Tiếng Hà Lan", "sv": "Tiếng Thụy Điển"}


def pick_seg(avg_bytes_per_s):
    """Độ dài mảnh dài nhất (6, 4, 3, 2 giây) mà mảnh, ước tính gấp 1,5 lần mức trung bình, còn dưới SEG_TARGET."""
    return next((x for x in SEG_TRY if avg_bytes_per_s * x * 1.5 <= SEG_TARGET), SEG_TRY[-1])


class Unsuitable(Exception):
    """Video không hợp để cắt thẳng: hãy mã hóa lại (mã thoát 2).
    code: mã lý do ngắn (height, profile, pixfmt, interlaced, rotation, fps, bitrate, codec, copy, other)."""

    def __init__(self, msg="", code="other"):
        super().__init__(msg)
        self.code = code


class BadInput(Exception):
    """File nguồn hỏng hoặc không đọc được: dừng hẳn (mã thoát 3)."""


# ----------------------------------------------------------------------------- dò file
def probe(path):
    try:
        out = subprocess.check_output(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json",
                                       str(path)], stderr=subprocess.PIPE)
    except subprocess.CalledProcessError as e:
        raise BadInput("ffprobe không đọc được file (hỏng hoặc không phải video): "
                       + (e.stderr.decode(errors="replace").strip()[:300] or "không rõ lỗi")) from None
    info = json.loads(out)
    if not info.get("streams"):
        raise BadInput("file không có luồng nào")
    return info


def duration_of(info):
    try:
        d = float(info["format"]["duration"])
    except (KeyError, TypeError, ValueError):
        raise BadInput("không xác định được thời lượng (file bị cắt cụt hoặc hỏng)") from None
    if not d > 0:
        raise BadInput("thời lượng bằng 0 (file hỏng)")
    return d


def main_video(info):
    """Luồng hình chính (bỏ ảnh bìa đính kèm trong MKV/MP4)."""
    for s in info["streams"]:
        if s.get("codec_type") == "video" and not (s.get("disposition") or {}).get("attached_pic"):
            return s
    return None


def fps_of(v):
    for key in ("avg_frame_rate", "r_frame_rate"):
        try:
            n, d = str(v.get(key, "0/0")).split("/")
            if int(d) and int(n):
                return int(n) / int(d)
        except ValueError:
            pass
    return 0.0


# ----------------------------------------------------------------------------- tiếng + phụ đề
@dataclass
class Track:
    kind: str                 # audio | subtitles
    index: int                # chỉ số luồng tuyệt đối trong file nguồn
    codec: str
    lang: str | None
    name: str
    dir: str                  # ví dụ audio/ja
    default: bool = False
    forced: bool = False
    src_default: bool = False
    action: str = ""          # copy | aac | webvtt
    channels: int = 0
    note: str = ""
    side: object = None        # file tiếng đã đổi sẵn (fastcut.solo_encode)
    side_start: float = 0.0


def lang_code(tags):
    raw = (tags.get("language") or "").strip().lower()
    if not raw or raw in {"und", "unk", "mis", "zxx", "mul"}:
        return None
    if len(raw) == 3:
        raw = LANG2.get(raw, raw)
    return re.sub(r"[^a-z0-9-]", "", raw) or None


def _label(tags, lang, kind, n):
    title = re.sub(r"[\"\r\n]", "'", (tags.get("title") or "").strip())[:60]
    if title:
        return title
    if lang:
        return VI_NAMES.get(lang.split("-")[0]) or lang.upper()
    return f"{'Âm thanh' if kind == 'audio' else 'Phụ đề'} {n}"


def _uniq(base, used):
    name, i = base, 2
    while name in used:
        name, i = f"{base}-{i}", i + 1
    used.add(name)
    return name


def tracks(info):
    """(danh sách tiếng, danh sách phụ đề dùng được, danh sách mục bị bỏ kèm lý do)."""
    audio, subs, skipped = [], [], []
    used = {"audio": set(), "subtitles": set()}
    names = {"audio": set(), "subtitles": set()}
    na = ns = 0
    for s in info["streams"]:
        kind = s.get("codec_type")
        if kind not in ("audio", "subtitle"):
            continue
        tags = {k.lower(): v for k, v in (s.get("tags") or {}).items()}
        disp = s.get("disposition") or {}
        codec = s.get("codec_name") or "unknown"
        lang = lang_code(tags)
        if kind == "audio":
            na += 1
            ch = int(s.get("channels") or 0)
            if codec == "unknown" or ch <= 0:
                skipped.append(f"tiếng #{na} ({codec}): không giải mã được, bị bỏ")
                continue
            group, n = "audio", na
        else:
            ns += 1
            if os.environ.get("NO_SUBS") == "true":   # dashboard: "Bỏ sub có sẵn trong file"
                continue
            code, why = sublang.from_tag(tags.get("language"))   # chỉ giữ tiếng Việt và tiếng Anh, thiếu thẻ thì không đoán
            if not code:
                skipped.append(f"phụ đề #{ns} ({codec}): {why}")
                continue
            lang = code   # chuẩn hóa vie/Vietnamese/vi-VN -> vi, eng/English/en-US -> en
            if codec in IMAGE_SUBS:
                skipped.append(f"phụ đề #{ns} ({IMAGE_SUBS[codec]}, {lang or 'không rõ ngôn ngữ'}): "
                               "phụ đề dạng ảnh, KHÔNG chuyển được sang WebVTT nên bị bỏ")
                continue
            if codec not in TEXT_SUBS:
                skipped.append(f"phụ đề #{ns} ({codec}): định dạng không hỗ trợ, bị bỏ")
                continue
            group, n = "subtitles", ns
        label = _uniq(_label(tags, lang, "audio" if kind == "audio" else "sub", n), names[group])
        sub_dir = f"{group}/" + _uniq(lang or ("a" if kind == "audio" else "s") + str(n), used[group])
        t = Track(group, s["index"], codec, lang, label, sub_dir, forced=bool(disp.get("forced")),
                  src_default=bool(disp.get("default")))
        if kind == "audio":
            t.channels = ch
            if codec == "aac" and s.get("profile") == "LC" and ch <= 2:
                t.action, t.note = "copy", f"AAC LC {ch}ch"
            else:
                t.action, t.note = "aac", f"{codec} {ch}ch -> AAC stereo {AUDIO_KBPS}k"
            audio.append(t)
        else:
            t.action, t.note = "webvtt", f"{codec} -> WebVTT"
            subs.append(t)
    if audio:
        first = (next((t for t in audio if t.lang and t.lang.split("-")[0] == DEFAULT_AUDIO_LANG), None)
                 or next((t for t in audio if t.src_default), None) or audio[0])
        first.default = True
    subs.sort(key=lambda t: (sublang.rank(t.lang), t.forced))   # Việt trước Anh; bản đủ trước bản forced (sort ổn định)
    i = sublang.pick_default([(t.lang, t.forced) for t in subs])
    if i is not None:
        subs[i].default = True   # mặc định: tiếng Việt, không có thì tiếng Anh
    return audio, subs, skipped


# ----------------------------------------------------------------------------- quyết định hình
@dataclass
class Plan:
    v: dict
    fps: float
    duration: float
    audio: list = field(default_factory=list)
    subs: list = field(default_factory=list)
    skipped: list = field(default_factory=list)

    @property
    def vcodec(self):
        return self.v["codec_name"]


def check(info, max_height):
    """Hình có thể COPY vào HLS fMP4 không? Trả về Plan; ném Unsuitable (kèm lý do) nếu không;
    ném BadInput nếu file hỏng."""
    if max_height in (None, 0, "native"):
        max_height = NATIVE_HEIGHT
    v = main_video(info)
    if not v:
        raise Unsuitable("file không có luồng video", "codec")
    duration = duration_of(info)
    codec, pix = v.get("codec_name"), v.get("pix_fmt")
    if not pix or not v.get("width") or not v.get("height"):
        raise BadInput("không đọc được thông số hình (file bị cắt cụt hoặc hỏng)")
    if codec not in ("h264", "hevc", "av1"):
        raise Unsuitable(f"hình là {codec}, chỉ copy được H.264, H.265 hoặc AV1", "codec")
    prof = v.get("profile")
    if codec == "h264":
        # yuvj420p = yuv420p dải full-range (cờ trong SPS giữ nguyên khi copy), trình phát đọc cờ này
        if pix not in ("yuv420p", "yuvj420p"):
            raise Unsuitable(f"định dạng điểm ảnh {pix} (H.264 cần yuv420p 8-bit)", "pixfmt")
        if prof not in PROFILES:
            raise Unsuitable(f"profile H.264 '{prof}' trình phát không phát được", "profile")
    elif codec == "av1":
        if prof != "Main" or pix not in ("yuv420p", "yuv420p10le"):
            raise Unsuitable(f"AV1 profile '{prof}' / điểm ảnh {pix} (chỉ copy Main 8 hoặc 10-bit 4:2:0)", "profile")
    else:
        if pix == "yuv420p" and prof == "Main":
            pass
        elif pix == "yuv420p10le" and prof == "Main 10":
            if not ALLOW_HEVC_10BIT:
                raise Unsuitable("HEVC 10-bit (Main 10) đang bị tắt bằng HEVC_10BIT=0", "profile")
        else:
            raise Unsuitable(f"HEVC profile '{prof}' / điểm ảnh {pix} không nằm trong Main hoặc Main 10", "profile")
    if v.get("field_order") not in (None, "progressive", "unknown"):
        raise Unsuitable(f"video xen kẽ ({v.get('field_order')}), HLS cần video tuần tự", "interlaced")
    rot = [sd.get("rotation", 0) for sd in v.get("side_data_list", []) if "rotation" in sd]
    rot.append(float(v.get("tags", {}).get("rotate", 0) or 0))
    if any(int(r) % 360 for r in rot):
        raise Unsuitable("video bị xoay bằng metadata, HLS sẽ mất thông tin xoay", "rotation")
    if max_height < NATIVE_HEIGHT and min(v["width"], v["height"]) > max_height + 16:
        raise Unsuitable(f"video {v['width']}x{v['height']} cao hơn trần {max_height}p", "height")
    fps = fps_of(v)
    if not fps:
        raise Unsuitable("không xác định được khung hình/giây", "fps")
    if fps > MAX_FPS:
        raise Unsuitable(f"{fps:.1f} khung/giây vượt giới hạn {MAX_FPS:g}", "fps")
    audio, subs, skipped = tracks(info)
    return Plan(v, fps, duration, audio, subs, skipped)


# ----------------------------------------------------------------------------- chạy ffmpeg
def run(cmd):
    print("+", " ".join(map(str, cmd)), flush=True)
    subprocess.run(cmd, check=True)


def hls_run(src, out, seg, videos, audio, filter_complex=None, extra=(), mux=False):
    """MỘT lần ffmpeg cho hình + mọi tiếng, cùng bộ ghép nên hình/tiếng không lệch nhau.
    videos: [{'dir', 'map', 'opts': [(cờ, giá trị)]}]
    mux=True (chỉ khi 1 hình + 1 tiếng): tiếng nằm chung trong mảnh hình, không có luồng tiếng riêng."""
    mux = mux and len(videos) == 1 and len(audio) == 1
    out = Path(out)
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "warning", "-nostdin", "-y", "-i", str(src)]
    # tiếng đã đổi sẵn (fastcut.solo_encode): thêm làm input phụ rồi copy. -itsoffset = start_time của file phụ để giữ nguyên mốc.
    side = {}
    for j, a in enumerate(audio):
        if a.side:
            side[j] = len(side) + 1
            cmd += ["-itsoffset", f"{a.side_start:.6f}", "-i", str(a.side)]
    if filter_complex:
        cmd += ["-filter_complex", filter_complex]
    vsm = []
    for i, v in enumerate(videos):
        cmd += ["-map", v["map"]]
        for flag, val in v["opts"]:
            cmd += [f"-{flag}:v:{i}", str(val)]
        vsm.append(f"v:{i},name:{v['dir']}")
    for j, a in enumerate(audio):
        cmd += ["-map", f"{side[j]}:a:0" if a.side else f"0:{a.index}"]
        if a.action == "copy" or a.side:
            cmd += [f"-c:a:{j}", "copy"]
        else:
            cmd += [f"-c:a:{j}", "aac", f"-b:a:{j}", f"{AUDIO_KBPS}k", f"-ac:a:{j}", "2", f"-ar:a:{j}", "48000"]
        vsm.append(f"a:{j},name:{a.dir}")
    if mux:
        vsm = [f"v:0,a:0,name:{videos[0]['dir']}"]
    cmd += ["-map_metadata", "-1", "-map_chapters", "-1", *extra,
            "-f", "hls", "-hls_time", str(seg), "-hls_playlist_type", "vod", "-hls_segment_type", "fmp4", *NO_EDITLIST,
            "-hls_flags", "independent_segments", "-hls_fmp4_init_filename", "init.mp4",
            "-hls_segment_filename", f"{out}/%v/segment_%05d.m4s",
            "-var_stream_map", " ".join(vsm), f"{out}/%v/index.m3u8"]
    run(cmd)


def read_playlist(d):
    """(tên init, [(tên file, thời lượng, dung lượng)]) của một media playlist."""
    d = Path(d)
    init, segs, dur = None, [], None
    for line in (d / "index.m3u8").read_text().splitlines():
        if line.startswith("#EXT-X-MAP:"):
            init = re.search(r'URI="([^"]+)"', line).group(1)
        elif line.startswith("#EXTINF:"):
            dur = float(line[8:].split(",")[0])
        elif line and not line.startswith("#"):
            segs.append((line, dur, (d / line).stat().st_size))
    return init, segs


def fix_inits(out, dirs):
    """ffmpeg đặt tên init_0.mp4, init_1.mp4... khi có nhiều rendition; đổi về init.mp4 trong từng thư mục."""
    for rel in dirs:
        pl = Path(out) / rel / "index.m3u8"
        text = pl.read_text()
        m = re.search(r'#EXT-X-MAP:URI="([^"]+)"', text)
        if not m:
            raise Unsuitable(f"{rel}: playlist không có EXT-X-MAP (thiếu init)")
        if m.group(1) != "init.mp4":
            (pl.parent / m.group(1)).rename(pl.parent / "init.mp4")
            pl.write_text(text.replace(f'URI="{m.group(1)}"', 'URI="init.mp4"'))


def first_pts(playlist, kind="v"):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", f"{kind}:0", "-read_intervals", "%+#30",
                        "-show_entries", "packet=pts_time", "-of", "csv=p=0", str(playlist)],
                       capture_output=True, text=True)
    vals = [float(x) for x in r.stdout.split() if re.fullmatch(r"-?\d+(\.\d+)?", x)]
    return min(vals) if vals else None


def first_is_keyframe(playlist):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-read_intervals", "%+#1",
                        "-show_entries", "packet=flags", "-of", "csv=p=0", str(playlist)],
                       capture_output=True, text=True)
    return r.stdout.strip().startswith("K")


def ts_delta(info, v, first_video_playlist):
    """Bộ ghép MP4 dời mốc thời gian của hình (do B-frame). Phụ đề phải dời đúng bằng thế."""
    got = first_pts(first_video_playlist)
    if got is None:
        return 0.0
    src = float(v.get("start_time") or 0) - float(info["format"].get("start_time") or 0)
    delta = got - src
    return delta if abs(delta) < 5 else 0.0


def extract_subs(src, out, subs, delta, duration):
    """Mỗi phụ đề -> subtitles.vtt (WebVTT) + index.m3u8 một mảnh. Phụ đề nào lỗi thì bị bỏ, trả về danh sách bỏ."""
    out, bad = Path(out), []

    def cmd_for(items):
        c = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-i", str(src)]
        for t in items:
            d = out / t.dir
            d.mkdir(parents=True, exist_ok=True)
            c += ["-map", f"0:{t.index}", "-c:s", "webvtt", "-output_ts_offset", f"{delta:.6f}",
                  "-f", "webvtt", str(d / "subtitles.vtt")]
        return c

    if not subs:
        return bad
    try:
        run(cmd_for(subs))
        ok = list(subs)
    except subprocess.CalledProcessError:
        ok = []
        for t in subs:   # một phụ đề hỏng không được kéo theo cả bộ
            try:
                run(cmd_for([t]))
                ok.append(t)
            except subprocess.CalledProcessError:
                shutil.rmtree(out / t.dir, ignore_errors=True)
                bad.append(f"phụ đề {t.name} ({t.codec}): ffmpeg không chuyển được sang WebVTT, bị bỏ")
    for t in ok:
        d = out / t.dir
        if not (d / "subtitles.vtt").exists() or not (d / "subtitles.vtt").read_bytes().startswith(b"WEBVTT"):
            shutil.rmtree(d, ignore_errors=True)
            bad.append(f"phụ đề {t.name} ({t.codec}): tệp WebVTT rỗng/không hợp lệ, bị bỏ")
            continue
        (d / "index.m3u8").write_text("\n".join([
            "#EXTM3U", "#EXT-X-VERSION:7", f"#EXT-X-TARGETDURATION:{math.ceil(duration)}",
            "#EXT-X-MEDIA-SEQUENCE:0", "#EXT-X-PLAYLIST-TYPE:VOD",
            f"#EXTINF:{duration:.3f},", "subtitles.vtt", "#EXT-X-ENDLIST"]) + "\n")
    good = {t.dir for t in ok if (out / t.dir / "index.m3u8").exists()}
    subs[:] = [t for t in subs if t.dir in good]
    return bad


# ----------------------------------------------------------------------------- master + codec
def codec_of_init(path):
    """Chuỗi CODECS thật, đọc từ avcC/hvcC/av1C trong init.mp4."""
    data = Path(path).read_bytes()
    i = data.find(b"avcC")
    if i >= 0:
        return f"avc1.{data[i + 5]:02x}{data[i + 6]:02x}{data[i + 7]:02x}"
    i = data.find(b"hvcC")
    if i >= 0:
        b = data[i + 4:i + 4 + 13]
        space, tier, idc = b[1] >> 6, (b[1] >> 5) & 1, b[1] & 0x1F
        compat = int.from_bytes(b[2:6], "big")
        rev = int(f"{compat:032b}"[::-1], 2)
        cons = list(b[6:12])
        while cons and cons[-1] == 0:
            cons.pop()
        tail = "".join("." + f"{c:02X}" for c in cons) or ".B0"
        return f"hvc1.{'ABC'[space - 1] if space else ''}{idc}.{rev:X}.{'H' if tier else 'L'}{b[12]}{tail}"
    i = data.find(b"av1C")
    if i >= 0:   # av01.<profile>.<level><tier>.<số bit>
        b = data[i + 4:i + 8]
        tier = "H" if b[2] & 0x80 else "M"
        depth = 12 if b[2] & 0x20 else 10 if b[2] & 0x40 else 8
        return f"av01.{b[1] >> 5}.{b[1] & 0x1F:02d}{tier}.{depth:02d}"
    raise Unsuitable("init.mp4 không chứa avcC/hvcC/av1C, không xác định được CODECS")


def stats(d):
    init, segs = read_playlist(d)
    total_b, total_d = sum(s[2] for s in segs), sum(s[1] for s in segs)
    peak = max(s[2] * 8 / max(s[1], 0.5) for s in segs)
    return {"peak": peak, "avg": total_b * 8 / max(total_d, 0.001), "segments": len(segs),
            "biggest": max(s[2] for s in segs), "init": init}


def write_master(out, renditions, audio, subs, muxed=False):
    """renditions: [{'dir','w','h','fps','codec','peak','avg'}] mức cao nhất đứng đầu.
    muxed: tiếng đã nằm trong mảnh hình, không ghi EXT-X-MEDIA cho tiếng (vẫn khai báo codec tiếng)."""
    out = Path(out)
    lines = ["#EXTM3U", "#EXT-X-VERSION:7", "#EXT-X-INDEPENDENT-SEGMENTS"]
    separate = [] if muxed else audio
    ast = {t.dir: stats(out / t.dir) for t in separate}
    for t in separate:
        a = [f'TYPE=AUDIO,GROUP-ID="audio",NAME="{t.name}"']
        if t.lang:
            a.append(f'LANGUAGE="{t.lang}"')
        a += [f"DEFAULT={'YES' if t.default else 'NO'}", "AUTOSELECT=YES",
              f'CHANNELS="{min(t.channels, 2) or 2}"', f'URI="{t.dir}/index.m3u8"']
        lines.append("#EXT-X-MEDIA:" + ",".join(a))
    for t in subs:
        a = [f'TYPE=SUBTITLES,GROUP-ID="subs",NAME="{t.name}"']
        if t.lang:
            a.append(f'LANGUAGE="{t.lang}"')
        a += [f"DEFAULT={'YES' if t.default else 'NO'}", "AUTOSELECT=YES", f"FORCED={'YES' if t.forced else 'NO'}",
              f'URI="{t.dir}/index.m3u8"']
        lines.append("#EXT-X-MEDIA:" + ",".join(a))
    a_peak = max((s["peak"] for s in ast.values()), default=0)
    a_avg = max((s["avg"] for s in ast.values()), default=0)
    for r in renditions:
        attrs = [f"BANDWIDTH={math.ceil(r['peak'] + a_peak)}", f"AVERAGE-BANDWIDTH={math.ceil(r['avg'] + a_avg)}",
                 f"RESOLUTION={r['w']}x{r['h']}", f"FRAME-RATE={r['fps']:.3f}",
                 f'CODECS="{r["codec"]}{",mp4a.40.2" if audio else ""}"']
        if separate:
            attrs.append('AUDIO="audio"')
        if subs:
            attrs.append('SUBTITLES="subs"')
        lines += ["#EXT-X-STREAM-INF:" + ",".join(attrs), f"{r['dir']}/index.m3u8"]
    (out / "master.m3u8").write_text("\n".join(lines) + "\n")


def rendition_info(out, vdir, v_w, v_h, fps):
    st = stats(Path(out) / vdir)
    return {"dir": vdir, "w": v_w, "h": v_h, "fps": fps, "peak": st["peak"], "avg": st["avg"],
            "codec": codec_of_init(Path(out) / vdir / "init.mp4")}


def describe(plan_audio, plan_subs, skipped):
    """Nhật ký quyết định cho tiếng và phụ đề."""
    for i, t in enumerate(plan_audio, 1):
        print(f"  Tiếng {i}: [{t.lang or 'không rõ ngôn ngữ'}] \"{t.name}\" {t.note}"
              f"{' (MẶC ĐỊNH)' if t.default else ''} -> {t.dir}")
    for i, t in enumerate(plan_subs, 1):
        print(f"  Phụ đề {i}: [{t.lang or 'không rõ ngôn ngữ'}] \"{t.name}\" {t.note}"
              f"{' (MẶC ĐỊNH)' if t.default else ''} -> {t.dir}")
    for s in skipped:
        if "bị lọc do ngôn ngữ ngoài phạm vi" in s:   # lọc theo chính sách, không phải lỗi: chỉ ghi log, không tạo cảnh báo
            print(f"  LỌC: {s}")
            continue
        print(f"  BỎ QUA: {s}")
        print(f"::warning title=Bỏ qua luồng::{s}")


def meta_tracks(audio, subs, skipped):
    f = lambda t: {"lang": t.lang, "name": t.name, "dir": t.dir, "codec": t.codec, "action": t.action,
                   "default": t.default}
    return {"audio": [f(t) for t in audio], "subtitles": [f(t) for t in subs], "skipped": skipped}


def dims(init):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                        "-of", "csv=p=0", str(init)], capture_output=True, text=True)
    w, h = r.stdout.strip().split(",")[:2]
    return int(w), int(h)


def finalize(src, out, info, v, fps, vdirs, audio, subs, skipped, duration, meta_extra, muxed=False):
    """Sau khi ffmpeg chạy xong: sửa tên init, kiểm tra, làm phụ đề, ghi master.m3u8 và trả về meta.
    vdirs: các thư mục hình, mức cao nhất đứng đầu."""
    out = Path(out)
    adirs = [] if muxed else [t.dir for t in audio]
    fix_inits(out, vdirs + adirs)
    for rel in vdirs + adirs:
        if not read_playlist(out / rel)[1]:
            raise Unsuitable(f"{rel}: không cắt ra được mảnh nào")
    if not first_is_keyframe(out / vdirs[0] / "index.m3u8"):
        raise Unsuitable("mảnh hình đầu tiên không bắt đầu bằng keyframe")
    delta = ts_delta(info, v, out / vdirs[0] / "index.m3u8")
    skipped = list(skipped) + extract_subs(src, out, subs, delta, duration)
    rends = []
    for d in vdirs:
        w, h = dims(out / d / "init.mp4")
        rends.append(rendition_info(out, d, w, h, fps))
    write_master(out, rends, audio, subs, muxed=muxed)
    size = sum(p.stat().st_size for p in out.rglob("*") if p.is_file())
    meta = {"duration": round(duration, 2), "renditions": [f"{min(r['w'], r['h'])}p" for r in rends],
            "bytes": size, "codec": rends[0]["codec"], "muxed": bool(muxed), "ts_delta": round(delta, 6), **meta_extra,
            **meta_tracks(audio, subs, skipped)}
    return meta, skipped
