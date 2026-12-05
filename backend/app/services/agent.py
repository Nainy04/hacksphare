"""The agentic workflow orchestrator.

input -> dedupe -> understand (Gemini: transcribe + detect language + extract) -> normalise units ->
customer memory -> item matching -> stock -> price -> risk -> decide (state machine) -> reply

Gemini only interprets language. Every money/stock/credit change goes through services/orders.py, and an
order becomes final only via orders.confirm() after an explicit customer "yes" or an owner approval.
"""
from __future__ import annotations

import json
import re
import time
import uuid
from datetime import datetime

from rapidfuzz import fuzz
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import config
from ..ai import fallback, gemini
from ..ai.schemas import Extraction
from ..config import UPLOAD_DIR
from ..models import Conversation, Customer, Decision, LearnedAlias, MediaFile, Message, Order, OrderLine, Product, Trace
from .media import MediaError
from . import orders as O
from .matcher import _clean, customer_history, last_order, match_item
from .pricing import base_prices, describe_diff, find_substitute, price_line
from .replies import YES_NO, rs, t
from .risk import content_hash, credit_check, find_duplicate_message, find_duplicate_order, order_signature, quantity_sanity
from .units import Quantity, fmt_qty, normalize, to_product_unit

YES = fallback.YES
NO = fallback.NO
LINE_PRIORITY = ["choose_product", "ask_quantity", "unit_conflict", "sanity", "history_confirm", "low_confidence"]


# --------------------------------------------------------------------------- tracing
class TraceRec:
    def __init__(self, phone: str, kind: str):
        self.t0 = time.perf_counter()
        self.last = self.t0
        self.phone, self.kind = phone, kind
        self.steps: list[dict] = []
        self.flags: list[dict] = []
        self.ai: dict = {"mode": "none"}
        self.extraction: dict | None = None

    def step(self, stage: str, title: str, detail=None, status: str = "ok"):
        now = time.perf_counter()
        self.steps.append({"stage": stage, "title": title, "status": status,
                           "ms": int((now - self.last) * 1000), "detail": detail})
        self.last = now

    def flag(self, code: str, severity: str, reason: str):
        self.flags.append({"code": code, "severity": severity, "reason": reason})

    def save(self, db: Session, message_id: int | None, outcome: str) -> Trace:
        tr = Trace(message_id=message_id, phone=self.phone, input_kind=self.kind, steps=self.steps,
                   extraction=self.extraction, risk_flags=self.flags, ai_mode=self.ai.get("mode", "none"),
                   model=self.ai.get("model"), prompt_tokens=self.ai.get("prompt_tokens"),
                   output_tokens=self.ai.get("output_tokens"), thought_tokens=self.ai.get("thought_tokens"),
                   total_tokens=self.ai.get("total_tokens"), model_latency_ms=self.ai.get("latency_ms"),
                   total_latency_ms=int((time.perf_counter() - self.t0) * 1000), outcome=outcome)
        db.add(tr)
        db.flush()
        return tr


# --------------------------------------------------------------------------- helpers
def norm_phone(p: str) -> str:
    from .phone import norm_phone as _n
    return _n(p)


def ai_paused(db: Session, phone: str) -> bool:
    from ..models import Setting
    row = db.get(Setting, f"ai_paused:{phone}")
    return bool(row and row.value == "1")


def catalog_lines(db: Session) -> str:
    rows = []
    for p in db.scalars(select(Product).where(Product.active.is_(True)).order_by(Product.sku)):
        price, bulk, src = base_prices(db, p)
        bulk_s = f", bulk {p.bulk_min_qty:g}+: Rs {bulk:g}" if p.bulk_min_qty and bulk else ""
        rows.append(f"{p.sku} | {p.name} | {', '.join(p.aliases or [])} | {p.unit} | Rs {price:g}/{p.unit} ({src}{bulk_s}) | stock {p.stock:g}")
    return "\n".join(rows)


def catalog_dicts(db: Session) -> list[dict]:
    return [{"sku": p.sku, "name": p.name, "aliases": [a.lower() for a in p.aliases or []]}
            for p in db.scalars(select(Product).where(Product.active.is_(True)).order_by(Product.sku))]


def pname(db: Session, sku: str) -> str:
    return db.get(Product, sku).name


def order_text(db: Session, order: Order) -> str:
    return ", ".join(f"{fmt_qty(l.qty, l.unit)} {pname(db, l.sku)}" for l in O.active_lines(order) if l.sku)


class Ctx:
    """Per-message working state."""

    def __init__(self, db: Session, conv: Conversation, cust: Customer, tr: TraceRec, msg_in: Message):
        self.db, self.conv, self.cust, self.tr, self.msg_in = db, conv, cust, tr, msg_in
        self.out: list[Message] = []
        self.lang = conv.language or "roman_urdu"
        self.media_info: dict = {}
        self.prepared = self.prepared_ai = self.locked = None
        self.text_only = False
        self.ai_error: str | None = None

    def reply(self, text: str, options: list | None = None, order_id: int | None = None, attachment: dict | None = None):
        m = Message(phone=self.conv.phone, direction="out", kind="text", text=text, options=options or [],
                    order_id=order_id, attachment=attachment)
        self.db.add(m)
        self.out.append(m)
        return m

    def decision(self, dtype: str, title: str, detail: str, severity: str = "medium", order_id: int | None = None,
                 payload: dict | None = None) -> Decision:
        d = Decision(dtype=dtype, phone=self.conv.phone, order_id=order_id, message_id=self.msg_in.id if self.msg_in else None,
                     title=title, detail=detail, severity=severity, payload=payload or {})
        self.db.add(d)
        self.db.flush()
        self.tr.step("decide", f"queued for owner: {dtype}", {"decision_id": d.id, "title": title}, "warn")
        return d


def invoice_attachment(order: Order) -> dict:
    return {"type": "invoice", "order_id": order.id, "version": order.version,
            "url": f"/api/orders/{order.id}/invoice.pdf?version={order.version}",
            "label": f"Invoice #{order.id} v{order.version}.pdf"}


# --------------------------------------------------------------------------- entry point
def store_media(db: Session, data: bytes, mime: str) -> str:
    """Save processed media in the database (served by /api/media/<name> from any instance)."""
    ext = {"image/jpeg": "jpg", "audio/wav": "wav", "audio/ogg": "ogg", "audio/mp3": "mp3", "audio/flac": "flac",
           "audio/aac": "aac", "audio/aiff": "aiff", "audio/mp4": "m4a"}.get(mime, "bin")
    name = f"{uuid.uuid4().hex}.{ext}"
    db.add(MediaFile(name=name, mime=mime, data=data, size=len(data)))
    return name


def prepare_media(kind: str, media: bytes):
    """Validate + normalise media. Returns (bytes, mime, info) or raises media.MediaError."""
    from .media import prepare_audio, prepare_image
    if kind == "image":
        im = prepare_image(media)
        return im.data, im.mime, {"width": im.width, "height": im.height, "original_bytes": im.original_bytes,
                                  "processed_bytes": len(im.data), "format": im.original_format,
                                  "resized": im.resized, "blank": im.blank}
    au = prepare_audio(media)
    return au.data, au.mime, {"format": au.fmt, "duration_s": au.duration_s, "rms": au.rms, "bytes": len(au.data)}


