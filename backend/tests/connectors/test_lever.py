import asyncio

import httpx
import pytest

from app.connectors.base import ConnectorError, JobSearchQuery
from app.connectors.lever import LeverConnector


def _posting(identifier: str, title: str, location: str = "London") -> dict[str, object]:
    return {
        "id": identifier,
        "text": title,
        "categories": {"location": location, "allLocations": [location]},
        "descriptionPlain": f"Build systems with {title}",
        "hostedUrl": f"https://jobs.lever.co/example/{identifier}",
        "workplaceType": "remote",
        "salaryRange": {
            "currency": "GBP",
            "interval": "yearly",
            "min": 60000,
            "max": 80000,
        },
    }


def test_lever_uses_public_api_and_maps_job_fields() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.lever.co"
        assert request.url.path == "/v0/postings/example"
        assert request.url.params["mode"] == "json"
        assert request.url.params["limit"] == "10"
        return httpx.Response(200, json=[_posting("job-1", "Data Engineer")])

    async def fetch():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            connector = LeverConnector(
                boards={"example": "Example Ltd"},
                client=client,
            )
            return await connector.fetch_jobs(
                JobSearchQuery(
                    search_terms="data engineer",
                    location="London",
                    page_size=10,
                )
            )

    jobs = asyncio.run(fetch())

    assert len(jobs) == 1
    assert jobs[0].source == "lever"
    assert jobs[0].source_job_id == "example:job-1"
    assert jobs[0].company_name == "Example Ltd"
    assert jobs[0].salary_currency == "GBP"


def test_lever_pages_through_results_until_filtered_page_is_filled() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        skip = int(request.url.params["skip"])
        if skip == 0:
            return httpx.Response(
                200,
                json=[_posting("one", "Designer"), _posting("two", "Engineer")],
            )
        if skip == 2:
            return httpx.Response(
                200,
                json=[_posting("three", "Data Engineer"), _posting("four", "Data Scientist")],
            )
        if skip == 4:
            return httpx.Response(
                200,
                json=[_posting("five", "Data Analyst"), _posting("six", "Data Engineer")],
            )
        return httpx.Response(200, json=[])

    async def fetch():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            connector = LeverConnector(
                boards={"example": "Example"},
                client=client,
            )
            return await connector.fetch_jobs(
                JobSearchQuery(search_terms="data", page=2, page_size=2)
            )

    jobs = asyncio.run(fetch())

    assert [job.source_job_id for job in jobs] == ["example:five", "example:six"]
    assert [request.url.params["skip"] for request in requests] == ["0", "2", "4"]


def test_lever_supports_eu_api_and_maps_rate_limits() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.eu.lever.co"
        return httpx.Response(429, request=request)

    async def fetch():
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler)
        ) as client:
            connector = LeverConnector(
                boards={"example": "Example"},
                region="eu",
                client=client,
            )
            await connector.fetch_jobs(JobSearchQuery())

    with pytest.raises(ConnectorError, match="lever API rate-limited"):
        asyncio.run(fetch())


def test_lever_validates_board_mapping_and_region() -> None:
    with pytest.raises(ValueError, match="At least one"):
        LeverConnector(boards={})
    with pytest.raises(ValueError, match="region"):
        LeverConnector(boards={"example": "Example"}, region="apac")


def test_lever_uses_all_locations_and_posted_timestamp() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        posting = _posting("job-2", "Backend Engineer")
        posting["categories"] = {"allLocations": ["Berlin, Germany"]}
        posting["createdAt"] = "2026-12-01T10:00:00Z"
        return httpx.Response(200, json=[posting])

    async def fetch():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            connector = LeverConnector(
                boards={"example": "Example"},
                client=client,
            )
            return await connector.fetch_jobs(
                JobSearchQuery(location="Berlin")
            )

    jobs = asyncio.run(fetch())

    assert len(jobs) == 1
    assert jobs[0].location == "Berlin, Germany"
    assert jobs[0].posted_at is not None
