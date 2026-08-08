"""
rubric.py
Defines the scoring rubric used to evaluate each candidate answer.

Dimensions:
- correctness   (0-3)
- clarity       (0-3)
- depth         (0-2)
- communication (0-2)

Total score range: 0-10
"""

from typing import Dict

MAX_SCORES = {
    "correctness": 3,
    "clarity": 3,
    "depth": 2,
    "communication": 2,
}


def total_score(breakdown: Dict[str, int]) -> int:
    total = sum(breakdown.get(k, 0) for k in MAX_SCORES)
    return max(0, min(10, total))


def empty_breakdown() -> Dict[str, int]:
    return {k: 0 for k in MAX_SCORES}


def classify_score(score: int) -> str:
    """Bucket a 0-10 score into a qualitative band used by adaptation logic."""
    if score >= 8:
        return "strong"
    if score >= 5:
        return "medium"
    return "weak"