def handle_inbound(db: Session, phone: str, kind: str, text: str | None, media: bytes | None = None,
                   mime: str | None = None, filename: str | None = None, client_msg_id: str | None = None,
                   skip_duplicate_check: bool = False, prepared: Extraction | None = None,
                   prepared_ai: dict | None = None, locked: list | None = None,
                   media_name: str | None = None, media_info: dict | None = None, text_only: bool = False) -> dict:
    phone = norm_phone(phone)
    if client_msg_id:
        prev = db.scalar(select(Message).where(Message.client_msg_id == client_msg_id))
        if prev:   # idempotent: double-click / network retry returns the original result
            return {"idempotent_replay": True, "trace_id": prev.trace_id, "message_id": prev.id}

    tr = TraceRec(phone, kind)
    now = datetime.now()
    cust = db.scalar(select(Customer).where(Customer.phone == phone))
    if not cust:
        cust = Customer(phone=phone, ctype="new", credit_limit=0, balance=0)
        db.add(cust)
        db.flush()
    conv = db.scalar(select(Conversation).where(Conversation.phone == phone))
    if not conv:
        conv = Conversation(phone=phone, customer_id=cust.id)
        db.add(conv)
        db.flush()

    media_error = None
    media_path = media_name
    if media_name and media is None:
        mf = db.get(MediaFile, media_name)
        media, mime = (mf.data, mf.mime) if mf else (None, mime)
    elif media is not None:
        try:
            media, mime, media_info = prepare_media(kind, media)
            media_path = store_media(db, media, mime)
        except MediaError as e:
            media_error = e
    chash = content_hash(text, media)
    dup = None if skip_duplicate_check else find_duplicate_message(db, phone, chash, now)
    msg_in = Message(phone=phone, direction="in", kind=kind, text=text or "", media_path=media_path, media_mime=mime,
                     content_hash=chash, client_msg_id=client_msg_id)
    db.add(msg_in)
    db.flush()
    tr.step("input", f"{kind} message from {phone}",
            {"customer": cust.name or "new number", "type": cust.ctype, "bytes": len(media) if media else None,
             "text": text, "media": media_info})
    ctx = Ctx(db, conv, cust, tr, msg_in)
    ctx.media_info = media_info or {}
    ctx.prepared, ctx.prepared_ai, ctx.locked = prepared, prepared_ai, locked
    ctx.text_only = text_only
    if media_error is not None:
        tr.step("input", f"{kind} rejected: {media_error.code}", {"reason": media_error.message}, "error")
        ctx.reply(media_error.message)
        trace = tr.save(db, msg_in.id, f"{kind} rejected ({media_error.code})")
        msg_in.trace_id = trace.id
        for m in ctx.out:
            m.trace_id = trace.id
        db.commit()
        return {"trace_id": trace.id, "message_id": msg_in.id, "outcome": f"{kind} rejected ({media_error.code})",
                "error": media_error.message, "replies": [{"id": m.id, "text": m.text, "options": m.options,
                                                            "attachment": m.attachment} for m in ctx.out]}
    if ai_paused(db, phone):
        # owner has taken over this chat: keep the message, don't let the AI answer
        tr.step("decide", "AI replies paused for this chat - owner is handling it", {"phone": phone}, "warn")
        trace = tr.save(db, msg_in.id, "AI paused (owner handling chat)")
        msg_in.trace_id = trace.id
        conv.updated_at = datetime.now()
        db.commit()
        return {"trace_id": trace.id, "message_id": msg_in.id, "outcome": "AI paused (owner handling chat)", "replies": []}

    outcome = run(ctx, kind, text, media, mime, dup)
    trace = tr.save(db, msg_in.id, outcome)
    msg_in.trace_id = trace.id
    for m in ctx.out:
        m.trace_id = trace.id
    conv.updated_at = datetime.now()
    db.commit()
    return {"trace_id": trace.id, "message_id": msg_in.id, "outcome": outcome,
            "replies": [{"id": m.id, "text": m.text, "options": m.options, "attachment": m.attachment} for m in ctx.out]}


def run(ctx: Ctx, kind: str, text: str | None, media: bytes | None, mime: str | None, dup: Message | None) -> str:
    db, conv, cust, tr = ctx.db, ctx.conv, ctx.cust, ctx.tr

    # 1. duplicate guard (before any model call)
    if dup and (dup.attachment or {}).get("created_order"):
        oid = dup.attachment["created_order"]
        ago = int((datetime.now() - dup.created_at).total_seconds())
        tr.flag("duplicate_message", "medium", f"identical message {ago}s after the first (order #{oid})")
        tr.step("dedupe", "duplicate within 2 min - ignored", {"first_message_id": dup.id, "order_id": oid, "seconds": ago}, "warn")
        ctx.decision("duplicate", f"Duplicate order message from {cust.name or conv.phone}",
                     f"Same message sent again after {ago}s. Original is order #{oid}. Ignored automatically.",
                     "low", oid, {"message_id": ctx.msg_in.id, "first_message_id": dup.id})
        ctx.reply(t("duplicate", ctx.lang, ago=ago, id=oid))
        return "duplicate ignored"
    tr.step("dedupe", "no duplicate in last 2 min", {"window_s": config.DUPLICATE_WINDOW_S})

    pq = conv.pending_question
    # 2. short answers to the pending question are resolved in code - no model call needed
    if pq and kind == "text" and text and len(text.split()) <= 6:
        val = interpret_answer(pq, text)
        if val is not None:
            tr.step("understand", "answer resolved in code (no model call)", {"question": pq["type"], "answer": val})
            return resolve_answer(ctx, pq, val)

    # 3. blank photos are rejected in code (no model call)
    if kind == "image" and ctx.media_info.get("blank") and ctx.prepared is None:
        tr.flag("irrelevant_image", "low", "blank / plain image")
        tr.step("understand", "blank image detected in code - no model call", ctx.media_info, "warn")
        ctx.reply(t("irrelevant_image", ctx.lang))
        return "irrelevant image (blank)"

    # 4. understand: Gemini (or the customer-reviewed result from /api/inputs/confirm)
    if ctx.prepared is not None:
        ex = ctx.prepared
        tr.ai = ctx.prepared_ai or {"mode": "none"}
        tr.step("understand", "customer reviewed the recognised items before sending (no new model call)",
                {"items": [i.model_dump() for i in ex.items], "transcript": ex.transcript})
        tr.extraction = ex.model_dump()
    elif ctx.text_only:
        ex = understand(ctx, "text", text, None, None)     # customer corrected the transcript: read the text
    else:
        ex = understand(ctx, kind, text, media, mime)
    if ex is None:
        ctx.reply(t("ai_down_media", ctx.lang))
        return "media not processed (AI unavailable)"
    ctx.msg_in.transcript = ex.transcript_roman or ex.transcript
    ctx.lang = conv.language = "english" if ex.language == "english" else "roman_urdu"

    if kind == "image" and (not ex.input_relevant or ex.image_kind in ("unrelated", "blank")):
        tr.flag("irrelevant_image", "low", f"image kind: {ex.image_kind or 'not grocery-related'}")
        tr.step("risk", "image is not a grocery list or grocery items - no order created",
                {"image_kind": ex.image_kind, "transcript": ex.transcript[:200]}, "warn")
        ctx.reply(t("irrelevant_image", ctx.lang))
        return "irrelevant image"
    if kind == "image" and not ex.items and ex.intent in ("other", "new_order"):
        tr.step("risk", "grocery image but no readable items", {"unclear": ex.unclear_items}, "warn")
        ctx.reply(t("image_unreadable", ctx.lang))
        return "image unreadable"
    if kind == "audio" and not (ex.transcript or "").strip():
        tr.step("risk", "no intelligible speech in the voice note", {}, "warn")
        ctx.reply(t("audio_empty", ctx.lang))
        return "voice note empty"

    intent = ex.intent
    if pq and intent in ("confirm", "reject", "answer_clarification"):
        val = answer_from_ai(pq, ex)
        if val is not None:
            return resolve_answer(ctx, pq, val)
    if intent == "complaint":
        return route_owner(ctx, "complaint", ex)
    if intent == "price_dispute":
        return route_owner(ctx, "price_dispute", ex)
    if intent == "price_inquiry":
        return price_inquiry_flow(ctx, ex)
    if intent in ("general_question",) or (intent == "other" and not ex.items):
        return route_owner(ctx, "out_of_scope", ex)
    if intent == "greeting" and not ex.items:
        ctx.reply(t("greeting", ctx.lang))
        return "greeting"
    if intent == "credit_request" and not ex.items:
        return credit_request(ctx, ex)
    if intent == "cancel_order":
        return cancel_flow(ctx)
    if intent == "modify_order" and ex.modifications:
        return modify_flow(ctx, ex)
    if intent == "repeat_last_order":
        return repeat_flow(ctx, ex)
    if ex.items:
        return new_order_flow(ctx, ex, ctx.locked)
    if intent in ("confirm", "reject"):
        ctx.reply(t("nothing_pending", ctx.lang))
        return "no pending question"
    ctx.reply(t("not_understood", ctx.lang))
    return "not understood"


