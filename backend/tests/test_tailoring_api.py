from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.api import tailoring
from app.api.schemas import TailoringRequest
from app.models.entities import Job
from app.services.tailoring import TailoringError


def test_tailoring_api_returns_safe_failure_reason(monkeypatch) -> None:
    user_id = uuid4()
    cv_id = uuid4()
    job_id = uuid4()
    document = SimpleNamespace(
        id=cv_id,
        user_id=user_id,
        parsed_data_encrypted="encrypted",
        ai_processing_consented_at=None,
        ai_processing_consent_version=None,
    )
    job = SimpleNamespace(
        id=job_id,
        title="Engineer",
        company_name="Example Ltd",
        description="Build APIs",
    )

    class FakeSession:
        def scalar(self, statement):
            return document

        def get(self, model, identifier):
            assert model is Job
            assert identifier == job_id
            return job

        def commit(self) -> None:
            pass

    class FailingTailoringService:
        def tailor(self, *args, **kwargs):
            raise TailoringError(
                "OpenRouter's upstream provider failed to generate a response."
            )

    monkeypatch.setattr(tailoring, "decrypt_text", lambda value: '{"skills":["Python"]}')
    monkeypatch.setattr(
        tailoring,
        "_tailoring_service",
        lambda: FailingTailoringService(),
    )
    payload = TailoringRequest(
        cv_document_id=cv_id,
        job_id=job_id,
        ai_processing_consent=True,
        consent_version="seekr-privacy-v1",
    )

    with pytest.raises(HTTPException) as exc_info:
        tailoring.tailor_for_job(
            payload,
            user=SimpleNamespace(id=user_id),
            session=FakeSession(),
        )

    assert exc_info.value.status_code == 502
    assert "upstream provider failed" in exc_info.value.detail
