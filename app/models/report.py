import uuid
from datetime import datetime, timezone
from sqlalchemy import DateTime, Float, ForeignKey, JSON, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.database import Base


class InterviewReport(Base):
    __tablename__ = "interview_reports"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    session_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("interview_sessions.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    category_scores_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    strengths_json: Mapped[list] = mapped_column(JSON, nullable=False)
    improvements_json: Mapped[list] = mapped_column(JSON, nullable=False)
    recommendations_json: Mapped[list] = mapped_column(JSON, nullable=False)
    model_answer_guidance_json: Mapped[list] = mapped_column(
        JSON, nullable=False, default=list
    )
    overall_score: Mapped[float] = mapped_column(Float, nullable=False)
    score_label: Mapped[str] = mapped_column(String(40), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )

    session = relationship("InterviewSession", back_populates="report")