def understand(ctx: Ctx, kind: str, text: str | None, media: bytes | None, mime: str | None) -> Extraction | None:
    db, tr = ctx.db, ctx.tr
    context = build_context(ctx)
    from . import speech
    from .roman_urdu import has_urdu, to_roman
    use_local = kind == "audio" and media is not None and speech.available() and (
        config.STT_ENGINE == "whisper" or not gemini.is_configured() or gemini.status()["cooldown_s"] > 0)
    if use_local:
        try:
            lt = speech.transcribe(media)
            roman = to_roman(lt.text) if has_urdu(lt.text) else lt.text
            tr.step("understand", f"speech-to-text on this server ({lt.model}, {lt.language})",
                    {"transcript": lt.text, "roman": roman, "ms": lt.ms}, "ok" if lt.text else "warn")
            if not lt.text:
                return Extraction(transcript="", language="mixed", intent="other")
            ex = _extract_text(ctx, roman, context)
            ex.transcript, ex.transcript_roman = lt.text, roman
            return ex
        except Exception as e:
            tr.step("understand", "local speech-to-text failed", {"error": str(e)[:300]}, "warn")
    try:
        res = gemini.extract(text=text, kind=kind, media=media, mime=mime, catalog_lines=catalog_lines(db), context=context)
        tr.ai = {"mode": "gemini", "model": res.model, "prompt_tokens": res.prompt_tokens, "output_tokens": res.output_tokens,
                 "thought_tokens": res.thought_tokens, "total_tokens": res.total_tokens, "latency_ms": res.latency_ms}
        ex = res.extraction
        tr.step("understand", f"Gemini ({res.model}) transcribed + extracted",
                {"attempts": res.attempts, "language": ex.language, "intent": ex.intent,
                 "transcript": ex.transcript, "tokens": res.total_tokens})
    except gemini.AIUnavailable as e:
        if kind != "text" or not text:
            reason = "GEMINI_API_KEY is not set on this server" if not gemini.is_configured() else str(e)[:400]
            tr.step("understand", "Gemini unavailable - cannot read voice/image", {"error": reason}, "error")
            tr.ai = {"mode": "none"}
            ctx.ai_error = reason
            return None
        ex = fallback.parse(text, catalog_dicts(db), ctx.conv.pending_question)
        tr.ai = {"mode": "fallback_rules", "model": None}
        tr.step("understand", "FALLBACK rule parser (Gemini unavailable - no tokens used)",
                {"error": str(e)[:400], "language": ex.language, "intent": ex.intent}, "warn")
    if not ex.transcript_roman and has_urdu(ex.transcript):
        ex.transcript_roman = to_roman(ex.transcript)
    tr.extraction = ex.model_dump()
    return ex


def _extract_text(ctx: Ctx, text: str, context: str) -> Extraction:
    """Text extraction used after local speech-to-text: Gemini text call if available, else the rule parser."""
    try:
        res = gemini.extract(text=text, kind="text", media=None, mime=None, catalog_lines=catalog_lines(ctx.db), context=context)
        ctx.tr.ai = {"mode": "gemini", "model": res.model, "prompt_tokens": res.prompt_tokens, "output_tokens": res.output_tokens,
                     "thought_tokens": res.thought_tokens, "total_tokens": res.total_tokens, "latency_ms": res.latency_ms}
        return res.extraction
    except gemini.AIUnavailable:
        ctx.tr.ai = {"mode": "fallback_rules", "model": None}
        return fallback.parse(text, catalog_dicts(ctx.db), ctx.conv.pending_question)


def build_context(ctx: Ctx) -> str:
    """Only structured state goes to the model - never raw old chat - so stale messages can't corrupt a new order."""
    db, conv, cust = ctx.db, ctx.conv, ctx.cust
    parts = [f"customer: {cust.name or 'unknown (new number)'}; type: {cust.ctype}"]
    if conv.pending_question:
        parts.append(f"pending question to customer: {conv.pending_question['text']}")
    active = db.get(Order, conv.active_order_id) if conv.active_order_id else None
    if active and active.status in O.LIVE:
        parts.append(f"customer's current order #{active.id} ({active.status}): {order_text(db, active)}")
    draft = db.get(Order, conv.draft_order_id) if conv.draft_order_id else None
    if draft and draft.status in O.PRE_CONFIRM:
        parts.append(f"order being prepared #{draft.id}: {order_text(db, draft)}")
    lo = last_order(db, cust)
    if lo:
        parts.append(f"last completed order: {order_text(db, lo)}")
    return "\n".join(parts)


# --------------------------------------------------------------------------- answers
def interpret_answer(pq: dict, text: str):
    t_ = text.strip().lower()
    words = set(re.findall(r"[\w؀-ۿ']+", t_))
    opts = pq.get("options", [])
    for o in opts:
        if t_ == o["label"].lower() or t_ == str(o["value"]).lower():
            return o["value"]
    choice_types = {"choose_product", "unit_conflict"}
    m = re.fullmatch(r"(\d+)\s*[).]?", t_)
    if m and pq["type"] in choice_types and 1 <= int(m.group(1)) <= len(opts):
        return opts[int(m.group(1)) - 1]["value"]
    if pq["type"] in choice_types:
        best, bs = None, 0
        for o in opts:
            s = fuzz.partial_ratio(t_, o["label"].lower())
            if s > bs:
                best, bs = o, s
        if best and bs >= 80:
            return best["value"]
    if pq["type"] in ("sanity", "ask_quantity"):
        n = re.search(r"\d+(\.\d+)?", t_)
        if n and not (words & NO):
            return {"qty": float(n.group())}
    if words & NO:
        return "no"
    if words & YES:
        return "yes"
    return None


