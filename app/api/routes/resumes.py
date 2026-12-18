from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app.api.deps import get_groq_service, get_session_or_404
from app.core.config import Settings, get_settings
from app.db.database import get_db
from app.models.session import InterviewSession
from app.schemas.resume import (
    ResumeProfile,
    ResumeProfileUpdateRequest,
    ResumeUploadResponse,
)
from app.services.groq_service import GroqService, GroqServiceError
from app.services.pdf_service import PDFValidationError
from app.services.resume_service import process_resume_upload, update_resume_profile

router = APIRouter(prefix="/api/v1/sessions", tags=["resumes"])


@router.post("/{session_id}/resume", response_model=ResumeUploadResponse)
async def upload_resume(
    file: UploadFile = File(...),
    session: InterviewSession = Depends(get_session_or_404),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    groq_service: GroqService = Depends(get_groq_service),
) -> ResumeUploadResponse:
    file_bytes = await file.read()
    try:
        return process_resume_upload(
            db=db,
            session=session,
            filename=file.filename,
            content_type=file.content_type,
            file_bytes=file_bytes,
            settings=settings,
            groq_service=groq_service,
        )
    except PDFValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except GroqServiceError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc


@router.get("/{session_id}/profile", response_model=ResumeProfile)
def get_resume_profile(
    session: InterviewSession = Depends(get_session_or_404),
) -> ResumeProfile:
    if not session.resume_profile_json:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Resume profile has not been extracted yet for this session.",
        )
    return ResumeProfile.model_validate(session.resume_profile_json)


@router.put("/{session_id}/profile", response_model=ResumeProfile)
def edit_resume_profile(
    payload: ResumeProfileUpdateRequest,
    session: InterviewSession = Depends(get_session_or_404),
    db: Session = Depends(get_db),
) -> ResumeProfile:
    if not session.resume_profile_json:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Upload a resume before editing the profile.",
        )
    return update_resume_profile(db, session, payload)
