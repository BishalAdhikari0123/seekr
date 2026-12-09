from __future__ import annotations

import logging
import os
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

logger = logging.getLogger(__name__)


class _LeverCategories(BaseModel):
    model_config = ConfigDict(extra="ignore")

    location: str | None = None
    allLocations: list[str] = Field(default_factory=list)


class _LeverSalaryRange(BaseModel):
    model_config = ConfigDict(extra="ignore")

    currency: str | None = None
    interval: str | None = None
    min: Decimal | None = None
    max: Decimal | None = None


class _LeverListing(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str = Field(default="", max_length=100)
    text: str = ""
    categories: _LeverCategories = Field(default_factory=_LeverCategories)
    descriptionPlain: str | None = None
    description: str = ""
    hostedUrl: str = ""
    workplaceType: str | None = None
    salaryRange: _LeverSalaryRange | None = None
    createdAt: datetime | None = None


class LeverConnector:
    """Fetch published jobs from configured public Lever job sites."""

    source = "lever"

    def __init__(
        self,
        *,
        boards: Mapping[str, str],
        region: str = "global",
        timeout: float = 20.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._boards = validate_board_mapping(boards, "Lever")
        self._region = region.strip().casefold()
        if self._region not in {"global", "eu"}:
            raise ValueError("Lever region must be 'global' or 'eu'")
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        self._timeout = timeout
        self._client = client
        self._owns_client = client is None

    @classmethod
    def from_env(cls, *, timeout: float = 20.0) -> LeverConnector:
        """Create a connector from LEVER_BOARDS and optional LEVER_REGION."""
        boards = load_board_mapping("LEVER_BOARDS", "Lever")
        return cls(
            boards=boards,
            region=os.getenv("LEVER_REGION", "global"),
            timeout=timeout,
        )

    async def fetch_jobs(self, query: JobSearchQuery) -> list[RawJob]:
        client = self._get_client()
        host = "api.eu.lever.co" if self._region == "eu" else "api.lever.co"
        jobs: list[RawJob] = []
        search_terms = query.search_terms.casefold().split() if query.search_terms else []
        requested_location = query.location.casefold() if query.location else None
        fetched_at = datetime.now(timezone.utc)
        target_count = query.page * query.page_size

        for site, company_name in self._boards.items():
            url = f"https://{host}/v0/postings/{quote(site, safe='')}"
            skip = 0
            while len(jobs) < target_count:
                try:
                    response = await client.get(
                        url,
                        params={
                            "mode": "json",
                            "skip": skip,
                            "limit": query.page_size,
                        },
                        headers={"Accept": "application/json"},
                        timeout=self._timeout,
                    )
                except httpx.RequestError:
                    raise ConnectorError("Lever API request failed") from None

                raise_for_source_status(self.source, response.status_code)
                try:
                    payload = response.json()
                    if not isinstance(payload, list):
                        raise ValueError("Expected a list of job postings")
                    listings = [
                        _LeverListing.model_validate(item)
                        for item in payload
                    ]
                except (ValueError, ValidationError) as exc:
                    raise ConnectorError("Lever API returned an invalid response") from exc

                for listing in listings:
                    location = (
                        listing.categories.location
                        or (
                            listing.categories.allLocations[0]
                            if listing.categories.allLocations
                            else None
                        )
                    )
                    searchable = " ".join(
                        (
                            listing.text,
                            listing.descriptionPlain or listing.description,
                            company_name,
                            location or "",
                        )
                    ).casefold()
                    if search_terms and not all(
                        term in searchable for term in search_terms
                    ):
                        continue
                    if requested_location and (
                        location is None or requested_location not in location.casefold()
                    ):
                        continue
                    if not listing.text.strip():
                        logger.warning(
                            "Skipping Lever listing with missing title (site=%s, id=%s)",
                            site,
                            listing.id,
                        )
                        continue
                    if not listing.hostedUrl.strip():
                        logger.warning(
                            "Skipping Lever listing with missing URL (site=%s, id=%s)",
                            site,
                            listing.id,
                        )
                        continue
                    salary = listing.salaryRange
                    jobs.append(
                        RawJob(
                            source=self.source,
                            source_job_id=f"{site}:{listing.id}",
                            title=listing.text,
                            company_name=company_name,
                            description=listing.descriptionPlain or listing.description,
                            canonical_url=listing.hostedUrl,
                            location=location,
                            work_mode=listing.workplaceType,
                            minimum_salary=salary.min if salary else None,
                            maximum_salary=salary.max if salary else None,
                            salary_currency=salary.currency if salary else None,
                            salary_period=salary.interval if salary else None,
                            posted_at=listing.createdAt,
                            fetched_at=fetched_at,
                        )
                    )
                if len(listings) < query.page_size:
                    break
                skip += len(listings)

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
