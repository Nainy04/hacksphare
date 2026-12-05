"""Voice + image pipeline tests (Gemini mocked; media is real).
Run: python tests/test_media_inputs.py"""
import io, math, os, struct, sys, wave
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL", "sqlite:////tmp/sauda_media.db" if os.name != "nt" else "sqlite:///sauda_media_test.db")
for _k in ("WHATSAPP_PHONE_NUMBER_ID", "WHATSAPP_ACCESS_TOKEN", "WHATSAPP_VERIFY_TOKEN", "WHATSAPP_APP_SECRET"):
    os.environ[_k] = ""
os.environ["GEMINI_API_KEY"] = ""
from PIL import Image, ImageDraw
from fastapi.testclient import TestClient
from app.ai import gemini as G
from app.ai.schemas import ExtractedItem, Extraction
from app.main import app
from app.services import media as M
from app.services.roman_urdu import to_roman

fails = []
def check(name, cond, info=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  -> {info}"))
    if not cond: fails.append(name)

# ------------------------------------------------------------------ fixtures
def img_bytes(fmt="JPEG", size=(900, 1200), color=(250, 250, 245), text=True, exif_orientation=None):
    im = Image.new("RGB", size, color)
    if text:
        from PIL import ImageFont
        d = ImageDraw.Draw(im)
        fs = max(12, size[1] // 30)
        font = ImageFont.load_default(size=fs)
        for i, line in enumerate(["2 kg chawal", "1 darjan anday", "2 litre doodh", "1 kg cheeni", "2 kg aloo"]):
            d.text((size[0] // 15, size[1] // 15 + i * fs * 2), line, fill=(20, 20, 60), font=font)
        d.rectangle((40, 60, size[0] - 40, size[1] - 60), outline=(30, 30, 30), width=3)
    buf = io.BytesIO()
    kw = {}
    if exif_orientation:
        ex = im.getexif(); ex[0x0112] = exif_orientation; kw["exif"] = ex.tobytes()
    im.save(buf, fmt, **kw)
    return buf.getvalue()

def wav_bytes(seconds=2.0, freq=440, amp=9000, rate=16000):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        frames = b"".join(struct.pack("<h", int(amp * math.sin(2 * math.pi * freq * i / rate))) for i in range(int(seconds * rate)))
        w.writeframes(frames)
    return buf.getvalue()

# ------------------------------------------------------------------ mocked Gemini
CALLS, NEXT = [], []
def fake_extract(*, text, kind, media, mime, catalog_lines, context):
    CALLS.append({"kind": kind, "text": text, "mime": mime, "bytes": len(media) if media else 0})
    ex = NEXT.pop(0) if NEXT else Extraction(transcript=text or "", language="mixed", intent="other")
    return G.AIResult(ex, "fake-gemini", 100, 50, 0, 150, 42, [{"model": "fake-gemini", "ok": True}])
G.extract = fake_extract
G.is_configured = lambda: True

def item(name, q=None, unit=None, qt=None, conf=0.9, raw=None, sku=None):
    return ExtractedItem(raw_text=raw or f"{qt or q} {name}", item=name, quantity=q, unit=unit, quantity_text=qt, confidence=conf, catalog_sku=sku)

TARIQ, NEWC = "+92-300-5550192", "0333 4445566"

# ------------------------------------------------------------------ unit: images
p = M.prepare_image(img_bytes())
check("JPEG accepted and re-encoded", p.mime == "image/jpeg" and p.data[:3] == b"\xff\xd8\xff" and not p.blank, p)
check("PNG accepted", M.prepare_image(img_bytes("PNG")).original_format == "PNG")
check("WEBP accepted", M.prepare_image(img_bytes("WEBP")).original_format == "WEBP")
big = M.prepare_image(img_bytes(size=(4000, 3000)))
check("oversized photo resized to <= 1600 px", max(big.width, big.height) == 1600 and big.resized, (big.width, big.height))
rot = M.prepare_image(img_bytes(size=(800, 400), exif_orientation=6))
check("EXIF orientation applied (landscape file -> portrait)", (rot.width, rot.height) == (400, 800), (rot.width, rot.height))
check("blank image detected", M.prepare_image(img_bytes(text=False, color=(255, 255, 255))).blank)
check("small writing on white paper is NOT blank", not M.prepare_image(img_bytes(size=(3000, 4000))).blank)
for name, data, code in [("disguised text file", b"hello this is not an image" * 10, "not_image"),
                         ("GIF rejected", b"GIF89a" + b"\x00" * 200, "not_image"),
                         ("HEIC explained", b"\x00\x00\x00\x18ftypheic" + b"\x00" * 100, "heic"),
                         ("truncated JPEG", img_bytes()[:3000], "corrupt"),
                         ("empty file", b"", "empty")]:
    try:
        M.prepare_image(data); check(name, False, "accepted")
    except M.MediaError as e:
        check(f"{name} -> {e.code}", e.code == code, e.message)
try:
    M.prepare_image(img_bytes(size=(20, 20), text=False, color=(10, 200, 30))); check("tiny image rejected", False)
except M.MediaError as e:
    check("tiny image rejected", e.code == "too_small")

# ------------------------------------------------------------------ unit: audio
a = M.prepare_audio(wav_bytes(2.0))
check("WAV accepted with duration", a.mime == "audio/wav" and abs(a.duration_s - 2.0) < 0.05, a)
for name, data, code in [("silent WAV", wav_bytes(2.0, amp=0), "silent"), ("too short", wav_bytes(0.3), "too_short"),
                         ("too long", wav_bytes(125, amp=3000), "too_long"),
                         ("WebM explained", b"\x1aE\xdf\xa3" + b"\x00" * 500, "unsupported_audio"),
                         ("random bytes", os.urandom(800), "not_audio")]:
    try:
        M.prepare_audio(data); check(name, False, "accepted")
    except M.MediaError as e:
        check(f"{name} -> {e.code}", e.code == code, e.message)
check("OGG accepted (WhatsApp voice notes)", M.prepare_audio(b"OggS" + b"\x00" * 400).mime == "audio/ogg")

# ------------------------------------------------------------------ unit: Roman Urdu
check("spec example transliterated", to_roman("مجھے دو کلو آلو اور ایک کلو پیاز چاہیے") == "Mujhe do kilo aloo aur aik kilo piyaz chahiye",
      to_roman("مجھے دو کلو آلو اور ایک کلو پیاز چاہیے"))
check("mixed Urdu-English keeps English", to_roman("مجھے 2 kg sugar چاہیے") == "Mujhe 2 kg sugar chahiye", to_roman("مجھے 2 kg sugar چاہیے"))

# ------------------------------------------------------------------ API
with TestClient(app) as c:
    c.post("/api/admin/reset")

    def analyze(phone, data, fname="list.jpg"):
        return c.post("/api/inputs/analyze", data={"phone": phone}, files={"file": (fname, data, "application/octet-stream")})

    # grocery list photo, existing customer (history picks Super Kernel rice + Olper's milk)
    NEXT.append(Extraction(transcript="2 kg chawal\n1 darjan anday\n2 litre doodh\n1 kg cheeni\n2 kg aloo", language="roman_urdu",
                           intent="new_order", input_relevant=True, image_kind="grocery_list",
                           items=[item("chawal", 2, "kg", "2 kg"), item("anday", 1, "darjan", "1 darjan"),
                                  item("doodh", 2, "litre", "2 litre", refers=None) if False else item("doodh", 2, "litre", "2 litre"),
                                  item("cheeni", 1, "kg", "1 kg"), item("aloo", 2, "kg", "2 kg")]))
    r = analyze(TARIQ, img_bytes(size=(3000, 4000)))
    check("analyze grocery photo -> 200", r.status_code == 200, r.text)
    pv = r.json()
    by = {i["item"]: i for i in pv["items"]}
    check("model received a resized JPEG", CALLS[-1]["mime"] == "image/jpeg" and CALLS[-1]["bytes"] < 600_000, CALLS[-1])
    check("rice matched from customer's history", by["chawal"]["sku"] == "RICE-01" and by["chawal"]["line_total"] == 640, by["chawal"])
    check("1 darjan anday = 1 dozen eggs Rs 360", by["anday"]["sku"] == "EGG-01" and by["anday"]["qty"] == 1 and by["anday"]["line_total"] == 360, by["anday"])
    check("2 litre doodh -> 2 packs, flagged out of stock or choose", by["doodh"]["status"] in ("out_of_stock", "choose"), by["doodh"])
    check("aloo not invented (not in catalogue)", by["aloo"]["status"] == "not_in_catalog" and by["aloo"]["sku"] is None, by["aloo"])
    check("requires confirmation, nothing ordered yet", pv["requires_confirmation"] and c.get("/api/orders").json() == [], pv)
    check("processed photo served from the database", c.get(pv["media_url"]).headers["content-type"] == "image/jpeg")

    # confirm: customer swaps milk to Tarang and drops aloo
    items = [{"sku": "RICE-01", "qty": 2, "item": "chawal"}, {"sku": "EGG-01", "qty": 1, "item": "anday"},
             {"sku": "MILK-02", "qty": 2, "item": "doodh"}, {"sku": "SUG-01", "qty": 1, "item": "cheeni"}]
    r = c.post("/api/inputs/confirm", json={"analysis_id": pv["analysis_id"], "phone": TARIQ, "items": items})
    check("confirm -> 200", r.status_code == 200, r.text)
    out = r.json()
    o = c.get("/api/orders").json()[0]
    check("draft order waits for the customer's final yes", o["status"] == "pending_confirmation" and out["outcome"] == "awaiting customer confirmation", (o["status"], out["outcome"]))
    full = c.get(f"/api/orders/{o['id']}").json()
    check("lines exactly as confirmed (Tarang, no aloo)", sorted(l["sku"] for l in full["lines"] if l["active"]) == ["EGG-01", "MILK-02", "RICE-01", "SUG-01"], full["lines"])
    check("total 640+360+540+155 = 1695", o["total"] == 1695, o["total"])
    check("no second model call on confirm", len(CALLS) == 1, CALLS)
    check("confirm can't be replayed", c.post("/api/inputs/confirm", json={"analysis_id": pv["analysis_id"], "phone": TARIQ, "items": items}).status_code == 409)
    msgs = c.get(f"/api/chat/{TARIQ}/messages").json()["messages"]
    check("chat shows the photo the customer sent", any(m["kind"] == "image" and m["media_url"] for m in msgs))

    # irrelevant photo
    NEXT.append(Extraction(transcript="a dog on a sofa", language="english", intent="other", input_relevant=False, image_kind="unrelated"))
    r = analyze(NEWC, img_bytes(size=(1200, 900), color=(120, 90, 60)))
    pv = r.json()
    check("irrelevant photo: no items + spec message", not pv["relevant"] and pv["items"] == [] and "couldn't identify a grocery list" in pv["message"], pv)
    check("irrelevant photo can't be confirmed", c.post("/api/inputs/confirm", json={"analysis_id": pv["analysis_id"], "phone": NEWC, "items": [{"sku": "SUG-01", "qty": 1}]}).status_code == 422)

    # blank photo: rejected in code, no model call
    n = len(CALLS)
    pv = analyze(NEWC, img_bytes(text=False, color=(255, 255, 255))).json()
    check("blank photo rejected without a model call", not pv["relevant"] and len(CALLS) == n and pv["image_kind"] == "blank", pv)

    # bad files
    r = analyze(NEWC, b"MZ\x90\x00 not really a jpeg" * 20, "list.jpg")
    check("disguised file -> 415 with clear message", r.status_code == 415 and "photo" in r.json()["detail"], r.text)
    r = analyze(NEWC, img_bytes()[:4000])
    check("corrupted photo -> 422 'damaged'", r.status_code == 422 and "damaged" in r.json()["detail"], r.text)
    r = analyze(NEWC, b"\xff\xd8\xff" + b"\x00" * (16 * 1024 * 1024))
    check("oversized upload -> 413", r.status_code == 413, r.status_code)
    r = c.post("/api/inputs/analyze", data={"phone": "12345"}, files={"file": ("a.jpg", img_bytes(), "image/jpeg")})
    check("bad phone number rejected", r.status_code == 422 and "country code" in r.json()["detail"], r.text)

    # Urdu voice note: transcript in Urdu script, roman produced by code when the model doesn't give one
    NEXT.append(Extraction(transcript="مجھے دو کلو چاول اور ایک کلو چینی چاہیے", language="urdu", intent="new_order",
                           items=[item("chawal", 2, "kg", "دو کلو"), item("cheeni", 1, "kg", "ایک کلو")]))
    pv = analyze(NEWC, wav_bytes(3.0), "voice.wav").json()
    check("voice: Roman Urdu transcript", pv["transcript_roman"] == "Mujhe do kilo chawal aur aik kilo cheeni chahiye", pv.get("transcript_roman"))
    check("voice: model got 16-bit WAV", CALLS[-1]["kind"] == "audio" and CALLS[-1]["mime"] == "audio/wav")
    check("voice: 'chawal' ambiguous for new customer -> choose", {i["item"]: i["status"] for i in pv["items"]}.get("chawal") == "choose", pv["items"])
    # customer edits the text instead of the items
    NEXT.append(Extraction(transcript="Mujhe 3 kilo cheeni chahiye", language="roman_urdu", intent="new_order",
                           items=[item("cheeni", 3, "kg", "3 kilo")]))
    r = c.post("/api/inputs/confirm", json={"analysis_id": pv["analysis_id"], "phone": NEWC, "text": "Mujhe 3 kilo cheeni chahiye"})
    check("edited transcript is re-read as text", r.status_code == 200 and CALLS[-1]["kind"] == "text", (r.text, CALLS[-1]))
    o = c.get("/api/orders").json()[0]
    check("edited voice order -> 3 kg sugar Rs 465 awaiting yes", o["total"] == 465 and o["status"] == "pending_confirmation", o)

    r = analyze(NEWC, wav_bytes(2.0, amp=0), "voice.wav")
    check("silent recording -> clear message", r.status_code == 422 and "couldn't hear" in r.json()["detail"], r.text)

    # direct path (WhatsApp-style): unclear handwriting -> bot asks one question instead of guessing
    NEXT.append(Extraction(transcript="2 kg ch?wal", language="roman_urdu", intent="new_order", input_relevant=True, image_kind="grocery_list",
                           items=[item("chawal", 2, "kg", "2 kg", conf=0.3)]))
    r = c.post("/api/chat/send", data={"phone": TARIQ, "text": ""}, files={"file": ("p.jpg", img_bytes(), "image/jpeg")})
    check("unclear handwriting -> asks to confirm", r.json()["outcome"] == "asked low_confidence", r.json())
    NEXT.append(Extraction(transcript="selfie", language="english", intent="other", input_relevant=False, image_kind="unrelated"))
    r = c.post("/api/chat/send", data={"phone": "0345 1112223"}, files={"file": ("s.jpg", img_bytes(color=(200, 150, 120)), "image/jpeg")})
    check("WhatsApp-style irrelevant photo -> apology, no order", r.json()["outcome"] == "irrelevant image" and "grocery" in r.json()["replies"][0]["text"].lower(), r.json())

    # no AI key
    G.is_configured = lambda: False
    def down(**kw): raise G.AIUnavailable("GEMINI_API_KEY not set")
    G.extract = down
    r = analyze(NEWC, img_bytes())
    check("no Gemini key -> 503 that says what to set", r.status_code == 503 and "GEMINI_API_KEY" in r.json()["detail"], r.text)
    G.extract, G.is_configured = fake_extract, (lambda: True)

# ------------------------------------------------------------------ Gemini thinking-level fallback
class FakeModels:
    def __init__(self): self.levels = []
    def generate_content(self, model, contents, config):
        lvl = config.thinking_config.thinking_level if config.thinking_config else None
        lvl = getattr(lvl, "value", lvl)
        self.levels.append(str(lvl).lower() if lvl else None)
        if lvl and str(lvl).lower().endswith("minimal"):
            raise Exception("400 INVALID_ARGUMENT. Thinking level MINIMAL is not supported for this model.")
        class R:
            text = Extraction(transcript="x", language="english", intent="other").model_dump_json()
            parsed = None
            usage_metadata = None
        return R()
import importlib
G2 = importlib.reload(G)
from app import config as C
fm = FakeModels()
class FakeClient: models = fm
G2._client = FakeClient()
G2.config.GEMINI_API_KEY = "test"
C.GEMINI_THINKING_LEVEL = "minimal"
res = G2.extract(text="2 kg chawal", kind="text", media=None, mime=None, catalog_lines="", context="")
check("thinking level MINIMAL refused -> retried with LOW", fm.levels[:2] == ["minimal", "low"] and res.extraction.transcript == "x", fm.levels)
G2.extract(text="1 kg cheeni", kind="text", media=None, mime=None, catalog_lines="", context="")
check("working level remembered (no second probe)", fm.levels[2:] == ["low"], fm.levels)

print(f"\n{len(fails)} failed" + (": " + ", ".join(fails) if fails else " - voice & image pipeline passes"))
sys.exit(1 if fails else 0)
