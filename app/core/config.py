from functools import lru_cache
import os
from pathlib import Path
from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application configuration loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "PrepPulse"
    app_env: str = "development"
    app_secret_key: str = "dev-secret-key-change-in-production"
    database_url: str = (
        "sqlite:////tmp/preppulse.db"
        if os.environ.get("VERCEL")
        else "sqlite:///./preppulse.db"
    )

    # Groq configuration
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    groq_whisper_model: str = "whisper-large-v3-turbo"
    groq_timeout_seconds: float = 30.0
    groq_max_retries: int = 2

    # Beyond Presence configuration
    beyond_presence_api_key: str = ""
    beyond_presence_base_url: str = "https://api.bey.dev/v1"
    beyond_presence_avatar_id: str = "694c83e2-8895-4a98-bd16-56332ca3f449"

    # Supabase Auth configuration
    supabase_url: str = ""
    supabase_anon_key: str = ""

    # Upload & PDF settings
    max_upload_mb: int = 5
    upload_dir: str = "/tmp/uploads" if os.environ.get("VERCEL") else "./uploads"
    max_resume_chars: int = 12000
    min_resume_chars: int = 50

    # CORS
    allowed_origins: str = ""

    # Interview settings
    default_question_count: int = 8
    max_followups_per_session: int = 2
    demo_mode: bool = False

    @model_validator(mode="after")
    def _adapt_for_vercel_serverless(self) -> "Settings":
        """Normalize postgres:// URLs and ensure writable /tmp paths on Vercel."""
        if self.database_url.startswith("postgres://"):
            self.database_url = "postgresql://" + self.database_url[len("postgres://"):]
        if os.environ.get("VERCEL"):
            if self.database_url in {"sqlite:///./preppulse.db", "sqlite:///preppulse.db"}:
                self.database_url = "sqlite:////tmp/preppulse.db"
            if not self.upload_dir.startswith("/tmp"):
                self.upload_dir = "/tmp/uploads"
        return self

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def upload_path(self) -> Path:
        path = Path(self.upload_dir).resolve()
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def is_groq_configured(self) -> bool:
        return bool(self.groq_api_key and self.groq_api_key.strip())

    @property
    def is_beyond_presence_configured(self) -> bool:
        return bool(
            self.beyond_presence_api_key
            and self.beyond_presence_api_key.strip()
            and self.beyond_presence_base_url
            and self.beyond_presence_base_url.strip()
        )

    @property
    def is_supabase_auth_configured(self) -> bool:
        return bool(
            self.supabase_url
            and self.supabase_url.strip()
            and self.supabase_anon_key
            and self.supabase_anon_key.strip()
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
