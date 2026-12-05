"""Rule-based text parser used ONLY when Gemini is unavailable. Every trace produced by it is labelled
`fallback_rules` with no token counts, so it is never confused with a real model result.
It cannot read voice notes or images."""
from __future__ import annotations

import re

from rapidfuzz import fuzz

from ..services.units import FRACTION_WORDS, MODIFIER_WORDS, NUMBER_WORDS, UNIT_WORDS, URDU_DIGITS
from .schemas import ExtractedItem, Extraction, Modification

YES = {"haan", "han", "haa", "ha", "ji", "jee", "g", "yes", "y", "ok", "okay", "theek", "thik", "sahi", "done",
       "haanji", "bilkul", "chalega", "kar", "confirm", "ہاں", "جی", "ٹھیک"}
NO = {"nahi", "nahin", "nai", "no", "na", "mat", "nope", "نہیں"}
COMPLAINT = {"kharab", "complaint", "shikayat", "ganda", "toota", "tuta", "galat", "spoiled", "rotten", "bad", "late"}
CREDIT = {"udhaar", "udhar", "credit", "khata", "khatay"}
QTY_WORDS = set(FRACTION_WORDS) | set(MODIFIER_WORDS) | set(NUMBER_WORDS)
SPLIT = re.compile(r",|\baur\b|\band\b|\n|;|\+", re.I)


def _lang(text: str) -> str:
    if re.search(r"[؀-ۿ]", text):
        return "urdu"
    roman = {"aur", "hai", "dein", "chahiye", "wala", "baar", "kal", "bhej", "mujhe", "ka", "ki", "thay"}
    return "roman_urdu" if set(text.lower().split()) & roman else "english"


def parse(text: str, catalog: list[dict], pending_question: dict | None = None) -> Extraction:
    t = text.translate(URDU_DIGITS).strip()
    low = t.lower()
    words = set(re.findall(r"[\w']+", low))
    lang = _lang(t)
    ex = Extraction(transcript=t, language=lang, intent="other", summary="fallback rule parser")
    if words & CREDIT:
        ex.payment_mode = "credit"
        m = re.search(r"(?:rs\.?|rupees?)\s*([\d,]+)|([\d,]{4,})\s*(?:rs|rupay|rupees)", low)
        if m:
            ex.requested_credit_amount = float((m.group(1) or m.group(2)).replace(",", ""))
    if words & COMPLAINT:
        ex.intent = "complaint"
        return ex
    if "cancel" in words and ("order" in words or len(words) <= 3):
        ex.intent = "cancel_order"
        return ex
    if re.search(r"same as last|pichli dafa wala|the usual|wahi order|same order", low):
        ex.intent = "repeat_last_order"
        return ex
    mods = []
    if re.search(r"\b(tomorrow|kal)\b.*\b(deliver|bhej|instead)|\bdeliver\b.*\b(tomorrow|kal)\b", low):
        mods.append(Modification(action="change_delivery", delivery="tomorrow"))
    for m in re.finditer(r"(?:remove|cancel|hata\s*do|nikal\s*do)\s+(?:the\s+)?([a-z]+)|([a-z]+)\s+(?:hata|nikal)\s*do", low):
        mods.append(Modification(action="remove_item", item=m.group(1) or m.group(2)))
    for m in re.finditer(r"make\s+(?:the\s+)?([a-z]+)\s+([\d.]+)\s*([a-z]+)?|([a-z]+)\s+([\d.]+)\s*([a-z]+)?\s+kar\s*do", low):
        item, q, u = (m.group(1), m.group(2), m.group(3)) if m.group(1) else (m.group(4), m.group(5), m.group(6))
        mods.append(Modification(action="set_quantity", item=item, quantity=float(q), quantity_text=f"{q} {u or ''}".strip(), unit=u))
    if mods:
        ex.intent = "modify_order"
        ex.modifications = mods
        return ex
    if pending_question and len(words) <= 6:
        if words & YES:
            ex.intent = "confirm"
            return ex
        if words & NO:
            ex.intent = "reject"
            return ex

    items = []
    for chunk in SPLIT.split(t):
        c = chunk.strip(" .!?")
        if not c:
            continue
        toks = re.findall(r"[\w'.]+", c.lower())
        qty_toks = [x for x in toks if re.fullmatch(r"\d+(\.\d+)?", x) or x in QTY_WORDS
                    or (x in UNIT_WORDS and UNIT_WORDS[x][0] != "piece")]
        name_toks = [x for x in toks if x not in qty_toks]
        phrase = " ".join(w for w in name_toks if w not in {"ka", "ki", "ke", "bhej", "dein", "do", "chahiye", "need", "want", "send", "price", "rate", "of"})
        best, best_s = None, 0
        for p in catalog:
            candidates = [p["name"].lower()] + p["aliases"]
            for alias in candidates:
                if phrase:
                    s = max(fuzz.ratio(phrase, alias), fuzz.token_set_ratio(phrase, alias) * 0.95)
                    if s > best_s:
                        best, best_s = (p, phrase), s
                for nt in name_toks:
                    s = fuzz.ratio(nt, alias) * 0.9
                    if s > best_s:
                        best, best_s = (p, phrase or nt), s
        if not best or best_s < 70:
            continue
        unit_tok = next((x for x in qty_toks if x in UNIT_WORDS and UNIT_WORDS[x][0] != "piece"), None)
        history = bool(re.search(r"wohi|wahi|pichli|last time|same", c.lower()))
        items.append(ExtractedItem(raw_text=c, item=best[1], quantity_text=" ".join(qty_toks) or None,
                                   unit=unit_tok, refers_to_history=history, catalog_sku=None, confidence=0.6))
    if items and re.search(r"\b(rate|price|qeemat|kitne|how much)\b", low) and not any(it.quantity_text or it.quantity for it in items):
        ex.intent = "price_inquiry"
        ex.items = items
    elif items:
        ex.intent = "new_order"
        ex.items = items
    elif ex.payment_mode == "credit":
        ex.intent = "credit_request"
    elif words & {"salam", "assalam", "hello", "hi", "aoa"}:
        ex.intent = "greeting"
    return ex