def answer_from_ai(pq: dict, ex: Extraction):
    if ex.intent == "confirm":
        return "yes"
    if ex.intent == "reject":
        return "no"
    ca = ex.clarification_answer
    if not ca:
        return None
    if ca.kind in ("yes", "no"):
        return ca.kind
    if ca.kind == "quantity" and ca.quantity:
        return {"qty": ca.quantity}
    if ca.kind == "choice" and ca.choice_text:
        return interpret_answer(pq, ca.choice_text)
    return None


def resolve_answer(ctx: Ctx, pq: dict, val) -> str:
    db = ctx.db
    order = db.get(Order, pq["order_id"])
    ctx.conv.pending_question = None
    if not order or order.status not in O.PRE_CONFIRM:
        ctx.reply(t("nothing_pending", ctx.lang))
        return "stale question"
    line = db.get(OrderLine, pq["line_id"]) if pq.get("line_id") else None
    typ = pq["type"]
    yes = val == "yes"
    ctx.tr.step("decide", f"answer to {typ}: {val}", {"order_id": order.id, "line_id": pq.get("line_id")})

    if typ == "confirm_order":
        if yes:
            return finalize_confirm(ctx, order, by="customer")
        ctx.reply(t("change_what", ctx.lang))
        return "customer wants changes"
    if typ == "repeat_confirm":
        if yes:
            order.meta = {**order.meta, "pending": [p for p in order.meta.get("pending", []) if p != "repeat_confirm"]}
        else:
            O.set_status(db, order, "cancelled")
            ctx.conv.draft_order_id = None
            ctx.reply(t("greeting", ctx.lang))
            return "repeat declined"
    elif line is not None:
        pend = [p for p in line.pending if p != typ]
        if typ == "choose_product" and isinstance(val, str) and val.startswith("opt:"):
            c = line.meta["candidates"][int(val[4:])]
            line.sku = c["sku"]
            line.match_reason = "customer chose"
            line.pending = pend
            finalize_line_qty(ctx, line)
        elif typ == "unit_conflict" and isinstance(val, str) and val.startswith("opt:"):
            line.qty = line.meta["unit_options"][int(val[4:])]["qty"]
            line.pending = pend
            add_sanity(ctx, line)
        elif typ in ("sanity", "ask_quantity"):
            if isinstance(val, dict):
                line.qty = val["qty"]
            elif yes and typ == "sanity":
                line.qty = line.meta["sanity"]["suggestion"]
            elif typ == "sanity":
                order.risk_flags = order.risk_flags + [{"code": "quantity_confirmed_by_customer", "line_id": line.id}]
            line.pending = pend
        elif typ in ("history_confirm", "low_confidence"):
            if not yes:
                line.active = False
            line.pending = pend
        elif typ == "substitute":
            if yes:
                line.substituted_from = line.sku
                line.sku = pq["meta"]["sub_sku"]
                line.match_reason = f"substitute for {pname(db, line.substituted_from)} (customer agreed)"
            else:
                line.active = False
            line.meta = {**line.meta, "stock_ok": True}
        elif typ == "partial_stock":
            if yes:
                line.qty = pq["meta"]["available"]
            else:
                line.active = False
        line.meta = dict(line.meta)
    return advance(ctx, order)


# --------------------------------------------------------------------------- building orders
def new_draft(ctx: Ctx, ex: Extraction | None) -> Order:
    db = ctx.db
    draft = db.get(Order, ctx.conv.draft_order_id) if ctx.conv.draft_order_id else None
    if draft and draft.status in O.PRE_CONFIRM and draft.status != "pending_owner_approval":
        return draft   # customer is adding to the order being prepared
    order = Order(customer_id=ctx.cust.id, status="pending_clarification", meta={"pending": []},
                  payment_mode="credit" if ex and ex.payment_mode == "credit" else "cash",
                  delivery_date=O.parse_delivery(ex.delivery) if ex and ex.delivery else None)
    db.add(order)
    db.flush()
    ctx.conv.draft_order_id = order.id
    ctx.msg_in.attachment = {"created_order": order.id}
    ctx.msg_in.order_id = order.id
    return order


def new_order_flow(ctx: Ctx, ex: Extraction, locked: list | None = None) -> str:
    db, tr = ctx.db, ctx.tr
    order = new_draft(ctx, ex)
    if ex.payment_mode == "credit":
        order.payment_mode = "credit"
    lo = last_order(db, ctx.cust)
    unknown = []
    for idx, it in enumerate(ex.items):
        q = normalize(it.quantity_text, it.quantity, it.unit)
        tr.step("normalize", f"'{it.raw_text}' -> {q.qty if q.qty is not None else '?'} {q.unit or ''}".strip(),
                {"quantity_text": it.quantity_text, "model_qty": it.quantity, "model_unit": it.unit, "steps": q.steps})
        line = OrderLine(order_id=order.id, raw_text=it.raw_text, item_phrase=it.item, confidence=it.confidence,
                         pending=[], meta={"q": {"qty": q.qty, "unit": q.unit}, "brand": it.brand})
        order.lines.append(line)
        lock = locked[idx] if locked and idx < len(locked) else None
        if lock and db.get(Product, lock):
            line.sku = lock
            line.match_reason = "chosen by the customer in the review screen"
            tr.step("match", f"'{it.item}' -> {lock} (customer confirmed)", {"sku": lock})
        # customer memory: "wohi doodh jo pichli baar liya tha"
        if not line.sku and it.refers_to_history and lo:
            prev = history_line(db, lo, it.item, it.brand)
            if prev:
                line.sku = prev.sku
                line.match_reason = f"from your last order #{lo.id}"
                if q.qty is None:
                    line.meta["q"] = {"qty": prev.qty, "unit": prev.unit}
                line.meta["history"] = {"order_id": lo.id, "qty": prev.qty, "unit": prev.unit}
                line.pending.append("history_confirm")
                tr.step("memory", f"'{it.item}' resolved from last order -> {prev.sku}",
                        {"last_order": lo.id, "qty": prev.qty})
        if not line.sku:
            m = match_item(db, it.item, it.brand, ctx.cust, it.catalog_sku)
            tr.step("match", f"'{it.item}' -> {m.sku or ('ASK' if m.ambiguous else 'no match')}",
                    {"reason": m.reason, "candidates": m.candidates[:4]}, "warn" if m.ambiguous or not m.sku else "ok")
            if m.ambiguous:
                line.meta["candidates"] = [{"sku": c["sku"], "name": c["name"], "price": c["price"], "unit": c["unit"]}
                                           for c in m.candidates]
                line.pending.append("choose_product")
            elif m.sku:
                line.sku = m.sku
                line.match_reason = m.reason
            else:
                line.active = False
                unknown.append(it.item)
                continue
        if it.confidence < config.LOW_CONFIDENCE:
            line.pending.append("low_confidence")
            tr.flag("low_confidence", "low", f"'{it.raw_text}' confidence {it.confidence:.2f}")
        if line.sku:
            finalize_line_qty(ctx, line)
        line.meta = dict(line.meta)
    db.flush()
    if unknown:
        order.meta = {**order.meta, "unavailable": unknown}
    if ex.unclear_items:
        order.meta = {**order.meta, "unreadable": ex.unclear_items[:5]}
    return advance(ctx, order)


