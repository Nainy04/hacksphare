"""WhatsApp Cloud API (Meta) integration.

Inbound:  Meta -> POST /api/whatsapp/webhook -> process_webhook() in a worker thread -> agent.handle_inbound()
Outbound: every outbound Message (AI reply, owner reply, approval, invoice) for a WhatsApp-linked phone is
          delivered by ONE outbox thread, with its delivery state tracked in WaDelivery (queued/sent/delivered/
          read/failed). Meta's status callbacks update that state, so the owner sees ticks or a clear reason.

WhatsApp rule that explains most "my phone got nothing" cases: a business may send free-form text only within
24 hours of the customer's last message. To message someone first you must send an approved TEMPLATE
(Meta's test number ships with 'hello_world'). On the free test number the recipient must also be added to the
allowed list in Meta -> WhatsApp -> API Setup.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import re
import secrets
import threading
import time
from datetime import datetime, timedelta

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import config
from ..ai import gemini
from ..models import Customer, Message, Product, Setting, WaDelivery
from .phone import norm_phone, pretty, validate_phone, wa_digits

log = logging.getLogger("sauda.whatsapp")
GRAPH = "https://graph.facebook.com"
WINDOW = timedelta(hours=24)


# ------------------------------------------------------------------ settings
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


ENV_DEFAULTS = {
    "wa_phone_number_id": lambda: config.WHATSAPP_PHONE_NUMBER_ID,
    "wa_access_token": lambda: config.WHATSAPP_ACCESS_TOKEN,
    "wa_app_secret": lambda: config.WHATSAPP_APP_SECRET,
}


def secret(db: Session, key: str) -> str:
    """Value saved in the dashboard, else the one from .env.whatsapp."""
    return (get_setting(db, key).strip() or ENV_DEFAULTS.get(key, lambda: "")()).strip()


def creds(db: Session) -> tuple[str, str] | None:
    pn_id = secret(db, "wa_phone_number_id")
    token = secret(db, "wa_access_token")
    return (pn_id, token) if pn_id and token else None


_graph = creds   # backwards compatible name


def verify_token(db: Session) -> str:
    """Dashboard value first, then .env.whatsapp, else a generated random token."""
    tok = get_setting(db, "wa_verify_token").strip()
    if (not tok or tok == "sauda-verify") and config.WHATSAPP_VERIFY_TOKEN:
        return config.WHATSAPP_VERIFY_TOKEN
    if not tok or tok == "sauda-verify":
        tok = "sauda-" + secrets.token_hex(6)
        set_setting(db, "wa_verify_token", tok)
        db.flush()
    return tok


def public_base_url(db: Session) -> str:
    return (get_setting(db, "public_base_url") or config.PUBLIC_BASE_URL or "").rstrip("/")


def template(db: Session) -> tuple[str, str]:
    return (get_setting(db, "wa_template_name") or "hello_world", get_setting(db, "wa_template_lang") or "en_US")


def shop_phone(db: Session) -> str:
    return get_setting(db, "wa_display_phone") or get_setting(db, "shop_whatsapp") or config.SHOP_PHONE


def wa_me_link(phone: str, prefill: str = "") -> str:
    from urllib.parse import quote
    d = wa_digits(phone)
    return f"https://wa.me/{d}" + (f"?text={quote(prefill)}" if prefill else "")


# ------------------------------------------------------------------ contacts
def contact_key(phone: str) -> str:
    return f"wa_contact:{norm_phone(phone)}"


def link_contact(db: Session, phone: str) -> None:
    phone = norm_phone(phone)
    set_setting(db, contact_key(phone), wa_digits(phone))
    if not get_setting(db, f"wa_linked_at:{phone}"):
        # only messages created after this moment are delivered (never blast old test chats to a real phone)
        set_setting(db, f"wa_linked_at:{phone}", (datetime.now() - timedelta(seconds=2)).isoformat(timespec="seconds"))


def is_linked(db: Session, phone: str) -> bool:
    return bool(get_setting(db, contact_key(phone)))


def last_inbound(db: Session, phone: str) -> datetime | None:
    v = get_setting(db, f"wa_last_in:{norm_phone(phone)}")
    try:
        return datetime.fromisoformat(v) if v else None
    except ValueError:
        return None


def window_open(db: Session, phone: str) -> bool:
    t = last_inbound(db, phone)
    return bool(t and datetime.now() - t < WINDOW)


def set_ai_paused(db: Session, phone: str, paused: bool) -> None:
    set_setting(db, f"ai_paused:{norm_phone(phone)}", "1" if paused else "0")


def ai_paused(db: Session, phone: str) -> bool:
    return get_setting(db, f"ai_paused:{norm_phone(phone)}") == "1"


# ------------------------------------------------------------------ Meta API
FRIENDLY = {
    131030: "This number isn't on your Meta test recipients list. In Meta → WhatsApp → API Setup, add it under “To” and verify it.",
    131047: "WhatsApp only allows free messages within 24 hours of the customer's last message. Send the welcome template first; once they reply you can chat freely.",
    131026: "WhatsApp couldn't deliver to this number. Check it's on WhatsApp and the number is correct.",
    131056: "Too many messages to this number in a short time. Wait a minute and try again.",
    130429: "Meta's rate limit was hit. Wait a minute and try again.",
    132000: "The template's parameters don't match. Use a template without variables (like hello_world).",
    132001: "That template doesn't exist or isn't approved in this language. Check the name and language in Meta → WhatsApp Manager → Templates.",
    133010: "Your WhatsApp business number isn't registered on the Cloud API yet. Finish registration in Meta → WhatsApp → API Setup.",
    131031: "Your WhatsApp business account is locked. Check WhatsApp Manager for details.",
    190: "Your access token is invalid or expired (temporary tokens last 24 hours). Generate a new one in Meta → WhatsApp → API Setup and save it here.",
    100: "Meta rejected the request. Usually the Phone number ID is wrong. Copy it again from Meta → WhatsApp → API Setup.",
    10: "The access token doesn't have WhatsApp permissions (whatsapp_business_messaging).",
    200: "The access token doesn't have WhatsApp permissions (whatsapp_business_messaging).",
    368: "Meta has temporarily restricted this business number for policy reasons.",
}


def friendly_error(code: int | None, msg: str = "") -> str:
    if code in FRIENDLY:
        return FRIENDLY[code]
    return (msg or "WhatsApp rejected the message")[:300]


def _api(db: Session, method: str, path: str, **kw) -> tuple[bool, dict, str]:
    c = creds(db)
    if not c:
        return False, {}, "WhatsApp isn't connected yet. Add your Phone number ID and access token."
    _, token = c
    try:
        r = httpx.request(method, f"{GRAPH}/{config.WA_GRAPH_VERSION}/{path}",
                          headers={"Authorization": f"Bearer {token}"}, timeout=12.0, **kw)
        data = r.json() if r.content else {}
    except Exception as e:
        return False, {}, f"Couldn't reach Meta: {str(e)[:160]}"
    if r.status_code < 300:
        return True, data, ""
    err = (data or {}).get("error", {})
    return False, data, friendly_error(err.get("code"), err.get("error_user_msg") or err.get("message", r.text[:200]))


def send_payload(db: Session, payload: dict) -> tuple[bool, str | None, str]:
    """Returns (ok, whatsapp_message_id, error)."""
    c = creds(db)
    if not c:
        return False, None, "WhatsApp isn't connected yet."
    ok, data, err = _api(db, "POST", f"{c[0]}/messages", json={"messaging_product": "whatsapp", **payload})
    wa_id = ((data or {}).get("messages") or [{}])[0].get("id") if ok else None
    return ok, wa_id, err


def send_template(db: Session, phone: str) -> tuple[bool, str | None, str]:
    name, lang = template(db)
    return send_payload(db, {"to": wa_digits(phone), "type": "template",
                             "template": {"name": name, "language": {"code": lang}}})


def send_cloud_text(db: Session, to_phone: str, body: str) -> bool:
    ok, _, _ = send_payload(db, {"to": wa_digits(to_phone), "type": "text", "text": {"body": body[:4000]}})
    return ok


def download_cloud_media(db: Session, media_id: str | None) -> tuple[bytes | None, str | None]:
    c = creds(db)
    if not c or not media_id:
        return None, None
    ok, info, err = _api(db, "GET", media_id)
    if not ok or not info.get("url"):
        log.warning("media lookup failed: %s", err)
        return None, None
    try:
        raw = httpx.get(info["url"], headers={"Authorization": f"Bearer {c[1]}"}, timeout=25.0)
        if raw.status_code == 200:
            return raw.content, (info.get("mime_type") or "").split(";")[0].strip() or None
    except Exception as e:
        log.warning("media download failed: %s", e)
    return None, None


def verify_signature(db: Session, raw: bytes, header: str | None) -> bool:
    app_secret = secret(db, "wa_app_secret")
    if not app_secret:
        return True   # optional; recommended for production
    if not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode(), raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header[7:])


# ------------------------------------------------------------------ status & setup
def get_status(db: Session) -> dict:
    connected = bool(creds(db)) and get_setting(db, "wa_check_ok") == "1"
    base = public_base_url(db)
    name, lang = template(db)
    return {
        "connected": connected,
        "configured": connected,                     # used by /api/health
        "has_credentials": bool(creds(db)),
        "shop_phone": shop_phone(db),
        "display_phone": get_setting(db, "wa_display_phone") or None,
        "verified_name": get_setting(db, "wa_verified_name") or None,
        "phone_number_id": secret(db, "wa_phone_number_id"),
        "has_token": bool(secret(db, "wa_access_token")),
        "app_secret_set": bool(secret(db, "wa_app_secret")),
        "from_env_file": bool(config.WHATSAPP_ACCESS_TOKEN),
        "api_version": config.WA_GRAPH_VERSION,
        "verify_token": verify_token(db),
        "public_url": base or None,
        "webhook_url": f"{base}/api/whatsapp/webhook" if base else None,
        "webhook_verified_at": get_setting(db, "wa_webhook_verified_at") or None,
        "last_inbound_at": get_setting(db, "wa_last_inbound_at") or None,
        "template_name": name, "template_lang": lang,
        "ai_configured": gemini.is_configured(),
    }


def save_config(db: Session, *, phone_number_id=None, access_token=None, app_secret=None, template_name=None,
                template_lang=None, public_url=None, verify_token_in=None, **_) -> dict:
    if verify_token_in is not None and verify_token_in.strip():
        vt = verify_token_in.strip()
        if len(vt) < 6 or re.search(r"\s", vt):
            raise ValueError("Verify token must be at least 6 characters with no spaces.")
        set_setting(db, "wa_verify_token", vt)
    if phone_number_id is not None:
        pid = phone_number_id.strip()
        if pid and not pid.isdigit():
            raise ValueError("Phone number ID is the long number shown in Meta → WhatsApp → API Setup (digits only), not your phone number.")
        set_setting(db, "wa_phone_number_id", pid)
    if access_token is not None and access_token.strip():
        set_setting(db, "wa_access_token", access_token.strip())
    if app_secret is not None:
        set_setting(db, "wa_app_secret", app_secret.strip())
    if template_name is not None and template_name.strip():
        set_setting(db, "wa_template_name", template_name.strip())
    if template_lang is not None and template_lang.strip():
        set_setting(db, "wa_template_lang", template_lang.strip())
    if public_url is not None:
        url = public_url.strip().rstrip("/")
        if url and not re.match(r"^https://[^\s/]+\.[^\s/]+", url):
            raise ValueError("The public address must start with https:// (copy it from ngrok or cloudflared).")
        set_setting(db, "public_base_url", url)
    db.flush()
    return run_check(db)


def run_check(db: Session) -> dict:
    checks = []
    c = creds(db)
    if not c:
        checks.append({"key": "number", "state": "todo", "title": "WhatsApp business number",
                       "detail": "Add the Phone number ID and access token from Meta → WhatsApp → API Setup."})
        set_setting(db, "wa_check_ok", "0")
    else:
        ok, d, err = _api(db, "GET", c[0], params={"fields": "display_phone_number,verified_name,quality_rating"})
        if ok:
            set_setting(db, "wa_check_ok", "1")
            set_setting(db, "wa_display_phone", d.get("display_phone_number", ""))
            set_setting(db, "wa_verified_name", d.get("verified_name", ""))
            checks.append({"key": "number", "state": "ok", "title": "WhatsApp business number",
                           "detail": f"{d.get('display_phone_number', '')} · {d.get('verified_name', '')}".strip(" ·")})
        else:
            set_setting(db, "wa_check_ok", "0")
            checks.append({"key": "number", "state": "error", "title": "WhatsApp business number", "detail": err})

    base = public_base_url(db)
    if not base:
        checks.append({"key": "public", "state": "todo", "title": "Public address",
                       "detail": "Run cloudflared or ngrok and paste the https:// address so Meta can reach Sauda."})
    else:
        try:
            r = httpx.get(f"{base}/api/health", timeout=6.0)
            good = r.status_code == 200 and "ok" in r.text
        except Exception:
            good = False
        checks.append({"key": "public", "state": "ok" if good else "error", "title": "Public address",
                       "detail": base if good else f"{base} isn't reachable. Is the tunnel still running?"})

    vt = get_setting(db, "wa_webhook_verified_at")
    checks.append({"key": "webhook", "state": "ok" if vt else "todo", "title": "Meta webhook",
                   "detail": f"Verified by Meta {vt[:16].replace('T', ' ')}" if vt else
                   "In Meta → WhatsApp → Configuration, paste the callback URL and verify token, then subscribe to “messages”."})
    li = get_setting(db, "wa_last_inbound_at")
    checks.append({"key": "inbound", "state": "ok" if li else "todo", "title": "Messages from customers",
                   "detail": f"Last message received {li[:16].replace('T', ' ')}" if li else
                   "Send any message from your phone to the business number to test."})
    hook_at, hook_err = get_setting(db, "wa_last_webhook_at"), get_setting(db, "wa_last_webhook_error")
    if config.EPHEMERAL_DB:
        checks.append({"key": "database", "state": "error", "title": "Database",
                       "detail": "No permanent database on Vercel. Each server copy has its own temporary one, so customer "
                                 "messages arrive on one copy and this page reads another: they never show up. Add Postgres "
                                 "(Vercel → Storage → Neon) and set the WhatsApp values as environment variables, then redeploy."})
    if hook_err:
        checks.append({"key": "signature", "state": "error", "title": "Incoming messages rejected",
                       "detail": "Meta sent a message but its signature didn't match the App Secret saved here. Copy the App "
                                 "Secret from Meta → App settings → Basic into WHATSAPP_APP_SECRET (or settings), then redeploy."})
    elif vt and not hook_at:
        checks.append({"key": "delivery", "state": "todo", "title": "Meta is sending messages",
                       "detail": "The webhook is verified but Meta hasn't sent any message yet. In Meta → WhatsApp → "
                                 "Configuration → Webhook fields, subscribe to “messages”, then text the business number."})
    checks.append({"key": "ai", "state": "ok" if gemini.is_configured() else "todo", "title": "Gemini AI",
                   "detail": config.GEMINI_MODEL if gemini.is_configured() else "Add your Gemini API key in AI settings."})
    set_setting(db, "wa_last_check", datetime.now().isoformat(timespec="seconds"))
    db.flush()
    return {**get_status(db), "checks": checks}


# ------------------------------------------------------------------ outbox
def _record(db: Session, message_id: int, status: str, wa_id: str | None = None, error: str | None = None) -> None:
    row = db.get(WaDelivery, message_id)
    if not row:
        row = WaDelivery(message_id=message_id)
        db.add(row)
    row.status, row.error = status, error
    if wa_id:
        row.wa_id = wa_id


def deliver(db: Session, m: Message) -> tuple[bool, str]:
    to = wa_digits(m.phone)
    opts = m.options or []
    text = m.text or ""
    meta = m.attachment or {}
    if meta.get("type") == "template":
        ok, wa_id, err = send_template(db, m.phone)
    elif opts and len(opts) <= 3 and all(len(o["label"]) <= 20 for o in opts) and len(text) <= 1000:
        ok, wa_id, err = send_payload(db, {"to": to, "type": "interactive", "interactive": {
            "type": "button", "body": {"text": text},
            "action": {"buttons": [{"type": "reply", "reply": {"id": f"o{i}", "title": o["label"]}} for i, o in enumerate(opts)]}}})
    else:
        if opts:
            text += "\n\n" + "\n".join(f"{i + 1}) {o['label']}" for i, o in enumerate(opts))
        ok, wa_id, err = send_payload(db, {"to": to, "type": "text", "text": {"body": text[:4000]}})
    _record(db, m.id, "sent" if ok else "failed", wa_id, None if ok else err)
    if ok and meta.get("type") == "invoice":
        base = public_base_url(db)
        if base:
            send_payload(db, {"to": to, "type": "document",
                              "document": {"link": f"{base}{meta['url']}", "filename": meta.get("label", "invoice.pdf")}})
        else:
            _record(db, m.id, "sent", wa_id, "Text sent. Invoice PDF not attached: set the public address in WhatsApp settings.")
    return ok, err


def deliver_pending(session_factory) -> int:
    """Send every outbound message for WhatsApp-linked phones that hasn't been sent yet.

    Safe to call from many places at once (request middleware, webhook handler, local worker thread):
    each message is claimed by inserting its WaDelivery row first, and the primary key makes the claim
    unique, so nothing is ever sent twice."""
    from sqlalchemy.exc import IntegrityError
    sent = 0
    with session_factory() as db:
        if not creds(db):
            return 0
        linked_at: dict[str, datetime | None] = {}
        for row in db.scalars(select(Setting).where(Setting.key.like("wa_contact:%"))):
            linked_at[row.key.split(":", 1)[1]] = None
        for row in db.scalars(select(Setting).where(Setting.key.like("wa_linked_at:%"))):
            try:
                linked_at[row.key.split(":", 1)[1]] = datetime.fromisoformat(row.value)
            except ValueError:
                pass
        if not linked_at:
            return 0
        cutoff = datetime.now() - timedelta(minutes=30)
        rows = list(db.scalars(select(Message).where(
            Message.direction == "out", Message.phone.in_(list(linked_at)), Message.created_at >= cutoff,
            ~Message.id.in_(select(WaDelivery.message_id))).order_by(Message.id).limit(25)))
        for m in rows:
            since = linked_at.get(m.phone)
            if since and m.created_at < since:
                continue
            try:
                db.add(WaDelivery(message_id=m.id, status="queued"))
                db.commit()
            except IntegrityError:
                db.rollback()       # another worker claimed it
                continue
            try:
                ok, err = deliver(db, m)
                if not ok:
                    log.warning("WhatsApp delivery failed (message %s): %s", m.id, err)
                sent += 1
            except Exception as e:
                _record(db, m.id, "failed", None, f"Couldn't send: {str(e)[:200]}")
            db.commit()
    return sent


def _outbox_loop(session_factory):
    with session_factory() as db:
        if creds(db):   # refresh "connected" status at startup (token may have expired overnight)
            try:
                run_check(db)
                db.commit()
            except Exception as e:
                db.rollback()
                log.warning("startup WhatsApp check failed: %s", e)
    while True:
        try:
            deliver_pending(session_factory)
        except Exception as e:
            log.warning("WhatsApp outbox error: %s", e)
        time.sleep(1.0)


_started = False


def start_outbox(session_factory) -> None:
    """Local/server mode only. On Vercel there are no long-running threads; delivery happens inline."""
    global _started
    if not _started and not config.ON_VERCEL:
        _started = True
        threading.Thread(target=_outbox_loop, args=(session_factory,), daemon=True, name="wa-outbox").start()


# ------------------------------------------------------------------ webhook
STATUS_RANK = {"queued": 0, "sent": 1, "delivered": 2, "read": 3, "failed": 4}


def process_webhook(session_factory, payload: dict) -> list[dict]:
    """Runs in a worker thread (never on the event loop). Idempotent on the WhatsApp message id."""
    from . import agent
    out = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            val = change.get("value", {})
            # delivery receipts for messages we sent
            for st in val.get("statuses", []):
                with session_factory() as db:
                    row = db.scalar(select(WaDelivery).where(WaDelivery.wa_id == st.get("id")))
                    if row:
                        new = st.get("status", "")
                        if STATUS_RANK.get(new, 0) >= STATUS_RANK.get(row.status, 0) or new == "failed":
                            row.status = new
                        if new == "failed":
                            e = (st.get("errors") or [{}])[0]
                            row.error = friendly_error(e.get("code"), e.get("title") or e.get("message", ""))
                        db.commit()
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
                        if not text and not media:
                            continue
                        phone = norm_phone(sender)
                        link_contact(db, phone)
                        now_iso = datetime.now().isoformat(timespec="seconds")
                        set_setting(db, f"wa_last_in:{phone}", now_iso)
                        set_setting(db, "wa_last_inbound_at", now_iso)
                        db.commit()
                        res = agent.handle_inbound(db, phone, kind, text, media, mime, filename, msg.get("id"))
                        cust = db.scalar(select(Customer).where(Customer.phone == phone))
                        if cust and not cust.name and names.get(sender):
                            cust.name = names[sender]
                            db.commit()
                        out.append({"from": phone, "outcome": res.get("outcome")})
                    except Exception as e:
                        db.rollback()
                        log.exception("webhook message failed: %s", e)
    try:
        deliver_pending(session_factory)
    except Exception as e:
        log.warning("delivery after webhook failed: %s", e)
    return out


# ------------------------------------------------------------------ inbox
def conversations(db: Session) -> list[dict]:
    last_rows = {}
    for m in db.scalars(select(Message).where(Message.id.in_(
            select(func.max(Message.id)).group_by(Message.phone)))):
        last_rows[m.phone] = m
    out = []
    for c in db.scalars(select(Customer)):
        m = last_rows.get(c.phone)
        out.append({"phone": c.phone, "pretty": pretty(c.phone), "name": c.name, "type": c.ctype,
                    "balance": c.balance, "credit_limit": c.credit_limit,
                    "last_text": re.sub(r"[*_~]", "", (m.text or (m.transcript and f"🎤 {m.transcript}") or
                                  {"audio": "Voice note", "image": "Photo"}.get(m.kind, "")))[:160] if m else "",
                    "last_at": m.created_at.isoformat() if m else None, "last_dir": m.direction if m else None,
                    "linked": is_linked(db, c.phone), "window_open": window_open(db, c.phone),
                    "ai_paused": ai_paused(db, c.phone),
                    # newly added customers (no messages yet) sort by when they were added, so they show on top
                    "sort_at": (m.created_at if m else c.created_at).isoformat() if (m or c.created_at) else ""})
    out.sort(key=lambda x: x["sort_at"], reverse=True)
    return out


def ensure_customer(db: Session, raw_phone: str, name: str | None = None) -> Customer:
    phone = validate_phone(raw_phone)
    c = db.scalar(select(Customer).where(Customer.phone == phone))
    if not c:
        c = Customer(phone=phone, name=(name or "").strip() or None, ctype="new")
        db.add(c)
        db.flush()
    elif name and not c.name:
        c.name = name.strip()
    return c
