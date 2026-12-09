from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user
from app.api.schemas import JobDetailResponse, JobListingResponse
from app.db.session import get_db
from app.models.entities import Job, User
from app.pipeline.cleaning import normalize_description

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.get("/{job_id}", response_model=JobDetailResponse)
def get_job(
    job_id: UUID,
    _user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> JobDetailResponse:
    job = session.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return JobDetailResponse(
        id=job.id,
        title=job.title,
        company_name=job.company_name,
        source=job.source,
        canonical_url=job.canonical_url,
        location=job.location,
        work_mode=job.work_mode,
        minimum_salary=job.minimum_salary,
        maximum_salary=job.maximum_salary,
        salary_currency=job.salary_currency,
        salary_period=job.salary_period,
        posted_at=job.posted_at,
        description=normalize_description(job.description),
    )


@router.get("", response_model=list[JobListingResponse])
def search_jobs(
    q: str | None = Query(default=None, min_length=1, max_length=100),
    location: str | None = Query(default=None, min_length=1, max_length=150),
    work_mode: Literal["remote", "hybrid", "on_site"] | None = None,
    minimum_salary: Decimal | None = Query(default=None, ge=0),
    salary_currency: str | None = Query(
        default=None,
        min_length=3,
        max_length=3,
        pattern=r"^[A-Za-z]{3}$",
    ),
    posted_within_days: int | None = Query(default=None, ge=1, le=365),
    sort: Literal["newest", "salary_high", "salary_low"] = "newest",
    limit: int = Query(default=30, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> list[JobListingResponse]:
    if (minimum_salary is not None or sort.startswith("salary")) and not salary_currency:
        raise HTTPException(
            status_code=422,
            detail="Select a salary currency to filter or sort by salary",
        )

    statement = select(Job)
    if q:
        search_term = f"%{q.strip()}%"
        statement = statement.where(
            or_(
                Job.title.ilike(search_term),
                Job.company_name.ilike(search_term),
            )
        )
    if location:
        statement = statement.where(Job.location.ilike(f"%{location.strip()}%"))
    if work_mode:
        statement = statement.where(Job.work_mode == work_mode)
    if salary_currency:
        statement = statement.where(Job.salary_currency == salary_currency.upper())
    if minimum_salary is not None:
        statement = statement.where(
            func.coalesce(Job.maximum_salary, Job.minimum_salary) >= minimum_salary
        )
    if posted_within_days is not None:
        cutoff = datetime.now(timezone.utc) - timedelta(days=posted_within_days)
        statement = statement.where(Job.posted_at >= cutoff)

    if sort == "salary_high":
        statement = statement.order_by(
            func.coalesce(Job.maximum_salary, Job.minimum_salary).desc().nulls_last(),
            Job.fetched_at.desc(),
        )
    elif sort == "salary_low":
        statement = statement.order_by(
            func.coalesce(Job.minimum_salary, Job.maximum_salary).asc().nulls_last(),
            Job.fetched_at.desc(),
        )
    else:
        statement = statement.order_by(
            Job.posted_at.desc().nulls_last(),
            Job.fetched_at.desc(),
        )

    jobs = session.scalars(statement.limit(limit).offset(offset)).all()
    return [
        JobListingResponse(
            id=job.id,
            title=job.title,
            company_name=job.company_name,
            source=job.source,
            canonical_url=job.canonical_url,
            location=job.location,
            work_mode=job.work_mode,
            minimum_salary=job.minimum_salary,
            maximum_salary=job.maximum_salary,
            salary_currency=job.salary_currency,
            salary_period=job.salary_period,
            posted_at=job.posted_at,
        )
        for job in jobs
    ]
