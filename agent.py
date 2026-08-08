"""
agent.py
Orchestrates the adaptive interview: session lifecycle, turn handling,
adaptation decisions (follow-up vs new topic, difficulty changes), and
final feedback generation.
"""

from typing import Any, Dict, List

import candidate_profile as cp
import curriculum_adapter as ca
import panel as pnl
import question_generator as qg
import session_manager as sm
from evaluator import evaluate_answer
from llm_engine import generate_feedback_summary
from rubric import classify_score
from utils import find_candidate, load_json

MAX_FOLLOWUP_DEPTH = 2  # cap consecutive follow-ups on the same topic
MIN_QUESTIONS_PER_TOPIC_BEFORE_SWITCH = 1

# curriculum.json is the supplied 31-day / 8-module cohort curriculum.
# The adapter turns each real curriculum DAY into one interview topic with a
# question bank derived from that day's actual objectives and tools.
RAW_CURRICULUM = load_json("curriculum.json")
CURRICULUM = ca.build_curriculum(RAW_CURRICULUM)
CANDIDATES = load_json("candidates.json")


def start_interview(
    session_id: str,
    candidate_payload: Dict[str, Any],
    mode: str = "solo",
    interviewer_gender: str = "female",
) -> Dict[str, Any]:
    candidate = find_candidate(CANDIDATES, candidate_payload)
    session = sm.create_session(session_id, candidate)

    mode = "panel" if mode == "panel" else "solo"
    session["mode"] = mode
    if mode == "panel":
        session["panel"] = pnl.build_panel()
    else:
        session["panel"] = [pnl.pick_solo_interviewer(interviewer_gender)["id"]]

    # Only days the candidate actually completed are eligible; explicitly
    # skipped days are never treated as mastered.
    eligible = ca.eligible_topic_ids(CURRICULUM, candidate)
    session["eligible_topics"] = eligible
    session["candidate_context"] = cp.profile_context(candidate)

    starting_topic = qg.choose_starting_topic(CURRICULUM, candidate, eligible)
    session["current_topic"] = starting_topic
    # Experience level / education / cohort signals set the opening depth.
    session["difficulty"] = cp.starting_difficulty(candidate)

    # Rotation is index-based: current_speaker = panel[question_count % len(panel)].
    # question_count is 0 for the very first question, so this is always
    # panel[0] in panel mode (the Lead Interviewer opens), and the single
    # fixed interviewer in solo mode.
    speaker_id = pnl.get_speaker_for_question_index(session["panel"], 0)
    speaker = pnl.get_interviewer_by_id(speaker_id)
    session["active_speaker_id"] = speaker_id

    question = qg.build_question(
        curriculum=CURRICULUM,
        topic_id=starting_topic,
        difficulty=session["difficulty"],
        last_answer=None,
        last_score=None,
        history=session["history"],
        asked_texts=session["asked_texts"],
        is_followup=False,
        candidate_context=session["candidate_context"],
    )

    candidate_name = candidate.get("name", "there")
    if mode == "panel":
        co_panelists = [
            f"{pnl.get_interviewer_by_id(pid)['name']} ({pnl.get_interviewer_by_id(pid)['role']})"
            for pid in session["panel"]
            if pid != speaker_id
        ]
        greeting = (
            f"Hi {candidate_name}, welcome. I'm {speaker['name']}, {speaker['role']}, "
            f"and I'll be leading today's panel alongside {', '.join(co_panelists)}. "
            f"We'll take turns asking questions, so don't be surprised if someone jumps in with a follow-up. "
            f"Let's get started.\n\n{question['text']}"
        )
    else:
        greeting = (
            f"Hi {candidate_name}, thanks for joining. I'm {speaker['name']}, {speaker['role']}. "
            f"I'll be asking you a series of technical and behavioral questions today. "
            f"Let's get started.\n\n{question['text']}"
        )

    _record_question(session, question, greeting, speaker_id)
    sm.update_session(session_id, session)

    return _progress_response(session, greeting, done=False)


