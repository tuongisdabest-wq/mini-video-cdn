#!/usr/bin/env python3
"""Chính sách ngôn ngữ phụ đề: CHỈ giữ tiếng Việt (vi) và tiếng Anh (en).

Dùng chung cho:
  - hls.py     tracks(): phụ đề NHÚNG trong video (đọc thẻ language của luồng, không đoán);
  - magnet.py  chọn sub rời cần tải; subedit.py local_subs(): gắn sub rời từ torrent (đọc từ tên file).

Mỗi hàm trả về (mã, lý do):
  mã = "vi" | "en"  -> giữ lại;
  mã = None         -> bỏ, lý do là một câu tiếng Việt cho người đọc log, tách hai loại (đầu câu khác nhau):
                       "bị lọc do ngôn ngữ ngoài phạm vi: ..." (biết rõ là ngôn ngữ khác) và
                       "bỏ qua vì không rõ ngôn ngữ ..." (thiếu thẻ, tên file mơ hồ: KHÔNG đoán).
Quy tắc ưu tiên mặc định: tiếng Việt, không có thì tiếng Anh (xem pick_default / order).
Bản JavaScript tương ứng nằm ở dashboard/app.html (subLang); sửa một nơi thì sửa cả hai.
"""
import re
import unicodedata
from pathlib import Path

KEEP = ("vi", "en")   # đồng thời là thứ tự ưu tiên
KEEP_NAMES = {"vi": "Tiếng Việt", "en": "Tiếng Anh"}

# từ nhận diện tiếng Việt / tiếng Anh (đã bỏ dấu cách, chữ thường)
_VI = {"vi", "vie", "viet", "vietnamese", "vietsub", "việt", "vi-vn"}
_EN = {"en", "eng", "english", "engsub"}

# ngôn ngữ khác: chỉ để báo đúng lý do "ngoài phạm vi" (mã ISO 639-1 -> (tên, các cách viết))
_OTHER = {
    "ja": ("Japanese", "jpn japanese"), "ko": ("Korean", "kor korean"),
    "zh": ("Chinese", "chi zho cmn yue chs cht chinese mandarin cantonese"),
    "fr": ("French", "fre fra french"), "de": ("German", "ger deu german"),
    "es": ("Spanish", "spa spanish castilian"), "pt": ("Portuguese", "por portuguese"),
    "ru": ("Russian", "rus russian"), "it": ("Italian", "ita italian"), "th": ("Thai", "tha thai"),
    "id": ("Indonesian", "ind indonesian"), "ms": ("Malay", "may msa malay"),
    "ar": ("Arabic", "ara arabic"), "hi": ("Hindi", "hin hindi"), "tr": ("Turkish", "tur turkish"),
    "pl": ("Polish", "pol polish"), "nl": ("Dutch", "dut nld dutch"), "sv": ("Swedish", "swe swedish"),
    "da": ("Danish", "dan danish"), "no": ("Norwegian", "nor nob nno norwegian"),
    "fi": ("Finnish", "fin finnish"), "cs": ("Czech", "cze ces czech"), "el": ("Greek", "gre ell greek"),
    "he": ("Hebrew", "heb hebrew"), "hu": ("Hungarian", "hun hungarian"),
    "ro": ("Romanian", "rum ron romanian"), "bg": ("Bulgarian", "bul bulgarian"),
    "uk": ("Ukrainian", "ukr ukrainian"), "hr": ("Croatian", "hrv croatian"),
    "sr": ("Serbian", "srp serbian"), "sk": ("Slovak", "slo slk slovak"),
    "sl": ("Slovenian", "slv slovenian"), "fil": ("Filipino", "tgl tagalog filipino"),
}
_OTHER_BY_WORD = {w: (code, name) for code, (name, words) in _OTHER.items() for w in (code, *words.split())}

# từ thừa hay đứng sau tên ngôn ngữ trong tên file: "English.SDH.srt", "vie.forced.srt"
_NOISE = {"sdh", "cc", "forced", "full", "sub", "subs", "subtitle", "subtitles", "default", "srt", "ass", "ssa", "vtt"}


def _words(text):
    text = unicodedata.normalize("NFC", text).lower()
    return [w for w in re.split(r"[^a-zà-ỹ]+", text) if w]


