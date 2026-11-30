from datetime import datetime, timezone

import pytest
from sqlalchemy.dialects import postgresql

from app.models.entities import EMBEDDING_DIMENSIONS, Job
from app.retrieval import (
    build_retrieval_statement,
    retrieve_similar_jobs,
)


class FakeResult:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows


class FakeSession:
    def __init__(self, rows):
        self.rows = rows
        self.statement = None

    def execute(self, statement):
        self.statement = statement
        return FakeResult(self.rows)


def make_job() -> Job:
    return Job(
        source="test",
        source_job_id="1",
        title="Data Scientist",
        company_name="Example",
        description="Build models",
        canonical_url="https://example.test/jobs/1",
        fetched_at=datetime.now(timezone.utc),
    )


def make_embedding() -> list[float]:
    return [1.0] + [0.0] * (EMBEDDING_DIMENSIONS - 1)


def test_retrieval_query_uses_cosine_distance_and_model_filter() -> None:
    statement = build_retrieval_statement(
        make_embedding(),
        model_name="test-model",
        limit=25,
    )
    sql = str(statement.compile(dialect=postgresql.dialect()))

    assert "<=>" in sql
    assert "embedding_model" in sql
    assert "LIMIT" in sql
    assert "ix_jobs_embedding_hnsw" in {
        index.name for index in Job.__table__.indexes
    }


def test_retrieve_similar_jobs_returns_cosine_similarity() -> None:
    job = make_job()
    session = FakeSession([(job, 0.2)])

    results = retrieve_similar_jobs(
        session,
        make_embedding(),
        model_name="test-model",
    )

    assert results[0].job is job
    assert results[0].similarity == pytest.approx(0.8)
    assert session.statement is not None


def test_retrieval_rejects_invalid_embedding_dimensions() -> None:
    with pytest.raises(ValueError, match="dimensions"):
        build_retrieval_statement([0.0], model_name="test-model")
