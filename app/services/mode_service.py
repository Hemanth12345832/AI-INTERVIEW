from app.core.config import Settings
from app.services.beyond_presence_service import BeyondPresenceClient


def choose_interview_mode(
    video_provider_ready: bool,
    candidate_prefers_video: bool | None,
    browser_supports_video: bool,
) -> tuple[str, str]:
    """Deterministic backend policy for selecting text or video interview mode."""
    if not video_provider_ready:
        return (
            "text",
            "We recommend a text-based interview so you can focus on structuring clear written responses and receive personalised feedback.",
        )

    if not browser_supports_video:
        return (
            "text",
            "We recommend a text-based interview based on your current browser and device settings.",
        )

    if candidate_prefers_video is False:
        return (
            "text",
            "Text interview selected based on your preference for a written practice session.",
        )

    return (
        "video",
        "Based on your resume and interview preferences, we recommend a video interview to help you practise a more realistic interview experience.",
    )


def evaluate_and_select_mode(
    settings: Settings,
    candidate_prefers_video: bool | None,
    browser_supports_video: bool,
) -> dict:
    bp_client = BeyondPresenceClient(settings)
    provider_ready, provider_status = bp_client.is_available()
    mode, reason = choose_interview_mode(
        video_provider_ready=provider_ready,
        candidate_prefers_video=candidate_prefers_video,
        browser_supports_video=browser_supports_video,
    )
    return {
        "recommended_mode": mode,
        "reason": reason,
        "video_provider_ready": provider_ready,
        "video_provider_status": provider_status,
    }
