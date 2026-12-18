import enum
import uuid
from datetime import datetime, timezone
from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.database import Base


class SessionStatus(str, enum.Enum):
    CREATED = "created"
    RESUME_UPLOADED = "resume_uploaded"
    RESUME_ANALYSED = "resume_analysed"
    READY = "ready"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    ABANDONED = "abandoned"


ALLOWED_TRANSITIONS: dict[SessionStatus, set[SessionStatus]] = {
    SessionStatus.CREATED: {SessionStatus.RESUME_UPLOADED, SessionStatus.ABANDONED},
    SessionStatus.RESUME_UPLOADED: {
        SessionStatus.RESUME_ANALYSED,
        SessionStatus.RESUME_UPLOADED,
        SessionStatus.ABANDONED,
    },
    SessionStatus.RESUME_ANALYSED: {
        SessionStatus.READY,
        SessionStatus.IN_PROGRESS,
        SessionStatus.RESUME_UPLOADED,
        SessionStatus.ABANDONED,
    },
    SessionStatus.READY: {SessionStatus.IN_PROGRESS, SessionStatus.ABANDONED},
    SessionStatus.IN_PROGRESS: {SessionStatus.COMPLETED, SessionStatus.ABANDONED},
    SessionStatus.COMPLETED: set(),
    SessionStatus.ABANDONED: set(),
}


class InterviewSession(Base):
    __tablename__ = "interview_sessions"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    candidate_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("candidates.id", ondelete="CASCADE"), nullable=False
    )
    account_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("candidate_accounts.id", ondelete="SET NULL"), nullable=True, index=True
    )
    target_role: Mapped[str] = mapped_column(String(160), nullable=False)
    experience_level: Mapped[str | None] = mapped_column(String(60), nullable=True)
    interview_type: Mapped[str] = mapped_column(
        String(40), nullable=False, default="mixed"
    )
    mode: Mapped[str | None] = mapped_column(String(20), nullable=True)
    mode_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, default=SessionStatus.CREATED.value
    )
    resume_profile_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    resume_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    resume_file_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    consent_given: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    planned_question_count: Mapped[int] = mapped_column(
        Integer, default=8, nullable=False
    )
    followups_used: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    video_session_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    overall_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    candidate = relationship("Candidate", back_populates="sessions")
    questions = relationship(
        "InterviewQuestion",
        back_populates="session",
        cascade="all, delete-orphan",
        order_by="InterviewQuestion.sequence_number",
    )
    answers = relationship(
        "InterviewAnswer",
        back_populates="session",
        cascade="all, delete-orphan",
    )
    report = relationship(
        "InterviewReport",
        back_populates="session",
        uselist=False,
        cascade="all, delete-orphan",
    )

    def can_transition_to(self, next_status: SessionStatus) -> bool:
        current = SessionStatus(self.status)
        return next_status in ALLOWED_TRANSITIONS.get(current, set())

    def transition_to(self, next_status: SessionStatus) -> None:
        if not self.can_transition_to(next_status):
            raise ValueError(
                f"Invalid session state transition: {self.status} -> {next_status.value}"
            )
        self.status = next_status.value
