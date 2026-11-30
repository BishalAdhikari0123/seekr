from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from typing import Mapping
from urllib.parse import quote

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

from app.connectors.base import (
    ConnectorError,
    JobSearchQuery,
    RawJob,
    raise_for_source_status,
)

_GREENHOUSE_API = "https://boards-api.greenhouse.io/v1/boards"
logger = logging.getLogger(__name__)


class _GreenhouseLocation(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str | None = None


class _GreenhouseListing(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: int
    title: str
    location: _GreenhouseLocation | None = None
    absolute_url: str
    content: str = ""


class _GreenhouseResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    jobs: list[_GreenhouseListing]


class GreenhouseConnector:
    """Fetch published jobs from configured public Greenhouse job boards."""

    source = "greenhouse"

    def __init__(
        self,
        *,
        boards: Mapping[str, str],
        timeout: float = 20.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        if not boards:
            raise ValueError("At least one Greenhouse board token and company name is required")
        normalized_boards: dict[str, str] = {}
        for token, company in boards.items():
            clean_token = token.strip()
            clean_company = company.strip()
            if not clean_token or not clean_company:
                raise ValueError(
                    "Greenhouse board tokens and company names must be non-empty"
                )
            if clean_token in normalized_boards:
                raise ValueError("Greenhouse board tokens must be unique")
            normalized_boards[clean_token] = clean_company
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        self._boards = normalized_boards
        self._timeout = timeout
        self._client = client
        self._owns_client = client is None

    @classmethod
    def from_env(cls, *, timeout: float = 20.0) -> GreenhouseConnector:
        """Create a connector from GREENHOUSE_BOARDS JSON token-to-company mapping."""
        value = os.getenv("GREENHOUSE_BOARDS")
        if not value:
            raise ValueError("GREENHOUSE_BOARDS must configure public board tokens and names")
        try:
            boards = json.loads(value)
        except json.JSONDecodeError:
            raise ValueError("GREENHOUSE_BOARDS must be a JSON object") from None
        if not isinstance(boards, dict) or not all(
            isinstance(token, str) and isinstance(company, str)
            for token, company in boards.items()
        ):
            raise ValueError("GREENHOUSE_BOARDS must map board-token strings to company names")
        return cls(boards=boards, timeout=timeout)

    async def fetch_jobs(self, query: JobSearchQuery) -> list[RawJob]:
        client = self._get_client()
        jobs: list[RawJob] = []
        search_terms = (
            query.search_terms.casefold().split() if query.search_terms else []
        )
        requested_location = query.location.casefold() if query.location else None

        for board_token, company_name in self._boards.items():
            url = f"{_GREENHOUSE_API}/{quote(board_token, safe='')}/jobs"
            try:
                response = await client.get(
                    url,
                    params={"content": "true"},
                    headers={"Accept": "application/json"},
                    timeout=self._timeout,
                )
            except httpx.RequestError:
                raise ConnectorError("Greenhouse API request failed") from None

            raise_for_source_status(self.source, response.status_code)
            try:
                payload = _GreenhouseResponse.model_validate(response.json())
            except (ValueError, ValidationError) as exc:
                raise ConnectorError("Greenhouse API returned an invalid response") from exc

            fetched_at = datetime.now(timezone.utc)
            for listing in payload.jobs:
                location = listing.location.name if listing.location else None
                searchable = " ".join(
                    (listing.title, listing.content, company_name, location or "")
                ).casefold()
                if search_terms and not all(term in searchable for term in search_terms):
                    continue
                if (
                    requested_location
                    and (
                        location is None
                        or requested_location not in location.casefold()
                    )
                ):
                    continue
                if not listing.title.strip():
                    logger.warning(
                        "Skipping Greenhouse listing with missing title (board=%s, id=%s)",
                        board_token,
                        listing.id,
                    )
                    continue
                jobs.append(
                    RawJob(
                        source=self.source,
                        source_job_id=f"{board_token}:{listing.id}",
                        title=listing.title,
                        company_name=company_name,
                        description=listing.content,
                        canonical_url=listing.absolute_url,
                        location=location,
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
