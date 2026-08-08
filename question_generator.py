"""
question_generator.py
Selects the next topic/difficulty/question-bank entry and produces the
final question text (via llm_engine, with template fallback).
"""

import random
from typing import Any, Dict, List, Optional

from llm_engine import generate_question_text
from utils import pick_random, safe_get

DIFFICULTY_ORDER = ["easy", "medium", "hard"]


def get_topic_list(curriculum: Dict[str, Any]) -> List[Dict[str, Any]]:
    return safe_get(curriculum, "topics", [])


def choose_starting_topic(
    curriculum: Dict[str, Any],
    candidate: Dict[str, Any],
    eligible: Optional[List[str]] = None,
) -> str:
    """Open on a curriculum day the candidate has actually completed.

    `eligible` (from curriculum_adapter.eligible_topic_ids) restricts the
    interview to days the candidate may fairly be assessed on — days they
    explicitly skipped are never used. Within that set we prefer a day they
    struggled with (multiple mission attempts) so the interview starts where
    it is most informative.
    """
    topics = get_topic_list(curriculum)
    topic_ids = eligible or [t["id"] for t in topics]

    weaknesses = candidate.get("self_rated_weaknesses", []) or []
    for candidate_topic in weaknesses:
        if candidate_topic in topic_ids:
            return candidate_topic

    return topic_ids[0] if topic_ids else "general"


def choose_next_topic(
    curriculum: Dict[str, Any],
    topics_covered: List[str],
    eligible: Optional[List[str]] = None,
) -> str:
    """Pick a curriculum day not yet covered (or least covered) to keep the
    interview spanning at least MIN_TOPICS distinct days."""
    topics = get_topic_list(curriculum)
    topic_ids = eligible or [t["id"] for t in topics]
    if not topic_ids:
        return "general"

    covered_set = set(topics_covered)
    remaining = [t for t in topic_ids if t not in covered_set]
    if remaining:
        return remaining[0]

    # All topics covered at least once — cycle back, preferring the least
    # frequently covered topic so depth stays balanced.
    counts = {t: topics_covered.count(t) for t in topic_ids}
    return min(counts, key=counts.get)


def adjust_difficulty(current_difficulty: str, last_score: Optional[int]) -> str:
    if last_score is None:
        return current_difficulty
    idx = DIFFICULTY_ORDER.index(current_difficulty) if current_difficulty in DIFFICULTY_ORDER else 0

    if last_score >= 8:
        idx = min(idx + 1, len(DIFFICULTY_ORDER) - 1)
    elif last_score < 5:
        idx = max(idx - 1, 0)
    # medium scores (5-7): keep current difficulty
    return DIFFICULTY_ORDER[idx]


def get_topic_name(curriculum: Dict[str, Any], topic_id: str) -> str:
    for t in get_topic_list(curriculum):
        if t["id"] == topic_id:
            return t.get("name", topic_id)
    return topic_id.replace("_", " ").title()


def get_bank_question(
    curriculum: Dict[str, Any],
    topic_id: str,
    difficulty: str,
    asked_texts: List[str],
) -> str:
    topics = get_topic_list(curriculum)
    topic = next((t for t in topics if t["id"] == topic_id), None)
    if not topic:
        return f"Tell me about your experience with {topic_id.replace('_', ' ')}."

    difficulties = safe_get(topic, "difficulties", {})
    pool = difficulties.get(difficulty) or difficulties.get("medium") or []
    if not pool:
        return f"Tell me more about your experience with {topic.get('name', topic_id)}."

    choice = pick_random(pool, exclude=asked_texts)
    return choice or pick_random(pool)


def build_question(
    curriculum: Dict[str, Any],
    topic_id: str,
    difficulty: str,
    last_answer: Optional[str],
    last_score: Optional[int],
    history: List[Dict[str, str]],
    asked_texts: List[str],
    is_followup: bool,
    candidate_context: str = "",
) -> Dict[str, Any]:
    topic_name = get_topic_name(curriculum, topic_id)
    bank_question = get_bank_question(curriculum, topic_id, difficulty, asked_texts)

    text = generate_question_text(
        topic_name=topic_name,
        difficulty=difficulty,
        bank_question=bank_question,
        last_answer=last_answer,
        last_score=last_score,
        history=history,
        is_followup=is_followup,
        candidate_context=candidate_context,
    )

    return {
        "topic": topic_id,
        "topic_name": topic_name,
        "difficulty": difficulty,
        "text": text,
        "bank_question": bank_question,
        "is_followup": is_followup,
    }
