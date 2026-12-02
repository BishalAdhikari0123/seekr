from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.api.dependencies import get_current_user
from app.api.schemas import (
    ApplicationCreate,
    ApplicationResponse,
    ApplicationStatusEventResponse,
    ApplicationUpdate,
)
from app.core.security import decrypt_text, encrypt_text
from app.db.session import get_db
from app.models.entities import Application, ApplicationStatusEvent, Job, User

router = APIRouter(prefix="/applications", tags=["applications"])


def _serialize_application(application: Application) -> ApplicationResponse:
    return ApplicationResponse(
        id=application.id,
        job_id=application.job_id,
        title=application.job.title,
        company_name=application.job.company_name,
        canonical_url=application.job.canonical_url,
        status=application.status,
        notes=(
            decrypt_text(application.notes_encrypted)
            if application.notes_encrypted is not None
            else None
        ),
        applied_at=application.applied_at,
        follow_up_at=application.follow_up_at,
        status_history=[
            ApplicationStatusEventResponse(
                from_status=event.from_status,
                to_status=event.to_status,
                created_at=event.created_at,
            )
            for event in application.status_events
        ],
        created_at=application.created_at,
        updated_at=application.updated_at,
    )


def _owned_application(
    session: Session,
    user_id: UUID,
    application_id: UUID,
) -> Application:
    application = session.scalar(
        select(Application)
        .options(
            selectinload(Application.job),
            selectinload(Application.status_events),
        )
        .where(
            Application.id == application_id,
            Application.user_id == user_id,
        )
    )
    if application is None:
        raise HTTPException(status_code=404, detail="Application not found")
    return application


@router.get("", response_model=list[ApplicationResponse])
def list_applications(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> list[ApplicationResponse]:
    applications = session.scalars(
        select(Application)
        .options(
            selectinload(Application.job),
            selectinload(Application.status_events),
        )
        .where(Application.user_id == user.id)
        .order_by(Application.updated_at.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return [_serialize_application(item) for item in applications]


@router.post("", response_model=ApplicationResponse, status_code=201)
def create_application(
    payload: ApplicationCreate,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> ApplicationResponse:
    job = session.get(Job, payload.job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    application = Application(
        user_id=user.id,
        job_id=job.id,
        status=payload.status,
        notes_encrypted=(
            encrypt_text(payload.notes) if payload.notes is not None else None
        ),
        applied_at=payload.applied_at,
        follow_up_at=payload.follow_up_at,
    )
    if application.status.value == "applied" and application.applied_at is None:
        application.applied_at = datetime.now(timezone.utc)
    session.add(application)
    try:
        session.flush()
        session.add(
            ApplicationStatusEvent(
                application_id=application.id,
                from_status=None,
                to_status=application.status,
            )
        )
        session.commit()
        session.refresh(application)
    except IntegrityError:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This job is already tracked",
        ) from None
    application = _owned_application(session, user.id, application.id)
    return _serialize_application(application)


@router.patch("/{application_id}", response_model=ApplicationResponse)
def update_application(
    application_id: UUID,
    payload: ApplicationUpdate,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> ApplicationResponse:
    application = _owned_application(session, user.id, application_id)
    previous_status = application.status
    if payload.status is not None:
        application.status = payload.status
        if application.status != previous_status:
            session.add(
                ApplicationStatusEvent(
                    application_id=application.id,
                    from_status=previous_status,
                    to_status=application.status,
                )
            )
    if "notes" in payload.model_fields_set:
        application.notes_encrypted = (
            encrypt_text(payload.notes) if payload.notes is not None else None
        )
    if "applied_at" in payload.model_fields_set:
        application.applied_at = payload.applied_at
    if "follow_up_at" in payload.model_fields_set:
        application.follow_up_at = payload.follow_up_at
    if application.status.value == "applied" and application.applied_at is None:
        application.applied_at = datetime.now(timezone.utc)
    session.commit()
    session.refresh(application)
    application = _owned_application(session, user.id, application.id)
    return _serialize_application(application)


@router.delete("/{application_id}", status_code=204)
def delete_application(
    application_id: UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> Response:
    application = _owned_application(session, user.id, application_id)
    session.delete(application)
    session.commit()
    return Response(status_code=204)
