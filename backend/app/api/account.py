from __future__ import annotations

import logging
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.api.dependencies import get_current_user
from app.api.schemas import ParsedCV
from app.core.security import decrypt_text
from app.core.storage import EncryptedCVStorage
from app.db.session import get_db
from app.models.entities import Application, CVDocument, User

router = APIRouter(prefix="/account", tags=["account"])
logger = logging.getLogger(__name__)
_storage = EncryptedCVStorage()


def _isoformat(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


@router.get("/export")
def export_account_data(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> dict[str, object]:
    account = session.scalar(
        select(User)
        .options(
            selectinload(User.preferences),
            selectinload(User.skills),
            selectinload(User.cv_documents),
            selectinload(User.applications).selectinload(Application.job),
            selectinload(User.applications).selectinload(Application.status_events),
            selectinload(User.feedback_events),
        )
        .where(User.id == user.id)
    )
    if account is None:
        raise HTTPException(status_code=404, detail="User account not found")

    preferences = account.preferences
    cvs: list[dict[str, object]] = []
    for document in account.cv_documents:
        parsed = None
        if document.parsed_data_encrypted is not None:
            try:
                parsed = ParsedCV.model_validate_json(
                    decrypt_text(document.parsed_data_encrypted)
                ).model_dump(mode="json")
            except ValidationError:
                raise RuntimeError("Stored CV data failed validation") from None
        cvs.append(
            {
                "id": str(document.id),
                "filename": decrypt_text(document.original_filename_encrypted),
                "media_type": document.media_type,
                "uploaded_at": _isoformat(document.uploaded_at),
                "ai_processing_consented_at": _isoformat(
                    document.ai_processing_consented_at
                ),
                "ai_processing_consent_version": document.ai_processing_consent_version,
                "parsed": parsed,
                "download_endpoint": f"/cv/{document.id}/download",
            }
        )

    applications = [
        {
            "id": str(application.id),
            "job_id": str(application.job_id),
            "title": application.job.title,
            "company_name": application.job.company_name,
            "status": application.status.value,
            "notes": (
                decrypt_text(application.notes_encrypted)
                if application.notes_encrypted is not None
                else None
            ),
            "applied_at": _isoformat(application.applied_at),
            "follow_up_at": _isoformat(application.follow_up_at),
            "status_history": [
                {
                    "from_status": (
                        event.from_status.value if event.from_status is not None else None
                    ),
                    "to_status": event.to_status.value,
                    "created_at": _isoformat(event.created_at),
                }
                for event in application.status_events
            ],
            "created_at": _isoformat(application.created_at),
            "updated_at": _isoformat(application.updated_at),
        }
        for application in account.applications
    ]
    feedback = [
        {
            "id": str(event.id),
            "job_id": str(event.job_id),
            "action": event.action.value,
            "created_at": _isoformat(event.created_at),
        }
        for event in account.feedback_events
    ]
    return {
        "account": {
            "id": str(account.id),
            "email": decrypt_text(account.email_encrypted),
            "consented_at": _isoformat(account.consented_at),
            "consent_version": account.consent_version,
            "created_at": _isoformat(account.created_at),
        },
        "profile": (
            {
                "skills": sorted(skill.canonical_name for skill in account.skills),
                "seniority": preferences.seniority,
                "target_titles": preferences.target_titles,
                "preferred_locations": preferences.preferred_locations,
                "work_modes": preferences.work_modes,
                "minimum_salary": (
                    str(preferences.minimum_salary)
                    if preferences.minimum_salary is not None
                    else None
                ),
                "maximum_salary": (
                    str(preferences.maximum_salary)
                    if preferences.maximum_salary is not None
                    else None
                ),
                "salary_currency": preferences.salary_currency,
                "salary_period": preferences.salary_period,
                "blacklisted_companies": preferences.blacklisted_companies,
            }
            if preferences
            else {"skills": sorted(skill.canonical_name for skill in account.skills)}
        ),
        "cv_documents": cvs,
        "applications": applications,
        "feedback_events": feedback,
    }


@router.delete("", status_code=204)
def delete_account(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> Response:
    documents = session.scalars(
        select(CVDocument).where(CVDocument.user_id == user.id)
    ).all()
    try:
        for document in documents:
            _storage.delete(document.encrypted_object_key)
    except OSError:
        logger.exception("Could not remove encrypted CV data during account deletion")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Account deletion could not remove all CV files; retry the request",
        ) from None

    session.delete(user)
    session.commit()
    return Response(status_code=204)
