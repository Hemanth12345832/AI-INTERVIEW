from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_session_or_404
from app.core.security import remove_file_safely
from app.db.database import get_db
from app.models.session import InterviewSession
from app.schemas.report import ReportResponse
from app.services.report_service import generate_or_get_report

router = APIRouter(prefix="/api/v1/sessions", tags=["reports"])


@router.get("/{session_id}/report", response_model=ReportResponse)
def get_report(
    session: InterviewSession = Depends(get_session_or_404),
    db: Session = Depends(get_db),
) -> ReportResponse:
    try:
        return generate_or_get_report(db, session)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


@router.delete("/{session_id}")
def delete_session(
    session: InterviewSession = Depends(get_session_or_404),
    db: Session = Depends(get_db),
) -> dict:
    """Delete session, associated questions/answers/reports, and any uploaded resume file."""
    remove_file_safely(session.resume_file_path)
    candidate = session.candidate
    db.delete(session)
    db.flush()
    if candidate and not candidate.sessions:
        db.delete(candidate)
    db.commit()
    return {
        "session_id": session.id,
        "deleted": True,
        "message": "Interview session and all associated data have been permanently deleted.",
    }
