"""Outputs generated from real database records: WhatsApp confirmation, bilingual PDF invoice
(with highlighted revision diffs), stock sheet and daily sales & credit ledger exports."""
from __future__ import annotations

import io
from datetime import date, datetime, time as dtime
from urllib.parse import quote

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import config
from ..models import Customer, LedgerEntry, Order, Product, StockMovement
from .orders import LIVE
from .replies import rs
from .units import fmt_qty

HAS_URDU = False
_pdf_ready = False


def _pdf_setup():
    """Load reportlab and the Urdu font on first use only (keeps API cold starts fast)."""
    global HAS_URDU, _pdf_ready
    if _pdf_ready:
        return
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    try:
        import arabic_reshaper  # noqa: F401
        from bidi.algorithm import get_display  # noqa: F401
        pdfmetrics.registerFont(TTFont("Naskh", str(config.FONT_DIR / "NotoNaskhArabic-Regular.ttf")))
        HAS_URDU = True
    except Exception:   # pragma: no cover
        HAS_URDU = False
    _pdf_ready = True


def ur(text: str) -> str:
    if not (HAS_URDU and text):
        return text or ""
    import arabic_reshaper
    from bidi.algorithm import get_display
    return get_display(arabic_reshaper.reshape(text))


# ------------------------------------------------------------------ WhatsApp
def whatsapp_text(db: Session, order: Order) -> str:
    rev = order.revisions[-1] if order.revisions else None
    diff = rev.diff if rev and rev.version > 1 else {}
    changed, added = set(diff.get("changed", [])), set(diff.get("added", [])) if rev and rev.version > 1 else set()
    head = f"*{config.SHOP_NAME}*\nOrder #{order.id} " + ("confirmed" if order.version <= 1 else f"updated (v{order.version})")
    rows = []
    for l in order.lines:
        if not l.active or not l.sku:
            continue
        p = db.get(Product, l.sku)
        mark = ""
        if l.id in changed:
            before = diff["before"].get(str(l.id)) or diff["before"].get(l.id) or {}
            mark = f"  _(changed from {before.get('qty', '?'):g})_" if isinstance(before.get("qty"), (int, float)) else "  _(changed)_"
        elif l.id in added:
            mark = "  _(new)_"
        sub = f" _(instead of {db.get(Product, l.substituted_from).name})_" if l.substituted_from else ""
        rows.append(f"- {fmt_qty(l.qty, l.unit)} {p.name}: {rs(l.line_total)}{sub}{mark}")
    for r in diff.get("removed", []):
        rows.append(f"- ~{fmt_qty(r['qty'], r['unit'])} {r['name']}~  _(removed)_")
    lines = "\n".join(rows)
    total = f"Total: *{rs(order.total)}*"
    if diff.get("total_before") is not None and diff.get("total_before") != order.total:
        total += f" (was {rs(diff['total_before'])})"
    if order.discount > 0:
        total += f"\nBulk savings: {rs(order.discount)}"
    pay = "Credit (khata)" if order.payment_mode == "credit" else "Cash on delivery"
    deliv = order.delivery_date.strftime("%a %d %b") if order.delivery_date else "today"
    extra = ""
    if order.payment_mode == "credit":
        extra = f"\nKhata balance: {rs(order.customer.balance)}"
    if "delivery_date" in diff.get("fields", []):
        deliv += "  _(changed)_"
    return f"{head}\n{lines}\n{total}\nPayment: {pay}{extra}\nDelivery: {deliv}\nShukriya!"


def whatsapp_link(phone: str, text: str) -> str:
    digits = "".join(c for c in phone if c.isdigit())
    return f"https://wa.me/{digits}?text={quote(text)}"


