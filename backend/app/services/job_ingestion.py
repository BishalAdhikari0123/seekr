from __future__ import annotations

import logging
import os
from collections.abc import Sequence
from functools import lru_cache

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.connectors import (
    AdzunaConnector,
    AshbyConnector,
    ConnectorError,
    GreenhouseConnector,
    JobConnector,
    JobSearchQuery,
    LeverConnector,
    RawJob,
)
from app.core.environment import load_local_environment
from app.models.entities import Job, Skill
from app.pipeline.cleaning import JobCleaningError, clean_job
from app.pipeline.deduplication import deduplicate_jobs
from app.pipeline.skills import SkillExtractor
from app.services.embeddings import (
    EmbeddingDependencyError,
    EmbeddingService,
    cache_job_embedding,
)

logger = logging.getLogger("seekr.ingest")
_PAGE_SIZE = 50
_MAX_PAGES = 10
_SOURCES = ("adzuna", "greenhouse", "lever", "ashby")


def configured_connectors(
    requested_sources: Sequence[str] | None,
) -> list[JobConnector]:
    """Build the selected public-source connectors from local configuration."""
    available_sources: dict[str, bool] = {
        "adzuna": all(
            os.getenv(name, "").strip()
            for name in ("ADZUNA_APP_ID", "ADZUNA_APP_KEY", "ADZUNA_COUNTRY")
        ),
        "greenhouse": bool(os.getenv("GREENHOUSE_BOARDS", "").strip()),
        "lever": bool(os.getenv("LEVER_BOARDS", "").strip()),
        "ashby": bool(os.getenv("ASHBY_BOARDS", "").strip()),
    }
    selected_sources = list(requested_sources) if requested_sources else [
        name for name, available in available_sources.items() if available
    ]
    if not selected_sources:
        raise ValueError(
            "No job sources are configured. Set Adzuna credentials or "
            "GREENHOUSE_BOARDS, LEVER_BOARDS, or ASHBY_BOARDS in .env."
        )

    connectors: list[JobConnector] = []
    for source in selected_sources:
        if source not in _SOURCES:
            raise ValueError(f"Unsupported job source: {source}")
        if not available_sources[source]:
            raise ValueError(
                f"{source} is not configured. Check its required settings in .env."
            )
        if source == "adzuna":
            connectors.append(AdzunaConnector.from_env())
        elif source == "greenhouse":
            connectors.append(GreenhouseConnector.from_env())
        elif source == "lever":
            connectors.append(LeverConnector.from_env())
        else:
            connectors.append(AshbyConnector.from_env())
    return connectors


async def fetch_listings(
    connectors: Sequence[JobConnector],
    query: JobSearchQuery,
    pages: int,
) -> list[RawJob]:
    """Fetch available pages and close every connector after use."""
    listings: list[RawJob] = []
    try:
        if not 1 <= pages <= _MAX_PAGES:
            raise ValueError(f"pages must be between 1 and {_MAX_PAGES}")
        for connector in connectors:
            for page in range(1, pages + 1):
                page_query = query.model_copy(update={"page": page})
                current_page = await connector.fetch_jobs(page_query)
                listings.extend(current_page)
                if len(current_page) < query.page_size:
                    break
    finally:
        for connector in connectors:
            await connector.aclose()
    return listings


def upsert_jobs(
    session: Session,
    listings: list[RawJob],
    *,
    embedding_service: EmbeddingService,
    skill_extractor: SkillExtractor,
) -> tuple[int, int, int]:
    """Clean, deduplicate, embed, and upsert fetched listings."""
    cleaned = []
    skipped = 0
    for listing in listings:
        try:
            cleaned.append(clean_job(listing))
        except JobCleaningError as exc:
            logger.warning(
                "Skipping invalid listing source=%s id=%s: %s",
                listing.source,
                listing.source_job_id,
                exc,
            )
            skipped += 1

    unique_jobs = deduplicate_jobs(cleaned).unique_jobs
    upserted = 0
    jobs_by_key: dict[tuple[str, str], Job] = {}
    skills_by_name: dict[str, Skill] = {}

    try:
        for listing in unique_jobs:
            key = (listing.source, listing.source_job_id)
            job = jobs_by_key.get(key)
            if job is None:
                job = session.scalar(
                    select(Job).where(
                        Job.source == listing.source,
                        Job.source_job_id == listing.source_job_id,
                    )
                )
            if job is None:
                job = Job(
                    source=listing.source,
                    source_job_id=listing.source_job_id,
                    title=listing.title,
                    company_name=listing.company_name,
                    description=listing.description,
                    canonical_url=listing.canonical_url,
                )
                session.add(job)
            jobs_by_key[key] = job

            for field in (
                "title",
                "normalized_title",
                "company_name",
                "description",
                "canonical_url",
                "location",
                "work_mode",
                "seniority",
                "minimum_salary",
                "maximum_salary",
                "salary_currency",
                "salary_period",
                "posted_at",
                "fetched_at",
            ):
                setattr(job, field, getattr(listing, field))

            matched_skills: list[Skill] = []
            for skill_name in skill_extractor.extract_from_job(listing):
                skill = skills_by_name.get(skill_name)
                if skill is None:
                    skill = session.scalar(
                        select(Skill).where(Skill.canonical_name == skill_name)
                    )
                if skill is None:
                    skill = Skill(canonical_name=skill_name)
                    session.add(skill)
                skills_by_name[skill_name] = skill
                matched_skills.append(skill)
            job.skills = matched_skills
            cache_job_embedding(job, embedding_service)
            upserted += 1

        session.commit()
    except (EmbeddingDependencyError, SQLAlchemyError):
        session.rollback()
        raise

    return len(listings), upserted, skipped


@lru_cache(maxsize=1)
def _embedding_service() -> EmbeddingService:
    return EmbeddingService()


async def ingest_search(
    query_text: str,
    *,
    location: str | None = None,
    pages: int = 2,
    sources: Sequence[str] | None = None,
) -> tuple[int, int, int]:
    """Fetch one public search, then clean, embed, and upsert its listings."""
    load_local_environment()
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    if not query_text.strip():
        raise ValueError("query_text must not be empty")
    if not 1 <= pages <= _MAX_PAGES:
        raise ValueError(f"pages must be between 1 and {_MAX_PAGES}")
    query = JobSearchQuery(
        search_terms=query_text,
        location=location,
        page_size=_PAGE_SIZE,
    )
    connectors = configured_connectors(sources)
    listings = await fetch_listings(connectors, query, pages)

    from app.db.session import SessionLocal

    with SessionLocal() as session:
        return upsert_jobs(
            session,
            listings,
            embedding_service=_embedding_service(),
            skill_extractor=SkillExtractor(),
        )


__all__ = [
    "ConnectorError",
    "EmbeddingDependencyError",
    "configured_connectors",
    "fetch_listings",
    "ingest_search",
    "upsert_jobs",
]
