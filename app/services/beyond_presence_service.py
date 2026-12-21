import logging
from dataclasses import dataclass
import httpx
from sqlalchemy.orm import Session

from app.core.config import Settings

logger = logging.getLogger(__name__)

AVATAR_SETTING_KEY = "beyond_presence_avatar_id"
USER_FRIENDLY_VIDEO_ERROR = (
    "We're currently unable to start your video interview. Please try again in a moment."
)


@dataclass
class BeyondPresenceSession:
    available: bool
    provider: str = "beyond_presence"
    session_id: str | None = None
    embed_url: str | None = None
    avatar_id: str | None = None
    status: str = "unavailable"
    message: str = ""


def get_active_avatar_id(db: Session | None, settings: Settings) -> str:
    """Resolve the active Beyond Presence avatar ID from DB settings or .env."""
    if db is not None:
        from app.models.auth import AppSetting

        row = db.query(AppSetting).filter(AppSetting.key == AVATAR_SETTING_KEY).first()
        if row and row.value.strip():
            return row.value.strip()
    return (settings.beyond_presence_avatar_id or "").strip()


class BeyondPresenceClient:
    """Adapter for Beyond Presence (/v1/avatars & /v1/agents) video-avatar integration."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def is_available(self) -> tuple[bool, str]:
        """Check whether Beyond Presence credentials and configuration are present."""
        if not self.settings.is_beyond_presence_configured:
            return (
                False,
                "Video interview is currently unavailable.",
            )
        return True, "Video interview is ready."

    def _headers(self) -> dict[str, str]:
        return {
            "x-api-key": self.settings.beyond_presence_api_key,
            "Content-Type": "application/json",
        }

    def list_avatars(self) -> list[dict]:
        """Fetch stock/available avatars from Beyond Presence /v1/avatars."""
        ready, _ = self.is_available()
        if not ready:
            return []
        base_url = self.settings.beyond_presence_base_url.rstrip("/")
        try:
            with httpx.Client(timeout=10.0) as client:
                resp = client.get(f"{base_url}/avatars", headers=self._headers())
                resp.raise_for_status()
                items = resp.json().get("data", [])
                return [
                    {
                        "id": a.get("id"),
                        "name": a.get("name"),
                        "model": a.get("model"),
                        "status": a.get("status"),
                        "visibility": a.get("visibility"),
                    }
                    for a in items
                    if a.get("id")
                ]
        except Exception as exc:
            logger.warning("Failed to list Beyond Presence avatars: %s", type(exc).__name__)
            return []

    def _resolve_avatar_id(
        self, client: httpx.Client, base_url: str, preferred_avatar_id: str | None = None
    ) -> str | None:
        if preferred_avatar_id and preferred_avatar_id.strip():
            return preferred_avatar_id.strip()
        if self.settings.beyond_presence_avatar_id and self.settings.beyond_presence_avatar_id.strip():
            return self.settings.beyond_presence_avatar_id.strip()

        resp = client.get(f"{base_url}/avatars", headers=self._headers())
        resp.raise_for_status()
        avatars = resp.json().get("data", [])
        for av in avatars:
            if av.get("status") == "available" and av.get("id"):
                return av["id"]
        return avatars[0]["id"] if avatars else None

    def create_avatar_session(
        self,
        candidate_name: str,
        target_role: str,
        greeting: str | None = None,
        resume_summary: str | None = None,
        preferred_avatar_id: str | None = None,
    ) -> BeyondPresenceSession:
        """Create a Beyond Presence managed video agent and return its embeddable bey.chat URL."""
        ready, _ = self.is_available()
        if not ready:
            logger.info("Beyond Presence credentials are not configured.")
            return BeyondPresenceSession(
                available=False,
                status="unavailable",
                message=USER_FRIENDLY_VIDEO_ERROR,
            )

        base_url = self.settings.beyond_presence_base_url.rstrip("/")
        try:
            with httpx.Client(timeout=15.0) as client:
                avatar_id = self._resolve_avatar_id(client, base_url, preferred_avatar_id)
                if not avatar_id:
                    logger.warning("No available Beyond Presence avatar found.")
                    return BeyondPresenceSession(
                        available=False,
                        status="unavailable",
                        message=USER_FRIENDLY_VIDEO_ERROR,
                    )

                summary_ctx = f" Candidate background: {resume_summary[:350]}" if resume_summary else ""
                payload = {
                    "name": f"PrepPulse - {target_role}"[:60],
                    "avatar_id": avatar_id,
                    "language": "en",
                    "max_session_length_minutes": 30,
                    "system_prompt": (
                        f"You are PrepPulse AI Interviewer conducting a fair, realistic practice "
                        f"interview with {candidate_name} for the {target_role} role.{summary_ctx} "
                        f"Ask one clear question at a time, listen attentively, and keep responses concise and encouraging."
                    ),
                    "greeting": greeting
                    or f"Hello {candidate_name}, welcome to your PrepPulse practice interview for {target_role}.",
                }
                response = client.post(
                    f"{base_url}/agents",
                    headers=self._headers(),
                    json=payload,
                )
                response.raise_for_status()
                data = response.json()
                agent_id = data.get("id") or data.get("agent_id")
                if not agent_id:
                    logger.warning("Beyond Presence did not return an agent ID.")
                    return BeyondPresenceSession(
                        available=False,
                        status="unavailable",
                        message=USER_FRIENDLY_VIDEO_ERROR,
                    )

                return BeyondPresenceSession(
                    available=True,
                    session_id=agent_id,
                    embed_url=f"https://bey.chat/{agent_id}",
                    avatar_id=avatar_id,
                    status="connected",
                    message="Your AI interviewer is ready.",
                )
        except httpx.HTTPStatusError as exc:
            logger.warning(
                "Beyond Presence HTTP error %s: %s",
                exc.response.status_code,
                exc.response.text[:300],
            )
            return BeyondPresenceSession(
                available=False,
                status="unavailable",
                message=USER_FRIENDLY_VIDEO_ERROR,
            )
        except Exception as exc:
            logger.warning("Beyond Presence connection failed: %s", type(exc).__name__)
            return BeyondPresenceSession(
                available=False,
                status="unavailable",
                message=USER_FRIENDLY_VIDEO_ERROR,
            )

    def update_agent_question(
        self,
        agent_id: str | None,
        candidate_name: str,
        target_role: str,
        question_text: str,
        question_number: int,
        total_questions: int,
    ) -> bool:
        """Update the Beyond Presence agent prompt/greeting for the active interview question."""
        if not agent_id or not self.settings.is_beyond_presence_configured:
            return False
        base_url = self.settings.beyond_presence_base_url.rstrip("/")
        payload = {
            "system_prompt": (
                f"You are PrepPulse AI Interviewer interviewing {candidate_name} for {target_role}. "
                f"The current question (Question {question_number} of {total_questions}) is: {question_text} "
                f"Discuss this question naturally and encourage the candidate to share specific examples."
            ),
        }
        try:
            with httpx.Client(timeout=8.0) as client:
                resp = client.patch(
                    f"{base_url}/agents/{agent_id}",
                    headers=self._headers(),
                    json=payload,
                )
                return resp.status_code < 400
        except Exception as exc:
            logger.warning("Beyond Presence agent update failed: %s", type(exc).__name__)
            return False

    def get_conversation_messages(
        self,
        agent_id: str | None,
        conversation_id: str | None = None,
    ) -> tuple[str | None, list[dict]]:
        """Fetch chronological messages for the Beyond Presence conversation bound to agent_id."""
        if not agent_id or not self.settings.is_beyond_presence_configured:
            return conversation_id, []
        base_url = self.settings.beyond_presence_base_url.rstrip("/")
        try:
            with httpx.Client(timeout=8.0) as client:
                resolved_conv_id = conversation_id
                if not resolved_conv_id:
                    cursor: str | None = None
                    for _ in range(3):
                        params: dict[str, str | int] = {"limit": 50}
                        if cursor:
                            params["cursor"] = cursor
                        conv_resp = client.get(
                            f"{base_url}/conversations",
                            headers=self._headers(),
                            params=params,
                        )
                        conv_resp.raise_for_status()
                        conv_data = conv_resp.json()
                        items = (
                            conv_data.get("data", [])
                            if isinstance(conv_data, dict)
                            else conv_data
                        )
                        for item in items:
                            if item.get("agent_id") == agent_id and item.get("id"):
                                resolved_conv_id = item["id"]
                                break
                        if resolved_conv_id:
                            break
                        cursor = (
                            conv_data.get("next_cursor")
                            if isinstance(conv_data, dict) and conv_data.get("has_more")
                            else None
                        )
                        if not cursor:
                            break

                if not resolved_conv_id:
                    return None, []

                msg_resp = client.get(
                    f"{base_url}/conversations/{resolved_conv_id}/messages",
                    headers=self._headers(),
                )
                msg_resp.raise_for_status()
                raw = msg_resp.json()
                if isinstance(raw, list):
                    return resolved_conv_id, raw
                if isinstance(raw, dict):
                    return resolved_conv_id, raw.get("data", raw.get("messages", []))
                return resolved_conv_id, []
        except Exception as exc:
            logger.warning("Beyond Presence conversation sync failed: %s", type(exc).__name__)
            return conversation_id, []
