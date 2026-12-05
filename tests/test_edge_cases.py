"""Edge-case suite: units, memory, matching, pricing, credit, edits, risk, WhatsApp webhook. Run: python tests/test_edge_cases.py"""
import os, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
os.environ["DATABASE_URL"] = "sqlite:////tmp/sauda_edge.db" if os.name != "nt" else "sqlite:///sauda_edge_test.db"
for _k in ("WHATSAPP_PHONE_NUMBER_ID", "WHATSAPP_ACCESS_TOKEN", "WHATSAPP_VERIFY_TOKEN", "WHATSAPP_APP_SECRET"):
    os.environ[_k] = ""   # tests never use real WhatsApp credentials from .env.whatsapp
os.environ["GEMINI_API_KEY"] = os.environ.get("EDGE_USE_GEMINI_KEY", "")   # default: deterministic fallback path
from fastapi.testclient import TestClient
from app.main import app
from app.services.units import parse_quantity_text

T, NEW = "+92-300-5550192", "+92-321-0000001"
fails = []

def check(name, cond, info=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  -> {info}"))
    if not cond: fails.append(name)

def send(c, phone, text):
    r = c.post("/api/chat/send", data={"phone": phone, "text": text}); assert r.status_code == 200, r.text
    return r.json()

def last_order(c):
    return c.get("/api/orders").json()[0]

# ---- pure unit normalisation
for txt, q, u in [("dedh dozen", 1.5, "dozen"), ("2 paao", 0.5, "kg"), ("paao", 0.25, "kg"), ("sadhe teen kilo", 3.5, "kg"),
                  ("aadha kilo", 0.5, "kg"), ("dhai kg", 2.5, "kg"), ("1 darjan", 1, "dozen"), ("500 gram", 0.5, "kg"),
                  ("sawa do kilo", 2.25, "kg"), ("paune teen kilo", 2.75, "kg"), ("۲ کلو", 2, "kg")]:
    p = parse_quantity_text(txt)
    check(f"units '{txt}'", p.qty == q and p.unit == u, (p.qty, p.unit))

with TestClient(app) as c:
    c.post("/api/admin/reset")
    # memory + history ranking + substitute + local units
    r = send(c, T, "2 kg chawal, dedh dozen anday, aur wohi doodh jo pichli baar liya tha")
    check("history milk merged with substitute question", "Rs 20" in r["replies"][0]["text"] and "Tarang" in r["replies"][0]["text"], r["replies"][0]["text"])
    send(c, T, "haan"); r = send(c, T, "haan")
    o = last_order(c)
    check("order total 1450 (rice by history, 1.5 dozen eggs, Tarang)", o["total"] == 1450 and o["status"] == "confirmed", o)
    # edit before packing
    r = send(c, T, "Make the rice 5 kg and remove the eggs"); o = c.get(f"/api/orders/{o['id']}").json()
    check("edit -> v2 total 1870, eggs removed", o["version"] == 2 and o["total"] == 1870, (o["version"], o["total"]))
    eggs = [p for p in c.get("/api/products").json() if p["sku"] == "EGG-01"][0]
    check("eggs stock restored to 15", eggs["stock"] == 15, eggs["stock"])
    # unrealistic edit quantity blocked
    r = send(c, T, "make the rice 400 kg")
    check("edit sanity blocks 400 kg", "did you mean" in r["replies"][0]["text"].lower() or "matlab" in r["replies"][0]["text"].lower(), r["replies"][0]["text"])
    # packed -> owner decision, no silent edit
    c.post(f"/api/orders/{o['id']}/status", json={"status": "packed"})
    r = send(c, T, "Deliver tomorrow instead")
    o2 = c.get(f"/api/orders/{o['id']}").json()
    check("packed edit not applied silently", o2["version"] == 2 and r["outcome"].startswith("edit on packed"), r["outcome"])
    # sanity on new order
    r = send(c, T, "500 kg cheeni bhej dein")
    check("500 kg -> did you mean 5 kg", "5 kg" in r["replies"][0]["text"], r["replies"][0]["text"])
    r = send(c, T, "500 kg cheeni bhej dein")
    check("duplicate within 2 min ignored", r["outcome"] == "duplicate ignored", r["outcome"])
    send(c, T, "haan"); r = send(c, T, "haan")
    check("sugar 5 kg confirmed", "confirmed" in r["outcome"], r["outcome"])
    # bulk discount
    send(c, T, "12 kg cheeni"); r = send(c, T, "haan")
    o = last_order(c)
    check("bulk rule not applied below 25 kg (12 kg x 155 = 1860)", o["total"] == 1860, o["total"])
    send(c, T, "26 kg cheeni")
    r = send(c, T, "haan")
    o = last_order(c)
    check("bulk 26 kg x 148 = 3848", o["total"] == 3848, o["total"])
    # credit limit exceeded for existing customer
    r = send(c, T, "udhaar pe 20 kg chawal")
    check("credit over limit -> owner approval", "owner" in r["replies"][0]["text"].lower(), r["replies"][-1]["text"])
    # new number credit request
    r = send(c, NEW, "mujhe Rs 18,000 ka saman udhaar pe chahiye")
    check("new number credit -> owner queue", r["outcome"] == "credit request queued", r["outcome"])
    # complaint
    r = send(c, T, "Kal wale anday kharab niklay thay")
    check("complaint routed", r["outcome"] == "routed to owner: complaint", r["outcome"])
    # unit conflict + ambiguous product for a new customer, answered with numbers
    r = send(c, "+92-345-1112223", "2 anday aur 1 kg chawal")
    check("unit conflict asked first", r["outcome"] == "asked unit_conflict", r["outcome"])
    r = send(c, "+92-345-1112223", "2")
    check("ambiguous rice asked (prices differ)", r["outcome"] == "asked choose_product", r["outcome"])
    r = send(c, "+92-345-1112223", "1")
    o = last_order(c)
    check("2 dozen eggs + 1 kg basmati = 1040", o["total"] == 1040, o["total"])
    # unknown item
    r = send(c, "+92-345-1112224", "2 kg aam")
    check("unknown item handled without crash", r["outcome"] in ("not understood", "empty order", "routed to owner: out_of_scope"), r["outcome"])
    # repeat last order
    r = send(c, T, "same as last time")
    check("'same as last time' asks confirmation", "Pichli dafa" in r["replies"][0]["text"] or "Last time" in r["replies"][0]["text"], r["replies"][0]["text"])
    r = send(c, T, "cancel")
    check("cancel works", "cancel" in r["outcome"], r["outcome"])
    # owner correction learns
    send(c, "+92-345-9990001", "1 kg chawal"); r = send(c, "+92-345-9990001", "2")
    o = last_order(c); line = c.get(f"/api/orders/{o['id']}").json()["lines"][0]
    c.post(f"/api/orders/{o['id']}/lines/{line['id']}/correct", json={"sku": "RICE-01"})
    send(c, "+92-345-9990001", "Confirm")
    r = send(c, "+92-345-9990001", "1 kg chawal")
    check("owner correction used next time (no rice question)", r["outcome"] != "asked choose_product", r["outcome"])
    # decisions: approve packed edit and credit
    decs = c.get("/api/decisions").json()
    pk = [d for d in decs if d["type"] == "packed_edit"][0]
    res = c.post(f"/api/decisions/{pk['id']}/resolve", json={"action": "approve"}).json()
    check("owner approves packed edit -> new version", "applied as v" in res["result"], res)
    # exports
    check("stock xlsx", c.get("/api/export/stock.xlsx").status_code == 200)
    check("ledger xlsx", c.get("/api/export/ledger.xlsx").status_code == 200)
    pdf = c.get(f"/api/orders/{pk['order_id']}/invoice.pdf?version=3")
    check("invoice v3 pdf", pdf.status_code == 200 and pdf.content[:4] == b"%PDF", pdf.status_code)
    # WhatsApp webhook: returns instantly, processes in background, idempotent on message id
    payload = {"entry": [{"changes": [{"value": {"contacts": [{"wa_id": "923331112233", "profile": {"name": "Asad"}}],
               "messages": [{"from": "923331112233", "id": "wamid.TEST1", "type": "text", "text": {"body": "1 kg cheeni"}}]}}]}]}
    t0 = time.time(); w = c.post("/api/whatsapp/webhook", json=payload)
    check("webhook answers 200", w.status_code == 200, w.text)
    c.post("/api/whatsapp/webhook", json=payload)   # Meta retry of the same message
    msgs = c.get("/api/chat/+923331112233/messages").json()["messages"]
    ins = [m for m in msgs if m["direction"] == "in"]
    check("webhook message processed once (idempotent)", len(ins) == 1, len(ins))
    check("webhook reply generated", any(m["direction"] == "out" for m in msgs), msgs)
    r = c.post("/api/whatsapp/owner-reply", json={"phone": "+923331112233", "text": "Ji, 10 minute mein bhej raha hoon"})
    check("owner reply stored", r.status_code == 200, r.text)
    h = c.get("/api/health").json()
    check("health exposes AI status", "ai" in h, h)

print(f"\n{len(fails)} failed" + (": " + ", ".join(fails) if fails else " - all edge cases pass"))
sys.exit(1 if fails else 0)
