"""WhatsApp configuration, live connectivity check, and Meta Cloud API webhook adapter."""
from __future__ import annotations

import logging
import re
from datetime import datetime
from urllib.parse import quote

import httpx
from sqlalchemy.orm import Session

from .. import config
from ..ai import gemini
from ..models import Customer, Product, Setting
from .agent import norm_phone

log = logging.getLogger("sauda.whatsapp")


def get_setting(db: Session, key: str, default: str = "") -> str:
    try:
        row = db.get(Setting, key)
        return row.value if row and row.value is not None else default
    except Exception:
        return default


def set_setting(db: Session, key: str, value: str) -> None:
    row = db.get(Setting, key)
    if row:
        row.value = value
    else:
        db.add(Setting(key=key, value=value))


def shop_phone(db: Session) -> str:
    val = get_setting(db, "shop_whatsapp", "").strip()
    return val or config.SHOP_PHONE


def wa_me_link(phone: str, prefill: str = "") -> str:
    digits = re.sub(r"\D", "", phone or "")
    base = f"https://wa.me/{digits}" if digits else "https://wa.me/"
    return f"{base}?text={quote(prefill)}" if prefill else base


def get_status(db: Session) -> dict:
    phone = shop_phone(db)
    digits = re.sub(r"\D", "", phone or "")
    pn_id = get_setting(db, "wa_phone_number_id", "").strip()
    token = get_setting(db, "wa_access_token", "").strip()
    verify = get_setting(db, "wa_verify_token", "sauda-verify").strip()
    configured_num = bool(get_setting(db, "shop_whatsapp", "").strip()) and len(digits) >= 10
    cloud_ready = bool(pn_id and token)
    return {
        "configured": configured_num,
        "shop_phone": phone,
        "wa_me_link": wa_me_link(phone, "Assalam o alaikum, I want to place an order"),
        "cloud_api_configured": cloud_ready,
        "wa_phone_number_id": pn_id,
        "wa_verify_token": verify,
        "has_access_token": bool(token),
        "ai_configured": gemini.is_configured(),
        "ai_model": config.GEMINI_MODEL,
        "last_check": get_setting(db, "wa_last_check", "") or None,
    }


def save_config(db: Session, shop_phone_in: str, phone_number_id: str | None = None,
                access_token: str | None = None, verify_token: str | None = None) -> dict:
    digits = re.sub(r"\D", "", shop_phone_in or "")
    if len(digits) < 10:
        raise ValueError("Enter a valid WhatsApp number (at least 10 digits, e.g. 0300 1234567)")
    normalized = norm_phone(shop_phone_in)
    set_setting(db, "shop_whatsapp", normalized)
    config.SHOP_PHONE = normalized
    if phone_number_id is not None:
        set_setting(db, "wa_phone_number_id", phone_number_id.strip())
    if access_token is not None and access_token.strip():
        set_setting(db, "wa_access_token", access_token.strip())
    if verify_token is not None and verify_token.strip():
        set_setting(db, "wa_verify_token", verify_token.strip())
    db.flush()
    return run_check(db)


def run_check(db: Session) -> dict:
    st = get_status(db)
    checks: list[dict] = []

    digits = re.sub(r"\D", "", st["shop_phone"] or "")
    num_ok = st["configured"] and len(digits) >= 10
    checks.append({
        "name": "Store WhatsApp Number",
        "ok": num_ok,
        "detail": f"Active on {st['shop_phone']}" if num_ok else "Set your store WhatsApp number to activate ordering links",
    })

    ai_ok = gemini.is_configured()
    checks.append({
        "name": "Gemini AI (Text, Voice & Image)",
        "ok": ai_ok,
        "detail": f"Connected ({config.GEMINI_MODEL})" if ai_ok else "GEMINI_API_KEY not configured",
    })

    from sqlalchemy import func, select
    prod_count = db.scalar(select(func.count()).select_from(Product).where(Product.active.is_(True))) or 0
    cust_count = db.scalar(select(func.count()).select_from(Customer)) or 0
    checks.append({
        "name": "Catalog & Customer Memory",
        "ok": prod_count > 0,
        "detail": f"{prod_count} active products, {cust_count} customers ready",
    })

    if st["cloud_api_configured"]:
        pn_id = get_setting(db, "wa_phone_number_id")
        token = get_setting(db, "wa_access_token")
        cloud_ok = False
        cloud_detail = "Cloud API unreachable"
        try:
            r = httpx.get(
                f"https://graph.facebook.com/v20.0/{pn_id}",
                headers={"Authorization": f"Bearer {token}"},
                timeout=8.0,
            )
            if r.status_code == 200:
                d = r.json()
                cloud_ok = True
                cloud_detail = f"Verified Meta Business number: {d.get('display_phone_number', pn_id)}"
            else:
                cloud_detail = f"Meta API {r.status_code}: {r.text[:140]}"
        except Exception as e:
            cloud_detail = str(e)[:140]
        checks.append({"name": "Meta WhatsApp Cloud API", "ok": cloud_ok, "detail": cloud_detail})
    else:
        checks.append({
            "name": "Webhook & Store Console",
            "ok": True,
            "detail": "Ready at /api/whatsapp/webhook (simulator & wa.me link active; add Meta tokens anytime for live carrier push)",
        })

    now_iso = datetime.now().isoformat(timespec="seconds")
    set_setting(db, "wa_last_check", now_iso)
    db.flush()
    return {**get_status(db), "checks": checks, "all_ok": all(c["ok"] for c in checks)}


