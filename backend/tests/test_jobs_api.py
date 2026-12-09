from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.api.jobs import get_job, search_jobs


def test_job_search_applies_filters_and_returns_listing_fields() -> None:
    job = SimpleNamespace(
        id=uuid4(),
        title="Senior Data Analyst",
        company_name="Example Ltd",
        source="greenhouse",
        canonical_url="https://example.test/jobs/1",
        location="London",
        work_mode="hybrid",
        minimum_salary=Decimal("65000"),
        maximum_salary=Decimal("85000"),
        salary_currency="GBP",
        salary_period="year",
        posted_at=datetime(2026, 11, 30, tzinfo=timezone.utc),
    )

    class FakeSession:
        def scalars(self, statement):
            params = statement.compile().params
            assert "%Analyst%" in params.values()
            assert "%London%" in params.values()
            assert "hybrid" in params.values()
            assert Decimal("60000") in params.values()
            assert "GBP" in params.values()
            return SimpleNamespace(all=lambda: [job])

    results = search_jobs(
        q="Analyst",
        location="London",
        work_mode="hybrid",
        minimum_salary=Decimal("60000"),
        salary_currency="GBP",
        posted_within_days=None,
        sort="newest",
        limit=30,
        offset=0,
        _user=SimpleNamespace(id=uuid4()),
        session=FakeSession(),
    )

    assert len(results) == 1
    assert results[0].title == "Senior Data Analyst"
    assert results[0].location == "London"
    assert results[0].minimum_salary == Decimal("65000")


def test_job_search_supports_empty_results() -> None:
    class FakeSession:
        def scalars(self, statement):
            return SimpleNamespace(all=lambda: [])

    assert search_jobs(
        q=None,
        location=None,
        work_mode=None,
        minimum_salary=None,
        salary_currency=None,
        posted_within_days=None,
        sort="newest",
        limit=30,
        offset=0,
        _user=SimpleNamespace(id=uuid4()),
        session=FakeSession(),
    ) == []


def test_job_salary_sort_requires_a_currency() -> None:
    with pytest.raises(HTTPException) as raised:
        search_jobs(
            q=None,
            location=None,
            work_mode=None,
            minimum_salary=None,
            salary_currency=None,
            posted_within_days=None,
            sort="salary_high",
            limit=30,
            offset=0,
            _user=SimpleNamespace(id=uuid4()),
            session=SimpleNamespace(),
        )

    assert raised.value.status_code == 422


def test_job_detail_returns_full_description() -> None:
    job_id = uuid4()
    job = SimpleNamespace(
        id=job_id,
        title="Senior Data Analyst",
        company_name="Example Ltd",
        source="greenhouse",
        canonical_url="https://example.test/jobs/1",
        location="London",
        work_mode="hybrid",
        minimum_salary=Decimal("65000"),
        maximum_salary=Decimal("85000"),
        salary_currency="GBP",
        salary_period="year",
        posted_at=datetime(2026, 11, 30, tzinfo=timezone.utc),
        description="Build reports and partner with product teams.",
    )

    class FakeSession:
        def get(self, model, identifier):
            assert identifier == job_id
            return job

    result = get_job(
        job_id=job_id,
        _user=SimpleNamespace(id=uuid4()),
        session=FakeSession(),
    )

    assert result.description == job.description
    assert result.title == job.title


def test_job_detail_decodes_escaped_html_description() -> None:
    job = SimpleNamespace(
        id=uuid4(),
        title="Lead Data Scientist",
        company_name="Example",
        source="greenhouse",
        canonical_url="https://example.test/jobs/1",
        location=None,
        work_mode=None,
        minimum_salary=None,
        maximum_salary=None,
        salary_currency=None,
        salary_period=None,
        posted_at=None,
        description="&lt;p&gt;Build models&lt;/p&gt;&lt;p&gt;Lead a team&lt;/p&gt;",
    )

    result = get_job(
        job_id=job.id,
        _user=SimpleNamespace(id=uuid4()),
        session=SimpleNamespace(get=lambda *_args: job),
    )

    assert result.description == "Build models\nLead a team"


def test_job_detail_returns_404_for_unknown_job() -> None:
    with pytest.raises(HTTPException) as raised:
        get_job(
            job_id=uuid4(),
            _user=SimpleNamespace(id=uuid4()),
            session=SimpleNamespace(get=lambda *_args: None),
        )

    assert raised.value.status_code == 404
