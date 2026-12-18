from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.auth import require_candidate
from app.db.database import get_db
from app.models.session import InterviewSession, SessionStatus

router = APIRouter(prefix="/api/v1/dashboard", tags=["dashboard"])


@router.get("/summary")
def candidate_dashboard_summary(
    user: dict = Depends(require_candidate),
    db: Session = Depends(get_db),
) -> dict:
    sessions = (
        db.query(InterviewSession)
        .filter(InterviewSession.account_id == user["sub"])
        .order_by(InterviewSession.created_at.desc())
        .all()
    )

    completed_scores = [
        s.overall_score
        for s in sessions
        if s.status == SessionStatus.COMPLETED.value and s.overall_score is not None
    ]
    latest_score = completed_scores[0] if completed_scores else None
    avg_score = (
        round(sum(completed_scores) / len(completed_scores), 1)
        if completed_scores
        else None
    )

    history = [
        {
            "session_id": s.id,
            "target_role": s.target_role,
            "interview_type": s.interview_type,
            "mode": s.mode or "text",
            "status": s.status,
            "overall_score": s.overall_score,
            "score_label": s.report.score_label if s.report else None,
            "created_at": s.created_at.isoformat() if s.created_at else None,
            "completed_at": s.completed_at.isoformat() if s.completed_at else None,
        }
        for s in sessions
    ]

    return {
        "candidate_name": user.get("name"),
        "total_interviews": len(sessions),
        "completed_interviews": len(completed_scores),
        "latest_score": latest_score,
        "average_score": avg_score,
        "history": history,
    }
