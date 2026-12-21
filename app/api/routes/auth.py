from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.auth import (
    AUTH_COOKIE_NAME,
    create_session_token,
    get_current_user_optional,
    hash_secret,
    login_rate_limiter,
    require_candidate,
    verify_secret,
)
from app.core.config import Settings, get_settings
from app.db.database import get_db
from app.models.auth import CandidateAccount
from app.schemas.auth import (
    AuthUserResponse,
    CandidateLoginRequest,
    CandidateProfileResponse,
    CandidateProfileUpdateRequest,
    CandidateSignupRequest,
    ChangePasswordRequest,
    ForgotPasswordRequest,
)
from app.services.supabase_auth_service import (
    SUPABASE_AUTH_MANAGED_SENTINEL,
    SupabaseAuthClient,
    SupabaseAuthError,
)

router = APIRouter(prefix="/api/v1/auth", tags=["authentication"])


def compute_initials(full_name: str | None) -> str:
    parts = [p for p in (full_name or "").strip().split() if p]
    if not parts:
        return "C"
    if len(parts) == 1:
        return parts[0][:2].upper()
    return f"{parts[0][0]}{parts[-1][0]}".upper()


def _set_auth_cookie(
    response: Response, token: str, remember_me: bool, settings: Settings
) -> None:
    max_age = 60 * 60 * 24 * 14 if remember_me else 60 * 60 * 12
    response.set_cookie(
        key=AUTH_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        secure=settings.app_env == "production",
        max_age=max_age,
    )


@router.post("/signup", response_model=AuthUserResponse, status_code=status.HTTP_201_CREATED)
def candidate_signup(
    payload: CandidateSignupRequest,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AuthUserResponse:
    if payload.password != payload.confirm_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Passwords do not match.",
        )

    existing = (
        db.query(CandidateAccount)
        .filter(
            or_(
                CandidateAccount.email == payload.email,
                CandidateAccount.username == payload.username,
            )
        )
        .first()
    )
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email or username already exists.",
        )

    if settings.is_supabase_auth_configured:
        try:
            supa_user = SupabaseAuthClient(settings).sign_up(
                email=payload.email,
                password=payload.password,
                full_name=payload.full_name,
                username=payload.username,
            )
        except SupabaseAuthError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

        account = CandidateAccount(
            id=supa_user["user_id"],
            full_name=payload.full_name,
            username=payload.username,
            email=payload.email,
            password_hash=SUPABASE_AUTH_MANAGED_SENTINEL,
        )
    else:
        account = CandidateAccount(
            full_name=payload.full_name,
            username=payload.username,
            email=payload.email,
            password_hash=hash_secret(payload.password),
        )
    db.add(account)
    db.commit()
    db.refresh(account)

    token = create_session_token(
        subject_id=account.id,
        role="candidate",
        display_name=account.full_name,
        settings=settings,
        remember_me=False,
    )
    _set_auth_cookie(response, token, remember_me=False, settings=settings)

    return AuthUserResponse(
        authenticated=True,
        user_id=account.id,
        role="candidate",
        display_name=account.full_name,
        initials=compute_initials(account.full_name),
        redirect_url="/dashboard",
    )


@router.post("/login", response_model=AuthUserResponse)
def candidate_login(
    payload: CandidateLoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AuthUserResponse:
    client_ip = request.client.host if request.client else "unknown"
    rate_key = f"candidate:{client_ip}"
    login_rate_limiter.check_and_record(rate_key)

    ident = payload.identifier.strip().lower()
    account = (
        db.query(CandidateAccount)
        .filter(
            or_(
                CandidateAccount.email == ident,
                CandidateAccount.username == ident,
            )
        )
        .first()
    )

    if settings.is_supabase_auth_configured:
        email_for_auth = account.email if account else (ident if "@" in ident else None)
        authenticated_via_supabase = False
        if email_for_auth:
            try:
                supa_user = SupabaseAuthClient(settings).sign_in_with_password(
                    email=email_for_auth,
                    password=payload.password,
                )
                authenticated_via_supabase = True
                if not account:
                    meta = supa_user.get("user_metadata") or {}
                    derived_name = meta.get("full_name") or email_for_auth.split("@")[0]
                    base_username = (meta.get("username") or email_for_auth.split("@")[0]).lower()[:50]
                    candidate_username = base_username
                    suffix = 1
                    while (
                        db.query(CandidateAccount)
                        .filter(CandidateAccount.username == candidate_username)
                        .first()
                    ):
                        suffix += 1
                        candidate_username = f"{base_username}_{suffix}"[:60]
                    account = CandidateAccount(
                        id=supa_user["user_id"],
                        full_name=derived_name,
                        username=candidate_username,
                        email=supa_user["email"].lower(),
                        password_hash=SUPABASE_AUTH_MANAGED_SENTINEL,
                    )
                    db.add(account)
                    db.commit()
                    db.refresh(account)
            except SupabaseAuthError:
                authenticated_via_supabase = False

        if not authenticated_via_supabase:
            # Allow pre-migration local accounts to still log in
            if (
                account
                and account.is_active
                and account.password_hash != SUPABASE_AUTH_MANAGED_SENTINEL
                and verify_secret(payload.password, account.password_hash)
            ):
                pass
            else:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Invalid username/email or password.",
                )
        elif not account.is_active:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid username/email or password.",
            )
    else:
        if not account or not account.is_active or not verify_secret(payload.password, account.password_hash):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid username/email or password.",
            )

    login_rate_limiter.reset(rate_key)
    token = create_session_token(
        subject_id=account.id,
        role="candidate",
        display_name=account.full_name,
        settings=settings,
        remember_me=payload.remember_me,
    )
    _set_auth_cookie(response, token, remember_me=payload.remember_me, settings=settings)

    return AuthUserResponse(
        authenticated=True,
        user_id=account.id,
        role="candidate",
        display_name=account.full_name,
        initials=compute_initials(account.full_name),
        redirect_url="/dashboard",
    )


