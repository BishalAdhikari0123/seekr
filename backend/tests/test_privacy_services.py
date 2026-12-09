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


def _text_pdf(text: str) -> bytes:
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode("ascii")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>"
        ),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        (
            b"<< /Length "
            + str(len(stream)).encode("ascii")
            + b" >>\nstream\n"
            + stream
            + b"\nendstream"
        ),
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, content in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf.extend(f"{index} 0 obj\n".encode("ascii"))
        pdf.extend(content)
        pdf.extend(b"\nendobj\n")
    xref_offset = len(pdf)
    pdf.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    pdf.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        pdf.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    pdf.extend(
        (
            f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n"
        ).encode("ascii")
    )
    return bytes(pdf)


def test_pdf_text_extraction_reads_real_pdf_content() -> None:
    extracted = extract_cv_text(_text_pdf("Readable CV content"), "application/pdf")

    assert extracted == "Readable CV content"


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
