from typing import Literal
from pydantic import BaseModel, Field, field_validator


ExperienceLevel = Literal["fresher", "0-2_years", "3-5_years", "5+_years", "other"]
InterviewType = Literal["mixed", "technical", "hr", "behavioural"]


class CreateSessionRequest(BaseModel):
    candidate_name: str = Field(..., min_length=1, max_length=120)
    target_role: str = Field(..., min_length=2, max_length=160)
    experience_level: str | None = Field(default="fresher", max_length=60)
    interview_type: InterviewType = Field(default="mixed")
    consent_given: bool = Field(default=True)

    @field_validator("candidate_name", "target_role")
    @classmethod
    def strip_and_require(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field cannot be empty or whitespace only.")
        return cleaned


class CreateSessionResponse(BaseModel):
    session_id: str
    candidate_name: str
    target_role: str
    experience_level: str | None
    interview_type: str
    status: str
    message: str


class SessionStateResponse(BaseModel):
    session_id: str
    candidate_name: str
    target_role: str
    experience_level: str | None
    interview_type: str
    mode: str | None
    mode_reason: str | None
    status: str
    planned_question_count: int
    answered_count: int
    has_profile: bool
    has_report: bool
