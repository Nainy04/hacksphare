# Sauda (سودا): agentic WhatsApp ordering and shop control for a kiryana store

**HackSphere Round 2, GDG on Campus COMSATS University Attock.**

Customers send messy orders on WhatsApp as text, voice notes or photos of handwritten lists, in Urdu, English
or Roman Urdu. Sauda turns each one into a priced, stock-checked order. It asks **one clear question at a
time** and never guesses on anything that affects money. The owner runs the shop from one dashboard: a live
order board, decisions approved with one tap, stock, the credit ledger (khata) and invoices.

> **Gemini understands the language. Code does the math.**
> Gemini (`gemini-4-hydrogen` by default) transcribes, reads images, detects the language and extracts structured JSON.
> Stock, prices, bulk discounts, credit limits, risk rules and the order state machine are plain Python.
> An order becomes final only in `orders.confirm()`, after an explicit customer "yes" or an owner approval.

---

## Quick start

```bash
pip install -r requirements.txt
cp .env.example .env            # Windows: copy .env.example .env
# put your key in .env:  GEMINI_API_KEY=...
python run.py                   # open http://localhost:8000
```

* The built dashboard is included in `frontend/dist`, so Node.js is **not** needed to run the app.
* You can also set or change the Gemini key and model from the **AI settings** window in the dashboard.
* With no key the app still works for text messages. It uses a clearly labelled **rule fallback**: the trace
  shows `fallback_rules` and zero tokens. Photos need Gemini. Voice notes need Gemini, or the optional local
  Whisper model (`pip install -r requirements-voice.txt`). The app tells the customer plainly when it can't read one.

To change the UI: `cd frontend && npm install && npm run dev` (port 5173, sends `/api` to port 8000), then `npm run build`.

### Tests

```bash
python tests/test_scenarios.py     # the brief's judging sequence, end to end
python tests/test_edge_cases.py    # 41 edge-case checks (units, memory, pricing, credit, risk, edits, webhook)
python tests/test_whatsapp.py      # 27 WhatsApp checks with Meta mocked (validation, templates, delivery, receipts, AI switch, signatures)
python tests/test_media_inputs.py  # 55 voice & photo checks with Gemini mocked (validation, relevance, review, confirm, thinking fallback)
```

---

## Dashboard

| Page | What it does |
|---|---|
| **Today** | Live order board (Clarifying, Approval, Confirmed, Packed, Delivered), *Needs your decision*, sales today, low stock, and the live agent pipeline for the last message |
| **Messages** | Every customer chat, like Apple Messages: read conversations, reply as the shop (delivered to their WhatsApp), switch AI replies off per chat, start a new chat with a validated number, or *Test as customer* to try the AI |
| **Orders** | Search and filter orders. The order drawer: lines, *correct item* (the bot learns), invoice versions with highlighted changes, PDF (English/Urdu), WhatsApp text, pack/deliver/cancel |
| **Stock & Rates** | Stock levels, today's price override, stock-sheet export (.xlsx) |
| **Customers** | Profile, usual items, learned corrections, orders, khata entries, record a payment |
| **Khata** | Daily sales, sales by hour, credit ledger, sales & credit ledger export (.xlsx) |
| **AI Activity** | Per message: input, transcript, extracted JSON, every pipeline step with timing, risk flags, model and real token counts |
| **Import Data** | Catalog CSV, stock CSV, customer records (JSON/CSV), message batches (JSONL); reset to the files in `data/` |

## Voice notes and photos

Both go through the **same** pipeline as text: one extraction, the same catalog matching, the same pricing,
stock and risk rules, and the same order and cart. **Nothing is ordered until someone confirms.**

```
voice:  mic → permission → record (max 60 s, live level + timer) → 16 kHz WAV in the browser → upload
        → size/format/duration/silence checks → Gemini hears it (or local Whisper) → language detected
        → Urdu script written as Roman Urdu (not translated) → items → review panel → "Confirm and add to cart"
photo:  pick / camera / drag-drop → type, size and real-image checks → EXIF rotation, resize ≤1600 px, JPEG
        → upload with progress → blank check → Gemini reads it and first decides "is this a grocery list?"
        → items with quantities and units → review panel → edit / remove / add → "Confirm and add to cart"
```

**The review panel** (Messages → *Test as customer*): shows the editable Roman Urdu transcript (with the Urdu
original), or the text read from the photo, and every detected item with a quantity stepper, its unit, its price,
a remove button and the customer's own words. Items get a badge when they need attention: *Choose one*,
*Not sold here*, *Add quantity*, *Out of stock*, *Unclear, please check*. Words the model couldn't read are
listed, never guessed. Confirming does **not** call the model again: the reviewed items go straight into the
normal order flow, which then asks the usual final "Confirm?".

