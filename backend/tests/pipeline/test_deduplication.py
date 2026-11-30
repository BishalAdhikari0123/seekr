from datetime import datetime, timedelta, timezone

import pytest

from app.connectors.base import RawJob
from app.pipeline.cleaning import clean_job
from app.pipeline.deduplication import (
    DeduplicationConfig,
    cosine_similarity,
    deduplicate_jobs,
    job_key,
)


def make_clean_job(source: str, job_id: str, title: str, age_minutes: int = 0):
    return clean_job(
        RawJob(
            source=source,
            source_job_id=job_id,
            title=title,
            company_name="Example Ltd",
            description="Machine learning engineer role",
            canonical_url=f"https://example.test/{source}/{job_id}",
            location="London",
            fetched_at=datetime.now(timezone.utc) - timedelta(minutes=age_minutes),
        )
    )


def test_deduplicate_keeps_freshest_similar_posting() -> None:
    older = make_clean_job("adzuna", "1", "Senior ML Engineer", age_minutes=10)
    fresher = make_clean_job("greenhouse", "2", "Senior Machine Learning Engineer")

    result = deduplicate_jobs([older, fresher])

    assert result.unique_jobs == [fresher]
    assert result.duplicates[0].canonical_key == job_key(fresher)
    assert result.duplicates[0].duplicate_key == job_key(older)


def test_deduplicate_uses_embeddings_when_titles_differ() -> None:
    left = make_clean_job("adzuna", "1", "Applied Scientist")
    right = make_clean_job("greenhouse", "2", "Research Engineer")
    embeddings = {
        job_key(left): [1.0, 0.0],
        job_key(right): [0.99, 0.01],
    }

    result = deduplicate_jobs(
        [left, right],
        embeddings=embeddings,
        config=DeduplicationConfig(embedding_similarity_threshold=0.98),
    )

    assert len(result.unique_jobs) == 1
    assert result.duplicates[0].embedding_similarity is not None


def test_deduplicate_does_not_merge_conflicting_known_work_modes() -> None:
    remote = make_clean_job("adzuna", "1", "Senior Data Scientist - Remote")
    office = make_clean_job("greenhouse", "2", "Senior Data Scientist - On-site")

    result = deduplicate_jobs([remote, office])

    assert len(result.unique_jobs) == 2
    assert not result.duplicates


def test_cosine_similarity_rejects_mismatched_dimensions() -> None:
    with pytest.raises(ValueError, match="equal dimensions"):
        cosine_similarity([1.0], [1.0, 0.0])
