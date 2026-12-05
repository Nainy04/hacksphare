"""Validation and preprocessing of customer media, before any AI call.

Images: real-content check (magic bytes + Pillow decode, not the file name), JPG/PNG/WEBP only, decompression-bomb
guard, EXIF orientation fix, resize to <= 1600 px, re-encode as compact JPEG, blank-image detection.
Audio: format detection from the bytes, size/duration limits, WAV silence detection, Gemini-compatible MIME type.

Every rejection raises MediaError with a message written for the customer / shop owner, never a generic error.
"""
from __future__ import annotations

import io
import logging
import struct
from dataclasses import dataclass
from math import sqrt

log = logging.getLogger("sauda.media")

MAX_IMAGE_BYTES = 15 * 1024 * 1024
MAX_AUDIO_BYTES = 8 * 1024 * 1024
MAX_EDGE = 1600
MIN_EDGE = 48
MAX_AUDIO_SECONDS = 120
MIN_AUDIO_SECONDS = 0.6
BLANK_STDDEV = 4.0          # grayscale std-dev below this = blank / plain image
SILENCE_RMS = 120           # int16 RMS below this = nothing audible

IMAGE_FORMATS = {"JPEG": "image/jpeg", "MPO": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}
GEMINI_AUDIO = {"wav": "audio/wav", "ogg": "audio/ogg", "mp3": "audio/mp3", "flac": "audio/flac",
                "aac": "audio/aac", "aiff": "audio/aiff", "m4a": "audio/mp4"}


class MediaError(ValueError):
    def __init__(self, code: str, message: str, status: int = 422):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


@dataclass
class PreparedImage:
    data: bytes
    mime: str
    width: int
    height: int
    original_bytes: int
    original_format: str
    resized: bool
    blank: bool
    brightness: float


@dataclass
class PreparedAudio:
    data: bytes
    mime: str
    fmt: str
    duration_s: float | None
    rms: float | None


# ------------------------------------------------------------------ images
def sniff_image(raw: bytes) -> str | None:
    if raw[:3] == b"\xff\xd8\xff":
        return "JPEG"
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        return "PNG"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "WEBP"
    if raw[4:8] == b"ftyp" and raw[8:12] in (b"heic", b"heix", b"mif1", b"msf1", b"hevc"):
        return "HEIC"
    if raw[:6] in (b"GIF87a", b"GIF89a"):
        return "GIF"
    return None


def prepare_image(raw: bytes) -> PreparedImage:
    from PIL import Image, ImageOps, UnidentifiedImageError
    Image.MAX_IMAGE_PIXELS = 50_000_000            # refuse decompression bombs
    if not raw:
        raise MediaError("empty", "The photo is empty. Please choose it again.")
    if len(raw) > MAX_IMAGE_BYTES:
        raise MediaError("too_large", f"The photo is {len(raw) / 1048576:.1f} MB. Please send one under 15 MB.", 413)
    kind = sniff_image(raw)
    if kind == "HEIC":
        raise MediaError("heic", "iPhone HEIC photos can't be read here. Send it as JPG (Settings → Camera → Formats → Most Compatible) or take a screenshot.", 415)
    if kind not in ("JPEG", "PNG", "WEBP"):
        raise MediaError("not_image", "That file isn't a JPG, PNG or WEBP image. Please send a photo of your list.", 415)
    try:
        probe = Image.open(io.BytesIO(raw))
        probe.verify()                              # structural check
        img = Image.open(io.BytesIO(raw))
        img.load()                                  # full decode: catches truncated/corrupted files
    except Image.DecompressionBombError:
        raise MediaError("too_many_pixels", "This image is far too large to process. Please send a normal phone photo.", 413)
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as e:
        log.info("corrupt image: %s", e)
        raise MediaError("corrupt", "This photo looks damaged or incomplete. Please take or choose it again.")
    if img.format not in IMAGE_FORMATS:
        raise MediaError("not_image", "That file isn't a JPG, PNG or WEBP image. Please send a photo of your list.", 415)
    original_format = img.format
    img = ImageOps.exif_transpose(img)              # phone photos: apply the camera's rotation
    w, h = img.size
    if min(w, h) < MIN_EDGE:
        raise MediaError("too_small", "This image is too small to read. Please send a clearer photo.")
    if img.mode in ("RGBA", "LA", "P"):
        rgba = img.convert("RGBA")
        bg = Image.new("RGB", rgba.size, (255, 255, 255))
        bg.paste(rgba, mask=rgba.split()[-1])
        img = bg
    elif img.mode != "RGB":
        img = img.convert("RGB")
    resized = max(w, h) > MAX_EDGE
    if resized:
        img.thumbnail((MAX_EDGE, MAX_EDGE), Image.LANCZOS)
    std, mean, blank = _blankness(img)
    out = io.BytesIO()
    img.save(out, "JPEG", quality=84, optimize=True, progressive=True)
    return PreparedImage(out.getvalue(), "image/jpeg", img.size[0], img.size[1], len(raw), original_format,
                         resized, blank, mean)


