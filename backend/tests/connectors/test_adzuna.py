import asyncio

import httpx
import pytest

from app.connectors.adzuna import AdzunaConnector
from app.connectors.base import ConnectorError, JobSearchQuery


def test_adzuna_maps_official_search_response() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/gb/search/2")
        assert request.url.params["app_id"] == "test-id"
        assert request.url.params["app_key"] == "test-secret"
        assert request.url.params["what"] == "data scientist"
        assert request.url.params["where"] == "London"
        assert request.url.params["results_per_page"] == "10"
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "id": "123",
                        "title": "Data Scientist",
                        "company": {"display_name": "Example Ltd"},
                        "location": {"display_name": "London"},
                        "description": "A role summary",
                        "redirect_url": "https://jobs.example/123",
                        "created": "2025-01-02T03:04:05Z",
                        "salary_min": 50000,
                        "salary_max": 60000,
                    }
                ]
            },
        )

    async def fetch():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            connector = AdzunaConnector(
                app_id="test-id",
                app_key="test-secret",
                country="GB",
                client=client,
            )
            return await connector.fetch_jobs(
                JobSearchQuery(
                    search_terms="data scientist",
                    location="London",
                    page=2,
                    page_size=10,
                )
            )

    jobs = asyncio.run(fetch())

    assert len(jobs) == 1
    assert jobs[0].source_job_id == "gb:123"
    assert jobs[0].company_name == "Example Ltd"
    assert jobs[0].minimum_salary == 50000
    assert jobs[0].posted_at is not None


def test_adzuna_rate_limit_error_does_not_expose_api_key() -> None:
    async def fetch():
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(
                lambda request: httpx.Response(429, request=request)
            )
        ) as client:
            connector = AdzunaConnector(
                app_id="test-id",
                app_key="test-secret",
                country="gb",
                client=client,
            )
            await connector.fetch_jobs(JobSearchQuery())

    with pytest.raises(ConnectorError) as exc_info:
        asyncio.run(fetch())

    assert "429" in str(exc_info.value)
    assert "test-secret" not in str(exc_info.value)


def test_adzuna_requires_valid_credentials_and_country() -> None:
    with pytest.raises(ValueError, match="app_id and app_key"):
        AdzunaConnector(app_id="", app_key="", country="gb")
    with pytest.raises(ValueError, match="two-letter"):
        AdzunaConnector(app_id="id", app_key="key", country="gbr")
