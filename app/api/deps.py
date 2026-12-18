from fastapi import Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.database import get_db
from app.models.session import InterviewSession
from app.services.groq_service import GroqService


def get_groq_service(settings: Settings = Depends(get_settings)) -> GroqService:
    return GroqService(settings)


def get_session_or_404(
    session_id: str,
    db: Session = Depends(get_db),
) -> InterviewSession:
    session = db.query(InterviewSession).filter(InterviewSession.id == session_id).first()
    if not session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Interview session not found.",
        )
    return session
