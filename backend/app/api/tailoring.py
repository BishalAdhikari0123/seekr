from __future__ import annotations

from datetime import datetime, timezone
from functools import lru_cache

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user
from app.api.schemas import ParsedCV, TailoringRequest, TailoringResponse
from app.core.security import decrypt_text
from app.db.session import get_db
from app.models.entities import CVDocument, Job, User
from app.services.tailoring import (
    TailoringConfigurationError,
    TailoringError,
    TailoringService,
)

router = APIRouter(prefix="/tailoring", tags=["tailoring"])


@lru_cache(maxsize=1)
def _tailoring_service() -> TailoringService:
    return TailoringService()


@router.post("", response_model=TailoringResponse)
def tailor_for_job(
    payload: TailoringRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> TailoringResponse:
    document = session.scalar(
        select(CVDocument).where(
            CVDocument.id == payload.cv_document_id,
            CVDocument.user_id == user.id,
        )
    )
    if document is None:
        raise HTTPException(status_code=404, detail="CV not found")
    if document.parsed_data_encrypted is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Parse the selected CV before tailoring",
        )
    job = session.get(Job, payload.job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")

    try:
        parsed_cv = ParsedCV.model_validate_json(
            decrypt_text(document.parsed_data_encrypted)
        )
    except ValidationError:
        raise RuntimeError("Stored CV data failed validation") from None

    document.ai_processing_consented_at = datetime.now(timezone.utc)
    document.ai_processing_consent_version = payload.consent_version
    session.commit()

    try:
        return _tailoring_service().tailor(
            parsed_cv,
            job_title=job.title,
            company_name=job.company_name,
            job_description=job.description,
        )
    except TailoringConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Tailoring service is not configured",
        ) from exc
    except TailoringError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Tailoring service could not return validated suggestions",
        ) from exc
