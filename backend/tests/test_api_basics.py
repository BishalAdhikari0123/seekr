import asyncio

import httpx

from app.main import app


def test_health_endpoint_openapi_and_auth_protection(monkeypatch) -> None:
    monkeypatch.setenv("JWT_SECRET", "test-signing-secret-with-at-least-32-chars")

    async def request_routes():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            response = await client.get("/health")
            openapi = await client.get("/openapi.json")
            protected = await client.get(
                "/auth/me",
                headers={"Authorization": "Bearer invalid-token"},
            )
            return response, openapi, protected

    response, openapi, protected = asyncio.run(request_routes())

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert openapi.status_code == 200
    assert "/cv/{document_id}/parse" in openapi.json()["paths"]
    assert "/tailoring" in openapi.json()["paths"]
    assert "/applications" in openapi.json()["paths"]
    assert protected.status_code == 401
