from io import BytesIO
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from docx import Document

from app.core import security
from app.core.storage import EncryptedCVStorage
from app.services.cv_parser import (
    CVParsingConfigurationError,
    CVParsingProviderError,
    CVParsingService,
    extract_cv_text,
)
from app.services.llm_client import (
    OpenRouterCompletion,
    OpenRouterRequestError,
    OpenRouterToolCall,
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


def test_docx_text_extraction_and_explicit_provider_parse_consent(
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

    class FakeClient:
        def create_tool_completion(self, **kwargs):
            self.kwargs = kwargs
            return OpenRouterCompletion(
                tool_calls=(
                    OpenRouterToolCall(
                        name="extract_cv_profile",
                        arguments={
                            "skills": ["Python"],
                            "experience": [],
                            "education": [],
                            "seniority": "mid",
                        },
                    ),
                )
            )

    client = FakeClient()
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setenv("OPENROUTER_MODEL", "test/model")
    parsed = CVParsingService(client=client).parse(extracted)

    assert "Python engineer" in extracted
    assert parsed.skills == ["Python"]
    assert client.kwargs["model"] == "test/model"
    assert client.kwargs["tool_name"] == "extract_cv_profile"
    assert "Do not infer a person's age" in client.kwargs["system"]
    assert client.kwargs["user_content"] == extracted


def test_cv_parser_requires_provider_configuration(monkeypatch) -> None:
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_MODEL", raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "legacy-key")
    monkeypatch.setenv("ANTHROPIC_MODEL", "legacy-model")

    with pytest.raises(CVParsingConfigurationError):
        CVParsingService().parse("CV text")


def test_cv_parser_wraps_provider_api_errors(monkeypatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setenv("OPENROUTER_MODEL", "test/model")

    class FailedClient:
        def create_tool_completion(self, **kwargs):
            raise OpenRouterRequestError(status_code=402)

    with pytest.raises(CVParsingProviderError) as raised:
        CVParsingService(client=FailedClient()).parse("CV text")
    assert raised.value.status_code == 402
