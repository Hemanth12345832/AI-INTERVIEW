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


def test_video_interview_live_question_sync(client: TestClient, monkeypatch) -> None:
    from app.services.beyond_presence_service import BeyondPresenceClient, BeyondPresenceSession

    fake_messages: list[dict] = [
        {
            "sender": "ai",
            "message": "Hello Aarav, here is your first question: Tell me about your FastAPI project.",
            "sent_at": "2026-12-19T14:00:00Z",
        }
    ]

    def fake_create_avatar_session(self, **kwargs):
        return BeyondPresenceSession(
            available=True,
            session_id="agent-test-123",
            embed_url="https://bey.chat/agent-test-123",
            status="connected",
            message="Your AI interviewer is ready.",
        )

    def fake_get_conversation_messages(self, agent_id, conversation_id=None):
        return "conv-test-123", list(fake_messages)

    monkeypatch.setattr(BeyondPresenceClient, "create_avatar_session", fake_create_avatar_session)
    monkeypatch.setattr(
        BeyondPresenceClient, "get_conversation_messages", fake_get_conversation_messages
    )

    create_resp = client.post(
        "/api/v1/sessions",
        json={"candidate_name": "Aarav Mehta", "target_role": "Python Developer"},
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

    start_resp = client.post(f"/api/v1/sessions/{session_id}/start", json={"mode": "video"})
    assert start_resp.status_code == 200
    start_data = start_resp.json()
    assert start_data["question_number"] == 1
    q1_text = start_data["question"]["text"]

    # Turn 1 only: sidebar stays on Q1
    sync1 = client.get(f"/api/v1/sessions/{session_id}/video/sync").json()
    assert sync1["question_number"] == 1
    assert sync1["question"]["text"] == q1_text
    assert sync1["synced_from_live"] is False
    assert sync1["conversation_id"] == "conv-test-123"

    # Candidate answers Q1, AI asks Q2
    fake_messages.extend(
        [
            {"sender": "user", "message": "I built TaskFlow with FastAPI and SQLite.", "sent_at": "2026-12-19T14:00:30Z"},
            {"sender": "ai", "message": "How did you handle database migrations and indexing?", "sent_at": "2026-12-19T14:00:35Z"},
        ]
    )
    sync2 = client.get(f"/api/v1/sessions/{session_id}/video/sync").json()
    assert sync2["question_number"] == 2
    assert sync2["question"]["text"] == "How did you handle database migrations and indexing?"
    assert sync2["question"]["is_followup"] is False
    assert sync2["synced_from_live"] is True

    # Candidate answers Q2, AI asks follow-up Q3
    fake_messages.extend(
        [
            {"sender": "user", "message": "We added indexes on foreign keys.", "sent_at": "2026-12-19T14:01:00Z"},
            {"sender": "ai", "message": "Could you elaborate on how you measured the query speedup?", "sent_at": "2026-12-19T14:01:05Z"},
        ]
    )
    sync3 = client.get(f"/api/v1/sessions/{session_id}/video/sync").json()
    assert sync3["question_number"] == 3
    assert sync3["question"]["is_followup"] is True
    assert "elaborate" in sync3["question"]["text"].lower()

    # Candidate answers Q3, AI moves to Q4
    fake_messages.extend(
        [
            {"sender": "user", "message": "EXPLAIN QUERY PLAN showed index scans.", "sent_at": "2026-12-19T14:01:40Z"},
            {"sender": "ai", "message": "Describe a time you resolved a disagreement in a team.", "sent_at": "2026-12-19T14:01:45Z"},
        ]
    )
    sync4 = client.get(f"/api/v1/sessions/{session_id}/video/sync").json()
    assert sync4["question_number"] == 4
    assert sync4["question"]["is_followup"] is False
    assert sync4["question"]["text"] == "Describe a time you resolved a disagreement in a team."

    # Complete & report remain intact
    assert client.post(f"/api/v1/sessions/{session_id}/complete").status_code == 200
    sync_done = client.get(f"/api/v1/sessions/{session_id}/video/sync").json()
    assert sync_done["completed"] is True
    assert client.get(f"/api/v1/sessions/{session_id}/report").status_code == 200


def test_video_interview_question_answer_mapping_with_sync(client: TestClient, monkeypatch) -> None:
    """Verify Q1->A1, Q2->A2, Q3->A3 mapping stays independent when live video/sync creates next questions."""
    from app.services.beyond_presence_service import BeyondPresenceClient, BeyondPresenceSession

    fake_messages: list[dict] = [
        {
            "sender": "ai",
            "message": "Tell me about your main Python project.",
            "sent_at": "2026-12-19T14:00:00Z",
        }
    ]

    monkeypatch.setattr(
        BeyondPresenceClient,
        "create_avatar_session",
        lambda self, **kwargs: BeyondPresenceSession(
            available=True,
            session_id="agent-qa-map-123",
            embed_url="https://bey.chat/agent-qa-map-123",
            status="connected",
            message="Ready",
        ),
    )
    monkeypatch.setattr(
        BeyondPresenceClient,
        "get_conversation_messages",
        lambda self, agent_id, conversation_id=None: ("conv-qa-map-123", list(fake_messages)),
    )
    monkeypatch.setattr(
        BeyondPresenceClient,
        "update_agent_question",
        lambda self, **kwargs: True,
    )

    session_id = client.post(
        "/api/v1/sessions",
        json={"candidate_name": "Priya Nair", "target_role": "Python Developer"},
    ).json()["session_id"]

    with SAMPLE_PDF.open("rb") as f:
        assert (
            client.post(
                f"/api/v1/sessions/{session_id}/resume",
                files={"file": ("fresher_python_developer.pdf", f, "application/pdf")},
            ).status_code
            == 200
        )

    start_data = client.post(f"/api/v1/sessions/{session_id}/start", json={"mode": "video"}).json()
    q1 = start_data["question"]

    # Simulate live avatar moving to Q2 before user submits Q1 answer
    fake_messages.extend(
        [
            {"sender": "user", "message": "I built TaskFlow.", "sent_at": "2026-12-19T14:00:30Z"},
            {"sender": "ai", "message": "How did you design the database schema?", "sent_at": "2026-12-19T14:00:35Z"},
        ]
    )
    sync_q2 = client.get(f"/api/v1/sessions/{session_id}/video/sync").json()
    q2 = sync_q2["question"]
    assert q2["question_id"] != q1["question_id"]

    # Live sync auto-saved Q1's spoken answer when AI moved to Q2, so a duplicate manual POST is rejected (never overwrites)
    assert sync_q2["transcript"][0]["answer_text"] == "I built TaskFlow."
    assert sync_q2["transcript"][0]["answer_status"] == "saved"
    dup_ans1 = client.post(
        f"/api/v1/sessions/{session_id}/answers",
        json={"question_id": q1["question_id"], "answer_text": "Attempted overwrite"},
    )
    assert dup_ans1.status_code == 400

    # Submit A2 under Q2 -> advances to Q3
    ans2 = client.post(
        f"/api/v1/sessions/{session_id}/answers",
        json={"question_id": q2["question_id"], "answer_text": "Answer 2 for Q2"},
    )
    assert ans2.status_code == 200
    q3 = ans2.json()["next_question"]
    assert q3["question_id"] not in {q1["question_id"], q2["question_id"]}

    # Submit A3 under Q3
    ans3 = client.post(
        f"/api/v1/sessions/{session_id}/answers",
        json={"question_id": q3["question_id"], "answer_text": "Answer 3 for Q3"},
    )
    assert ans3.status_code == 200

    # Complete and verify final report preserves exact Q->A mapping
    assert client.post(f"/api/v1/sessions/{session_id}/complete").status_code == 200
    report = client.get(f"/api/v1/sessions/{session_id}/report").json()
    details = report["question_details"]
    assert len(details) == 3
    assert [d["sequence_number"] for d in details] == [1, 2, 3]
    assert [d["answer_text"] for d in details] == [
        "I built TaskFlow.",
        "Answer 2 for Q2",
        "Answer 3 for Q3",
    ]
    assert [d["question_id"] for d in details] == [
        q1["question_id"],
        q2["question_id"],
        q3["question_id"],
    ]


def test_video_interview_auto_five_question_transcript_and_complete(
    client: TestClient, monkeypatch
) -> None:
    """Verify 5-question hands-free video interview captures, maps, displays, and evaluates all answers."""
    from app.services.beyond_presence_service import BeyondPresenceClient, BeyondPresenceSession

    fake_messages: list[dict] = [
        {"sender": "ai", "message": "Tell me about yourself.", "sent_at": "2026-12-21T10:00:00Z"}
    ]

    monkeypatch.setattr(
        BeyondPresenceClient,
        "create_avatar_session",
        lambda self, **kwargs: BeyondPresenceSession(
            available=True,
            session_id="agent-auto-5q",
            embed_url="https://bey.chat/agent-auto-5q",
            status="connected",
            message="Ready",
        ),
    )
    monkeypatch.setattr(
        BeyondPresenceClient,
        "get_conversation_messages",
        lambda self, agent_id, conversation_id=None: ("conv-auto-5q", list(fake_messages)),
    )

    session_id = client.post(
        "/api/v1/sessions",
        json={"candidate_name": "Kiran Rao", "target_role": "Python Developer"},
    ).json()["session_id"]

    with SAMPLE_PDF.open("rb") as f:
        assert (
            client.post(
                f"/api/v1/sessions/{session_id}/resume",
                files={"file": ("fresher_python_developer.pdf", f, "application/pdf")},
            ).status_code
            == 200
        )

    start = client.post(f"/api/v1/sessions/{session_id}/start", json={"mode": "video"}).json()
    q1_id = start["question"]["question_id"]

    qa_pairs = [
        ("Tell me about yourself.", "I am pursuing MCA with interest in AI and automation."),
        ("Explain your experience with Python.", "I have intermediate Python experience building FastAPI projects."),
        ("What are your strengths?", "My strengths are problem-solving and learning new technologies."),
        ("Describe a challenging bug you fixed.", "I diagnosed an async race condition in our state sync logic."),
        ("Where do you see yourself in two years?", "Growing into a strong backend and AI systems engineer."),
    ]

    # Candidate answers Q1, AI asks Q2..Q5
    for idx in range(len(qa_pairs)):
        _, ans_text = qa_pairs[idx]
        fake_messages.append(
            {
                "sender": "user",
                "message": ans_text,
                "sent_at": f"2026-12-21T10:0{idx}:30Z",
            }
        )
        sync_mid = client.get(f"/api/v1/sessions/{session_id}/video/sync").json()
        assert len(sync_mid["transcript"]) == idx + 1
        assert sync_mid["transcript"][idx]["answer_text"] == ans_text
        if idx > 0:
            # Previous answer must remain saved and unchanged
            assert sync_mid["transcript"][idx - 1]["answer_text"] == qa_pairs[idx - 1][1]
            assert sync_mid["transcript"][idx - 1]["answer_status"] == "saved"

        if idx < len(qa_pairs) - 1:
            next_q_text, _ = qa_pairs[idx + 1]
            fake_messages.append(
                {
                    "sender": "ai",
                    "message": next_q_text,
                    "sent_at": f"2026-12-21T10:0{idx + 1}:00Z",
                }
            )
            sync_next = client.get(f"/api/v1/sessions/{session_id}/video/sync").json()
            assert len(sync_next["transcript"]) == idx + 2
            assert sync_next["transcript"][idx]["answer_status"] == "saved"
            assert sync_next["transcript"][idx]["answer_text"] == ans_text
            assert sync_next["transcript"][idx + 1]["question_text"] == next_q_text
            assert sync_next["transcript"][idx + 1]["answer_text"] is None

    # End interview -> flushes and evaluates Q5 along with Q1..Q4
    complete_resp = client.post(f"/api/v1/sessions/{session_id}/complete")
    assert complete_resp.status_code == 200

    report = client.get(f"/api/v1/sessions/{session_id}/report").json()
    details = report["question_details"]
    assert len(details) == 5
    assert details[0]["question_id"] == q1_id
    assert [d["sequence_number"] for d in details] == [1, 2, 3, 4, 5]
    assert [d["answer_text"] for d in details] == [a for _, a in qa_pairs]
    assert report["overall_score"] >= 0
