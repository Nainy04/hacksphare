"""Central configuration. Every value can be overridden with an environment variable (see .env.example)."""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")

BACKEND_DIR = ROOT / "backend"
DATA_DIR = Path(os.getenv("SAUDA_DATA_DIR", ROOT / "data"))
STORAGE_DIR = BACKEND_DIR / "storage"
UPLOAD_DIR = STORAGE_DIR / "uploads"
FONT_DIR = Path(__file__).resolve().parent / "fonts"
FRONTEND_DIST = ROOT / "frontend" / "dist"

UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{STORAGE_DIR / 'sauda.db'}")

# ---- Gemini -------------------------------------------------------------
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or ""
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-4-hydrogen")
GEMINI_FALLBACK_MODEL = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-2.5-flash")
# "minimal" keeps extraction fast; set GEMINI_FAST_THINKING=low for harder inputs, "" to disable
GEMINI_THINKING_LEVEL = os.getenv("GEMINI_FAST_THINKING", "minimal")
GEMINI_TIMEOUT_S = min(float(os.getenv("GEMINI_TIMEOUT_S", "12")), 15.0)
GEMINI_MAX_RETRIES = min(int(os.getenv("GEMINI_MAX_RETRIES", "1")), 1)
AI_BUDGET_S = float(os.getenv("AI_BUDGET_S", "15"))        # max wait for the model per text message
AI_COOLDOWN_S = float(os.getenv("AI_COOLDOWN_S", "30"))     # skip the model this long after a failure

# ---- WhatsApp (Meta Cloud API) -----------------------------------------
# Public HTTPS address of this app (ngrok / cloudflared), used for webhook + invoice PDF links
PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "").rstrip("/")
WA_GRAPH_VERSION = os.getenv("WA_GRAPH_VERSION", "v21.0")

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