def _blankness(img) -> tuple[float, float, bool]:
    """Blank only if there is essentially no ink: small writing on white paper must NOT count as blank."""
    from PIL import ImageStat
    gray = img.convert("L")
    if max(gray.size) > 1024:
        gray = gray.copy()
        gray.thumbnail((1024, 1024))
    stat = ImageStat.Stat(gray)
    std, mean = stat.stddev[0], stat.mean[0]
    hist = gray.histogram()
    total = sum(hist)
    acc, median = 0, 0
    for v, n in enumerate(hist):
        acc += n
        if acc >= total / 2:
            median = v
            break
    ink = sum(n for v, n in enumerate(hist) if abs(v - median) > 40) / max(total, 1)
    return std, mean, (ink < 0.0005 and std < BLANK_STDDEV * 2)


# ------------------------------------------------------------------ audio
def sniff_audio(raw: bytes) -> str | None:
    if raw[:4] == b"RIFF" and raw[8:12] == b"WAVE":
        return "wav"
    if raw[:4] == b"OggS":
        return "ogg"
    if raw[:3] == b"ID3" or (len(raw) > 1 and raw[0] == 0xFF and (raw[1] & 0xE0) == 0xE0 and (raw[1] & 0x06) != 0):
        return "mp3"
    if raw[:4] == b"fLaC":
        return "flac"
    if raw[4:8] == b"ftyp":
        return "m4a"
    if raw[:4] == b"\x1aE\xdf\xa3":
        return "webm"
    if raw[:5] == b"#!AMR":
        return "amr"
    if raw[:4] == b"FORM" and raw[8:12] in (b"AIFF", b"AIFC"):
        return "aiff"
    if len(raw) > 1 and raw[0] == 0xFF and (raw[1] & 0xF6) == 0xF0:
        return "aac"
    return None


def _wav_info(raw: bytes) -> tuple[float, float | None]:
    """Duration and RMS loudness of a PCM WAV, by walking the RIFF chunks."""
    pos, fmt, data = 12, None, None
    while pos + 8 <= len(raw):
        cid, size = raw[pos:pos + 4], struct.unpack("<I", raw[pos + 4:pos + 8])[0]
        body = raw[pos + 8:pos + 8 + size]
        if cid == b"fmt ":
            fmt = struct.unpack("<HHIIHH", body[:16])
        elif cid == b"data":
            data = body
            break
        pos += 8 + size + (size & 1)
    if not fmt or data is None:
        raise MediaError("corrupt_audio", "This voice recording is damaged. Please record it again.")
    audio_fmt, channels, rate, _, _, bits = fmt
    if rate <= 0 or channels <= 0 or bits <= 0:
        raise MediaError("corrupt_audio", "This voice recording is damaged. Please record it again.")
    duration = len(data) / (rate * channels * bits / 8)
    rms = None
    if audio_fmt == 1 and bits == 16 and data:
        n = len(data) // 2
        step = max(1, n // 48000)                   # sample at most ~48k values
        total, count = 0, 0
        for i in range(0, n, step):
            v = struct.unpack_from("<h", data, i * 2)[0]
            total += v * v
            count += 1
        rms = sqrt(total / count) if count else 0.0
    return duration, rms


def prepare_audio(raw: bytes) -> PreparedAudio:
    if not raw:
        raise MediaError("empty", "The voice note is empty. Please record again.")
    if len(raw) > MAX_AUDIO_BYTES:
        raise MediaError("too_large", "This voice note is too long. Please keep it under 2 minutes.", 413)
    fmt = sniff_audio(raw)
    if fmt is None:
        raise MediaError("not_audio", "That file isn't a voice recording we can read (use WAV, OGG, MP3, M4A or FLAC).", 415)
    if fmt in ("webm", "amr"):
        raise MediaError("unsupported_audio", f"{fmt.upper()} recordings can't be read. Please refresh the page and record again, or send an OGG/MP3/WAV file.", 415)
    duration = rms = None
    if fmt == "wav":
        duration, rms = _wav_info(raw)
        if duration > MAX_AUDIO_SECONDS:
            raise MediaError("too_long", "This voice note is longer than 2 minutes. Please send a shorter one.", 413)
        if duration < MIN_AUDIO_SECONDS:
            raise MediaError("too_short", "The recording is too short. Hold the mic and say your order, then stop.")
        if rms is not None and rms < SILENCE_RMS:
            raise MediaError("silent", "I couldn't hear anything in the recording. Check that the right microphone is selected and speak a little closer.")
    return PreparedAudio(raw, GEMINI_AUDIO.get(fmt, "audio/ogg"), fmt, duration, rms)