def _fold(raw):
    return unicodedata.normalize("NFC", str(raw or "")).strip().lower()


# ----------------------------------------------------------------------------- thẻ metadata (phụ đề nhúng)
def from_tag(raw):
    """Giá trị thẻ language của luồng phụ đề -> (mã giữ lại | None, lý do bỏ).
    Chuẩn hóa vi/vie/Vietnamese/vi-VN và en/eng/English/en-US. Thiếu thẻ hoặc 'und' = không rõ (không đoán)."""
    s = _fold(raw)
    if not s or s in {"und", "unk", "mis", "zxx", "mul", "unknown"}:
        return None, "bỏ qua vì không rõ ngôn ngữ (thiếu thẻ language hoặc 'und'), không đoán"
    main = re.split(r"[-_]", s)[0]
    if s in _VI or main in _VI:
        return "vi", ""
    if s in _EN or main in _EN:
        return "en", ""
    code, name = _OTHER_BY_WORD.get(s) or _OTHER_BY_WORD.get(main) or (None, str(raw).strip()[:20])
    return None, f"bị lọc do ngôn ngữ ngoài phạm vi: {name}{f' ({code})' if code else ''}, chỉ giữ tiếng Việt và tiếng Anh"


# ----------------------------------------------------------------------------- tên file (sub rời trong torrent)
def _word_lang(w):
    """Từ -> 'vi' | 'en' | ('x', tên) cho ngôn ngữ khác | None."""
    if w in _VI:
        return "vi"
    if w in _EN:
        return "en"
    if len(w) >= 3 and w in _OTHER_BY_WORD:   # mã 2 chữ của ngôn ngữ khác dễ nhầm với từ thường: chỉ tin tên đầy đủ / mã 3 chữ
        return ("x", _OTHER_BY_WORD[w][1])
    return None


def _from_name(name, delimited_two=None):
    """Ngôn ngữ ở TỪ CUỐI CÙNG có nghĩa của tên (sau khi bỏ SDH/forced/srt...). None nếu không thấy."""
    w = _words(name)
    while w and w[-1] in _NOISE:
        w.pop()
    if not w:
        return None
    last = w[-1]
    if len(last) == 2 and last in ("vi", "en"):
        # "vi"/"en" 2 chữ dễ nhầm (Rocky VI): chỉ nhận khi đứng sau dấu . _ - (đuôi kiểu movie.vi.srt), không phải dấu cách
        if not delimited_two:
            return None
    return _word_lang(last)


def from_path(path):
    """Đường dẫn file sub trong torrent -> (mã giữ lại | None, lý do bỏ).
    Chỉ nhận khi ngôn ngữ nằm ở cuối tên file ('9_English.srt', 'Show.S01E01.vie.srt'), hoặc cả tên thư mục chứa
    file chính là tên ngôn ngữ ('Subs/Vietnamese/ep01.srt'). Tên mơ hồ -> không đoán."""
    p = Path(path)
    stem = p.stem
    delim = bool(re.search(r"(?:^|[._-])(vi|en)(?:[._-](?:sdh|cc|forced|full|sub|subs|default))*$", stem.lower()))
    hit = _from_name(stem, delim)
    if hit is None and p.parent.name:
        hit = _from_name(p.parent.name, True) if len(_words(p.parent.name)) == 1 else None
    if hit in KEEP:
        return hit, ""
    if isinstance(hit, tuple):
        return None, f"bị lọc do ngôn ngữ ngoài phạm vi: {hit[1]}, chỉ giữ tiếng Việt và tiếng Anh"
    return None, "bỏ qua vì không rõ ngôn ngữ (tên file mơ hồ), không đoán"


# ----------------------------------------------------------------------------- thứ tự và mặc định
def rank(code):
    return KEEP.index(code) if code in KEEP else len(KEEP)


def pick_default(items):
    """items: [(mã, forced)] theo thứ tự đã sắp -> chỉ số phụ đề mặc định (Việt trước, không có thì Anh; bản đủ trước bản forced)."""
    if not items:
        return None
    return min(range(len(items)), key=lambda i: (rank(items[i][0]), bool(items[i][1]), i))
