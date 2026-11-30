import httpx
import pytest

from app.services import llm_client


def test_openrouter_client_sends_chat_completion_tool_request(monkeypatch) -> None:
    captured: dict[str, object] = {}

    class FakeResponse:
        def raise_for_status(self) -> None:
            pass

        def json(self) -> dict[str, object]:
            return {
                "choices": [
                    {
                        "message": {
                            "tool_calls": [
                                {
                                    "function": {
                                        "name": "extract_cv_profile",
                                        "arguments": '{"skills":["Python"]}',
                                    }
                                }
                            ]
                        }
                    }
                ]
            }

    class FakeHttpClient:
        def __init__(self, **kwargs: object) -> None:
            captured.update(kwargs)

        def __enter__(self):
            return self

        def __exit__(self, *args: object) -> None:
            pass

        def post(self, path: str, *, json: dict[str, object]) -> FakeResponse:
            captured["path"] = path
            captured["payload"] = json
            return FakeResponse()

    monkeypatch.setattr(llm_client.httpx, "Client", FakeHttpClient)

    result = llm_client.create_openrouter_client("test-key").create_tool_completion(
        model="anthropic/claude-sonnet-4.5",
        max_tokens=100,
        system="Extract only supplied facts.",
        tool_name="extract_cv_profile",
        tool_description="Extract CV facts.",
        input_schema={"type": "object"},
        user_content="Python developer",
    )

    assert captured["base_url"] == "https://openrouter.ai/api/v1"
    assert captured["headers"] == {
        "Authorization": "Bearer test-key",
        "X-OpenRouter-Title": "Seekr",
    }
    assert captured["path"] == "/chat/completions"
    payload = captured["payload"]
    assert isinstance(payload, dict)
    assert payload["model"] == "anthropic/claude-sonnet-4.5"
    assert payload["tool_choice"] == {
        "type": "function",
        "function": {"name": "extract_cv_profile"},
    }
    assert payload["tools"][0]["function"]["parameters"] == {"type": "object"}
    assert result.tool_calls[0].arguments == {"skills": ["Python"]}


def test_openrouter_client_preserves_provider_status(monkeypatch) -> None:
    class FakeResponse(httpx.Response):
        def json(self, **kwargs: object) -> dict[str, object]:
            return {
                "error": {
                    "message": "Invalid schema: test-key",
                }
            }

    class FakeHttpClient:
        def __init__(self, **kwargs: object) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args: object) -> None:
            pass

        def post(self, path: str, *, json: dict[str, object]) -> object:
            request = httpx.Request(
                "POST",
                "https://openrouter.ai/api/v1/chat/completions",
            )
            response = FakeResponse(400, request=request)
            raise httpx.HTTPStatusError(
                "bad request",
                request=request,
                response=response,
            )

    monkeypatch.setattr(llm_client.httpx, "Client", FakeHttpClient)

    with pytest.raises(llm_client.OpenRouterRequestError) as raised:
        llm_client.create_openrouter_client("test-key").create_tool_completion(
            model="anthropic/claude-sonnet-4.5",
            max_tokens=100,
            system="Extract facts.",
            tool_name="extract_cv_profile",
            tool_description="Extract facts.",
            input_schema={"type": "object"},
            user_content="CV text",
        )

    assert raised.value.status_code == 400
    assert raised.value.provider_message == "Invalid schema: [redacted]"


def test_openrouter_client_inlines_nested_schema_references(monkeypatch) -> None:
    captured: dict[str, object] = {}

    class FakeResponse:
        def raise_for_status(self) -> None:
            pass

        def json(self) -> dict[str, object]:
            return {
                "choices": [
                    {"message": {"tool_calls": []}}
                ]
            }

    class FakeHttpClient:
        def __init__(self, **kwargs: object) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args: object) -> None:
            pass

        def post(self, path: str, *, json: dict[str, object]) -> FakeResponse:
            captured["payload"] = json
            return FakeResponse()

    monkeypatch.setattr(llm_client.httpx, "Client", FakeHttpClient)

    llm_client.create_openrouter_client("test-key").create_tool_completion(
        model="test/model",
        max_tokens=100,
        system="Extract facts.",
        tool_name="extract",
        tool_description="Extract facts.",
        input_schema={
            "$defs": {
                "Experience": {
                    "title": "Experience",
                    "type": "object",
                    "properties": {"title": {"type": "string", "default": "Engineer"}},
                    "required": ["title"],
                }
            },
            "title": "CV",
            "type": "object",
            "properties": {
                "experience": {
                    "type": "array",
                    "items": {"$ref": "#/$defs/Experience"},
                }
            },
        },
        user_content="CV text",
    )

    payload = captured["payload"]
    assert isinstance(payload, dict)
    parameters = payload["tools"][0]["function"]["parameters"]
    assert parameters == {
        "type": "object",
        "properties": {
            "experience": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {"title": {"type": "string"}},
                    "required": ["title"],
                },
            }
        },
    }


def test_openrouter_settings_require_key_and_model(monkeypatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setenv("OPENROUTER_MODEL", "anthropic/claude-sonnet-4.5")

    settings = llm_client.load_openrouter_settings()

    assert settings.api_key == "test-key"
    assert settings.model == "anthropic/claude-sonnet-4.5"
