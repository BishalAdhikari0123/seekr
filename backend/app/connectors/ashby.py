from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timezone
from decimal import Decimal
from typing import Mapping
from urllib.parse import quote

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.connectors.base import (
    ConnectorError,
    JobSearchQuery,
    RawJob,
    load_board_mapping,
    raise_for_source_status,
    validate_board_mapping,
)

_ASHBY_API = "https://api.ashbyhq.com/posting-api/job-board"
logger = logging.getLogger(__name__)


class _AshbySalaryComponent(BaseModel):
    model_config = ConfigDict(extra="ignore")

    compensationType: str | None = None
    interval: str | None = None
    currencyCode: str | None = None
    minValue: Decimal | None = None
    maxValue: Decimal | None = None


class _AshbyCompensation(BaseModel):
    model_config = ConfigDict(extra="ignore")

    summaryComponents: list[_AshbySalaryComponent] = Field(default_factory=list)


class _AshbyListing(BaseModel):
    model_config = ConfigDict(extra="ignore")

    title: str = ""
    location: str | None = None
    department: str | None = None
    team: str | None = None
    isListed: bool = True
    workplaceType: str | None = None
    descriptionPlain: str | None = None
    descriptionHtml: str | None = None
    publishedAt: datetime | None = None
    jobUrl: str = ""
    compensation: _AshbyCompensation | None = None


class _AshbyResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    jobs: list[_AshbyListing]


class AshbyConnector:
    """Fetch currently published jobs from configured public Ashby job boards."""

    source = "ashby"

    def __init__(
        self,
        *,
        boards: Mapping[str, str],
        timeout: float = 20.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._boards = validate_board_mapping(boards, "Ashby")
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        self._timeout = timeout
        self._client = client
        self._owns_client = client is None

    @classmethod
    def from_env(cls, *, timeout: float = 20.0) -> AshbyConnector:
        """Create a connector from ASHBY_BOARDS JSON slug-to-company mapping."""
        return cls(
            boards=load_board_mapping("ASHBY_BOARDS", "Ashby"),
            timeout=timeout,
        )

    async def fetch_jobs(self, query: JobSearchQuery) -> list[RawJob]:
        client = self._get_client()
        jobs: list[RawJob] = []
        search_terms = query.search_terms.casefold().split() if query.search_terms else []
        requested_location = query.location.casefold() if query.location else None
        fetched_at = datetime.now(timezone.utc)

        for board, company_name in self._boards.items():
            url = f"{_ASHBY_API}/{quote(board, safe='')}"
            try:
                response = await client.get(
                    url,
                    params={"includeCompensation": "true"},
                    headers={"Accept": "application/json"},
                    timeout=self._timeout,
                )
            except httpx.RequestError:
                raise ConnectorError("Ashby API request failed") from None

            raise_for_source_status(self.source, response.status_code)
            try:
                payload = _AshbyResponse.model_validate(response.json())
            except (ValueError, ValidationError) as exc:
                raise ConnectorError("Ashby API returned an invalid response") from exc

            for listing in payload.jobs:
                if not listing.isListed or not listing.title.strip():
                    continue
                if not listing.jobUrl.strip():
                    logger.warning(
                        "Skipping Ashby listing with missing URL (board=%s)",
                        board,
                    )
                    continue
                location = listing.location
                searchable = " ".join(
                    (
                        listing.title,
                        listing.descriptionPlain or "",
                        listing.descriptionHtml or "",
                        listing.department or "",
                        listing.team or "",
                        company_name,
                        location or "",
                    )
                ).casefold()
                if search_terms and not all(term in searchable for term in search_terms):
                    continue
                if requested_location and (
                    location is None or requested_location not in location.casefold()
                ):
                    continue

                salary = next(
                    (
                        component
                        for component in (
                            listing.compensation.summaryComponents
                            if listing.compensation
                            else []
                        )
                        if component.compensationType == "Salary"
                    ),
                    None,
                )
                period = (
                    salary.interval.strip().casefold().removeprefix("1 ")
                    if salary and salary.interval
                    else None
                )
                jobs.append(
                    RawJob(
                        source=self.source,
                        source_job_id=hashlib.sha256(
                            listing.jobUrl.encode("utf-8")
                        ).hexdigest(),
                        title=listing.title,
                        company_name=company_name,
                        description=listing.descriptionPlain
                        or listing.descriptionHtml
                        or "",
                        canonical_url=listing.jobUrl,
                        location=location,
                        work_mode=listing.workplaceType,
                        minimum_salary=salary.minValue if salary else None,
                        maximum_salary=salary.maxValue if salary else None,
                        salary_currency=salary.currencyCode if salary else None,
                        salary_period=period,
                        posted_at=listing.publishedAt,
                        fetched_at=fetched_at,
                    )
                )

        start = (query.page - 1) * query.page_size
        return jobs[start : start + query.page_size]

    async def aclose(self) -> None:
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=self._timeout,
                follow_redirects=False,
            )
        return self._client
