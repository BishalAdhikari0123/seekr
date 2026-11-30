import asyncio

import httpx
import pytest

from app.connectors.base import JobSearchQuery
from app.connectors.greenhouse import GreenhouseConnector


def test_greenhouse_uses_public_board_api_and_filters_jobs() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        token = request.url.path.split("/")[-2]
        assert request.url.params["content"] == "true"
        return httpx.Response(
            200,
            json={
                "jobs": [
                    {
                        "id": 8,
                        "title": "Senior Data Scientist",
                        "location": {"name": "London, UK"},
                        "absolute_url": f"https://boards.greenhouse.io/{token}/jobs/8",
                        "content": "<p>Build forecasting models</p>",
                    },
                    {
                        "id": 9,
                        "title": "Product Designer",
                        "location": {"name": "Remote"},
                        "absolute_url": f"https://boards.greenhouse.io/{token}/jobs/9",
                        "content": "<p>Design product experiences</p>",
                    },
                ]
            },
        )

    async def fetch():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            connector = GreenhouseConnector(
                boards={"acme-board": "Acme", "beta-board": "Beta"},
                client=client,
            )
            return await connector.fetch_jobs(
                JobSearchQuery(
                    search_terms="data scientist",
                    location="London",
                    page=1,
                    page_size=1,
                )
            )

    jobs = asyncio.run(fetch())

    assert len(requests) == 2
    assert len(jobs) == 1
    assert jobs[0].source_job_id == "acme-board:8"
    assert jobs[0].company_name == "Acme"
    assert jobs[0].location == "London, UK"


def test_greenhouse_paginates_across_boards() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        token = request.url.path.split("/")[-2]
        return httpx.Response(
            200,
            json={
                "jobs": [
                    {
                        "id": 3,
                        "title": "Engineer",
                        "location": {"name": "Remote"},
                        "absolute_url": f"https://boards.greenhouse.io/{token}/jobs/3",
                        "content": "Build software",
                    }
                ]
            },
        )

    async def fetch():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            connector = GreenhouseConnector(
                boards={"acme": "Acme", "beta": "Beta"},
                client=client,
            )
            return await connector.fetch_jobs(JobSearchQuery(page=2, page_size=1))

    jobs = asyncio.run(fetch())

    assert len(jobs) == 1
    assert jobs[0].source_job_id == "beta:3"


def test_greenhouse_requires_explicit_board_company_mapping() -> None:
    with pytest.raises(ValueError, match="At least one"):
        GreenhouseConnector(boards={})
    with pytest.raises(ValueError, match="non-empty"):
        GreenhouseConnector(boards={"board": ""})
