"""Local speech-to-text with faster-whisper (CPU, int8), used when Gemini can't take the audio.

Engine choice (STT_ENGINE):
  auto    (default) Gemini transcribes + extracts in ONE call (best Urdu quality, already configured);
          if Gemini is unavailable and faster-whisper is installed, transcribe locally instead.
  whisper always transcribe locally first, then extract from the text.
  gemini  never use the local model.

The model ("tiny" by default, ~75 MB) is loaded lazily on first use and kept in memory; only one model is ever
loaded. faster-whisper is optional: `pip install -r requirements-voice.txt`. Without it the app still works.
Note: tiny/base Whisper models are weak at Urdu; Gemini stays the primary engine when a key is configured.
"""
from __future__ import annotations

import io
import logging
import threading
import time
from dataclasses import dataclass

from .. import config

log = logging.getLogger("sauda.speech")
_model = None
_lock = threading.Lock()

PROMPT = ("Kiryana grocery order in Urdu and English. chawal, doodh, cheeni, anday, aata, ghee, daal, kilo, "
          "darjan, paao, dedh, aadha, packet. چاول دودھ چینی انڈے آٹا کلو درجن پاؤ ڈیڑھ")


@dataclass
class LocalTranscript:
    text: str
    language: str        # whisper language code: ur / en / hi ...
    ms: int
    model: str


def available() -> bool:
    if config.STT_ENGINE == "gemini":
        return False
    try:
        import faster_whisper  # noqa: F401
        return True
    except Exception:
        return False


def _load():
    global _model
    with _lock:
        if _model is None:
            from faster_whisper import WhisperModel
            t0 = time.perf_counter()
            _model = WhisperModel(config.WHISPER_MODEL, device="cpu", compute_type="int8",
                                  download_root=str(config.STORAGE_DIR / "models"), cpu_threads=2)
            log.info("loaded whisper-%s in %.1fs", config.WHISPER_MODEL, time.perf_counter() - t0)
    return _model


def transcribe(audio: bytes) -> LocalTranscript:
    model = _load()
    t0 = time.perf_counter()
    segments, info = model.transcribe(io.BytesIO(audio), beam_size=1, vad_filter=True, initial_prompt=PROMPT)
    text = " ".join(s.text.strip() for s in segments).strip()
    lang = info.language or ""
    if lang == "hi":
        # Whisper often labels Pakistani Urdu as Hindi and writes Devanagari: force Urdu script
        segments, info = model.transcribe(io.BytesIO(audio), beam_size=1, vad_filter=True, language="ur",
                                          initial_prompt=PROMPT)
        text = " ".join(s.text.strip() for s in segments).strip()
        lang = "ur"
    return LocalTranscript(text, lang, int((time.perf_counter() - t0) * 1000), f"whisper-{config.WHISPER_MODEL}")
