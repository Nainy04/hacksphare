"""Risk & anomaly guardrails. Pure deterministic rules with thresholds from config."""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import config
from ..models import Customer, Message, Order, OrderLine


def content_hash(text: str | None, media: bytes | None) -> str:
    h = hashlib.sha256()
    if text:
        h.update(re.sub(r"[^\w؀-ۿ]+", "", text.lower()).encode())
    if media:
        h.update(media)
    return h.hexdigest()


def find_duplicate_message(db: Session, phone: str, chash: str, now: datetime) -> Message | None:
    since = now - timedelta(seconds=config.DUPLICATE_WINDOW_S)
    return db.scalar(select(Message).where(Message.phone == phone, Message.direction == "in",
                                           Message.content_hash == chash, Message.created_at >= since)
                     .order_by(Message.created_at.desc()).limit(1))


def order_signature(lines: list[OrderLine]) -> tuple:
    return tuple(sorted((l.sku, round(l.qty, 3)) for l in lines if l.active and l.sku))


def find_duplicate_order(db: Session, customer: Customer, sig: tuple, exclude_id: int, now: datetime) -> Order | None:
    """Same items + quantities from the same customer within the window (catches re-worded duplicates)."""
    if not sig:
        return None
    since = now - timedelta(seconds=config.DUPLICATE_WINDOW_S)
    for o in db.scalars(select(Order).where(Order.customer_id == customer.id, Order.id != exclude_id,
                                            Order.created_at >= since, Order.status != "cancelled")):
        if order_signature(o.lines) == sig:
            return o
    return None


def quantity_sanity(customer: Customer, qty: float, unit: str, history_max: float | None) -> dict | None:
    """Flag unrealistic quantities for the customer's type. Returns a suggested correction."""
    limit = config.HOUSEHOLD_LIMITS.get(unit)
    if limit is None:
        return None
    ctype = customer.ctype or "new"
    if ctype == "wholesale":
        limit *= config.WHOLESALE_MULTIPLIER
    if history_max:
        limit = max(limit, history_max * 3)
    if qty <= limit:
        return None
    if qty >= 100 and qty % 100 == 0:
        suggestion = qty / 100
    elif qty >= 10 and qty % 10 == 0:
        suggestion = qty / 10
    else:
        suggestion = limit
    return {"limit": limit, "suggestion": suggestion,
            "reason": f"{qty:g} {unit} is above the {ctype} limit of {limit:g} {unit}"}


def credit_check(customer: Customer, amount: float, payment_mode: str) -> dict | None:
    if payment_mode != "credit":
        return None
    is_new = customer.ctype == "new" or customer.credit_limit <= 0
    if is_new and amount > 0:
        sev = "high" if amount >= config.NEW_CUSTOMER_CREDIT_THRESHOLD else "medium"
        return {"code": "new_number_credit", "severity": sev,
                "reason": f"New number asking Rs {amount:,.0f} on credit (no credit history)"}
    if customer.balance + amount > customer.credit_limit:
        return {"code": "credit_limit_exceeded", "severity": "high",
                "reason": (f"Balance Rs {customer.balance:,.0f} + order Rs {amount:,.0f} exceeds limit "
                           f"Rs {customer.credit_limit:,.0f}")}
    return None
