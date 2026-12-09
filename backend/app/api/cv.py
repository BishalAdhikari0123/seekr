from __future__ import annotations

import logging
import uuid
import zipfile
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from fastapi.responses import StreamingResponse
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user
from app.api.profile import replace_user_skills
from app.api.schemas import (
    CVDocumentResponse,
    CVParseRequest,
    CVTextResponse,
    CVUploadResponse,
    ParsedCV,
    UKCVDraftExportRequest,
)
from app.core.security import decrypt_text, encrypt_text
from app.core.storage import EncryptedCVStorage
from app.db.session import get_db
from app.services.llm_client import openrouter_failure_detail
from app.models.entities import CVDocument, User, UserPreferences
from app.services.cv_parser import (
    CVParsingConfigurationError,
    CVParsingError,
    CVParsingProviderError,
    CVParsingService,
    extract_cv_text,
)
from app.services.uk_cv import build_uk_cv_docx

router = APIRouter(prefix="/cv", tags=["cv"])
logger = logging.getLogger(__name__)
_MAX_UPLOAD_BYTES = 5 * 1024 * 1024
_PDF_MEDIA_TYPE = "application/pdf"
_DOCX_MEDIA_TYPE = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
)
_MEDIA_TYPES = {".pdf": _PDF_MEDIA_TYPE, ".docx": _DOCX_MEDIA_TYPE}
_storage = EncryptedCVStorage()
_parser = CVParsingService()


def _validate_document(content: bytes, suffix: str) -> str:
    if suffix not in _MEDIA_TYPES:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Only PDF and DOCX CVs are supported",
        )
    media_type = _MEDIA_TYPES[suffix]
    if suffix == ".pdf" and not content.startswith(b"%PDF-"):
        raise HTTPException(status_code=422, detail="Uploaded file is not a valid PDF")
    if suffix == ".docx":
        if not content.startswith(b"PK\x03\x04"):
            raise HTTPException(status_code=422, detail="Uploaded file is not a valid DOCX")
        try:
            with zipfile.ZipFile(BytesIO(content)) as archive:
                members = archive.infolist()
                if (
                    len(members) > 1000
                    or sum(member.file_size for member in members) > 25_000_000
                    or "word/document.xml" not in archive.namelist()
                ):
                    raise HTTPException(
                        status_code=422,
                        detail="Uploaded DOCX is invalid or exceeds supported limits",
                    )
        except zipfile.BadZipFile:
            raise HTTPException(status_code=422, detail="Uploaded file is not a valid DOCX") from None
    return media_type


def _owned_document(
    session: Session,
    user_id: uuid.UUID,
    document_id: uuid.UUID,
) -> CVDocument:
    document = session.scalar(
        select(CVDocument).where(
            CVDocument.id == document_id,
            CVDocument.user_id == user_id,
        )
    )
    if document is None:
        raise HTTPException(status_code=404, detail="CV not found")
    return document


def _provider_error_detail(
    status_code: int | None,
    provider_message: str | None = None,
) -> str:
    return openrouter_failure_detail(status_code, provider_message)


@router.post("", response_model=CVUploadResponse, status_code=201)
def upload_cv(
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> CVUploadResponse:
    filename = file.filename or ""
    suffix = Path(filename).suffix.casefold()
    content = file.file.read(_MAX_UPLOAD_BYTES + 1)
    if len(content) > _MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="CV file exceeds the 5 MB limit")
    media_type = _validate_document(content, suffix)

    document_id = uuid.uuid4()
    object_key = document_id.hex
    _storage.save(object_key, content)
    document = CVDocument(
        id=document_id,
        user_id=user.id,
        original_filename_encrypted=encrypt_text(filename),
        media_type=media_type,
        encrypted_object_key=object_key,
    )
    session.add(document)
    try:
        session.commit()
        session.refresh(document)
    except SQLAlchemyError:
        session.rollback()
        try:
            _storage.delete(object_key)
        except OSError:
            logger.exception("Could not clean up encrypted CV after database failure")
        raise
    return CVUploadResponse(
        id=document.id,
        media_type=document.media_type,
        uploaded_at=document.uploaded_at,
    )


