from __future__ import annotations

import json
import os
from datetime import datetime
from decimal import Decimal
from typing import Mapping, Protocol

from pydantic import BaseModel, ConfigDict, Field


class JobSearchQuery(BaseModel):
    """Shared search and pagination criteria for source connectors."""

    model_config = ConfigDict(frozen=True)

    search_terms: str | None = None
    location: str | None = None
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=50, ge=1, le=50)


class RawJob(BaseModel):
    """Normalized listing data returned by a job-source connector."""

    model_config = ConfigDict(frozen=True)

    source: str
    source_job_id: str
    title: str
    company_name: str
    description: str
    canonical_url: str
    location: str | None = None
    work_mode: str | None = None
    seniority: str | None = None
    minimum_salary: Decimal | None = None
    maximum_salary: Decimal | None = None
    salary_currency: str | None = None
    salary_period: str | None = None
    posted_at: datetime | None = None
    fetched_at: datetime


class ConnectorError(RuntimeError):
    """Raised when a source request fails or returns an unsuccessful status."""


class JobConnector(Protocol):
    """Common async interface implemented by supported job sources."""

    async def fetch_jobs(self, query: JobSearchQuery) -> list[RawJob]:
        """Fetch listings matching query from this source."""

    async def aclose(self) -> None:
        """Close any source-specific HTTP resources."""


def raise_for_source_status(source: str, status_code: int) -> None:
    if status_code == 429:
        raise ConnectorError(f"{source} API rate-limited the request (HTTP 429)")
    if status_code < 200 or status_code >= 300:
        raise ConnectorError(f"{source} API returned HTTP {status_code}")


def load_board_mapping(variable: str, source: str) -> dict[str, str]:
    value = os.getenv(variable)
    if not value:
        raise ValueError(f"{variable} must configure public board slugs and company names")
    try:
        boards = json.loads(value)
    except json.JSONDecodeError:
        raise ValueError(f"{variable} must be a JSON object") from None
    if not isinstance(boards, dict) or not all(
        isinstance(slug, str) and isinstance(company, str)
        for slug, company in boards.items()
    ):
        raise ValueError(f"{variable} must map board-slug strings to company names")
    return validate_board_mapping(boards, source)


def validate_board_mapping(boards: Mapping[str, str], source: str) -> dict[str, str]:
    if not boards:
        raise ValueError(f"At least one {source} board slug and company name is required")
    normalized: dict[str, str] = {}
    for slug, company in boards.items():
        clean_slug = slug.strip()
        clean_company = company.strip()
        if not clean_slug or not clean_company:
            raise ValueError(f"{source} board slugs and company names must be non-empty")
        if len(clean_slug) > 150 or len(clean_company) > 255:
            raise ValueError(f"{source} board slugs or company names exceed supported limits")
        if clean_slug in normalized:
            raise ValueError(f"{source} board slugs must be unique")
        normalized[clean_slug] = clean_company
    return normalized
