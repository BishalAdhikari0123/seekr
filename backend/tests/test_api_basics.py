import asyncio
from types import SimpleNamespace
from uuid import uuid4

import httpx

from app.api import auth
from app.api.schemas import TokenRequest
from app.core.security import hash_email
from app.db.session import get_db
from app.main import app


def test_health_endpoint_openapi_and_auth_protection(monkeypatch) -> None:
    monkeypatch.setenv("JWT_SECRET", "test-signing-secret-with-at-least-32-chars")
    monkeypatch.setenv("EMAIL_LOOKUP_SECRET", "test-email-lookup-secret-with-at-least-32-chars")

    class FakeSession:
        def scalar(self, statement):
            return None

    app.dependency_overrides[get_db] = lambda: FakeSession()

    async def request_routes():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            response = await client.get("/health")
            home = await client.get("/")
            privacy = await client.get("/privacy.html")
            favicon = await client.get("/app_icon.png")
            openapi = await client.get("/openapi.json")
            protected = await client.get(
                "/auth/me",
                headers={"Authorization": "Bearer invalid-token"},
            )
            bad_grant = await client.post(
                "/auth/token",
                data={
                    "username": "user@example.test",
                    "password": "test-password",
                    "grant_type": "test-password",
                },
            )
            return response, home, privacy, favicon, openapi, protected, bad_grant

    try:
        response, home, privacy, favicon, openapi, protected, bad_grant = asyncio.run(
            request_routes()
        )
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert home.status_code == 200
    assert "Sign in to Seekr" in home.text
    assert privacy.status_code == 200
    assert 'href="/app_icon.png"' in home.text
    assert 'href="/app_icon.png"' in privacy.text
    assert favicon.status_code == 200
    assert favicon.headers["content-type"] == "image/png"
    assert openapi.status_code == 200
    assert "/auth/login" in openapi.json()["paths"]
    assert "/cv/{document_id}/parse" in openapi.json()["paths"]
    assert "/tailoring" in openapi.json()["paths"]
    assert "/applications" in openapi.json()["paths"]
    assert "/jobs" in openapi.json()["paths"]
    assert "/jobs/{job_id}" in openapi.json()["paths"]
    token_schema_ref = openapi.json()["paths"]["/auth/token"]["post"][
        "requestBody"
    ]["content"]["application/x-www-form-urlencoded"]["schema"]["$ref"]
    token_schema_name = token_schema_ref.rsplit("/", 1)[-1]
    assert "grant_type" not in openapi.json()["components"]["schemas"][
        token_schema_name
    ]["properties"]
    assert protected.status_code == 401
    assert bad_grant.status_code == 401
    assert bad_grant.json()["detail"] == "Incorrect email or password"


def test_json_login_uses_case_insensitive_email_lookup(monkeypatch) -> None:
    monkeypatch.setenv("EMAIL_LOOKUP_SECRET", "test-email-lookup-secret-with-at-least-32-chars")
    expected_hash = hash_email("user@example.com")
    user = SimpleNamespace(
        id=uuid4(),
        email_lookup_hash=expected_hash,
        password_hash="stored-password-hash",
        is_active=True,
    )

    class FakeSession:
        def scalar(self, statement):
            params = statement.compile().params.values()
            assert expected_hash in params
            return user

    monkeypatch.setattr(
        auth,
        "verify_password",
        lambda password, password_hash: (
            password == "correct-password"
            and password_hash == "stored-password-hash"
        ),
    )
    monkeypatch.setattr(auth, "create_access_token", lambda user_id: "signed-test-token")

    response = auth.login(
        TokenRequest(email=" User@Example.com ", password="correct-password"),
        FakeSession(),
    )

    assert response.access_token == "signed-test-token"
