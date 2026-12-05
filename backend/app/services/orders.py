"""Order state machine, stock movements, revisions and credit ledger. All money logic is here, in code."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from sqlalchemy.orm import Session

from ..models import Customer, LedgerEntry, Order, OrderLine, OrderRevision, Product, StockMovement
from .pricing import price_line
from .units import fmt_qty

PRE_CONFIRM = {"pending_clarification", "pending_confirmation", "pending_owner_approval"}
LIVE = {"confirmed", "packed", "delivered"}
TRANSITIONS = {
    "pending_clarification": {"pending_confirmation", "pending_owner_approval", "confirmed", "cancelled", "pending_clarification"},
    "pending_confirmation": {"confirmed", "pending_clarification", "pending_owner_approval", "cancelled"},
    "pending_owner_approval": {"confirmed", "pending_confirmation", "cancelled"},
    "confirmed": {"packed", "delivered", "cancelled"},
    "packed": {"delivered", "confirmed", "cancelled"},
    "delivered": set(),
    "cancelled": set(),
}


class OrderError(Exception):
    pass


def transition(order: Order, new: str) -> None:
    if new != order.status and new not in TRANSITIONS.get(order.status, set()):
        raise OrderError(f"Order #{order.id} cannot move from {order.status} to {new}")
    order.status = new


def active_lines(order: Order) -> list[OrderLine]:
    return [l for l in order.lines if l.active]


def reprice_line(db: Session, line: OrderLine) -> None:
    if not line.sku:
        line.unit_price = line.list_total = line.line_total = 0
        return
    p = db.get(Product, line.sku)
    pr = price_line(db, p, line.qty)
    line.unit = p.unit
    line.unit_price, line.list_total, line.line_total = pr["unit_price"], pr["list_total"], pr["line_total"]
    line.bulk_applied = pr["bulk_applied"]
    line.meta = {**(line.meta or {}), "price_explain": pr["explain"]}


def recompute(db: Session, order: Order) -> None:
    lines = [l for l in active_lines(order) if l.sku]
    for l in lines:
        reprice_line(db, l)
    order.subtotal = round(sum(l.list_total for l in lines), 2)
    order.total = round(sum(l.line_total for l in lines), 2)
    order.discount = round(order.subtotal - order.total, 2)


def snapshot(db: Session, order: Order) -> dict:
    return {
        "lines": [{"line_id": l.id, "sku": l.sku, "name": (db.get(Product, l.sku).name if l.sku else l.item_phrase),
                   "qty": l.qty, "unit": l.unit, "unit_price": l.unit_price, "line_total": l.line_total,
                   "bulk": l.bulk_applied} for l in active_lines(order) if l.sku],
        "subtotal": order.subtotal, "discount": order.discount, "total": order.total,
        "payment_mode": order.payment_mode,
        "delivery_date": order.delivery_date.isoformat() if order.delivery_date else None,
    }


def diff_snapshots(prev: dict | None, new: dict) -> dict:
    if not prev:
        return {"added": [l["line_id"] for l in new["lines"]], "removed": [], "changed": [], "fields": []}
    p = {l["line_id"]: l for l in prev["lines"]}
    n = {l["line_id"]: l for l in new["lines"]}
    changed = [i for i in n if i in p and (n[i]["qty"] != p[i]["qty"] or n[i]["sku"] != p[i]["sku"]
                                           or n[i]["line_total"] != p[i]["line_total"])]
    fields = [f for f in ("delivery_date", "payment_mode") if prev.get(f) != new.get(f)]
    return {"added": [i for i in n if i not in p], "removed": [p[i] for i in p if i not in n],
            "changed": changed, "fields": fields,
            "before": {i: {"qty": p[i]["qty"], "line_total": p[i]["line_total"], "name": p[i]["name"]} for i in changed},
            "total_before": prev["total"], "total_after": new["total"]}


def add_revision(db: Session, order: Order, reason: str) -> OrderRevision:
    prev = order.revisions[-1].snapshot if order.revisions else None
    snap = snapshot(db, order)
    order.version = (order.version or 0) + 1
    rev = OrderRevision(order_id=order.id, version=order.version, snapshot=snap, diff=diff_snapshots(prev, snap),
                        reason=reason)
    order.revisions.append(rev)
    return rev


def move_stock(db: Session, sku: str, delta: float, reason: str, order_id: int | None) -> None:
    p = db.get(Product, sku, with_for_update=True)
    if p.stock + delta < -1e-9:
        raise OrderError(f"Not enough stock for {p.name}: have {fmt_qty(p.stock, p.unit)}, need {fmt_qty(-delta, p.unit)}")
    p.stock = round(p.stock + delta, 4)
    db.add(StockMovement(sku=sku, delta=delta, stock_after=p.stock, reason=reason, order_id=order_id))


def post_ledger(db: Session, customer: Customer, amount: float, kind: str, note: str, order_id: int | None) -> None:
    if abs(amount) < 0.005:
        return
    customer.balance = round(customer.balance + amount, 2)
    db.add(LedgerEntry(customer_id=customer.id, order_id=order_id, kind=kind, amount=round(amount, 2),
                       balance_after=customer.balance, note=note))


def stock_shortfalls(db: Session, order: Order) -> list[str]:
    need: dict[str, float] = {}
    for l in active_lines(order):
        if l.sku:
            need[l.sku] = need.get(l.sku, 0) + l.qty
    out = []
    for sku, q in need.items():
        p = db.get(Product, sku)
        if p.stock + 1e-9 < q:
            out.append(f"{p.name}: need {fmt_qty(q, p.unit)}, have {fmt_qty(p.stock, p.unit)}")
    return out


def confirm(db: Session, order: Order, by: str) -> OrderRevision:
    """The ONLY place an order becomes financially final. Called after explicit customer 'yes' or owner approval."""
    recompute(db, order)
    short = stock_shortfalls(db, order)
    if short:
        raise OrderError("; ".join(short))
    transition(order, "confirmed")
    for l in active_lines(order):
        if l.sku:
            move_stock(db, l.sku, -l.qty, f"order #{order.id} confirmed", order.id)
    cust = order.customer
    if order.payment_mode == "credit":
        post_ledger(db, cust, order.total, "credit_sale", f"Order #{order.id} on credit", order.id)
    else:
        db.add(LedgerEntry(customer_id=cust.id, order_id=order.id, kind="cash_sale", amount=0,
                           balance_after=cust.balance, note=f"Order #{order.id} cash Rs {order.total:g}"))
    if cust.ctype == "new" and order.payment_mode != "credit":
        pass
    order.confirmed_at = datetime.now()
    if not order.delivery_date:
        order.delivery_date = date.today()
    return add_revision(db, order, f"confirmed by {by}")


def apply_live_edit(db: Session, order: Order, changes: list[dict], reason: str) -> OrderRevision:
    """Edit a confirmed (not yet packed) order: touch only affected lines, adjust stock + ledger, new revision."""
    if order.status not in ("confirmed",) and not reason.startswith("owner approved"):
        raise OrderError(f"Order #{order.id} is {order.status}; edits need owner approval")
    before_qty = {l.id: (l.sku, l.qty) for l in active_lines(order)}
    old_total = order.total
    for ch in changes:
        kind = ch["kind"]
        if kind == "remove":
            ch["line"].active = False
        elif kind == "set_qty":
            ch["line"].qty = ch["qty"]
        elif kind == "add":
            order.lines.append(ch["line"])
        elif kind == "delivery":
            order.delivery_date = ch["date"]
    db.flush()
    recompute(db, order)
    # stock deltas only for affected lines
    for l in order.lines:
        old = before_qty.get(l.id)
        new_q = l.qty if l.active else 0
        old_q = old[1] if old else 0
        delta = new_q - old_q
        if l.sku and abs(delta) > 1e-9:
            move_stock(db, l.sku, -delta, f"order #{order.id} edit: {reason}", order.id)
    if order.payment_mode == "credit":
        post_ledger(db, order.customer, order.total - old_total, "adjustment",
                    f"Order #{order.id} revised ({reason})", order.id)
    return add_revision(db, order, reason)


def _net_stock_moved(db: Session, order_id: int) -> dict[str, float]:
    from sqlalchemy import select
    moved: dict[str, float] = {}
    for m in db.scalars(select(StockMovement).where(StockMovement.order_id == order_id)):
        moved[m.sku] = round(moved.get(m.sku, 0.0) + m.delta, 4)
    return moved


def _ensure_stock_deducted(db: Session, order: Order) -> None:
    need: dict[str, float] = {}
    for l in active_lines(order):
        if l.sku and l.qty > 0:
            need[l.sku] = round(need.get(l.sku, 0.0) + l.qty, 4)
    moved = _net_stock_moved(db, order.id)
    for sku, q in need.items():
        already_deducted = round(-moved.get(sku, 0.0), 4)
        missing = round(q - already_deducted, 4)
        if missing > 1e-6:
            move_stock(db, sku, -missing, f"order #{order.id} stock sync ({order.status})", order.id)


def reprice_open_orders(db: Session, sku: str | None = None) -> list[int]:
    from sqlalchemy import select
    from ..models import Conversation
    updated: list[int] = []
    for order in db.scalars(select(Order).where(Order.status.in_(PRE_CONFIRM), Order.is_historical.is_(False))):
        if sku and not any(l.active and l.sku == sku for l in order.lines):
            continue
        recompute(db, order)
        updated.append(order.id)
        conv = db.scalar(select(Conversation).where(Conversation.draft_order_id == order.id))
        if conv and conv.pending_question and conv.pending_question.get("order_id") == order.id:
            if conv.pending_question.get("type") == "confirm_order":
                from .replies import rs, t
                rows = [f"- {fmt_qty(l.qty, l.unit)} {db.get(Product, l.sku).name}: {rs(l.line_total)}"
                        for l in active_lines(order) if l.sku]
                disc = f" (saved {rs(order.discount)})" if order.discount > 0 else ""
                pay = "Credit (khata)" if order.payment_mode == "credit" else "Cash on delivery"
                lang = conv.language or "roman_urdu"
                conv.pending_question = {
                    **conv.pending_question,
                    "text": t("confirm_order", lang, lines="\n".join(rows), total=rs(order.total), disc=disc, pay=pay),
                }
    return updated


def set_status(db: Session, order: Order, new: str) -> None:
    if new in ("confirmed", "packed", "delivered") and order.status in PRE_CONFIRM:
        unresolved = [l for l in active_lines(order) if not l.sku or l.qty <= 0]
        if unresolved:
            raise OrderError(f"Order #{order.id} still has unresolved items before confirmation")
        confirm(db, order, "owner")
        if new in ("packed", "delivered"):
            transition(order, new)
        return
    if new in ("packed", "delivered") and order.status in ("confirmed", "packed"):
        _ensure_stock_deducted(db, order)
    if new == "cancelled" and order.status in ("confirmed", "packed"):
        moved = _net_stock_moved(db, order.id)
        for sku, net in moved.items():
            if net < -1e-9:
                move_stock(db, sku, -net, f"order #{order.id} cancelled", order.id)
        if order.payment_mode == "credit":
            post_ledger(db, order.customer, -order.total, "adjustment", f"Order #{order.id} cancelled", order.id)
    transition(order, new)


def parse_delivery(text: str | None) -> date | None:
    if not text:
        return None
    t = text.lower().strip()
    today = date.today()
    if t in ("tomorrow", "kal", "next day", "agle din"):
        return today + timedelta(days=1)
    if t in ("today", "aaj", "abhi"):
        return today
    if t in ("parson", "day after tomorrow"):
        return today + timedelta(days=2)
    days = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    for i, d in enumerate(days):
        if d in t:
            return today + timedelta(days=(i - today.weekday()) % 7 or 7)
    try:
        return date.fromisoformat(t[:10])
    except ValueError:
        return today + timedelta(days=1) if "tomorrow" in t or "kal" in t else None
