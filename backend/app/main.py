"""HTTP API + static frontend. Run: python run.py"""
from __future__ import annotations

import json
import os
import time
import logging
import re
from collections import Counter
from datetime import date, datetime, time as dtime, timedelta

from fastapi import BackgroundTasks, Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import delete, func, inspect, select
from sqlalchemy.orm import Session

from . import config
from .ai import gemini
from .db import Base, SessionLocal, engine, get_db
from .models import (Conversation, Customer, DailyPrice, Decision, LearnedAlias, LedgerEntry, Message, Order, OrderLine,
                     Product, Setting, StockMovement, Trace, WaDelivery)
from .seed import _gen_sku, import_catalog, import_customers, import_stock, reset_and_seed
from .services import agent
from .services import orders as O
from .services import whatsapp as WA
from .services.phone import InvalidPhone, validate_phone
from .services.outputs import invoice_pdf, ledger_xlsx, stock_xlsx, whatsapp_link, whatsapp_text
from .services.pricing import base_prices

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
app = FastAPI(title="Sauda - agentic kiryana ordering", version="1.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

MAX_UPLOAD = 15 * 1024 * 1024
AUDIO_EXT = {"ogg", "opus", "mp3", "m4a", "wav", "webm", "aac", "amr", "flac"}
IMAGE_EXT = {"jpg", "jpeg", "png", "webp", "heic", "heif"}


@app.on_event("startup")
def startup():
    if not inspect(engine).has_table("products"):
        reset_and_seed(SessionLocal)
    else:
        Base.metadata.create_all(engine)
    db = SessionLocal()
    try:
        saved_phone = WA.get_setting(db, "shop_whatsapp", "").strip()
        if saved_phone:
            config.SHOP_PHONE = saved_phone
        WA.verify_token(db)      # make sure a stable, random verify token exists
        db.commit()
    finally:
        db.close()
    WA.start_outbox(SessionLocal)


_ai_sync = {"at": 0.0}
_ENV_KEY = bool(config.GEMINI_API_KEY)


def sync_ai_settings() -> None:
    """Environment variables win. Otherwise use the key/model saved from the dashboard (shared via the DB)."""
    if time.time() - _ai_sync["at"] < 30:
        return
    _ai_sync["at"] = time.time()
    try:
        with SessionLocal() as db:
            key = WA.get_setting(db, "gemini_api_key").strip()
            model = WA.get_setting(db, "gemini_model").strip()
            fb = WA.get_setting(db, "gemini_fallback_model").strip()
    except Exception:
        return
    changed = False
    if not _ENV_KEY and key and key != config.GEMINI_API_KEY:
        config.GEMINI_API_KEY, changed = key, True
    if model and not os.getenv("GEMINI_MODEL") and model != config.GEMINI_MODEL:
        config.GEMINI_MODEL, changed = model, True
    fb = config.clean_fallback(fb) if fb else ""
    if fb and not os.getenv("GEMINI_FALLBACK_MODEL") and fb != config.GEMINI_FALLBACK_MODEL:
        config.GEMINI_FALLBACK_MODEL, changed = fb, True
    if changed:
        gemini.reset_client()


@app.middleware("http")
async def deliver_whatsapp_after_writes(request: Request, call_next):
    """After any request that can create outbound messages, push them to WhatsApp before returning.
    Works the same on a long-running server and on Vercel Functions (which have no background threads)."""
    if request.url.path.startswith("/api/"):
        from starlette.concurrency import run_in_threadpool
        await run_in_threadpool(sync_ai_settings)
    response = await call_next(request)
    path = request.url.path
    if (request.method in ("POST", "PATCH", "PUT", "DELETE") and path.startswith("/api/")
            and not path.startswith("/api/whatsapp/webhook") and response.status_code < 500):
        from starlette.concurrency import run_in_threadpool
        try:
            await run_in_threadpool(WA.deliver_pending, SessionLocal)
        except Exception as e:   # delivery problems never break the owner's action
            logging.getLogger("sauda").warning("WhatsApp delivery error: %s", e)
    return response


@app.exception_handler(O.OrderError)
def order_error(_, exc: O.OrderError):
    return JSONResponse(status_code=409, content={"detail": str(exc)})


# ------------------------------------------------------------------ serializers
def ser_product(db: Session, p: Product) -> dict:
    price, bulk, src = base_prices(db, p)
    return {"sku": p.sku, "name": p.name, "name_ur": p.name_ur, "aliases": p.aliases, "unit": p.unit, "price": price,
            "base_price": p.price, "price_source": src, "bulk_min_qty": p.bulk_min_qty, "bulk_price": bulk,
            "piece_price": p.piece_price, "stock": p.stock, "low_stock_threshold": p.low_stock_threshold,
            "low": p.stock <= p.low_stock_threshold, "category": p.category}


def ser_line(db: Session, l: OrderLine) -> dict:
    p = db.get(Product, l.sku) if l.sku else None
    return {"id": l.id, "sku": l.sku, "name": p.name if p else l.item_phrase, "name_ur": p.name_ur if p else None,
            "raw_text": l.raw_text, "item_phrase": l.item_phrase, "qty": l.qty, "unit": l.unit, "unit_price": l.unit_price,
            "line_total": l.line_total, "bulk_applied": l.bulk_applied, "confidence": l.confidence,
            "match_reason": l.match_reason, "substituted_from": l.substituted_from, "pending": l.pending,
            "active": l.active, "candidates": (l.meta or {}).get("candidates")}


def ser_order(db: Session, o: Order, full: bool = False) -> dict:
    d = {"id": o.id, "status": o.status, "version": o.version, "customer": {"id": o.customer.id, "name": o.customer.name,
         "phone": o.customer.phone, "type": o.customer.ctype}, "payment_mode": o.payment_mode,
         "delivery_date": o.delivery_date.isoformat() if o.delivery_date else None, "subtotal": o.subtotal,
         "discount": o.discount, "total": o.total, "risk_flags": o.risk_flags, "created_at": o.created_at.isoformat(),
         "updated_at": o.updated_at.isoformat() if o.updated_at else None,
         "items": [{"name": (db.get(Product, l.sku).name if l.sku else l.item_phrase), "qty": l.qty, "unit": l.unit,
                    "pending": bool(l.pending)} for l in o.lines if l.active],
         "pending_decision": db.scalar(select(func.count()).select_from(Decision).where(
             Decision.order_id == o.id, Decision.status == "pending")) or 0}
    if full:
        d["lines"] = [ser_line(db, l) for l in o.lines]
        d["revisions"] = [{"version": r.version, "snapshot": r.snapshot, "diff": r.diff, "reason": r.reason,
                           "created_at": r.created_at.isoformat()} for r in o.revisions]
        d["meta"] = o.meta
        if o.revisions:
            txt = whatsapp_text(db, o)
            d["whatsapp"] = {"text": txt, "link": whatsapp_link(o.customer.phone, txt)}
    return d


def ser_msg(m: Message) -> dict:
    return {"id": m.id, "direction": m.direction, "kind": m.kind, "text": m.text, "transcript": m.transcript,
            "media_url": f"/api/media/{m.media_path}" if m.media_path else None, "options": m.options,
            "attachment": m.attachment, "trace_id": m.trace_id, "order_id": m.order_id,
            "created_at": m.created_at.isoformat()}


def ser_decision(db: Session, d: Decision) -> dict:
    o = db.get(Order, d.order_id) if d.order_id else None
    c = db.scalar(select(Customer).where(Customer.phone == d.phone))
    return {"id": d.id, "type": d.dtype, "status": d.status, "phone": d.phone, "customer": c.name if c else None,
            "order_id": d.order_id, "title": d.title, "detail": d.detail, "severity": d.severity, "payload": d.payload,
            "resolution": d.resolution, "created_at": d.created_at.isoformat(),
            "order": ser_order(db, o, True) if o else None}


# ------------------------------------------------------------------ meta
@app.get("/api/health")
def health(db: Session = Depends(get_db)):
    wa = WA.get_status(db)
    return {"ok": True, "ai_configured": gemini.is_configured(), "model": config.GEMINI_MODEL,
            "fallback_model": config.GEMINI_FALLBACK_MODEL, "shop": config.SHOP_NAME, "shop_ur": config.SHOP_NAME_UR,
            "shop_phone": wa["shop_phone"], "whatsapp_configured": wa["configured"],
            "duplicate_window_s": config.DUPLICATE_WINDOW_S, "db": config.DATABASE_URL.split(":")[0], "ai": gemini.status(),
            "ephemeral_db": config.EPHEMERAL_DB, "on_vercel": config.ON_VERCEL}


@app.get("/api/samples")
def samples():
    f = config.DATA_DIR / "sample_messages.jsonl"
    if not f.exists():
        return []
    return [json.loads(l) for l in f.read_text(encoding="utf-8").splitlines() if l.strip()]


# ------------------------------------------------------------------ chat
@app.post("/api/chat/send")
async def chat_send(phone: str = Form(...), text: str | None = Form(None), client_msg_id: str | None = Form(None),
                    file: UploadFile | None = File(None), db: Session = Depends(get_db)):
    media = mime = filename = None
    kind = "text"
    if file is not None and file.filename:
        media = await file.read()
        filename = file.filename
        kind = media_kind(media)
        mime = (file.content_type or "").split(";")[0].strip().lower() or None
    if not media and not (text or "").strip():
        raise HTTPException(422, "Empty message")
    try:
        phone = validate_phone(phone)
    except InvalidPhone as e:
        raise HTTPException(422, str(e))
    from starlette.concurrency import run_in_threadpool
    return await run_in_threadpool(agent.handle_inbound, db, phone, kind, (text or "").strip() or None, media, mime,
                                   filename, client_msg_id)


def media_kind(raw: bytes) -> str:
    """Image or voice note, decided from the file's bytes (not its name or declared type)."""
    from .services.media import sniff_audio, sniff_image
    if len(raw) > 15 * 1024 * 1024:
        raise HTTPException(413, "That file is larger than 15 MB. Please send a smaller photo or a shorter voice note.")
    if sniff_image(raw):
        return "image"
    if sniff_audio(raw):
        return "audio"
    raise HTTPException(415, "That file isn't a photo (JPG, PNG, WEBP) or a voice recording (WAV, OGG, MP3, M4A).")


@app.post("/api/inputs/analyze")
async def inputs_analyze(phone: str = Form(...), file: UploadFile = File(...), transcript: str | None = Form(None),
                         speech_lang: str | None = Form(None), db: Session = Depends(get_db)):
    """Read a voice note or photo for review. Nothing is ordered until /api/inputs/confirm."""
    raw = await file.read()
    kind = media_kind(raw)
    from starlette.concurrency import run_in_threadpool
    from .services import inputs
    try:
        return await run_in_threadpool(inputs.analyze, db, phone, kind, raw, transcript, speech_lang)
    except inputs.InputError as e:
        raise HTTPException(e.status, e.message)


class ConfirmIn(BaseModel):
    analysis_id: str
    phone: str
    text: str | None = None
    items: list[dict] | None = None


@app.post("/api/inputs/confirm")
async def inputs_confirm(body: ConfirmIn, db: Session = Depends(get_db)):
    """Customer reviewed the recognised items: put them into the normal order workflow."""
    from starlette.concurrency import run_in_threadpool
    from .services import inputs
    try:
        return await run_in_threadpool(inputs.confirm, db, body.analysis_id, body.phone, body.text, body.items)
    except inputs.InputError as e:
        raise HTTPException(e.status, e.message)


@app.get("/api/chat/{phone}/messages")
def chat_messages(phone: str, db: Session = Depends(get_db)):
    phone = agent.norm_phone(phone)
    msgs = list(db.scalars(select(Message).where(Message.phone == phone).order_by(Message.id)))
    conv = db.scalar(select(Conversation).where(Conversation.phone == phone))
    dl = {d.message_id: d for d in db.scalars(select(WaDelivery).where(WaDelivery.message_id.in_([m.id for m in msgs])))}
    out = []
    for m in msgs:
        d = ser_msg(m)
        d["sender"] = "customer" if m.direction == "in" else ("ai" if m.trace_id else "shop")
        if m.id in dl:
            d["delivery"] = {"status": dl[m.id].status, "error": dl[m.id].error}
        out.append(d)
    return {"messages": out, "pending_question": conv.pending_question if conv else None,
            "linked": WA.is_linked(db, phone), "window_open": WA.window_open(db, phone), "ai_paused": WA.ai_paused(db, phone)}


@app.get("/api/media/{name}")
def media(name: str, db: Session = Depends(get_db)):
    from .models import MediaFile
    mf = db.get(MediaFile, name)
    if mf:
        return Response(mf.data, media_type=mf.mime, headers={"Cache-Control": "private, max-age=86400"})
    path = (config.UPLOAD_DIR / name).resolve()
    if config.UPLOAD_DIR.resolve() not in path.parents or not path.exists():
        raise HTTPException(404)
    return FileResponse(path)


@app.get("/api/conversations")
def conversations(db: Session = Depends(get_db)):
    out = []
    for c in db.scalars(select(Customer).order_by(Customer.id)):
        conv = db.scalar(select(Conversation).where(Conversation.phone == c.phone))
        out.append({"phone": c.phone, "name": c.name, "type": c.ctype, "balance": c.balance, "credit_limit": c.credit_limit,
                    "updated_at": conv.updated_at.isoformat() if conv else None})
    return out


# ------------------------------------------------------------------ orders
@app.get("/api/orders")
def list_orders(status: str | None = None, limit: int = 200, db: Session = Depends(get_db)):
    q = select(Order).where(Order.is_historical.is_(False)).order_by(Order.id.desc()).limit(min(limit, 500))
    if status:
        q = q.where(Order.status.in_(status.split(",")))
    return [ser_order(db, o) for o in db.scalars(q)]


@app.get("/api/orders/{oid}")
def get_order(oid: int, db: Session = Depends(get_db)):
    o = db.get(Order, oid) or HTTPException(404)
    if isinstance(o, HTTPException):
        raise o
    return ser_order(db, o, True)


class StatusIn(BaseModel):
    status: str


@app.post("/api/orders/{oid}/status")
def order_status(oid: int, body: StatusIn, db: Session = Depends(get_db)):
    o = db.get(Order, oid)
    if not o:
        raise HTTPException(404)
    was_pre = o.status in O.PRE_CONFIRM
    O.set_status(db, o, body.status)
    if was_pre and body.status in ("confirmed", "packed", "delivered"):
        conv = db.scalar(select(Conversation).where(Conversation.phone == o.customer.phone))
        if conv:
            conv.draft_order_id = None
            conv.active_order_id = o.id
            conv.pending_question = None
        agent.owner_message(db, o.customer.phone, whatsapp_text(db, o), o, True)
    if body.status in ("packed", "delivered"):
        msg = {"packed": f"Order #{o.id} is packed and will leave soon.", "delivered": f"Order #{o.id} delivered. Shukriya!"}
        agent.owner_message(db, o.customer.phone, msg[body.status], o)
    db.commit()
    return ser_order(db, o, True)


class CorrectIn(BaseModel):
    sku: str


@app.post("/api/orders/{oid}/lines/{lid}/correct")
def correct(oid: int, lid: int, body: CorrectIn, db: Session = Depends(get_db)):
    o, l = db.get(Order, oid), db.get(OrderLine, lid)
    if not o or not l or l.order_id != o.id or not db.get(Product, body.sku):
        raise HTTPException(404)
    learned = agent.correct_line(db, o, l, body.sku)
    db.commit()
    return {"order": ser_order(db, o, True), "learned": learned}


@app.get("/api/orders/{oid}/invoice.pdf")
def invoice(oid: int, version: int | None = None, db: Session = Depends(get_db)):
    o = db.get(Order, oid)
    if not o:
        raise HTTPException(404)
    try:
        pdf = invoice_pdf(db, o, version)
    except ValueError as e:
        raise HTTPException(409, str(e))
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="invoice-{o.id}-v{version or o.version}.pdf"'})


# ------------------------------------------------------------------ products
@app.get("/api/products")
def products(db: Session = Depends(get_db)):
    return [ser_product(db, p) for p in db.scalars(select(Product).where(Product.active.is_(True)).order_by(Product.sku))]


class ProductCreate(BaseModel):
    sku: str | None = None
    name: str
    name_ur: str | None = None
    aliases: list[str] | str = []
    unit: str = "kg"
    price: float
    bulk_min_qty: float | None = None
    bulk_price: float | None = None
    piece_price: float | None = None
    stock: float = 0
    low_stock_threshold: float | None = None
    category: str | None = None


@app.post("/api/products")
def create_product(body: ProductCreate, db: Session = Depends(get_db)):
    name = body.name.strip()
    if not name:
        raise HTTPException(400, "Product name is required")
    sku = (body.sku or "").strip().upper() or _gen_sku(db, name)
    if db.get(Product, sku):
        raise HTTPException(409, f"SKU {sku} already exists")
    unit = body.unit.strip().lower() or "piece"
    if isinstance(body.aliases, str):
        aliases = [a.strip().lower() for a in re.split(r"[,;|]", body.aliases) if a.strip()]
    else:
        aliases = [a.strip().lower() for a in body.aliases if a.strip()]
    if name.lower() not in aliases:
        aliases = aliases or [name.lower()]
    p = Product(
        sku=sku,
        name=name,
        name_ur=(body.name_ur or "").strip() or None,
        aliases=aliases,
        unit=unit,
        price=float(body.price),
        bulk_min_qty=body.bulk_min_qty,
        bulk_price=body.bulk_price,
        piece_price=body.piece_price,
        pieces_per_unit=12 if unit == "dozen" else None,
        stock=0.0,
        low_stock_threshold=body.low_stock_threshold if body.low_stock_threshold is not None else config.DEFAULT_LOW_STOCK.get(unit, 5),
        category=(body.category or (sku.split("-")[0].lower() if "-" in sku else "general")),
        active=True,
    )
    db.add(p)
    db.flush()
    if body.stock > 0:
        O.move_stock(db, p.sku, float(body.stock), "initial stock added", None)
    db.commit()
    return ser_product(db, p)


class ProductPatch(BaseModel):
    name: str | None = None
    name_ur: str | None = None
    aliases: list[str] | str | None = None
    unit: str | None = None
    stock: float | None = None
    price: float | None = None
    daily_price: float | None = None
    clear_daily_price: bool = False
    bulk_min_qty: float | None = None
    bulk_price: float | None = None
    piece_price: float | None = None
    low_stock_threshold: float | None = None


@app.patch("/api/products/{sku}")
def patch_product(sku: str, body: ProductPatch, db: Session = Depends(get_db)):
    p = db.get(Product, sku)
    if not p:
        raise HTTPException(404)
    price_changed = False
    if body.name is not None and body.name.strip():
        p.name = body.name.strip()
    if body.name_ur is not None:
        p.name_ur = body.name_ur.strip() or None
    if body.aliases is not None:
        if isinstance(body.aliases, str):
            p.aliases = [a.strip().lower() for a in re.split(r"[,;|]", body.aliases) if a.strip()]
        else:
            p.aliases = [a.strip().lower() for a in body.aliases if a.strip()]
    if body.unit is not None and body.unit.strip():
        p.unit = body.unit.strip().lower()
        p.pieces_per_unit = 12 if p.unit == "dozen" else None
    if body.stock is not None and body.stock != p.stock:
        O.move_stock(db, sku, body.stock - p.stock, "owner stock adjustment", None)
    if body.price is not None:
        if body.price != p.price:
            price_changed = True
        p.price = body.price
        # Clear today's override when owner edits the base rate directly unless daily_price is also set
        if body.daily_price is None:
            db.execute(delete(DailyPrice).where(DailyPrice.sku == sku, DailyPrice.day == date.today()))
    if body.clear_daily_price:
        db.execute(delete(DailyPrice).where(DailyPrice.sku == sku, DailyPrice.day == date.today()))
        price_changed = True
    if body.bulk_min_qty is not None:
        p.bulk_min_qty = body.bulk_min_qty if body.bulk_min_qty > 0 else None
        price_changed = True
    if body.bulk_price is not None:
        p.bulk_price = body.bulk_price if body.bulk_price > 0 else None
        price_changed = True
    if body.piece_price is not None:
        p.piece_price = body.piece_price if body.piece_price > 0 else None
        price_changed = True
    if body.low_stock_threshold is not None:
        p.low_stock_threshold = body.low_stock_threshold
    if body.daily_price is not None:
        dp = db.scalar(select(DailyPrice).where(DailyPrice.sku == sku, DailyPrice.day == date.today()))
        if dp:
            dp.price = body.daily_price
        else:
            db.add(DailyPrice(sku=sku, day=date.today(), price=body.daily_price))
        price_changed = True
    db.flush()
    if price_changed:
        O.reprice_open_orders(db, sku)
    db.commit()
    return ser_product(db, p)


@app.get("/api/products/{sku}/movements")
def movements(sku: str, db: Session = Depends(get_db)):
    return [{"delta": m.delta, "stock_after": m.stock_after, "reason": m.reason, "order_id": m.order_id,
             "created_at": m.created_at.isoformat()}
            for m in db.scalars(select(StockMovement).where(StockMovement.sku == sku).order_by(StockMovement.id.desc()).limit(50))]


# ------------------------------------------------------------------ customers & ledger
@app.get("/api/customers")
def customers(db: Session = Depends(get_db)):
    out = []
    for c in db.scalars(select(Customer).order_by(Customer.id)):
        n = db.scalar(select(func.count()).select_from(Order).where(Order.customer_id == c.id, Order.status.in_(O.LIVE)))
        spent = db.scalar(select(func.coalesce(func.sum(Order.total), 0)).where(Order.customer_id == c.id,
                                                                                Order.status.in_(O.LIVE)))
        out.append({"id": c.id, "phone": c.phone, "name": c.name, "type": c.ctype, "credit_limit": c.credit_limit,
                    "balance": c.balance, "orders": n, "spent": spent})
    return out


@app.get("/api/customers/{cid}")
def customer(cid: int, db: Session = Depends(get_db)):
    c = db.get(Customer, cid)
    if not c:
        raise HTTPException(404)
    orders = db.scalars(select(Order).where(Order.customer_id == c.id).order_by(Order.created_at.desc()).limit(30))
    ledger = db.scalars(select(LedgerEntry).where(LedgerEntry.customer_id == c.id).order_by(LedgerEntry.id.desc()))
    usual = Counter()
    for o in c.orders:
        if o.status in O.LIVE:
            for l in o.lines:
                if l.active and l.sku:
                    usual[l.sku] += 1
    learned = db.scalars(select(LearnedAlias).where(LearnedAlias.customer_id == c.id))
    return {"id": c.id, "phone": c.phone, "name": c.name, "type": c.ctype, "credit_limit": c.credit_limit,
            "balance": c.balance, "orders": [ser_order(db, o) for o in orders],
            "ledger": [{"kind": e.kind, "amount": e.amount, "balance_after": e.balance_after, "note": e.note,
                        "order_id": e.order_id, "created_at": e.created_at.isoformat()} for e in ledger],
            "usual": [{"sku": s, "name": db.get(Product, s).name, "count": n} for s, n in usual.most_common(5)],
            "learned": [{"phrase": a.phrase, "sku": a.sku, "weight": a.weight} for a in learned]}


class CustomerCreate(BaseModel):
    phone: str
    name: str | None = None
    type: str = "household"
    credit_limit: float = 0
    balance: float = 0


@app.post("/api/customers")
def create_customer(body: CustomerCreate, db: Session = Depends(get_db)):
    try:
        phone = validate_phone(body.phone)
    except InvalidPhone as e:
        raise HTTPException(422, str(e))
    if db.scalar(select(Customer).where(Customer.phone == phone)):
        raise HTTPException(409, f"Customer with number {phone} already exists")
    c = Customer(
        phone=phone,
        name=(body.name or "").strip() or None,
        ctype=(body.type or "household").lower(),
        credit_limit=float(body.credit_limit or 0),
        balance=float(body.balance or 0),
    )
    db.add(c)
    db.flush()
    if c.balance:
        db.add(LedgerEntry(customer_id=c.id, kind="opening_balance", amount=c.balance,
                           balance_after=c.balance, note="opening balance"))
    db.commit()
    return {"id": c.id, "phone": c.phone, "name": c.name, "type": c.ctype,
            "credit_limit": c.credit_limit, "balance": c.balance, "orders": 0, "spent": 0}


class CustomerPatch(BaseModel):
    name: str | None = None
    type: str | None = None
    credit_limit: float | None = None


@app.patch("/api/customers/{cid}")
def patch_customer(cid: int, body: CustomerPatch, db: Session = Depends(get_db)):
    c = db.get(Customer, cid)
    if not c:
        raise HTTPException(404)
    if body.name is not None:
        c.name = body.name.strip() or None
    if body.type is not None:
        c.ctype = body.type.lower()
    if body.credit_limit is not None:
        c.credit_limit = float(body.credit_limit)
    db.commit()
    return {"id": c.id, "phone": c.phone, "name": c.name, "type": c.ctype,
            "credit_limit": c.credit_limit, "balance": c.balance}


class PaymentIn(BaseModel):
    amount: float
    note: str | None = None


@app.post("/api/customers/{cid}/payment")
def payment(cid: int, body: PaymentIn, db: Session = Depends(get_db)):
    c = db.get(Customer, cid)
    if not c or body.amount <= 0:
        raise HTTPException(400, "Invalid payment")
    O.post_ledger(db, c, -body.amount, "payment", body.note or "payment received", None)
    db.commit()
    return {"balance": c.balance}


@app.get("/api/ledger")
def ledger(db: Session = Depends(get_db)):
    rows = db.scalars(select(LedgerEntry).where(LedgerEntry.kind != "cash_sale").order_by(LedgerEntry.id.desc()).limit(300))
    return [{"id": e.id, "customer": db.get(Customer, e.customer_id).name or db.get(Customer, e.customer_id).phone,
             "customer_id": e.customer_id, "kind": e.kind, "amount": e.amount, "balance_after": e.balance_after,
             "note": e.note, "order_id": e.order_id, "created_at": e.created_at.isoformat()} for e in rows]


# ------------------------------------------------------------------ decisions
@app.get("/api/decisions")
def decisions(status: str = "pending", db: Session = Depends(get_db)):
    q = select(Decision).order_by(Decision.id.desc()).limit(200)
    if status != "all":
        q = q.where(Decision.status == status)
    return [ser_decision(db, d) for d in db.scalars(q)]


class ResolveIn(BaseModel):
    action: str        # approve | reject | correct | resolve | dismiss
    note: str | None = None
    amount: float | None = None


@app.post("/api/decisions/{did}/resolve")
def resolve(did: int, body: ResolveIn, db: Session = Depends(get_db)):
    d = db.get(Decision, did)
    if not d:
        raise HTTPException(404)
    result = agent.resolve_decision(db, d, body.action, body.note, body.amount)
    db.commit()
    return {"result": result, "decision": ser_decision(db, d)}


# ------------------------------------------------------------------ dashboard
@app.get("/api/dashboard")
def dashboard(db: Session = Depends(get_db)):
    start = datetime.combine(date.today(), dtime.min)
    today_orders = list(db.scalars(select(Order).where(Order.status.in_(O.LIVE), Order.confirmed_at >= start,
                                                        Order.is_historical.is_(False))))
    revenue = sum(o.total for o in today_orders)
    credit = sum(o.total for o in today_orders if o.payment_mode == "credit")
    hourly = Counter()
    items = Counter()
    for o in today_orders:
        hourly[o.confirmed_at.hour] += o.total
        for l in o.lines:
            if l.active and l.sku:
                items[l.sku] += l.line_total
    board = Counter(s for (s,) in db.execute(select(Order.status).where(Order.is_historical.is_(False))))
    traces = list(db.scalars(select(Trace).where(Trace.created_at >= start)))
    tok = sum(t.total_tokens or 0 for t in traces)
    gem = [t for t in traces if t.ai_mode == "gemini"]
    return {
        "revenue": revenue, "orders": len(today_orders), "credit_sales": credit, "cash_sales": revenue - credit,
        "avg_order": round(revenue / len(today_orders), 2) if today_orders else 0,
        "hourly": [{"hour": f"{h:02d}:00", "total": hourly.get(h, 0)} for h in range(8, 23)],
        "top_items": [{"sku": s, "name": db.get(Product, s).name, "total": v} for s, v in items.most_common(5)],
        "board": board, "pending_decisions": db.scalar(select(func.count()).select_from(Decision).where(Decision.status == "pending")),
        "low_stock": [ser_product(db, p) for p in db.scalars(select(Product).where(Product.active.is_(True),
                                                                                    Product.stock <= Product.low_stock_threshold))],
        "outstanding_credit": db.scalar(select(func.coalesce(func.sum(Customer.balance), 0))),
        "ai": {"messages_today": len(traces), "gemini_calls": len(gem), "tokens_today": tok,
               "avg_model_ms": int(sum(t.model_latency_ms or 0 for t in gem) / len(gem)) if gem else None,
               "fallback_calls": sum(1 for t in traces if t.ai_mode == "fallback_rules")},
    }


# ------------------------------------------------------------------ traces
def ser_trace(t: Trace, full=False) -> dict:
    d = {"id": t.id, "phone": t.phone, "input_kind": t.input_kind, "ai_mode": t.ai_mode, "model": t.model,
         "prompt_tokens": t.prompt_tokens, "output_tokens": t.output_tokens, "thought_tokens": t.thought_tokens,
         "total_tokens": t.total_tokens, "model_latency_ms": t.model_latency_ms, "total_latency_ms": t.total_latency_ms,
         "outcome": t.outcome, "risk_flags": t.risk_flags, "created_at": t.created_at.isoformat(),
         "stages": [s["stage"] for s in t.steps], "message_id": t.message_id}
    if full:
        d["steps"], d["extraction"] = t.steps, t.extraction
    return d


@app.get("/api/traces")
def traces(limit: int = 60, phone: str | None = None, db: Session = Depends(get_db)):
    q = select(Trace).order_by(Trace.id.desc()).limit(min(limit, 300))
    if phone:
        q = q.where(Trace.phone == agent.norm_phone(phone))
    return [ser_trace(t) for t in db.scalars(q)]


@app.get("/api/traces/{tid}")
def trace(tid: int, db: Session = Depends(get_db)):
    t = db.get(Trace, tid)
    if not t:
        raise HTTPException(404)
    d = ser_trace(t, True)
    m = db.get(Message, t.message_id) if t.message_id else None
    d["message"] = ser_msg(m) if m else None
    return d


# ------------------------------------------------------------------ exports & imports
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@app.get("/api/export/stock.xlsx")
def export_stock(db: Session = Depends(get_db)):
    return Response(stock_xlsx(db), media_type=XLSX,
                    headers={"Content-Disposition": f'attachment; filename="stock-{date.today()}.xlsx"'})


@app.get("/api/export/ledger.xlsx")
def export_ledger(db: Session = Depends(get_db)):
    return Response(ledger_xlsx(db), media_type=XLSX,
                    headers={"Content-Disposition": f'attachment; filename="sales-credit-ledger-{date.today()}.xlsx"'})


@app.post("/api/import/{kind}")
async def do_import(kind: str, file: UploadFile = File(...), db: Session = Depends(get_db)):
    content = (await file.read()).decode("utf-8-sig", errors="replace")
    if kind == "catalog":
        res = import_catalog(db, content)
    elif kind == "stock":
        res = import_stock(db, content)
    elif kind == "customers":
        res = import_customers(db, content)
    elif kind == "messages":
        db.commit()
        res = {"processed": []}
        for line in content.splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            out = agent.handle_inbound(db, r.get("from") or r.get("phone"), "text", r.get("text"))
            res["processed"].append({"from": r.get("from"), "text": r.get("text"), "outcome": out["outcome"]})
        return res
    else:
        raise HTTPException(404, "Unknown import type")
    db.commit()
    return res


@app.post("/api/admin/reset")
def reset():
    for f in config.UPLOAD_DIR.glob("*"):
        f.unlink(missing_ok=True)
    return reset_and_seed(SessionLocal)


# ------------------------------------------------------------------ AI & WhatsApp settings / integration
@app.get("/api/settings/ai")
def get_ai_settings():
    k = config.GEMINI_API_KEY or ""
    preview = f"{k[:6]}...{k[-4:]}" if len(k) > 12 else ("set" if k else "")
    return {
        "configured": gemini.is_configured(),
        "model": config.GEMINI_MODEL,
        "fallback_model": config.GEMINI_FALLBACK_MODEL,
        "thinking_level": config.GEMINI_THINKING_LEVEL,
        "key_preview": preview,
    }


class AISettingsIn(BaseModel):
    api_key: str | None = None
    model: str | None = None
    fallback_model: str | None = None


@app.post("/api/settings/ai")
def save_ai_settings(body: AISettingsIn, db: Session = Depends(get_db)):
    if body.api_key is not None and body.api_key.strip():
        config.GEMINI_API_KEY = body.api_key.strip()
    if body.model is not None and body.model.strip():
        config.GEMINI_MODEL = body.model.strip()
    if body.fallback_model is not None and body.fallback_model.strip():
        config.GEMINI_FALLBACK_MODEL = config.clean_fallback(body.fallback_model)
    gemini.reset_client()
    # persist in the database too: on Vercel each instance has its own memory, the DB is shared
    if body.api_key and body.api_key.strip():
        WA.set_setting(db, "gemini_api_key", body.api_key.strip())
    WA.set_setting(db, "gemini_model", config.GEMINI_MODEL)
    WA.set_setting(db, "gemini_fallback_model", config.GEMINI_FALLBACK_MODEL)
    db.commit()
    _ai_sync["at"] = time.time()

    env_path = config.ROOT / ".env"
    lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
    kv = {}
    for line in lines:
        if "=" in line and not line.strip().startswith("#"):
            k, v = line.split("=", 1)
            kv[k.strip()] = v.strip()
    if config.GEMINI_API_KEY:
        kv["GEMINI_API_KEY"] = config.GEMINI_API_KEY
    kv["GEMINI_MODEL"] = config.GEMINI_MODEL
    kv["GEMINI_FALLBACK_MODEL"] = config.GEMINI_FALLBACK_MODEL
    try:
        env_path.write_text("\n".join(f"{k}={v}" for k, v in kv.items()) + "\n", encoding="utf-8")
    except OSError:
        pass   # read-only filesystem (Vercel): set GEMINI_API_KEY in the project's Environment Variables instead
    return get_ai_settings()


@app.get("/api/whatsapp/status")
def whatsapp_status(db: Session = Depends(get_db)):
    st = WA.get_status(db)
    db.commit()
    return st


class WhatsAppConfigIn(BaseModel):
    phone_number_id: str | None = None
    access_token: str | None = None
    app_secret: str | None = None
    template_name: str | None = None
    template_lang: str | None = None
    public_url: str | None = None
    verify_token: str | None = None


@app.post("/api/whatsapp/config")
def whatsapp_config(body: WhatsAppConfigIn, db: Session = Depends(get_db)):
    try:
        data = body.model_dump()
        data["verify_token_in"] = data.pop("verify_token")
        res = WA.save_config(db, **data)
    except ValueError as e:
        raise HTTPException(400, str(e))
    db.commit()
    return res


@app.post("/api/whatsapp/check")
def whatsapp_check(db: Session = Depends(get_db)):
    res = WA.run_check(db)
    db.commit()
    return res


@app.post("/api/whatsapp/disconnect")
def whatsapp_disconnect(db: Session = Depends(get_db)):
    for k in ("wa_access_token", "wa_check_ok"):
        WA.set_setting(db, k, "")
    db.commit()
    return WA.get_status(db)


@app.get("/api/whatsapp/conversations")
def whatsapp_conversations(db: Session = Depends(get_db)):
    return WA.conversations(db)


class ContactIn(BaseModel):
    phone: str
    name: str | None = None
    send_template: bool = True


@app.post("/api/whatsapp/contacts")
def whatsapp_add_contact(body: ContactIn, db: Session = Depends(get_db)):
    """Owner starts a chat with a customer. WhatsApp only lets a business message someone first with an
    approved template, so we send it (when connected) to open the conversation."""
    try:
        c = WA.ensure_customer(db, body.phone, body.name)
    except InvalidPhone as e:
        raise HTTPException(422, str(e))
    result = {"phone": c.phone, "name": c.name, "template": None}
    if WA.creds(db):
        WA.link_contact(db, c.phone)
        if body.send_template:
            name, _ = WA.template(db)
            m = Message(phone=c.phone, direction="out", kind="text", text=f"Welcome message sent (template “{name}”)",
                        attachment={"type": "template", "name": name})
            db.add(m)
            db.flush()
            result["template"] = "queued"
    db.commit()
    return result


class PhoneIn(BaseModel):
    phone: str


@app.post("/api/whatsapp/template")
def whatsapp_send_template(body: PhoneIn, db: Session = Depends(get_db)):
    try:
        c = WA.ensure_customer(db, body.phone)
    except InvalidPhone as e:
        raise HTTPException(422, str(e))
    if not WA.creds(db):
        raise HTTPException(409, "Connect WhatsApp first (Phone number ID and access token).")
    WA.link_contact(db, c.phone)
    name, _ = WA.template(db)
    db.add(Message(phone=c.phone, direction="out", kind="text", text=f"Welcome message sent (template “{name}”)",
                   attachment={"type": "template", "name": name}))
    db.commit()
    return {"ok": True}


class AiToggleIn(BaseModel):
    phone: str
    paused: bool


@app.post("/api/whatsapp/ai")
def whatsapp_ai_toggle(body: AiToggleIn, db: Session = Depends(get_db)):
    phone = agent.norm_phone(body.phone)
    WA.set_ai_paused(db, phone, body.paused)
    db.commit()
    return {"phone": phone, "ai_paused": body.paused}


class OwnerReplyIn(BaseModel):
    phone: str
    text: str


@app.post("/api/whatsapp/owner-reply")
def whatsapp_owner_reply(body: OwnerReplyIn, db: Session = Depends(get_db)):
    """Owner types to a customer. Saved in the chat and delivered to their WhatsApp by the outbox."""
    text = body.text.strip()
    if not text:
        raise HTTPException(400, "Type a message first")
    if len(text) > 4000:
        raise HTTPException(400, "Messages can be at most 4,000 characters")
    try:
        c = WA.ensure_customer(db, body.phone)
    except InvalidPhone as e:
        raise HTTPException(422, str(e))
    connected = bool(WA.creds(db))
    if connected:
        WA.link_contact(db, c.phone)
    agent.owner_message(db, c.phone, text)
    db.commit()
    note = None
    if not connected:
        note = "Saved in Sauda only: WhatsApp isn't connected, so it wasn't sent to the phone."
    elif not WA.window_open(db, c.phone):
        note = ("This customer hasn't messaged in the last 24 hours, so WhatsApp may block a normal message. "
                "If it shows “Not delivered”, send the welcome message first.")
    return {"ok": True, "sent_to_whatsapp": connected, "note": note}


@app.get("/api/whatsapp/webhook")
def whatsapp_webhook_verify(
    hub_mode: str | None = Query(None, alias="hub.mode"),
    hub_verify_token: str | None = Query(None, alias="hub.verify_token"),
    hub_challenge: str | None = Query(None, alias="hub.challenge"),
    db: Session = Depends(get_db),
):
    if hub_mode == "subscribe" and hub_verify_token == WA.verify_token(db) and hub_challenge:
        WA.set_setting(db, "wa_webhook_verified_at", datetime.now().isoformat(timespec="seconds"))
        db.commit()
        return PlainTextResponse(hub_challenge)
    raise HTTPException(403, "Verify token doesn't match the one shown in Sauda's WhatsApp settings")


@app.post("/api/whatsapp/webhook")
async def whatsapp_webhook_receive(request: Request, background: BackgroundTasks):
    """Meta calls this for every customer message and delivery receipt. We verify the signature (when an app
    secret is set), answer 200 at once, and process in a worker thread so the dashboard never freezes."""
    raw = await request.body()
    with SessionLocal() as db:
        now_s = datetime.now().isoformat(timespec="seconds")
        WA.set_setting(db, "wa_last_webhook_at", now_s)
        if not WA.verify_signature(db, raw, request.headers.get("x-hub-signature-256")):
            WA.set_setting(db, "wa_last_webhook_error", f"{now_s} signature mismatch")
            db.commit()
            logging.getLogger("sauda.whatsapp").warning("Webhook rejected: signature doesn't match WHATSAPP_APP_SECRET")
            raise HTTPException(401, "Bad signature: WHATSAPP_APP_SECRET doesn't match your Meta app's App Secret")
        WA.set_setting(db, "wa_last_webhook_error", "")
        db.commit()
    try:
        payload = json.loads(raw or b"{}")
    except ValueError:
        raise HTTPException(400, "Invalid JSON")
    if config.ON_VERCEL:
        # serverless: finish the work before responding (Meta retries are de-duplicated by message id)
        from starlette.concurrency import run_in_threadpool
        await run_in_threadpool(WA.process_webhook, SessionLocal, payload)
    else:
        background.add_task(WA.process_webhook, SessionLocal, payload)
    return {"ok": True}


# ------------------------------------------------------------------ frontend
if config.FRONTEND_DIST.exists() and not config.ON_VERCEL:
    app.mount("/assets", StaticFiles(directory=config.FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{path:path}")
    def spa(path: str):
        f = config.FRONTEND_DIST / path
        if path and f.is_file():
            return FileResponse(f)
        return FileResponse(config.FRONTEND_DIST / "index.html")
