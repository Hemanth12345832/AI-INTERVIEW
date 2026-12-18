from pydantic import BaseModel, Field


class DimensionEvaluation(BaseModel):
    score: int = Field(..., ge=0, le=5)
    evidence: str = ""
    improvement: str = ""


class AnswerEvaluationLLM(BaseModel):
    role_knowledge: DimensionEvaluation
    problem_solving: DimensionEvaluation
    communication: DimensionEvaluation
    resume_understanding: DimensionEvaluation
    relevance: DimensionEvaluation
    strengths: list[str] = Field(default_factory=list)
    improvements: list[str] = Field(default_factory=list)
    needs_followup: bool = False
    followup_angle: str = ""
    model_answer_outline: list[str] = Field(default_factory=list)


class QuestionReportDetail(BaseModel):
    question_id: str
    sequence_number: int
    question_text: str
    category: str
    difficulty: str
    is_followup: bool
    answer_text: str | None
    evaluation_status: str
    dimension_scores: dict[str, int] | None = None
    evidence: dict[str, str] | None = None
    strengths: list[str] = Field(default_factory=list)
    improvements: list[str] = Field(default_factory=list)
    model_answer_outline: list[str] = Field(default_factory=list)


class ReportResponse(BaseModel):
    session_id: str
    candidate_name: str
    target_role: str
    interview_type: str
    mode: str | None
    overall_score: float
    score_label: str
    category_scores: dict[str, float]
    strengths: list[str]
    improvements: list[str]
    recommended_practice: list[str]
    question_details: list[QuestionReportDetail]
    disclaimer: str = (
        "This is AI-assisted practice feedback, not a hiring decision or guarantee of interview performance."
    )
