from __future__ import annotations

from functools import lru_cache
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.api.dependencies import get_current_user
from app.api.schemas import MatchResponse, ParsedCV
from app.core.security import decrypt_text
from app.db.session import get_db
from app.matching import (
    MATCH_FEATURE_NAMES,
    MatchProfile,
    MatchResult,
    score_heuristic,
)
from app.models.entities import CVDocument, Skill, User, UserPreferences, job_skills
from app.retrieval import retrieve_similar_jobs
from app.services.embeddings import EmbeddingDependencyError, EmbeddingService

router = APIRouter(prefix="/matches", tags=["matches"])


@lru_cache(maxsize=1)
def _embedding_service() -> EmbeddingService:
    return EmbeddingService()


def _load_parsed_cvs(documents: list[CVDocument]) -> list[ParsedCV]:
    parsed: list[ParsedCV] = []
    for document in sorted(
        documents,
        key=lambda item: item.uploaded_at,
    ):
        if document.parsed_data_encrypted is None:
            continue
        try:
            parsed.append(
                ParsedCV.model_validate_json(
                    decrypt_text(document.parsed_data_encrypted)
                )
            )
        except ValidationError:
            raise RuntimeError("Stored CV data failed validation") from None
    return parsed


def _why_matches(result: MatchResult) -> list[str]:
    reasons: list[str] = []
    if result.matched_skills:
        reasons.append(f"Matching skills: {', '.join(result.matched_skills[:5])}")
    if result.features.embedding_similarity >= 0.75:
        reasons.append("Strong semantic similarity to your selected skills and roles")
    if result.features.title_known and result.features.title_fit >= 0.8:
        reasons.append("Job title is close to one of your target roles")
    if result.features.salary_known and result.features.salary_fit >= 0.8:
        reasons.append("Advertised salary is within your stated range")
    if result.features.location_known and result.features.location_fit >= 0.8:
        reasons.append("Work mode or location fits your preferences")
    if not reasons:
        reasons.append("Matches your selected role and preference profile")
    return reasons


@router.get("", response_model=list[MatchResponse])
def get_matches(
    limit: int = Query(default=20, ge=1, le=100),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> list[MatchResponse]:
    profile_user = session.scalar(
        select(User)
        .options(
            selectinload(User.preferences),
            selectinload(User.skills),
            selectinload(User.cv_documents),
        )
        .where(User.id == user.id)
    )
    if profile_user is None:
        raise HTTPException(status_code=404, detail="User profile not found")

    preferences: UserPreferences | None = profile_user.preferences
    parsed_cvs = _load_parsed_cvs(profile_user.cv_documents)
    skills = {skill.canonical_name for skill in profile_user.skills}
    for parsed in parsed_cvs:
        skills.update(parsed.skills)
    target_titles = tuple(preferences.target_titles) if preferences else ()
    seniority = (
        preferences.seniority
        if preferences and preferences.seniority
        else next(
            (parsed.seniority for parsed in reversed(parsed_cvs) if parsed.seniority),
            None,
        )
    )
    if not skills and not target_titles:
        raise HTTPException(
            status_code=400,
            detail="Add skills or target job titles to your profile before matching",
        )

    profile = MatchProfile(
        skills=frozenset(skills),
        seniority=seniority,
        preferred_titles=target_titles,
        preferred_locations=(
            tuple(preferences.preferred_locations) if preferences else ()
        ),
        preferred_work_modes=tuple(preferences.work_modes) if preferences else (),
        minimum_salary=preferences.minimum_salary if preferences else None,
        maximum_salary=preferences.maximum_salary if preferences else None,
        salary_currency=preferences.salary_currency if preferences else None,
        salary_period=preferences.salary_period if preferences else None,
        blacklisted_companies=(
            frozenset(preferences.blacklisted_companies) if preferences else frozenset()
        ),
    )
    query_parts = [
        f"Skills: {', '.join(sorted(skills))}" if skills else "",
        f"Target roles: {', '.join(target_titles)}" if target_titles else "",
        f"Seniority: {seniority}" if seniority else "",
    ]
    query_text = "\n".join(part for part in query_parts if part)
    try:
        embedding_service = _embedding_service()
        query_embedding = embedding_service.embed_text(query_text)
    except EmbeddingDependencyError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Matching needs the optional ML dependencies. Install "
                "backend/requirements-ml.txt and restart the API."
            ),
        ) from exc
    candidates = retrieve_similar_jobs(
        session,
        query_embedding,
        model_name=embedding_service.model_name,
        limit=min(limit * 5, 500),
    )
    if not candidates:
        return []

    candidate_ids = [candidate.job.id for candidate in candidates]
    skill_rows = session.execute(
        select(
            job_skills.c.job_id,
            Skill.canonical_name,
            job_skills.c.is_critical,
        )
        .join(Skill, Skill.id == job_skills.c.skill_id)
        .where(job_skills.c.job_id.in_(candidate_ids))
    ).all()
    skills_by_job: dict[UUID, list[str]] = {}
    critical_skills_by_job: dict[UUID, list[str]] = {}
    for job_id, skill_name, is_critical in skill_rows:
        skills_by_job.setdefault(job_id, []).append(skill_name)
        if is_critical:
            critical_skills_by_job.setdefault(job_id, []).append(skill_name)

    ranked: list[tuple[float, float, MatchResponse]] = []
    for candidate in candidates:
        job = candidate.job
        result = score_heuristic(
            profile,
            job,
            job_skills=skills_by_job.get(job.id, []),
            critical_skills=critical_skills_by_job.get(job.id, []),
            embedding_similarity=candidate.similarity,
        )
        if result.is_blacklisted:
            continue
        features = dict(zip(MATCH_FEATURE_NAMES, result.features.as_vector()))
        ranked.append(
            (
                result.score,
                candidate.similarity,
                MatchResponse(
                    job_id=job.id,
                    title=job.title,
                    company_name=job.company_name,
                    source=job.source,
                    canonical_url=job.canonical_url,
                    score=result.score,
                    why_matches=_why_matches(result),
                    matched_skills=list(result.matched_skills),
                    missing_skills=list(result.missing_skills),
                    missing_critical_skills=list(result.missing_critical_skills),
                    features=features,
                ),
            )
        )
    ranked.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return [match for _, _, match in ranked[:limit]]
