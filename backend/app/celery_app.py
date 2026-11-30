from __future__ import annotations

import os

from celery import Celery
from celery.schedules import crontab

from app.core.environment import load_local_environment

load_local_environment()


def _schedule_value(name: str, default: int, maximum: int) -> int:
    value = os.getenv(name, str(default)).strip()
    try:
        parsed = int(value)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer between 0 and {maximum}") from exc
    if not 0 <= parsed <= maximum:
        raise ValueError(f"{name} must be an integer between 0 and {maximum}")
    return parsed


broker_url = os.getenv("CELERY_BROKER_URL", "redis://localhost:6379/0").strip()
if not broker_url:
    raise ValueError("CELERY_BROKER_URL must be configured")

celery_app = Celery("seekr", broker=broker_url, include=["app.tasks"])
celery_app.conf.update(
    accept_content=["json"],
    beat_schedule={
        "ingest-configured-jobs-daily": {
            "task": "app.tasks.ingest_configured_jobs",
            "schedule": crontab(
                hour=_schedule_value("JOB_INGEST_HOUR_UTC", 8, 23),
                minute=_schedule_value("JOB_INGEST_MINUTE_UTC", 0, 59),
            ),
        }
    },
    enable_utc=True,
    result_serializer="json",
    task_ignore_result=True,
    task_serializer="json",
    timezone="UTC",
)

