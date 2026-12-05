"""Central configuration. Every value can be overridden with an environment variable (see .env.example)."""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")
load_dotenv(ROOT / ".env.whatsapp")   # WhatsApp Cloud API secrets (git-ignored)

# Running as a Vercel Function: the bundle is read-only, only /tmp is writable, instances are short-lived.
ON_VERCEL = bool(os.getenv("VERCEL"))

BACKEND_DIR = ROOT / "backend"
DATA_DIR = Path(os.getenv("SAUDA_DATA_DIR", ROOT / "data"))
STORAGE_DIR = Path("/tmp/sauda") if ON_VERCEL else BACKEND_DIR / "storage"
UPLOAD_DIR = STORAGE_DIR / "uploads"
FONT_DIR = Path(__file__).resolve().parent / "fonts"
FRONTEND_DIST = ROOT / "frontend" / "dist"

UPLOAD_DIR.mkdir(parents=True, exist_ok=True)



def _database_url() -> str:
    """DATABASE_URL (or POSTGRES_URL from Vercel's Postgres/Neon integration); SQLite file otherwise.
    On Vercel, SQLite lives in /tmp and is lost when the instance recycles - use Postgres there."""
    url = (os.getenv("DATABASE_URL") or os.getenv("POSTGRES_URL") or "").strip()
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            url = "postgresql+psycopg://" + url[len(prefix):]
    return url or f"sqlite:///{STORAGE_DIR / 'sauda.db'}"


DATABASE_URL = _database_url()
EPHEMERAL_DB = ON_VERCEL and DATABASE_URL.startswith("sqlite")

# ---- Gemini -------------------------------------------------------------
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or ""
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-4-hydrogen")
# Backup models, tried in order when the main one fails (comma-separated). Retired names are replaced.
DEFAULT_FALLBACK_MODELS = "gemini-3.5-flash,gemini-3.6-flash"
RETIRED_MODELS = {"gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.0-flash", "gemini-2.0-flash-lite",
                  "gemini-1.5-flash", "gemini-1.5-pro", "gemini-2.5-pro"}


def clean_fallback(value: str | None) -> str:
    names = [m.strip() for m in (value or "").split(",") if m.strip() and m.strip() not in RETIRED_MODELS]
    return ",".join(names) or DEFAULT_FALLBACK_MODELS


GEMINI_FALLBACK_MODEL = clean_fallback(os.getenv("GEMINI_FALLBACK_MODEL"))
# Thinking level for extraction. "low" is fast and supported by Gemini 3/4 models; if a model refuses a level the
# service steps through the others automatically. "" sends no thinking config (model default, usually slower).
GEMINI_THINKING_LEVEL = os.getenv("GEMINI_FAST_THINKING", "low")
GEMINI_TIMEOUT_S = min(float(os.getenv("GEMINI_TIMEOUT_S", "12")), 15.0)
GEMINI_MAX_RETRIES = min(int(os.getenv("GEMINI_MAX_RETRIES", "1")), 1)
AI_BUDGET_S = float(os.getenv("AI_BUDGET_S", "16"))        # max wait for the model per text message (x1.8 for media)
# Speech-to-text: auto (Gemini, local Whisper when Gemini is unavailable) | whisper | gemini
STT_ENGINE = os.getenv("STT_ENGINE", "auto").strip().lower()
WHISPER_MODEL = os.getenv("WHISPER_MODEL", "tiny")
AI_COOLDOWN_S = float(os.getenv("AI_COOLDOWN_S", "30"))     # skip the model this long after a failure

# ---- WhatsApp (Meta Cloud API) -----------------------------------------
# Public HTTPS address of this app (ngrok / cloudflared), used for webhook + invoice PDF links
_vercel_host = os.getenv("VERCEL_PROJECT_PRODUCTION_URL", "").strip()
PUBLIC_BASE_URL = (os.getenv("PUBLIC_BASE_URL") or (f"https://{_vercel_host}" if _vercel_host else "")).rstrip("/")
WA_GRAPH_VERSION = os.getenv("WHATSAPP_API_VERSION") or os.getenv("WA_GRAPH_VERSION", "v21.0")
WHATSAPP_PHONE_NUMBER_ID = os.getenv("WHATSAPP_PHONE_NUMBER_ID", "").strip()
WHATSAPP_ACCESS_TOKEN = os.getenv("WHATSAPP_ACCESS_TOKEN", "").strip()
WHATSAPP_VERIFY_TOKEN = os.getenv("WHATSAPP_VERIFY_TOKEN", "").strip()
WHATSAPP_APP_SECRET = os.getenv("WHATSAPP_APP_SECRET", "").strip()

# ---- Shop & business rules (deterministic) ------------------------------
SHOP_NAME = os.getenv("SHOP_NAME", "Sauda Kiryana & Wholesale")
SHOP_NAME_UR = os.getenv("SHOP_NAME_UR", "سودا کریانہ اینڈ ہول سیل")
SHOP_PHONE = os.getenv("SHOP_PHONE", "+92-51-0000000")
DUPLICATE_WINDOW_S = int(os.getenv("DUPLICATE_WINDOW_S", "120"))
NEW_CUSTOMER_CREDIT_THRESHOLD = float(os.getenv("NEW_CUSTOMER_CREDIT_THRESHOLD", "5000"))
LOW_CONFIDENCE = float(os.getenv("LOW_CONFIDENCE", "0.5"))

# Household sanity ceilings per canonical unit; wholesale gets WHOLESALE_MULTIPLIER x.
HOUSEHOLD_LIMITS = {"kg": 40.0, "pack": 30.0, "dozen": 10.0, "litre": 30.0, "piece": 120.0}
WHOLESALE_MULTIPLIER = float(os.getenv("WHOLESALE_MULTIPLIER", "15"))
DEFAULT_LOW_STOCK = {"kg": 10.0, "pack": 6.0, "dozen": 3.0, "litre": 6.0, "piece": 24.0}
