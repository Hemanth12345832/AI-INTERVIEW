import re
from dataclasses import dataclass
from pathlib import Path
import pymupdf as fitz

from app.core.config import Settings


class PDFValidationError(ValueError):
    """Raised when an uploaded file fails PDF validation or extraction."""


@dataclass
class PDFExtractionResult:
    text: str
    pages_processed: int
    total_chars: int
    was_truncated: bool


def validate_pdf_upload(
    filename: str | None,
    content_type: str | None,
    file_bytes: bytes,
    settings: Settings,
) -> None:
    """Validate extension, MIME type, file size, and PDF magic signature."""
    if not filename or not filename.lower().endswith(".pdf"):
        raise PDFValidationError("Please upload a PDF file.")

    allowed_mimes = {"application/pdf", "application/x-pdf", "application/octet-stream", None, ""}
    if content_type and content_type.lower() not in allowed_mimes:
        raise PDFValidationError("Please upload a PDF file.")

    if not file_bytes:
        raise PDFValidationError("Uploaded PDF file is empty.")

    if len(file_bytes) > settings.max_upload_bytes:
        raise PDFValidationError(
            f"File exceeds the maximum allowed size of {settings.max_upload_mb} MB."
        )

    if not file_bytes.lstrip().startswith(b"%PDF-"):
        raise PDFValidationError("Please upload a valid PDF file (invalid PDF signature).")


def normalize_extracted_text(raw_text: str) -> str:
    """Normalize whitespace and strip obvious extraction noise."""
    text = raw_text.replace("\x00", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\r\n|\r", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    lines = [line.strip() for line in text.splitlines()]
    return "\n".join(lines).strip()


def extract_text_from_pdf(file_path: Path, settings: Settings) -> PDFExtractionResult:
    """Extract and normalize text page-by-page from a PDF file."""
    try:
        doc = fitz.open(file_path)
    except Exception as exc:
        raise PDFValidationError(
            "Could not open the PDF file. It may be corrupted or password-protected."
        ) from exc

    pages_text: list[str] = []
    pages_processed = 0
    try:
        if doc.is_encrypted:
            raise PDFValidationError(
                "Password-protected PDFs are not supported. Please upload an unlocked PDF."
            )
        for page in doc:
            pages_processed += 1
            page_text = page.get_text("text") or ""
            if page_text.strip():
                pages_text.append(page_text)
    except PDFValidationError:
        raise
    except Exception as exc:
        raise PDFValidationError(
            "Failed to read pages from the PDF file. Please upload a valid text-based PDF."
        ) from exc
    finally:
        doc.close()

    combined = normalize_extracted_text("\n\n".join(pages_text))
    if len(combined) < settings.min_resume_chars:
        raise PDFValidationError(
            "Readable text could not be extracted from this PDF. "
            "It may be a scanned image PDF—please upload a text-based PDF."
        )

    was_truncated = False
    if len(combined) > settings.max_resume_chars:
        combined = combined[: settings.max_resume_chars]
        was_truncated = True

    return PDFExtractionResult(
        text=combined,
        pages_processed=pages_processed,
        total_chars=len(combined),
        was_truncated=was_truncated,
    )
