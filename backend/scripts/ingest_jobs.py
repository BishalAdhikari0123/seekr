from __future__ import annotations

import argparse
import asyncio
import logging

from sqlalchemy.exc import SQLAlchemyError

from app.connectors import ConnectorError
from app.pipeline.cleaning import JobCleaningError
from app.services.job_ingestion import (
    EmbeddingDependencyError,
    ingest_search,
)

_MAX_PAGES = 10


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Fetch public job listings and save them for Seekr matching."
    )
    parser.add_argument(
        "--query",
        required=True,
        help="Target role or skills, e.g. 'data scientist' or 'Python engineer'.",
    )
    parser.add_argument(
        "--location",
        help="Optional source location filter, e.g. 'London' or 'United Kingdom'.",
    )
    parser.add_argument(
        "--sources",
        nargs="+",
        choices=("adzuna", "greenhouse", "lever", "ashby"),
        help="Sources to query; defaults to all sources configured in .env.",
    )
    parser.add_argument(
        "--pages",
        type=int,
        default=2,
        choices=range(1, _MAX_PAGES + 1),
        metavar=f"1-{_MAX_PAGES}",
        help=f"Pages per source (default: 2, maximum: {_MAX_PAGES}).",
    )
    return parser.parse_args()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    args = _parse_args()
    try:
        fetched, saved, skipped = asyncio.run(
            ingest_search(
                args.query,
                location=args.location,
                pages=args.pages,
                sources=args.sources,
            )
        )
    except (
        ConnectorError,
        EmbeddingDependencyError,
        JobCleaningError,
        SQLAlchemyError,
        ValueError,
    ) as exc:
        raise SystemExit(f"Job ingestion failed: {exc}") from exc
    logger = logging.getLogger("seekr.ingest")
    logger.info(
        "Fetched %s postings and saved %s unique jobs.",
        fetched,
        saved,
    )
    if skipped:
        logger.info("Skipped %s invalid listings; see warnings above.", skipped)


if __name__ == "__main__":
    main()
