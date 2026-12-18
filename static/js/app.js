(() => {
  const STORAGE_KEY = "preppulse_session_id";
  const params = new URLSearchParams(window.location.search);
  const querySessionId = params.get("session_id");
  const queryView = params.get("view");
  const isNewFlag = params.get("new") === "1";

  if (isNewFlag) {
    localStorage.removeItem(STORAGE_KEY);
  }

  let sessionId = isNewFlag ? null : (querySessionId || localStorage.getItem(STORAGE_KEY) || null);
  if (sessionId) localStorage.setItem(STORAGE_KEY, sessionId);

  let currentQuestionId = null;
  let currentQuestionText = "";
  let currentProfile = null;
  let selectedFile = null;
  let currentMode = "text";
  let mediaRecorder = null;
  let audioChunks = [];

  const screens = {
    details: document.getElementById("screen-details"),
    upload: document.getElementById("screen-upload"),
    analysis: document.getElementById("screen-analysis"),
    mode: document.getElementById("screen-mode"),
    interview: document.getElementById("screen-interview"),
    report: document.getElementById("screen-report"),
  };

  const alertBox = document.getElementById("global-alert");

  function showAlert(message, type = "error") {
    alertBox.textContent = message;
    alertBox.className = `alert alert-${type}`;
    alertBox.classList.remove("hidden");
  }

  function clearAlert() {
    alertBox.classList.add("hidden");
    alertBox.textContent = "";
  }

  function showScreen(name) {
    clearAlert();
    Object.entries(screens).forEach(([key, el]) => {
      el.classList.toggle("hidden", key !== name);
    });
    const order = ["details", "upload", "analysis", "mode", "interview", "report"];
    const activeIdx = order.indexOf(name);
    document.querySelectorAll(".stepper .step").forEach((el) => {
      const idx = order.indexOf(el.dataset.step);
      el.classList.toggle("active", idx === activeIdx);
      el.classList.toggle("done", idx >= 0 && idx < activeIdx);
    });
  }

  async function apiFetch(url, options = {}) {
    const resp = await fetch(url, options);
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      throw new Error(data.detail || `Request failed (${resp.status})`);
    }
    return data;
  }

  // Restore session if URL param or saved session exists
  if (sessionId) {
    apiFetch(`/api/v1/sessions/${sessionId}`)
      .then(async (state) => {
        if (queryView === "report" || state.status === "completed" || state.has_report) {
          await loadReport();
        } else if (state.status === "in_progress") {
          await startOrResumeInterview(state.mode || "text");
        } else if (state.has_profile) {
          const profile = await apiFetch(`/api/v1/sessions/${sessionId}/profile`);
          renderProfile(profile);
          showScreen("analysis");
        } else {
          showScreen("upload");
        }
      })
      .catch(() => {
        localStorage.removeItem(STORAGE_KEY);
        sessionId = null;
        showScreen("details");
      });
  } else {
    showScreen("details");
  }

  // Screen 1: Create Session
  document.getElementById("form-details").addEventListener("submit", async (e) => {
    e.preventDefault();
    clearAlert();
    const name = document.getElementById("candidate-name").value.trim();
    const role = document.getElementById("target-role").value.trim();
    const exp = document.getElementById("experience-level").value;
    const type = document.getElementById("interview-type").value;
    const consent = document.getElementById("consent-checkbox").checked;

    if (!name || !role) {
      showAlert("Please enter both your name and target job role.");
      return;
    }
    if (!consent) {
      showAlert("Please accept the privacy consent notice to continue.");
      return;
    }

    const btn = document.getElementById("btn-create-session");
    btn.disabled = true;
    try {
      const data = await apiFetch("/api/v1/sessions", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          candidate_name: name,
          target_role: role,
          experience_level: exp,
          interview_type: type,
          consent_given: consent,
        }),
      });
      sessionId = data.session_id;
      localStorage.setItem(STORAGE_KEY, sessionId);
      showScreen("upload");
    } catch (err) {
      showAlert(err.message);
    } finally {
      btn.disabled = false;
    }
  });

  // Screen 2: Resume Upload
  const dropZone = document.getElementById("drop-zone");
  const fileInput = document.getElementById("resume-file-input");
  const fileInfo = document.getElementById("selected-file-info");
  const uploadBtn = document.getElementById("btn-upload-resume");

  function setSelectedFile(file) {
    clearAlert();
    if (!file) return;
    if (!file.name.toLowerCase().endsWith(".pdf")) {
      showAlert("Please upload a PDF file.");
      return;
    }
    selectedFile = file;
    const sizeKb = (file.size / 1024).toFixed(1);
    fileInfo.textContent = `Selected: ${file.name} (${sizeKb} KB)`;
    fileInfo.classList.remove("hidden");
    uploadBtn.disabled = false;
  }

  document.getElementById("btn-browse-file").addEventListener("click", (e) => {
    e.stopPropagation();
    fileInput.click();
  });
  dropZone.addEventListener("click", () => fileInput.click());
  dropZone.addEventListener("dragover", (e) => {
    e.preventDefault();
    dropZone.classList.add("dragover");
  });
  dropZone.addEventListener("dragleave", () => dropZone.classList.remove("dragover"));
  dropZone.addEventListener("drop", (e) => {
    e.preventDefault();
    dropZone.classList.remove("dragover");
    if (e.dataTransfer.files.length) setSelectedFile(e.dataTransfer.files[0]);
  });
  fileInput.addEventListener("change", () => {
    if (fileInput.files.length) setSelectedFile(fileInput.files[0]);
  });

  uploadBtn.addEventListener("click", async () => {
    if (!selectedFile || !sessionId) return;
    clearAlert();
    uploadBtn.disabled = true;
    const progressWrap = document.getElementById("upload-progress-wrap");
    const progressBar = document.getElementById("upload-progress-bar");
    progressWrap.classList.remove("hidden");
    progressBar.style.width = "40%";

    const formData = new FormData();
    formData.append("file", selectedFile);

    try {
      progressBar.style.width = "70%";
      const data = await apiFetch(`/api/v1/sessions/${sessionId}/resume`, {
        method: "POST",
        body: formData,
      });
      progressBar.style.width = "100%";
      renderProfile(data.profile);
      showScreen("analysis");
    } catch (err) {
      showAlert(err.message);
      uploadBtn.disabled = false;
    } finally {
      setTimeout(() => progressWrap.classList.add("hidden"), 400);
    }
  });

  // Screen 3: Resume Analysis & Edit
  function renderTags(containerId, items) {
    const el = document.getElementById(containerId);
    el.innerHTML = "";
    if (!items || !items.length) {
      el.innerHTML = '<span class="muted small">None listed</span>';
      return;
    }
    items.forEach((item) => {
      const span = document.createElement("span");
      span.className = "tag";
      span.textContent = item;
      el.appendChild(span);
    });
  }

  function renderProfile(profile) {
    currentProfile = profile;
    document.getElementById("profile-summary-text").textContent =
      profile.summary || "No summary extracted.";
    renderTags("profile-skills-tags", profile.skills);
    renderTags("profile-tools-tags", profile.tools);
    renderTags("profile-topics-tags", profile.likely_interview_topics);

    const projList = document.getElementById("profile-projects-list");
    projList.innerHTML = "";
    if (profile.projects && profile.projects.length) {
      profile.projects.forEach((p) => {
        const li = document.createElement("li");
        const tech = (p.technologies || []).join(", ");
        li.textContent = `${p.name}${tech ? ` (${tech})` : ""}: ${p.description}`;
        projList.appendChild(li);
      });
    } else {
      projList.innerHTML = '<li class="muted small">No specific projects extracted.</li>';
    }
  }

  const editForm = document.getElementById("profile-edit-form");
  const profileView = document.getElementById("profile-view");
  document.getElementById("btn-toggle-edit-profile").addEventListener("click", () => {
    if (!currentProfile) return;
    document.getElementById("edit-summary").value = currentProfile.summary || "";
    document.getElementById("edit-skills").value = (currentProfile.skills || []).join(", ");
    document.getElementById("edit-tools").value = (currentProfile.tools || []).join(", ");
    profileView.classList.add("hidden");
    editForm.classList.remove("hidden");
  });
  document.getElementById("btn-cancel-edit").addEventListener("click", () => {
    editForm.classList.add("hidden");
    profileView.classList.remove("hidden");
  });
  editForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const splitCsv = (val) => val.split(",").map((s) => s.trim()).filter(Boolean);
    try {
      const updated = await apiFetch(`/api/v1/sessions/${sessionId}/profile`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          summary: document.getElementById("edit-summary").value.trim(),
          skills: splitCsv(document.getElementById("edit-skills").value),
          tools: splitCsv(document.getElementById("edit-tools").value),
        }),
      });
      renderProfile(updated);
      editForm.classList.add("hidden");
      profileView.classList.remove("hidden");
      showAlert("Resume profile updated.", "success");
    } catch (err) {
      showAlert(err.message);
    }
  });

  // Screen 4: Mode Selection
  document.getElementById("btn-to-mode").addEventListener("click", async () => {
    clearAlert();
    try {
      const browserSupportsVideo = !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia);
      const data = await apiFetch(`/api/v1/sessions/${sessionId}/mode`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          candidate_prefers_video: null,
          browser_supports_video: browserSupportsVideo,
        }),
      });
      document.getElementById("recommended-mode-label").textContent =
        data.recommended_mode === "video" ? "Video Interview" : "Text Interview";
      document.getElementById("recommended-mode-reason").textContent = data.reason;

      const videoRadio = document.getElementById("radio-video-mode");
      videoRadio.disabled = !data.video_provider_ready;
      if (data.recommended_mode === "video" && data.video_provider_ready) {
        videoRadio.checked = true;
      } else {
        document.querySelector('input[name="interview_mode"][value="text"]').checked = true;
      }
      showScreen("mode");
    } catch (err) {
      showAlert(err.message);
    }
  });

  function renderVideoAvatarState(videoAvatar) {
    const statusBadge = document.getElementById("video-conn-status");
    const avatarBody = document.getElementById("video-avatar-body");
    const retryBtn = document.getElementById("btn-retry-video");

    if (videoAvatar && videoAvatar.available && videoAvatar.embed_url) {
      statusBadge.textContent = "Connected";
      retryBtn.classList.add("hidden");
      avatarBody.style.padding = "0";
      avatarBody.innerHTML =
        `<iframe class="avatar-iframe" src="${videoAvatar.embed_url}" title="PrepPulse AI Interviewer" allow="camera; microphone; autoplay; fullscreen; display-capture"></iframe>`;
    } else {
      statusBadge.textContent = "Unavailable";
      retryBtn.classList.remove("hidden");
      avatarBody.style.padding = "28px 14px";
      const msg = (videoAvatar && videoAvatar.message)
        || "We're currently unable to start your video interview. Please try again in a moment.";
      avatarBody.innerHTML = `
        <div class="avatar-monogram" aria-hidden="true">AI</div>
        <p id="video-avatar-status" class="small" style="color:#fca5a5; margin:0;">${msg}</p>
      `;
    }
  }

  function applyInterviewModeUI(mode, videoAvatar) {
    currentMode = mode;
    const videoLayout = document.getElementById("video-room-layout");
    const videoBottom = document.getElementById("video-bottom-controls");
    const textBox = document.getElementById("text-question-box");

    if (mode === "video") {
      videoLayout.classList.remove("hidden");
      videoBottom.classList.remove("hidden");
      textBox.classList.add("hidden");
      renderVideoAvatarState(videoAvatar);
    } else {
      videoLayout.classList.add("hidden");
      videoBottom.classList.add("hidden");
      textBox.classList.remove("hidden");
    }
  }

  async function startOrResumeInterview(mode) {
    const data = await apiFetch(`/api/v1/sessions/${sessionId}/start`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode }),
    });
    renderQuestion(data.question, data.question_number, data.total_questions);
    applyInterviewModeUI(data.mode, data.video_avatar);
    showScreen("interview");
  }

  document.getElementById("btn-retry-video").addEventListener("click", async () => {
    if (!sessionId) return;
    const btn = document.getElementById("btn-retry-video");
    btn.disabled = true;
    btn.textContent = "Retrying...";
    try {
      const videoAvatar = await apiFetch(`/api/v1/sessions/${sessionId}/video/retry`, {
        method: "POST",
      });
      renderVideoAvatarState(videoAvatar);
    } catch (err) {
      showAlert(err.message);
    } finally {
      btn.disabled = false;
      btn.textContent = "Retry";
    }
  });

  document.getElementById("btn-start-interview").addEventListener("click", async () => {
    const selected = document.querySelector('input[name="interview_mode"]:checked').value;
    const btn = document.getElementById("btn-start-interview");
    btn.disabled = true;
    try {
      await startOrResumeInterview(selected);
    } catch (err) {
      showAlert(err.message);
    } finally {
      btn.disabled = false;
    }
  });

  document.getElementById("btn-fallback-text").addEventListener("click", () => {
    applyInterviewModeUI("text", null);
    showAlert("Switched to Text Interview mode. Your progress is preserved.", "info");
  });

  // Video Mode: Browser TTS + Microphone Recording -> Groq Whisper
  document.getElementById("btn-toggle-tts").addEventListener("click", () => {
    if (!("speechSynthesis" in window) || !currentQuestionText) return;
    window.speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(currentQuestionText);
    window.speechSynthesis.speak(utter);
  });

  const micBtn = document.getElementById("btn-mic-record");
  const micStatus = document.getElementById("mic-status-text");
  micBtn.addEventListener("click", async () => {
    if (mediaRecorder && mediaRecorder.state === "recording") {
      mediaRecorder.stop();
      micBtn.textContent = "Transcribing...";
      micBtn.disabled = true;
      return;
    }
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      showAlert("Microphone access is not supported in this browser. Please type your answer.");
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      audioChunks = [];
      mediaRecorder = new MediaRecorder(stream);
      mediaRecorder.ondataavailable = (ev) => {
        if (ev.data.size > 0) audioChunks.push(ev.data);
      };
      mediaRecorder.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        const blob = new Blob(audioChunks, { type: "audio/webm" });
        const formData = new FormData();
        formData.append("audio", blob, "answer.webm");
        try {
          const res = await apiFetch(`/api/v1/sessions/${sessionId}/transcribe`, {
            method: "POST",
            body: formData,
          });
          const area = document.getElementById("answer-textarea");
          area.value = (area.value ? area.value + " " : "") + res.transcript;
          document.getElementById("answer-char-count").textContent =
            `${area.value.length} characters`;
          micStatus.textContent = "Speech captured. Review your response and click Submit Answer.";
        } catch (err) {
          showAlert(err.message);
          micStatus.textContent = "Transcription failed—you can type your answer below.";
        } finally {
          micBtn.textContent = "Record Spoken Answer";
          micBtn.disabled = false;
        }
      };
      mediaRecorder.start();
      micBtn.textContent = "Stop Recording";
      micStatus.textContent = "Recording... Click Stop Recording when finished.";
    } catch (err) {
      showAlert("Microphone permission denied. You can continue by typing your answer.");
    }
  });

  // Screen 5: Interview Room
  function renderQuestion(q, num, total) {
    currentQuestionId = q.question_id;
    currentQuestionText = q.text;
    const remaining = Math.max(0, total - num);
    document.getElementById("question-progress-pill").textContent = `Question ${num} of ${total}`;
    document.getElementById("question-remaining-pill").textContent = `${remaining} remaining`;
    document.getElementById("question-category-pill").textContent = q.category.replace("_", " ");
    document.getElementById("question-difficulty-pill").textContent = q.difficulty;
    document.getElementById("question-followup-pill").classList.toggle("hidden", !q.is_followup);

    document.getElementById("current-question-text").textContent = q.text;
    document.getElementById("current-question-reason").textContent = q.reason || "";
    document.getElementById("video-question-text").textContent = q.text;
    document.getElementById("video-question-reason").textContent = q.reason || "";
    document.getElementById("video-q-meta").textContent = `Question ${num} of ${total} (${remaining} remaining)`;

    document.getElementById("answer-textarea").value = "";
    document.getElementById("answer-char-count").textContent = "0 characters";
  }

  const answerArea = document.getElementById("answer-textarea");
  answerArea.addEventListener("input", () => {
    document.getElementById("answer-char-count").textContent =
      `${answerArea.value.length} characters`;
  });

  document.getElementById("form-answer").addEventListener("submit", async (e) => {
    e.preventDefault();
    clearAlert();
    const text = answerArea.value.trim();
    if (!text) {
      showAlert("Please enter an answer before submitting.");
      return;
    }

    const btn = document.getElementById("btn-submit-answer");
    btn.disabled = true;
    btn.textContent = "Evaluating...";
    const clientRequestId = `${sessionId}-${currentQuestionId}-${Date.now()}`;

    try {
      const data = await apiFetch(`/api/v1/sessions/${sessionId}/answers`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          question_id: currentQuestionId,
          answer_text: text,
          client_request_id: clientRequestId,
        }),
      });

      const fbBox = document.getElementById("last-feedback-box");
      const fbContent = document.getElementById("last-feedback-content");
      const strengths = (data.feedback.strengths || []).join("; ");
      const improvements = (data.feedback.improvements || []).join("; ");
      fbContent.textContent =
        `${strengths ? "Strengths: " + strengths + ". " : ""}` +
        `${improvements ? "Tip: " + improvements : ""}`;
      fbBox.classList.remove("hidden");

      if (data.completed || !data.next_question) {
        await loadReport();
      } else {
        renderQuestion(data.next_question, data.question_number, data.total_questions);
      }
    } catch (err) {
      showAlert(err.message);
    } finally {
      btn.disabled = false;
      btn.textContent = "Submit Answer";
    }
  });

  document.getElementById("btn-end-early").addEventListener("click", async () => {
    if (!sessionId) return;
    try {
      await apiFetch(`/api/v1/sessions/${sessionId}/complete`, { method: "POST" });
      await loadReport();
    } catch (err) {
      showAlert(err.message);
    }
  });

  // Screen 6: Report
  async function loadReport() {
    const report = await apiFetch(`/api/v1/sessions/${sessionId}/report`);
    document.getElementById("report-heading").textContent =
      `${report.candidate_name}'s Interview Report`;
    document.getElementById("report-meta").textContent =
      `Role: ${report.target_role} | Focus: ${report.interview_type} | Mode: ${report.mode || "text"}`;
    document.getElementById("report-overall-score").textContent = report.overall_score;
    document.getElementById("report-score-label").textContent = report.score_label;
    document.getElementById("report-disclaimer").textContent = report.disclaimer;

    const catNames = {
      role_knowledge: "Role-Specific Knowledge (30%)",
      problem_solving: "Problem-Solving (25%)",
      communication: "Communication (20%)",
      resume_understanding: "Resume / Project Understanding (15%)",
      relevance: "Completeness & Relevance (10%)",
    };
    const catWrap = document.getElementById("report-categories");
    catWrap.innerHTML = "";
    Object.entries(report.category_scores).forEach(([key, val]) => {
      const pct = Math.min(100, Math.round((val / 5) * 100));
      const div = document.createElement("div");
      div.innerHTML = `
        <div class="cat-row-top">
          <span>${catNames[key] || key}</span>
          <span>${val} / 5</span>
        </div>
        <div class="progress-bar-bg">
          <div class="progress-bar-fill" style="width: ${pct}%"></div>
        </div>
      `;
      catWrap.appendChild(div);
    });

    const fillList = (id, items) => {
      const ul = document.getElementById(id);
      ul.innerHTML = "";
      items.forEach((item) => {
        const li = document.createElement("li");
        li.textContent = item;
        ul.appendChild(li);
      });
    };
    fillList("report-strengths", report.strengths);
    fillList("report-improvements", report.improvements);
    fillList("report-recommendations", report.recommended_practice);

    const detailsWrap = document.getElementById("report-questions-detail");
    detailsWrap.innerHTML = "";
    report.question_details.forEach((qd) => {
      const card = document.createElement("div");
      card.className = "q-detail-card";
      const outlineHtml = qd.model_answer_outline && qd.model_answer_outline.length
        ? `<p class="small"><strong>Model Answer Guidance:</strong> ${qd.model_answer_outline.join(" • ")}</p>`
        : "";
      card.innerHTML = `
        <p><strong>Q${qd.sequence_number} (${qd.category}):</strong> ${qd.question_text}</p>
        <p class="muted small"><strong>Your answer:</strong> ${qd.answer_text || "No answer"}</p>
        ${outlineHtml}
      `;
      detailsWrap.appendChild(card);
    });

    showScreen("report");
  }

  document.getElementById("btn-retake").addEventListener("click", () => {
    localStorage.removeItem(STORAGE_KEY);
    sessionId = null;
    showScreen("details");
  });

  document.getElementById("btn-delete-session").addEventListener("click", async () => {
    if (!sessionId) return;
    try {
      await apiFetch(`/api/v1/sessions/${sessionId}`, { method: "DELETE" });
      localStorage.removeItem(STORAGE_KEY);
      sessionId = null;
      showScreen("details");
      showAlert("Your session and all associated data have been deleted.", "success");
    } catch (err) {
      showAlert(err.message);
    }
  });
})();
