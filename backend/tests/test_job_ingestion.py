from __future__ import annotations

import asyncio
from datetime import datetime, timezone

import pytest

from app.connectors.base import JobSearchQuery, RawJob
from app.models.entities import Job, Skill
from app.pipeline.skills import SkillExtractor
from app.services import job_ingestion


def _raw_job(
    source_job_id: str,
    company_name: str,
    description: str,
) -> RawJob:
    return RawJob(
        source="test",
        source_job_id=source_job_id,
        title="Data Scientist",
        company_name=company_name,
        description=description,
        canonical_url=f"https://example.test/jobs/{source_job_id}",
        fetched_at=datetime.now(timezone.utc),
    )


def test_fetch_listings_pages_and_closes_connectors() -> None:
    class FakeConnector:
        def __init__(self) -> None:
            self.pages: list[int] = []
            self.closed = False

        async def fetch_jobs(self, query: JobSearchQuery) -> list[RawJob]:
            self.pages.append(query.page)
            count = 2 if query.page == 1 else 1
            return [
                _raw_job(
                    f"{query.page}-{index}",
                    f"Company {query.page}-{index}",
                    "Python SQL",
                )
                for index in range(count)
            ]

        async def aclose(self) -> None:
            self.closed = True

    connector = FakeConnector()
    listings = asyncio.run(
        job_ingestion.fetch_listings(
            [connector],
            JobSearchQuery(page_size=2),
            pages=4,
        )
    )

    assert connector.pages == [1, 2]
    assert connector.closed
    assert len(listings) == 3


def test_fetch_listings_closes_connectors_for_invalid_page_limit() -> None:
    class FakeConnector:
        closed = False

        async def fetch_jobs(self, query: JobSearchQuery) -> list[RawJob]:
            raise AssertionError("invalid page limits must not fetch")

        async def aclose(self) -> None:
            self.closed = True

    connector = FakeConnector()
    with pytest.raises(ValueError, match="pages must be between"):
        asyncio.run(
            job_ingestion.fetch_listings(
                [connector],
                JobSearchQuery(page_size=2),
                pages=11,
            )
        )

    assert connector.closed


def test_upsert_jobs_reuses_skill_rows_and_creates_embeddings() -> None:
    class FakeSession:
        def __init__(self) -> None:
            self.added: list[object] = []
            self.committed = False
            self.rolled_back = False

        def scalar(self, statement: object) -> None:
            return None

        def add(self, instance: object) -> None:
            self.added.append(instance)

        def commit(self) -> None:
            self.committed = True

        def rollback(self) -> None:
            self.rolled_back = True

    class FakeEmbeddingService:
        model_name = "test-embeddings"

        def job_text(self, job: Job) -> str:
            return job.title + job.description

        def content_hash(self, text: str) -> str:
            return text

        def embed_text(self, text: str) -> list[float]:
            return [1.0] + [0.0] * 383

    session = FakeSession()
    counts = job_ingestion.upsert_jobs(
        session,  # type: ignore[arg-type]
        [
            _raw_job("one", "Company One", "Python SQL"),
            _raw_job("two", "Company Two", "Python SQL"),
        ],
        embedding_service=FakeEmbeddingService(),  # type: ignore[arg-type]
        skill_extractor=SkillExtractor(),
    )

    jobs = [item for item in session.added if isinstance(item, Job)]
    skills = [item for item in session.added if isinstance(item, Skill)]
    assert counts == (2, 2, 0)
    assert len(jobs) == 2
    assert {skill.canonical_name for skill in skills} == {"Python", "SQL"}
    assert jobs[0].skills == jobs[1].skills
    assert all(job.embedding_model == "test-embeddings" for job in jobs)
    assert session.committed
    assert not session.rolled_back


def test_upsert_jobs_skips_invalid_listing_without_dropping_valid_jobs() -> None:
    class FakeSession:
        def __init__(self) -> None:
            self.added: list[object] = []
            self.committed = False

        def scalar(self, statement: object) -> None:
            return None

        def add(self, instance: object) -> None:
            self.added.append(instance)

        def commit(self) -> None:
            self.committed = True

        def rollback(self) -> None:
            raise AssertionError("invalid listings should not roll back valid jobs")

    class FakeEmbeddingService:
        model_name = "test-embeddings"

        def job_text(self, job: Job) -> str:
            return job.title + job.description

        def content_hash(self, text: str) -> str:
            return text

        def embed_text(self, text: str) -> list[float]:
            return [1.0] + [0.0] * 383

    session = FakeSession()
    counts = job_ingestion.upsert_jobs(
        session,  # type: ignore[arg-type]
        [
            _raw_job("invalid", "Ltd", "Python SQL"),
            _raw_job("valid", "Example Co", "Python SQL"),
        ],
        embedding_service=FakeEmbeddingService(),  # type: ignore[arg-type]
        skill_extractor=SkillExtractor(),
    )

    saved_jobs = [item for item in session.added if isinstance(item, Job)]
    assert counts == (2, 1, 1)
    assert len(saved_jobs) == 1
    assert saved_jobs[0].source_job_id == "valid"
    assert session.committed
