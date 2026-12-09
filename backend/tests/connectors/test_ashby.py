import asyncio

import httpx
import pytest

from app.connectors.base import ConnectorError, JobSearchQuery
from app.connectors.ashby import AshbyConnector


def test_ashby_uses_public_api_and_maps_listing_and_compensation() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.ashbyhq.com"
        assert request.url.path == "/posting-api/job-board/example"
        assert request.url.params["includeCompensation"] == "true"
        return httpx.Response(
            200,
            json={
                "jobs": [
                    {
                        "title": "Data Analyst",
                        "location": "London",
                        "workplaceType": "Hybrid",
                        "descriptionPlain": "Analyze product data.",
                        "publishedAt": "2026-12-01T10:00:00Z",
                        "jobUrl": "https://jobs.ashbyhq.com/example/job-1",
                        "compensation": {
                            "summaryComponents": [
                                {
                                    "compensationType": "Salary",
                                    "interval": "1 YEAR",
                                    "currencyCode": "GBP",
                                    "minValue": 50000,
                                    "maxValue": 70000,
                                }
                            ]
                        },
                    },
                    {
                        "title": "Hidden Listing",
                        "isListed": False,
                        "jobUrl": "https://jobs.ashbyhq.com/example/hidden",
                    },
                ]
            },
        )

    async def fetch():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            connector = AshbyConnector(
                boards={"example": "Example Ltd"},
                client=client,
            )
            return await connector.fetch_jobs(
                JobSearchQuery(search_terms="analyst", location="London")
            )

    jobs = asyncio.run(fetch())

    assert len(jobs) == 1
    assert jobs[0].source == "ashby"
    assert len(jobs[0].source_job_id) == 64
    assert jobs[0].company_name == "Example Ltd"
    assert jobs[0].description == "Analyze product data."
    assert jobs[0].salary_period == "year"
    assert jobs[0].minimum_salary == 50000


def test_ashby_paginates_public_board_results() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "jobs": [
                    {
                        "title": "Analyst One",
                        "jobUrl": "https://jobs.ashbyhq.com/example/one",
                    },
                    {
                        "title": "Analyst Two",
                        "jobUrl": "https://jobs.ashbyhq.com/example/two",
                    },
                ]
            },
        )

    async def fetch():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            connector = AshbyConnector(
                boards={"example": "Example"},
                client=client,
            )
            return await connector.fetch_jobs(JobSearchQuery(page=2, page_size=1))

    jobs = asyncio.run(fetch())

    assert [job.title for job in jobs] == ["Analyst Two"]


def test_ashby_maps_rate_limits_and_validates_boards() -> None:
    async def fetch():
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(
                lambda request: httpx.Response(429, request=request)
            )
        ) as client:
            connector = AshbyConnector(boards={"example": "Example"}, client=client)
            await connector.fetch_jobs(JobSearchQuery())

    with pytest.raises(ConnectorError, match="ashby API rate-limited"):
        asyncio.run(fetch())
    with pytest.raises(ValueError, match="At least one"):
        AshbyConnector(boards={})


def test_ashby_skips_invalid_listings_and_normalizes_period_variants() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "jobs": [
                    {
                        "title": "Engineer",
                        "location": "Remote",
                        "jobUrl": "https://jobs.ashbyhq.com/example/engineer",
                        "compensation": {
                            "summaryComponents": [
                                {
                                    "compensationType": "Salary",
                                    "interval": "1 MONTH",
                                    "currencyCode": "GBP",
                                    "minValue": 5000,
                                    "maxValue": 7000,
                                }
                            ]
                        },
                    },
                    {"title": "", "jobUrl": "https://jobs.ashbyhq.com/example/missing"},
                    {"title": "Missing URL"},
                ]
            },
        )

    async def fetch():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            connector = AshbyConnector(boards={"example": "Example"}, client=client)
            return await connector.fetch_jobs(JobSearchQuery())

    jobs = asyncio.run(fetch())

    assert len(jobs) == 1
    assert jobs[0].salary_period == "month"
