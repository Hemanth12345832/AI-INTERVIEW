import base64
from collections import defaultdict, deque
import hashlib
import hmac
import json
import secrets
import time
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.database import get_db

AUTH_COOKIE_NAME = "preppulse_auth"


def hash_secret(secret: str) -> str:
    """Hash a password or organisation access code using scrypt with a random salt."""
    salt = secrets.token_bytes(16)
    derived = hashlib.scrypt(
        secret.encode("utf-8"),
        salt=salt,
        n=2**14,
        r=8,
        p=1,
        dklen=32,
    )
    return f"{salt.hex()}${derived.hex()}"


def verify_secret(secret: str, stored_hash: str) -> bool:
    """Verify a password or access code against a stored scrypt hash."""
    try:
        salt_hex, hash_hex = stored_hash.split("$", 1)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(hash_hex)
    except ValueError:
        return False
    derived = hashlib.scrypt(
        secret.encode("utf-8"),
        salt=salt,
        n=2**14,
        r=8,
        p=1,
        dklen=32,
    )
    return hmac.compare_digest(derived, expected)


def create_session_token(
    subject_id: str,
    role: str,
    display_name: str,
    settings: Settings,
    remember_me: bool = False,
) -> str:
    """Create an HMAC-SHA256 signed authentication token."""
    ttl = 60 * 60 * 24 * 14 if remember_me else 60 * 60 * 12
    payload = {
        "sub": subject_id,
        "role": role,
        "name": display_name,
        "exp": int(time.time()) + ttl,
    }
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    b64 = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    sig = hmac.new(
        settings.app_secret_key.encode("utf-8"),
        b64.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()
    return f"{b64}.{sig}"


def decode_session_token(token: str, settings: Settings) -> dict | None:
    """Validate signature and expiry of an auth token."""
    if not token or "." not in token:
        return None
    b64, sig = token.rsplit(".", 1)
    expected_sig = hmac.new(
        settings.app_secret_key.encode("utf-8"),
        b64.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(sig, expected_sig):
        return None
    try:
        padded = b64 + "=" * (-len(b64) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        return payload
    except Exception:
        return None


class LoginRateLimiter:
    """In-memory sliding-window rate limiter to protect login endpoints."""

    def __init__(self, max_attempts: int = 5, window_seconds: int = 300) -> None:
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self._attempts: dict[str, deque[float]] = defaultdict(deque)

    def check_and_record(self, key: str) -> None:
        now = time.time()
        bucket = self._attempts[key]
        while bucket and now - bucket[0] > self.window_seconds:
            bucket.popleft()
        if len(bucket) >= self.max_attempts:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many failed login attempts. Please wait a few minutes and try again.",
            )
        bucket.append(now)

    def reset(self, key: str) -> None:
        self._attempts.pop(key, None)


login_rate_limiter = LoginRateLimiter(max_attempts=5, window_seconds=300)


def get_current_user_optional(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> dict | None:
    token = request.cookies.get(AUTH_COOKIE_NAME)
    if not token:
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            token = auth_header[7:].strip()
    if not token:
        return None
    return decode_session_token(token, settings)


def require_candidate(
    user: dict | None = Depends(get_current_user_optional),
) -> dict:
    if not user or user.get("role") != "candidate":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Candidate authentication required.",
        )
    return user
