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
    ("parser_error", "expected_status", "expected_detail"),
    [
        (
            CVParsingConfigurationError("missing configuration"),
            503,
            "CV parsing service is not configured",
        ),
        (
            CVParsingProviderError("provider request failed", status_code=402),
            502,
            "OpenRouter reports insufficient credits",
        ),
        (
            CVParsingProviderError("provider request failed", status_code=404),
            502,
            "Check OPENROUTER_MODEL",
        ),
        (
            CVParsingProviderError("provider request failed", status_code=401),
            502,
            "Check the API key and model access",
        ),
        (
            CVParsingProviderError("provider request failed", status_code=400),
            502,
            "Check the request schema and supported parameters",
        ),
        (
            CVParsingProviderError("provider request failed", status_code=502),
            502,
            "upstream provider failed to generate a response",
        ),
        (
            CVParsingProviderError("provider request failed"),
            502,
            "OpenRouter request failed",
        ),
    ],
)
def test_parse_cv_maps_provider_failures(
    monkeypatch,
    parser_error: Exception,
    expected_status: int,
    expected_detail: str,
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
    assert expected_detail in raised.value.detail


def test_parse_cv_includes_openrouter_request_diagnostic(monkeypatch) -> None:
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
    monkeypatch.setattr(
        cv._parser,
        "parse",
        lambda text: (_ for _ in ()).throw(
            CVParsingProviderError(
                "request failed",
                status_code=400,
                provider_message="tools[0].function.parameters is invalid",
            )
        ),
    )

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

    assert raised.value.status_code == 502
    assert "tools[0].function.parameters is invalid" in raised.value.detail
