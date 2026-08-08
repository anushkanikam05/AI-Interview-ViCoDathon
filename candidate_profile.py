"""
candidate_profile.py

Normalizes candidate data from two sources into ONE internal shape the
interview engine already understands:

1. The cohort roster (candidates.json) — real learning progress:
   { "member": {...}, "missions": [...], "signals": {...} }
2. The candidate profile the user fills in on the new profile screen
   (name, contact, domain/role, education, college, experience level,
   skills, interests, links).

Internal shape (unchanged keys are the ones the engine already used):
{
  "id", "name", "role", "experience_years",
  "completed_days": ["day_7", ...],      # topic ids
  "skipped_days":   ["day_29", ...],
  "self_rated_strengths": [...], "self_rated_weaknesses": [...],
  "education", "contact", "college", "experience_level",
  "skills": [...], "interests": [...], "links",
  "signals": {...}, "missions": [...], "hasCohortProgress": bool
}
"""

from typing import Any, Dict, List, Optional

from curriculum_adapter import topic_id_for_day


def _as_list(value: Any) -> List[str]:
    if not value:
        return []
    if isinstance(value, str):
        return [p.strip() for p in value.replace("\n", ",").split(",") if p.strip()]
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    return []


def normalize_roster_entry(entry: Dict[str, Any]) -> Dict[str, Any]:
    """Cohort roster entry -> internal candidate shape."""
    member = entry.get("member") or {}
    missions = entry.get("missions") or []
    signals = entry.get("signals") or {}

    completed, skipped, struggled, strong = [], [], [], []
    for m in missions:
        day = m.get("day")
        if day is None:
            continue
        topic = topic_id_for_day(day)
        if m.get("skipped"):
            skipped.append(topic)
            continue
        if m.get("passed"):
            completed.append(topic)
            attempts = m.get("attempts") or 1
            if attempts >= 3:
                struggled.append(topic)
            elif attempts == 1:
                strong.append(topic)

    return {
        "id": member.get("id", "anonymous"),
        "name": member.get("name", "Candidate"),
        "role": member.get("jobRole", "Software Engineer"),
        "experience_years": member.get("yearsExperience", 0),
        "education": member.get("education", ""),
        "status": member.get("status", ""),
        "completed_days": completed,
        "skipped_days": skipped,
        "self_rated_strengths": strong,
        "self_rated_weaknesses": struggled,
        "signals": signals,
        "missions": missions,
        "hasCohortProgress": bool(missions),
    }


def roster(candidates_data: Dict[str, Any]) -> List[Dict[str, Any]]:
    raw = candidates_data.get("candidates") or []
    out = []
    for entry in raw:
        if isinstance(entry, dict) and "member" in entry:
            out.append(normalize_roster_entry(entry))
        elif isinstance(entry, dict):
            # Legacy flat shape — kept for backward compatibility.
            out.append(
                {
                    "hasCohortProgress": bool(entry.get("completed_days")),
                    "signals": {},
                    "missions": [],
                    **entry,
                }
            )
    return out


