from __future__ import annotations

import logging
import os
import re
from datetime import datetime, timezone
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

from app.connectors.base import (
    ConnectorError,
    JobSearchQuery,
    RawJob,
    raise_for_source_status,
)

_ADZUNA_API = "https://api.adzuna.com/v1/api/jobs"
_COUNTRY_PATTERN = re.compile(r"^[a-z]{2}$")
logger = logging.getLogger(__name__)


class _AdzunaCompany(BaseModel):
    model_config = ConfigDict(extra="ignore")

    display_name: str | None = None


class _AdzunaLocation(BaseModel):
    model_config = ConfigDict(extra="ignore")

    display_name: str | None = None


class _AdzunaListing(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str | int
    title: str
    company: _AdzunaCompany | None = None
    location: _AdzunaLocation | None = None
    description: str = ""
    redirect_url: str
    created: datetime | None = None
    salary_min: float | int | str | None = None
    salary_max: float | int | str | None = None


class _AdzunaResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    results: list[_AdzunaListing]


class AdzunaConnector:
    """Fetch job listings through the official Adzuna Search API."""

    source = "adzuna"

    def __init__(
        self,
        *,
        app_id: str,
        app_key: str,
        country: str,
        timeout: float = 20.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._app_id = app_id.strip()
        self._app_key = app_key.strip()
        self._country = country.strip().lower()
        if not self._app_id or not self._app_key:
            raise ValueError("Adzuna app_id and app_key are required")
        if not _COUNTRY_PATTERN.fullmatch(self._country):
            raise ValueError("Adzuna country must be a two-letter country code")
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        self._timeout = timeout
        self._client = client
        self._owns_client = client is None

    @classmethod
    def from_env(cls, *, timeout: float = 20.0) -> AdzunaConnector:
        """Create a connector from ADZUNA_APP_ID, ADZUNA_APP_KEY, ADZUNA_COUNTRY."""
        try:
            return cls(
                app_id=os.environ["ADZUNA_APP_ID"],
                app_key=os.environ["ADZUNA_APP_KEY"],
                country=os.environ["ADZUNA_COUNTRY"],
                timeout=timeout,
            )
        except KeyError as exc:
            raise ValueError(f"Missing required environment variable: {exc.args[0]}") from None

    async def fetch_jobs(self, query: JobSearchQuery) -> list[RawJob]:
        client = self._get_client()
        params: dict[str, Any] = {
            "app_id": self._app_id,
            "app_key": self._app_key,
            "results_per_page": query.page_size,
        }
        if query.search_terms:
            params["what"] = query.search_terms
        if query.location:
            params["where"] = query.location

        url = f"{_ADZUNA_API}/{self._country}/search/{query.page}"
        try:
            response = await client.get(
                url,
                params=params,
                headers={"Accept": "application/json"},
                timeout=self._timeout,
            )
        except httpx.RequestError:
            raise ConnectorError("Adzuna API request failed") from None

        raise_for_source_status(self.source, response.status_code)
        try:
            payload = _AdzunaResponse.model_validate(response.json())
        except (ValueError, ValidationError) as exc:
            raise ConnectorError("Adzuna API returned an invalid response") from exc

        fetched_at = datetime.now(timezone.utc)
        jobs: list[RawJob] = []
        for listing in payload.results:
            company_name = (
                listing.company.display_name
                if listing.company is not None
                else None
            )
            if not company_name or not listing.title.strip():
                logger.warning(
                    "Skipping Adzuna listing with missing title or company (id=%s)",
                    listing.id,
                )
                continue
            jobs.append(
                RawJob(
                    source=self.source,
                    source_job_id=f"{self._country}:{listing.id}",
                    title=listing.title,
                    company_name=company_name,
                    description=listing.description,
                    canonical_url=listing.redirect_url,
                    location=(
                        listing.location.display_name
                        if listing.location is not None
                        else None
                    ),
                    minimum_salary=listing.salary_min,
                    maximum_salary=listing.salary_max,
                    posted_at=listing.created,
                    fetched_at=fetched_at,
                )
            )
        return jobs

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
