"""Read-then-confirm flow for voice notes and photos (one pipeline for both).

analyze():  validate + preprocess media -> (blank check) -> Gemini / local STT -> relevance -> catalogue matching.
            Nothing is ordered. Returns a preview the customer can edit; the media and result are stored so the
            confirm step never re-uploads the file or calls the model again.
confirm():  the customer's edited items (or edited text) go into the existing order workflow (agent.handle_inbound),
            which still asks its own questions (stock, substitutes, credit) and the final "Confirm order?".
"""
from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import config
from ..ai import gemini
from ..ai.schemas import ExtractedItem, Extraction
from ..models import Conversation, Customer, MediaAnalysis, MediaFile, Product
from . import agent
from .matcher import match_item
from .media import MediaError
from .pricing import price_line
from .roman_urdu import has_urdu, to_roman
from .units import normalize, to_product_unit


def _phone(raw: str) -> str:
    from .phone import InvalidPhone, validate_phone
    try:
        return validate_phone(raw)
    except InvalidPhone as e:
        raise InputError(str(e), 422, "bad_phone")


class InputError(Exception):
    def __init__(self, message: str, status: int = 422, code: str = "error"):
        super().__init__(message)
        self.message, self.status, self.code = message, status, code


def _customer(db: Session, phone: str) -> tuple[Customer, Conversation]:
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
    return cust, conv


def preview_items(db: Session, cust: Customer, ex: Extraction) -> list[dict]:
    """Match every extracted line against the live catalogue. Never invents products or prices."""
    out = []
    for it in ex.items:
        q = normalize(it.quantity_text, it.quantity, it.unit)
        m = match_item(db, it.item, it.brand, cust, it.catalog_sku)
        row = {"raw_text": it.raw_text, "item": it.item, "qty": q.qty, "unit": q.unit, "confidence": round(it.confidence, 2),
               "uncertain": it.confidence < config.LOW_CONFIDENCE, "status": "ok", "sku": None, "name": None,
               "price": None, "line_total": None, "stock": None, "candidates": []}
        if m.ambiguous:
            row["status"] = "choose"
            row["candidates"] = [{"sku": c["sku"], "name": c["name"], "price": c["price"], "unit": c["unit"]} for c in m.candidates[:4]]
        elif not m.sku:
            row["status"] = "not_in_catalog"
        else:
            p = db.get(Product, m.sku)
            conv = to_product_unit(q, p)
            qty = conv.qty if not conv.conflict else q.qty
            row.update(sku=p.sku, name=p.name, unit=p.unit, stock=p.stock, qty=qty)
            if conv.conflict == "missing_quantity":
                row["status"], row["qty"] = "needs_quantity", None
            elif conv.conflict:
                row["status"] = "check_unit"
                row["options"] = conv.options
            elif p.stock <= 0:
                row["status"] = "out_of_stock"
            elif qty and p.stock < qty:
                row["status"] = "low_stock"
            if row["qty"]:
                pr = price_line(db, p, row["qty"])
                row["price"], row["line_total"] = pr["unit_price"], pr["line_total"]
            else:
                row["price"] = price_line(db, p, 1)["unit_price"]
        out.append(row)
    return out


def _short_reason(err: str) -> str:
    """Turn the JSON list of model attempts into 'model: error; model: error'."""
    try:
        import json as _json
        items = _json.loads(err)
        parts = [f"{a.get('model', '?')}: {str(a.get('error', ''))[:70]}" for a in items if not a.get("ok")]
        return "; ".join(parts) or err
    except Exception:
        return err