def history_line(db: Session, lo: Order, phrase: str, brand: str | None) -> OrderLine | None:
    best, bs = None, 0
    for l in O.active_lines(lo):
        p = db.get(Product, l.sku)
        names = [p.name.lower()] + [a.lower() for a in p.aliases or []]
        s = max(fuzz.token_set_ratio(_clean(f"{brand or ''} {phrase}") or phrase, n) for n in names)
        if s > bs:
            best, bs = l, s
    return best if bs >= 70 else None


def finalize_line_qty(ctx: Ctx, line: OrderLine) -> None:
    """Once the product is known: convert units deterministically, then run sanity rules."""
    p = ctx.db.get(Product, line.sku)
    qd = line.meta.get("q", {})
    conv = to_product_unit(Quantity(qd.get("qty"), qd.get("unit")), p)
    line.unit = p.unit
    if conv.conflict == "missing_quantity":
        line.pending.append("ask_quantity")
        line.qty = 0
        return
    line.qty = conv.qty or 0
    if conv.conflict:
        opts = []
        for o in conv.options:
            pr = price_line(ctx.db, p, o["qty"])
            opts.append({**o, "label": f"{o['label']} ({rs(pr['line_total'])})"})
        if conv.conflict == "unit_mismatch":
            opts.append({"label": "Cancel this item", "qty": 0})
        line.meta["unit_options"] = opts
        line.pending.append("unit_conflict")
        ctx.tr.flag("unit_conflict", "medium", f"{line.raw_text}: {conv.note}")
        ctx.tr.step("risk", f"unit conflict on '{line.raw_text}'", {"note": conv.note, "options": opts}, "warn")
        return
    if conv.note:
        ctx.tr.step("normalize", conv.note, {"sku": p.sku})
    add_sanity(ctx, line)


def add_sanity(ctx: Ctx, line: OrderLine) -> None:
    if not line.sku or line.qty <= 0:
        if line.qty <= 0 and line.sku and "unit_conflict" not in line.pending:
            line.active = False
        return
    p = ctx.db.get(Product, line.sku)
    hist_max = None
    s = quantity_sanity(ctx.cust, line.qty, p.unit, hist_max)
    if s:
        line.meta["sanity"] = s
        line.meta = dict(line.meta)
        line.pending.append("sanity")
        ctx.tr.flag("quantity_sanity", "high", s["reason"])
        ctx.tr.step("risk", f"quantity sanity: {line.qty:g} {p.unit} {p.name}", s, "warn")


def advance(ctx: Ctx, order: Order) -> str:
    """Ask the next single question, or move to confirmation / owner approval."""
    db = ctx.db
    db.flush()
    q = next_question(ctx, order)
    if q:
        if order.status != "pending_clarification":
            O.transition(order, "pending_clarification")
        ctx.conv.pending_question = q
        ctx.reply(q["text"], q["options"], order.id)
        ctx.tr.step("reply", f"asked: {q['type']}", {"question": q["text"]})
        return f"asked {q['type']}"

    O.recompute(db, order)
    lines = O.active_lines(order)
    priced = [l for l in lines if l.sku]
    ctx.tr.step("price", f"order #{order.id} total {rs(order.total)}",
                {"lines": [{"sku": l.sku, "qty": l.qty, "unit_price": l.unit_price, "total": l.line_total,
                            "bulk": l.bulk_applied, "explain": l.meta.get("price_explain")} for l in priced],
                 "discount": order.discount})
    if not priced:
        O.set_status(db, order, "cancelled")
        ctx.conv.draft_order_id = None
        un = order.meta.get("unavailable")
        ctx.reply((t("unavailable", ctx.lang, items=", ".join(un)) + " " if un else "") + t("not_understood", ctx.lang))
        return "empty order"

    dup = find_duplicate_order(db, ctx.cust, order_signature(order.lines), order.id, datetime.now())
    if dup:
        ago = int((datetime.now() - dup.created_at).total_seconds())
        O.set_status(db, order, "cancelled")
        ctx.conv.draft_order_id = dup.id if dup.status in O.PRE_CONFIRM else None
        ctx.tr.flag("duplicate_order", "medium", f"same items as order #{dup.id} {ago}s ago")
        ctx.decision("duplicate", f"Duplicate order from {ctx.cust.name or ctx.conv.phone}",
                     f"Same items and quantities as order #{dup.id}, {ago}s apart. Second one cancelled.", "low", dup.id,
                     {"message_id": ctx.msg_in.id, "cancelled_order": order.id})
        ctx.reply(t("duplicate", ctx.lang, ago=ago, id=dup.id))
        return "duplicate order"

    rc = credit_check(ctx.cust, order.total, order.payment_mode)
    if rc:
        O.transition(order, "pending_owner_approval")
        order.risk_flags = order.risk_flags + [rc]
        ctx.tr.flag(rc["code"], rc["severity"], rc["reason"])
        ctx.tr.step("risk", rc["reason"], rc, "warn")
        ctx.decision("credit_approval", f"Credit approval: {ctx.cust.name or ctx.conv.phone} - {rs(order.total)}",
                     rc["reason"], rc["severity"], order.id, {"amount": order.total})
        ctx.reply(t("owner_approval", ctx.lang, reason_short=f"Credit order {rs(order.total)}"), order_id=order.id)
        ctx.conv.pending_question = None
        return "pending owner approval (credit)"

    ctx.tr.step("risk", "no blocking risks", {"credit": order.payment_mode})
    if order.status != "pending_confirmation":
        O.transition(order, "pending_confirmation")
    text = confirm_text(ctx, order)
    ctx.conv.pending_question = {"type": "confirm_order", "order_id": order.id, "line_id": None, "text": text,
                                 "options": [{"label": "Confirm", "value": "yes"}, {"label": "Change", "value": "no"}]}
    ctx.reply(text, ctx.conv.pending_question["options"], order.id)
    ctx.tr.step("reply", "asked for confirmation", {"total": order.total})
    return "awaiting customer confirmation"


def confirm_text(ctx: Ctx, order: Order) -> str:
    db = ctx.db
    rows = []
    for l in O.active_lines(order):
        if not l.sku:
            continue
        extra = " (bulk rate)" if l.bulk_applied else ""
        rows.append(f"- {fmt_qty(l.qty, l.unit)} {pname(db, l.sku)}: {rs(l.line_total)}{extra}")
    un = order.meta.get("unavailable")
    if un:
        rows.append(t("unavailable", ctx.lang, items=", ".join(un)))
    unread = order.meta.get("unreadable")
    if unread:
        rows.append(t("unreadable", ctx.lang, items=", ".join(unread)))
    disc = f" (saved {rs(order.discount)})" if order.discount > 0 else ""
    pay = "Credit (khata)" if order.payment_mode == "credit" else "Cash on delivery"
    return t("confirm_order", ctx.lang, lines="\n".join(rows), total=rs(order.total), disc=disc, pay=pay)