def handle_turn(session_id: str, message: str) -> Dict[str, Any]:
    session = sm.get_session(session_id)
    if not session:
        # No active session — never crash, start a fresh one with defaults.
        return start_interview(session_id, {})

    if session.get("done"):
        return _final_response(session)

    # Evaluate the answer to the most recent question.
    last_question = session["questions"][-1] if session["questions"] else None
    topic_id = last_question["topic"] if last_question else session["current_topic"]
    question_text = last_question["text"] if last_question else ""

    result = evaluate_answer(question_text, message, topic_id)
    score = result["score"]

    session["answers"].append(message)
    session["scores"].append(result)
    session["history"].append({"role": "candidate", "text": message})
    session["topic_question_count"][topic_id] = session["topic_question_count"].get(topic_id, 0) + 1
    if topic_id not in session["topics_covered"]:
        session["topics_covered"].append(topic_id)
    else:
        session["topics_covered"].append(topic_id)

    # Check completion BEFORE generating another question.
    if sm.is_interview_complete(session):
        session["done"] = True
        sm.update_session(session_id, session)
        return _final_response(session)

    # Decide: follow-up on same topic, or move to a new topic.
    band = classify_score(score)
    session["difficulty"] = qg.adjust_difficulty(session["difficulty"], score)

    is_panel = session.get("mode") == "panel"
    panel_ids = session.get("panel", [])

    # In panel mode the speaker is fixed by rotation, not by topic —
    # current_speaker = panel[question_count % len(panel)]. Only that
    # speaker asks, speaks, and is highlighted this turn.
    speaker_id = pnl.get_speaker_for_question_index(panel_ids, session["question_count"])
    speaker = pnl.get_interviewer_by_id(speaker_id)
    role = pnl.role_of(speaker_id) if is_panel else None

    same_topic_count = session["topic_question_count"].get(topic_id, 0)
    should_followup = (
        band in ("strong", "weak")
        and session["followup_depth"] < MAX_FOLLOWUP_DEPTH
        and same_topic_count < 3
    )
    # Role-based bias: the Problem Solver and Challenger lean toward
    # digging into the same topic (clarification / pushback); the Lead
    # and System Designer lean toward moving the conversation forward.
    if is_panel and role:
        if pnl.role_prefers_followup(role) and session["followup_depth"] < MAX_FOLLOWUP_DEPTH and same_topic_count < 3:
            should_followup = True
        elif not pnl.role_prefers_followup(role):
            should_followup = False

    if should_followup:
        session["followup_depth"] += 1
        next_topic = topic_id
        is_followup = True
    else:
        session["followup_depth"] = 0
        preferred = pnl.role_preferred_topic(role) if is_panel and role else None
        eligible_now = session.get("eligible_topics") or []
        if preferred and eligible_now and preferred not in eligible_now:
            preferred = None
        if preferred and preferred not in session["topics_covered"]:
            next_topic = preferred
        else:
            next_topic = qg.choose_next_topic(
                CURRICULUM,
                session["topics_covered"],
                session.get("eligible_topics"),
            )
        is_followup = False

    session["current_topic"] = next_topic
    session["active_speaker_id"] = speaker_id

    question = qg.build_question(
        curriculum=CURRICULUM,
        topic_id=next_topic,
        difficulty=session["difficulty"],
        last_answer=message,
        # In panel mode the role-based intro below already reacts to the
        # previous answer, so we suppress the generic reaction prefix here
        # to avoid saying the same thing twice.
        last_score=None if is_panel else score,
        history=session["history"],
        asked_texts=session["asked_texts"],
        is_followup=is_followup,
        candidate_context=session.get("candidate_context", ""),
    )

    reply_text = question["text"]
    if is_panel:
        # Every rotation in panel mode is a cross-question: the new
        # speaker explicitly references the candidate's previous answer
        # in a way that matches their role/personality before asking.
        prev_topic_name = qg.get_topic_name(CURRICULUM, topic_id)
        role_intro = pnl.build_role_intro(role, prev_topic_name, band)
        reply_text = f"({speaker['name']}, {speaker['role']}) {role_intro} {question['text']}"

    _record_question(session, question, reply_text, speaker_id)
    sm.update_session(session_id, session)

    return _progress_response(session, reply_text, done=False)


def _progress_response(session: Dict[str, Any], reply: str, done: bool) -> Dict[str, Any]:
    """Builds the response payload. `reply` and `done` are the only fields
    required by the API contract; everything else is additive and safe for
    any strict consumer to ignore. `speaker` is who's talking right now;
    `panel` is the full roster (one entry in solo mode)."""
    active_speaker_id = session.get("active_speaker_id", "")
    return {
        "reply": reply,
        "done": done,
        "topicsCovered": sorted(set(session.get("topics_covered", []))),
        "topicsCoveredDetail": _covered_detail(session),
        "curriculumDaysCovered": _days_covered(session),
        "difficulty": session.get("difficulty", "easy"),
        "questionCount": session.get("question_count", 0),
        "mode": session.get("mode", "solo"),
        "speaker": pnl.interviewer_brief(active_speaker_id),
        "panel": pnl.panel_brief(session.get("panel", [])),
        "activeSpeakerId": active_speaker_id,
    }


