"""Load catalog, stock and customer records from input files (nothing is hard-coded in source).
Tolerant parsers: the CSV can use the brief's own column names and text like '10+ kg: Rs 300/kg' or '45 kg'."""
from __future__ import annotations

import csv
import io
import json
import re
from datetime import date, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from . import config
from .db import Base, engine
from .models import Customer, DailyPrice, LedgerEntry, Order, OrderLine, OrderRevision, Product
from .services import orders as O
from .services.units import UNIT_WORDS


def _num(s) -> float | None:
    if s is None:
        return None
    m = re.search(r"-?\d[\d,]*(\.\d+)?", str(s))
    return float(m.group().replace(",", "")) if m else None


def _unit(s: str) -> str:
    s = (s or "").strip().lower()
    return UNIT_WORDS.get(s, (s or "piece", 1))[0] if s not in ("kg", "pack", "dozen", "litre", "piece") else s


def _col(row: dict, *keys, exclude: tuple = ()) -> str | None:
    for k, v in row.items():
        kl = (k or "").strip().lower()
        if any(x in kl for x in exclude):
            continue
        if any(kl == key or key in kl for key in keys):
            return v
    return None


def _parse_bulk(p: Product, bulk_txt: str, unit: str) -> None:
    p.bulk_min_qty = p.bulk_price = None
    m = re.search(r"(\d+(?:\.\d+)?)\s*\+?\s*[a-z]*\s*:\s*rs\.?\s*([\d,]+(?:\.\d+)?)", bulk_txt.lower())
    if m:
        p.bulk_min_qty, p.bulk_price = float(m.group(1)), float(m.group(2).replace(",", ""))
    mp = re.search(r"rs\.?\s*([\d,]+(?:\.\d+)?)\s*/\s*(egg|piece|pc|pcs|unit|anda)", bulk_txt.lower())
    p.piece_price = float(mp.group(1).replace(",", "")) if mp else None
    p.pieces_per_unit = 12 if unit == "dozen" else None


def _gen_sku(db: Session, name: str) -> str:
    base = re.sub(r"[^A-Z0-9]+", "-", (name or "ITEM").upper()).strip("-")[:10] or "ITEM"
    idx = 1
    while True:
        cand = f"{base}-{idx:02d}"
        if not db.get(Product, cand):
            return cand
        idx += 1


def import_catalog(db: Session, content: str, replace_stock: bool = True) -> dict:
    reader = csv.DictReader(io.StringIO(content.lstrip("\ufeff")))
    n = 0
    seen = []
    for row in reader:
        name_raw = (_col(row, "item name", "name", exclude=("urdu",)) or "").strip()
        sku = (_col(row, "sku", "code") or "").strip()
        if not sku and not name_raw:
            continue
        if not sku:
            sku = _gen_sku(db, name_raw)
        name = name_raw or sku
        unit = _unit(_col(row, "unit", exclude=("price", "rate")) or "piece")
        price = _num(_col(row, "price", "rate", exclude=("bulk",)))
        bulk_txt = _col(row, "bulk") or ""
        stock = _num(_col(row, "stock", "qty", "quantity", exclude=("low",)))
        aliases = [a.strip().lower() for a in re.split(r"[,;|]", _col(row, "alias") or "") if a.strip()]
        p = db.get(Product, sku) or Product(sku=sku)
        old_price = p.price
        p.name, p.unit, p.active = name, unit, True
        if aliases or not p.aliases:
            p.aliases = aliases or [name.lower()]
        p.name_ur = (_col(row, "urdu") or p.name_ur or "").strip() or None
        if price is not None:
            p.price = price
            if old_price is not None and price != old_price:
                db.execute(delete(DailyPrice).where(DailyPrice.sku == sku, DailyPrice.day == date.today()))
        _parse_bulk(p, bulk_txt, unit)
        if stock is not None and (replace_stock or p.stock is None):
            p.stock = stock
        low = _num(_col(row, "low"))
        p.low_stock_threshold = low if low is not None else config.DEFAULT_LOW_STOCK.get(unit, 5)
        p.category = sku.split("-")[0].lower() if "-" in sku else "general"
        db.add(p)
        n += 1
        seen.append(sku)
    db.flush()
    for sku in seen:
        O.reprice_open_orders(db, sku)
    return {"products": n, "skus": seen}


