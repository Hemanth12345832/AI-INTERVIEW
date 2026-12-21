from typing import Literal
from pydantic import BaseModel, Field, field_validator


class ModeSelectionRequest(BaseModel):
    candidate_prefers_video: bool | None = None
    browser_supports_video: bool = True


class ModeSelectionResponse(BaseModel):
    session_id: str
    recommended_mode: Literal["text", "video"]
    reason: str
    video_provider_ready: bool
    video_provider_status: str
    status: str


class StartInterviewRequest(BaseModel):
    mode: Literal["text", "video"] = "text"


class QuestionOut(BaseModel):
    question_id: str
    text: str
    category: str
    difficulty: str
    is_followup: bool = False
    reason: str | None = None


class VideoAvatarState(BaseModel):
    provider: str = "beyond_presence"
    available: bool = False
    session_id: str | None = None
    embed_url: str | None = None
    status: str = "unavailable"
    message: str = ""


class VideoTranscriptItem(BaseModel):
    question_id: str
    sequence_number: int
    question_text: str
    category: str
    difficulty: str = "medium"
    is_followup: bool = False
    answer_text: str | None = None
    answer_status: Literal["waiting", "recording", "transcribing", "saved"] = "waiting"


class VideoSyncResponse(BaseModel):
    session_id: str
    status: str
    question: QuestionOut | None = None
    question_number: int = 1
    total_questions: int = 8
    conversation_id: str | None = None
    synced_from_live: bool = False
    completed: bool = False
    interviewer_state: Literal["listening", "recording", "transcribing", "saved"] = "listening"
    transcript: list[VideoTranscriptItem] = Field(default_factory=list)


class StartInterviewResponse(BaseModel):
    session_id: str
    status: str
    mode: str
    question: QuestionOut
    question_number: int
    total_questions: int
    video_avatar: VideoAvatarState | None = None


class SubmitAnswerRequest(BaseModel):
    question_id: str
    answer_text: str = Field(..., min_length=1, max_length=10000)
    client_request_id: str | None = Field(default=None, max_length=100)

    @field_validator("answer_text")
    @classmethod
    def clean_answer(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Answer cannot be empty.")
        return cleaned


class AnswerFeedbackSummary(BaseModel):
    strengths: list[str] = Field(default_factory=list)
    improvements: list[str] = Field(default_factory=list)
    evaluation_status: str = "completed"
    note: str | None = None


class SubmitAnswerResponse(BaseModel):
    session_id: str
    status: str
    feedback: AnswerFeedbackSummary
    next_question: QuestionOut | None = None
    question_number: int
    total_questions: int
    completed: bool = False


class CompleteInterviewResponse(BaseModel):
    session_id: str
    status: str
    message: str
    report_url: str


class QuestionGenerationLLM(BaseModel):
    question: str
    category: str = "role_specific"
    difficulty: Literal["easy", "medium", "hard"] = "medium"
    reason: str = ""