def _covered_detail(session: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Real curriculum metadata (day number, title, module) for every topic
    touched so far — lets the UI show curriculum coverage without guessing."""
    seen: List[str] = []
    for t in session.get("topics_covered", []):
        if t not in seen:
            seen.append(t)
    return [ca.topic_detail(CURRICULUM, t) for t in seen]


def _days_covered(session: Dict[str, Any]) -> int:
    days = {
        d.get("day")
        for d in _covered_detail(session)
        if d.get("day") is not None
    }
    return len(days)


def _record_question(
    session: Dict[str, Any], question: Dict[str, Any], display_text: str, speaker_id: str
) -> None:
    question["speaker_id"] = speaker_id
    session["questions"].append(question)
    session["question_count"] += 1
    session["asked_texts"].append(question.get("bank_question", question["text"]))
    session["history"].append({"role": "interviewer", "text": display_text})


def _final_response(session: Dict[str, Any]) -> Dict[str, Any]:
    feedback = _build_feedback(session)
    # The lead panelist (first in the roster) delivers the closing message.
    closer_id = (session.get("panel") or [""])[0]
    return {
        "reply": "Interview completed.",
        "done": True,
        "feedback": feedback,
        "topicsCovered": sorted(set(session.get("topics_covered", []))),
        "topicsCoveredDetail": _covered_detail(session),
        "curriculumDaysCovered": _days_covered(session),
        "difficulty": session.get("difficulty", "easy"),
        "questionCount": session.get("question_count", 0),
        "mode": session.get("mode", "solo"),
        "speaker": pnl.interviewer_brief(closer_id),
        "panel": pnl.panel_brief(session.get("panel", [])),
        "activeSpeakerId": closer_id,
    }


def _build_feedback(session: Dict[str, Any]) -> Dict[str, Any]:
    candidate = session.get("candidate", {})
    questions = session.get("questions", [])
    scores = session.get("scores", [])

    topic_scores: Dict[str, List[int]] = {}
    for q, s in zip(questions, scores):
        topic = q.get("topic", "general")
        topic_scores.setdefault(topic, []).append(s.get("score", 0))

    topic_averages = {
        t: (sum(v) / len(v) if v else 0) for t, v in topic_scores.items()
    }

    strengths = [
        qg.get_topic_name(CURRICULUM, t) for t, avg in topic_averages.items() if avg >= 7
    ]
    gaps = [
        qg.get_topic_name(CURRICULUM, t) for t, avg in topic_averages.items() if avg < 5
    ]

    # Recommendations: weakest days actually assessed first, then days the
    # candidate skipped in the cohort, then eligible days not yet assessed.
    # SETUP days are excluded — they're environment setup, not interview depth.
    weak_assessed = sorted(
        (t for t, avg in topic_averages.items() if avg < 6.5),
        key=lambda t: topic_averages[t],
    )
    skipped = [t for t in (candidate.get("skipped_days") or []) if isinstance(t, str)]
    eligible = session.get("eligible_topics") or [
        t["id"] for t in qg.get_topic_list(CURRICULUM) if t.get("type") != "SETUP"
    ]
    unassessed = [t for t in eligible if t not in topic_averages]

    recs: List[str] = []
    for topic_id in weak_assessed + skipped + unassessed:
        label = qg.get_topic_name(CURRICULUM, topic_id)
        if topic_id in skipped:
            label = f"{label} (skipped in the cohort — not yet assessed)"
        if label not in recs:
            recs.append(label)
    next_recs = recs[:4]
    if not next_recs:
        next_recs = ["Continue practicing advanced system design scenarios."]

    # Curriculum performance: real per-module averages from actual scores.
    module_scores: Dict[str, List[int]] = {}
    for t, vals in topic_scores.items():
        module_scores.setdefault(ca.module_of(CURRICULUM, t), []).extend(vals)

    curriculum_performance = [
        {
            "area": module,
            "module": module,
            "score": round(sum(vals) / len(vals), 1) if vals else 0,
            "band": _band_label(sum(vals) / len(vals) if vals else 0),
            "questions": len(vals),
        }
        for module, vals in module_scores.items()
    ]

    days_assessed = [
        ca.topic_detail(CURRICULUM, t) for t in topic_scores.keys()
    ]

    all_scores = [s.get("score", 0) for s in scores]
    overall = round(sum(all_scores) / len(all_scores), 1) if all_scores else 0

    named_scores = {
        qg.get_topic_name(CURRICULUM, t): v for t, v in topic_scores.items()
    }
    summary = generate_feedback_summary(
        candidate.get("name", "Candidate"),
        named_scores,
        cp.profile_context(candidate),
    )

    if not strengths:
        strengths = ["Engaged consistently and attempted every question."]
    if not gaps:
        gaps = ["No major gaps identified — solid, well-rounded performance."]

    # summary/strengths/gaps/next are the contract fields. Everything below
    # is additive and derived from the same real scores — no invented metrics.
    return {
        "summary": summary,
        "strengths": strengths,
        "gaps": gaps,
        "next": next_recs,
        "overallScore": overall,
        "maxScore": 10,
        "questionsAnswered": len(all_scores),
        "curriculumPerformance": curriculum_performance,
        "daysAssessed": days_assessed,
        "rubricBreakdown": _rubric_totals(scores),
    }


def _band_label(avg: float) -> str:
    if avg >= 8:
        return "Strong"
    if avg >= 6.5:
        return "Good"
    if avg >= 5:
        return "Fair"
    return "Needs improvement"


def _rubric_totals(scores: List[Dict[str, Any]]) -> Dict[str, float]:
    """Averages the actual rubric dimensions already produced by evaluator.py."""
    totals: Dict[str, List[int]] = {}
    for s in scores:
        for key, val in (s.get("breakdown") or {}).items():
            totals.setdefault(key, []).append(val)
    return {
        k: round(sum(v) / len(v), 2) for k, v in totals.items() if v
    }
