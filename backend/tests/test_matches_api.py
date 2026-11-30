from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.api import matches
from app.models.entities import UserPreferences
from app.services.embeddings import EmbeddingDependencyError


def test_matches_reads_salary_period_and_returns_empty_when_no_jobs(
    monkeypatch,
) -> None:
    preferences = UserPreferences(
        user_id=uuid4(),
        target_titles=["Software Engineer"],
        preferred_locations=[],
        work_modes=[],
        blacklisted_companies=[],
        salary_period="year",
    )
    profile_user = SimpleNamespace(
        preferences=preferences,
        skills=[],
        cv_documents=[],
    )

    class FakeSession:
        def scalar(self, statement):
            return profile_user

    class FakeEmbeddingService:
        model_name = "test-model"

        def embed_text(self, text: str) -> list[float]:
            assert "Software Engineer" in text
            return [0.0, 1.0]

    monkeypatch.setattr(matches, "_embedding_service", FakeEmbeddingService)
    monkeypatch.setattr(matches, "retrieve_similar_jobs", lambda *args, **kwargs: [])

    result = matches.get_matches(
        limit=20,
        user=SimpleNamespace(id=preferences.user_id),
        session=FakeSession(),
    )

    assert result == []


def test_matches_include_the_listing_source(monkeypatch) -> None:
    preferences = UserPreferences(
        user_id=uuid4(),
        target_titles=["Data Scientist"],
        preferred_locations=[],
        work_modes=[],
        blacklisted_companies=[],
    )
    profile_user = SimpleNamespace(
        preferences=preferences,
        skills=[],
        cv_documents=[],
    )
    job = SimpleNamespace(
        id=uuid4(),
        source="greenhouse",
        title="Data Scientist",
        normalized_title="data scientist",
        company_name="Example Ltd",
        canonical_url="https://example.test/jobs/1",
        location=None,
        work_mode=None,
        seniority=None,
        minimum_salary=None,
        maximum_salary=None,
        salary_currency=None,
        salary_period=None,
        posted_at=None,
    )

    class FakeSession:
        def scalar(self, statement):
            return profile_user

        def execute(self, statement):
            return SimpleNamespace(all=lambda: [])

    class FakeEmbeddingService:
        model_name = "test-model"

        def embed_text(self, text: str) -> list[float]:
            return [0.0, 1.0]

    monkeypatch.setattr(matches, "_embedding_service", FakeEmbeddingService)
    monkeypatch.setattr(
        matches,
        "retrieve_similar_jobs",
        lambda *args, **kwargs: [SimpleNamespace(job=job, similarity=0.8)],
    )

    result = matches.get_matches(
        limit=20,
        user=SimpleNamespace(id=preferences.user_id),
        session=FakeSession(),
    )

    assert result[0].source == "greenhouse"


def test_matches_returns_actionable_503_when_embedding_dependency_is_missing(
    monkeypatch,
) -> None:
    preferences = UserPreferences(
        user_id=uuid4(),
        target_titles=["Software Engineer"],
        preferred_locations=[],
        work_modes=[],
        blacklisted_companies=[],
        salary_period="year",
    )
    profile_user = SimpleNamespace(
        preferences=preferences,
        skills=[],
        cv_documents=[],
    )

    class FakeSession:
        def scalar(self, statement):
            return profile_user

    class MissingEmbeddingService:
        model_name = "test-model"

        def embed_text(self, text: str) -> list[float]:
            raise EmbeddingDependencyError("optional dependency is missing")

    monkeypatch.setattr(matches, "_embedding_service", MissingEmbeddingService)

    with pytest.raises(HTTPException) as exc_info:
        matches.get_matches(
            limit=20,
            user=SimpleNamespace(id=preferences.user_id),
            session=FakeSession(),
        )

    assert exc_info.value.status_code == 503
    assert "requirements-ml.txt" in exc_info.value.detail
