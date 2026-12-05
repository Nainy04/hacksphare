"""Centralised Gemini service. The only module that talks to the model.

- official google-genai SDK, model chosen by env (GEMINI_MODEL, default gemini-4-hydrogen)
- structured output with a Pydantic schema, then re-validated
- hard latency budget per message (AI_BUDGET_S): no message ever waits longer than that for the model
- fast failure: auth / unknown-model errors are not retried; 429/5xx/timeouts get one quick retry
- circuit breaker: after a failure the model is skipped for AI_COOLDOWN_S so customers are not kept waiting
- returns real usage_metadata token counts; never invents them
"""
from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import dataclass, field

from pydantic import ValidationError

from .. import config
from .prompts import SYSTEM_PROMPT, build_user_prompt
from .schemas import Extraction

log = logging.getLogger("sauda.gemini")

try:
    from google import genai
    from google.genai import types
except Exception:  # pragma: no cover
    genai = None
    types = None


class AIUnavailable(Exception):
    pass


@dataclass
class AIResult:
    extraction: Extraction
    model: str
    prompt_tokens: int | None = None
    output_tokens: int | None = None
    thought_tokens: int | None = None
    total_tokens: int | None = None
    latency_ms: int = 0
    attempts: list[dict] = field(default_factory=list)
    raw: str = ""


_client = None
_lock = threading.Lock()
_state = {"down_until": 0.0, "last_error": None, "last_ok_ms": None, "thinking": {}}
# Fast-first order of thinking levels. Models differ (gemini-4-hydrogen rejects "minimal"); the first level a
# model accepts is remembered per model, so the probe costs one quick 400 at most once per server instance.
THINKING_LADDER = ["low", "minimal", "medium"]


def client():
    global _client
    with _lock:
        if _client is None:
            if not genai or not config.GEMINI_API_KEY:
                raise AIUnavailable("GEMINI_API_KEY not set")
            _client = genai.Client(api_key=config.GEMINI_API_KEY)
        return _client


def reset_client():
    global _client
    with _lock:
        _client = None
    _state["down_until"] = 0.0
    _state["last_error"] = None


def is_configured() -> bool:
    return bool(genai and config.GEMINI_API_KEY)


def status() -> dict:
    left = max(0, int(_state["down_until"] - time.time()))
    return {"configured": is_configured(), "model": config.GEMINI_MODEL, "cooldown_s": left,
            "last_error": _state["last_error"], "last_ok_ms": _state["last_ok_ms"]}


def _code(exc: Exception) -> int | None:
    c = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    try:
        return int(c) if c is not None else None
    except (TypeError, ValueError):
        return None


def _retryable(exc: Exception) -> bool:
    s = str(exc).lower()
    return _code(exc) in (429, 500, 502, 503, 504) or any(
        k in s for k in ("timeout", "timed out", "unavailable", "resource_exhausted", "deadline", "overloaded"))


def _fatal_for_model(exc: Exception) -> bool:
    """Errors where retrying the same model is pointless (bad key, unknown model, bad request)."""
    return _code(exc) in (400, 401, 403, 404) and "thinking" not in str(exc).lower()


def _level(model: str) -> str | None:
    if model in _state["thinking"]:
        return _state["thinking"][model]
    return config.GEMINI_THINKING_LEVEL or None


def _next_level(model: str, rejected: str | None) -> str | None:
    """Pick the next thinking level after `rejected` was refused; None means send no thinking config."""
    ladder = [config.GEMINI_THINKING_LEVEL] + [l for l in THINKING_LADDER if l != config.GEMINI_THINKING_LEVEL]
    ladder = [l for l in ladder if l]
    tried = _state.setdefault("tried", {}).setdefault(model, set())
    if rejected:
        tried.add(rejected)
    for l in ladder:
        if l not in tried:
            return l
    return None


def _gen_config(model: str, timeout_ms: int):
    kw = dict(system_instruction=SYSTEM_PROMPT, response_mime_type="application/json",
              response_schema=Extraction, temperature=0.1, max_output_tokens=2048,
              http_options=types.HttpOptions(timeout=timeout_ms))
    level = _level(model)
    if level:
        kw["thinking_config"] = types.ThinkingConfig(thinking_level=level)
    return types.GenerateContentConfig(**kw)


