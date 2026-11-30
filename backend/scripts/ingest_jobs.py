from __future__ import annotations

import argparse
import asyncio
import logging
import os
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.connectors import (
    AdzunaConnector,
    ConnectorError,
    GreenhouseConnector,
    JobConnector,
    JobSearchQuery,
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
_MAX_PAGES = 10
_PAGE_SIZE = 50


def _configured_connectors(
    requested_sources: Sequence[str] | None,
) -> list[JobConnector]:
    available_sources: dict[str, bool] = {
        "adzuna": all(
            os.getenv(name, "").strip()
            for name in ("ADZUNA_APP_ID", "ADZUNA_APP_KEY", "ADZUNA_COUNTRY")
        ),
        "greenhouse": bool(os.getenv("GREENHOUSE_BOARDS", "").strip()),
    }
    selected_sources = list(requested_sources) if requested_sources else [
        name for name, available in available_sources.items() if available
    ]
    if not selected_sources:
        raise ValueError(
            "No job sources are configured. Set Adzuna credentials or "
            "GREENHOUSE_BOARDS in .env."
        )

    connectors: list[JobConnector] = []
    for source in selected_sources:
        if not available_sources.get(source, False):
            raise ValueError(
                f"{source} is not configured. Check its required settings in .env."
            )
        if source == "adzuna":
            connectors.append(AdzunaConnector.from_env())
        elif source == "greenhouse":
            connectors.append(GreenhouseConnector.from_env())
    return connectors


async def _fetch_listings(
    connectors: Sequence[JobConnector],
    query: JobSearchQuery,
    pages: int,
) -> list[RawJob]:
    listings: list[RawJob] = []
    try:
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


def _upsert_jobs(
    session: Session,
    listings: list[RawJob],
    *,
    embedding_service: EmbeddingService,
    skill_extractor: SkillExtractor,
) -> tuple[int, int, int]:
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


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Fetch public job listings and save them for Seekr matching."
    )
    parser.add_argument(
        "--query",
        required=True,
        help="Target role or skills, e.g. 'data scientist' or 'Python engineer'.",
    )
    parser.add_argument(
        "--location",
        help="Optional source location filter, e.g. 'London' or 'United Kingdom'.",
    )
    parser.add_argument(
        "--sources",
        nargs="+",
        choices=("adzuna", "greenhouse"),
        help="Sources to query; defaults to all sources configured in .env.",
    )
    parser.add_argument(
        "--pages",
        type=int,
        default=2,
        choices=range(1, _MAX_PAGES + 1),
        metavar=f"1-{_MAX_PAGES}",
        help=f"Pages per source (default: 2, maximum: {_MAX_PAGES}).",
    )
    return parser.parse_args()


async def _run(args: argparse.Namespace) -> tuple[int, int, int]:
    load_local_environment()
    connectors = _configured_connectors(args.sources)
    query = JobSearchQuery(
        search_terms=args.query,
        location=args.location,
        page_size=_PAGE_SIZE,
    )
    listings = await _fetch_listings(connectors, query, args.pages)

    from app.db.session import SessionLocal

    with SessionLocal() as session:
        return _upsert_jobs(
            session,
            listings,
            embedding_service=EmbeddingService(),
            skill_extractor=SkillExtractor(),
        )


def main() -> None:
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    args = _parse_args()
    try:
        fetched, saved, skipped = asyncio.run(_run(args))
    except (ConnectorError, EmbeddingDependencyError, JobCleaningError, SQLAlchemyError, ValueError) as exc:
        raise SystemExit(f"Job ingestion failed: {exc}") from exc
    logger.info(
        "Fetched %s postings and saved %s unique jobs.",
        fetched,
        saved,
    )
    if skipped:
        logger.info("Skipped %s invalid listings; see warnings above.", skipped)


if __name__ == "__main__":
    main()
