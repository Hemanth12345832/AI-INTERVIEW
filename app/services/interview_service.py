import logging
from datetime import datetime, timezone
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.answer import InterviewAnswer
from app.models.question import InterviewQuestion
from app.models.session import InterviewSession, SessionStatus
from app.schemas.interview import (
    AnswerFeedbackSummary,
    QuestionOut,
    StartInterviewResponse,
    SubmitAnswerResponse,
    VideoAvatarState,
    VideoSyncResponse,
    VideoTranscriptItem,
)
from app.services.beyond_presence_service import (
    BeyondPresenceClient,
    get_active_avatar_id,
)
from app.services.groq_service import GroqService, GroqServiceError

logger = logging.getLogger(__name__)

INTERVIEW_PLANS: dict[str, list[str]] = {
    "mixed": [
        "resume_project",
        "resume_project",
        "role_specific",
        "role_specific",
        "problem_solving",
        "problem_solving",
        "behavioural",
        "communication",
    ],
    "technical": [
        "resume_project",
        "resume_project",
        "role_specific",
        "role_specific",
        "role_specific",
        "problem_solving",
        "problem_solving",
        "resume_project",
    ],
    "hr": [
        "communication",
        "resume_project",
        "behavioural",
        "behavioural",
        "communication",
        "resume_project",
        "behavioural",
        "communication",
    ],
    "behavioural": [
        "behavioural",
        "resume_project",
        "behavioural",
        "problem_solving",
        "behavioural",
        "communication",
        "behavioural",
        "communication",
    ],
}


def get_planned_category(interview_type: str, sequence_number: int) -> str:
    plan = INTERVIEW_PLANS.get(interview_type, INTERVIEW_PLANS["mixed"])
    idx = (sequence_number - 1) % len(plan)
    return plan[idx]


def _compact_profile_for_prompt(profile: dict | None) -> dict:
    """Keep prompt payload compact and omit unnecessary personal contact fields."""
    if not profile:
        return {}
    return {
        "headline": profile.get("headline"),
        "summary": profile.get("summary"),
        "skills": (profile.get("skills") or [])[:12],
        "tools": (profile.get("tools") or [])[:10],
        "projects": (profile.get("projects") or [])[:3],
        "experience": (profile.get("experience") or [])[:3],
        "likely_interview_topics": (profile.get("likely_interview_topics") or [])[:5],
    }


def _build_conversation_context(session: InterviewSession) -> list[dict]:
    context = []
    for q in session.questions:
        if q.answer:
            context.append({"question": q.question_text, "answer": q.answer.answer_text})
    return context


def _to_question_out(q: InterviewQuestion) -> QuestionOut:
    return QuestionOut(
        question_id=q.id,
        text=q.question_text,
        category=q.category,
        difficulty=q.difficulty,
        is_followup=q.is_followup,
        reason=q.reason,
    )


