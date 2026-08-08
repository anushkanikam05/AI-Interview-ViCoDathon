"""
session_manager.py
Holds per-session interview state in memory, keyed by sessionId.

Session shape:
{
    "questions": [ {"topic": str, "difficulty": str, "text": str, "is_followup": bool}, ... ],
    "answers": [ str, ... ],
    "scores": [ {"score": int, "breakdown": {...}}, ... ],
    "topics_covered": [str, ...],
    "topic_question_count": {topic: int},
    "current_topic": str,
    "difficulty": "easy" | "medium" | "hard",
    "question_count": int,
    "followup_depth": int,
    "candidate": {...},
    "history": [ {"role": "interviewer"|"candidate", "text": str}, ... ],
    "asked_texts": [str, ...],
    "started": bool,
    "done": bool,
    "mode": "solo" | "panel",
    "panel": [interviewer_id, ...],           # 1 entry in solo mode, 4-5 in panel mode
    "active_speaker_id": str,                 # who is speaking right now
}
"""

import threading
from typing import Any, Dict, Optional

_LOCK = threading.Lock()
_SESSIONS: Dict[str, Dict[str, Any]] = {}

MIN_QUESTIONS = 8
MIN_TOPICS = 4


def create_session(session_id: str, candidate: Dict[str, Any]) -> Dict[str, Any]:
    with _LOCK:
        session = {
            "questions": [],
            "answers": [],
            "scores": [],
            "topics_covered": [],
            "topic_question_count": {},
            "current_topic": "",
            "difficulty": "easy",
            "question_count": 0,
            "followup_depth": 0,
            "candidate": candidate,
            "history": [],
            "asked_texts": [],
            "started": True,
            "done": False,
            "mode": "solo",
            "panel": [],
            "active_speaker_id": "",
        }
        _SESSIONS[session_id] = session
        return session


def get_session(session_id: str) -> Optional[Dict[str, Any]]:
    with _LOCK:
        return _SESSIONS.get(session_id)


def update_session(session_id: str, session: Dict[str, Any]) -> None:
    with _LOCK:
        _SESSIONS[session_id] = session


def session_exists(session_id: str) -> bool:
    with _LOCK:
        return session_id in _SESSIONS


def delete_session(session_id: str) -> None:
    with _LOCK:
        _SESSIONS.pop(session_id, None)


def is_interview_complete(session: Dict[str, Any]) -> bool:
    enough_questions = session.get("question_count", 0) >= MIN_QUESTIONS
    enough_topics = len(set(session.get("topics_covered", []))) >= MIN_TOPICS
    return enough_questions and enough_topics