def analyze(db: Session, phone: str, kind: str, raw: bytes, transcript: str | None = None,
            speech_lang: str | None = None) -> dict:
    phone = _phone(phone)
    cust, conv = _customer(db, phone)
    tr = agent.TraceRec(phone, kind)
    try:
        data, mime, info = agent.prepare_media(kind, raw)
    except MediaError as e:
        raise InputError(e.message, e.status, e.code)
    tr.step("input", f"{kind} uploaded for review", info)
    name = agent.store_media(db, data, mime)
    ctx = agent.Ctx(db, conv, cust, tr, None)
    ctx.media_info = info
    result: dict = {"kind": kind, "media_url": f"/api/media/{name}", "media": info, "relevant": True,
                    "image_kind": None, "transcript": "", "transcript_roman": "", "language": None, "items": [],
                    "unclear_items": [], "message": None, "requires_confirmation": True}
    ex = None
    if kind == "image" and info.get("blank"):
        result.update(relevant=False, image_kind="blank", message=agent.t("irrelevant_image", "english"))
        tr.step("understand", "blank image detected in code - no model call", info, "warn")
    elif kind == "audio" and (transcript or "").strip():
        # Speech-to-text already happened in the browser (Web Speech API): only the text goes to the AI.
        heard = transcript.strip()[:2000]
        roman = to_roman(heard) if has_urdu(heard) else heard
        tr.step("understand", f"speech-to-text in the browser ({speech_lang or 'auto'}), no audio sent to the AI",
                {"transcript": heard, "roman": roman})
        ex = agent._extract_text(ctx, heard, agent.build_context(ctx))
        if (tr.ai or {}).get("mode") == "fallback_rules" and roman != heard:
            # no AI right now: the rule parser reads the Roman Urdu version of the Urdu text
            from ..ai import fallback
            ex = fallback.parse(roman, agent.catalog_dicts(db), conv.pending_question)
        ex.transcript, ex.transcript_roman = heard, (ex.transcript_roman or roman)
        ex.language = ex.language or ("urdu" if has_urdu(heard) else "roman_urdu")
        tr.extraction = ex.model_dump()
    if ex is None and not (kind == "image" and info.get("blank")):
        ex = agent.understand(ctx, kind, None, data, mime)
        if ex is None:
            reason = _short_reason(ctx.ai_error or "AI unavailable")
            tr.save(db, None, f"{kind} review failed: {reason}"[:200])
            db.commit()
            if not gemini.is_configured():
                raise InputError("Reading voice notes and photos needs Gemini, and no GEMINI_API_KEY is set on this "
                                 "server. Add it in Vercel → Settings → Environment Variables (or in AI settings), then try again.",
                                 503, "ai_not_configured")
            raise InputError(f"The AI couldn't read this {('voice note' if kind == 'audio' else 'photo')} right now "
                             f"({reason[:300]}). Please try again in a moment or type your order.", 503, "ai_failed")
    if ex is not None:
        roman = ex.transcript_roman or (to_roman(ex.transcript) if has_urdu(ex.transcript) else ex.transcript)
        result.update(transcript=ex.transcript, transcript_roman=roman, language=ex.language,
                      unclear_items=ex.unclear_items, image_kind=ex.image_kind)
        if kind == "image" and (not ex.input_relevant or ex.image_kind in ("unrelated", "blank")):
            result.update(relevant=False, message=agent.t("irrelevant_image", "english"))
            tr.flag("irrelevant_image", "low", f"image kind: {ex.image_kind}")
        elif kind == "audio" and not (ex.transcript or "").strip():
            result["message"] = agent.t("audio_empty", "english")
        else:
            result["items"] = preview_items(db, cust, ex)
            if not result["items"]:
                result["message"] = agent.t("image_unreadable" if kind == "image" else "not_understood", "english")
    trace = tr.save(db, None, f"{kind} read for review: {len(result['items'])} item(s)"
                    + ("" if result["relevant"] else " (not grocery-related)"))
    aid = uuid.uuid4().hex
    db.add(MediaAnalysis(id=aid, phone=phone, kind=kind, media_name=name, extraction=ex.model_dump() if ex else None,
                         preview=result, trace_id=trace.id))
    db.commit()
    return {**result, "analysis_id": aid, "trace_id": trace.id, "ai": {k: tr.ai.get(k) for k in ("mode", "model", "total_tokens", "latency_ms")}}


def confirm(db: Session, analysis_id: str, phone: str, text: str | None, items: list[dict] | None) -> dict:
    phone = _phone(phone)
    a = db.get(MediaAnalysis, analysis_id)
    if not a or a.phone != phone:
        raise InputError("This review has expired. Please send the voice note or photo again.", 404, "not_found")
    if a.used:
        raise InputError("These items were already sent.", 409, "already_used")
    if not a.preview.get("relevant", True):
        raise InputError("This photo doesn't show a grocery list, so there's nothing to add.", 422, "irrelevant")
    a.used = True
    base = Extraction.model_validate(a.extraction) if a.extraction else Extraction(transcript="", language="mixed", intent="new_order")
    edited_text = (text or "").strip()
    original = (a.preview.get("transcript_roman") or a.preview.get("transcript") or "").strip()
    if edited_text and edited_text != original and not items:
        # customer corrected the words: read the corrected text (one text-only model call)
        db.commit()
        return agent.handle_inbound(db, phone, a.kind, edited_text, None, None, None, None,
                                    media_name=a.media_name, media_info=a.preview.get("media"), text_only=True)
    chosen = [i for i in (items or []) if i.get("sku") and (i.get("qty") or 0) > 0]
    if not chosen:
        raise InputError("Choose at least one item from the catalogue, or edit the text.", 422, "no_items")
    ex_items, locked = [], []
    for i in chosen:
        p = db.get(Product, i["sku"])
        if not p:
            raise InputError(f"{i['sku']} is not in the catalogue.", 422, "unknown_sku")
        ex_items.append(ExtractedItem(raw_text=i.get("raw_text") or p.name, item=i.get("item") or p.name,
                                      quantity=float(i["qty"]), unit=p.unit, catalog_sku=p.sku, confidence=1.0))
        locked.append(p.sku)
    ex = Extraction(transcript=base.transcript, transcript_roman=base.transcript_roman, language=base.language,
                    intent="new_order", items=ex_items, payment_mode=base.payment_mode, delivery=base.delivery,
                    summary=f"{len(ex_items)} item(s) confirmed by the customer from a {a.kind}")
    db.commit()
    return agent.handle_inbound(db, phone, a.kind, None, None, None, None, None, prepared=ex,
                                prepared_ai={"mode": "none", "model": None}, locked=locked,
                                media_name=a.media_name, media_info=a.preview.get("media"))
