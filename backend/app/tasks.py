from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import TypeAlias

from app.celery_app import celery_app
from app.services.job_ingestion import ingest_search

logger = logging.getLogger("seekr.tasks")
SearchConfig: TypeAlias = tuple[str, str | None]


def configured_searches() -> list[SearchConfig]:
    """Parse and validate the explicit daily search list from the environment."""
    raw_searches = os.getenv("JOB_INGEST_SEARCHES", "").strip()
    if not raw_searches:
        raise ValueError(
            "Set JOB_INGEST_SEARCHES to a JSON array of query/location objects "
            "before starting scheduled ingestion."
        )
    try:
        parsed_searches = json.loads(raw_searches)
    except json.JSONDecodeError as exc:
        raise ValueError("JOB_INGEST_SEARCHES must contain valid JSON") from exc
    if not isinstance(parsed_searches, list) or not parsed_searches:
        raise ValueError("JOB_INGEST_SEARCHES must be a non-empty JSON array")

    searches: list[SearchConfig] = []
    for index, item in enumerate(parsed_searches):
        if not isinstance(item, dict):
            raise ValueError(f"JOB_INGEST_SEARCHES item {index} must be an object")
        query = item.get("query")
        location = item.get("location")
        if not isinstance(query, str) or not query.strip():
            raise ValueError(
                f"JOB_INGEST_SEARCHES item {index} needs a non-empty query"
            )
        if location is not None and not isinstance(location, str):
            raise ValueError(
                f"JOB_INGEST_SEARCHES item {index} location must be a string"
            )
        searches.append((query.strip(), location.strip() if location else None))
    return searches


def _configured_sources() -> tuple[str, ...]:
    raw_sources = os.getenv("JOB_INGEST_SOURCES", "greenhouse").strip()
    sources = tuple(
        source.strip().lower() for source in raw_sources.split(",") if source.strip()
    )
    return sources or ("greenhouse",)


def _configured_pages() -> int:
    raw_pages = os.getenv("JOB_INGEST_PAGES", "2").strip()
    try:
        pages = int(raw_pages)
    except ValueError as exc:
        raise ValueError("JOB_INGEST_PAGES must be an integer between 1 and 10") from exc
    if not 1 <= pages <= 10:
        raise ValueError("JOB_INGEST_PAGES must be an integer between 1 and 10")
    return pages


@celery_app.task(name="app.tasks.ingest_configured_jobs")
def ingest_configured_jobs() -> dict[str, int]:
    """Run each configured public job search once on the daily schedule."""
    searches = configured_searches()
    sources = _configured_sources()
    pages = _configured_pages()
    totals = {"fetched": 0, "saved": 0, "skipped": 0}
    for query, location in searches:
        fetched, saved, skipped = asyncio.run(
            ingest_search(
                query,
                location=location,
                pages=pages,
                sources=sources,
            )
        )
        totals["fetched"] += fetched
        totals["saved"] += saved
        totals["skipped"] += skipped
    logger.info(
        "Scheduled job ingestion completed: fetched=%s saved=%s skipped=%s",
        totals["fetched"],
        totals["saved"],
        totals["skipped"],
    )
    return totals

