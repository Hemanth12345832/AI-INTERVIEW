from pathlib import Path
from fastapi.testclient import TestClient

from app.api.deps import get_groq_service
from app.main import app
from app.services.groq_service import GroqServiceError

SAMPLE_PDF = (
    Path(__file__).resolve().parent.parent
    / "sample_resumes"
    / "fresher_python_developer.pdf"
)


def test_health_endpoint(client: TestClient) -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["database"] == "connected"
    assert data["demo_mode"] is True


def test_full_end_to_end_text_interview_and_delete(client: TestClient) -> None:
    # 1. Create session
    create_resp = client.post(
        "/api/v1/sessions",
        json={
            "candidate_name": "Aarav Mehta",
            "target_role": "Python Backend Developer",
            "experience_level": "fresher",
            "interview_type": "mixed",
            "consent_given": True,
        },
    )
    assert create_resp.status_code == 201
    session_id = create_resp.json()["session_id"]

    # 2. Upload resume PDF
    with SAMPLE_PDF.open("rb") as f:
        upload_resp = client.post(
            f"/api/v1/sessions/{session_id}/resume",
            files={"file": ("fresher_python_developer.pdf", f, "application/pdf")},
        )
    assert upload_resp.status_code == 200
    upload_data = upload_resp.json()
    assert upload_data["status"] == "resume_analysed"
    assert "Python" in upload_data["profile"]["skills"]

    # 3. Retrieve and edit profile
    prof_resp = client.get(f"/api/v1/sessions/{session_id}/profile")
    assert prof_resp.status_code == 200

    edit_resp = client.put(
        f"/api/v1/sessions/{session_id}/profile",
        json={"skills": ["Python", "FastAPI", "SQLite", "Pytest"]},
    )
    assert edit_resp.status_code == 200
    assert "Pytest" in edit_resp.json()["skills"]

    # 4. Select mode (video requested -> falls back to text because BP is unconfigured)
    mode_resp = client.post(
        f"/api/v1/sessions/{session_id}/mode",
        json={"candidate_prefers_video": True, "browser_supports_video": True},
    )
    assert mode_resp.status_code == 200
    assert mode_resp.json()["recommended_mode"] == "text"
    assert mode_resp.json()["video_provider_ready"] is False

    # 5. Start interview
    start_resp = client.post(
        f"/api/v1/sessions/{session_id}/start",
        json={"mode": "text"},
    )
    assert start_resp.status_code == 200
    start_data = start_resp.json()
    assert start_data["status"] == "in_progress"
    assert start_data["question_number"] == 1
    current_q = start_data["question"]

    # 6. Answer all 8 questions (including idempotency check on Q1)
    for turn in range(1, 9):
        req_id = f"req-{session_id}-{turn}"
        payload = {
            "question_id": current_q["question_id"],
            "answer_text": (
                f"Turn {turn}: I built the TaskFlow API using FastAPI and SQLite, "
                "writing 25 pytest tests and optimizing queries with indexes."
            ),
            "client_request_id": req_id,
        }
        ans_resp = client.post(f"/api/v1/sessions/{session_id}/answers", json=payload)
        assert ans_resp.status_code == 200
        ans_data = ans_resp.json()

        # Verify idempotency on turn 1
        if turn == 1:
            dup_resp = client.post(f"/api/v1/sessions/{session_id}/answers", json=payload)
            assert dup_resp.status_code == 200
            assert dup_resp.json()["next_question"]["question_id"] == ans_data["next_question"]["question_id"]

        if turn < 8:
            assert ans_data["completed"] is False
            current_q = ans_data["next_question"]
        else:
            assert ans_data["completed"] is True
            assert ans_data["status"] == "completed"

    # 7. Retrieve final report
    report_resp = client.get(f"/api/v1/sessions/{session_id}/report")
    assert report_resp.status_code == 200
    report = report_resp.json()
    assert report["overall_score"] > 0
    assert len(report["category_scores"]) == 5
    assert len(report["question_details"]) == 8
    assert "practice feedback" in report["disclaimer"].lower()

    # 8. Delete session and verify 404
    del_resp = client.delete(f"/api/v1/sessions/{session_id}")
    assert del_resp.status_code == 200
    assert del_resp.json()["deleted"] is True

    after_del = client.get(f"/api/v1/sessions/{session_id}")
    assert after_del.status_code == 404


def test_invalid_session_and_state_transitions(client: TestClient) -> None:
    assert client.get("/api/v1/sessions/non-existent-id").status_code == 404

    create_resp = client.post(
        "/api/v1/sessions",
        json={"candidate_name": "Test User", "target_role": "Data Analyst"},
    )
    session_id = create_resp.json()["session_id"]

    # Cannot start interview before resume upload
    start_resp = client.post(f"/api/v1/sessions/{session_id}/start", json={"mode": "text"})
    assert start_resp.status_code == 400


def test_provider_failure_preserves_session_during_evaluation(
    client: TestClient, test_settings
) -> None:
    create_resp = client.post(
        "/api/v1/sessions",
        json={"candidate_name": "Resilience User", "target_role": "Python Developer"},
    )
    session_id = create_resp.json()["session_id"]

    with SAMPLE_PDF.open("rb") as f:
        assert (
            client.post(
                f"/api/v1/sessions/{session_id}/resume",
                files={"file": ("fresher_python_developer.pdf", f, "application/pdf")},
            ).status_code
            == 200
        )

    start_data = client.post(
        f"/api/v1/sessions/{session_id}/start", json={"mode": "text"}
    ).json()
    q_id = start_data["question"]["question_id"]

    # Override GroqService to fail only on evaluate_answer while keeping question generation working
    from app.services.groq_service import GroqService

    class FailingEvalGroqService(GroqService):
        def evaluate_answer(self, *args, **kwargs):
            raise GroqServiceError("Rate limit reached", is_rate_limit=True, status_code=429)

    app.dependency_overrides[get_groq_service] = lambda: FailingEvalGroqService(test_settings)
    ans_resp = client.post(
        f"/api/v1/sessions/{session_id}/answers",
        json={"question_id": q_id, "answer_text": "My answer during an API outage."},
    )
    assert ans_resp.status_code == 200
    assert ans_resp.json()["feedback"]["evaluation_status"] == "pending"
    assert ans_resp.json()["next_question"] is not None
