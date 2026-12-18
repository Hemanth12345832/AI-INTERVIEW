from datetime import datetime, timezone
from sqlalchemy.orm import Session

from app.models.report import InterviewReport
from app.models.session import InterviewSession, SessionStatus
from app.schemas.report import QuestionReportDetail, ReportResponse
from app.services.evaluation_service import WEIGHTS, calculate_score, get_score_label


def _dedupe_preserve_order(items: list[str], limit: int = 6) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        clean = item.strip()
        if clean and clean.lower() not in seen:
            seen.add(clean.lower())
            result.append(clean)
        if len(result) >= limit:
            break
    return result


def generate_or_get_report(db: Session, session: InterviewSession) -> ReportResponse:
    """Aggregate answer evaluations, compute deterministic score, and return final report."""
    if session.status not in {
        SessionStatus.COMPLETED.value,
        SessionStatus.IN_PROGRESS.value,
    }:
        raise ValueError(
            f"Report is only available after starting an interview (status: {session.status})."
        )

    if session.status == SessionStatus.IN_PROGRESS.value:
        session.transition_to(SessionStatus.COMPLETED)
        session.completed_at = datetime.now(timezone.utc)
        db.commit()

    # Build per-question details
    question_details: list[QuestionReportDetail] = []
    dimension_totals: dict[str, list[int]] = {k: [] for k in WEIGHTS}
    all_strengths: list[str] = []
    all_improvements: list[str] = []
    all_guidance: list[dict] = []

    for q in session.questions:
        ans = q.answer
        if not ans:
            continue
        eval_json = ans.evaluation_json or {}
        dim_scores: dict[str, int] | None = None
        evidence_map: dict[str, str] | None = None

        if ans.evaluation_status == "completed" and eval_json:
            dim_scores = {}
            evidence_map = {}
            for key in WEIGHTS:
                dim = eval_json.get(key, {})
                score_val = int(dim.get("score", 0))
                dim_scores[key] = score_val
                evidence_map[key] = dim.get("evidence", "")
                dimension_totals[key].append(score_val)

            all_strengths.extend(eval_json.get("strengths", []))
            all_improvements.extend(eval_json.get("improvements", []))
            outline = eval_json.get("model_answer_outline", [])
            if outline:
                all_guidance.append(
                    {"question": q.question_text, "outline": outline}
                )

        question_details.append(
            QuestionReportDetail(
                question_id=q.id,
                sequence_number=q.sequence_number,
                question_text=q.question_text,
                category=q.category,
                difficulty=q.difficulty,
                is_followup=q.is_followup,
                answer_text=ans.answer_text,
                evaluation_status=ans.evaluation_status,
                dimension_scores=dim_scores,
                evidence=evidence_map,
                strengths=eval_json.get("strengths", []),
                improvements=eval_json.get("improvements", []),
                model_answer_outline=eval_json.get("model_answer_outline", []),
            )
        )

    avg_category_scores: dict[str, float] = {}
    for key in WEIGHTS:
        vals = dimension_totals[key]
        avg_category_scores[key] = round(sum(vals) / len(vals), 2) if vals else 0.0

    overall_score = calculate_score(avg_category_scores)
    score_label = get_score_label(overall_score)

    strengths = _dedupe_preserve_order(all_strengths) or [
        "Completed the practice interview session."
    ]
    improvements = _dedupe_preserve_order(all_improvements) or [
        "Provide more concrete examples and measurable results."
    ]

    # Build targeted practice recommendations from lowest-scoring dimensions
    sorted_dims = sorted(avg_category_scores.items(), key=lambda x: x[1])
    rec_map = {
        "role_knowledge": f"Review core concepts and best practices for {session.target_role}.",
        "problem_solving": "Practise explaining trade-offs, edge cases, and step-by-step reasoning.",
        "communication": "Structure answers using Context -> Action -> Result for clarity.",
        "resume_understanding": "Prepare 2-minute deep dives on each project and skill on your resume.",
        "relevance": "Check that every response directly addresses all parts of the question.",
    }
    recommendations = [rec_map[dim] for dim, _ in sorted_dims[:3]]

    # Persist or update report
    report = session.report
    if report is None:
        report = InterviewReport(
            session_id=session.id,
            category_scores_json=avg_category_scores,
            strengths_json=strengths,
            improvements_json=improvements,
            recommendations_json=recommendations,
            model_answer_guidance_json=all_guidance,
            overall_score=overall_score,
            score_label=score_label,
        )
        db.add(report)
    else:
        report.category_scores_json = avg_category_scores
        report.strengths_json = strengths
        report.improvements_json = improvements
        report.recommendations_json = recommendations
        report.model_answer_guidance_json = all_guidance
        report.overall_score = overall_score
        report.score_label = score_label

    session.overall_score = overall_score
    db.commit()

    return ReportResponse(
        session_id=session.id,
        candidate_name=session.candidate.name,
        target_role=session.target_role,
        interview_type=session.interview_type,
        mode=session.mode,
        overall_score=overall_score,
        score_label=score_label,
        category_scores=avg_category_scores,
        strengths=strengths,
        improvements=improvements,
        recommended_practice=recommendations,
        question_details=question_details,
    )
