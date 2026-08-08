"""
panel.py

Selects interviewer personas for solo vs. panel interview modes and drives
the behavior that makes panel mode feel like a real 4-person panel:

- Fixed roster, fixed voices (no voice toggle in panel mode — the voice is
  a property of the interviewer, never user-selected).
- Deterministic speaker rotation: current_speaker = panel[question_count % len(panel)].
  Only that speaker asks the question, speaks, and is highlighted.
- Each role behaves differently (Lead asks core questions, Problem Solver
  clarifies/digs into logic, Challenger pushes back with "what if"
  framing, System Designer zooms out to scale/design) and every question
  after the first explicitly references the candidate's previous answer,
  which is the panel's cross-questioning behavior.
"""

import random
from typing import Any, Dict, List, Optional

from utils import load_json

INTERVIEWERS: List[Dict[str, Any]] = load_json("interviewers.json").get("interviewers", [])

# Role-specific phrasing the panel uses to reference the candidate's last
# answer before asking the next question — this is what makes rotation
# feel like cross-questioning instead of unconnected turns.
ROLE_INTROS = {
    "lead": {
        "strong": "Good, that was clear on {prev_topic}. Let's move to another core area.",
        "medium": "Alright, noted on {prev_topic}. Let's shift focus.",
        "weak": "Let's take a step back from {prev_topic} and cover a different fundamental.",
    },
    "problem_solver": {
        "strong": "Nice — building on your answer about {prev_topic}, I want to dig into the logic a bit more.",
        "medium": "I want to unpack what you said about {prev_topic} a little further before we move on.",
        "weak": "Let's slow down on {prev_topic} and walk through the reasoning together.",
    },
    "challenger": {
        "strong": "Solid answer on {prev_topic} — but let me push back: what if the constraints changed?",
        "medium": "I'm not fully convinced by what you said about {prev_topic}. Let me challenge that a bit.",
        "weak": "I want to poke at your answer on {prev_topic}, because I think there's a gap there.",
    },
    "system_designer": {
        "strong": "Good foundation on {prev_topic} — now let's zoom out to how this holds up at scale.",
        "medium": "Let's connect what you said about {prev_topic} to the bigger picture.",
        "weak": "Let's step back from {prev_topic} and think about this at a system level instead.",
    },
}

# Light-touch bias so each role's stated behavior shows up in *what* gets
# asked, not just tone: Problem Solver/Challenger lean toward digging into
# the same topic (clarification/pushback), Lead/System Designer lean
# toward moving the conversation forward.
ROLE_FOLLOWUP_BIAS = {
    "lead": False,
    "problem_solver": True,
    "challenger": True,
    "system_designer": False,
}
ROLE_PREFERRED_TOPIC = {
    "system_designer": "system_design",
}


def get_all_interviewers() -> List[Dict[str, Any]]:
    return INTERVIEWERS


def get_interviewer_by_id(interviewer_id: str) -> Optional[Dict[str, Any]]:
    for i in INTERVIEWERS:
        if i["id"] == interviewer_id:
            return i
    return INTERVIEWERS[0] if INTERVIEWERS else None


def pick_solo_interviewer(gender: str) -> Dict[str, Any]:
    """Pick a single interviewer matching the requested gender for
    one-on-one mode. Falls back to the first available interviewer if the
    requested gender isn't found (never crashes)."""
    gender = (gender or "female").lower()
    matches = [i for i in INTERVIEWERS if i.get("gender") == gender]
    if matches:
        return random.choice(matches)
    return INTERVIEWERS[0] if INTERVIEWERS else {
        "id": "default",
        "name": "Interviewer",
        "gender": gender,
        "role": "Interviewer",
        "question_role": "lead",
        "voice_id": "",
        "microsoft_voice_id": "en-US-JennyNeural",
        "did_source_url": "",
        "avatar_seed": "default",
        "accent_hex": "#f5b942",
    }


def build_panel() -> List[str]:
    """Panel mode always uses the full fixed roster, in declared order —
    order matters because rotation is index-based (panel[i % len(panel)])."""
    return [i["id"] for i in INTERVIEWERS]


def get_speaker_for_question_index(panel_ids: List[str], question_index: int) -> str:
    """current_speaker = panel[question_count % len(panel)]. Only this
    speaker asks the next question."""
    if not panel_ids:
        return ""
    return panel_ids[question_index % len(panel_ids)]


def role_of(interviewer_id: str) -> str:
    i = get_interviewer_by_id(interviewer_id)
    return (i or {}).get("question_role", "lead")


def role_prefers_followup(role: str) -> bool:
    return ROLE_FOLLOWUP_BIAS.get(role, False)


def role_preferred_topic(role: str) -> Optional[str]:
    return ROLE_PREFERRED_TOPIC.get(role)


def build_role_intro(role: str, prev_topic_name: str, band: str) -> str:
    """The line a panelist says before their question, referencing the
    candidate's previous answer in a way that matches their personality.
    Always applied in panel mode (not random) — every rotation is a
    cross-question by design."""
    templates = ROLE_INTROS.get(role, ROLE_INTROS["lead"])
    template = templates.get(band, templates["medium"])
    return template.format(prev_topic=prev_topic_name)


def interviewer_brief(interviewer_id: str) -> Dict[str, Any]:
    """Compact, frontend-facing representation of an interviewer."""
    i = get_interviewer_by_id(interviewer_id)
    if not i:
        return {}
    return {
        "id": i["id"],
        "name": i["name"],
        "gender": i["gender"],
        "role": i["role"],
        "personality": i.get("personality", ""),
        "avatarSeed": i.get("avatar_seed", i["id"]),
        "accentHex": i.get("accent_hex", "#f5b942"),
        "voiceId": i.get("voice_id", ""),
        "microsoftVoiceId": i.get("microsoft_voice_id", "en-US-JennyNeural"),
        "didSourceUrl": i.get("did_source_url", ""),
    }


def panel_brief(panel_ids: List[str]) -> List[Dict[str, Any]]:
    return [interviewer_brief(pid) for pid in panel_ids]
