from pydantic import BaseModel, Field, field_validator


class CandidateSignupRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=120)
    username: str = Field(..., min_length=3, max_length=60)
    email: str = Field(..., min_length=5, max_length=255)
    password: str = Field(..., min_length=8, max_length=128)
    confirm_password: str = Field(..., min_length=8, max_length=128)

    @field_validator("full_name", "username", "email")
    @classmethod
    def strip_text(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Field cannot be blank.")
        return cleaned

    @field_validator("email")
    @classmethod
    def validate_email_format(cls, v: str) -> str:
        lower = v.lower()
        if "@" not in lower or "." not in lower.split("@", 1)[1]:
            raise ValueError("Please enter a valid email address.")
        return lower

    @field_validator("username")
    @classmethod
    def validate_username_chars(cls, v: str) -> str:
        lower = v.lower()
        if not all(c.isalnum() or c in {"_", "-", "."} for c in lower):
            raise ValueError("Username may contain only letters, numbers, '.', '-', or '_'.")
        return lower


class CandidateLoginRequest(BaseModel):
    identifier: str = Field(..., min_length=2, max_length=255)
    password: str = Field(..., min_length=1, max_length=128)
    remember_me: bool = False


class ForgotPasswordRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=255)


class CandidateProfileResponse(BaseModel):
    user_id: str
    full_name: str
    username: str
    email: str
    initials: str
    created_at: str | None = None


class CandidateProfileUpdateRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=120)
    email: str = Field(..., min_length=5, max_length=255)

    @field_validator("full_name", "email")
    @classmethod
    def strip_profile_fields(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Field cannot be blank.")
        return cleaned

    @field_validator("email")
    @classmethod
    def validate_email(cls, v: str) -> str:
        lower = v.lower()
        if "@" not in lower or "." not in lower.split("@", 1)[1]:
            raise ValueError("Please enter a valid email address.")
        return lower


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=8, max_length=128)
    confirm_password: str = Field(..., min_length=8, max_length=128)


class AuthUserResponse(BaseModel):
    authenticated: bool
    user_id: str | None = None
    role: str | None = None
    display_name: str | None = None
    initials: str | None = None
    redirect_url: str = "/dashboard"
