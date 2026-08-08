"""
voice_engine.py

Wraps the ElevenLabs Text-to-Speech API:
    POST https://api.elevenlabs.io/v1/text-to-speech/{voice_id}
    header: xi-api-key: <ELEVENLABS_API_KEY>
    body:   { "text": ..., "model_id": ..., "voice_settings": {...} }
    -> raw MP3 bytes

Design goals (matching llm_engine.py):
- Works with NO API key: callers get None back and the frontend falls back
  to the browser's built-in speechSynthesis API, so voice playback still
  works out of the box for a demo.
- Never raises: any network/auth/quota failure returns None.
"""

import base64
import os
from typing import Optional

import requests

ELEVENLABS_API_KEY = os.environ.get("ELEVENLABS_API_KEY")
ELEVENLABS_MODEL = os.environ.get("ELEVENLABS_MODEL", "eleven_multilingual_v2")
ELEVENLABS_BASE_URL = "https://api.elevenlabs.io/v1"

REQUEST_TIMEOUT_SECONDS = 20


def is_configured() -> bool:
    return bool(ELEVENLABS_API_KEY)


def synthesize_speech(text: str, voice_id: str) -> Optional[bytes]:
    """Returns raw MP3 bytes, or None if ElevenLabs isn't configured or the
    call fails for any reason. Never raises."""
    if not ELEVENLABS_API_KEY or not text or not voice_id:
        return None

    url = f"{ELEVENLABS_BASE_URL}/text-to-speech/{voice_id}"
    headers = {
        "xi-api-key": ELEVENLABS_API_KEY,
        "Content-Type": "application/json",
        "Accept": "audio/mpeg",
    }
    payload = {
        "text": text[:5000],  # ElevenLabs caps requests at 5000 chars
        "model_id": ELEVENLABS_MODEL,
        "voice_settings": {
            "stability": 0.5,
            "similarity_boost": 0.75,
        },
    }

    try:
        response = requests.post(
            url, json=payload, headers=headers, timeout=REQUEST_TIMEOUT_SECONDS
        )
        if response.status_code != 200:
            return None
        return response.content
    except requests.RequestException:
        return None


def synthesize_speech_base64(text: str, voice_id: str) -> Optional[str]:
    """Convenience wrapper returning base64-encoded MP3 for JSON responses."""
    audio_bytes = synthesize_speech(text, voice_id)
    if not audio_bytes:
        return None
    return base64.b64encode(audio_bytes).decode("utf-8")
