from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.connectors.base import RawJob
from app.matching import MATCH_FEATURE_NAMES, MatchProfile, score_heuristic
from app.models.entities import Job
from app.pipeline.cleaning import clean_job


def make_clean_job(**overrides):
    values = {
        "source": "test",
        "source_job_id": "job-1",
        "title": "Senior Data Scientist",
        "company_name": "Example Ltd",
        "description": "Python and machine learning",
        "canonical_url": "https://example.test/jobs/1",
        "location": "London, UK",
        "minimum_salary": Decimal("80000"),
        "maximum_salary": Decimal("100000"),
        "salary_currency": "GBP",
        "salary_period": "year",
        "posted_at": datetime.now(timezone.utc) - timedelta(days=5),
        "fetched_at": datetime.now(timezone.utc),
    }
    values.update(overrides)
    return clean_job(RawJob(**values))


def test_heuristic_score_exposes_ordered_job_relevant_features() -> None:
    profile = MatchProfile(
        skills=frozenset({"Python", "Machine Learning"}),
        seniority="senior",
        preferred_titles=("Data Scientist",),
        preferred_locations=("London",),
        preferred_work_modes=("on_site",),
        minimum_salary=Decimal("75000"),
        maximum_salary=Decimal("110000"),
        salary_currency="GBP",
        salary_period="year",
    )

    result = score_heuristic(
        profile,
        make_clean_job(),
        job_skills=["Python", "Machine Learning", "SQL"],
        critical_skills=["Python", "SQL"],
        embedding_similarity=0.8,
    )

    assert 0 <= result.score <= 1
    assert result.matched_skills == ("Machine Learning", "Python")
    assert result.missing_critical_skills == ("SQL",)
    assert len(result.features.as_vector()) == len(MATCH_FEATURE_NAMES)
    assert result.features.salary_known == 1


def test_blacklisted_company_is_zero_scored_and_salary_units_are_not_guessed() -> None:
    profile = MatchProfile(
        skills=frozenset(),
        blacklisted_companies=frozenset({"Example Limited"}),
        minimum_salary=Decimal("90000"),
    )
    job = make_clean_job(salary_currency=None, salary_period=None)

    result = score_heuristic(profile, job, job_skills=[])

    assert result.is_blacklisted
    assert result.score == 0
    assert result.features.salary_known == 0


def test_persisted_job_can_be_scored_without_cleaning_only_company_key() -> None:
    cleaned = make_clean_job()
    job = Job(
        source=cleaned.source,
        source_job_id=cleaned.source_job_id,
        title=cleaned.title,
        normalized_title=cleaned.normalized_title,
        company_name=cleaned.company_name,
        description=cleaned.description,
        canonical_url=cleaned.canonical_url,
        location=cleaned.location,
        work_mode=cleaned.work_mode,
        seniority=cleaned.seniority,
        minimum_salary=cleaned.minimum_salary,
        maximum_salary=cleaned.maximum_salary,
        salary_currency=cleaned.salary_currency,
        salary_period=cleaned.salary_period,
        posted_at=cleaned.posted_at,
        fetched_at=cleaned.fetched_at,
    )
    profile = MatchProfile(
        skills=frozenset(),
        blacklisted_companies=frozenset({"Example Limited"}),
    )

    result = score_heuristic(profile, job, job_skills=[])

    assert not hasattr(job, "company_key")
    assert result.is_blacklisted
    assert result.score == 0


def test_profile_rejects_reversed_salary_range() -> None:
    with pytest.raises(ValueError, match="exceeds"):
        MatchProfile(
            skills=frozenset(),
            minimum_salary=Decimal("100"),
            maximum_salary=Decimal("50"),
        )


def test_model_features_exclude_identity_and_demographic_fields() -> None:
    excluded = {"name", "photo", "age", "user_id", "date_of_birth"}

    assert excluded.isdisjoint(MATCH_FEATURE_NAMES)