def next_question(ctx: Ctx, order: Order) -> dict | None:
    db, lang = ctx.db, ctx.lang
    if "repeat_confirm" in order.meta.get("pending", []):
        return {"type": "repeat_confirm", "order_id": order.id, "line_id": None, "options": YES_NO,
                "text": t("repeat_confirm", lang, items=order_text(db, order))}
    for line in O.active_lines(order):
        base = {"order_id": order.id, "line_id": line.id}
        p = db.get(Product, line.sku) if line.sku else None
        for code in LINE_PRIORITY:
            if code not in line.pending:
                continue
            if code == "choose_product":
                cands = line.meta["candidates"]
                opts = [{"label": f"{c['name']} ({rs(c['price'])}/{c['unit']})", "value": f"opt:{i}"} for i, c in enumerate(cands)]
                listing = " ".join(f"{i + 1}) {o['label']}" for i, o in enumerate(opts))
                return {**base, "type": code, "options": opts, "text": t("choose_product", lang, phrase=line.item_phrase, opts=listing)}
            if code == "ask_quantity":
                return {**base, "type": code, "options": [], "text": t("ask_quantity", lang, item=p.name)}
            if code == "unit_conflict":
                uo = line.meta["unit_options"]
                opts = [{"label": o["label"], "value": f"opt:{i}"} for i, o in enumerate(uo)]
                return {**base, "type": code, "options": opts,
                        "text": t("unit_conflict", lang, item=p.name, a=uo[0]["label"], b=uo[1]["label"] if len(uo) > 1 else "")}
            if code == "sanity":
                s = line.meta["sanity"]
                return {**base, "type": code, "meta": s,
                        "options": [{"label": f"Yes, {s['suggestion']:g} {p.unit}", "value": "yes"},
                                    {"label": f"No, {line.qty:g} {p.unit} is right", "value": "no"}],
                        "text": t("sanity", lang, qty=f"{line.qty:g}", unit=p.unit, item=p.name, sug=f"{s['suggestion']:g}")}
            if code == "history_confirm":
                if p.stock + 1e-9 < line.qty:   # merge with the substitute question: one question, not two
                    line.pending = [x for x in line.pending if x != "history_confirm"]
                    line.meta = {**line.meta, "history_note": True}
                    break
                return {**base, "type": code, "options": YES_NO,
                        "text": t("history_confirm", lang, qty=fmt_qty(line.qty, line.unit), item=p.name)}
            if code == "low_confidence":
                return {**base, "type": code, "options": YES_NO,
                        "text": t("low_confidence", lang, qty=fmt_qty(line.qty, line.unit), item=p.name)}
        if any(c in line.pending for c in LINE_PRIORITY if c != "history_confirm"):
            continue
        if p and not line.meta.get("stock_ok"):
            if p.stock + 1e-9 >= line.qty:
                line.meta = {**line.meta, "stock_ok": True}
                ctx.tr.step("stock", f"{p.sku} in stock ({fmt_qty(p.stock, p.unit)})", {"need": line.qty})
                continue
            prefix = ""
            if line.meta.get("history_note"):
                prefix = t("history_prefix", lang, qty=fmt_qty(line.qty, line.unit), item=p.name)
            if p.stock <= 0:
                sub = find_substitute(db, p, line.qty)
                ctx.tr.step("stock", f"{p.sku} out of stock", {"substitute": sub}, "warn")
                if sub:
                    return {**base, "type": "substitute", "options": YES_NO, "meta": {"sub_sku": sub["sku"], **sub},
                            "text": t("substitute", lang, prefix=prefix, item=p.name, sub=sub["name"],
                                      diff=describe_diff(sub["diff_unit"], lang), price=rs(sub["unit_price"]), unit=p.unit)}
                line.active = False
                order.meta = {**order.meta, "unavailable": order.meta.get("unavailable", []) + [p.name]}
                continue
            ctx.tr.step("stock", f"{p.sku} partial stock", {"have": p.stock, "need": line.qty}, "warn")
            return {**base, "type": "partial_stock", "options": YES_NO, "meta": {"available": p.stock},
                    "text": t("partial_stock", lang, avail=fmt_qty(p.stock, p.unit), item=p.name)}
    return None


def finalize_confirm(ctx: Ctx, order: Order, by: str) -> str:
    db = ctx.db
    try:
        rev = O.confirm(db, order, by)
    except O.OrderError as e:
        for l in O.active_lines(order):
            l.meta = {**l.meta, "stock_ok": False}
        ctx.tr.step("stock", "stock changed before confirmation", {"error": str(e)}, "warn")
        return advance(ctx, order)
    ctx.conv.draft_order_id = None
    ctx.conv.active_order_id = order.id
    ctx.conv.pending_question = None
    ctx.tr.step("decide", f"order #{order.id} CONFIRMED by {by}", {"version": rev.version, "total": order.total})
    from .outputs import whatsapp_text
    ctx.reply(whatsapp_text(db, order), order_id=order.id, attachment=invoice_attachment(order))
    ctx.tr.step("reply", "sent WhatsApp confirmation + invoice v1", {"order_id": order.id})
    return f"order #{order.id} confirmed"


# --------------------------------------------------------------------------- other flows
def repeat_flow(ctx: Ctx, ex: Extraction) -> str:
    db = ctx.db
    lo = last_order(db, ctx.cust)
    if not lo:
        ctx.reply(t("no_history", ctx.lang))
        return "no history"
    order = new_draft(ctx, ex)
    for l in O.active_lines(lo):
        order.lines.append(OrderLine(sku=l.sku, raw_text="same as last time", item_phrase=pname(db, l.sku), qty=l.qty,
                                     unit=l.unit, confidence=1.0, match_reason=f"repeat of order #{lo.id}", pending=[],
                                     meta={"q": {"qty": l.qty, "unit": l.unit}}))
    order.meta = {**order.meta, "pending": ["repeat_confirm"], "repeat_of": lo.id}
    ctx.tr.step("memory", f"repeat of last order #{lo.id}", {"items": order_text(db, lo)})
    return advance(ctx, order)


def price_inquiry_flow(ctx: Ctx, ex: Extraction) -> str:
    db = ctx.db
    products: list[Product] = []
    seen: set[str] = set()
    for it in ex.items:
        m = match_item(db, it.item, it.brand, ctx.cust, it.catalog_sku)
        if m.sku and m.sku not in seen:
            p = db.get(Product, m.sku)
            if p:
                products.append(p)
                seen.add(p.sku)
        elif m.ambiguous:
            for c in m.candidates[:4]:
                if c["sku"] not in seen:
                    p = db.get(Product, c["sku"])
                    if p:
                        products.append(p)
                        seen.add(p.sku)
    if not products:
        products = list(db.scalars(select(Product).where(Product.active.is_(True)).order_by(Product.sku).limit(12)))
    lines = []
    for p in products:
        price, bulk, src = base_prices(db, p)
        tag = f" ({src})" if src == "daily price" else ""
        bulk_s = f" | {p.bulk_min_qty:g}+: {rs(bulk)}" if p.bulk_min_qty and bulk else ""
        stock_s = " [out of stock]" if p.stock <= 0 else ""
        lines.append(f"- {p.name}: *{rs(price)}/{p.unit}*{tag}{bulk_s}{stock_s}")
    ctx.tr.step("price", f"answered rate inquiry for {len(lines)} item(s)", {"skus": [p.sku for p in products]})
    ctx.reply(t("price_inquiry", ctx.lang, lines="\n".join(lines)))
    return "answered price inquiry"


