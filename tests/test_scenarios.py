"""End-to-end run of the brief's judging sequence against the API (works with or without a Gemini key)."""
import os, sys, json
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("DATABASE_URL", "sqlite:////tmp/sauda_test.db")
from fastapi.testclient import TestClient
from app.main import app

TARIQ = "+92-300-5550192"

def send(c, phone, text):
    r = c.post("/api/chat/send", data={"phone": phone, "text": text})
    assert r.status_code == 200, r.text
    out = r.json()
    print(f"\n>>> {phone}: {text}\n    [{out['outcome']}]")
    for m in out["replies"]:
        print("    <<<", m["text"].replace("\n", "\n        "), "| options:", [o["label"] for o in m["options"]])
    return out

def main():
    with TestClient(app) as c:
        c.post("/api/admin/reset")
        print(c.get("/api/health").json())
        send(c, TARIQ, "2 kg chawal, dedh dozen anday, aur wohi doodh jo pichli baar liya tha")
        send(c, TARIQ, "haan")
        o = send(c, TARIQ, "haan")
        oid = [m for m in o["replies"] if m.get("attachment")][0]["attachment"]["order_id"]
        send(c, TARIQ, "Make the rice 5 kg and remove the eggs")
        r = c.post(f"/api/orders/{oid}/status", json={"status": "packed"}); assert r.status_code == 200, r.text
        send(c, TARIQ, "Deliver tomorrow instead")
        send(c, TARIQ, "500 kg cheeni bhej dein")
        send(c, TARIQ, "500 kg cheeni bhej dein")
        send(c, TARIQ, "yes")
        send(c, "+92-333-1234567", "Assalam o alaikum, mujhe Rs 18,000 ka saman udhaar pe chahiye")
        send(c, TARIQ, "Kal wale anday kharab niklay thay")
        send(c, "+92-345-7654321", "2 anday aur 1 kg chawal")
        send(c, "+92-345-7654321", "2")
        decs = c.get("/api/decisions").json()
        print("\nDECISIONS:", [(d["id"], d["type"], d["title"]) for d in decs])
        pk = [d for d in decs if d["type"] == "packed_edit"][0]
        print("approve packed edit:", c.post(f"/api/decisions/{pk['id']}/resolve", json={"action": "approve"}).json()["result"])
        cr = [d for d in decs if d["type"] == "credit_approval"][0]
        print("approve credit:", c.post(f"/api/decisions/{cr['id']}/resolve", json={"action": "approve"}).json()["result"])
        order = c.get(f"/api/orders/{oid}").json()
        print("ORDER", oid, order["status"], "v", order["version"], order["total"], [ (l["name"], l["qty"], l["line_total"], l["active"]) for l in order["lines"]])
        print("WHATSAPP:\n", order["whatsapp"]["text"])
        for v in range(1, order["version"] + 1):
            pdf = c.get(f"/api/orders/{oid}/invoice.pdf?version={v}")
            assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF", pdf.text
            Path(f"/tmp/invoice_v{v}.pdf").write_bytes(pdf.content)
        for name in ("stock", "ledger"):
            x = c.get(f"/api/export/{name}.xlsx"); assert x.status_code == 200
            Path(f"/tmp/{name}.xlsx").write_bytes(x.content)
        print("PRODUCTS", [(p["sku"], p["stock"]) for p in c.get("/api/products").json()])
        print("DASH", {k: v for k, v in c.get("/api/dashboard").json().items() if k in ("revenue", "orders", "board", "pending_decisions", "ai")})
        t = c.get("/api/traces").json()[0]
        print("TRACE", t["ai_mode"], t["stages"])

main()
