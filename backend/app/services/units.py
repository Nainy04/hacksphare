"""Deterministic local-unit normalisation (code for math, models for language).

dedh = 1.5, dhai = 2.5, sawa X = X + 0.25, paune X = X - 0.25, sadhe X = X + 0.5,
aadha = 0.5, paao = 250 g, darjan = 12 pieces.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

FRACTION_WORDS = {
    "aadha": 0.5, "adha": 0.5, "aadhi": 0.5, "adhi": 0.5, "half": 0.5, "آدھا": 0.5, "آدھی": 0.5,
    "dedh": 1.5, "derh": 1.5, "deh": 1.5, "dedhh": 1.5, "ڈیڑھ": 1.5,
    "dhai": 2.5, "dhaai": 2.5, "adhai": 2.5, "arhai": 2.5, "ڈھائی": 2.5,
    "pona": 0.75, "pauna": 0.75, "پونا": 0.75,
}
MODIFIER_WORDS = {"sawa": 0.25, "سوا": 0.25, "paune": -0.25, "پونے": -0.25, "sadhe": 0.5, "saade": 0.5, "sarhe": 0.5, "ساڑھے": 0.5}
NUMBER_WORDS = {
    "ek": 1, "aik": 1, "one": 1, "ایک": 1, "do": 2, "two": 2, "دو": 2, "teen": 3, "three": 3, "تین": 3,
    "char": 4, "chaar": 4, "four": 4, "چار": 4, "panch": 5, "paanch": 5, "five": 5, "پانچ": 5,
    "chay": 6, "chhe": 6, "che": 6, "six": 6, "چھ": 6, "saat": 7, "seven": 7, "سات": 7,
    "aath": 8, "eight": 8, "آٹھ": 8, "nau": 9, "nine": 9, "نو": 9, "das": 10, "ten": 10, "دس": 10,
    "barah": 12, "baara": 12, "twelve": 12, "بارہ": 12, "pandrah": 15, "fifteen": 15, "پندرہ": 15,
    "bees": 20, "twenty": 20, "بیس": 20, "pachees": 25, "پچیس": 25, "tees": 30, "تیس": 30,
    "chalees": 40, "چالیس": 40, "pachas": 50, "پچاس": 50, "sau": 100, "سو": 100,
}
URDU_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

# unit word -> (canonical unit, multiplier into that unit)
UNIT_WORDS = {
    "kg": ("kg", 1), "kgs": ("kg", 1), "kilo": ("kg", 1), "kilos": ("kg", 1), "kilogram": ("kg", 1),
    "kilograms": ("kg", 1), "کلو": ("kg", 1),
    "g": ("kg", 0.001), "gm": ("kg", 0.001), "gms": ("kg", 0.001), "gram": ("kg", 0.001), "grams": ("kg", 0.001),
    "گرام": ("kg", 0.001),
    "paao": ("kg", 0.25), "pao": ("kg", 0.25), "pav": ("kg", 0.25), "paav": ("kg", 0.25), "pau": ("kg", 0.25),
    "پاؤ": ("kg", 0.25), "پاو": ("kg", 0.25),
    "dozen": ("dozen", 1), "dozens": ("dozen", 1), "darjan": ("dozen", 1), "darjen": ("dozen", 1), "dz": ("dozen", 1),
    "درجن": ("dozen", 1),
    "pack": ("pack", 1), "packs": ("pack", 1), "packet": ("pack", 1), "packets": ("pack", 1), "dabba": ("pack", 1),
    "dabbay": ("pack", 1), "carton": ("pack", 1), "پیکٹ": ("pack", 1), "ڈبہ": ("pack", 1),
    "litre": ("litre", 1), "liter": ("litre", 1), "litres": ("litre", 1), "liters": ("litre", 1), "ltr": ("litre", 1),
    "l": ("litre", 1), "لیٹر": ("litre", 1),
    "piece": ("piece", 1), "pieces": ("piece", 1), "pc": ("piece", 1), "pcs": ("piece", 1), "adad": ("piece", 1),
    "egg": ("piece", 1), "eggs": ("piece", 1), "anda": ("piece", 1), "anday": ("piece", 1), "ande": ("piece", 1),
    "عدد": ("piece", 1), "دانے": ("piece", 1),
}


@dataclass
class Quantity:
    qty: float | None
    unit: str | None              # canonical unit or None if customer gave none
    steps: list[str] = field(default_factory=list)


def _tokens(text: str) -> list[str]:
    text = text.lower().translate(URDU_DIGITS).replace(",", " ")
    text = re.sub(r"(\d)([a-z؀-ۿ])", r"\1 \2", text)   # "2kg" -> "2 kg"
    return [t for t in re.split(r"[\s/]+", text) if t]


def parse_quantity_text(text: str | None) -> Quantity:
    """Parse expressions like 'dedh dozen', '2 paao', 'sadhe teen kilo', '500 g', 'aadha kilo'."""
    q = Quantity(None, None)
    if not text:
        return q
    toks = _tokens(text)
    base: float | None = None
    modifier = 0.0
    for t in toks:
        if t in MODIFIER_WORDS:
            modifier += MODIFIER_WORDS[t]
            q.steps.append(f"'{t}' modifier {MODIFIER_WORDS[t]:+}")
        elif t in FRACTION_WORDS and base is None:
            base = FRACTION_WORDS[t]
            q.steps.append(f"'{t}' = {base}")
        elif re.fullmatch(r"\d+(\.\d+)?", t) and base is None:
            base = float(t)
        elif t in NUMBER_WORDS and base is None:
            base = float(NUMBER_WORDS[t])
            q.steps.append(f"'{t}' = {base:g}")
        elif t in UNIT_WORDS and q.unit is None:
            unit, mult = UNIT_WORDS[t]
            if base is None:
                base = 1.0
            if mult != 1:
                q.steps.append(f"'{t}' = {mult:g} {unit} each")
            base = (base + modifier) * mult
            modifier = 0.0
            q.unit = unit
    if base is not None:
        q.qty = round(base + modifier, 4)
    return q


def normalize(quantity_text: str | None, qty: float | None, unit_text: str | None) -> Quantity:
    """Prefer deterministic parsing of the raw words; fall back to the model's numeric reading."""
    parsed = parse_quantity_text(quantity_text)
    if parsed.qty is not None and parsed.unit is None and unit_text:
        u = UNIT_WORDS.get(unit_text.lower().strip())
        if u:
            parsed.unit = u[0]
            parsed.qty = round(parsed.qty * u[1], 4)
    if parsed.qty is not None:
        parsed.steps.insert(0, f"parsed '{quantity_text}' -> {parsed.qty:g} {parsed.unit or '(no unit)'}")
        return parsed
    out = Quantity(qty, None, [f"model reading used: {qty} {unit_text or ''}".strip()])
    if unit_text:
        u = UNIT_WORDS.get(unit_text.lower().strip())
        if u:
            out.unit = u[0]
            if qty is not None:
                out.qty = round(qty * u[1], 4)
    return out


