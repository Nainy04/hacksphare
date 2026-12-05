"""WhatsApp integration tests with Meta's API mocked: validation, templates, outbox delivery, receipts,
friendly errors, AI pause, webhook signature. Run: python tests/test_whatsapp.py"""
import hashlib, hmac, json, os, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
os.environ["DATABASE_URL"] = "sqlite:////tmp/sauda_wa.db" if os.name != "nt" else "sqlite:///sauda_wa_test.db"
for _k in ("WHATSAPP_PHONE_NUMBER_ID", "WHATSAPP_ACCESS_TOKEN", "WHATSAPP_VERIFY_TOKEN", "WHATSAPP_APP_SECRET"):
    os.environ[_k] = ""   # tests never use real WhatsApp credentials from .env.whatsapp
os.environ["GEMINI_API_KEY"] = ""
import httpx
from fastapi.testclient import TestClient
from app.main import app

SENT, FAIL_NEXT = [], {}
real_request = httpx.request

class R:
    def __init__(self, code, data): self.status_code, self._d, self.content, self.text = code, data, b"x", json.dumps(data)
    def json(self): return self._d

def fake_request(method, url, **kw):
    if "graph.facebook.com" not in url:
        return real_request(method, url, **kw)
    if method == "GET":
        return R(200, {"display_phone_number": "+1 555 010 0000", "verified_name": "Sauda Test"})
    body = kw.get("json", {})
    if FAIL_NEXT.get("code"):
        code = FAIL_NEXT.pop("code")
        return R(400, {"error": {"code": code, "message": "fail"}})
    SENT.append(body)
    return R(200, {"messages": [{"id": f"wamid.out{len(SENT)}"}]})

