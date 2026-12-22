import json
import logging
import re
import time
from typing import TypeVar
from groq import (
    APIConnectionError,
    APIError,
    APITimeoutError,
    AuthenticationError,
    Groq,
    NotFoundError,
    PermissionDeniedError,
    RateLimitError,
)
from pydantic import BaseModel, ValidationError

from app.core.config import Settings
from app.core.logging import redact_sensitive
from app.prompts.resume_analysis import (
    RESUME_ANALYSIS_SYSTEM_PROMPT,
    build_resume_analysis_user_prompt,
)
from app.prompts.question_generation import (
    QUESTION_GENERATION_SYSTEM_PROMPT,
    build_question_generation_prompt,
)
from app.prompts.answer_evaluation import (
    ANSWER_EVALUATION_SYSTEM_PROMPT,
    build_answer_evaluation_prompt,
)
from app.schemas.resume import ResumeProfile
from app.schemas.interview import QuestionGenerationLLM
from app.schemas.report import AnswerEvaluationLLM, DimensionEvaluation

logger = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)


class GroqServiceError(RuntimeError):
    """Raised when Groq API fails after retries or returns unrecoverable output."""

    def __init__(self, message: str, is_rate_limit: bool = False, status_code: int = 502):
        super().__init__(message)
        self.is_rate_limit = is_rate_limit
        self.status_code = status_code


