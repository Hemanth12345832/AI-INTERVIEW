from contextlib import asynccontextmanager
import logging
from pathlib import Path
import time
from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.api.routes import auth, candidates, dashboard, health, interviews, reports, resumes
from app.api.routes.auth import compute_initials
from app.core.auth import get_current_user_optional
from app.core.config import get_settings
from app.core.logging import generate_request_id, request_id_ctx, setup_logging
from app.db.database import init_db

setup_logging()
logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = BASE_DIR / "templates"
STATIC_DIR = BASE_DIR / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    try:
        init_db()
    except Exception as exc:
        logger.error("Database initialization failed during startup: %s", exc)
    try:
        settings.upload_path.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        logger.warning("Could not pre-create upload dir: %s", exc)
    logger.info("PrepPulse started (env=%s, demo_mode=%s)", settings.app_env, settings.demo_mode or not settings.is_groq_configured)
    yield


app = FastAPI(
    title="PrepPulse API",
    description="AI-powered personalized interview practice application",
    version="1.0.0",
    lifespan=lifespan,
)

_settings = get_settings()
if _settings.allowed_origins.strip():
    origins = [o.strip() for o in _settings.allowed_origins.split(",") if o.strip()]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )


@app.middleware("http")
async def request_context_middleware(request: Request, call_next):
    req_id = generate_request_id()
    token = request_id_ctx.set(req_id)
    start = time.perf_counter()
    try:
        response = await call_next(request)
        duration_ms = round((time.perf_counter() - start) * 1000, 1)
        response.headers["X-Request-ID"] = req_id
        response.headers["Permissions-Policy"] = (
            'camera=(self "https://bey.chat"), microphone=(self "https://bey.chat")'
        )
        logger.info(
            "%s %s -> %d (%.1fms)",
            request.method,
            request.url.path,
            response.status_code,
            duration_ms,
        )
        return response
    finally:
        request_id_ctx.reset(token)


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

app.include_router(health.router)
app.include_router(auth.router)
app.include_router(dashboard.router)
app.include_router(candidates.router)
app.include_router(resumes.router)
app.include_router(interviews.router)
app.include_router(reports.router)


def _template_user(current_user: dict | None) -> dict | None:
    if not current_user or current_user.get("role") != "candidate":
        return None
    enriched = dict(current_user)
    enriched["initials"] = compute_initials(current_user.get("name"))
    return enriched


@app.get("/", response_class=HTMLResponse)
async def landing_page(
    request: Request,
    current_user: dict | None = Depends(get_current_user_optional),
):
    return templates.TemplateResponse(
        request=request,
        name="landing.html",
        context={"current_user": _template_user(current_user)},
    )


@app.get("/about", response_class=HTMLResponse)
async def about_page(
    request: Request,
    current_user: dict | None = Depends(get_current_user_optional),
):
    return templates.TemplateResponse(
        request=request,
        name="about.html",
        context={"current_user": _template_user(current_user)},
    )


@app.get("/login", response_class=HTMLResponse)
async def login_page(
    request: Request,
    current_user: dict | None = Depends(get_current_user_optional),
):
    if _template_user(current_user):
        return RedirectResponse(url="/dashboard", status_code=302)
    return templates.TemplateResponse(
        request=request,
        name="auth.html",
        context={"current_user": None, "initial_mode": "login"},
    )


@app.get("/signup", response_class=HTMLResponse)
async def signup_page(
    request: Request,
    current_user: dict | None = Depends(get_current_user_optional),
):
    if _template_user(current_user):
        return RedirectResponse(url="/dashboard", status_code=302)
    return templates.TemplateResponse(
        request=request,
        name="auth.html",
        context={"current_user": None, "initial_mode": "signup"},
    )


@app.get("/dashboard", response_class=HTMLResponse)
async def candidate_dashboard_page(
    request: Request,
    current_user: dict | None = Depends(get_current_user_optional),
):
    user = _template_user(current_user)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    return templates.TemplateResponse(
        request=request,
        name="dashboard.html",
        context={"current_user": user},
    )


@app.get("/profile", response_class=HTMLResponse)
async def candidate_profile_page(
    request: Request,
    current_user: dict | None = Depends(get_current_user_optional),
):
    user = _template_user(current_user)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    return templates.TemplateResponse(
        request=request,
        name="profile.html",
        context={"current_user": user},
    )


@app.get("/practice", response_class=HTMLResponse)
async def practice_page(
    request: Request,
    current_user: dict | None = Depends(get_current_user_optional),
):
    settings = get_settings()
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "current_user": _template_user(current_user),
            "max_upload_mb": settings.max_upload_mb,
            "demo_mode": settings.demo_mode or not settings.is_groq_configured,
        },
    )
