from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.api import cv
from app.api.schemas import CVParseRequest
from app.services.cv_parser import (
    CVParsingConfigurationError,
    CVParsingProviderError,
)


@pytest.mark.parametrize(
    ("parser_error", "expected_status"),
    [
        (CVParsingConfigurationError("missing configuration"), 503),
        (CVParsingProviderError("provider request failed"), 502),
    ],
)
def test_parse_cv_maps_provider_failures(
    monkeypatch,
    parser_error: Exception,
    expected_status: int,
) -> None:
    document = SimpleNamespace(
        id=uuid4(),
        user_id=uuid4(),
        encrypted_object_key=uuid4().hex,
        media_type="application/pdf",
        ai_processing_consented_at=None,
        ai_processing_consent_version=None,
    )
    user = SimpleNamespace(id=document.user_id)

    class FakeSession:
        def scalar(self, statement):
            return document

        def commit(self):
            pass

    monkeypatch.setattr(cv._storage, "read", lambda object_key: b"%PDF-")
    monkeypatch.setattr(cv, "extract_cv_text", lambda content, media_type: "CV text")
    monkeypatch.setattr(cv._parser, "parse", lambda text: (_ for _ in ()).throw(parser_error))

    with pytest.raises(HTTPException) as raised:
        cv.parse_cv(
            document.id,
            CVParseRequest(
                ai_processing_consent=True,
                consent_version="seekr-privacy-v1",
            ),
            user,
            FakeSession(),
        )

    assert raised.value.status_code == expected_status
    if expected_status == 502:
        assert "provider's API access and billing" in raised.value.detail