def start_interview(
    db: Session,
    session: InterviewSession,
    requested_mode: str,
    settings: Settings,
    groq_service: GroqService,
) -> StartInterviewResponse:
    """Start or resume an interview session and return the current/first question."""
    if session.status == SessionStatus.IN_PROGRESS.value and session.questions:
        # Resume in-progress session (FR-21)
        unanswered = [q for q in session.questions if q.answer is None]
        current_q = unanswered[0] if unanswered else session.questions[-1]
        return StartInterviewResponse(
            session_id=session.id,
            status=session.status,
            mode=session.mode or "text",
            question=_to_question_out(current_q),
            question_number=current_q.sequence_number,
            total_questions=session.planned_question_count,
            video_avatar=VideoAvatarState(**session.video_session_json)
            if session.video_session_json
            else None,
        )

    if session.status not in {
        SessionStatus.RESUME_ANALYSED.value,
        SessionStatus.READY.value,
    }:
        raise ValueError(
            f"Session must have an analysed resume before starting (current status: {session.status})."
        )

    effective_mode = requested_mode
    session.mode = effective_mode
    planned_cat = get_planned_category(session.interview_type, 1)

    generated = groq_service.generate_question(
        target_role=session.target_role,
        experience_level=session.experience_level,
        interview_type=session.interview_type,
        question_number=1,
        total_questions=session.planned_question_count,
        planned_category=planned_cat,
        resume_profile=_compact_profile_for_prompt(session.resume_profile_json),
        conversation_context=[],
    )

    video_state: VideoAvatarState | None = None
    if requested_mode == "video":
        bp_client = BeyondPresenceClient(settings)
        preferred_avatar = get_active_avatar_id(db, settings)
        bp_session = bp_client.create_avatar_session(
            candidate_name=session.candidate.name,
            target_role=session.target_role,
            resume_summary=session.resume_summary,
            preferred_avatar_id=preferred_avatar,
            greeting=(
                f"Hello {session.candidate.name}, welcome to your PrepPulse practice interview "
                f"for {session.target_role}. Here is your first question: {generated.question}"
            ),
        )
        video_state = VideoAvatarState(
            provider=bp_session.provider,
            available=bp_session.available,
            session_id=bp_session.session_id,
            embed_url=bp_session.embed_url,
            status=bp_session.status,
            message=bp_session.message,
        )
        session.video_session_json = video_state.model_dump()

    first_q = InterviewQuestion(
        session_id=session.id,
        question_text=generated.question,
        category=generated.category or planned_cat,
        difficulty=generated.difficulty,
        reason=generated.reason,
        is_followup=False,
        sequence_number=1,
    )
    db.add(first_q)
    session.transition_to(SessionStatus.IN_PROGRESS)
    db.commit()
    db.refresh(first_q)

    return StartInterviewResponse(
        session_id=session.id,
        status=session.status,
        mode=effective_mode,
        question=_to_question_out(first_q),
        question_number=1,
        total_questions=session.planned_question_count,
        video_avatar=video_state,
    )