def roster_brief(candidates_data: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [
        {
            "id": c["id"],
            "name": c["name"],
            "jobRole": c.get("role", ""),
            "yearsExperience": c.get("experience_years", 0),
            "education": c.get("education", ""),
            "completedDays": len(c.get("completed_days") or []),
            "skippedDays": len(c.get("skipped_days") or []),
            "signals": c.get("signals", {}),
        }
        for c in roster(candidates_data)
    ]


def _match(known: List[Dict[str, Any]], payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    cid = payload.get("candidateId") or payload.get("id")
    if cid:
        for c in known:
            if str(c.get("id")) == str(cid):
                return c
    name = payload.get("name")
    if name:
        for c in known:
            if str(c.get("name", "")).lower() == str(name).lower():
                return c
    return None


def build_candidate(
    candidates_data: Dict[str, Any], payload: Dict[str, Any]
) -> Dict[str, Any]:
    """Merges the profile the candidate submitted with their real cohort
    progress (when we can match them). Profile fields never overwrite real
    progress data, and progress is never fabricated when there's no match."""
    payload = payload or {}
    known = roster(candidates_data)
    matched = _match(known, payload)

    base: Dict[str, Any] = {
        "id": payload.get("candidateId") or payload.get("id") or "anonymous",
        "name": payload.get("name") or "Candidate",
        "role": payload.get("role") or payload.get("domain") or "Software Engineer",
        "experience_years": payload.get("experience_years", 0),
        "education": payload.get("education", ""),
        "completed_days": [],
        "skipped_days": [],
        "self_rated_strengths": [],
        "self_rated_weaknesses": [],
        "signals": {},
        "missions": [],
        "hasCohortProgress": False,
    }

    if matched:
        base.update(matched)
        # The submitted profile still wins for contact-style / self-described
        # fields, but not for mission progress.
        for key in ("name", "role", "education"):
            if payload.get(key):
                base[key] = payload[key]

    # Additive profile fields from the new profile screen. Optional and
    # backward compatible — absent fields simply stay empty.
    base["contact"] = payload.get("contact", "")
    base["college"] = payload.get("college", "")
    base["experience_level"] = payload.get("experienceLevel") or payload.get(
        "experience_level", ""
    )
    base["skills"] = _as_list(payload.get("skills"))
    base["interests"] = _as_list(payload.get("interests"))
    base["links"] = payload.get("links", "")

    if not base.get("experience_years") and base["experience_level"]:
        base["experience_years"] = _years_from_level(base["experience_level"])

    return base


def _years_from_level(level: str) -> int:
    level = (level or "").lower()
    if "student" in level or "fresher" in level or "0" in level:
        return 0
    if "junior" in level or "1" in level:
        return 1
    if "mid" in level or "3" in level:
        return 3
    if "senior" in level:
        return 6
    if "lead" in level or "staff" in level or "principal" in level:
        return 9
    return 0


def starting_difficulty(candidate: Dict[str, Any]) -> str:
    """Experience + education + first-try signal set the opening depth.
    Derived only from real supplied data; defaults to 'easy'."""
    years = candidate.get("experience_years") or 0
    signals = candidate.get("signals") or {}
    completed = signals.get("missionsCompleted") or 0
    first_try = signals.get("missionsFirstTry") or 0
    first_try_ratio = (first_try / completed) if completed else 0

    education = (candidate.get("education") or "").lower()
    advanced_degree = any(k in education for k in ("ms", "m.tech", "mtech", "phd", "master"))

    if years >= 7 or (years >= 4 and first_try_ratio >= 0.6):
        return "hard"
    if years >= 3 or advanced_degree or first_try_ratio >= 0.5:
        return "medium"
    return "easy"


def profile_context(candidate: Dict[str, Any]) -> str:
    """Compact, human-readable candidate context for the LLM prompt."""
    bits = [f"Name: {candidate.get('name', 'Candidate')}"]
    if candidate.get("role"):
        bits.append(f"Target domain/role: {candidate['role']}")
    if candidate.get("experience_years"):
        bits.append(f"Years of experience: {candidate['experience_years']}")
    if candidate.get("experience_level"):
        bits.append(f"Experience level: {candidate['experience_level']}")
    if candidate.get("education"):
        bits.append(f"Education: {candidate['education']}")
    if candidate.get("college"):
        bits.append(f"College: {candidate['college']}")
    if candidate.get("skills"):
        bits.append(f"Self-reported skills: {', '.join(candidate['skills'][:10])}")
    if candidate.get("interests"):
        bits.append(f"Areas of interest: {', '.join(candidate['interests'][:10])}")
    signals = candidate.get("signals") or {}
    if signals:
        bits.append(
            "Cohort signals: "
            f"{signals.get('missionsCompleted', 0)} missions completed, "
            f"{signals.get('missionsFirstTry', 0)} passed first try, "
            f"{signals.get('commitDays', 0)} commit days"
        )
    if candidate.get("skipped_days"):
        bits.append(
            "Skipped cohort days (do NOT assess these): "
            + ", ".join(candidate["skipped_days"])
        )
    return "\n".join(bits)
