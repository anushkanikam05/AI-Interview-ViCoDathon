"""
llm_engine.py

Thin wrapper around an LLM call for generating interviewer-style text
(questions, reactions, follow-ups, feedback summaries).

Design goals:
- Works out of the box with NO API key required (uses a rule-based /
  templated generator so the whole system is runnable offline/in a demo).
- If ANTHROPIC_API_KEY is set in the environment, real LLM calls are used
  instead for more natural, dynamic phrasing.
- Never raises: any failure to reach the LLM falls back to the template
  engine so the interview can never crash mid-session.
"""

import os
import random
from typing import Any, Dict, List, Optional

ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY")
ANTHROPIC_MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-6")

_client = None
if ANTHROPIC_API_KEY:
    try:
        import anthropic  # type: ignore

        _client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
    except Exception:
        _client = None


REACTIONS_STRONG = [
    "Nice, that's a solid answer.",
    "Good — I like how you framed that.",
    "Interesting approach, that tracks.",
    "That's a clear explanation, thanks.",
]

REACTIONS_MEDIUM = [
    "Okay, that's a reasonable start.",
    "I see what you're getting at.",
    "Got it, let's build on that.",
]

REACTIONS_WEAK = [
    "Let's slow down and simplify this a bit.",
    "No worries, let's approach it differently.",
    "That's alright, let's revisit the basics here.",
]


def _pick_reaction(score: int) -> str:
    if score >= 8:
        return random.choice(REACTIONS_STRONG)
    if score >= 5:
        return random.choice(REACTIONS_MEDIUM)
    return random.choice(REACTIONS_WEAK)


def call_llm(system_prompt: str, user_prompt: str, max_tokens: int = 300) -> Optional[str]:
    """Attempt a real LLM call. Returns None on any failure so callers can
    fall back to deterministic templates."""
    if not _client:
        return None
    try:
        response = _client.messages.create(
            model=ANTHROPIC_MODEL,
            max_tokens=max_tokens,
            system=system_prompt,
            messages=[{"role": "user", "content": user_prompt}],
        )
        parts = []
        for block in response.content:
            if getattr(block, "type", None) == "text":
                parts.append(block.text)
        text = "\n".join(parts).strip()
        return text or None
    except Exception:
        return None


def generate_question_text(
    topic_name: str,
    difficulty: str,
    bank_question: str,
    last_answer: Optional[str],
    last_score: Optional[int],
    history: List[Dict[str, str]],
    is_followup: bool,
    candidate_context: str = "",
) -> str:
    """Produce the actual question text shown to the candidate.

    Tries the real LLM first (if configured) for natural, context-aware
    phrasing; falls back to a templated interviewer voice wrapped around the
    curriculum question bank otherwise.
    """
    system_prompt = (
        "You are a senior technical interviewer conducting a live, realistic "
        "technical interview. Ask exactly ONE clear question. If the previous "
        "answer was weak, simplify. If it was strong, go deeper. Avoid "
        "repeating earlier questions. Keep a natural, human interview tone. "
        "Do not include any preamble, labels, or explanations — output ONLY "
        "the question/reaction text the interviewer would say out loud. "
        "Frame the question for the candidate's stated domain and expected "
        "depth, and only ask about curriculum topics the candidate completed."
    )
    history_text = "\n".join(f"{h['role']}: {h['text']}" for h in history[-6:])
    user_prompt = (
        (f"Candidate profile:\n{candidate_context}\n\n" if candidate_context else "")
        + f"Cohort curriculum topic: {topic_name}\n"
        f"Difficulty: {difficulty}\n"
        f"Suggested question from question bank: {bank_question}\n"
        f"Previous answer: {last_answer or 'N/A'}\n"
        f"Previous score (0-10): {last_score if last_score is not None else 'N/A'}\n"
        f"Is this a follow-up on the same topic: {is_followup}\n"
        f"Recent interview history:\n{history_text}\n\n"
        "Now ask the next interview question."
    )

    llm_text = call_llm(system_prompt, user_prompt, max_tokens=200)
    if llm_text:
        return llm_text

    # ---- Template fallback (fully deterministic, no external dependency) ----
    prefix = ""
    if last_score is not None:
        prefix = _pick_reaction(last_score) + " "

    if is_followup:
        return f"{prefix}Let's go a bit deeper on {topic_name}: {bank_question}"
    return f"{prefix}Let's move to {topic_name}. {bank_question}"


def generate_feedback_summary(
    candidate_name: str,
    topic_scores: Dict[str, List[int]],
    candidate_context: str = "",
) -> str:
    """Produce the natural-language summary paragraph for final feedback."""
    system_prompt = (
        "You are a senior technical interviewer writing a concise final "
        "summary paragraph (3-5 sentences) of a candidate's interview "
        "performance. Be honest, specific, and constructive. Output ONLY "
        "the summary paragraph, no headers or lists."
    )
    scores_text = "\n".join(
        f"{topic}: scores {scores}" for topic, scores in topic_scores.items()
    )
    user_prompt = (
        (f"Candidate profile:\n{candidate_context}\n\n" if candidate_context else "")
        + f"Candidate: {candidate_name}\n"
        f"Per-topic scores (0-10 each):\n{scores_text}\n\n"
        "Write the final summary paragraph now."
    )
    llm_text = call_llm(system_prompt, user_prompt, max_tokens=250)
    if llm_text:
        return llm_text

    # ---- Template fallback ----
    if not topic_scores:
        return f"{candidate_name} completed the interview."

    averages = {
        topic: (sum(scores) / len(scores) if scores else 0)
        for topic, scores in topic_scores.items()
    }
    overall = sum(averages.values()) / len(averages) if averages else 0
    best_topic = max(averages, key=averages.get)
    worst_topic = min(averages, key=averages.get)

    return (
        f"{candidate_name} completed a {sum(len(s) for s in topic_scores.values())}-question "
        f"interview across {len(topic_scores)} topics, averaging {overall:.1f}/10 overall. "
        f"Performance was strongest in {best_topic.replace('_', ' ')} "
        f"({averages[best_topic]:.1f}/10) and weakest in {worst_topic.replace('_', ' ')} "
        f"({averages[worst_topic]:.1f}/10). Overall, the candidate communicated their "
        f"reasoning clearly and engaged well with follow-up questions."
    )