def route_owner(ctx: Ctx, dtype: str, ex: Extraction) -> str:
    who = ctx.cust.name or ctx.conv.phone
    titles = {"complaint": f"Complaint from {who}", "price_dispute": f"Price dispute from {who}",
              "out_of_scope": f"Question from {who}"}
    sev = {"complaint": "high", "price_dispute": "high", "out_of_scope": "low"}[dtype]
    ctx.tr.flag(dtype, sev, ex.summary or ex.transcript)
    ctx.decision(dtype, titles[dtype], ex.transcript, sev, ctx.conv.active_order_id,
                 {"summary": ex.summary, "language": ex.language})
    ctx.reply(t(dtype, ctx.lang))
    return f"routed to owner: {dtype}"


def credit_request(ctx: Ctx, ex: Extraction) -> str:
    amount = ex.requested_credit_amount or 0
    rc = credit_check(ctx.cust, amount, "credit")
    if rc:
        ctx.tr.flag(rc["code"], rc["severity"], rc["reason"])
        ctx.tr.step("risk", rc["reason"], rc, "warn")
        ctx.decision("credit_approval", f"Credit request: {ctx.cust.name or ctx.conv.phone} - {rs(amount)}",
                     rc["reason"] + f'. Message: "{ex.transcript}"', rc["severity"], None, {"amount": amount})
        ctx.reply(t("owner_approval", ctx.lang, reason_short=f"Credit {rs(amount)}") + t("credit_wait_list", ctx.lang))
        return "credit request queued"
    left = ctx.cust.credit_limit - ctx.cust.balance
    ctx.reply(t("credit_ok", ctx.lang, left=rs(left)))
    return "credit within limit"


def cancel_flow(ctx: Ctx) -> str:
    db = ctx.db
    for oid in (ctx.conv.draft_order_id, ctx.conv.active_order_id):
        o = db.get(Order, oid) if oid else None
        if o and o.status in O.PRE_CONFIRM | {"confirmed"}:
            O.set_status(db, o, "cancelled")
            ctx.conv.pending_question = None
            ctx.reply(t("cancelled", ctx.lang, id=o.id))
            return f"order #{o.id} cancelled"
        if o and o.status == "packed":
            ctx.decision("packed_edit", f"Cancel request on packed order #{o.id}", "Customer wants to cancel a packed order",
                         "high", o.id, {"modifications": [{"action": "cancel"}]})
            ctx.reply(t("packed_edit", ctx.lang, id=o.id))
            return "cancel on packed -> owner"
    ctx.reply(t("no_order", ctx.lang))
    return "nothing to cancel"


def find_line(db: Session, order: Order, phrase: str | None) -> OrderLine | None:
    if not phrase:
        return None
    best, bs = None, 0
    for l in O.active_lines(order):
        p = db.get(Product, l.sku) if l.sku else None
        names = [l.item_phrase.lower()] + ([p.name.lower()] + [a.lower() for a in p.aliases or []] if p else [])
        s = max(fuzz.token_set_ratio(phrase.lower(), n) for n in names)
        if s > bs:
            best, bs = l, s
    return best if bs >= 70 else None


def modify_flow(ctx: Ctx, ex: Extraction) -> str:
    db, tr = ctx.db, ctx.tr
    draft = db.get(Order, ctx.conv.draft_order_id) if ctx.conv.draft_order_id else None
    target = draft if draft and draft.status in O.PRE_CONFIRM else None
    if not target and ctx.conv.active_order_id:
        target = db.get(Order, ctx.conv.active_order_id)
    if not target or target.status in ("cancelled", "delivered"):
        ctx.reply(t("no_order", ctx.lang))
        return "no order to modify"
    mods = [m.model_dump() for m in ex.modifications]
    tr.step("memory", f"edit request on order #{target.id} ({target.status})", {"modifications": mods})

    if target.status == "packed":
        tr.flag("edit_after_packed", "high", f"customer edit on packed order #{target.id}")
        ctx.decision("packed_edit", f"Change request on PACKED order #{target.id}",
                     f'{ctx.cust.name or ctx.conv.phone}: "{ex.transcript}". Not applied - needs your OK.', "high",
                     target.id, {"modifications": mods})
        ctx.reply(t("packed_edit", ctx.lang, id=target.id), order_id=target.id)
        return "edit on packed order -> owner"

    changes, add_items, problems = plan_changes(ctx, target, ex.modifications)
    if problems:
        ctx.reply(problems[0])
        return "edit blocked"
    if target.status in O.PRE_CONFIRM:
        for ch in changes:
            if ch["kind"] == "remove":
                ch["line"].active = False
            elif ch["kind"] == "set_qty":
                ch["line"].qty = ch["qty"]
                ch["line"].meta = {**ch["line"].meta, "stock_ok": False}
            elif ch["kind"] == "delivery":
                target.delivery_date = ch["date"]
        if add_items:
            ex2 = Extraction(transcript=ex.transcript, language=ex.language, intent="new_order", items=add_items)
            return new_order_flow(ctx, ex2)
        return advance(ctx, target)

    # confirmed (not packed): apply only the affected lines, re-version, adjust stock and ledger
    for it in add_items:
        m = match_item(db, it.item, it.brand, ctx.cust, it.catalog_sku)
        if not m.sku:
            ctx.reply(t("not_understood", ctx.lang))
            return "edit add unresolved"
        p = db.get(Product, m.sku)
        q = normalize(it.quantity_text, it.quantity, it.unit)
        cv = to_product_unit(q, p)
        if cv.conflict or not cv.qty:
            ctx.reply(t("ask_quantity", ctx.lang, item=p.name))
            return "edit add needs quantity"
        changes.append({"kind": "add", "line": OrderLine(sku=p.sku, raw_text=it.raw_text, item_phrase=it.item, qty=cv.qty,
                                                         unit=p.unit, match_reason=m.reason, pending=[], meta={})})
    old_total = target.total
    try:
        rev = O.apply_live_edit(db, target, changes, "customer edit: " + (ex.summary or ex.transcript)[:120])
    except O.OrderError as e:
        db.rollback() if False else None
        ctx.reply(t("edit_stock", ctx.lang, err=str(e)))
        tr.step("stock", "edit rejected", {"error": str(e)}, "error")
        return "edit rejected (stock)"
    tr.step("price", f"order #{target.id} v{rev.version}: {rs(old_total)} -> {rs(target.total)}", rev.diff)
    from .outputs import whatsapp_text
    ctx.reply(whatsapp_text(db, target), order_id=target.id, attachment=invoice_attachment(target))
    tr.step("reply", f"sent highlighted v{rev.version}", {"order_id": target.id})
    return f"order #{target.id} edited to v{rev.version}"