def submit_answer(
    db: Session,
    session: InterviewSession,
    question_id: str,
    answer_text: str,
    client_request_id: str | None,
    settings: Settings,
    groq_service: GroqService,
) -> SubmitAnswerResponse:
    """Persist answer idempotently, evaluate it, and return follow-up or next question."""
    if session.status != SessionStatus.IN_PROGRESS.value:
        raise ValueError(f"Interview is not in progress (status: {session.status}).")

    # Idempotency check (Section 11.5 / Section 15)
    if client_request_id:
        existing_ans = (
            db.query(InterviewAnswer)
            .filter(
                InterviewAnswer.session_id == session.id,
                InterviewAnswer.client_request_id == client_request_id,
            )
            .first()
        )
        if existing_ans:
            eval_data = existing_ans.evaluation_json or {}
            next_q = (
                db.query(InterviewQuestion)
                .filter(
                    InterviewQuestion.session_id == session.id,
                    InterviewQuestion.sequence_number > existing_ans.question.sequence_number,
                )
                .order_by(InterviewQuestion.sequence_number)
                .first()
            )
            return SubmitAnswerResponse(
                session_id=session.id,
                status=session.status,
                feedback=AnswerFeedbackSummary(
                    strengths=eval_data.get("strengths", []),
                    improvements=eval_data.get("improvements", []),
                    evaluation_status=existing_ans.evaluation_status,
                ),
                next_question=_to_question_out(next_q) if next_q else None,
                question_number=next_q.sequence_number
                if next_q
                else existing_ans.question.sequence_number,
                total_questions=session.planned_question_count,
                completed=session.status == SessionStatus.COMPLETED.value,
            )

    question = (
        db.query(InterviewQuestion)
        .filter(
            InterviewQuestion.id == question_id,
            InterviewQuestion.session_id == session.id,
        )
        .first()
    )
    if not question:
        raise LookupError("Question not found in this interview session.")

    if question.answer is not None:
        raise ValueError("This question has already been answered.")

    # Evaluate answer; on Groq failure mark pending instead of assigning zero
    eval_json: dict | None = None
    eval_status = "completed"
    eval_note: str | None = None
    needs_followup = False
    followup_angle = ""
    strengths: list[str] = []
    improvements: list[str] = []

    try:
        evaluation = groq_service.evaluate_answer(
            question=question.question_text,
            category=question.category,
            target_role=session.target_role,
            answer=answer_text,
            resume_summary=session.resume_summary or "",
        )
        eval_json = evaluation.model_dump()
        strengths = evaluation.strengths
        improvements = evaluation.improvements
        needs_followup = evaluation.needs_followup
        followup_angle = evaluation.followup_angle
    except GroqServiceError as exc:
        logger.warning("Answer evaluation deferred due to provider error: %s", exc)
        eval_status = "pending"
        eval_note = str(exc)

    answer = InterviewAnswer(
        session_id=session.id,
        question_id=question.id,
        answer_text=answer_text,
        client_request_id=client_request_id,
        evaluation_json=eval_json,
        evaluation_status=eval_status,
    )
    db.add(answer)
    db.commit()
    db.refresh(session)

    # Check if interview is complete
    current_seq = question.sequence_number
    if current_seq >= session.planned_question_count:
        session.transition_to(SessionStatus.COMPLETED)
        session.completed_at = datetime.now(timezone.utc)
        db.commit()
        return SubmitAnswerResponse(
            session_id=session.id,
            status=session.status,
            feedback=AnswerFeedbackSummary(
                strengths=strengths,
                improvements=improvements,
                evaluation_status=eval_status,
                note=eval_note,
            ),
            next_question=None,
            question_number=current_seq,
            total_questions=session.planned_question_count,
            completed=True,
        )

    # Decide follow-up vs next planned question
    should_followup = (
        needs_followup
        and not question.is_followup
        and session.followups_used < settings.max_followups_per_session
    )
    next_seq = current_seq + 1
    existing_next_q = (
        db.query(InterviewQuestion)
        .filter(
            InterviewQuestion.session_id == session.id,
            InterviewQuestion.sequence_number == next_seq,
        )
        .first()
    )
    if existing_next_q is not None:
        return SubmitAnswerResponse(
            session_id=session.id,
            status=session.status,
            feedback=AnswerFeedbackSummary(
                strengths=strengths,
                improvements=improvements,
                evaluation_status=eval_status,
                note=eval_note,
            ),
            next_question=_to_question_out(existing_next_q),
            question_number=next_seq,
            total_questions=session.planned_question_count,
            completed=False,
        )

    next_category = (
        question.category
        if should_followup
        else get_planned_category(session.interview_type, next_seq)
    )

    generated_next = groq_service.generate_question(
        target_role=session.target_role,
        experience_level=session.experience_level,
        interview_type=session.interview_type,
        question_number=next_seq,
        total_questions=session.planned_question_count,
        planned_category=next_category,
        resume_profile=_compact_profile_for_prompt(session.resume_profile_json),
        conversation_context=_build_conversation_context(session),
        is_followup=should_followup,
        followup_angle=followup_angle,
    )

    next_q = InterviewQuestion(
        session_id=session.id,
        question_text=generated_next.question,
        category=generated_next.category or next_category,
        difficulty=generated_next.difficulty,
        reason=generated_next.reason,
        is_followup=should_followup,
        parent_question_id=question.id if should_followup else None,
        sequence_number=next_seq,
    )
    db.add(next_q)
    if should_followup:
        session.followups_used += 1
    db.commit()
    db.refresh(next_q)

    if (
        session.mode == "video"
        and session.video_session_json
        and session.video_session_json.get("session_id")
    ):
        BeyondPresenceClient(settings).update_agent_question(
            agent_id=session.video_session_json.get("session_id"),
            candidate_name=session.candidate.name,
            target_role=session.target_role,
            question_text=next_q.question_text,
            question_number=next_seq,
            total_questions=session.planned_question_count,
        )

    return SubmitAnswerResponse(
        session_id=session.id,
        status=session.status,
        feedback=AnswerFeedbackSummary(
            strengths=strengths,
            improvements=improvements,
            evaluation_status=eval_status,
            note=eval_note,
        ),
        next_question=_to_question_out(next_q),
        question_number=next_seq,
        total_questions=session.planned_question_count,
        completed=False,
    )


