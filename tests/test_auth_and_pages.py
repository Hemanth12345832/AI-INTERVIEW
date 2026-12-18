from pathlib import Path
from fastapi.testclient import TestClient

from app.core.auth import login_rate_limiter


def test_public_pages_and_no_hr_or_technical_leak(client: TestClient) -> None:
    landing = client.get("/")
    assert landing.status_code == 200
    assert "Prepare Better. Interview Smarter." in landing.text
    assert "Start Practising" in landing.text
    assert "Explore Features" in landing.text
    assert "preview-window" not in landing.text
    assert (
        "PrepPulse helps you practise smarter, build confidence, and prepare for your next career opportunity."
        in landing.text
    )
    assert "theme-toggle-btn" in landing.text
    assert "HR Login" not in landing.text

    about = client.get("/about")
    assert about.status_code == 200
    assert "Built for fair, private interview practice" in about.text

    practice = client.get("/practice")
    assert practice.status_code == 200
    for forbidden in ("Groq", "Beyond Presence", "LiveKit", "Mock AI", "Whisper", "HR Login"):
        assert forbidden not in landing.text
        assert forbidden not in practice.text

    login_page = client.get("/login")
    assert login_page.status_code == 200
    assert "HR Login" not in login_page.text
    assert client.get("/signup").status_code == 200

    # Removed HR routes must not exist
    assert client.get("/hr/dashboard", follow_redirects=False).status_code == 404
    assert client.post("/api/v1/auth/hr/login", json={}).status_code == 404

    # Unauthenticated dashboard and profile redirect to /login
    dash = client.get("/dashboard", follow_redirects=False)
    assert dash.status_code == 302
    assert dash.headers["location"] == "/login"

    prof = client.get("/profile", follow_redirects=False)
    assert prof.status_code == 302
    assert prof.headers["location"] == "/login"


def test_candidate_signup_login_profile_dropdown_and_dashboard(client: TestClient) -> None:
    login_rate_limiter._attempts.clear()

    signup_resp = client.post(
        "/api/v1/auth/signup",
        json={
            "full_name": "Diya Kapoor",
            "username": "diya_k",
            "email": "diya@example.com",
            "password": "StrongPassword123",
            "confirm_password": "StrongPassword123",
        },
    )
    assert signup_resp.status_code == 201
    assert signup_resp.json()["role"] == "candidate"
    assert signup_resp.json()["initials"] == "DK"
    assert signup_resp.json()["redirect_url"] == "/dashboard"

    # Navbar renders candidate profile dropdown with actual name & initials
    dash_html = client.get("/dashboard")
    assert dash_html.status_code == 200
    assert "Diya Kapoor" in dash_html.text
    assert "DK" in dash_html.text
    assert "My Profile" in dash_html.text
    assert "Account Settings" in dash_html.text

    # Profile page & API
    assert client.get("/profile").status_code == 200
    prof_data = client.get("/api/v1/auth/profile").json()
    assert prof_data["username"] == "diya_k"
    assert prof_data["initials"] == "DK"

    updated_prof = client.put(
        "/api/v1/auth/profile",
        json={"full_name": "Diya Sharma", "email": "diya.sharma@example.com"},
    )
    assert updated_prof.status_code == 200
    assert updated_prof.json()["initials"] == "DS"

    # Change password
    pw_resp = client.post(
        "/api/v1/auth/change-password",
        json={
            "current_password": "StrongPassword123",
            "new_password": "NewStrongPassword456",
            "confirm_password": "NewStrongPassword456",
        },
    )
    assert pw_resp.status_code == 200

    # Candidate dashboard summary + session history
    summary = client.get("/api/v1/dashboard/summary")
    assert summary.status_code == 200
    assert summary.json()["total_interviews"] == 0

    sess = client.post(
        "/api/v1/sessions",
        json={"candidate_name": "Diya Sharma", "target_role": "Frontend Developer"},
    )
    assert sess.status_code == 201
    summary_after = client.get("/api/v1/dashboard/summary").json()
    assert summary_after["total_interviews"] == 1

    # Logout & login with new password
    client.post("/api/v1/auth/logout")
    assert client.get("/api/v1/dashboard/summary").status_code == 401

    login_resp = client.post(
        "/api/v1/auth/login",
        json={"identifier": "diya_k", "password": "NewStrongPassword456", "remember_me": True},
    )
    assert login_resp.status_code == 200
    assert login_resp.json()["authenticated"] is True
    assert login_resp.json()["initials"] == "DS"


def test_video_transcribe_endpoint_in_demo_mode(client: TestClient) -> None:
    sess = client.post(
        "/api/v1/sessions",
        json={"candidate_name": "Voice Tester", "target_role": "Python Developer"},
    )
    session_id = sess.json()["session_id"]

    resp = client.post(
        f"/api/v1/sessions/{session_id}/transcribe",
        files={"audio": ("answer.webm", b"fake-audio-bytes", "audio/webm")},
    )
    assert resp.status_code == 200
    assert "transcript" in resp.json()


def test_video_mode_never_redirects_to_text(client: TestClient) -> None:
    sample_pdf = (
        Path(__file__).resolve().parent.parent
        / "sample_resumes"
        / "fresher_python_developer.pdf"
    )
    sess = client.post(
        "/api/v1/sessions",
        json={"candidate_name": "Video Candidate", "target_role": "Python Developer"},
    )
    session_id = sess.json()["session_id"]
    with sample_pdf.open("rb") as f:
        assert (
            client.post(
                f"/api/v1/sessions/{session_id}/resume",
                files={"file": ("fresher_python_developer.pdf", f, "application/pdf")},
            ).status_code
            == 200
        )

    start_resp = client.post(
        f"/api/v1/sessions/{session_id}/start",
        json={"mode": "video"},
    )
    assert start_resp.status_code == 200
    data = start_resp.json()
    assert data["mode"] == "video"
    assert data["video_avatar"] is not None
    assert data["video_avatar"]["available"] is False
    assert "Beyond Presence" not in data["video_avatar"]["message"]

    retry_resp = client.post(f"/api/v1/sessions/{session_id}/video/retry")
    assert retry_resp.status_code == 200
    assert "available" in retry_resp.json()
