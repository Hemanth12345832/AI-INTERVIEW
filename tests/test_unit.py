from pathlib import Path
import pymupdf as fitz
import pytest

from app.core.config import Settings
from app.core.security import safe_join_upload
from app.models.session import InterviewSession, SessionStatus
from app.schemas.resume import ResumeProfile
from app.services.evaluation_service import calculate_score, get_score_label
from app.services.mode_service import choose_interview_mode
from app.services.pdf_service import (
    PDFValidationError,
    extract_text_from_pdf,
    validate_pdf_upload,
)


def _make_pdf_bytes(text: str) -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    if text:
        page.insert_text((50, 60), text, fontsize=11)
    data = doc.tobytes()
    doc.close()
    return data


def test_pdf_validation_rejects_non_pdf(test_settings: Settings) -> None:
    with pytest.raises(PDFValidationError, match="Please upload a PDF file"):
        validate_pdf_upload("resume.docx", "application/msword", b"hello", test_settings)


def test_pdf_validation_rejects_bad_signature(test_settings: Settings) -> None:
    with pytest.raises(PDFValidationError, match="invalid PDF signature"):
        validate_pdf_upload("resume.pdf", "application/pdf", b"NOT_A_PDF", test_settings)


def test_pdf_validation_rejects_oversized(test_settings: Settings) -> None:
    oversized = b"%PDF-1.4\n" + b"0" * (test_settings.max_upload_bytes + 10)
    with pytest.raises(PDFValidationError, match="maximum allowed size"):
        validate_pdf_upload("big.pdf", "application/pdf", oversized, test_settings)


def test_pdf_extraction_valid_and_empty(tmp_path: Path, test_settings: Settings) -> None:
    valid_path = tmp_path / "valid.pdf"
    valid_path.write_bytes(
        _make_pdf_bytes("Aarav Mehta\nPython Developer\nBuilt FastAPI REST services with SQLite.")
    )
    res = extract_text_from_pdf(valid_path, test_settings)
    assert "FastAPI" in res.text
    assert res.pages_processed == 1
    assert not res.was_truncated

    empty_path = tmp_path / "empty.pdf"
    empty_path.write_bytes(_make_pdf_bytes(""))
    with pytest.raises(PDFValidationError, match="scanned image PDF"):
        extract_text_from_pdf(empty_path, test_settings)


def test_pdf_extraction_corrupt_and_truncation(tmp_path: Path, test_settings: Settings) -> None:
    corrupt_path = tmp_path / "corrupt.pdf"
    corrupt_path.write_bytes(b"%PDF-1.4\ncorrupted-binary-content")
    with pytest.raises(PDFValidationError):
        extract_text_from_pdf(corrupt_path, test_settings)

    long_settings = Settings(
        max_resume_chars=120,
        min_resume_chars=10,
        demo_mode=True,
    )
    long_path = tmp_path / "long.pdf"
    long_path.write_bytes(_make_pdf_bytes("\n".join(["Python FastAPI SQL"] * 20)))
    res = extract_text_from_pdf(long_path, long_settings)
    assert res.was_truncated is True
    assert len(res.text) == 120


def test_resume_profile_schema_validation() -> None:
    profile = ResumeProfile(
        summary="Python backend fresher",
        skills=["Python", "FastAPI"],
    )
    assert profile.skills == ["Python", "FastAPI"]
    assert profile.projects == []


def test_session_state_transitions() -> None:
    session = InterviewSession(
        candidate_id="cand-1",
        target_role="Backend Developer",
        status=SessionStatus.CREATED.value,
    )
    assert session.can_transition_to(SessionStatus.RESUME_UPLOADED)
    assert not session.can_transition_to(SessionStatus.COMPLETED)

    session.transition_to(SessionStatus.RESUME_UPLOADED)
    session.transition_to(SessionStatus.RESUME_ANALYSED)
    session.transition_to(SessionStatus.READY)
    session.transition_to(SessionStatus.IN_PROGRESS)
    session.transition_to(SessionStatus.COMPLETED)

    with pytest.raises(ValueError, match="Invalid session state transition"):
        session.transition_to(SessionStatus.IN_PROGRESS)


def test_mode_selection_rules() -> None:
    mode, _ = choose_interview_mode(False, True, True)
    assert mode == "text"

    mode, _ = choose_interview_mode(True, True, False)
    assert mode == "text"

    mode, _ = choose_interview_mode(True, False, True)
    assert mode == "text"

    mode, _ = choose_interview_mode(True, True, True)
    assert mode == "video"


def test_weighted_score_calculation_and_bounds() -> None:
    zeros = {
        "role_knowledge": 0,
        "problem_solving": 0,
        "communication": 0,
        "resume_understanding": 0,
        "relevance": 0,
    }
    assert calculate_score(zeros) == 0.0
    assert get_score_label(0.0) == "Needs Improvement"

    fives = {k: 5 for k in zeros}
    assert calculate_score(fives) == 100.0
    assert get_score_label(100.0) == "Excellent"

    mixed = {
        "role_knowledge": 4,       # 24.0
        "problem_solving": 3,      # 15.0
        "communication": 4,        # 16.0
        "resume_understanding": 4, # 12.0
        "relevance": 4,            # 8.0
    }
    assert calculate_score(mixed) == 75.0
    assert get_score_label(75.0) == "Good"

    with pytest.raises(ValueError, match="between 0 and 5"):
        calculate_score({**fives, "role_knowledge": 6})


def test_safe_join_upload_strips_traversal(tmp_path: Path) -> None:
    target = safe_join_upload(tmp_path, "../../etc/passwd.pdf")
    assert target.parent == tmp_path.resolve()
    assert target.name == "passwd.pdf"
