"""Phone number validation and normalisation (one place, used everywhere).

Accepted:
  Pakistani mobiles in any common form: 0300 1234567, 03001234567, +92 300 1234567, 92-300-1234567, 0092300...
  International numbers in E.164 form with a country code: +1 555 123 4567, +44 7700 900123 (8-15 digits)
Stored as: +92-3XX-XXXXXXX for Pakistan, +<digits> otherwise.
"""
from __future__ import annotations

import re

PK_HELP = "Enter a mobile number like 0300 1234567, or an international number starting with + and the country code."


class InvalidPhone(ValueError):
    pass


def _digits(raw: str) -> str:
    return re.sub(r"\D", "", raw or "")


def validate_phone(raw: str) -> str:
    """Return the canonical form or raise InvalidPhone with a message a shop owner can act on."""
    s = (raw or "").strip()
    if not s:
        raise InvalidPhone("Phone number is required. " + PK_HELP)
    if re.search(r"[^\d\s+\-().]", s):
        raise InvalidPhone("Phone numbers can only contain digits, spaces, dashes and a leading +. " + PK_HELP)
    if s.count("+") > 1 or ("+" in s and not s.startswith("+")):
        raise InvalidPhone("Put + only at the start of the number. " + PK_HELP)
    d = _digits(s)
    if d.startswith("00"):
        d = d[2:]
        s = "+" + d
    # Pakistan
    if d.startswith("03") and len(d) == 11:
        d = "92" + d[1:]
    elif d.startswith("3") and len(d) == 10 and not s.startswith("+"):
        d = "92" + d
    if d.startswith("92"):
        if len(d) != 12 or d[2] != "3":
            raise InvalidPhone("That isn't a valid Pakistani mobile number (it should be 03XX XXXXXXX, 11 digits). " + PK_HELP)
        return f"+92-{d[2:5]}-{d[5:]}"
    if d.startswith("0"):
        raise InvalidPhone("Local numbers must be Pakistani mobiles (03XX XXXXXXX). For other countries start with + and the country code.")
    if not s.startswith("+") and not raw.strip().startswith("00"):
        raise InvalidPhone("Add the country code with + (for example +1 555 123 4567). " + PK_HELP)
    if not 8 <= len(d) <= 15:
        raise InvalidPhone("International numbers have 8 to 15 digits including the country code. " + PK_HELP)
    return "+" + d


def norm_phone(raw: str) -> str:
    """Lenient normaliser for internal data (webhooks, imports). Never raises."""
    try:
        return validate_phone(raw)
    except InvalidPhone:
        d = _digits(raw)
        if d and 8 <= len(d) <= 15 and not d.startswith("0"):
            return "+" + d    # e.g. Meta sends '15551234567' without '+'
        return (raw or "").strip()


def wa_digits(phone: str) -> str:
    """Digits WhatsApp Cloud API expects in 'to' (country code, no +)."""
    return _digits(phone)


def pretty(phone: str) -> str:
    d = _digits(phone)
    if d.startswith("92") and len(d) == 12:
        return f"+92 {d[2:5]} {d[5:]}"
    return "+" + d if d else phone
