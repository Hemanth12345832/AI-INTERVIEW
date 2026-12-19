from collections.abc import Generator
import os
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import NullPool

from app.core.config import get_settings


class Base(DeclarativeBase):
    pass


def _create_engine():
    settings = get_settings()
    db_url = settings.database_url
    connect_args: dict = {}
    kwargs: dict = {"pool_pre_ping": True}

    if db_url.startswith("sqlite"):
        connect_args = {"check_same_thread": False}
    elif db_url.startswith("postgresql"):
        if "sslmode=" not in db_url and "localhost" not in db_url and "127.0.0.1" not in db_url:
            connect_args["sslmode"] = "require"
        if "+psycopg2" not in db_url:
            connect_args["prepare_threshold"] = None
        if os.environ.get("VERCEL"):
            kwargs["poolclass"] = NullPool

    return create_engine(
        db_url,
        connect_args=connect_args,
        **kwargs,
    )


engine = _create_engine()
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


_db_initialized = False


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a SQLAlchemy database session."""
    if not _db_initialized:
        init_db()
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    """Create all database tables and apply safe additive column migrations."""
    global _db_initialized
    from sqlalchemy import text
    from app.models import answer, auth, candidate, question, report, session  # noqa: F401

    Base.metadata.create_all(bind=engine)

    # Safe additive migration for existing SQLite databases
    if engine.dialect.name == "sqlite":
        with engine.begin() as conn:
            cols = {
                row[1]
                for row in conn.execute(text("PRAGMA table_info(interview_sessions)")).fetchall()
            }
            if "account_id" not in cols:
                conn.execute(
                    text("ALTER TABLE interview_sessions ADD COLUMN account_id VARCHAR(36)")
                )
    _db_initialized = True