# ------------------------------------------------------------------ PDF invoice
def invoice_pdf(db: Session, order: Order, version: int | None = None) -> bytes:
    _pdf_setup()
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A5
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas
    INK = colors.HexColor("#1F2A44")
    MUTED = colors.HexColor("#5B6573")
    RULE = colors.HexColor("#C9D6CF")
    MARGIN_RED = colors.HexColor("#B4232C")
    HILITE = colors.HexColor("#FFE36E")
    ADDED = colors.HexColor("#CDEFD6")
    REMOVED = colors.HexColor("#F6D2D2")
    revs = {r.version: r for r in order.revisions}
    if not revs:
        raise ValueError("Order has no confirmed version yet")
    rev = revs.get(version or order.version) or revs[max(revs)]
    snap, diff = rev.snapshot, (rev.diff if rev.version > 1 else {})
    cust = order.customer
    buf = io.BytesIO()
    W, H = A5
    c = canvas.Canvas(buf, pagesize=A5)
    c.setTitle(f"Invoice {order.id} v{rev.version}")

    # ledger-paper margin rule
    c.setStrokeColor(MARGIN_RED)
    c.setLineWidth(0.8)
    c.line(14 * mm, 0, 14 * mm, H)
    c.line(15.2 * mm, 0, 15.2 * mm, H)
    x0, x1 = 20 * mm, W - 10 * mm
    y = H - 16 * mm

    c.setFillColor(INK)
    c.setFont("Helvetica-Bold", 14)
    c.drawString(x0, y, config.SHOP_NAME)
    if HAS_URDU:
        c.setFont("Naskh", 13)
        c.drawRightString(x1, y, ur(config.SHOP_NAME_UR))
    y -= 6 * mm
    c.setFont("Helvetica", 8)
    c.setFillColor(MUTED)
    c.drawString(x0, y, f"{config.SHOP_PHONE}")
    y -= 9 * mm

    c.setFillColor(INK)
    c.setFont("Helvetica-Bold", 11)
    title = "INVOICE" + (f"  v{rev.version}  (revised)" if rev.version > 1 else "")
    c.drawString(x0, y, title)
    if HAS_URDU:
        c.setFont("Naskh", 12)
        c.drawRightString(x1, y, ur("رسید") + (f"  {rev.version} " + ur("نظرثانی") if rev.version > 1 else ""))
    y -= 6 * mm
    c.setFont("Helvetica", 8.5)
    meta = [("Invoice", f"#{order.id}-v{rev.version}", "رسید نمبر"),
            ("Date", rev.created_at.strftime("%d %b %Y %H:%M"), "تاریخ"),
            ("Customer", f"{cust.name or 'New customer'}  {cust.phone}", "گاہک"),
            ("Payment", "Credit (khata)" if snap["payment_mode"] == "credit" else "Cash on delivery", "ادائیگی"),
            ("Delivery", snap.get("delivery_date") or "-", "ترسیل")]
    for k, v, u in meta:
        c.setFillColor(MUTED)
        c.drawString(x0, y, k)
        c.setFillColor(INK)
        hl = (k == "Delivery" and "delivery_date" in diff.get("fields", []))
        if hl:
            c.setFillColor(HILITE)
            c.rect(x0 + 22 * mm, y - 1.2 * mm, 40 * mm, 4.2 * mm, stroke=0, fill=1)
            c.setFillColor(INK)
        c.drawString(x0 + 23 * mm, y, v)
        if HAS_URDU:
            c.setFont("Naskh", 8.5)
            c.setFillColor(MUTED)
            c.drawRightString(x1, y, ur(u))
            c.setFont("Helvetica", 8.5)
        y -= 4.6 * mm
    y -= 3 * mm

    cols = [x0, x0 + 58 * mm, x0 + 78 * mm, x0 + 96 * mm]
    c.setFont("Helvetica-Bold", 8)
    c.setFillColor(INK)
    for label, xx, align in (("Item / اشیاء", cols[0], "l"), ("Qty", cols[1], "l"), ("Rate", cols[2], "l"), ("Amount", x1, "r")):
        if align == "r":
            c.drawRightString(xx, y, label)
        else:
            if "/" in label and HAS_URDU:
                c.drawString(xx, y, "Item")
                c.setFont("Naskh", 8)
                c.drawString(xx + 9 * mm, y, ur("اشیاء"))
                c.setFont("Helvetica-Bold", 8)
            else:
                c.drawString(xx, y, label)
    y -= 2 * mm
    c.setStrokeColor(INK)
    c.setLineWidth(0.6)
    c.line(x0, y, x1, y)
    y -= 5 * mm

    changed, added = set(map(int, diff.get("changed", []))), set(map(int, diff.get("added", [])))
    before = {int(k): v for k, v in diff.get("before", {}).items()}
    rows = [(l, "changed" if l["line_id"] in changed else "added" if l["line_id"] in added else "") for l in snap["lines"]]
    rows += [(r, "removed") for r in diff.get("removed", [])]
    for l, state in rows:
        p = db.get(Product, l["sku"]) if l.get("sku") else None
        if state:
            c.setFillColor({"changed": HILITE, "added": ADDED, "removed": REMOVED}[state])
            c.rect(x0 - 1.5 * mm, y - 5.6 * mm, x1 - x0 + 3 * mm, 9.2 * mm, stroke=0, fill=1)
        c.setFillColor(INK)
        c.setFont("Helvetica", 8.5)
        c.drawString(cols[0], y, l["name"][:34])
        if p and p.name_ur and HAS_URDU:
            c.setFont("Naskh", 8)
            c.setFillColor(MUTED)
            c.drawString(cols[0], y - 4 * mm, ur(p.name_ur))
            c.setFont("Helvetica", 8.5)
            c.setFillColor(INK)
        c.drawString(cols[1], y, fmt_qty(l["qty"], l["unit"]))
        c.drawString(cols[2], y, f"{l['unit_price']:g}" + ("*" if l.get("bulk") else ""))
        c.drawRightString(x1, y, f"{l['line_total']:,.0f}")
        if state == "removed":
            c.setStrokeColor(MARGIN_RED)
            c.line(cols[0], y + 1 * mm, x1, y + 1 * mm)
        c.setFont("Helvetica-Oblique", 6.5)
        c.setFillColor(MUTED)
        note = {"changed": f"changed (was {before.get(l['line_id'], {}).get('qty', '?')} / Rs {before.get(l['line_id'], {}).get('line_total', 0):,.0f})",
                "added": "added", "removed": "removed"}.get(state, "")
        if note:
            c.drawRightString(x1, y - 4 * mm, note)
        y -= 10 * mm
        c.setStrokeColor(RULE)
        c.setLineWidth(0.4)
        c.line(x0, y + 4 * mm, x1, y + 4 * mm)

    y -= 1 * mm
    def total_row(label, ulabel, value, bold=False):
        nonlocal y
        c.setFont("Helvetica-Bold" if bold else "Helvetica", 10 if bold else 8.5)
        c.setFillColor(INK)
        c.drawString(cols[2] - 12 * mm, y, label)
        c.drawRightString(x1, y, value)
        if HAS_URDU:
            c.setFont("Naskh", 9)
            c.setFillColor(MUTED)
            c.drawString(x0, y, ur(ulabel))
        y -= 5.5 * mm
    total_row("Subtotal", "ذیلی میزان", rs(snap["subtotal"]))
    if snap["discount"]:
        total_row("Bulk discount", "رعایت", "-" + rs(snap["discount"]))
    total_row("Total", "کل رقم", rs(snap["total"]), True)
    if diff.get("total_before") is not None and diff["total_before"] != snap["total"]:
        c.setFont("Helvetica-Oblique", 7.5)
        c.setFillColor(MUTED)
        c.drawRightString(x1, y, f"previous version total {rs(diff['total_before'])}")
        y -= 5 * mm
    if snap["payment_mode"] == "credit":
        total_row("Khata balance now", "کھاتہ بقایا", rs(cust.balance))
    y -= 4 * mm
    c.setFont("Helvetica", 6.5)
    c.setFillColor(MUTED)
    c.drawString(x0, y, "* bulk rate applied.  Highlighted rows changed in this version. Generated from live records.")
    c.showPage()
    c.save()
    return buf.getvalue()


