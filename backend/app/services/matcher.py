"""Smart item matching: fuzzy + semantic hint + learned owner corrections + customer history ranking.

The model may suggest a SKU (semantic hint). Code decides. If the top candidates tie and their prices
differ, we ask; if prices are equal the choice does not affect money, so we pick and move on.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from rapidfuzz import fuzz
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Customer, LearnedAlias, Order, OrderLine, Product
from .pricing import base_prices

STOP = {"wala", "wali", "wale", "jo", "liya", "tha", "thi", "the", "pichli", "baar", "dafa", "same", "wohi",
        "woh", "aur", "and", "ka", "ki", "ke", "brand", "last", "time", "usual", "wahi", "bhi"}


@dataclass
class MatchResult:
    sku: str | None
    reason: str
    candidates: list[dict] = field(default_factory=list)
    ambiguous: bool = False     # True -> ask the customer (price differs)
    confidence: float = 0.0


def _clean(s: str) -> str:
    return " ".join(w for w in s.lower().replace("'", "").split() if w not in STOP)


def customer_history(db: Session, customer: Customer | None) -> Counter:
    c: Counter = Counter()
    if not customer:
        return c
    rows = db.execute(
        select(OrderLine.sku, OrderLine.qty).join(Order).where(
            Order.customer_id == customer.id, Order.status.in_(["confirmed", "packed", "delivered"]),
            OrderLine.active.is_(True), OrderLine.sku.is_not(None)))
    for sku, _ in rows:
        c[sku] += 1
    return c


def last_order(db: Session, customer: Customer | None) -> Order | None:
    if not customer:
        return None
    return db.scalar(select(Order).where(Order.customer_id == customer.id,
                                         Order.status.in_(["confirmed", "packed", "delivered"]))
                     .order_by(Order.created_at.desc()).limit(1))


def match_item(db: Session, phrase: str, brand: str | None, customer: Customer | None,
               model_hint: str | None = None) -> MatchResult:
    q = _clean(f"{brand or ''} {phrase}") or phrase.lower()
    products = list(db.scalars(select(Product).where(Product.active.is_(True)).order_by(Product.sku)))
    scored: dict[str, dict] = {}
    for p in products:
        names = [p.name.lower(), p.sku.lower()] + [a.lower() for a in (p.aliases or [])]
        best = 0.0
        for n in names:
            s = max(fuzz.token_set_ratio(q, n), fuzz.ratio(q, n), fuzz.partial_ratio(q, n) if len(q) >= 4 else 0)
            best = max(best, s)
        reasons = [f"fuzzy {best:.0f}"]
        if brand:
            b = brand.lower()
            if max(fuzz.partial_ratio(b, p.name.lower()), *(fuzz.ratio(b, a.lower()) for a in p.aliases or [""])) >= 85:
                best += 15
                reasons.append("brand match +15")
        scored[p.sku] = {"sku": p.sku, "name": p.name, "score": best, "reasons": reasons}

    # learned owner corrections
    keys = {k for k in {_clean(phrase), phrase.lower().strip()} if k}
    learned = db.scalars(select(LearnedAlias).where(LearnedAlias.phrase.in_(keys)))
    for la in learned:
        if la.sku in scored:
            boost = 40 if (customer and la.customer_id == customer.id) else (25 if la.customer_id is None else 0)
            if boost:
                scored[la.sku]["score"] += boost * min(la.weight, 3)
                scored[la.sku]["reasons"].append(f"owner correction +{boost * min(la.weight, 3)}")

    if model_hint and model_hint in scored:
        scored[model_hint]["score"] += 6
        scored[model_hint]["reasons"].append("Gemini semantic hint +6")

    cands = sorted((c for c in scored.values() if c["score"] >= 72), key=lambda c: (-c["score"], c["sku"]))
    if not cands and model_hint and model_hint in scored:
        c = scored[model_hint]
        c["score"] = 75
        c["reasons"].append("semantic match by Gemini")
        cands = [c]
    if not cands:
        return MatchResult(None, "no catalog match", [], False, 0.0)

    top = cands[0]["score"]
    tied = [c for c in cands if top - c["score"] < 10]
    for c in cands:
        p = db.get(Product, c["sku"])
        c["price"] = base_prices(db, p)[0]
        c["unit"] = p.unit
    if len(tied) == 1:
        return MatchResult(tied[0]["sku"], "; ".join(tied[0]["reasons"]), cands, False, min(1.0, top / 100))

    hist = customer_history(db, customer)
    hist_ranked = sorted(tied, key=lambda c: -hist.get(c["sku"], 0))
    if hist.get(hist_ranked[0]["sku"], 0) > 0:
        best = hist_ranked[0]
        best["reasons"].append(f"customer bought it {hist[best['sku']]}x before")
        return MatchResult(best["sku"], "ranked by your purchase history", cands, False, 0.9)

    prices = {c["price"] for c in tied}
    if len(prices) > 1:
        return MatchResult(None, "several items match and prices differ", tied, True, 0.5)
    return MatchResult(tied[0]["sku"], "several matches at the same price - no money impact", cands, False, 0.8)
