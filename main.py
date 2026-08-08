"""
main.py
FastAPI entrypoint. Exposes a single POST /api/interview endpoint that
handles both "start interview" and "conversation turn" requests, per the
strict API contract:

Start:
    { "sessionId": "string", "candidate": {...} }

Turn:
    { "sessionId": "string", "message": "string" }

Response (ongoing):
    { "reply": "string", "done": false }

Response (final):
    {
        "reply": "Interview completed.",
        "done": true,
        "feedback": { "summary": ..., "strengths": [...], "gaps": [...], "next": [...] }
    }
"""

from typing import Any, Dict, Optional

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

import agent
import avatar_engine
import candidate_profile as cp
import curriculum_adapter as ca
import panel as pnl
import session_manager as sm
import voice_engine

app = FastAPI(title="AI Adaptive Interview System")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class InterviewRequest(BaseModel):
    sessionId: str
    candidate: Optional[Dict[str, Any]] = None
    message: Optional[str] = None
    mode: Optional[str] = "solo"              # "solo" | "panel"
    interviewerGender: Optional[str] = "female"  # used only in solo mode


class VoiceRequest(BaseModel):
    text: str
    voiceId: str


class AvatarVideoRequest(BaseModel):
    text: str
    sourceUrl: str
    microsoftVoiceId: Optional[str] = "en-US-JennyNeural"


@app.get("/api/health")
def health() -> Dict[str, str]:
    return {"status": "ok"}


@app.post("/api/interview")
def interview(request: InterviewRequest) -> Dict[str, Any]:
    """Single endpoint handling both interview start and ongoing turns.
    Never raises to the client — any internal error is caught and returned
    as a safe, valid JSON response so the frontend never breaks."""
    try:
        session_id = request.sessionId

        # A request is treated as "start" if there's no existing session yet,
        # OR the caller explicitly supplied a candidate payload with no message.
        is_start = (not sm.session_exists(session_id)) and request.message is None

        if is_start:
            return agent.start_interview(
                session_id,
                request.candidate or {},
                mode=request.mode or "solo",
                interviewer_gender=request.interviewerGender or "female",
            )

        if request.message is None:
            # Existing session but no message and no candidate — nothing to do,
            # just resend the last question so the client can recover state.
            session = sm.get_session(session_id)
            if session and session.get("done"):
                return agent._final_response(session)
            if session and session.get("questions"):
                return {"reply": session["questions"][-1]["text"], "done": False}
            return agent.start_interview(
                session_id,
                request.candidate or {},
                mode=request.mode or "solo",
                interviewer_gender=request.interviewerGender or "female",
            )

        return agent.handle_turn(session_id, request.message)

    except Exception as exc:  # noqa: BLE001 - top-level safety net
        return {
            "reply": (
                "Sorry, something went wrong on my end. Could you repeat "
                "your last answer?"
            ),
            "done": False,
            "error": str(exc),
        }


@app.get("/api/candidates")
def list_candidates() -> Dict[str, Any]:
    """Cohort roster (from candidates.json) so a candidate can optionally link
    their real learning progress on the profile screen. Read-only."""
    try:
        return {"candidates": cp.roster_brief(agent.CANDIDATES)}
    except Exception:
        return {"candidates": []}


@app.get("/api/curriculum")
def get_curriculum() -> Dict[str, Any]:
    """The supplied 31-day / 8-module cohort curriculum, as-is plus the
    derived interview-topic index. Used by the UI to show real coverage."""
    try:
        return {
            "cohort": agent.RAW_CURRICULUM.get("cohort", ""),
            "modules": agent.RAW_CURRICULUM.get("modules", []),
            "days": [
                {
                    "day": t["day"],
                    "title": t["name"],
                    "module": t["moduleTitle"],
                    "moduleNumber": t["moduleNumber"],
                    "type": t["type"],
                    "tools": t["tools"],
                }
                for t in agent.CURRICULUM.get("topics", [])
            ],
        }
    except Exception:
        return {"cohort": "", "modules": [], "days": []}


@app.get("/api/interviewers")
def list_interviewers() -> Dict[str, Any]:
    """Returns the full interviewer roster so the frontend can build the
    mode/gender selection screen and avatar cards without hardcoding data."""
    return {
        "interviewers": pnl.panel_brief([i["id"] for i in pnl.get_all_interviewers()]),
        "voiceProviderConfigured": voice_engine.is_configured(),
        "lipSyncProviderConfigured": avatar_engine.is_configured(),
    }


@app.post("/api/voice")
def synthesize_voice(request: VoiceRequest) -> Dict[str, Any]:
    """Text -> speech via ElevenLabs. Returns audioBase64: null (not an
    error) when ELEVENLABS_API_KEY isn't set or the call fails, so the
    frontend can fall back to the browser's built-in speech synthesis."""
    try:
        audio_b64 = voice_engine.synthesize_speech_base64(request.text, request.voiceId)
        return {"audioBase64": audio_b64, "format": "mp3"}
    except Exception:
        return {"audioBase64": None, "format": "mp3"}


@app.post("/api/avatar-video")
def synthesize_avatar_video(request: AvatarVideoRequest) -> Dict[str, Any]:
    """Text + presenter image -> lip-synced talking video via D-ID. This is
    OPTIONAL, slow (10-30s), and requires a paid DID_API_KEY — returns
    videoUrl: null when not configured so the frontend keeps using the
    fast CSS/audio-driven avatar instead."""
    try:
        video_url = avatar_engine.generate_talking_avatar(
            text=request.text,
            source_url=request.sourceUrl,
            microsoft_voice_id=request.microsoftVoiceId or "en-US-JennyNeural",
        )
        return {"videoUrl": video_url}
    except Exception:
        return {"videoUrl": None}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
