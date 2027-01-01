"""Voice reports through the Deepgram Sprites connector.

The natural fit for an on-call agent: the owner leaves a voice note
("the checkout page crashes with a KeyError since the deploy") and
SpriteMedic transcribes it into a repair ticket; after a repair it can
read the incident summary back aloud. Speech-to-text in, ticket out;
report in, speech out. WorkOS was considered and skipped — auth is
already covered by the bouncer approval gate, and bolting on an IdP
would be decoration, not utility.

Inside a Sprite the connector gateway injects the real Deepgram API
key; the app sends a placeholder Authorization header and never sees
credentials. Set SPRITEMEDIC_DEEPGRAM_GATEWAY to the gateway base URL
from the connector detail page. Without a gateway every call reports
not-configured honestly instead of pretending.
"""
from __future__ import annotations

import json
import os
import re
import urllib.parse
import urllib.request
from pathlib import Path

STT_MODEL = os.environ.get("SPRITEMEDIC_DEEPGRAM_STT_MODEL", "nova-2")
TTS_MODEL = os.environ.get("SPRITEMEDIC_DEEPGRAM_TTS_MODEL",
                           "aura-asteria-en")
MAX_AUDIO_BYTES = 25 * 1024 * 1024
MAX_SPEAK_CHARS = 2000
_CONTENT_TYPES = {".wav": "audio/wav", ".mp3": "audio/mpeg",
                  ".m4a": "audio/mp4", ".ogg": "audio/ogg",
                  ".webm": "audio/webm", ".flac": "audio/flac"}
_ERROR_HINT = re.compile(
    r"\b(\w*(?:Error|Exception|Traceback|crash\w*|timeout|500|502|503))\b",
    re.IGNORECASE)


class DeepgramNotConfigured(RuntimeError):
    pass


def _gateway(gateway: str | None = None) -> str:
    gw = gateway or os.environ.get("SPRITEMEDIC_DEEPGRAM_GATEWAY", "")
    if not gw:
        raise DeepgramNotConfigured(
            "no SPRITEMEDIC_DEEPGRAM_GATEWAY; inside a Sprite the "
            "Deepgram connector gateway injects the key")
    return gw.rstrip("/")


def _request(path: str, data: bytes, content_type: str,
             gateway: str | None = None, opener=None) -> bytes:
    req = urllib.request.Request(
        _gateway(gateway) + path, method="POST", data=data,
        headers={"Authorization": "Token placeholder",
                 "Content-Type": content_type})
    open_fn = opener or urllib.request.urlopen
    with open_fn(req, timeout=60) as resp:
        return resp.read()


def transcribe(audio: bytes, content_type: str = "audio/wav",
               gateway: str | None = None, opener=None) -> dict:
    """Speech-to-text: returns transcript + confidence."""
    if not audio:
        raise ValueError("empty audio")
    if len(audio) > MAX_AUDIO_BYTES:
        raise ValueError(f"audio over {MAX_AUDIO_BYTES} bytes cap")
    query = urllib.parse.urlencode(
        {"model": STT_MODEL, "smart_format": "true", "punctuate": "true"})
    body = _request(f"/v1/listen?{query}", audio, content_type,
                    gateway, opener)
    data = json.loads(body.decode())
    alt = (data.get("results", {}).get("channels", [{}])[0]
           .get("alternatives", [{}])[0])
    return {"transcript": alt.get("transcript", "").strip(),
            "confidence": alt.get("confidence")}


def transcribe_file(path: str | Path, gateway: str | None = None,
                    opener=None) -> dict:
    p = Path(path)
    ctype = _CONTENT_TYPES.get(p.suffix.lower(), "application/octet-stream")
    return transcribe(p.read_bytes(), ctype, gateway, opener)


def ticket_markdown(result: dict, source: str) -> str:
    """Turn a voice note into a repair ticket the medic can act on."""
    transcript = result["transcript"] or "(no speech recognized)"
    hints = sorted({m.group(1) for m in _ERROR_HINT.finditer(transcript)})
    conf = result.get("confidence")
    lines = ["# Voice repair ticket", "",
             f"- Source: `{source}` (Deepgram {STT_MODEL} via Sprites "
             "connector; key never entered the Sprite)",
             f"- Transcript confidence: "
             f"{conf:.2f}" if isinstance(conf, (int, float))
             else "- Transcript confidence: unknown",
             f"- Error hints: {', '.join(hints) or 'none spotted'}",
             "", "## What the owner said", "", f"> {transcript}", "",
             "Next: point `treat` at the failing case; a human reviews "
             "every patch before anything ships.", ""]
    return "\n".join(lines)


def speak(text: str, gateway: str | None = None, opener=None) -> bytes:
    """Text-to-speech: incident summary read back aloud (mp3 bytes)."""
    text = text.strip()[:MAX_SPEAK_CHARS]
    if not text:
        raise ValueError("nothing to speak")
    query = urllib.parse.urlencode({"model": TTS_MODEL})
    return _request(f"/v1/speak?{query}",
                    json.dumps({"text": text}).encode(),
                    "application/json", gateway, opener)


def speak_to_file(text: str, out: str | Path,
                  gateway: str | None = None, opener=None) -> Path:
    audio = speak(text, gateway, opener)
    Path(out).write_bytes(audio)
    return Path(out)
