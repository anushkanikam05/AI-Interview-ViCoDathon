"""
avatar_engine.py

Wraps the D-ID "Talks" API to generate a lip-synced talking-avatar video
from a source presenter image + script text:

    POST https://api.d-id.com/talks
        Authorization: Basic <DID_API_KEY>
        { "source_url": ..., "script": { "type": "text", "input": ...,
          "provider": { "type": "microsoft", "voice_id": ... } } }
        -> { "id": "tlk_...", "status": "created" }

    GET https://api.d-id.com/talks/{id}
        -> poll until "status" == "done", then read "result_url"

This is intentionally OPTIONAL and OFF by default: video generation takes
10-30 seconds per turn and consumes paid credits, which doesn't fit a
real-time chat interview. When D-ID isn't configured (or a call fails),
callers get None back and the frontend uses the fast CSS/audio-driven
avatar animation instead (see AvatarStage.jsx) — same "does this answer
exist" pattern as llm_engine.py and voice_engine.py.

NOTE ON SOURCE IMAGES: the sample `did_source_url` values in
interviewers.json point at D-ID's own default demo presenters. Only
`Noelle_f` is confirmed from D-ID's public quickstart docs; the others are
placeholders following the same naming pattern and may not resolve. Replace
`did_source_url` for each interviewer with real presenter image URLs from
your own D-ID dashboard (Studio > Presenters) or the `/clips/presenters`
list endpoint before relying on this in production.
"""

import base64
import os
import time
from typing import Optional

import requests

DID_API_KEY = os.environ.get("DID_API_KEY")
DID_BASE_URL = "https://api.d-id.com"

CREATE_TIMEOUT_SECONDS = 20
POLL_TIMEOUT_SECONDS = 45
POLL_INTERVAL_SECONDS = 2


def is_configured() -> bool:
    return bool(DID_API_KEY)


def _auth_header() -> str:
    """D-ID expects HTTP Basic auth using the API key. Keys issued by D-ID
    are typically already in `username:password`-safe form; if the raw key
    isn't already base64, encode it as `key:` per their documented pattern."""
    key = DID_API_KEY or ""
    if ":" in key:
        raw = key
    else:
        raw = f"{key}:"
    encoded = base64.b64encode(raw.encode("utf-8")).decode("utf-8")
    return f"Basic {encoded}"


def generate_talking_avatar(
    text: str,
    source_url: str,
    microsoft_voice_id: str = "en-US-JennyNeural",
) -> Optional[str]:
    """Kicks off a D-ID talk generation job and polls until it's done.
    Returns the resulting video URL, or None if D-ID isn't configured, the
    request fails, or it doesn't complete within the poll timeout. Never
    raises."""
    if not DID_API_KEY or not text or not source_url:
        return None

    headers = {
        "Authorization": _auth_header(),
        "Content-Type": "application/json",
    }
    payload = {
        "source_url": source_url,
        "script": {
            "type": "text",
            "input": text[:2000],
            "provider": {
                "type": "microsoft",
                "voice_id": microsoft_voice_id,
            },
        },
    }

    try:
        create_resp = requests.post(
            f"{DID_BASE_URL}/talks",
            json=payload,
            headers=headers,
            timeout=CREATE_TIMEOUT_SECONDS,
        )
        if create_resp.status_code not in (200, 201):
            return None
        talk_id = create_resp.json().get("id")
        if not talk_id:
            return None
    except (requests.RequestException, ValueError):
        return None

    elapsed = 0
    while elapsed < POLL_TIMEOUT_SECONDS:
        time.sleep(POLL_INTERVAL_SECONDS)
        elapsed += POLL_INTERVAL_SECONDS
        try:
            poll_resp = requests.get(
                f"{DID_BASE_URL}/talks/{talk_id}",
                headers=headers,
                timeout=CREATE_TIMEOUT_SECONDS,
            )
            if poll_resp.status_code != 200:
                continue
            data = poll_resp.json()
            status = data.get("status")
            if status == "done":
                return data.get("result_url")
            if status == "error":
                return None
        except (requests.RequestException, ValueError):
            continue

    return None