def send_cloud_text(db: Session, to_phone: str, body: str) -> bool:
    pn_id = get_setting(db, "wa_phone_number_id", "").strip()
    token = get_setting(db, "wa_access_token", "").strip()
    if not pn_id or not token:
        return False
    to_digits = re.sub(r"\D", "", to_phone or "")
    if not to_digits:
        return False
    try:
        r = httpx.post(
            f"https://graph.facebook.com/v20.0/{pn_id}/messages",
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json={"messaging_product": "whatsapp", "to": to_digits, "type": "text", "text": {"body": body}},
            timeout=10.0,
        )
        return r.status_code < 300
    except Exception as e:
        log.warning("WhatsApp Cloud send failed: %s", e)
        return False


def download_cloud_media(db: Session, media_id: str) -> tuple[bytes | None, str | None]:
    token = get_setting(db, "wa_access_token", "").strip()
    if not token or not media_id:
        return None, None
    try:
        meta = httpx.get(
            f"https://graph.facebook.com/v20.0/{media_id}",
            headers={"Authorization": f"Bearer {token}"},
            timeout=10.0,
        )
        if meta.status_code != 200:
            return None, None
        info = meta.json()
        url = info.get("url")
        mime = info.get("mime_type")
        if not url:
            return None, None
        raw = httpx.get(url, headers={"Authorization": f"Bearer {token}"}, timeout=20.0)
        if raw.status_code == 200:
            return raw.content, mime
    except Exception as e:
        log.warning("WhatsApp Cloud media download failed: %s", e)
    return None, None


# =====================================================================================================
# Live WhatsApp delivery (Meta Cloud API)
#
# Every outbound Message row (AI replies, "Reply as Shop", owner approvals, packed/delivered notices,
# invoices) for a phone that is linked to WhatsApp is delivered by ONE background outbox worker.
# A phone becomes linked when the customer messages the shop's WhatsApp number (webhook), or when the
# owner messages them from the dashboard. Nothing is sent twice: the worker remembers the last message id.
# =====================================================================================================
import threading
import time

_worker_started = False


def contact_key(phone: str) -> str:
    return f"wa_contact:{norm_phone(phone)}"


def link_contact(db: Session, phone: str) -> None:
    set_setting(db, contact_key(phone), re.sub(r"\D", "", phone))


def is_linked(db: Session, phone: str) -> bool:
    return bool(get_setting(db, contact_key(phone), ""))


def public_base_url(db: Session) -> str:
    return (get_setting(db, "public_base_url", "") or config.PUBLIC_BASE_URL or "").rstrip("/")


def _graph(db: Session) -> tuple[str, str] | None:
    pn_id = get_setting(db, "wa_phone_number_id", "").strip()
    token = get_setting(db, "wa_access_token", "").strip()
    return (pn_id, token) if pn_id and token else None


def _post(db: Session, payload: dict) -> tuple[bool, str]:
    g = _graph(db)
    if not g:
        return False, "Meta Cloud API not configured (phone number ID / access token)"
    pn_id, token = g
    try:
        r = httpx.post(f"https://graph.facebook.com/{config.WA_GRAPH_VERSION}/{pn_id}/messages",
                       headers={"Authorization": f"Bearer {token}"}, json={"messaging_product": "whatsapp", **payload},
                       timeout=12.0)
        if r.status_code < 300:
            return True, ""
        return False, f"Meta {r.status_code}: {r.text[:200]}"
    except Exception as e:
        return False, str(e)[:200]