**Not a grocery list?** A selfie, a screenshot or a blank page gets exactly:
*"Sorry, I couldn't identify a grocery list or grocery items in this image. Please upload a picture of your
shopping list or tell me what you need."* (and the Roman Urdu version on WhatsApp). Nothing is added.

**Clear errors**, never a silent failure: microphone blocked or missing, recording too short or silent, file too
big (photos 15 MB, voice 8 MB, recordings 60 s), not really an image, HEIC from an iPhone (asks for JPG), damaged
file, AI not configured (names `GEMINI_API_KEY`), AI too slow (offers *Try again*). Every failure is in the trace.

**On WhatsApp** the same checks run on voice notes and photos sent to the shop number. The customer gets the
priced order with *Confirm / Change* buttons, or the same plain-language error.

**Local speech-to-text (optional).** `pip install -r requirements-voice.txt` adds faster-whisper (`tiny`, CPU,
int8, loaded only on first use). With `STT_ENGINE=auto` it's used only when Gemini is down; `STT_ENGINE=whisper`
always transcribes locally first. It isn't installed on Vercel: the model is too big for a serverless function,
and Gemini already hears audio there.

## WhatsApp integration (Meta WhatsApp Cloud API)

**How it works**

```
Customer's phone ──WhatsApp──> Meta ──webhook──> /api/whatsapp/webhook ──> agent (Gemini + rules) ──> DB
        ^                                                                                        │
        └──────────── Meta Cloud API <── outbox worker (AI replies, owner replies, invoices) <────┘
```

* Customers message the shop's WhatsApp number from their own phones. Text, voice notes, list photos and
  button taps all reach the agent.
* The webhook answers Meta immediately and processes the message in a worker thread, so a slow model call
  never freezes the dashboard. Meta's repeat deliveries are ignored, because processing is keyed on the WhatsApp message ID.
* One **outbox worker** delivers every outgoing message to the customer's WhatsApp: AI replies (as tap buttons
  when the labels fit), the owner's **Reply as Shop** messages, approval and rejection messages, packed/delivered
  notices, and **invoice PDFs**.
* Each customer appears in the dashboard chat, so the owner can read the conversation and talk to them directly.

**Setup**

1. **Credentials.** Put them in `.env.whatsapp` in the project folder (git-ignored, never committed):
   ```
   WHATSAPP_PHONE_NUMBER_ID=...      # Meta → WhatsApp → API Setup (a long number, not your phone number)
   WHATSAPP_ACCESS_TOKEN=EAA...      # temporary tokens expire after 24 h; use a System User token for real use
   WHATSAPP_VERIFY_TOKEN=...         # any string; must match what you type in Meta's webhook form
   WHATSAPP_APP_SECRET=...           # optional; Sauda then rejects webhook calls without a valid signature
   WHATSAPP_API_VERSION=v25.0
   ```
   You can also enter them in **Messages → settings (gear)**. Values entered there override the file.
2. **Make the app public.** Run `cloudflared tunnel --url http://localhost:8000` (or `ngrok http 8000`). Paste the `https://…` address into **Messages → settings → Public address** (or `PUBLIC_BASE_URL` in `.env`).
3. **Webhook in Meta.** Go to WhatsApp → Configuration → Webhook. Paste the **Callback URL** and **Verify token** shown in Sauda's settings, click *Verify and save*, then subscribe to **messages**.
4. **Test recipients (free test number only).** In API Setup → *To*, add and verify every phone you will use (up to 5).
5. **Start chatting.**
   * A customer messages the business number → the AI replies on their phone.
   * You start a chat from **Messages → pencil** → Sauda sends the approved welcome template (default `hello_world`) → once the customer replies, you and the AI can chat freely for 24 hours.

The settings sheet shows a live checklist: business number and token, public address reachable, webhook verified by Meta, last message received, Gemini.

**Why a message didn't arrive.** Each bubble shows *Sent / Delivered / Read*, or *Not delivered* with the reason in plain words. The common ones:

| Reason shown | Fix |
|---|---|
| Number isn't on your Meta test recipients list | Add it under API Setup → *To* and verify it |
| Only allowed within 24 hours of the customer's last message | Send the welcome message first, wait for their reply |
| Access token invalid or expired | Generate a new token and save it |
| Template doesn't exist / not approved in this language | Check name and language in WhatsApp Manager → Templates |