# ------------------------------------------------------------------ Excel exports
def _fills():
    from openpyxl.styles import PatternFill
    return PatternFill("solid", fgColor="1F2A44"), PatternFill("solid", fgColor="FDE2E2")


def _sheet(ws, headers: list[str], rows: list[list], widths: list[int] | None = None):
    from openpyxl.styles import Alignment, Font
    from openpyxl.utils import get_column_letter
    HEAD, _ = _fills()
    ws.append(headers)
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = HEAD
        cell.alignment = Alignment(vertical="center")
    for r in rows:
        ws.append(r)
    for i, w in enumerate(widths or [18] * len(headers), 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A2"


def stock_xlsx(db: Session) -> bytes:
    from openpyxl import Workbook
    from .pricing import base_prices
    _, WARN = _fills()
    wb = Workbook()
    ws = wb.active
    ws.title = "Stock"
    rows = []
    start = datetime.combine(date.today(), dtime.min)
    for p in db.scalars(select(Product).order_by(Product.sku)):
        moved = sum(m.delta for m in db.scalars(select(StockMovement).where(StockMovement.sku == p.sku,
                                                                              StockMovement.created_at >= start)))
        price, bulk, src = base_prices(db, p)
        rows.append([p.sku, p.name, p.name_ur or "", p.unit, price, src, p.bulk_min_qty or "", bulk or "",
                     p.stock, round(-moved, 3), p.low_stock_threshold, "LOW" if p.stock <= p.low_stock_threshold else "OK"])
    _sheet(ws, ["SKU", "Item", "Urdu", "Unit", "Price today", "Price source", "Bulk min", "Bulk price", "Stock now",
                "Sold/moved today", "Low-stock level", "Status"], rows, [10, 30, 22, 8, 11, 12, 9, 10, 10, 14, 13, 8])
    for row in ws.iter_rows(min_row=2):
        if row[-1].value == "LOW":
            for cell in row:
                cell.fill = WARN
    ws2 = wb.create_sheet("Movements today")
    mv = db.scalars(select(StockMovement).where(StockMovement.created_at >= start).order_by(StockMovement.id))
    _sheet(ws2, ["Time", "SKU", "Change", "Stock after", "Reason", "Order"],
           [[m.created_at.strftime("%H:%M:%S"), m.sku, m.delta, m.stock_after, m.reason, m.order_id or ""] for m in mv],
           [10, 10, 10, 12, 44, 8])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def ledger_xlsx(db: Session, day: date | None = None) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font
    day = day or date.today()
    start, end = datetime.combine(day, dtime.min), datetime.combine(day, dtime.max)
    wb = Workbook()
    ws = wb.active
    ws.title = "Daily sales"
    orders = list(db.scalars(select(Order).where(Order.status.in_(LIVE), Order.confirmed_at >= start,
                                                  Order.confirmed_at <= end, Order.is_historical.is_(False))
                             .order_by(Order.confirmed_at)))
    rows = []
    for o in orders:
        items = "; ".join(f"{fmt_qty(l.qty, l.unit)} {l.sku}" for l in o.lines if l.active and l.sku)
        rows.append([o.id, o.confirmed_at.strftime("%H:%M"), o.customer.name or o.customer.phone, o.customer.phone,
                     items, o.subtotal, o.discount, o.total, o.payment_mode, o.status, f"v{o.version}"])
    _sheet(ws, ["Order", "Time", "Customer", "Phone", "Items", "Subtotal", "Discount", "Total", "Payment", "Status", "Version"],
           rows, [7, 7, 18, 16, 46, 10, 9, 10, 9, 10, 8])
    cash = sum(o.total for o in orders if o.payment_mode != "credit")
    credit = sum(o.total for o in orders if o.payment_mode == "credit")
    ws.append([])
    ws.append(["", "", "", "", "Cash sales", "", "", cash])
    ws.append(["", "", "", "", "Credit sales", "", "", credit])
    ws.append(["", "", "", "", "Total sales", "", "", cash + credit])
    for r in ws.iter_rows(min_row=ws.max_row - 2):
        for cell in r:
            cell.font = Font(bold=True)

    ws2 = wb.create_sheet("Credit ledger")
    entries = db.scalars(select(LedgerEntry).where(LedgerEntry.kind != "cash_sale").order_by(LedgerEntry.id))
    _sheet(ws2, ["Date", "Customer", "Phone", "Type", "Amount", "Balance after", "Order", "Note"],
           [[e.created_at.strftime("%d %b %H:%M"), db.get(Customer, e.customer_id).name or "", db.get(Customer, e.customer_id).phone,
             e.kind, e.amount, e.balance_after, e.order_id or "", e.note] for e in entries], [14, 18, 16, 14, 10, 13, 8, 40])
    ws3 = wb.create_sheet("Balances")
    _sheet(ws3, ["Customer", "Phone", "Type", "Credit limit", "Balance", "Available"],
           [[cu.name or "", cu.phone, cu.ctype, cu.credit_limit, cu.balance, cu.credit_limit - cu.balance]
            for cu in db.scalars(select(Customer).order_by(Customer.id))], [20, 16, 11, 12, 10, 10])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