@router.post("/forgot-password")
def forgot_password(
    payload: ForgotPasswordRequest,
    settings: Settings = Depends(get_settings),
) -> dict:
    email = payload.email.strip().lower()
    if settings.is_supabase_auth_configured:
        SupabaseAuthClient(settings).recover_password(email)
    return {
        "accepted": True,
        "message": (
            f"If an account exists for {email}, "
            "password reset instructions will be sent to that address."
        ),
    }


@router.post("/logout")
def logout(response: Response) -> dict:
    response.delete_cookie(key=AUTH_COOKIE_NAME)
    return {"authenticated": False, "message": "Logged out successfully."}


@router.get("/me", response_model=AuthUserResponse)
def get_me(
    user: dict | None = Depends(get_current_user_optional),
) -> AuthUserResponse:
    if not user or user.get("role") != "candidate":
        return AuthUserResponse(authenticated=False)
    name = user.get("name") or ""
    return AuthUserResponse(
        authenticated=True,
        user_id=user.get("sub"),
        role="candidate",
        display_name=name,
        initials=compute_initials(name),
        redirect_url="/dashboard",
    )


@router.get("/profile", response_model=CandidateProfileResponse)
def get_candidate_profile(
    user: dict = Depends(require_candidate),
    db: Session = Depends(get_db),
) -> CandidateProfileResponse:
    account = db.query(CandidateAccount).filter(CandidateAccount.id == user["sub"]).first()
    if not account:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Candidate account not found.")
    return CandidateProfileResponse(
        user_id=account.id,
        full_name=account.full_name,
        username=account.username,
        email=account.email,
        initials=compute_initials(account.full_name),
        created_at=account.created_at.isoformat() if account.created_at else None,
    )


@router.put("/profile", response_model=CandidateProfileResponse)
def update_candidate_profile(
    payload: CandidateProfileUpdateRequest,
    response: Response,
    user: dict = Depends(require_candidate),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> CandidateProfileResponse:
    account = db.query(CandidateAccount).filter(CandidateAccount.id == user["sub"]).first()
    if not account:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Candidate account not found.")

    conflict = (
        db.query(CandidateAccount)
        .filter(CandidateAccount.email == payload.email, CandidateAccount.id != account.id)
        .first()
    )
    if conflict:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="That email address is already registered to another account.",
        )

    account.full_name = payload.full_name
    account.email = payload.email
    db.commit()
    db.refresh(account)

    token = create_session_token(
        subject_id=account.id,
        role="candidate",
        display_name=account.full_name,
        settings=settings,
        remember_me=True,
    )
    _set_auth_cookie(response, token, remember_me=True, settings=settings)

    return CandidateProfileResponse(
        user_id=account.id,
        full_name=account.full_name,
        username=account.username,
        email=account.email,
        initials=compute_initials(account.full_name),
        created_at=account.created_at.isoformat() if account.created_at else None,
    )


@router.post("/change-password")
def change_password(
    payload: ChangePasswordRequest,
    user: dict = Depends(require_candidate),
    db: Session = Depends(get_db),
) -> dict:
    if payload.new_password != payload.confirm_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New passwords do not match.",
        )
    account = db.query(CandidateAccount).filter(CandidateAccount.id == user["sub"]).first()
    if not account:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Candidate account not found.")
    if not verify_secret(payload.current_password, account.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Current password is incorrect.",
        )
    account.password_hash = hash_secret(payload.new_password)
    db.commit()
    return {"updated": True, "message": "Password updated successfully."}