**Phone numbers** are validated everywhere (chat, new contacts, customers). Accepted: Pakistani mobiles in any common form (`0300 1234567`, `+92 300 1234567`, `92300…`, `0092…`) and international numbers with `+` and the country code. Landlines, short numbers, letters and numbers without a country code are rejected with a clear message.

**AI replies switch.** Turn it off in a chat when you want to handle that customer yourself. Their messages still arrive and are logged, but the AI won't answer until you turn it back on.

## Deploy on Vercel (Services)

`vercel.json` deploys the repo as **one Vercel project with two services** on one domain:

| Service | Root | What it is | Public path |
|---|---|---|---|
| `app` | `.` | FastAPI backend, entrypoint `asgi.py` (`asgi:app`) | `/api/*` |
| `frontend` | `frontend/` | Vite + React dashboard (static build) | everything else (`/`) |

The dashboard calls the API with relative `/api/...` URLs from the browser. Both services share one domain, so there's no CORS and no service-to-service call. That's why there are **no bindings**: the frontend has no server code to use one, and the backend never calls the frontend. The backend receives the full path (`/api/orders`), which matches its routes.

**Steps**
1. Import the GitHub repo in Vercel. It reads `vercel.json` and builds both services.
2. **Database:** add a Postgres database from the Vercel Marketplace (e.g. Neon). It sets `DATABASE_URL` / `POSTGRES_URL`, which Sauda picks up automatically. Tables and the seed catalog are created on first start. Without Postgres the app falls back to SQLite in `/tmp`, which is wiped whenever an instance recycles.
3. **Environment variables** (Project → Settings → Environment Variables):
   * `GEMINI_API_KEY`, optional `GEMINI_MODEL`
   * `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_VERIFY_TOKEN`, `WHATSAPP_APP_SECRET`, `WHATSAPP_API_VERSION`
   * optional `PUBLIC_BASE_URL`; by default it uses your production domain (`VERCEL_PROJECT_PRODUCTION_URL`)
4. **Meta webhook:** set the callback URL to `https://<your-domain>/api/whatsapp/webhook`. No tunnel is needed on Vercel.

**How the app adapts on Vercel** (it detects the `VERCEL` environment variable):
* Files go to `/tmp` (the bundle is read-only). Uploaded voice notes and photos are processed immediately but aren't kept long-term; use Vercel Blob if you need them permanently.
* There are no background threads. WhatsApp messages are sent inside the request that created them, and each message is claimed in the database first, so it is never sent twice. Meta webhooks are processed before the 200 response; Meta's retries are de-duplicated by message ID.
* The FastAPI app doesn't serve the dashboard there; the `frontend` service does.
* AI settings changed in the dashboard apply to the current instance only. Use environment variables for permanent values.
* Preview deployments are behind Vercel Authentication by default, so point Meta's webhook at production.

**Locally**, `python run.py` works as before (one process serving the API and the built dashboard). `vercel dev` runs both services the way Vercel does.

## Architecture

```
React + Vite + Tailwind + TanStack Query  ──REST──>  FastAPI (modular monolith)
                                                       │
                                                       ├─ ai/gemini.py        ONLY module that calls Gemini (budget, retries, circuit breaker)
                                                       ├─ ai/prompts.py       prompts, kept out of business logic
                                                       ├─ ai/schemas.py       Pydantic contracts for every model response
                                                       ├─ ai/fallback.py      labelled rule parser used only when Gemini is unavailable
                                                       ├─ services/agent.py   workflow orchestrator + conversation state machine
                                                       ├─ services/units.py   dedh / paao / darjan … (deterministic)
                                                       ├─ services/matcher.py fuzzy + purchase history + learned owner corrections
                                                       ├─ services/pricing.py daily price, bulk rules, per-piece price, substitutes
                                                       ├─ services/risk.py    quantity sanity, duplicates, credit rules
                                                       ├─ services/orders.py  state transitions, stock movements, revisions, ledger
                                                       ├─ services/outputs.py PDF invoice (EN/UR), WhatsApp text, XLSX exports
                                                       └─ services/whatsapp.py Meta webhook, receipts, templates, outbox delivery
                                                       ├─ services/phone.py   phone validation and normalisation
                                                       ├─ services/media.py   photo/audio checks: real content, rotation, resize, limits
                                                       ├─ services/inputs.py  voice/photo read → review → confirm (no order before confirm)
                                                       ├─ services/speech.py  optional local Whisper (lazy-loaded)
                                                       ├─ services/roman_urdu.py Urdu script → Roman Urdu, language detection
                                                       SQLAlchemy → SQLite (set DATABASE_URL for PostgreSQL)
```

