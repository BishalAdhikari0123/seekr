from __future__ import annotations

from datetime import datetime
from decimal import Decimal
import re
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    field_validator,
    model_validator,
)

from app.models.entities import ApplicationStatus, FeedbackAction

WorkMode = Literal["remote", "hybrid", "on_site"]
SalaryPeriod = Literal["year", "month", "week", "day", "hour"]
Seniority = Literal[
    "intern",
    "junior",
    "mid",
    "senior",
    "lead",
    "staff",
    "principal",
    "manager",
    "director",
    "executive",
]


class APIModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RegisterRequest(APIModel):
    email: EmailStr
    password: str = Field(min_length=12, max_length=128)
    consent: Literal[True]
    consent_version: str = Field(min_length=1, max_length=50)

    @field_validator("email", mode="before")
    @classmethod
    def strip_email_whitespace(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class TokenRequest(APIModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email", mode="before")
    @classmethod
    def strip_email_whitespace(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int = 1800


class ProfileUpdate(APIModel):
    skills: list[str] = Field(default_factory=list, max_length=200)
    seniority: Seniority | None = None
    target_titles: list[str] = Field(default_factory=list, max_length=50)
    preferred_locations: list[str] = Field(default_factory=list, max_length=50)
    work_modes: list[WorkMode] = Field(default_factory=list, max_length=3)
    minimum_salary: Decimal | None = Field(default=None, ge=0)
    maximum_salary: Decimal | None = Field(default=None, ge=0)
    salary_currency: str | None = Field(default=None, min_length=3, max_length=3)
    salary_period: SalaryPeriod | None = None
    blacklisted_companies: list[str] = Field(default_factory=list, max_length=200)

    @model_validator(mode="after")
    def validate_salary_range(self) -> ProfileUpdate:
        if (
            self.minimum_salary is not None
            and self.maximum_salary is not None
            and self.minimum_salary > self.maximum_salary
        ):
            raise ValueError("minimum salary exceeds maximum salary")
        if self.salary_currency and not re.fullmatch(
            r"[A-Za-z]{3}", self.salary_currency
        ):
            raise ValueError("salary currency must be a three-letter code")
        return self


class ProfileResponse(BaseModel):
    skills: list[str]
    seniority: str | None
    target_titles: list[str]
    preferred_locations: list[str]
    work_modes: list[str]
    minimum_salary: Decimal | None
    maximum_salary: Decimal | None
    salary_currency: str | None
    salary_period: str | None
    blacklisted_companies: list[str]


class CVUploadResponse(BaseModel):
    id: UUID
    media_type: str
    uploaded_at: datetime


class CVParseRequest(APIModel):
    ai_processing_consent: Literal[True]
    consent_version: str = Field(min_length=1, max_length=50)


class TailoringRequest(APIModel):
    cv_document_id: UUID
    job_id: UUID
    ai_processing_consent: Literal[True]
    consent_version: str = Field(min_length=1, max_length=50)


class CVExperience(APIModel):
    title: str
    employer: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    accomplishments: list[str] = Field(default_factory=list)


class CVEducation(APIModel):
    qualification: str
    institution: str | None = None
    start_date: str | None = None
    end_date: str | None = None


class ParsedCV(APIModel):
    skills: list[str] = Field(default_factory=list)
    experience: list[CVExperience] = Field(default_factory=list)
    education: list[CVEducation] = Field(default_factory=list)
    seniority: Seniority | None = None


CVSkillText = Annotated[str, Field(min_length=1, max_length=150)]
CVBulletText = Annotated[str, Field(min_length=1, max_length=2000)]


class UKCVDraftExperience(APIModel):
    title: str = Field(min_length=1, max_length=200)
    employer: str | None = Field(default=None, max_length=200)
    start_date: str | None = Field(default=None, max_length=100)
    end_date: str | None = Field(default=None, max_length=100)
    accomplishments: list[CVBulletText] = Field(default_factory=list, max_length=20)


class UKCVDraftEducation(APIModel):
    qualification: str = Field(min_length=1, max_length=300)
    institution: str | None = Field(default=None, max_length=200)
    start_date: str | None = Field(default=None, max_length=100)
    end_date: str | None = Field(default=None, max_length=100)


class UKCVDraftExportRequest(APIModel):
    full_name: str = Field(min_length=1, max_length=150)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=50)
    location: str | None = Field(default=None, max_length=150)
    target_job_title: str = Field(min_length=1, max_length=200)
    professional_profile: str = Field(default="", max_length=4000)
    skills: list[CVSkillText] = Field(default_factory=list, max_length=50)
    experience: list[UKCVDraftExperience] = Field(default_factory=list, max_length=30)
    education: list[UKCVDraftEducation] = Field(default_factory=list, max_length=30)

    @field_validator("full_name", "target_job_title")
    @classmethod
    def reject_blank_required_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be blank")
        return value.strip()


class GroundingEvidence(APIModel):
    source_fact_id: str
    quote: str = Field(min_length=1, max_length=500)


class GroundedStatement(APIModel):
    text: str = Field(min_length=1, max_length=2000)
    evidence: list[GroundingEvidence] = Field(min_length=1, max_length=5)


class TailoringResponse(APIModel):
    cv_bullet_suggestions: list[GroundedStatement] = Field(min_length=1, max_length=10)
    cover_letter_paragraphs: list[GroundedStatement] = Field(min_length=1, max_length=6)


class CVDocumentResponse(BaseModel):
    id: UUID
    media_type: str
    uploaded_at: datetime
    parsed: ParsedCV | None = None


class CVTextResponse(BaseModel):
    text: str


class ApplicationCreate(APIModel):
    job_id: UUID
    status: ApplicationStatus = ApplicationStatus.SAVED
    notes: str | None = Field(default=None, max_length=10000)
    applied_at: datetime | None = None
    follow_up_at: datetime | None = None


class ApplicationUpdate(APIModel):
    status: ApplicationStatus | None = None
    notes: str | None = Field(default=None, max_length=10000)
    applied_at: datetime | None = None
    follow_up_at: datetime | None = None


class ApplicationStatusEventResponse(BaseModel):
    from_status: ApplicationStatus | None
    to_status: ApplicationStatus
    created_at: datetime


class ApplicationResponse(BaseModel):
    id: UUID
    job_id: UUID
    title: str
    company_name: str
    canonical_url: str
    status: ApplicationStatus
    notes: str | None
    applied_at: datetime | None
    follow_up_at: datetime | None
    status_history: list[ApplicationStatusEventResponse]
    created_at: datetime
    updated_at: datetime


class FeedbackCreate(APIModel):
    job_id: UUID
    action: FeedbackAction


class FeedbackResponse(BaseModel):
    id: UUID
    job_id: UUID
    action: FeedbackAction
    created_at: datetime


class MatchResponse(BaseModel):
    job_id: UUID
    title: str
    company_name: str
    source: str
    canonical_url: str
    score: float
    why_matches: list[str]
    matched_skills: list[str]
    missing_skills: list[str]
    missing_critical_skills: list[str]
    features: dict[str, float]


class JobListingResponse(BaseModel):
    id: UUID
    title: str
    company_name: str
    source: str
    canonical_url: str
    location: str | None
    work_mode: str | None
    minimum_salary: Decimal | None
    maximum_salary: Decimal | None
    salary_currency: str | None
    salary_period: str | None
    posted_at: datetime | None


class JobDetailResponse(JobListingResponse):
    description: str
