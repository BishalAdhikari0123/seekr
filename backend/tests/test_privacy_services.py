from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4

import pytest
from anthropic import APIError
from cryptography.fernet import Fernet
from docx import Document
from httpx import Request

from app.core import security
from app.core.storage import EncryptedCVStorage
from app.services.cv_parser import (
    CVParsingConfigurationError,
    CVParsingProviderError,
    CVParsingService,
    extract_cv_text,
)


def test_security_encrypts_pii_and_uses_stable_email_lookup(
    monkeypatch,
) -> None:
    monkeypatch.setenv("PII_ENCRYPTION_KEY", Fernet.generate_key().decode("ascii"))
    monkeypatch.setenv("EMAIL_LOOKUP_SECRET", "test-email-lookup-secret-with-32-chars")
    security._fernet.cache_clear()

    encrypted = security.encrypt_text("private@example.test")

    assert encrypted != b"private@example.test"
    assert security.decrypt_text(encrypted) == "private@example.test"
    assert security.hash_email("Private@Example.test") == security.hash_email(
        " private@example.test "
    )


def test_encrypted_cv_storage_round_trips_and_validates_keys(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("PII_ENCRYPTION_KEY", Fernet.generate_key().decode("ascii"))
    security._fernet.cache_clear()
    storage = EncryptedCVStorage(tmp_path)
    key = uuid4().hex

    storage.save(key, b"private CV bytes")

    assert (tmp_path / key).read_bytes() != b"private CV bytes"
    assert storage.read(key) == b"private CV bytes"
    storage.delete(key)
    assert not (tmp_path / key).exists()


def test_docx_text_extraction_and_explicit_anthropic_parse_consent(
    monkeypatch,
) -> None:
    document = Document()
    document.add_paragraph("Python engineer with machine learning experience")
    content = BytesIO()
    document.save(content)
    extracted = extract_cv_text(
        content.getvalue(),
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )

    class FakeMessages:
        def create(self, **kwargs):
            self.kwargs = kwargs
            return SimpleNamespace(
                content=[
                    SimpleNamespace(
                        type="tool_use",
                        name="extract_cv_profile",
                        input={
                            "skills": ["Python"],
                            "experience": [],
                            "education": [],
                            "seniority": "mid",
                        },
                    )
                ]
            )

    messages = FakeMessages()
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setenv("ANTHROPIC_MODEL", "test-model")
    parsed = CVParsingService(
        client=SimpleNamespace(messages=messages)
    ).parse(extracted)

    assert "Python engineer" in extracted
    assert parsed.skills == ["Python"]
    assert messages.kwargs["tool_choice"] == {
        "type": "tool",
        "name": "extract_cv_profile",
    }
    assert "Do not infer a person's age" in messages.kwargs["system"]


def test_cv_parser_requires_provider_configuration(monkeypatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_MODEL", raising=False)

    with pytest.raises(CVParsingConfigurationError):
        CVParsingService(client=SimpleNamespace()).parse("CV text")


def test_cv_parser_wraps_provider_api_errors(monkeypatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setenv("ANTHROPIC_MODEL", "test-model")

    class FailedMessages:
        def create(self, **kwargs):
            raise APIError(
                "provider unavailable",
                request=Request("POST", "https://api.anthropic.com/v1/messages"),
                body=None,
            )

    with pytest.raises(CVParsingProviderError):
        CVParsingService(
            client=SimpleNamespace(messages=FailedMessages())
        ).parse("CV text")