def complete_interview(db: Session, session: InterviewSession) -> InterviewSession:
    """Safely end an interview at planned count or candidate exit."""
    if session.status == SessionStatus.COMPLETED.value:
        return session
    if session.status == SessionStatus.IN_PROGRESS.value:
        session.transition_to(SessionStatus.COMPLETED)
        session.completed_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(session)
        return session
    raise ValueError(f"Cannot complete interview from status: {session.status}")


def retry_video_connection(
    db: Session,
    session: InterviewSession,
    settings: Settings,
) -> VideoAvatarState:
    """Retry creating a Beyond Presence avatar session for an active video interview."""
    current_q = next((q for q in session.questions if q.answer is None), None)
    greeting = (
        f"Hello {session.candidate.name}, welcome back to your PrepPulse practice interview. "
        f"Your current question is: {current_q.question_text}"
        if current_q
        else None
    )
    preferred_avatar = get_active_avatar_id(db, settings)
    bp_session = BeyondPresenceClient(settings).create_avatar_session(
        candidate_name=session.candidate.name,
        target_role=session.target_role,
        resume_summary=session.resume_summary,
        preferred_avatar_id=preferred_avatar,
        greeting=greeting,
    )
    video_state = VideoAvatarState(
        provider=bp_session.provider,
        available=bp_session.available,
        session_id=bp_session.session_id,
        embed_url=bp_session.embed_url,
        status=bp_session.status,
        message=bp_session.message,
    )
    session.mode = "video"
    session.video_session_json = video_state.model_dump()
    db.commit()
    return video_state


def _extract_conversation_turns(messages: list[dict]) -> list[dict[str, str]]:
    """Group chronological Beyond Presence messages into paired (AI question, user answer) turns."""
    ordered = sorted(
        enumerate(messages),
        key=lambda item: (str(item[1].get("sent_at") or ""), item[0]),
    )
    turns: list[dict] = []
    for _, msg in ordered:
        sender = str(msg.get("sender") or "").strip().lower()
        text = str(msg.get("message") or "").strip()
        if not text:
            continue
        if sender in {"ai", "agent", "assistant"}:
            if not turns or turns[-1]["user"]:
                turns.append({"ai": [text], "user": []})
            else:
                turns[-1]["ai"].append(text)
        elif sender == "user":
            if turns:
                turns[-1]["user"].append(text)
    return [
        {
            "ai": " ".join(t["ai"]).strip(),
            "user": " ".join(t["user"]).strip(),
        }
        for t in turns
        if t["ai"]
    ]


def _extract_ai_question_turns(messages: list[dict]) -> list[str]:
    """Group chronological Beyond Presence messages into AI interviewer turns."""
    return [t["ai"] for t in _extract_conversation_turns(messages)]


def _save_live_video_answer(
    db: Session,
    session: InterviewSession,
    question: InterviewQuestion,
    answer_text: str,
    groq_service: GroqService | None = None,
) -> bool:
    """Persist a finalized spoken answer for a specific question without overwriting existing answers."""
    clean_text = answer_text.strip()
    if not clean_text or question.answer is not None:
        return False

    eval_json: dict | None = None
    eval_status = "pending"
    if groq_service is not None:
        try:
            evaluation = groq_service.evaluate_answer(
                question=question.question_text,
                category=question.category,
                target_role=session.target_role,
                answer=clean_text,
                resume_summary=session.resume_summary or "",
            )
            eval_json = evaluation.model_dump()
            eval_status = "completed"
        except GroqServiceError as exc:
            logger.warning("Live video answer evaluation deferred: %s", exc)
            eval_status = "pending"

    answer = InterviewAnswer(
        session_id=session.id,
        question_id=question.id,
        answer_text=clean_text,
        client_request_id=f"live-{session.id}-{question.id}",
        evaluation_json=eval_json,
        evaluation_status=eval_status,
    )
    db.add(answer)
    return True


