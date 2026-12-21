import logging
import httpx

from app.core.config import Settings

logger = logging.getLogger(__name__)

SUPABASE_AUTH_MANAGED_SENTINEL = "supabase-auth-managed"


class SupabaseAuthError(Exception):
    """Raised when a Supabase Auth request fails."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


class SupabaseAuthClient:
    """Lightweight REST client for Supabase Auth (/auth/v1/*) using httpx."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.base_url = (settings.supabase_url or "").rstrip("/")
        self.anon_key = (settings.supabase_anon_key or "").strip()

    @property
    def is_configured(self) -> bool:
        return self.settings.is_supabase_auth_configured

    def _headers(self, access_token: str | None = None) -> dict[str, str]:
        headers = {
            "apikey": self.anon_key,
            "Content-Type": "application/json",
        }
        if access_token:
            headers["Authorization"] = f"Bearer {access_token}"
        return headers

    @staticmethod
    def _extract_error(resp: httpx.Response, default_msg: str) -> str:
        try:
            body = resp.json()
        except Exception:
            return default_msg
        if isinstance(body, dict):
            return (
                body.get("msg")
                or body.get("message")
                or body.get("error_description")
                or body.get("error")
                or default_msg
            )
        return default_msg

    def sign_up(
        self,
        email: str,
        password: str,
        full_name: str,
        username: str,
    ) -> dict:
        """Create a user in Supabase Auth so they appear in Authentication -> Users."""
        url = f"{self.base_url}/auth/v1/signup"
        payload = {
            "email": email,
            "password": password,
            "data": {
                "full_name": full_name,
                "username": username,
            },
        }
        try:
            with httpx.Client(timeout=12.0) as client:
                resp = client.post(url, headers=self._headers(), json=payload)
        except Exception as exc:
            logger.warning("Supabase Auth signup request failed: %s", type(exc).__name__)
            raise SupabaseAuthError(
                "Unable to reach authentication service. Please try again.",
                status_code=502,
            ) from exc

        if resp.status_code >= 400:
            msg = self._extract_error(resp, "Unable to create account.")
            lower = msg.lower()
            if resp.status_code == 422 and ("already" in lower or "exists" in lower):
                raise SupabaseAuthError("An account with this email already exists.", status_code=409)
            raise SupabaseAuthError(msg, status_code=resp.status_code if resp.status_code < 500 else 502)

        data = resp.json()
        user = data.get("user") if isinstance(data, dict) and isinstance(data.get("user"), dict) else data
        if not isinstance(user, dict) or not user.get("id"):
            raise SupabaseAuthError("Authentication service returned an invalid user response.", status_code=502)
        return {
            "user_id": user["id"],
            "email": user.get("email") or email,
            "user_metadata": user.get("user_metadata") or {},
            "access_token": data.get("access_token") if isinstance(data, dict) else None,
        }

    def sign_in_with_password(self, email: str, password: str) -> dict:
        """Authenticate a user via Supabase Auth email/password grant."""
        url = f"{self.base_url}/auth/v1/token"
        payload = {"email": email, "password": password}
        try:
            with httpx.Client(timeout=12.0) as client:
                resp = client.post(
                    url,
                    headers=self._headers(),
                    params={"grant_type": "password"},
                    json=payload,
                )
        except Exception as exc:
            logger.warning("Supabase Auth login request failed: %s", type(exc).__name__)
            raise SupabaseAuthError(
                "Unable to reach authentication service. Please try again.",
                status_code=502,
            ) from exc

        if resp.status_code >= 400:
            msg = self._extract_error(resp, "Invalid username/email or password.")
            status_code = 401 if resp.status_code in {400, 401} else 502
            raise SupabaseAuthError(msg, status_code=status_code)

        data = resp.json()
        user = data.get("user") if isinstance(data, dict) else None
        if not isinstance(user, dict) or not user.get("id"):
            raise SupabaseAuthError("Invalid authentication response.", status_code=502)
        return {
            "user_id": user["id"],
            "email": user.get("email") or email,
            "user_metadata": user.get("user_metadata") or {},
            "access_token": data.get("access_token"),
        }

    def recover_password(self, email: str) -> bool:
        """Trigger a Supabase Auth password reset email."""
        url = f"{self.base_url}/auth/v1/recover"
        try:
            with httpx.Client(timeout=10.0) as client:
                resp = client.post(url, headers=self._headers(), json={"email": email})
                return resp.status_code < 400
        except Exception as exc:
            logger.warning("Supabase Auth password recovery failed: %s", type(exc).__name__)
            return False
