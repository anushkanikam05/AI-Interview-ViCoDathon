"""
curriculum_adapter.py

The cohort curriculum (curriculum.json) is the source of truth: 31 days,
8 modules, each day carrying a real title, type, tools and objectives.

The rest of the interview engine (question_generator, agent) was written
against a `{"topics": [...]}` shape where every topic has a question bank
keyed by difficulty. This adapter bridges the two WITHOUT changing that
contract: every curriculum DAY becomes one interview topic
(id = "day_<n>"), and its question bank is derived from that day's real
objectives and tools. Nothing here invents curriculum content.
"""

from typing import Any, Dict, List, Optional

_ARTICLE_STRIP = ("The ", "A ", "An ")


def _clean_title(title: str) -> str:
    for a in _ARTICLE_STRIP:
        if title.startswith(a):
            return title[len(a):]
    return title


def _lower_first(text: str) -> str:
    text = text.strip().rstrip(".")
    return text[:1].lower() + text[1:] if text else text


def topic_id_for_day(day: int) -> str:
    return f"day_{day}"


def day_from_topic_id(topic_id: str) -> Optional[int]:
    if isinstance(topic_id, str) and topic_id.startswith("day_"):
        try:
            return int(topic_id.split("_", 1)[1])
        except ValueError:
            return None
    return None


def _module_for_day(modules: List[Dict[str, Any]], day: int) -> Dict[str, Any]:
    for m in modules:
        days = m.get("days") or []
        if len(days) == 2 and days[0] <= day <= days[1]:
            return m
        if day in days:
            return m
    return {"n": 0, "title": "General"}


def _build_bank(day: Dict[str, Any]) -> Dict[str, List[str]]:
    """Derives a difficulty-tiered question bank from the day's real
    objectives and tools. Same curriculum content, three depths of probing."""
    title = _clean_title(day.get("title", "this topic"))
    objectives: List[str] = [o for o in (day.get("objectives") or []) if o]
    tools: List[str] = [t for t in (day.get("tools") or []) if t]
    tools_text = ", ".join(tools[:4]) if tools else "the tooling you used"

    easy = [
        f"In your own words, what is {title} and why does it matter in a production AI system?",
        f"Let's start simple — walk me through what you built or learned around {title}.",
    ]
    medium = [
        f"You worked with {tools_text} here. How did those pieces fit together for {title}?",
    ]
    hard = [
        f"What are the main trade-offs in how you approached {title}, and what would you do differently at scale?",
    ]

    for obj in objectives[:5]:
        easy.append(f"Can you explain what it means to {_lower_first(obj)}?")
        medium.append(f"Walk me through concretely how you would {_lower_first(obj)}.")
        hard.append(
            f"When you {_lower_first(obj)}, what fails first in production, and how would you detect it?"
        )

    return {"easy": easy, "medium": medium, "hard": hard}


def build_curriculum(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Cohort curriculum -> interview-topic curriculum. One topic per day."""
    modules = raw.get("modules") or []
    days = raw.get("days") or []

    topics: List[Dict[str, Any]] = []
    for day in days:
        n = day.get("day")
        if n is None:
            continue
        module = _module_for_day(modules, n)
        topics.append(
            {
                "id": topic_id_for_day(n),
                "name": day.get("title", f"Day {n}"),
                "day": n,
                "type": day.get("type", ""),
                "moduleNumber": module.get("n", 0),
                "moduleTitle": module.get("title", "General"),
                "tools": day.get("tools") or [],
                "objectives": day.get("objectives") or [],
                "difficulties": _build_bank(day),
            }
        )

    return {
        "cohort": raw.get("cohort", ""),
        "modules": modules,
        "days": days,
        "topics": topics,
    }


def topic_by_id(curriculum: Dict[str, Any], topic_id: str) -> Optional[Dict[str, Any]]:
    for t in curriculum.get("topics", []):
        if t["id"] == topic_id:
            return t
    return None


def module_of(curriculum: Dict[str, Any], topic_id: str) -> str:
    topic = topic_by_id(curriculum, topic_id)
    return topic.get("moduleTitle", "General") if topic else "General"


def topic_detail(curriculum: Dict[str, Any], topic_id: str) -> Dict[str, Any]:
    topic = topic_by_id(curriculum, topic_id)
    if not topic:
        return {"id": topic_id, "name": topic_id, "day": None, "module": "General"}
    return {
        "id": topic["id"],
        "name": topic["name"],
        "day": topic["day"],
        "module": topic["moduleTitle"],
        "moduleNumber": topic["moduleNumber"],
    }


def eligible_topic_ids(curriculum: Dict[str, Any], candidate: Dict[str, Any]) -> List[str]:
    """Days the candidate may fairly be assessed on.

    Priority: days they actually completed (from real cohort progress).
    Explicitly skipped days are never treated as mastered and are excluded.
    When there is no progress data at all (walk-in candidate), every
    non-SETUP day is eligible so the interview still spans the curriculum.
    """
    topics = curriculum.get("topics", [])
    all_ids = [t["id"] for t in topics]

    completed = candidate.get("completed_days") or []
    skipped = set(candidate.get("skipped_days") or [])

    completed_ids = [t for t in (topic_id_for_day(d) if isinstance(d, int) else d for d in completed) if t in all_ids]
    skipped_ids = {topic_id_for_day(d) if isinstance(d, int) else d for d in skipped}

    eligible = [t for t in completed_ids if t not in skipped_ids]
    if eligible:
        return eligible

    return [
        t["id"]
        for t in topics
        if t.get("type") != "SETUP" and t["id"] not in skipped_ids
    ] or all_ids
