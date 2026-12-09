from datetime import datetime, timezone
from decimal import Decimal

import pytest

from app.connectors.base import RawJob
from app.pipeline.cleaning import JobCleaningError, clean_job, normalize_description


def make_job(**overrides) -> RawJob:
    values = {
        "source": "test",
        "source_job_id": "job-1",
        "title": "**Senior** Data Scientist",
        "company_name": "Example Ltd.",
        "description": "Build models",
        "canonical_url": "https://example.test/jobs/1",
        "location": " London, UK ",
        "minimum_salary": Decimal("50000"),
        "maximum_salary": Decimal("70000"),
        "salary_currency": "gbp",
        "salary_period": "per annum",
        "posted_at": None,
        "fetched_at": datetime(2025, 1, 1, tzinfo=timezone.utc),
    }
    values.update(overrides)
    return RawJob(**values)


def test_clean_job_normalizes_common_fields() -> None:
    cleaned = clean_job(make_job())

    assert cleaned.title == "Senior Data Scientist"
    assert cleaned.normalized_title == "senior data scientist"
    assert cleaned.company_key == "example"
    assert cleaned.location == "London, UK"
    assert cleaned.seniority == "senior"
    assert cleaned.salary_currency == "GBP"
    assert cleaned.salary_period == "year"


def test_clean_job_inferrs_unambiguous_work_mode_from_title_and_location() -> None:
    cleaned = clean_job(make_job(title="Data Scientist - Remote"))

    assert cleaned.work_mode == "remote"


def test_clean_job_normalizes_entity_escaped_html_description() -> None:
    cleaned = clean_job(
        make_job(
            description=(
                "&lt;div&gt;&lt;p&gt;Lead data science&lt;/p&gt;"
                "&lt;ul&gt;&lt;li&gt;Build models&lt;/li&gt;"
                "&lt;li&gt;Mentor teams&lt;/li&gt;&lt;/ul&gt;&lt;/div&gt;"
            )
        )
    )

    assert cleaned.description == (
        "Lead data science\n• Build models\n• Mentor teams"
    )


def test_normalize_description_ignores_script_content() -> None:
    assert normalize_description(
        "<p>Visible role</p><script>alert('hidden')</script>"
    ) == "Visible role"


@pytest.mark.parametrize(
    "overrides",
    [
        {"minimum_salary": Decimal("-1")},
        {"minimum_salary": Decimal("80000"), "maximum_salary": Decimal("70000")},
        {"salary_currency": "US"},
    ],
)
def test_clean_job_rejects_invalid_salary_data(overrides: dict) -> None:
    with pytest.raises(JobCleaningError):
        clean_job(make_job(**overrides))
