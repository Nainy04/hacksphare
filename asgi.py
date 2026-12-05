"""ASGI entrypoint for Vercel (service "app" in vercel.json) and any ASGI server: `uvicorn asgi:app`.
The application package lives in backend/app; this file only puts backend/ on the import path."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "backend"))

from app.main import app  # noqa: E402,F401
