# PrepPulse — AI-Powered Interview Practice Platform

**Prepare Better. Interview Smarter.**

PrepPulse is a candidate-focused Python + FastAPI web application that turns a candidate's PDF resume into a personalised interview practice experience. It extracts resume details, generates role-aware questions and intelligent follow-ups via Groq, supports both **Text** and **Beyond Presence AI Video Avatar** interview modes, evaluates answers against a 5-dimension rubric, deterministically calculates the weighted score in Python, and generates an actionable performance report.

## Key Features

- **Candidate Authentication & Profile**: Secure signup, login, remember-me sessions (`scrypt` password hashing + HMAC-signed HTTP-only cookies), profile editing, and password updates.
- **Candidate Dashboard & History**: Overview of total interviews, latest score, average score, interview history, and one-click report reopening or session deletion.
- **PDF Resume Processing**: Validates PDF signature, MIME type, and file size; extracts text page-by-page with PyMuPDF; rejects scanned/empty PDFs; deletes the uploaded file immediately after extraction.
- **AI Resume Profile**: Extracts skills, tools, projects, experience, and likely interview topics with inline editing.
- **Text & Video Interview Modes**:
  - **Text Interview**: Distraction-free written Q&A with turn-by-turn feedback, follow-up questions, idempotent submission, and pause/resume support.
  - **AI Video Interview**: Dedicated two-column video interview room powered by **Beyond Presence** (`258b0d85-1643-4cbf-86fa-0f0521599317`) and **Groq Whisper** speech-to-text, with explicit retry and text-mode fallback controls.
- **Deterministic Rubric Scoring & Report**: Evaluates each answer across 5 weighted dimensions (`role_knowledge` 30%, `problem_solving` 25%, `communication` 20%, `resume_understanding` 15%, `relevance` 10%) and computes the 0–100 score in Python.
- **Light & Dark Mode**: Persistent theme toggle (`localStorage`) across all pages.

## Project Structure

```text
app/
├── main.py                         # FastAPI entry point & page routes
├── core/
│   ├── auth.py                     # scrypt hashing, HMAC cookies, rate limiting
│   ├── config.py                   # Pydantic settings (.env)
│   ├── logging.py                  # Structured logging & secret redaction
│   └── security.py                 # Safe upload paths & file cleanup
├── api/routes/
│   ├── auth.py                     # Candidate signup, login, profile, password
│   ├── candidates.py               # Interview session creation & state
│   ├── dashboard.py                # Candidate dashboard summary
│   ├── health.py                   # Health check
│   ├── interviews.py               # Mode, start, answers, transcribe, complete
│   ├── reports.py                  # Final report & session deletion
│   └── resumes.py                  # PDF upload & profile get/edit
├── db/database.py                  # SQLAlchemy engine & safe migrations
├── models/                         # SQLAlchemy ORM models
├── prompts/                        # Version-controlled LLM prompts
├── schemas/                        # Pydantic request/response schemas
└── services/                       # PDF, Groq, Beyond Presence, scoring, reports
templates/                          # Jinja2 HTML templates
static/                             # CSS (light/dark themes) & frontend JS
sample_resumes/                     # 3 synthetic test PDF resumes
tests/                              # Unit & end-to-end pytest suite
```

## Local Setup

1. **Create and activate a virtual environment**

   Windows (PowerShell):
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

   macOS/Linux:
   ```bash
   python -m venv .venv
   source .venv/bin/activate
   ```

2. **Install dependencies**

   ```bash
   pip install -r requirements.txt
   ```

3. **Configure environment variables**

   Copy `.env.example` to `.env` and fill in your API keys:
   ```powershell
   Copy-Item .env.example .env
   ```
   - `GROQ_API_KEY`: Your Groq API key (leave empty to use built-in demo fallback).
   - `GROQ_MODEL`: LLM model name (e.g., `openai/gpt-oss-120b`).
   - `GROQ_WHISPER_MODEL`: Speech-to-text model (`whisper-large-v3-turbo`).
   - `BEYOND_PRESENCE_API_KEY` & `BEYOND_PRESENCE_BASE_URL`: Beyond Presence credentials (`https://api.bey.dev/v1`).
   - `BEYOND_PRESENCE_AVATAR_ID`: Stock avatar ID (default `258b0d85-1643-4cbf-86fa-0f0521599317`).

4. **Run the application**

   ```bash
   uvicorn app.main:app --host 127.0.0.1 --port 8000
   ```
   - Web App: `http://127.0.0.1:8000`
   - FastAPI Swagger Docs: `http://127.0.0.1:8000/docs`

## Running Tests

Three synthetic test resumes are included in `sample_resumes/`. Run the automated test suite (uses mocked/demo AI so no provider quota is consumed):

```bash
pytest -v
```
