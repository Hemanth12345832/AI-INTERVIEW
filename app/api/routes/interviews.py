from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app.api.deps import get_groq_service, get_session_or_404
from app.core.config import Settings, get_settings
from app.db.database import get_db
from app.models.session import InterviewSession, SessionStatus
from app.schemas.interview import (
    CompleteInterviewResponse,
    ModeSelectionRequest,
    ModeSelectionResponse,
    StartInterviewRequest,
    StartInterviewResponse,
    SubmitAnswerRequest,
    SubmitAnswerResponse,
    VideoAvatarState,
    VideoSyncResponse,
)
from app.services.groq_service import GroqService, GroqServiceError
from app.services.interview_service import (
    complete_interview,
    retry_video_connection,
    start_interview,
    submit_answer,
    sync_video_question,
)
from app.services.mode_service import evaluate_and_select_mode

router = APIRouter(prefix="/api/v1/sessions", tags=["interviews"])


@router.post("/{session_id}/mode", response_model=ModeSelectionResponse)
def select_mode(
    payload: ModeSelectionRequest,
    session: InterviewSession = Depends(get_session_or_404),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ModeSelectionResponse:
    if not session.resume_profile_json:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please upload and analyse a resume before selecting interview mode.",
        )

    decision = evaluate_and_select_mode(
        settings=settings,
        candidate_prefers_video=payload.candidate_prefers_video,
        browser_supports_video=payload.browser_supports_video,
    )
    session.mode = decision["recommended_mode"]
    session.mode_reason = decision["reason"]
    if session.can_transition_to(SessionStatus.READY):
        session.transition_to(SessionStatus.READY)
    db.commit()
    db.refresh(session)

    return ModeSelectionResponse(
        session_id=session.id,
        recommended_mode=decision["recommended_mode"],
        reason=decision["reason"],
        video_provider_ready=decision["video_provider_ready"],
        video_provider_status=decision["video_provider_status"],
        status=session.status,
    )


@router.post("/{session_id}/start", response_model=StartInterviewResponse)
def start_interview_endpoint(
    payload: StartInterviewRequest,
    session: InterviewSession = Depends(get_session_or_404),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    groq_service: GroqService = Depends(get_groq_service),
) -> StartInterviewResponse:
    try:
        return start_interview(
            db=db,
            session=session,
            requested_mode=payload.mode,
            settings=settings,
            groq_service=groq_service,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except GroqServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.post("/{session_id}/answers", response_model=SubmitAnswerResponse)
def submit_answer_endpoint(
    payload: SubmitAnswerRequest,
    session: InterviewSession = Depends(get_session_or_404),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    groq_service: GroqService = Depends(get_groq_service),
) -> SubmitAnswerResponse:
    try:
        return submit_answer(
            db=db,
            session=session,
            question_id=payload.question_id,
            answer_text=payload.answer_text,
            client_request_id=payload.client_request_id,
            settings=settings,
            groq_service=groq_service,
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except GroqServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.post("/{session_id}/complete", response_model=CompleteInterviewResponse)
def complete_interview_endpoint(
    session: InterviewSession = Depends(get_session_or_404),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    groq_service: GroqService = Depends(get_groq_service),
) -> CompleteInterviewResponse:
    try:
        if session.mode == "video" and session.status == SessionStatus.IN_PROGRESS.value:
            sync_video_question(
                db=db,
                session=session,
                settings=settings,
                groq_service=groq_service,
                finalize_all=True,
            )
        updated = complete_interview(db, session)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return CompleteInterviewResponse(
        session_id=updated.id,
        status=updated.status,
        message="Interview completed.",
        report_url=f"/api/v1/sessions/{updated.id}/report",
    )


@router.post("/{session_id}/video/retry", response_model=VideoAvatarState)
def retry_video_endpoint(
    session: InterviewSession = Depends(get_session_or_404),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> VideoAvatarState:
    return retry_video_connection(db, session, settings)


@router.get("/{session_id}/video/sync", response_model=VideoSyncResponse)
def sync_video_endpoint(
    session: InterviewSession = Depends(get_session_or_404),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    groq_service: GroqService = Depends(get_groq_service),
) -> VideoSyncResponse:
    return sync_video_question(db, session, settings, groq_service=groq_service)


@router.post("/{session_id}/transcribe")
async def transcribe_video_answer(
    audio: UploadFile = File(...),
    session: InterviewSession = Depends(get_session_or_404),
    groq_service: GroqService = Depends(get_groq_service),
) -> dict:
    """Transcribe candidate microphone audio via Groq Whisper for video/voice answers."""
    audio_bytes = await audio.read()
    if len(audio_bytes) > 10 * 1024 * 1024:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Audio recording exceeds 10 MB limit.",
        )
    try:
        transcript = groq_service.transcribe_audio(
            audio_bytes=audio_bytes,
            filename=audio.filename or "answer.webm",
        )
        return {"session_id": session.id, "transcript": transcript}
    except GroqServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