### Pipeline for every message
`input → dedupe → understand (Gemini) → normalise units → customer memory → match → stock → price → risk → decide → reply`

Each step is written to the trace with its timing. Specifically:
* **One Gemini call per message.** The prompt gets the catalog and the *structured* conversation state (pending
  question, current order, last order), never the raw chat history, so an old message cannot corrupt a new order.
* **Short answers are resolved in code.** Replies to a pending question ("haan", "2", a tapped button) need no model call.
* **Structured output.** `response_schema=Extraction` (Pydantic), then validated again; malformed JSON is retried.
* **Speed and resilience.** Each message waits at most `AI_BUDGET_S` (16 s) for the model, and thinking is set
  to "low". If a model rejects that thinking level, the next level is tried at once and remembered.
  Part of the time budget is always kept for the fallback model. A bad key or unknown model is not retried. Timeouts and 429/5xx errors get one quick retry,
  then the fallback model. After a failure the model is skipped for `AI_COOLDOWN_S` (30 s), so customers get
  an instant rule-based reply instead of waiting.
* **Honest token counts.** They come from the API's `usage_metadata` and are never invented.

### Order state machine
`pending_clarification → pending_confirmation → confirmed → packed → delivered`, plus `pending_owner_approval`
and `cancelled`. Allowed transitions are whitelisted in `orders.TRANSITIONS`. Stock is deducted and credit is
posted **only** in `confirm()`.

### One question at a time
Each order line keeps a list of unresolved issues, and `next_question()` asks only the first one, by priority:
choose product → quantity → unit conflict → quantity sanity → "same as last time?" → low confidence → stock
(substitute or partial). When a remembered item is out of stock, the history check and the substitute offer are
merged into a single question. When nothing is left, the bot shows the priced order and asks for confirmation.

---

## Edge-case rules (all in code)

| Case | Rule |
|---|---|
| Local units | `dedh`=1.5, `dhai`=2.5, `sawa X`=X+¼, `paune X`=X−¼, `sadhe X`=X+½, `aadha`=½, `paao`=250 g, `darjan`=12, Urdu digits. Gemini keeps the raw words in `quantity_text`; `units.py` parses them |
| "Same as last time" / "the usual" | Whole order: copy the last order and ask "Last time: … Same?". One item ("wohi doodh jo pichli baar liya tha"): take the product and quantity from the last order and confirm |
| Ambiguous item ("chawal") | The customer bought one before → pick it. The owner corrected it before → pick it. Prices differ → ask. Same price → pick it (no money impact) |
| Out of stock | Offer an in-stock product from the same alias group with the exact difference ("Tarang is Rs 20 cheaper"). Partial stock → offer what is available |
| Prices | Bulk price at or above the threshold; today's price override beats the list price; eggs: whole dozens at the dozen rate, loose eggs at Rs/egg |
| Price inquiry | "chawal ka rate kya hai" → current rates from the catalog, nothing invented |
| Credit | A new number asking for credit, or balance + order above the limit → owner approval. Approving confirms the order and posts it to the khata |
| Quantity sanity | Household limits per unit (kg 40, pack 30, dozen 10 …), wholesale ×15. Suggests ÷100 or ÷10: "That is 500 kg, did you mean 5 kg?" Applies to edits too |
| Unit conflict | "2 anday" for a per-dozen item → "2 pieces (Rs 60) or 2 dozen (Rs 720)?"; kg for a pack item → ask |
| Duplicate | Same text or media from the same number within 120 s, or the same items and quantities within 120 s → ignored, the customer is told, the owner sees it (one tap to treat it as a new order) |
| Edit before packing | Only the affected lines change; stock moves by the difference; the khata is adjusted; revision v2 with highlighted changes is sent (WhatsApp text + PDF) |
| Edit after packing | **No silent edit.** The owner gets a "packed order change" decision; approving applies it as a new version |
| Complaint / question / price dispute | Routed to the owner queue; the customer gets an acknowledgement; the owner can reply from the card |
| Owner correction | Fix a line's item in the order drawer → stock, khata and revision are updated and the phrase is learned (for that customer and globally) |

## Failure modes
* **Gemini down or slow:** latency budget → one retry → fallback model → labelled rule parser for text; an honest message for voice and images.
* **Stock changes between the question and the "yes":** `confirm()` checks again and asks again.
* **Double click or network retry:** `client_msg_id` / the WhatsApp message ID make message processing idempotent.
* **WhatsApp send fails** (outside the 24-hour window, expired token): the message stays in the dashboard chat;
  the error is logged and shown by `GET /api/whatsapp/delivery`.