def pack_litres(product_name: str) -> float | None:
    m = re.search(r"(\d+(?:\.\d+)?)\s*(l|ltr|litre|liter)\b", product_name.lower())
    return float(m.group(1)) if m else None


@dataclass
class Conversion:
    qty: float | None
    conflict: str | None = None     # code describing the conflict
    note: str = ""
    options: list[dict] = field(default_factory=list)


def to_product_unit(q: Quantity, product) -> Conversion:
    """Convert the customer's quantity into the product's selling unit, or report a unit conflict."""
    pu = product.unit
    if q.qty is None:
        return Conversion(None, "missing_quantity")
    if q.unit == pu:
        return Conversion(q.qty)
    if pu == "dozen":
        per = product.pieces_per_unit or 12
        if q.unit in (None, "piece"):
            if q.qty < per:
                # "2 anday" - 2 eggs or 2 dozen? Price differs, so ask.
                return Conversion(q.qty, "unit_conflict", f"{q.qty:g} with no clear unit for a per-dozen item",
                                  options=[{"label": f"{q.qty:g} pieces", "qty": round(q.qty / per, 4)},
                                           {"label": f"{q.qty:g} dozen", "qty": q.qty}])
            return Conversion(round(q.qty / per, 4), note=f"{q.qty:g} pieces = {q.qty / per:g} dozen")
    if pu == "kg":
        if q.unit is None:
            return Conversion(q.qty, note="no unit given, product sold per kg")
    if pu == "pack":
        litres = pack_litres(product.name)
        if q.unit is None or q.unit == "piece":
            return Conversion(q.qty)
        if q.unit == "litre" and litres:
            return Conversion(round(q.qty / litres, 4), note=f"{q.qty:g} L = {q.qty / litres:g} packs of {litres:g} L")
    if pu == "piece" and q.unit is None:
        return Conversion(q.qty)
    if pu == "litre" and q.unit is None:
        return Conversion(q.qty)
    return Conversion(q.qty, "unit_mismatch", f"customer said {q.unit}, item is sold per {pu}",
                      options=[{"label": f"{q.qty:g} {pu}", "qty": q.qty}])


def fmt_qty(qty: float, unit: str) -> str:
    q = f"{qty:g}"
    plural = {"pack": "packs", "piece": "pieces"}
    return f"{q} {plural.get(unit, unit) if qty != 1 else unit}"