def _build_video_transcript(
    q_by_seq: dict[int, InterviewQuestion],
    turns: list[dict[str, str]],
    active_seq: int,
    completed: bool = False,
) -> tuple[list[VideoTranscriptItem], str]:
    """Build ordered per-question transcript items and current interviewer state."""
    items: list[VideoTranscriptItem] = []
    for seq in sorted(q_by_seq.keys()):
        q = q_by_seq[seq]
        saved_ans = q.answer.answer_text if q.answer is not None else None
        live_ans = turns[seq - 1]["user"].strip() if (1 <= seq <= len(turns)) else ""
        if saved_ans:
            ans_text = saved_ans
            ans_status = "saved"
        elif live_ans:
            ans_text = live_ans
            ans_status = "saved" if completed else ("transcribing" if seq == active_seq else "saved")
        else:
            ans_text = None
            ans_status = "recording" if (seq == active_seq and not completed) else "waiting"

        items.append(
            VideoTranscriptItem(
                question_id=q.id,
                sequence_number=seq,
                question_text=q.question_text,
                category=q.category,
                difficulty=q.difficulty,
                is_followup=q.is_followup,
                answer_text=ans_text,
                answer_status=ans_status,
            )
        )

    if completed:
        state = "saved"
    elif items:
        last_status = items[-1].answer_status
        if last_status == "transcribing":
            state = "transcribing"
        elif last_status == "saved":
            state = "saved"
        elif last_status == "recording":
            state = "recording"
        else:
            state = "listening"
    else:
        state = "listening"
    return items, state


def _is_followup_question_text(text: str) -> bool:
    """Detect whether a live AI interviewer message is a follow-up question."""
    lower = text.lower()
    markers = (
        "follow-up",
        "follow up",
        "following up",
        "elaborate",
        "expand on",
        "clarify",
        "tell me more about that",
    )
    return any(marker in lower for marker in markers)


