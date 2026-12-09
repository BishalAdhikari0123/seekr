from __future__ import annotations

import json
from collections.abc import Coroutine
from typing import Any

import pytest

from app import tasks
from app.celery_app import celery_app


def test_configured_searches_parses_trimmed_query_and_location(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "JOB_INGEST_SEARCHES",
        json.dumps(
            [
                {"query": " data engineer ", "location": " London "},
                {"query": "data analyst"},
            ]
        ),
    )

    assert tasks.configured_searches() == [
        ("data engineer", "London"),
        ("data analyst", None),
    ]


def test_configured_sources_accepts_all_public_providers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "JOB_INGEST_SOURCES",
        "greenhouse, adzuna, lever, ashby",
    )

    assert tasks._configured_sources() == ("greenhouse", "adzuna", "lever", "ashby")


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ("", "JOB_INGEST_SEARCHES"),
        ("not-json", "valid JSON"),
        ("{}", "non-empty JSON array"),
        ('[{"query":"  "}]', "non-empty query"),
    ],
)
def test_configured_searches_rejects_invalid_configuration(
    monkeypatch: pytest.MonkeyPatch,
    raw: str,
    message: str,
) -> None:
    monkeypatch.setenv("JOB_INGEST_SEARCHES", raw)

    with pytest.raises(ValueError, match=message):
        tasks.configured_searches()


def test_scheduled_task_runs_each_configured_search(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "JOB_INGEST_SEARCHES",
        '[{"query":"data engineer","location":"London"},{"query":"data analyst"}]',
    )
    monkeypatch.delenv("JOB_INGEST_SOURCES", raising=False)
    monkeypatch.setenv("JOB_INGEST_PAGES", "3")
    calls: list[tuple[str, str | None, int, tuple[str, ...]]] = []

    async def fake_ingest_search(
        query: str,
        *,
        location: str | None,
        pages: int,
        sources: tuple[str, ...],
    ) -> tuple[int, int, int]:
        calls.append((query, location, pages, sources))
        return (4, 3, 1)

    def run_coroutine(
        coroutine: Coroutine[Any, Any, tuple[int, int, int]],
    ) -> tuple[int, int, int]:
        try:
            coroutine.send(None)
        except StopIteration as result:
            return result.value
        raise AssertionError("fake ingestion should not suspend")

    monkeypatch.setattr(tasks, "ingest_search", fake_ingest_search)
    monkeypatch.setattr(tasks.asyncio, "run", run_coroutine)

    result = tasks.ingest_configured_jobs.run()

    assert calls == [
        ("data engineer", "London", 3, ("greenhouse",)),
        ("data analyst", None, 3, ("greenhouse",)),
    ]
    assert result == {"fetched": 8, "saved": 6, "skipped": 2}


def test_celery_app_has_daily_utc_schedule() -> None:
    scheduled_task = celery_app.conf.beat_schedule["ingest-configured-jobs-daily"]

    assert scheduled_task["task"] == "app.tasks.ingest_configured_jobs"
    assert scheduled_task["schedule"].hour == {8}
    assert scheduled_task["schedule"].minute == {0}