@router.get("", response_model=list[CVDocumentResponse])
def list_cvs(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> list[CVDocumentResponse]:
    documents = session.scalars(
        select(CVDocument)
        .where(CVDocument.user_id == user.id)
        .order_by(CVDocument.uploaded_at.desc())
    ).all()
    results: list[CVDocumentResponse] = []
    for document in documents:
        parsed = None
        if document.parsed_data_encrypted is not None:
            try:
                parsed = ParsedCV.model_validate_json(
                    decrypt_text(document.parsed_data_encrypted)
                )
            except ValidationError:
                raise RuntimeError("Stored CV data failed validation") from None
        results.append(
            CVDocumentResponse(
                id=document.id,
                media_type=document.media_type,
                uploaded_at=document.uploaded_at,
                parsed=parsed,
            )
        )
    return results


@router.get("/{document_id}/download")
def download_cv(
    document_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> StreamingResponse:
    document = _owned_document(session, user.id, document_id)
    try:
        content = _storage.read(document.encrypted_object_key)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Encrypted CV file not found") from None
    filename = decrypt_text(document.original_filename_encrypted)
    safe_filename = "".join(
        character if character.isalnum() or character in "._-" else "_"
        for character in filename
    ) or "resume"
    return StreamingResponse(
        BytesIO(content),
        media_type=document.media_type,
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(safe_filename)}"
        },
    )


@router.get("/{document_id}/text", response_model=CVTextResponse)
def read_cv_text(
    document_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> CVTextResponse:
    """Extract readable PDF/DOCX text for the owning user without AI processing."""
    document = _owned_document(session, user.id, document_id)
    try:
        content = _storage.read(document.encrypted_object_key)
        text = extract_cv_text(content, document.media_type)
    except CVParsingError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Encrypted CV file not found") from None
    return CVTextResponse(text=text)


@router.post("/draft/export")
def export_uk_cv_draft(
    payload: UKCVDraftExportRequest,
    _user: User = Depends(get_current_user),
) -> Response:
    content = build_uk_cv_docx(payload)
    return Response(
        content=content,
        media_type=(
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        ),
        headers={"Content-Disposition": 'attachment; filename="Seekr-UK-CV.docx"'},
    )


@router.post("/{document_id}/parse", response_model=ParsedCV)
def parse_cv(
    document_id: uuid.UUID,
    payload: CVParseRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> ParsedCV:
    document = _owned_document(session, user.id, document_id)
    document.ai_processing_consented_at = datetime.now(timezone.utc)
    document.ai_processing_consent_version = payload.consent_version
    session.commit()

    try:
        content = _storage.read(document.encrypted_object_key)
        text = extract_cv_text(content, document.media_type)
    except CVParsingError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Encrypted CV file not found") from None

    try:
        parsed = _parser.parse(text)
    except CVParsingConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="CV parsing service is not configured",
        ) from exc
    except CVParsingProviderError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=_provider_error_detail(
                exc.status_code,
                exc.provider_message,
            ),
        ) from exc
    except CVParsingError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="CV parsing service returned invalid structured data",
        ) from exc
    document.parsed_data_encrypted = encrypt_text(parsed.model_dump_json())
    preferences = session.get(UserPreferences, user.id)
    if parsed.seniority and (preferences is None or not preferences.seniority):
        if preferences is None:
            preferences = UserPreferences(user_id=user.id)
            session.add(preferences)
        preferences.seniority = parsed.seniority
    if parsed.skills:
        existing_skill_names = [
            skill.canonical_name for skill in getattr(user, "skills", [])
        ]
        replace_user_skills(
            session,
            user,
            existing_skill_names + parsed.skills,
        )
    session.commit()
    return parsed


@router.delete("/{document_id}", status_code=204)
def delete_cv(
    document_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> Response:
    document = _owned_document(session, user.id, document_id)
    _storage.delete(document.encrypted_object_key)
    session.delete(document)
    session.commit()
    return Response(status_code=204)
