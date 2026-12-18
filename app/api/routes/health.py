from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.database import get_db
from app.services.beyond_presence_service import BeyondPresenceClient

router = APIRouter(tags=["health"])


@router.get("/health")
def health_check(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    db_ok = True
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        db_ok = False

    bp_ready, bp_status = BeyondPresenceClient(settings).is_available()
    return {
        "status": "ok" if db_ok else "degraded",
        "database": "connected" if db_ok else "unavailable",
        "groq_configured": settings.is_groq_configured,
        "demo_mode": settings.demo_mode or not settings.is_groq_configured,
        "beyond_presence_ready": bp_ready,
        "beyond_presence_status": bp_status,
    }