def import_stock(db: Session, content: str) -> dict:
    created = updated = 0
    seen = []
    for row in csv.DictReader(io.StringIO(content.lstrip("\ufeff"))):
        sku = (_col(row, "sku", "code") or "").strip()
        name = (_col(row, "item name", "name", exclude=("urdu",)) or "").strip()
        if not sku and not name:
            continue
        p = db.get(Product, sku) if sku else None
        if not p and name:
            p = db.scalar(select(Product).where(Product.name.ilike(name)))
        is_new = p is None
        if is_new:
            if not sku:
                sku = _gen_sku(db, name)
            unit = _unit(_col(row, "unit", exclude=("price", "rate")) or "piece")
            price = _num(_col(row, "price", "rate", exclude=("bulk",)))
            if price is None:
                price = 0.0
            aliases = [a.strip().lower() for a in re.split(r"[,;|]", _col(row, "alias") or "") if a.strip()]
            if not aliases and name:
                aliases = [name.lower()]
            p = Product(
                sku=sku,
                name=name or sku,
                name_ur=(_col(row, "urdu") or "").strip() or None,
                aliases=aliases,
                unit=unit,
                price=price,
                stock=0.0,
                low_stock_threshold=_num(_col(row, "low")) or config.DEFAULT_LOW_STOCK.get(unit, 5),
                category=sku.split("-")[0].lower() if "-" in sku else "general",
                active=True,
            )
            bulk_txt = _col(row, "bulk") or ""
            if bulk_txt:
                _parse_bulk(p, bulk_txt, unit)
            db.add(p)
            db.flush()
            created += 1
        else:
            if name:
                p.name = name
            ur_name = (_col(row, "urdu") or "").strip()
            if ur_name:
                p.name_ur = ur_name
            unit_raw = _col(row, "unit", exclude=("price", "rate"))
            if unit_raw:
                p.unit = _unit(unit_raw)
            aliases_raw = _col(row, "alias")
            if aliases_raw is not None:
                aliases = [a.strip().lower() for a in re.split(r"[,;|]", aliases_raw) if a.strip()]
                if aliases:
                    p.aliases = aliases
            price = _num(_col(row, "price", "rate", exclude=("bulk",)))
            if price is not None:
                p.price = price
                db.execute(delete(DailyPrice).where(DailyPrice.sku == p.sku, DailyPrice.day == date.today()))
            bulk_txt = _col(row, "bulk")
            if bulk_txt is not None:
                _parse_bulk(p, bulk_txt, p.unit)
            low = _num(_col(row, "low"))
            if low is not None:
                p.low_stock_threshold = low
            updated += 1

        s = _num(_col(row, "stock", "qty", "quantity", exclude=("low",)))
        if s is not None and (is_new or abs(s - p.stock) > 1e-9):
            O.move_stock(db, p.sku, s - p.stock, "stock sheet import", None)
        seen.append(p.sku)
    db.flush()
    for sku in seen:
        O.reprice_open_orders(db, sku)
    return {"created": created, "updated": updated, "total": created + updated, "skus": seen}


def import_customers(db: Session, content: str) -> dict:
    content = content.lstrip("\ufeff").strip()
    if not content:
        return {"created": 0, "updated": 0, "customers": 0}
    if content.startswith("["):
        records = json.loads(content)
    else:
        records = []
        for row in csv.DictReader(io.StringIO(content)):
            ph = _col(row, "phone", "number", "mobile", "whatsapp", "contact")
            if not ph or not str(ph).strip():
                continue
            records.append({
                "phone": ph,
                "name": _col(row, "name", "customer"),
                "type": _col(row, "type", "ctype") or "household",
                "credit_limit": _num(_col(row, "limit", "credit_limit")) or 0,
                "balance": _num(_col(row, "balance", "khata")),
                "orders": [],
            })
    from .services.agent import norm_phone
    created = updated = 0
    for r in records:
        raw_phone = str(r.get("phone") or "").strip()
        if not raw_phone:
            continue
        phone = norm_phone(raw_phone)
        c = db.scalar(select(Customer).where(Customer.phone == phone))
        is_new = c is None
        if is_new:
            c = Customer(phone=phone)
            created += 1
        else:
            updated += 1
        c.name = (r.get("name") or "").strip() or c.name
        c.ctype = (r.get("type") or c.ctype or "household").lower()
        if r.get("credit_limit") is not None:
            c.credit_limit = float(r.get("credit_limit") or 0)
        bal = r.get("balance")
        if bal is not None:
            new_bal = float(bal or 0)
            if is_new:
                c.balance = new_bal
                db.add(c)
                db.flush()
                if c.balance:
                    db.add(LedgerEntry(customer_id=c.id, kind="opening_balance", amount=c.balance, balance_after=c.balance,
                                       note="opening balance from customer records",
                                       created_at=datetime.now() - timedelta(days=30)))
            else:
                delta = round(new_bal - c.balance, 2)
                db.add(c)
                db.flush()
                if abs(delta) > 0.005:
                    O.post_ledger(db, c, delta, "adjustment", "balance updated via customer import", None)
        else:
            db.add(c)
            db.flush()
        for o in r.get("orders", []):
            when = datetime.now() - timedelta(days=float(o.get("days_ago", 1)))
            if o.get("date"):
                when = datetime.fromisoformat(o["date"])
            order = Order(customer_id=c.id, status="delivered", payment_mode=o.get("payment_mode", "cash"),
                          created_at=when, confirmed_at=when, is_historical=True, version=1, meta={})
            db.add(order)
            db.flush()
            for it in o.get("items", []):
                p = db.get(Product, it["sku"])
                if not p:
                    continue
                order.lines.append(OrderLine(sku=p.sku, item_phrase=p.name, raw_text="history", qty=float(it["qty"]),
                                             unit=p.unit, unit_price=p.price, list_total=p.price * float(it["qty"]),
                                             line_total=p.price * float(it["qty"]), pending=[], meta={}))
            db.flush()
            order.subtotal = order.total = sum(l.line_total for l in order.lines)
            db.add(OrderRevision(order_id=order.id, version=1, snapshot=O.snapshot(db, order), diff={}, reason="imported history",
                                 created_at=when))
    db.flush()
    return {"created": created, "updated": updated, "customers": created + updated}


def reset_and_seed(db_factory) -> dict:
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    db = db_factory()
    try:
        out = {}
        cat = config.DATA_DIR / "catalog.csv"
        cus = config.DATA_DIR / "customers.json"
        if cat.exists():
            out["catalog"] = import_catalog(db, cat.read_text(encoding="utf-8"))
        if cus.exists():
            out["customers"] = import_customers(db, cus.read_text(encoding="utf-8"))
        db.commit()
        return out
    finally:
        db.close()