---

## Configuration (`.env`)

| Variable | Default | Purpose |
|---|---|---|
| `GEMINI_API_KEY` | | Google AI Studio key |
| `GEMINI_MODEL` | `gemini-4-hydrogen` | Primary model |
| `GEMINI_FALLBACK_MODEL` | `gemini-3.5-flash,gemini-3.6-flash` | Backup models, tried in order if the primary fails. Retired 2.x names are ignored |
| `AI_BUDGET_S` | `16` | Max seconds a text message waits for the model (×1.8 for voice and images) |
| `GEMINI_TIMEOUT_S` | `12` | Per-call timeout (capped at 15) |
| `GEMINI_FAST_THINKING` | `low` | Thinking level. If a model rejects it, the app moves to the next level automatically |
| `AI_COOLDOWN_S` | `30` | Skip the model this long after a failure |
| `STT_ENGINE` | `auto` | `auto`: Gemini hears voice notes, local Whisper only if Gemini is down. `whisper`: local first. `gemini`: never local |
| `WHISPER_MODEL` | `tiny` | faster-whisper model size (only with `requirements-voice.txt`) |
| `PUBLIC_BASE_URL` | | Public https address (tunnel) for the WhatsApp webhook and invoice PDFs |
| `WHATSAPP_*` (in `.env.whatsapp`) | | Phone number ID, access token, verify token, app secret, API version |
| `DATABASE_URL` | SQLite in `backend/storage` | e.g. `postgresql+psycopg://user:pass@host/sauda` |
| `DUPLICATE_WINDOW_S` | `120` | Duplicate-message window |
| `NEW_CUSTOMER_CREDIT_THRESHOLD` | `5000` | Credit amount marked high-risk for new numbers |
| `SHOP_NAME`, `SHOP_NAME_UR` | | Name on invoices and WhatsApp messages |

## Data files (nothing is hard-coded)
* `data/catalog.csv`: SKU, Item Name, Urdu Name, Aliases, Unit, Unit Price, Bulk Rule (`10+ kg: Rs 300/kg`), Stock (`45 kg`)
* `data/customers.json`: phone, name, type, credit limit, balance, past orders
* `data/sample_messages.jsonl`: practice inputs, available from the bulb button in the chat

At judging, load the new catalog, stock and customer files in **Import Data**.

## API (main endpoints)

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/chat/send` | Message from the simulator (phone, text, file) |
| POST | `/api/inputs/analyze` | Read a voice note or photo (form: `phone`, `file`; the type is detected from the bytes). Returns transcript, items and an `analysis_id`. Orders nothing |
| POST | `/api/inputs/confirm` | Confirm a reviewed read (`analysis_id`, edited `items` or corrected `text`) into the normal order flow |
| GET | `/api/media/{name}` | Stored voice note or photo |
| POST | `/api/whatsapp/webhook` | Meta webhook (GET verifies it) |
| POST | `/api/whatsapp/owner-reply` | Owner messages a customer |
| POST | `/api/whatsapp/contacts`, `/api/whatsapp/template` | Start a chat (validated number) and send the welcome template |
| POST | `/api/whatsapp/ai` | Turn AI replies on/off for one chat |
| GET | `/api/whatsapp/conversations` | Inbox with last message, 24-hour window and AI state |
| POST | `/api/whatsapp/config`, `/api/whatsapp/check` | Save and test the WhatsApp setup |
| GET | `/api/orders/{id}` | Order with lines, revisions and WhatsApp text |
| POST | `/api/orders/{id}/status` | Pack, deliver, cancel |
| POST | `/api/orders/{id}/lines/{line}/correct` | Owner correction (learned) |
| GET | `/api/orders/{id}/invoice.pdf?version=` | Bilingual PDF invoice |
| GET / POST | `/api/decisions`, `/api/decisions/{id}/resolve` | Owner decision queue |
| GET | `/api/traces/{id}` | Full pipeline trace |
| GET | `/api/export/stock.xlsx`, `/api/export/ledger.xlsx` | Exports |
| POST | `/api/import/{catalog,stock,customers,messages}` | Data import |
| GET | `/api/health` | Status, including AI cooldown and last error |

## Judging-day checklist
1. Load the judges' files in **Import Data**.
2. Check the sidebar shows WhatsApp and AI as connected (green). Send a test message and confirm AI Activity says **Gemini**.
3. Demo: a real phone (or *Test as customer*) → Today board → decision queue → order drawer (v2 PDF) → exports → AI Activity.
4. `git status` must be clean and `git log -1` must match the submitted hash.
