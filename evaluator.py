"""
evaluator.py
Scores a candidate's answer against the rubric defined in rubric.py.

Uses the LLM (if configured) to produce a genuinely judged score; otherwise
falls back to a heuristic evaluator so the system always returns a valid,
bounded score without ever crashing.
"""

import json
import re
from typing import Any, Dict, Optional

from llm_engine import call_llm
from rubric import MAX_SCORES, empty_breakdown, total_score

FILLER_PATTERNS = re.compile(r"\b(um|uh|i don't know|idk|not sure|no idea)\b", re.IGNORECASE)


def _heuristic_evaluate(question: str, answer: str, topic: str) -> Dict[str, int]:
    breakdown = empty_breakdown()
    answer = (answer or "").strip()

    if not answer:
        return breakdown

    word_count = len(answer.split())

    # Correctness: crude proxy — presence of topic-relevant technical terms
    # and reasonable length. This is intentionally simple since there is no
    # ground-truth answer key; it rewards substantive, on-topic responses.
    if word_count >= 10:
        breakdown["correctness"] = 2
    if word_count >= 30:
        breakdown["correctness"] = 3
    if FILLER_PATTERNS.search(answer) and word_count < 15:
        breakdown["correctness"] = max(0, breakdown["correctness"] - 1)

    # Clarity: sentence structure heuristics
    sentence_count = len(re.split(r"[.!?]+", answer.strip())) - 1
    if sentence_count >= 1:
        breakdown["clarity"] = 1
    if sentence_count >= 2 and word_count >= 15:
        breakdown["clarity"] = 2
    if sentence_count >= 3 and word_count >= 40:
        breakdown["clarity"] = 3

    # Depth: mentions of trade-offs, examples, reasoning connectors
    depth_markers = ["because", "trade-off", "tradeoff", "for example", "e.g.",
                      "however", "in contrast", "alternative", "complexity"]
    depth_hits = sum(1 for m in depth_markers if m in answer.lower())
    breakdown["depth"] = min(2, depth_hits)

    # Communication: penalize very short/very rambling, reward moderate length
    if 15 <= word_count <= 150:
        breakdown["communication"] = 2
    elif word_count > 0:
        breakdown["communication"] = 1

    return breakdown


def _llm_evaluate(question: str, answer: str, topic: str) -> Optional[Dict[str, int]]:
    system_prompt = (
        "You are grading a candidate's interview answer using a strict rubric. "
        "Score each dimension as an integer within its max: "
        "correctness (0-3), clarity (0-3), depth (0-2), communication (0-2). "
        "Respond with ONLY a JSON object like "
        '{"correctness": 0, "clarity": 0, "depth": 0, "communication": 0} '
        "and nothing else — no prose, no markdown fences."
    )
    user_prompt = (
        f"Topic: {topic}\nQuestion: {question}\nCandidate answer: {answer}\n\n"
        "Score this answer now."
    )
    raw = call_llm(system_prompt, user_prompt, max_tokens=100)
    if not raw:
        return None
    try:
        cleaned = raw.strip().strip("`")
        if cleaned.lower().startswith("json"):
            cleaned = cleaned[4:].strip()
        data = json.loads(cleaned)
        breakdown = empty_breakdown()
        for key, max_val in MAX_SCORES.items():
            val = int(data.get(key, 0))
            breakdown[key] = max(0, min(max_val, val))
        return breakdown
    except (ValueError, TypeError, json.JSONDecodeError):
        return None


def evaluate_answer(question: str, answer: str, topic: str) -> Dict[str, Any]:
    """Returns {"score": int, "breakdown": {...}}. Never raises."""
    try:
        breakdown = _llm_evaluate(question, answer, topic) or _heuristic_evaluate(
            question, answer, topic
        )
    except Exception:
        breakdown = _heuristic_evaluate(question, answer, topic)

    return {
        "score": total_score(breakdown),
        "breakdown": breakdown,
    }
