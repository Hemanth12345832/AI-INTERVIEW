import logging
import re
import uuid
from contextvars import ContextVar

request_id_ctx: ContextVar[str] = ContextVar("request_id", default="-")


class RequestIdFilter(logging.Filter):
    """Inject the current request ID into log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_ctx.get("-")
        return True


def setup_logging(level: int = logging.INFO) -> None:
    """Configure structured application logging without exposing secrets."""
    handler = logging.StreamHandler()
    handler.addFilter(RequestIdFilter())
    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)s | req=%(request_id)s | %(name)s | %(message)s"
    )
    handler.setFormatter(formatter)

    root_logger = logging.getLogger()
    root_logger.setLevel(level)
    root_logger.handlers = [handler]


def generate_request_id() -> str:
    return uuid.uuid4().hex[:12]


def redact_sensitive(text: str) -> str:
    """Redact potential API keys or tokens before logging."""
    if not text:
        return text
    return re.sub(r"(gsk_|bp_|Bearer\s+)[A-Za-z0-9_\-]+", r"\1[REDACTED]", text)