httpx.request = fake_request
fails = []
def check(name, cond, info=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  -> {info}"))
    if not cond: fails.append(name)

def wait_for(fn, t=6):
    end = time.time() + t
    while time.time() < end:
        v = fn()
        if v: return v
        time.sleep(0.3)
    return fn()

with TestClient(app) as c:
    c.post("/api/admin/reset")
    for bad in ["12345", "0300123456", "051 1234567", "abc", "+92 51 1234567", "4155238886"]:
        r = c.post("/api/whatsapp/contacts", json={"phone": bad})
        check(f"rejects bad number '{bad}'", r.status_code == 422, r.text)
    r = c.post("/api/chat/send", data={"phone": "12345", "text": "hi"})
    check("simulator rejects bad number", r.status_code == 422, r.text)
    r = c.post("/api/whatsapp/contacts", json={"phone": "0300 7654321", "name": "Bilal"})
    check("accepts 0300 7654321 -> +92-300-7654321, no template when not connected",
          r.status_code == 200 and r.json()["phone"] == "+92-300-7654321" and r.json()["template"] is None, r.text)
    r = c.post("/api/whatsapp/owner-reply", json={"phone": "+92-300-7654321", "text": "Salam"})
    check("owner reply when not connected explains it stayed in Sauda", "isn't connected" in (r.json().get("note") or ""), r.text)

    r = c.post("/api/whatsapp/config", json={"phone_number_id": "my phone", "access_token": "x"})
    check("rejects non-numeric phone number ID", r.status_code == 400, r.text)
    r = c.post("/api/whatsapp/config", json={"phone_number_id": "1234567890", "access_token": "EAAG-test", "public_url": "http://bad"})
    check("rejects non-https public URL", r.status_code == 400, r.text)
    r = c.post("/api/whatsapp/config", json={"phone_number_id": "1234567890", "access_token": "EAAG-test"})
    st = r.json()
    check("connected after check", st["connected"] and st["display_phone"] == "+1 555 010 0000", st)
    check("random verify token generated", st["verify_token"].startswith("sauda-") and st["verify_token"] != "sauda-verify", st["verify_token"])
    v = c.get("/api/whatsapp/webhook", params={"hub.mode": "subscribe", "hub.verify_token": st["verify_token"], "hub.challenge": "42"})
    check("webhook verification echoes challenge", v.status_code == 200 and v.text == "42", v.text)
    check("wrong verify token refused", c.get("/api/whatsapp/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "x", "hub.challenge": "1"}).status_code == 403)

    SENT.clear()
    r = c.post("/api/whatsapp/contacts", json={"phone": "+92 333 1112233", "name": "Asad"})
    check("new contact queues welcome template", r.json()["template"] == "queued", r.text)
    tpl = wait_for(lambda: [s for s in SENT if s.get("type") == "template"])
    check("template sent to 923331112233", tpl and tpl[0]["to"] == "923331112233" and tpl[0]["template"]["name"] == "hello_world", SENT)

    # customer replies on WhatsApp -> AI answers -> outbox delivers it to the phone
    SENT.clear()
    payload = {"entry": [{"changes": [{"value": {"contacts": [{"wa_id": "923331112233", "profile": {"name": "Asad"}}],
               "messages": [{"from": "923331112233", "id": "wamid.in1", "type": "text", "text": {"body": "1 kg cheeni"}}]}}]}]}
    c.post("/api/whatsapp/webhook", json=payload)
    out = wait_for(lambda: [s for s in SENT if s.get("to") == "923331112233"])
    check("AI reply delivered to customer's WhatsApp", bool(out), SENT)
    check("quick replies sent as WhatsApp buttons", any(s.get("type") == "interactive" for s in out), out)
    msgs = c.get("/api/chat/+92-333-1112233/messages").json()
    check("window open after customer message", msgs["window_open"] is True, msgs)
    ai_msg = [m for m in msgs["messages"] if m["sender"] == "ai"][-1]
    check("delivery recorded as sent", ai_msg.get("delivery", {}).get("status") == "sent", ai_msg)
    # Meta receipts
    wa_id = "wamid.out%d" % len(SENT)
    c.post("/api/whatsapp/webhook", json={"entry": [{"changes": [{"value": {"statuses": [{"id": wa_id, "status": "read"}]}}]}]})
    time.sleep(0.6)
    msgs = c.get("/api/chat/+92-333-1112233/messages").json()
    check("read receipt updates status", any(m.get("delivery", {}).get("status") == "read" for m in msgs["messages"]), [m.get("delivery") for m in msgs["messages"]])
    # owner reply outside 24h window -> Meta 131047 -> friendly reason
    FAIL_NEXT["code"] = 131047
    c.post("/api/whatsapp/owner-reply", json={"phone": "+92-300-7654321", "text": "Aap ka order tayyar hai"})
    def failed():
        ms = c.get("/api/chat/+92-300-7654321/messages").json()["messages"]
        return [m for m in ms if m.get("delivery", {}).get("status") == "failed"]
    f = wait_for(failed)
    check("24h-window failure explained in plain words", f and "24 hours" in f[-1]["delivery"]["error"], f)
    # AI pause
    c.post("/api/whatsapp/ai", json={"phone": "+92-333-1112233", "paused": True})
    SENT.clear()
    payload["entry"][0]["changes"][0]["value"]["messages"][0].update({"id": "wamid.in2", "text": {"body": "2 kg chawal"}})
    c.post("/api/whatsapp/webhook", json=payload)
    time.sleep(2)
    check("AI paused: no automatic reply", not [s for s in SENT if s.get("to") == "923331112233"], SENT)
    conv = [x for x in c.get("/api/whatsapp/conversations").json() if x["phone"] == "+92-333-1112233"][0]
    check("conversation shows AI paused + linked", conv["ai_paused"] and conv["linked"], conv)
    # signature
    c.post("/api/whatsapp/config", json={"app_secret": "s3cret"})
    body = json.dumps({"entry": []}).encode()
    check("unsigned webhook refused when app secret set", c.post("/api/whatsapp/webhook", content=body, headers={"content-type": "application/json"}).status_code == 401)
    sig = "sha256=" + hmac.new(b"s3cret", body, hashlib.sha256).hexdigest()
    check("signed webhook accepted", c.post("/api/whatsapp/webhook", content=body, headers={"content-type": "application/json", "x-hub-signature-256": sig}).status_code == 200)

print(f"\n{len(fails)} failed" + (": " + ", ".join(fails) if fails else " - WhatsApp integration passes"))
sys.exit(1 if fails else 0)
