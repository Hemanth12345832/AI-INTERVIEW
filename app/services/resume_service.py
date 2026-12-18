import logging
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.security import generate_safe_filename, remove_file_safely, safe_join_upload
from app.models.session import InterviewSession, SessionStatus
from app.schemas.resume import ResumeProfile, ResumeProfileUpdateRequest, ResumeUploadResponse
from app.services.groq_service import GroqService
from app.services.pdf_service import extract_text_from_pdf, validate_pdf_upload

logger = logging.getLogger(__name__)


def process_resume_upload(
    db: Session,
    session: InterviewSession,
    filename: str | None,
    content_type: str | None,
    file_bytes: bytes,
    settings: Settings,
    groq_service: GroqService,
) -> ResumeUploadResponse:
    """Validate, extract text, analyse with Groq, and clean up the uploaded PDF."""
    validate_pdf_upload(filename, content_type, file_bytes, settings)

    server_filename = generate_safe_filename(".pdf")
    target_path = safe_join_upload(settings.upload_path, server_filename)
    target_path.write_bytes(file_bytes)

    try:
        extraction = extract_text_from_pdf(target_path, settings)
        session.resume_file_path = str(target_path)
        if session.can_transition_to(SessionStatus.RESUME_UPLOADED):
            session.transition_to(SessionStatus.RESUME_UPLOADED)
        db.commit()

        profile: ResumeProfile = groq_service.analyse_resume(
            target_role=session.target_role,
            resume_text=extraction.text,
        )

        session.resume_profile_json = profile.model_dump()
        session.resume_summary = profile.summary
        if session.can_transition_to(SessionStatus.RESUME_ANALYSED):
            session.transition_to(SessionStatus.RESUME_ANALYSED)
        db.commit()
        db.refresh(session)

        return ResumeUploadResponse(
            session_id=session.id,
            status=session.status,
            extracted_chars=extraction.total_chars,
            pages_processed=extraction.pages_processed,
            profile=profile,
            message=(
                "Resume processed successfully."
                if not extraction.was_truncated
                else "Resume processed (long text was safely trimmed to fit model limits)."
            ),
        )
    finally:
        # Delete original uploaded PDF after extraction per privacy/retention policy
        if remove_file_safely(target_path):
            session.resume_file_path = None
            db.commit()


def update_resume_profile(
    db: Session,
    session: InterviewSession,
    updates: ResumeProfileUpdateRequest,
) -> ResumeProfile:
    """Allow candidate to review and correct extracted resume profile fields (FR-11)."""
    current = dict(session.resume_profile_json or {})
    update_data = updates.model_dump(exclude_none=True)
    current.update(update_data)
    validated = ResumeProfile.model_validate(current)

    session.resume_profile_json = validated.model_dump()
    session.resume_summary = validated.summary
    db.commit()
    db.refresh(session)
    return validated
