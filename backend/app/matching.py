from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Protocol, Sequence

from rapidfuzz.fuzz import token_set_ratio

from app.pipeline.cleaning import (
    normalize_company,
    normalize_salary_period,
    normalize_title_key,
    normalize_work_mode,
)

MATCH_FEATURE_NAMES = (
    "embedding_similarity",
    "skill_overlap",
    "skills_known",
    "missing_critical_skill_ratio",
    "seniority_gap",
    "seniority_known",
    "salary_fit",
    "salary_known",
    "location_fit",
    "location_known",
    "title_fit",
    "title_known",
    "freshness",
    "freshness_known",
)

_SENIORITY_RANKS = {
    "intern": 0,
    "junior": 1,
    "mid": 2,
    "senior": 3,
    "lead": 4,
    "staff": 4,
    "manager": 4,
    "principal": 5,
    "director": 5,
    "executive": 6,
}
_FRESHNESS_HALF_LIFE_DAYS = 30.0


class MatchableJob(Protocol):
    normalized_title: str
    company_name: str
    location: str | None
    work_mode: str | None
    seniority: str | None
    minimum_salary: Decimal | None
    maximum_salary: Decimal | None
    salary_currency: str | None
    salary_period: str | None
    posted_at: datetime | None


@dataclass(frozen=True)
class MatchProfile:
    """Only job-relevant skills and preferences used by the matching model."""

    skills: frozenset[str]
    seniority: str | None = None
    preferred_titles: tuple[str, ...] = ()
    preferred_locations: tuple[str, ...] = ()
    preferred_work_modes: tuple[str, ...] = ()
    minimum_salary: Decimal | None = None
    maximum_salary: Decimal | None = None
    salary_currency: str | None = None
    salary_period: str | None = None
    blacklisted_companies: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        for salary in (self.minimum_salary, self.maximum_salary):
            if salary is not None and (not salary.is_finite() or salary < 0):
                raise ValueError("salary preferences must be finite and non-negative")
        if (
            self.minimum_salary is not None
            and self.maximum_salary is not None
            and self.minimum_salary > self.maximum_salary
        ):
            raise ValueError("minimum salary preference exceeds maximum salary")
        object.__setattr__(
            self,
            "skills",
            frozenset(skill.strip().casefold() for skill in self.skills if skill.strip()),
        )
        object.__setattr__(
            self,
            "preferred_titles",
            tuple(
                normalize_title_key(title)
                for title in self.preferred_titles
                if normalize_title_key(title)
            ),
        )
        object.__setattr__(
            self,
            "preferred_locations",
            tuple(
                location.strip().casefold()
                for location in self.preferred_locations
                if location.strip()
            ),
        )
        object.__setattr__(
            self,
            "preferred_work_modes",
            tuple(
                normalized_mode
                for mode in self.preferred_work_modes
                if (
                    normalized_mode := normalize_work_mode(mode, "", None)
                )
            ),
        )
        object.__setattr__(
            self,
            "salary_currency",
            self.salary_currency.strip().upper() if self.salary_currency else None,
        )
        if self.salary_currency and not re.fullmatch(r"[A-Z]{3}", self.salary_currency):
            raise ValueError("salary currency must be a three-letter code")
        object.__setattr__(
            self,
            "salary_period",
            normalize_salary_period(self.salary_period),
        )
        object.__setattr__(
            self,
            "blacklisted_companies",
            frozenset(
                company_key
                for company in self.blacklisted_companies
                if (company_key := normalize_company(company)[1])
            ),
        )


@dataclass(frozen=True)
class MatchFeatures:
    embedding_similarity: float
    skill_overlap: float
    skills_known: float
    missing_critical_skill_ratio: float
    seniority_gap: float
    seniority_known: float
    salary_fit: float
    salary_known: float
    location_fit: float
    location_known: float
    title_fit: float
    title_known: float
    freshness: float
    freshness_known: float

    def as_vector(self) -> list[float]:
        """Return numeric features in the stable model-training order."""
        return [float(getattr(self, name)) for name in MATCH_FEATURE_NAMES]


@dataclass(frozen=True)
class MatchResult:
    score: float
    features: MatchFeatures
    matched_skills: tuple[str, ...]
    missing_skills: tuple[str, ...]
    missing_critical_skills: tuple[str, ...]
    is_blacklisted: bool


def _normalize_similarity(similarity: float | None) -> tuple[float, float]:
    if similarity is None:
        return 0.5, 0.0
    if not math.isfinite(similarity):
        raise ValueError("embedding similarity must be finite")
    return (max(-1.0, min(1.0, similarity)) + 1.0) / 2.0, 1.0


def _salary_fit(profile: MatchProfile, job: MatchableJob) -> tuple[float, float]:
    if profile.minimum_salary is None and profile.maximum_salary is None:
        return 0.5, 0.0
    if (
        job.minimum_salary is None
        and job.maximum_salary is None
        or not profile.salary_currency
        or not job.salary_currency
        or profile.salary_currency != job.salary_currency
        or not profile.salary_period
        or not job.salary_period
        or profile.salary_period != job.salary_period
    ):
        return 0.5, 0.0

    job_low = (
        job.minimum_salary
        if job.minimum_salary is not None
        else job.maximum_salary
    )
    job_high = (
        job.maximum_salary
        if job.maximum_salary is not None
        else job.minimum_salary
    )
    if job_low is None or job_high is None:
        return 0.5, 0.0
    scores: list[float] = []
    if profile.minimum_salary is not None:
        if job_high < profile.minimum_salary:
            scores.append(0.0)
        elif job_low >= profile.minimum_salary:
            scores.append(1.0)
        elif job_high == job_low:
            scores.append(0.0)
        else:
            scores.append(
                float((job_high - profile.minimum_salary) / (job_high - job_low))
            )
    if profile.maximum_salary is not None:
        if job_low > profile.maximum_salary:
            scores.append(0.0)
        elif job_high <= profile.maximum_salary:
            scores.append(1.0)
        elif job_high == job_low:
            scores.append(0.0)
        else:
            scores.append(
                float((profile.maximum_salary - job_low) / (job_high - job_low))
            )
    return sum(scores) / len(scores), 1.0


