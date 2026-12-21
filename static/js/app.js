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
  let currentQuestionNumber = 0;
  let answersByQuestionId = {};
  let videoTranscriptItems = [];
  let lastRenderedTranscriptKey = "";
  let currentProfile = null;
  let selectedFile = null;
  let currentMode = "text";
  let videoSyncTimer = null;
  let videoSyncInFlight = false;
  let videoSyncSeq = 0;
  let isSubmittingAnswer = false;
  let activeMediaStream = null;
  let interviewGuardActive = false;
  let isEndingInterview = false;
  let tabSwitchCount = 0;
  let wasTabHidden = false;
  let activeWarningType = null;

  const guardModal = document.getElementById("interview-guard-modal");
  const guardMessage = document.getElementById("guard-modal-message");
  const guardExtra = document.getElementById("guard-modal-extra");
  const returnInterviewBtn = document.getElementById("btn-return-interview");
  const tabSwitchPill = document.getElementById("tab-switch-pill");

  const FULLSCREEN_EXIT_MSG =
    "Please remain in fullscreen mode until your interview is completed.";
  const TAB_SWITCH_MSG =
    "Please do not switch tabs or leave the interview window during your interview.";

  function resetAnswerState() {
    answersByQuestionId = {};
    videoTranscriptItems = [];
    lastRenderedTranscriptKey = "";
    currentQuestionId = null;
    currentQuestionText = "";
    currentQuestionNumber = 0;
    isSubmittingAnswer = false;
  }

  function updateVideoAutoStatus(state) {
    const dot = document.getElementById("video-status-dot");
    const label = document.getElementById("video-status-label");
    if (!dot || !label) return;
    dot.className = "video-status-dot";
    const map = {
      listening: { text: "Listening to interviewer...", cls: "" },
      recording: { text: "Recording your answer...", cls: "recording" },
      transcribing: { text: "Transcribing your response...", cls: "transcribing" },
      saved: { text: "Answer saved.", cls: "saved" },
    };
    const info = map[state] || map.listening;
    if (info.cls) dot.classList.add(info.cls);
    label.textContent = info.text;
  }

  function renderVideoTranscript(items, activeQuestionId) {
    const listEl = document.getElementById("video-qa-list");
    if (!listEl || !Array.isArray(items) || !items.length) return;

    const key = items
      .map((i) => `${i.question_id}|${i.sequence_number}|${i.question_text}|${i.answer_text || ""}|${i.answer_status}`)
      .join("||");
    if (key === lastRenderedTranscriptKey) return;
    lastRenderedTranscriptKey = key;

    const nearBottom =
      listEl.scrollHeight - listEl.scrollTop - listEl.clientHeight < 120;

    listEl.innerHTML = "";
    items.forEach((item) => {
      // Keep independent per-question answer map updated without overwriting submitted answers
      const existing = answersByQuestionId[item.question_id];
      if (!existing || !existing.submitted) {
        answersByQuestionId[item.question_id] = {
          questionId: item.question_id,
          questionNumber: item.sequence_number,
          text: item.answer_text || "",
          submitted: item.answer_status === "saved",
        };
      }

      const card = document.createElement("div");
      const isCurrent = item.question_id === activeQuestionId;
      card.className = "video-qa-card";
      if (isCurrent) card.classList.add("active");
      if (item.answer_status === "saved") card.classList.add("saved");

      const qLabel = document.createElement("div");
      qLabel.className = "video-qa-label";
      qLabel.textContent = `QUESTION ${item.sequence_number}${item.is_followup ? " · FOLLOW-UP" : ""}`;
      card.appendChild(qLabel);

      const qText = document.createElement("p");
      qText.className = "video-qa-q";
      qText.textContent = item.question_text;
      card.appendChild(qText);

      const ansWrap = document.createElement("div");
      ansWrap.className = "video-qa-answer-wrap";

      const ansLabel = document.createElement("div");
      ansLabel.className = "video-qa-label";
      ansLabel.textContent = `ANSWER ${item.sequence_number}`;

      const badge = document.createElement("span");
      badge.className = "video-qa-badge";
      if (item.answer_status === "saved") {
        badge.classList.add("saved");
        badge.textContent = "Saved";
      } else if (item.answer_status === "transcribing") {
        badge.classList.add("transcribing");
        badge.textContent = "Transcribing...";
      } else if (item.answer_status === "recording") {
        badge.classList.add("recording");
        badge.textContent = "Recording...";
      } else {
        badge.textContent = "Listening";
      }
      ansLabel.appendChild(badge);
      ansWrap.appendChild(ansLabel);

      const ansText = document.createElement("p");
      ansText.className = "video-qa-a";
      if (item.answer_text && item.answer_text.trim()) {
        ansText.textContent = item.answer_text;
      } else {
        ansText.classList.add("muted");
        ansText.textContent =
          item.answer_status === "recording"
            ? "Waiting for your spoken response..."
            : "Listening to interviewer...";
      }
      ansWrap.appendChild(ansText);
      card.appendChild(ansWrap);
      listEl.appendChild(card);
    });

    if (nearBottom) {
      listEl.scrollTop = listEl.scrollHeight;
    }
  }

  function updateTabSwitchBadge() {
    if (!tabSwitchPill) return;
    if (tabSwitchCount > 0 && interviewGuardActive) {
      tabSwitchPill.textContent = `Tab switches: ${tabSwitchCount}`;
      tabSwitchPill.classList.remove("hidden");
    } else {
      tabSwitchPill.classList.add("hidden");
    }
  }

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

  function stopVideoQuestionSync() {
    if (videoSyncTimer !== null) {
      clearInterval(videoSyncTimer);
      videoSyncTimer = null;
    }
  }

  async function syncVideoQuestion() {
    if (
      currentMode !== "video" ||
      !sessionId ||
      videoSyncInFlight ||
      isEndingInterview ||
      screens.interview.classList.contains("hidden")
    ) {
      return;
    }
    const reqSeq = ++videoSyncSeq;
    const reqSessionId = sessionId;
    videoSyncInFlight = true;
    try {
      const data = await apiFetch(`/api/v1/sessions/${reqSessionId}/video/sync`);
      if (
        reqSeq !== videoSyncSeq ||
        reqSessionId !== sessionId ||
        currentMode !== "video" ||
        isEndingInterview
      ) {
        return;
      }
      if (data.completed || data.status === "completed") {
        stopVideoQuestionSync();
        await loadReport();
        return;
      }
      if (data.question && data.question_number >= currentQuestionNumber) {
        const hasChanged =
          data.question.question_id !== currentQuestionId ||
          data.question.text !== currentQuestionText ||
          data.question_number !== currentQuestionNumber;
        if (hasChanged) {
          renderQuestion(data.question, data.question_number, data.total_questions);
        }
      }
      if (Array.isArray(data.transcript) && data.transcript.length) {
        videoTranscriptItems = data.transcript;
        renderVideoTranscript(
          data.transcript,
          (data.question && data.question.question_id) || currentQuestionId
        );
      }
      if (data.interviewer_state) {
        updateVideoAutoStatus(data.interviewer_state);
      }
    } catch (_) {
      // Non-blocking background sync; keep current questions and answers visible on transient errors
    } finally {
      videoSyncInFlight = false;
    }
  }

  function startVideoQuestionSync() {
    stopVideoQuestionSync();
    syncVideoQuestion();
    videoSyncTimer = window.setInterval(syncVideoQuestion, 2000);
  }

  window.addEventListener("beforeunload", stopVideoQuestionSync);

  function getFullscreenElement() {
    return document.fullscreenElement || document.webkitFullscreenElement || null;
  }

  function enterBrowserFullscreen() {
    const el = document.documentElement;
    if (getFullscreenElement()) return;
    const req = el.requestFullscreen || el.webkitRequestFullscreen;
    if (typeof req === "function") {
      try {
        const res = req.call(el);
        if (res && typeof res.catch === "function") res.catch(() => {});
      } catch (_) {}
    }
  }

  function exitBrowserFullscreen() {
    if (!getFullscreenElement()) return;
    const exit = document.exitFullscreen || document.webkitExitFullscreen;
    if (typeof exit === "function") {
      try {
        const res = exit.call(document);
        if (res && typeof res.catch === "function") res.catch(() => {});
      } catch (_) {}
    }
  }

  function showGuardWarning(message, type = "fullscreen", extraMessage = "") {
    if (!guardModal || !guardMessage) return;
    activeWarningType = type;
    guardMessage.textContent = message;
    if (guardExtra) {
      if (extraMessage) {
        guardExtra.textContent = extraMessage;
        guardExtra.classList.remove("hidden");
      } else {
        guardExtra.textContent = "";
        guardExtra.classList.add("hidden");
      }
    }
    if (returnInterviewBtn) {
      returnInterviewBtn.textContent =
        type === "fullscreen" ? "Return to Fullscreen" : "Return to Interview";
    }
    guardModal.classList.remove("hidden");
  }

  function hideGuardWarning() {
    if (!guardModal) return;
    activeWarningType = null;
    if (guardExtra) {
      guardExtra.textContent = "";
      guardExtra.classList.add("hidden");
    }
    guardModal.classList.add("hidden");
  }

  function handleBeforeUnload(e) {
    if (!interviewGuardActive || isEndingInterview) return;
    e.preventDefault();
    e.returnValue = "";
    return "";
  }

  function handleFullscreenChange() {
    if (!interviewGuardActive || isEndingInterview || currentMode !== "video") return;
    if (!getFullscreenElement()) {
      // Show warning with button; browsers require a user gesture to re-enter fullscreen
      showGuardWarning(FULLSCREEN_EXIT_MSG, "fullscreen");
    } else if (activeWarningType === "fullscreen") {
      hideGuardWarning();
    }
  }

  function handleVisibilityChange() {
    if (!interviewGuardActive || isEndingInterview || currentMode !== "video") return;
    if (document.hidden) {
      if (!wasTabHidden) {
        wasTabHidden = true;
        tabSwitchCount += 1;
        updateTabSwitchBadge();
      }
      const extraMsg =
        tabSwitchCount >= 2
          ? `Repeated tab switching detected (${tabSwitchCount} times). Please stay on this interview window.`
          : "";
      showGuardWarning(TAB_SWITCH_MSG, "tab", extraMsg);
    } else {
      wasTabHidden = false;
    }
  }

  function enableInterviewGuards() {
    if (interviewGuardActive) return;
    interviewGuardActive = true;
    isEndingInterview = false;
    wasTabHidden = false;
    updateTabSwitchBadge();
    window.addEventListener("beforeunload", handleBeforeUnload);
    document.addEventListener("fullscreenchange", handleFullscreenChange);
    document.addEventListener("webkitfullscreenchange", handleFullscreenChange);
    document.addEventListener("visibilitychange", handleVisibilityChange);
  }

  function disableInterviewGuards() {
    interviewGuardActive = false;
    wasTabHidden = false;
    hideGuardWarning();
    updateTabSwitchBadge();
    window.removeEventListener("beforeunload", handleBeforeUnload);
    document.removeEventListener("fullscreenchange", handleFullscreenChange);
    document.removeEventListener("webkitfullscreenchange", handleFullscreenChange);
    document.removeEventListener("visibilitychange", handleVisibilityChange);
  }

  function stopMediaStreams() {
    if (activeMediaStream) {
      try {
        activeMediaStream.getTracks().forEach((t) => t.stop());
      } catch (_) {}
      activeMediaStream = null;
    }
    if ("speechSynthesis" in window) {
      try {
        window.speechSynthesis.cancel();
      } catch (_) {}
    }
    const avatarBody = document.getElementById("video-avatar-body");
    if (avatarBody) {
      const iframe = avatarBody.querySelector("iframe");
      if (iframe) {
        iframe.src = "about:blank";
        iframe.remove();
      }
    }
  }

  function cleanupInterviewExit() {
    stopVideoQuestionSync();
    disableInterviewGuards();
    tabSwitchCount = 0;
    wasTabHidden = false;
    updateTabSwitchBadge();
    stopMediaStreams();
    document.body.classList.remove("video-fullscreen-active");
    exitBrowserFullscreen();
  }

  if (returnInterviewBtn) {
    returnInterviewBtn.addEventListener("click", () => {
      hideGuardWarning();
      if (currentMode === "video" && interviewGuardActive && !isEndingInterview) {
        document.body.classList.add("video-fullscreen-active");
        enterBrowserFullscreen();
      }
    });
  }

  function applyInterviewModeUI(mode, videoAvatar) {
    currentMode = mode;
    const videoLayout = document.getElementById("video-room-layout");
    const videoBottom = document.getElementById("video-bottom-controls");
    const textBox = document.getElementById("text-question-box");
    const formAnswer = document.getElementById("form-answer");
    const lastFbBox = document.getElementById("last-feedback-box");

    if (mode === "video") {
      videoLayout.classList.remove("hidden");
      videoBottom.classList.remove("hidden");
      textBox.classList.add("hidden");
      formAnswer.classList.add("hidden");
      lastFbBox.classList.add("hidden");
      document.body.classList.add("video-fullscreen-active");
      updateVideoAutoStatus("listening");
      renderVideoAvatarState(videoAvatar);
      enableInterviewGuards();
      startVideoQuestionSync();
    } else {
      stopVideoQuestionSync();
      disableInterviewGuards();
      stopMediaStreams();
      document.body.classList.remove("video-fullscreen-active");
      exitBrowserFullscreen();
      videoLayout.classList.add("hidden");
      videoBottom.classList.add("hidden");
      textBox.classList.remove("hidden");
      formAnswer.classList.remove("hidden");
    }
  }

  async function requestMicPermissionPreview() {
    const badge = document.getElementById("video-mic-permission-badge");
    const statusText = document.getElementById("mic-status-text");
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      if (badge) badge.textContent = "Mic Unsupported";
      if (statusText) {
        statusText.textContent =
          "Microphone access is not supported in this browser. Switch to Text Mode to continue.";
      }
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      // Release immediately so the Beyond Presence iframe gets exclusive echo-cancelled mic access
      stream.getTracks().forEach((t) => t.stop());
      if (badge) badge.textContent = "Hands-free Mic Ready";
      if (statusText) {
        statusText.textContent =
          "Speak naturally — your answers are captured and transcribed automatically under each question.";
      }
    } catch (_) {
      if (badge) badge.textContent = "Mic Permission Needed";
      if (statusText) {
        statusText.textContent =
          "Microphone permission was denied. Allow microphone access in your browser or switch to Text Mode.";
      }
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
    tabSwitchCount = 0;
    wasTabHidden = false;
    if (selected === "video") {
      // Request fullscreen directly within the click gesture so browsers allow it
      enterBrowserFullscreen();
      requestMicPermissionPreview();
    }
    try {
      await startOrResumeInterview(selected);
    } catch (err) {
      if (selected === "video") {
        disableInterviewGuards();
        document.body.classList.remove("video-fullscreen-active");
        exitBrowserFullscreen();
      }
      showAlert(err.message);
    } finally {
      btn.disabled = false;
    }
  });

  document.getElementById("btn-fallback-text").addEventListener("click", () => {
    applyInterviewModeUI("text", null);
    showAlert("Switched to Text Interview mode. Your progress is preserved.", "info");
  });

  // Video Mode: Browser TTS helper (manual replay only)
  document.getElementById("btn-toggle-tts").addEventListener("click", () => {
    if (!("speechSynthesis" in window) || !currentQuestionText) return;
    window.speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(currentQuestionText);
    window.speechSynthesis.speak(utter);
  });

  // Screen 5: Interview Room
  function renderQuestion(q, num, total) {
    const answerAreaEl = document.getElementById("answer-textarea");
    const charCountEl = document.getElementById("answer-char-count");
    const isSameQuestion = currentQuestionId === q.question_id;

    // Persist any unsaved draft for the outgoing question without overwriting submitted answers
    if (currentQuestionId && !isSameQuestion && currentMode === "text") {
      const prevRecord = answersByQuestionId[currentQuestionId];
      if (!prevRecord || !prevRecord.submitted) {
        answersByQuestionId[currentQuestionId] = {
          questionId: currentQuestionId,
          questionNumber: currentQuestionNumber,
          text: answerAreaEl.value,
          submitted: false,
        };
      }
    }

    currentQuestionId = q.question_id;
    currentQuestionText = q.text;
    currentQuestionNumber = num;
    const remaining = Math.max(0, total - num);
    document.getElementById("question-progress-pill").textContent = `Question ${num} of ${total}`;
    document.getElementById("question-remaining-pill").textContent = `${remaining} remaining`;
    document.getElementById("question-category-pill").textContent = q.category.replace("_", " ");
    document.getElementById("question-difficulty-pill").textContent = q.difficulty;
    document.getElementById("question-followup-pill").classList.toggle("hidden", !q.is_followup);

    document.getElementById("current-question-text").textContent = q.text;
    document.getElementById("current-question-reason").textContent = q.reason || "";
    const videoQText = document.getElementById("video-question-text");
    const videoQReason = document.getElementById("video-question-reason");
    const videoQMeta = document.getElementById("video-q-meta");
    if (videoQText) videoQText.textContent = q.text;
    if (videoQReason) videoQReason.textContent = q.reason || "";
    if (videoQMeta) videoQMeta.textContent = `Question ${num} of ${total} (${remaining} remaining)`;

    if (currentMode === "video" && !videoTranscriptItems.length) {
      renderVideoTranscript(
        [
          {
            question_id: q.question_id,
            sequence_number: num,
            question_text: q.text,
            category: q.category,
            difficulty: q.difficulty,
            is_followup: !!q.is_followup,
            answer_text: null,
            answer_status: "recording",
          },
        ],
        q.question_id
      );
    }

    if (currentMode === "text") {
      if (!isSameQuestion) {
        const activeRecord = answersByQuestionId[q.question_id];
        const nextValue = activeRecord ? activeRecord.text : "";
        answerAreaEl.value = nextValue;
        charCountEl.textContent = `${nextValue.length} characters`;
      } else if (!answersByQuestionId[q.question_id]) {
        answersByQuestionId[q.question_id] = {
          questionId: q.question_id,
          questionNumber: num,
          text: answerAreaEl.value,
          submitted: false,
        };
      }
    }
  }

  const answerArea = document.getElementById("answer-textarea");
  answerArea.addEventListener("input", () => {
    const val = answerArea.value;
    document.getElementById("answer-char-count").textContent = `${val.length} characters`;
    if (currentQuestionId) {
      const existing = answersByQuestionId[currentQuestionId];
      if (!existing || !existing.submitted) {
        answersByQuestionId[currentQuestionId] = {
          questionId: currentQuestionId,
          questionNumber: currentQuestionNumber,
          text: val,
          submitted: false,
        };
      }
    }
  });

  document.getElementById("form-answer").addEventListener("submit", async (e) => {
    e.preventDefault();
    clearAlert();
    const submittingQuestionId = currentQuestionId;
    const submittingQuestionNumber = currentQuestionNumber;
    const text = answerArea.value.trim();
    if (!submittingQuestionId) {
      showAlert("No active question found. Please wait a moment and try again.");
      return;
    }
    if (!text) {
      showAlert("Please enter an answer before submitting.");
      return;
    }

    const btn = document.getElementById("btn-submit-answer");
    btn.disabled = true;
    btn.textContent = "Evaluating...";
    isSubmittingAnswer = true;
    const clientRequestId = `${sessionId}-${submittingQuestionId}-${Date.now()}`;

    try {
      const data = await apiFetch(`/api/v1/sessions/${sessionId}/answers`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          question_id: submittingQuestionId,
          answer_text: text,
          client_request_id: clientRequestId,
        }),
      });
      videoSyncSeq++;

      // Lock the submitted answer exclusively under its own question ID
      answersByQuestionId[submittingQuestionId] = {
        questionId: submittingQuestionId,
        questionNumber: submittingQuestionNumber,
        text,
        submitted: true,
      };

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
      isSubmittingAnswer = false;
      btn.disabled = false;
      btn.textContent = "Submit Answer";
    }
  });

  document.getElementById("btn-end-early").addEventListener("click", async () => {
    if (!sessionId || isEndingInterview) return;
    isEndingInterview = true;
    const btn = document.getElementById("btn-end-early");
    btn.disabled = true;
    btn.textContent = "Finalizing...";
    if (currentMode === "video") {
      updateVideoAutoStatus("transcribing");
    }
    try {
      stopVideoQuestionSync();
      stopMediaStreams();
      disableInterviewGuards();
      await apiFetch(`/api/v1/sessions/${sessionId}/complete`, { method: "POST" });
      if (currentMode === "video") {
        updateVideoAutoStatus("saved");
      }
      document.body.classList.remove("video-fullscreen-active");
      exitBrowserFullscreen();
      await loadReport();
    } catch (err) {
      showAlert(err.message);
    } finally {
      isEndingInterview = false;
      btn.disabled = false;
      btn.textContent = "End Interview";
    }
  });

  // Screen 6: Report
  async function loadReport() {
    cleanupInterviewExit();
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
    resetAnswerState();
    tabSwitchCount = 0;
    wasTabHidden = false;
    updateTabSwitchBadge();
    showScreen("details");
  });

  document.getElementById("btn-delete-session").addEventListener("click", async () => {
    if (!sessionId) return;
    try {
      await apiFetch(`/api/v1/sessions/${sessionId}`, { method: "DELETE" });
      localStorage.removeItem(STORAGE_KEY);
      sessionId = null;
      resetAnswerState();
      tabSwitchCount = 0;
      wasTabHidden = false;
      updateTabSwitchBadge();
      showScreen("details");
      showAlert("Your session and all associated data have been deleted.", "success");
    } catch (err) {
      showAlert(err.message);
    }
  });
})();
