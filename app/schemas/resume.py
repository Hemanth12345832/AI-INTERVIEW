from pydantic import BaseModel, Field


class ProjectItem(BaseModel):
    name: str = ""
    technologies: list[str] = Field(default_factory=list)
    description: str = ""


class ExperienceItem(BaseModel):
    role: str = ""
    organization: str = ""
    duration: str = ""
    highlights: list[str] = Field(default_factory=list)


class EducationItem(BaseModel):
    degree: str = ""
    institution: str = ""
    year: str = ""


class ResumeProfile(BaseModel):
    candidate_name_in_resume: str | None = None
    headline: str | None = None
    summary: str = ""
    skills: list[str] = Field(default_factory=list)
    tools: list[str] = Field(default_factory=list)
    projects: list[ProjectItem] = Field(default_factory=list)
    experience: list[ExperienceItem] = Field(default_factory=list)
    education: list[EducationItem] = Field(default_factory=list)
    certifications: list[str] = Field(default_factory=list)
    achievements: list[str] = Field(default_factory=list)
    likely_interview_topics: list[str] = Field(default_factory=list)
    unclear_claims: list[str] = Field(default_factory=list)


class ResumeUploadResponse(BaseModel):
    session_id: str
    status: str
    extracted_chars: int
    pages_processed: int
    profile: ResumeProfile
    message: str


class ResumeProfileUpdateRequest(BaseModel):
    summary: str | None = None
    headline: str | None = None
    skills: list[str] | None = None
    tools: list[str] | None = None
    certifications: list[str] | None = None
    achievements: list[str] | None = None
    likely_interview_topics: list[str] | None = None