class GroqService:
    """Wrapper around Groq API with retries, JSON repair, schema validation, and demo fallback."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._client: Groq | None = None
        if settings.is_groq_configured and not settings.demo_mode:
            self._client = Groq(
                api_key=settings.groq_api_key.strip(),
                timeout=settings.groq_timeout_seconds,
            )

    @property
    def using_mock_mode(self) -> bool:
        return self._client is None

    def _call_groq_json(self, system_prompt: str, user_prompt: str) -> str:
        assert self._client is not None
        last_exc: Exception | None = None
        for attempt in range(self.settings.groq_max_retries + 1):
            try:
                response = self._client.chat.completions.create(
                    model=self.settings.groq_model,
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                    temperature=0.3,
                    response_format={"type": "json_object"},
                )
                content = response.choices[0].message.content or ""
                return content
            except RateLimitError as exc:
                last_exc = exc
                logger.warning("Groq rate limit hit on attempt %d", attempt + 1)
                if attempt < self.settings.groq_max_retries:
                    time.sleep(1.5 * (2**attempt))
                    continue
                raise GroqServiceError(
                    "Our evaluation service is busy right now. Your session is saved—please wait a few seconds and retry.",
                    is_rate_limit=True,
                    status_code=429,
                ) from exc
            except APITimeoutError as exc:
                last_exc = exc
                logger.warning("Groq timeout on attempt %d", attempt + 1)
                if attempt < self.settings.groq_max_retries:
                    time.sleep(1.0 * (attempt + 1))
                    continue
                raise GroqServiceError(
                    "The request took longer than expected. Your session is preserved—please try again.",
                    status_code=504,
                ) from exc
            except AuthenticationError as exc:
                last_exc = exc
                logger.error("Groq authentication error (HTTP 401); verify GROQ_API_KEY configuration.")
                raise GroqServiceError(
                    "AI service authentication failed. Your session is saved—please check the server configuration and try again.",
                    status_code=502,
                ) from exc
            except PermissionDeniedError as exc:
                last_exc = exc
                logger.error("Groq permission error (HTTP 403); verify API key permissions and model access.")
                raise GroqServiceError(
                    "AI service access was denied. Your session is saved—please contact the administrator.",
                    status_code=502,
                ) from exc
            except NotFoundError as exc:
                last_exc = exc
                logger.error("Groq resource/model not found (HTTP 404); configured model=%s", self.settings.groq_model)
                raise GroqServiceError(
                    "The configured AI model is currently unavailable. Your session is saved—please try again later.",
                    status_code=502,
                ) from exc
            except APIConnectionError as exc:
                last_exc = exc
                cause_type = type(exc.__cause__).__name__ if exc.__cause__ else "None"
                logger.error(
                    "Groq connection error: %s (cause=%s)",
                    type(exc).__name__,
                    cause_type,
                )
                raise GroqServiceError(
                    "Unable to connect to the AI service right now. Your session is saved—please try again shortly.",
                    status_code=502,
                ) from exc
            except APIError as exc:
                last_exc = exc
                err_text = redact_sensitive(str(exc))
                logger.error("Groq API error (%s): %s", type(exc).__name__, err_text)
                raise GroqServiceError(
                    "We are temporarily unable to process your response. Your session is saved—please try again shortly.",
                    status_code=502,
                ) from exc

        raise GroqServiceError(
            f"AI provider failed: {type(last_exc).__name__}", status_code=502
        )

    def _parse_and_validate(
        self,
        raw_text: str,
        schema: type[T],
        system_prompt: str,
    ) -> T:
        cleaned = raw_text.strip()
        if cleaned.startswith("```"):
            cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.DOTALL)

        try:
            data = json.loads(cleaned)
            return schema.model_validate(data)
        except (json.JSONDecodeError, ValidationError) as first_err:
            logger.warning("Malformed LLM JSON, attempting single repair: %s", type(first_err).__name__)
            if self._client is None:
                raise GroqServiceError("Invalid mock JSON output.", status_code=500) from first_err

            repair_prompt = (
                "The previous output was not valid JSON matching the required schema. "
                f"Validation error: {str(first_err)[:300]}. "
                "Fix the JSON and return ONLY valid JSON:\n\n"
                f"{cleaned[:4000]}"
            )
            repaired_raw = self._call_groq_json(system_prompt, repair_prompt)
            repaired_clean = re.sub(
                r"^```(?:json)?\s*|\s*```$", "", repaired_raw.strip(), flags=re.DOTALL
            )
            try:
                data = json.loads(repaired_clean)
                return schema.model_validate(data)
            except (json.JSONDecodeError, ValidationError) as second_err:
                raise GroqServiceError(
                    "The AI returned an unexpected response format. Please retry.",
                    status_code=502,
                ) from second_err

    def analyse_resume(self, target_role: str, resume_text: str) -> ResumeProfile:
        if self.using_mock_mode:
            return self._mock_analyse_resume(target_role, resume_text)

        user_prompt = build_resume_analysis_user_prompt(target_role, resume_text)
        raw = self._call_groq_json(RESUME_ANALYSIS_SYSTEM_PROMPT, user_prompt)
        return self._parse_and_validate(raw, ResumeProfile, RESUME_ANALYSIS_SYSTEM_PROMPT)

    def generate_question(
        self,
        target_role: str,
        experience_level: str | None,
        interview_type: str,
        question_number: int,
        total_questions: int,
        planned_category: str,
        resume_profile: dict,
        conversation_context: list[dict],
        is_followup: bool = False,
        followup_angle: str = "",
    ) -> QuestionGenerationLLM:
        if self.using_mock_mode:
            return self._mock_generate_question(
                target_role=target_role,
                question_number=question_number,
                planned_category=planned_category,
                resume_profile=resume_profile,
                is_followup=is_followup,
                followup_angle=followup_angle,
            )

        user_prompt = build_question_generation_prompt(
            target_role=target_role,
            experience_level=experience_level,
            interview_type=interview_type,
            question_number=question_number,
            total_questions=total_questions,
            planned_category=planned_category,
            resume_profile=resume_profile,
            conversation_context=conversation_context,
            is_followup=is_followup,
            followup_angle=followup_angle,
        )
        raw = self._call_groq_json(QUESTION_GENERATION_SYSTEM_PROMPT, user_prompt)
        return self._parse_and_validate(
            raw, QuestionGenerationLLM, QUESTION_GENERATION_SYSTEM_PROMPT
        )

    def evaluate_answer(
        self,
        question: str,
        category: str,
        target_role: str,
        answer: str,
        resume_summary: str,
    ) -> AnswerEvaluationLLM:
        if self.using_mock_mode:
            return self._mock_evaluate_answer(question, target_role, answer)

        user_prompt = build_answer_evaluation_prompt(
            question=question,
            category=category,
            target_role=target_role,
            answer=answer,
            resume_summary=resume_summary,
        )
        raw = self._call_groq_json(ANSWER_EVALUATION_SYSTEM_PROMPT, user_prompt)
        return self._parse_and_validate(
            raw, AnswerEvaluationLLM, ANSWER_EVALUATION_SYSTEM_PROMPT
        )

    def transcribe_audio(self, audio_bytes: bytes, filename: str = "recording.webm") -> str:
        """Transcribe candidate spoken response using Groq Whisper."""
        if not audio_bytes:
            raise GroqServiceError("No audio data received.", status_code=400)
        if self.using_mock_mode:
            return "Demo transcription: I explained my project architecture, database indexing choices, and test coverage."

        assert self._client is not None
        try:
            transcription = self._client.audio.transcriptions.create(
                file=(filename, audio_bytes),
                model=self.settings.groq_whisper_model,
                response_format="text",
            )
            text = str(transcription).strip()
            if not text:
                raise GroqServiceError("Could not detect speech in the recording.", status_code=400)
            return text
        except GroqServiceError:
            raise
        except APIError as exc:
            logger.error("Groq Whisper error: %s", redact_sensitive(str(exc)))
            raise GroqServiceError(
                "Speech transcription failed. Please type your answer or retry.",
                status_code=502,
            ) from exc

    # --- Deterministic demo/fallback implementations when GROQ_API_KEY is unset ---

    def _mock_analyse_resume(self, target_role: str, resume_text: str) -> ResumeProfile:
        lines = [ln.strip() for ln in resume_text.splitlines() if ln.strip()]
        lower_text = resume_text.lower()

        known_skills = [
            "Python", "FastAPI", "Django", "Flask", "SQL", "PostgreSQL", "SQLite",
            "JavaScript", "TypeScript", "React", "HTML", "CSS", "Docker", "Git",
            "Machine Learning", "Data Analysis", "Excel", "Communication",
            "Project Management", "REST API", "Node.js", "Java", "C++",
        ]
        found_skills = [s for s in known_skills if s.lower() in lower_text]
        if not found_skills:
            found_skills = ["Problem Solving", "Team Collaboration", "Domain Knowledge"]

        return ResumeProfile(
            candidate_name_in_resume=lines[0][:80] if lines else None,
            headline=f"Candidate preparing for {target_role}",
            summary=(
                f"Extracted resume profile for {target_role} with {len(found_skills)} "
                "identified skills and practical project/academic background."
            ),
            skills=found_skills[:10],
            tools=[s for s in found_skills if s in {"Git", "Docker", "SQLite", "PostgreSQL", "Excel", "React", "FastAPI"}],
            projects=[
                {
                    "name": "Resume Highlighted Project",
                    "technologies": found_skills[:4],
                    "description": "Project details extracted from uploaded resume text.",
                }
            ],
            experience=[],
            education=[],
            certifications=[],
            achievements=[],
            likely_interview_topics=[
                f"Core {target_role} fundamentals",
                f"Hands-on experience with {found_skills[0]}",
                "Problem-solving & trade-offs in past projects",
                "Collaboration & communication",
            ],
            unclear_claims=["Quantifiable impact and architectural trade-offs in listed projects"],
        )

    def _mock_generate_question(
        self,
        target_role: str,
        question_number: int,
        planned_category: str,
        resume_profile: dict,
        is_followup: bool,
        followup_angle: str,
    ) -> QuestionGenerationLLM:
        skills = resume_profile.get("skills") or [target_role]
        primary_skill = skills[0] if skills else target_role

        if is_followup:
            return QuestionGenerationLLM(
                question=(
                    f"Following up on your previous answer: could you walk through a specific "
                    f"challenge or trade-off you faced regarding {followup_angle or primary_skill}?"
                ),
                category=planned_category,
                difficulty="medium",
                reason="Follow-up to probe deeper into reasoning and practical trade-offs.",
            )

        templates = {
            "resume_project": f"Looking at your resume, can you walk me through a project where you applied {primary_skill} and explain your key contribution?",
            "role_specific": f"For a {target_role} role, what core principles or best practices do you follow when working with {primary_skill}?",
            "problem_solving": f"Suppose you encounter an unexpected bottleneck or failure in a {target_role} task. How do you systematically diagnose and resolve it?",
            "behavioural": "Tell me about a time you received critical feedback or had to resolve a disagreement within a team. How did you handle it?",
            "communication": f"Why are you interested in the {target_role} role, and how does your background prepare you to succeed in it?",
        }
        q_text = templates.get(
            planned_category,
            f"Question {question_number}: How have you prepared for the responsibilities of a {target_role}?",
        )
        return QuestionGenerationLLM(
            question=q_text,
            category=planned_category,
            difficulty="medium" if question_number > 1 else "easy",
            reason=f"Tailored {planned_category} question for {target_role}.",
        )

    def _mock_evaluate_answer(
        self, question: str, target_role: str, answer: str
    ) -> AnswerEvaluationLLM:
        word_count = len(answer.split())
        base = 2 if word_count < 15 else (3 if word_count < 40 else 4)
        needs_followup = word_count < 20

        return AnswerEvaluationLLM(
            role_knowledge=DimensionEvaluation(
                score=base,
                evidence=f"Answer addresses {target_role} concepts in {word_count} words.",
                improvement="Include concrete technical or domain-specific examples.",
            ),
            problem_solving=DimensionEvaluation(
                score=max(1, base - (1 if word_count < 15 else 0)),
                evidence="Demonstrates basic reasoning structure.",
                improvement="Discuss alternative approaches and trade-offs.",
            ),
            communication=DimensionEvaluation(
                score=min(5, base + (1 if word_count >= 35 else 0)),
                evidence="Response is readable and directly addresses the prompt.",
                improvement="Use a structured framework (e.g., Context -> Action -> Result).",
            ),
            resume_understanding=DimensionEvaluation(
                score=base,
                evidence="Connects response to candidate background.",
                improvement="Reference specific outcomes or metrics from your work.",
            ),
            relevance=DimensionEvaluation(
                score=min(5, base + 1 if word_count >= 12 else 2),
                evidence="Stays on topic for the asked question.",
                improvement="Ensure every part of the question is explicitly answered.",
            ),
            strengths=["Directly responded to the question", "Clear and concise phrasing"],
            improvements=[
                "Add measurable outcomes or specific examples",
                "Explain why you chose your approach over alternatives",
            ],
            needs_followup=needs_followup,
            followup_angle="concrete implementation details and measurable outcomes"
            if needs_followup
            else "",
            model_answer_outline=[
                "Briefly state the context and goal",
                "Explain the specific steps, tools, or reasoning you used",
                "Share the measurable result and one lesson learned",
            ],
        )
