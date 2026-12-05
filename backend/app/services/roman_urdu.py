"""Urdu script -> Roman Urdu, deterministic.

Gemini returns a Roman Urdu rendering itself (`transcript_roman`); this module is the code path used when the
transcript comes from local speech recognition, or as a fallback. Urdu script omits short vowels, so a
letter-by-letter mapping alone is unreadable ("mjhy"). Common order words therefore come from a lexicon with
consistent spellings; only unknown words fall back to character rules. English words are left untouched.
"""
from __future__ import annotations

import re

LEXICON = {
    # people / function words
    "مجھے": "mujhe", "مجھ": "mujh", "ہمیں": "humein", "ہم": "hum", "میں": "main", "آپ": "aap", "تم": "tum",
    "اور": "aur", "یا": "ya", "کا": "ka", "کی": "ki", "کے": "ke", "کو": "ko", "سے": "se", "پر": "par", "بھی": "bhi",
    "نہیں": "nahi", "نہ": "na", "ہاں": "haan", "جی": "ji", "ہے": "hai", "ہیں": "hain", "تھا": "tha", "تھی": "thi",
    "تھے": "thay", "چاہیے": "chahiye", "چاہئے": "chahiye", "چاہیں": "chahein", "دیں": "dein", "دیجئے": "dijiye",
    "دیجیے": "dijiye", "دے": "de", "بھیج": "bhej", "بھیجیں": "bhejein", "بھیجو": "bhejo", "کر": "kar", "کریں": "karein",
    "کرو": "karo", "کردیں": "kar dein", "لے": "le", "لیں": "lein", "لیا": "liya", "لی": "li", "وہی": "wohi", "وہ": "woh",
    "یہ": "yeh", "والا": "wala", "والی": "wali", "والے": "walay", "پچھلی": "pichli", "پچھلے": "pichlay", "بار": "baar",
    "دفعہ": "dafa", "کل": "kal", "آج": "aaj", "ابھی": "abhi", "جلدی": "jaldi", "شکریہ": "shukriya", "بھائی": "bhai",
    "صاحب": "sahab", "السلام": "assalam", "علیکم": "o alaikum", "کتنا": "kitna", "کتنے": "kitne", "کتنی": "kitni",
    "قیمت": "qeemat", "ریٹ": "rate", "ادھار": "udhaar", "خراب": "kharab", "نکلے": "niklay", "ٹھیک": "theek",
    "گھر": "ghar", "پلیز": "please", "مہربانی": "meharbani", "برائے": "baraye", "نیا": "naya", "اچھا": "acha",
    # numbers, fractions, units
    "ایک": "aik", "دو": "do", "تین": "teen", "چار": "chaar", "پانچ": "paanch", "چھ": "chhe", "سات": "saat",
    "آٹھ": "aath", "نو": "nau", "دس": "das", "بارہ": "barah", "پندرہ": "pandrah", "بیس": "bees", "پچیس": "pachees",
    "تیس": "tees", "پچاس": "pachas", "سو": "sau", "آدھا": "aadha", "آدھی": "aadhi", "ڈیڑھ": "dedh", "ڈھائی": "dhaai",
    "سوا": "sawa", "ساڑھے": "saadhe", "پونے": "paune", "پاؤ": "paao", "پاو": "paao", "کلو": "kilo", "گرام": "gram",
    "درجن": "darjan", "لیٹر": "litre", "پیکٹ": "packet", "ڈبہ": "dabba", "ڈبے": "dabbay", "بوتل": "botal",
    "عدد": "adad", "دانے": "daane", "تھیلا": "thaila", "بوری": "bori", "کارٹن": "carton",
    # groceries
    "آلو": "aloo", "پیاز": "piyaz", "ٹماٹر": "tamatar", "چاول": "chawal", "دودھ": "doodh", "چینی": "cheeni",
    "انڈے": "anday", "انڈا": "anda", "آٹا": "aata", "گھی": "ghee", "تیل": "tel", "دال": "daal", "نمک": "namak",
    "مرچ": "mirch", "ہلدی": "haldi", "چائے": "chai", "پتی": "patti", "صابن": "sabun", "بسکٹ": "biscuit",
    "روٹی": "roti", "ڈبل": "double", "مکھن": "makhan", "دہی": "dahi", "پنیر": "paneer", "لہسن": "lehsan",
    "ادرک": "adrak", "سبزی": "sabzi", "گوشت": "gosht", "مرغی": "murghi", "چکن": "chicken", "کیلا": "kela",
    "کیلے": "kelay", "سیب": "saib", "شکر": "shakkar", "باسمتی": "basmati", "سیلا": "sella", "چنا": "chana",
    "چنے": "chanay", "بیسن": "besan", "میدہ": "maida", "سوجی": "sooji", "آئل": "oil", "کوکنگ": "cooking",
    "پانی": "pani", "شیمپو": "shampoo", "سرف": "surf", "مصالحہ": "masala", "دھنیا": "dhania", "زیرہ": "zeera",
    "اولپرز": "olpers", "ترنگ": "tarang", "سپر": "super", "کرنل": "kernel",
}

