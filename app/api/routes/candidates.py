from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_session_or_404
from app.core.auth import get_current_user_optional
from app.core.config import Settings, get_settings
from app.db.database import get_db
from app.models.candidate import Candidate
from app.models.session import InterviewSession, SessionStatus
from app.schemas.candidate import (
    CreateSessionRequest,
    CreateSessionResponse,
    SessionStateResponse,
)

router = APIRouter(prefix="/api/v1/sessions", tags=["sessions"])


@router.post("", response_model=CreateSessionResponse, status_code=status.HTTP_201_CREATED)
def create_session(
    payload: CreateSessionRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    current_user: dict | None = Depends(get_current_user_optional),
) -> CreateSessionResponse:
    if not payload.consent_given:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Privacy consent is required before starting an interview session.",
        )

    candidate = Candidate(name=payload.candidate_name)
    db.add(candidate)
    db.flush()

    account_id = (
        current_user.get("sub")
        if current_user and current_user.get("role") == "candidate"
        else None
    )

    session = InterviewSession(
        candidate_id=candidate.id,
        account_id=account_id,
        target_role=payload.target_role,
        experience_level=payload.experience_level,
        interview_type=payload.interview_type,
        status=SessionStatus.CREATED.value,
        consent_given=payload.consent_given,
        planned_question_count=settings.default_question_count,
    )
    db.add(session)
    db.commit()
    db.refresh(session)

    return CreateSessionResponse(
        session_id=session.id,
        candidate_name=candidate.name,
        target_role=session.target_role,
        experience_level=session.experience_level,
        interview_type=session.interview_type,
        status=session.status,
        message="Interview session created",
    )


@router.get("/{session_id}", response_model=SessionStateResponse)
def get_session_state(
    session: InterviewSession = Depends(get_session_or_404),
) -> SessionStateResponse:
    return SessionStateResponse(
        session_id=session.id,
        candidate_name=session.candidate.name,
        target_role=session.target_role,
        experience_level=session.experience_level,
        interview_type=session.interview_type,
        mode=session.mode,
        mode_reason=session.mode_reason,
        status=session.status,
        planned_question_count=session.planned_question_count,
        answered_count=len(session.answers),
        has_profile=session.resume_profile_json is not None,
        has_report=session.report is not None,
    )