def extract(*, text: str | None, kind: str, media: bytes | None, mime: str | None,
            catalog_lines: str, context: str) -> AIResult:
    now = time.time()
    if now < _state["down_until"]:
        raise AIUnavailable(json.dumps([{"ok": False, "error": f"circuit open for {int(_state['down_until'] - now)}s "
                                         f"after: {_state['last_error']}"}]))
    c = client()
    prompt = build_user_prompt(catalog_lines, context, text, kind)
    contents: list = []
    if media is not None and kind in ("audio", "image"):
        contents.append(types.Part.from_bytes(data=media, mime_type=mime or ("audio/ogg" if kind == "audio" else "image/jpeg")))
    contents.append(prompt)

    # media needs more time than text; part of the budget is reserved so the fallback model always gets a turn
    is_media = media is not None
    budget = config.AI_BUDGET_S * (1.8 if is_media else 1.0)
    deadline = time.perf_counter() + budget
    attempts: list[dict] = []
    models = [config.GEMINI_MODEL]
    if config.GEMINI_FALLBACK_MODEL and config.GEMINI_FALLBACK_MODEL != config.GEMINI_MODEL:
        models.append(config.GEMINI_FALLBACK_MODEL)

    for mi, model in enumerate(models):
        tries = 0
        reserve = (budget * 0.35) if mi < len(models) - 1 else 0.0
        while tries <= config.GEMINI_MAX_RETRIES:
            remaining = deadline - time.perf_counter() - reserve
            if remaining < 1.5:
                attempts.append({"model": model, "ok": False, "error": f"time budget for this model used up ({budget:.0f}s total)"})
                break
            timeout_ms = int(min(config.GEMINI_TIMEOUT_S * (1.6 if is_media else 1.0), remaining) * 1000)
            t0 = time.perf_counter()
            try:
                resp = c.models.generate_content(model=model, contents=contents, config=_gen_config(model, timeout_ms))
                ms = int((time.perf_counter() - t0) * 1000)
                raw = resp.text or ""
                parsed = resp.parsed if isinstance(getattr(resp, "parsed", None), Extraction) else None
                parsed = Extraction.model_validate(parsed.model_dump() if parsed else json.loads(raw))
                um = resp.usage_metadata
                attempts.append({"model": model, "ok": True, "ms": ms, "thinking": _level(model)})
                _state["thinking"][model] = _level(model)
                _state["down_until"], _state["last_error"], _state["last_ok_ms"] = 0.0, None, ms
                return AIResult(parsed, model,
                                getattr(um, "prompt_token_count", None), getattr(um, "candidates_token_count", None),
                                getattr(um, "thoughts_token_count", None), getattr(um, "total_token_count", None),
                                ms, attempts, raw)
            except (ValidationError, json.JSONDecodeError) as e:
                attempts.append({"model": model, "ok": False, "error": f"malformed JSON: {str(e)[:160]}"})
                tries += 1
            except Exception as e:  # SDK / network errors
                ms = int((time.perf_counter() - t0) * 1000)
                msg = str(e)[:300]
                level = _level(model)
                attempts.append({"model": model, "ok": False, "ms": ms, "error": msg, "thinking": level})
                if "thinking" in msg.lower() and level is not None:
                    _state["thinking"][model] = _next_level(model, level)   # e.g. MINIMAL refused -> try LOW
                    continue
                if _fatal_for_model(e):
                    break
                if _retryable(e) and tries < config.GEMINI_MAX_RETRIES:
                    tries += 1
                    time.sleep(0.4)
                    continue
                break
    _state["last_error"] = (attempts[-1].get("error") if attempts else "unknown")[:200]
    _state["down_until"] = time.time() + config.AI_COOLDOWN_S
    log.warning("Gemini unavailable, cooling down %ss: %s", config.AI_COOLDOWN_S, _state["last_error"])
    raise AIUnavailable(json.dumps(attempts))