def deliver(db: Session, m) -> tuple[bool, str]:
    """Send one stored outbound message to WhatsApp: text (+buttons when they fit) and the invoice PDF."""
    to = re.sub(r"\D", "", m.phone)
    opts = m.options or []
    text = m.text or ""
    if opts and len(opts) <= 3 and all(len(o["label"]) <= 20 for o in opts) and len(text) <= 1000:
        ok, err = _post(db, {"to": to, "type": "interactive", "interactive": {
            "type": "button", "body": {"text": text},
            "action": {"buttons": [{"type": "reply", "reply": {"id": f"o{i}", "title": o["label"]}} for i, o in enumerate(opts)]}}})
    else:
        if opts:
            text += "\n\n" + "\n".join(f"{i + 1}) {o['label']}" for i, o in enumerate(opts))
        ok, err = _post(db, {"to": to, "type": "text", "text": {"body": text[:4000]}}) if text else (True, "")
    att = m.attachment or {}
    if ok and att.get("type") == "invoice":
        base = public_base_url(db)
        if base:
            ok2, err2 = _post(db, {"to": to, "type": "document", "document": {
                "link": f"{base}{att['url']}", "filename": att.get("label", "invoice.pdf")}})
            if not ok2:
                err = f"invoice: {err2}"
        else:
            err = "invoice not attached: set PUBLIC_BASE_URL so WhatsApp can fetch the PDF"
    return ok, err


def _outbox_loop(session_factory):
    from sqlalchemy import func, select
    from ..models import Message
    with session_factory() as db:
        last = int(get_setting(db, "wa_outbox_last_id", "0") or 0)
        if not last:   # first start: don't blast old history
            last = db.scalar(select(func.max(Message.id))) or 0
            set_setting(db, "wa_outbox_last_id", str(last))
            db.commit()
    while True:
        try:
            with session_factory() as db:
                if _graph(db):
                    rows = list(db.scalars(select(Message).where(Message.direction == "out", Message.id > last)
                                           .order_by(Message.id).limit(20)))
                    for m in rows:
                        if is_linked(db, m.phone):
                            ok, err = deliver(db, m)
                            set_setting(db, "wa_last_send", f"{datetime.now():%H:%M:%S} #{m.id} to {m.phone}: "
                                                            + ("sent" if ok and not err else (err or "sent")))
                            if not ok:
                                log.warning("WhatsApp delivery failed for message %s: %s", m.id, err)
                        last = m.id
                    if rows:
                        set_setting(db, "wa_outbox_last_id", str(last))
                        db.commit()
                else:
                    last = max(last, db.scalar(select(func.max(Message.id))) or 0)
        except Exception as e:   # never let the worker die
            log.warning("WhatsApp outbox error: %s", e)
        time.sleep(1.0)


def start_outbox(session_factory) -> None:
    global _worker_started
    if _worker_started:
        return
    _worker_started = True
    threading.Thread(target=_outbox_loop, args=(session_factory,), daemon=True, name="wa-outbox").start()


def process_webhook(session_factory, payload: dict) -> list[dict]:
    """Runs in a worker thread (never on the event loop). Idempotent on the WhatsApp message id."""
    from . import agent
    out = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            val = change.get("value", {})
            names = {c.get("wa_id"): (c.get("profile") or {}).get("name") for c in val.get("contacts", [])}
            for msg in val.get("messages", []):
                sender = msg.get("from", "")
                if not sender:
                    continue
                with session_factory() as db:
                    try:
                        mtype = msg.get("type", "text")
                        text = media = mime = filename = None
                        kind = "text"
                        if mtype == "text":
                            text = (msg.get("text") or {}).get("body")
                        elif mtype in ("audio", "voice"):
                            kind, filename = "audio", "voice.ogg"
                            media, mime = download_cloud_media(db, (msg.get(mtype) or {}).get("id"))
                        elif mtype == "image":
                            kind, filename = "image", "list.jpg"
                            img = msg.get("image") or {}
                            text = img.get("caption")
                            media, mime = download_cloud_media(db, img.get("id"))
                        elif mtype == "interactive":
                            inter = msg.get("interactive") or {}
                            text = (inter.get("button_reply") or inter.get("list_reply") or {}).get("title")
                        elif mtype == "button":
                            text = (msg.get("button") or {}).get("text")
                        if mime:
                            mime = mime.split(";")[0].strip()
                        if not text and not media:
                            continue
                        link_contact(db, sender)
                        from ..models import Customer
                        from sqlalchemy import select
                        phone = norm_phone(sender)
                        cust = db.scalar(select(Customer).where(Customer.phone == phone))
                        if cust and not cust.name and names.get(sender):
                            cust.name = names[sender]
                        db.commit()
                        res = agent.handle_inbound(db, sender, kind, text, media, mime, filename, msg.get("id"))
                        out.append({"from": sender, "outcome": res.get("outcome")})
                    except Exception as e:
                        db.rollback()
                        log.exception("webhook message failed: %s", e)
    return out
