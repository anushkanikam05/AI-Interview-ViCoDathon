"""
utils.py
Small shared helper functions used across the interview backend.
"""

import json
import os
import random
from typing import Any, Dict, List

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def load_json(filename: str) -> Dict[str, Any]:
    """Load a JSON file from the backend directory. Never raises to the caller;
    returns an empty structure on failure so the app never crashes on bad input."""
    path = os.path.join(BASE_DIR, filename)
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def safe_get(d: Dict[str, Any], key: str, default: Any = None) -> Any:
    if not isinstance(d, dict):
        return default
    return d.get(key, default)


def pick_random(items: List[Any], exclude: List[Any] = None) -> Any:
    """Pick a random item from a list, avoiding items in `exclude` when possible."""
    if not items:
        return None
    exclude = exclude or []
    candidates = [i for i in items if i not in exclude]
    if not candidates:
        candidates = items
    return random.choice(candidates)


def clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def find_candidate(candidates_data: Dict[str, Any], candidate_payload: Dict[str, Any]) -> Dict[str, Any]:
    """Match an incoming candidate payload (profile screen + optional
    candidateId) to the cohort roster and merge the two into the internal
    candidate shape. Delegates to candidate_profile so both the cohort
    roster format (member/missions/signals) and the legacy flat format are
    supported. Never raises — always returns a usable candidate."""
    from candidate_profile import build_candidate  # local import avoids cycles

    try:
        return build_candidate(candidates_data, candidate_payload or {})
    except Exception:
        payload = candidate_payload or {}
        return {
            "id": payload.get("id", "anonymous"),
            "name": payload.get("name", "Candidate"),
            "role": payload.get("role", "Software Engineer"),
            "experience_years": payload.get("experience_years", 0),
            "completed_days": [],
            "skipped_days": [],
            "self_rated_strengths": [],
            "self_rated_weaknesses": [],
        }