def sync_video_question(
    db: Session,
    session: InterviewSession,
    settings: Settings,
    groq_service: GroqService | None = None,
    finalize_all: bool = False,
) -> VideoSyncResponse:
    """Synchronize active video interview questions and spoken answers with Beyond Presence."""
    ordered_questions = sorted(session.questions, key=lambda q: q.sequence_number)
    q_by_seq: dict[int, InterviewQuestion] = {
        q.sequence_number: q for q in ordered_questions
    }

    if session.status == SessionStatus.COMPLETED.value:
        last_q = ordered_questions[-1] if ordered_questions else None
        transcript, _ = _build_video_transcript(
            q_by_seq, [], last_q.sequence_number if last_q else 1, completed=True
        )
        return VideoSyncResponse(
            session_id=session.id,
            status=session.status,
            question=_to_question_out(last_q) if last_q else None,
            question_number=last_q.sequence_number if last_q else 1,
            total_questions=max(
                session.planned_question_count,
                last_q.sequence_number if last_q else 1,
            ),
            completed=True,
            interviewer_state="saved",
            transcript=transcript,
        )

    video_meta = session.video_session_json or {}
    agent_id = video_meta.get("session_id")
    if session.mode != "video" or not agent_id:
        unanswered = [q for q in ordered_questions if q.answer is None]
        current_q = unanswered[0] if unanswered else (ordered_questions[-1] if ordered_questions else None)
        active_seq = current_q.sequence_number if current_q else 1
        transcript, state = _build_video_transcript(q_by_seq, [], active_seq, completed=False)
        return VideoSyncResponse(
            session_id=session.id,
            status=session.status,
            question=_to_question_out(current_q) if current_q else None,
            question_number=active_seq,
            total_questions=max(session.planned_question_count, active_seq),
            synced_from_live=False,
            completed=False,
            interviewer_state=state,
            transcript=transcript,
        )

    cached_conv_id = video_meta.get("conversation_id")
    conv_id, messages = BeyondPresenceClient(settings).get_conversation_messages(
        agent_id=agent_id,
        conversation_id=cached_conv_id,
    )

    dirty = False
    if conv_id and conv_id != cached_conv_id:
        session.video_session_json = {**video_meta, "conversation_id": conv_id}
        dirty = True

    turns = _extract_conversation_turns(messages)
    newly_added: list[InterviewQuestion] = []
    highest_live_seq = 1

    # Sync any live AI questions for seq >= 2
    if len(turns) >= 2:
        for seq in range(2, len(turns) + 1):
            ai_text = turns[seq - 1]["ai"].strip()
            if not ai_text:
                continue
            if seq > session.planned_question_count and "?" not in ai_text:
                continue
            highest_live_seq = seq
            if seq not in q_by_seq:
                prev_q = q_by_seq.get(seq - 1)
                is_followup = _is_followup_question_text(ai_text)
                category = (
                    prev_q.category
                    if (is_followup and prev_q)
                    else get_planned_category(session.interview_type, seq)
                )
                new_q = InterviewQuestion(
                    session_id=session.id,
                    question_text=ai_text,
                    category=category,
                    difficulty="medium",
                    reason="Live AI video interviewer question.",
                    is_followup=is_followup,
                    parent_question_id=prev_q.id if (is_followup and prev_q) else None,
                    sequence_number=seq,
                )
                db.add(new_q)
                q_by_seq[seq] = new_q
                newly_added.append(new_q)
                dirty = True
            else:
                existing_q = q_by_seq[seq]
                if (
                    existing_q.reason == "Live AI video interviewer question."
                    and existing_q.question_text != ai_text
                    and len(ai_text) > len(existing_q.question_text)
                ):
                    existing_q.question_text = ai_text
                    dirty = True

    # Commit newly created questions first so their IDs exist before attaching answers
    if dirty:
        db.commit()
        for q in newly_added:
            db.refresh(q)
        dirty = False

    # Persist finalized spoken answers:
    # - Any turn strictly before the latest AI turn is complete and can be saved immediately.
    # - On finalize_all=True (End Interview), also save the final active turn's answer.
    last_turn_to_save = len(turns) if finalize_all else max(0, len(turns) - 1)
    for seq in range(1, last_turn_to_save + 1):
        target_q = q_by_seq.get(seq)
        user_text = turns[seq - 1]["user"].strip()
        if target_q and user_text and target_q.answer is None:
            if _save_live_video_answer(db, session, target_q, user_text, groq_service=groq_service):
                dirty = True

    if dirty:
        db.commit()
        db.refresh(session)
        ordered_questions = sorted(session.questions, key=lambda q: q.sequence_number)
        q_by_seq = {q.sequence_number: q for q in ordered_questions}

    if len(turns) >= 2:
        target_seq = max(max(q_by_seq.keys(), default=1), highest_live_seq)
        current_q = q_by_seq.get(target_seq) or (ordered_questions[-1] if ordered_questions else None)
    else:
        unanswered = [q for q in ordered_questions if q.answer is None]
        current_q = unanswered[0] if unanswered else (ordered_questions[-1] if ordered_questions else None)

    active_seq = current_q.sequence_number if current_q else 1
    transcript, state = _build_video_transcript(
        q_by_seq, turns, active_seq, completed=finalize_all
    )
    return VideoSyncResponse(
        session_id=session.id,
        status=session.status,
        question=_to_question_out(current_q) if current_q else None,
        question_number=active_seq,
        total_questions=max(session.planned_question_count, active_seq),
        conversation_id=conv_id,
        synced_from_live=highest_live_seq >= 2 or any(t["user"] for t in turns),
        completed=False,
        interviewer_state=state,
        transcript=transcript,
    )