CHAR = {
    "ا": "a", "آ": "aa", "ب": "b", "پ": "p", "ت": "t", "ٹ": "t", "ث": "s", "ج": "j", "چ": "ch", "ح": "h", "خ": "kh",
    "د": "d", "ڈ": "d", "ذ": "z", "ر": "r", "ڑ": "r", "ز": "z", "ژ": "zh", "س": "s", "ش": "sh", "ص": "s", "ض": "z",
    "ط": "t", "ظ": "z", "ع": "a", "غ": "gh", "ف": "f", "ق": "q", "ک": "k", "ك": "k", "گ": "g", "ل": "l", "م": "m",
    "ن": "n", "ں": "n", "ھ": "h", "ء": "", "ئ": "i", "ؤ": "o", "ۂ": "a", "ة": "a", "ي": "i", "ى": "i",
}
DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
PUNCT = str.maketrans({"،": ",", "۔": ".", "؟": "?", "؛": ";"})
URDU_CHARS = re.compile(r"[؀-ۿݐ-ݿﭐ-﷿ﹰ-﻿]")


def has_urdu(text: str | None) -> bool:
    return bool(text and URDU_CHARS.search(text))


def _translit_word(w: str) -> str:
    out = []
    n = len(w)
    for i, ch in enumerate(w):
        first, last = i == 0, i == n - 1
        if ch == "و":
            out.append("w" if first else "o")
        elif ch in ("ی", "ي"):
            out.append("y" if first else "i")
        elif ch == "ے":
            out.append("e")
        elif ch in ("ہ", "ه"):
            out.append("a" if last and not first else "h")
        elif ch == "ا" and not first:
            out.append("a")
        else:
            out.append(CHAR.get(ch, ch))
    s = "".join(out)
    return re.sub(r"(.)\1{2,}", r"\1\1", s)


def to_roman(text: str | None) -> str:
    """Convert Urdu script to Roman Urdu, leaving Latin words (English / Roman Urdu) and numbers as they are."""
    if not text:
        return ""
    if not has_urdu(text):
        return text.strip()
    t = text.translate(DIGITS).translate(PUNCT)
    # two-word lexicon entries first
    t = re.sub(r"بھیج\s+دیں", "bhej dein", t)
    t = re.sub(r"ڈبل\s+روٹی", "double roti", t)
    tokens = re.findall(r"[؀-ۿݐ-ݿ]+|[^؀-ۿݐ-ݿ]+", t)
    out = []
    for tok in tokens:
        if URDU_CHARS.match(tok):
            out.append(LEXICON.get(tok) or _translit_word(tok))
        else:
            out.append(tok)
    s = re.sub(r"\s+", " ", "".join(out)).strip()
    s = re.sub(r"\s+([,.?;])", r"\1", s)
    return s[:1].upper() + s[1:] if s else s


def detect_language(text: str | None) -> str:
    if not text:
        return "mixed"
    urdu = len(URDU_CHARS.findall(text))
    latin = len(re.findall(r"[A-Za-z]", text))
    if urdu and latin:
        return "mixed"
    if urdu:
        return "urdu"
    roman_markers = {"aur", "hai", "chahiye", "dein", "bhej", "mujhe", "wala", "kilo", "darjan", "dedh", "paao",
                     "ka", "ki", "ke", "chawal", "doodh", "cheeni", "anday", "aata", "nahi", "haan"}
    words = set(re.findall(r"[a-z]+", text.lower()))
    return "roman_urdu" if words & roman_markers else "english"
