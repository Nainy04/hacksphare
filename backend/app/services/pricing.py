"""Deterministic price engine: daily prices, bulk rules, piece pricing, substitutes, credit limits."""
from __future__ import annotations

import math
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import DailyPrice, Product


def today() -> date:
    return date.today()


def base_prices(db: Session, p: Product, day: date | None = None) -> tuple[float, float | None, str]:
    day = day or today()
    dp = db.scalar(select(DailyPrice).where(DailyPrice.sku == p.sku, DailyPrice.day == day))
    if dp:
        bulk = dp.bulk_price if dp.bulk_price is not None else (
            (p.bulk_price + (dp.price - p.price)) if p.bulk_price is not None else None)
        return dp.price, bulk, "daily price"
    return p.price, p.bulk_price, "list price"


def price_line(db: Session, p: Product, qty: float) -> dict:
    """Return unit price, list total, final total and explanation for qty in the product's unit."""
    unit_price, bulk_price, source = base_prices(db, p)
    list_total = qty * unit_price
    explain = [f"{source} Rs {unit_price:g}/{p.unit}"]
    bulk = False
    if p.bulk_min_qty and bulk_price is not None and qty >= p.bulk_min_qty and bulk_price < unit_price:
        total = qty * bulk_price
        bulk = True
        explain.append(f"bulk rule {p.bulk_min_qty:g}+ {p.unit} -> Rs {bulk_price:g}/{p.unit}")
        eff_unit = bulk_price
    elif p.pieces_per_unit and p.piece_price and not float(qty).is_integer():
        # whole dozens at dozen price, loose pieces at piece price
        whole = math.floor(qty + 1e-9)
        pieces = round((qty - whole) * p.pieces_per_unit)
        total = whole * unit_price + pieces * p.piece_price
        explain.append(f"{whole} x Rs {unit_price:g} + {pieces} pcs x Rs {p.piece_price:g}")
        eff_unit = unit_price
    else:
        total = list_total
        eff_unit = unit_price
    return {"unit_price": round(eff_unit, 2), "list_total": round(list_total, 2), "line_total": round(total, 2),
            "bulk_applied": bulk, "explain": "; ".join(explain)}


def substitute_groups(db: Session) -> dict[str, set[str]]:
    """Aliases shared by 2+ products define interchangeable groups (e.g. 'doodh', 'chawal')."""
    groups: dict[str, set[str]] = {}
    for p in db.scalars(select(Product).where(Product.active.is_(True)).order_by(Product.sku)):
        for a in p.aliases or []:
            groups.setdefault(a.lower(), set()).add(p.sku)
    return {k: v for k, v in groups.items() if len(v) > 1}


def find_substitute(db: Session, p: Product, qty: float, exclude: set[str] | None = None) -> dict | None:
    exclude = exclude or set()
    cands: set[str] = set()
    for skus in substitute_groups(db).values():
        if p.sku in skus:
            cands |= skus
    cands.discard(p.sku)
    cands -= exclude
    best = None
    my_price = price_line(db, p, qty)
    for sku in sorted(cands):
        s = db.get(Product, sku)
        if not s or not s.active or s.stock < qty or s.unit != p.unit:
            continue
        sp = price_line(db, s, qty)
        diff_unit = round(sp["unit_price"] - my_price["unit_price"], 2)
        diff_total = round(sp["line_total"] - my_price["line_total"], 2)
        key = abs(diff_total)
        if best is None or key < best["_key"]:
            best = {"sku": s.sku, "name": s.name, "unit_price": sp["unit_price"], "diff_unit": diff_unit,
                    "diff_total": diff_total, "line_total": sp["line_total"], "_key": key}
    if best:
        best.pop("_key")
    return best


def describe_diff(diff_unit: float, lang: str) -> str:
    if diff_unit < 0:
        return f"Rs {abs(diff_unit):g} sasta" if lang == "roman_urdu" else f"Rs {abs(diff_unit):g} cheaper"
    if diff_unit > 0:
        return f"Rs {diff_unit:g} mehnga" if lang == "roman_urdu" else f"Rs {diff_unit:g} more expensive"
    return "same price" if lang != "roman_urdu" else "same qeemat"