def plan_changes(ctx: Ctx, order: Order, mods) -> tuple[list[dict], list, list[str]]:
    from ..ai.schemas import ExtractedItem
    db = ctx.db
    changes, adds, problems = [], [], []
    for m in mods:
        if m.action == "change_delivery":
            d = O.parse_delivery(m.delivery or "tomorrow")
            changes.append({"kind": "delivery", "date": d})
            continue
        if m.action == "add_item":
            adds.append(ExtractedItem(raw_text=m.item or "", item=m.item or "", quantity_text=m.quantity_text,
                                      quantity=m.quantity, unit=m.unit))
            continue
        line = find_line(db, order, m.item)
        if not line:
            problems.append(t("not_understood", ctx.lang))
            continue
        if m.action == "remove_item":
            changes.append({"kind": "remove", "line": line})
        elif m.action == "set_quantity":
            p = db.get(Product, line.sku)
            cv = to_product_unit(normalize(m.quantity_text, m.quantity, m.unit), p)
            if not cv.qty or cv.conflict == "unit_mismatch":
                problems.append(t("ask_quantity", ctx.lang, item=p.name))
                continue
            s = quantity_sanity(ctx.cust, cv.qty, p.unit, None)
            if s:
                ctx.tr.flag("quantity_sanity", "high", s["reason"])
                problems.append(t("edit_sanity", ctx.lang, qty=f"{cv.qty:g}", unit=p.unit, item=p.name, sug=f"{s['suggestion']:g}"))
                continue
            changes.append({"kind": "set_qty", "line": line, "qty": cv.qty})
        elif m.action == "replace_item":
            changes.append({"kind": "remove", "line": line})
            adds.append(ExtractedItem(raw_text=m.new_item or "", item=m.new_item or "", quantity=line.qty, unit=line.unit))
    return changes, adds, problems


# --------------------------------------------------------------------------- owner side
def owner_message(db: Session, phone: str, text: str, order: Order | None = None, attach: bool = False) -> None:
    db.add(Message(phone=phone, direction="out", kind="text", text=text, order_id=order.id if order else None,
                   attachment=invoice_attachment(order) if (order and attach) else None))


def resolve_decision(db: Session, d: Decision, action: str, note: str | None = None, amount: float | None = None) -> str:
    from .outputs import whatsapp_text
    if d.status != "pending":
        raise O.OrderError("Decision already resolved")
    conv = db.scalar(select(Conversation).where(Conversation.phone == d.phone))
    cust = db.scalar(select(Customer).where(Customer.phone == d.phone))
    lang = conv.language if conv else "roman_urdu"
    order = db.get(Order, d.order_id) if d.order_id else None
    result = action
    if d.dtype == "credit_approval":
        if action in ("approve", "correct"):
            if order and order.status == "pending_owner_approval":
                O.confirm(db, order, "owner")
                if conv:
                    conv.active_order_id, conv.draft_order_id, conv.pending_question = order.id, None, None
                owner_message(db, d.phone, "Owner approved your credit order.\n\n" + whatsapp_text(db, order), order, True)
                result = f"order #{order.id} confirmed on credit"
            else:
                amt = amount or d.payload.get("amount") or 0
                cust.credit_limit = max(cust.credit_limit, cust.balance + amt)
                owner_message(db, d.phone, f"Owner approved credit up to {rs(amt)}. Please send your list."
                              if lang == "english" else f"Owner ne {rs(amt)} tak credit approve kar diya. Apni list bhej dein.")
                result = f"credit limit set to {rs(cust.credit_limit)}"
        else:
            if order and order.status == "pending_owner_approval":
                O.set_status(db, order, "cancelled")
            owner_message(db, d.phone, note or ("Sorry, credit could not be approved. Cash on delivery is available."
                                                if lang == "english" else "Maazrat, credit approve nahi hua. Cash on delivery mumkin hai."))
    elif d.dtype == "packed_edit":
        if action == "approve" and order:
            mods = d.payload.get("modifications", [])
            if any(m.get("action") == "cancel" for m in mods):
                O.transition(order, "confirmed")
                O.set_status(db, order, "cancelled")
                owner_message(db, d.phone, f"Owner approved: order #{order.id} cancelled.")
            else:
                from ..ai.schemas import Modification
                fake = Ctx(db, conv, cust, TraceRec(d.phone, "owner"), None)
                fake.lang = lang
                changes, adds, problems = plan_changes(fake, order, [Modification(**m) for m in mods])
                if problems:
                    raise O.OrderError(problems[0])
                rev = O.apply_live_edit(db, order, changes, "owner approved change on packed order")
                owner_message(db, d.phone, "Owner approved your change.\n\n" + whatsapp_text(db, order), order, True)
                result = f"applied as v{rev.version}"
        else:
            owner_message(db, d.phone, note or (f"Order #{d.order_id} is already packed and will be delivered as planned."
                                                if lang == "english" else f"Order #{d.order_id} pack ho chuka hai, pehle wale plan ke mutabiq deliver hoga."))
    elif d.dtype == "duplicate":
        if action == "approve" and d.payload.get("message_id"):
            m = db.get(Message, d.payload["message_id"])
            d.status = "approved"
            db.flush()
            handle_inbound(db, m.phone, m.kind, m.text, None, m.media_mime, None, None, skip_duplicate_check=True,
                           media_name=m.media_path)
            result = "processed as a separate order"
    else:   # complaint / out_of_scope / price_dispute
        if note:
            owner_message(db, d.phone, note)
    d.status = {"approve": "approved", "reject": "rejected", "correct": "corrected", "resolve": "resolved",
                "dismiss": "dismissed"}.get(action, "resolved")
    d.resolution = (note or result)[:300]
    d.resolved_at = datetime.now()
    return result


def correct_line(db: Session, order: Order, line: OrderLine, sku: str) -> dict:
    """Owner correction: fix the product on a line AND teach the matcher for next time."""
    old = line.sku
    phrase = _clean(line.item_phrase) or line.item_phrase.lower()
    if order.status == "confirmed" and old:
        O.move_stock(db, old, line.qty, f"owner correction on order #{order.id}", order.id)
        O.move_stock(db, sku, -line.qty, f"owner correction on order #{order.id}", order.id)
    elif order.status in ("packed", "delivered"):
        raise O.OrderError("Order already packed - unpack (mark confirmed) before correcting")
    old_total = order.total
    line.sku = sku
    line.match_reason = "owner correction"
    line.pending = [p for p in line.pending if p != "choose_product"]
    line.meta = {**line.meta, "stock_ok": False}
    O.recompute(db, order)
    for cid in (order.customer_id, None):
        la = db.scalar(select(LearnedAlias).where(LearnedAlias.phrase == phrase, LearnedAlias.sku == sku,
                                                  LearnedAlias.customer_id.is_(None) if cid is None else LearnedAlias.customer_id == cid))
        if la:
            la.weight += 1
        else:
            db.add(LearnedAlias(phrase=phrase, sku=sku, customer_id=cid, weight=1))
    if order.status == "confirmed":
        if order.payment_mode == "credit":
            O.post_ledger(db, order.customer, order.total - old_total, "adjustment", f"Order #{order.id} owner correction", order.id)
        O.add_revision(db, order, f"owner corrected {old} -> {sku}")
    return {"phrase": phrase, "from": old, "to": sku}