def _location_fit(profile: MatchProfile, job: MatchableJob) -> tuple[float, float]:
    components: list[float] = []
    if profile.preferred_work_modes:
        if job.work_mode is None:
            components.append(0.5)
        else:
            components.append(float(job.work_mode in profile.preferred_work_modes))
    if profile.preferred_locations:
        if job.location is None:
            components.append(0.5)
        else:
            components.append(
                max(
                    token_set_ratio(job.location.casefold(), location) / 100.0
                    for location in profile.preferred_locations
                )
            )
    if not components:
        return 0.5, 0.0
    return sum(components) / len(components), 1.0


def _title_fit(profile: MatchProfile, job: MatchableJob) -> tuple[float, float]:
    if not profile.preferred_titles:
        return 0.5, 0.0
    return (
        max(
            token_set_ratio(job.normalized_title, title) / 100.0
            for title in profile.preferred_titles
        ),
        1.0,
    )


def _freshness(job: MatchableJob, now: datetime) -> tuple[float, float]:
    if job.posted_at is None:
        return 0.5, 0.0
    if job.posted_at.tzinfo is None or now.tzinfo is None:
        raise ValueError("posted_at and now must be timezone-aware")
    age_days = max(
        0.0,
        (now.astimezone(timezone.utc) - job.posted_at.astimezone(timezone.utc)).total_seconds()
        / 86400.0,
    )
    score = math.exp(-math.log(2) * age_days / _FRESHNESS_HALF_LIFE_DAYS)
    return score, 1.0


def score_heuristic(
    profile: MatchProfile,
    job: MatchableJob,
    *,
    job_skills: Sequence[str],
    critical_skills: Sequence[str] = (),
    embedding_similarity: float | None = None,
    now: datetime | None = None,
) -> MatchResult:
    """Score one job with interpretable, job-relevant features only."""
    candidate_skills = {skill.casefold() for skill in profile.skills}
    job_skill_names = {
        skill.casefold(): skill.strip() for skill in job_skills if skill.strip()
    }
    job_skill_set = set(job_skill_names)
    critical_skill_names = {
        skill.casefold(): skill.strip() for skill in critical_skills if skill.strip()
    }
    matched_skill_keys = candidate_skills & job_skill_set
    missing_skill_keys = job_skill_set - candidate_skills
    missing_critical_keys = set(critical_skill_names) - candidate_skills
    skill_known = bool(job_skill_set)
    skill_overlap = (
        len(matched_skill_keys) / len(job_skill_set) if skill_known else 0.5
    )
    missing_critical_ratio = (
        len(missing_critical_keys) / len(critical_skill_names)
        if critical_skill_names
        else 0.0
    )

    candidate_rank = _SENIORITY_RANKS.get((profile.seniority or "").casefold())
    job_rank = _SENIORITY_RANKS.get((job.seniority or "").casefold())
    seniority_known = candidate_rank is not None and job_rank is not None
    seniority_gap = float(job_rank - candidate_rank) if seniority_known else 0.0
    if seniority_known:
        seniority_fit = max(
            0.0,
            1.0
            - max(seniority_gap, 0.0) * 0.18
            - max(-seniority_gap, 0.0) * 0.08,
        )
    else:
        seniority_fit = 0.5

    embedding_fit, embedding_known = _normalize_similarity(embedding_similarity)
    salary_fit, salary_known = _salary_fit(profile, job)
    location_fit, location_known = _location_fit(profile, job)
    title_fit, title_known = _title_fit(profile, job)
    freshness_fit, freshness_known = _freshness(
        job,
        now or datetime.now(timezone.utc),
    )

    features = MatchFeatures(
        embedding_similarity=embedding_fit,
        skill_overlap=skill_overlap,
        skills_known=float(skill_known),
        missing_critical_skill_ratio=missing_critical_ratio,
        seniority_gap=seniority_gap,
        seniority_known=float(seniority_known),
        salary_fit=salary_fit,
        salary_known=salary_known,
        location_fit=location_fit,
        location_known=location_known,
        title_fit=title_fit,
        title_known=title_known,
        freshness=freshness_fit,
        freshness_known=freshness_known,
    )
    score = (
        0.30 * embedding_fit
        + 0.25 * skill_overlap
        + 0.10 * seniority_fit
        + 0.10 * salary_fit
        + 0.10 * location_fit
        + 0.05 * title_fit
        + 0.10 * freshness_fit
        - 0.20 * missing_critical_ratio
    )
    company_key = normalize_company(job.company_name)[1]
    is_blacklisted = company_key in profile.blacklisted_companies
    if is_blacklisted:
        score = 0.0

    return MatchResult(
        score=max(0.0, min(1.0, score)),
        features=features,
        matched_skills=tuple(job_skill_names[key] for key in sorted(matched_skill_keys)),
        missing_skills=tuple(job_skill_names[key] for key in sorted(missing_skill_keys)),
        missing_critical_skills=tuple(
            critical_skill_names[key] for key in sorted(missing_critical_keys)
        ),
        is_blacklisted=is_blacklisted,
    )
