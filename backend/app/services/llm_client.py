from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Mapping, Protocol

import httpx

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"


class OpenRouterConfigurationError(RuntimeError):
    """Raised when OpenRouter credentials or model configuration are missing."""


class OpenRouterRequestError(RuntimeError):
    """Raised when OpenRouter rejects a request or cannot be reached."""

    def __init__(
        self,
        status_code: int | None = None,
        provider_message: str | None = None,
    ) -> None:
        super().__init__("OpenRouter request failed")
        self.status_code = status_code
        self.provider_message = provider_message


class OpenRouterResponseError(ValueError):
    """Raised when OpenRouter returns an unusable tool-call response."""


@dataclass(frozen=True)
class OpenRouterSettings:
    api_key: str
    model: str


@dataclass(frozen=True)
class OpenRouterToolCall:
    name: str
    arguments: object


@dataclass(frozen=True)
class OpenRouterCompletion:
    tool_calls: tuple[OpenRouterToolCall, ...]


class OpenRouterToolClient(Protocol):
    def create_tool_completion(
        self,
        *,
        model: str,
        max_tokens: int,
        system: str,
        tool_name: str,
        tool_description: str,
        input_schema: Mapping[str, object],
        user_content: str,
    ) -> OpenRouterCompletion: ...


def load_openrouter_settings() -> OpenRouterSettings:
    """Read the OpenRouter API key and model from the process environment."""
    api_key = os.getenv("OPENROUTER_API_KEY", "").strip()
    model = os.getenv("OPENROUTER_MODEL", "").strip()
    if not api_key or not model:
        raise OpenRouterConfigurationError(
            "OPENROUTER_API_KEY and OPENROUTER_MODEL must be configured"
        )
    return OpenRouterSettings(api_key=api_key, model=model)


def openrouter_failure_detail(
    status_code: int | None,
    provider_message: str | None = None,
) -> str:
    """Return a bounded, user-safe explanation for an OpenRouter request failure."""
    if status_code in (401, 403):
        return "OpenRouter rejected this request. Check the API key and model access."
    if status_code == 402:
        return "OpenRouter reports insufficient credits. Check the account balance."
    if status_code == 404:
        return "OpenRouter could not find the configured model. Check OPENROUTER_MODEL."
    if status_code == 429:
        return "OpenRouter rate limit reached. Retry later or check provider limits."
    if status_code == 400:
        if provider_message:
            return f"OpenRouter rejected the request: {provider_message}"
        return (
            "OpenRouter rejected the request. Check the request schema and "
            "supported parameters."
        )
    if status_code == 502:
        return (
            "OpenRouter's upstream provider failed to generate a response. "
            "Retry later or choose another model/provider."
        )
    if status_code is None:
        return "OpenRouter request failed. Check network connectivity and provider status."
    return (
        "OpenRouter request failed. Check model availability, account access, "
        "and provider status."
    )


class OpenRouterClient:
    """Call OpenRouter's OpenAI-compatible chat completions endpoint."""

    def __init__(self, api_key: str) -> None:
        self._api_key = api_key

    def create_tool_completion(
        self,
        *,
        model: str,
        max_tokens: int,
        system: str,
        tool_name: str,
        tool_description: str,
        input_schema: Mapping[str, object],
        user_content: str,
    ) -> OpenRouterCompletion:
        payload = {
            "model": model,
            "max_tokens": max_tokens,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user_content},
            ],
            "tools": [
                {
                    "type": "function",
                    "function": {
                        "name": tool_name,
                        "description": tool_description,
                        "parameters": _inline_tool_schema(input_schema),
                    },
                }
            ],
            "tool_choice": {
                "type": "function",
                "function": {"name": tool_name},
            },
        }
        try:
            with httpx.Client(
                base_url=OPENROUTER_BASE_URL,
                headers={
                    "Authorization": f"Bearer {self._api_key}",
                    "X-OpenRouter-Title": "Seekr",
                },
                timeout=60.0,
            ) as client:
                response = client.post("/chat/completions", json=payload)
                response.raise_for_status()
                response_body = response.json()
        except httpx.HTTPStatusError as exc:
            raise OpenRouterRequestError(
                exc.response.status_code,
                _provider_error_message(exc.response, self._api_key),
            ) from exc
        except httpx.RequestError as exc:
            raise OpenRouterRequestError() from exc
        except ValueError as exc:
            raise OpenRouterResponseError(
                "OpenRouter returned invalid JSON"
            ) from exc

        if not isinstance(response_body, dict):
            raise OpenRouterResponseError(
                "OpenRouter response had an invalid shape"
            )
        choices = response_body.get("choices")
        if not isinstance(choices, list) or not choices:
            raise OpenRouterResponseError(
                "OpenRouter response did not contain a message"
            )
        message = choices[0]
        if not isinstance(message, dict) or not isinstance(
            message.get("message"), dict
        ):
            raise OpenRouterResponseError(
                "OpenRouter response did not contain a message"
            )
        raw_tool_calls = message["message"].get("tool_calls", [])
        if not isinstance(raw_tool_calls, list):
            raise OpenRouterResponseError("OpenRouter response contained invalid tool calls")

        tool_calls: list[OpenRouterToolCall] = []
        for raw_tool_call in raw_tool_calls:
            if not isinstance(raw_tool_call, dict):
                raise OpenRouterResponseError(
                    "OpenRouter response contained an invalid tool call"
                )
            try:
                function = raw_tool_call["function"]
                if not isinstance(function, dict):
                    raise TypeError("function must be an object")
                name = function["name"]
                arguments = function["arguments"]
            except (KeyError, TypeError) as exc:
                raise OpenRouterResponseError(
                    "OpenRouter response contained an invalid tool call"
                ) from exc
            if not isinstance(name, str):
                raise OpenRouterResponseError(
                    "OpenRouter response contained an invalid tool name"
                )
            if isinstance(arguments, str):
                try:
                    arguments = json.loads(arguments)
                except json.JSONDecodeError as exc:
                    raise OpenRouterResponseError(
                        "OpenRouter returned invalid tool arguments"
                    ) from exc
            if not isinstance(arguments, dict):
                raise OpenRouterResponseError(
                    "OpenRouter returned invalid tool arguments"
                )
            tool_calls.append(OpenRouterToolCall(name, arguments))

        return OpenRouterCompletion(tuple(tool_calls))


def _inline_tool_schema(schema: Mapping[str, object]) -> dict[str, object]:
    """Expand local Pydantic schema references for provider compatibility."""
    definitions = schema.get("$defs", {})
    if not isinstance(definitions, Mapping):
        definitions = {}

    def expand(value: object, resolving: frozenset[str] = frozenset()) -> object:
        if isinstance(value, Mapping):
            reference = value.get("$ref")
            if reference is not None:
                prefix = "#/$defs/"
                if not isinstance(reference, str) or not reference.startswith(prefix):
                    raise ValueError("Tool schema contains an unsupported reference")
                name = reference[len(prefix):].replace("~1", "/").replace("~0", "~")
                if name not in definitions or name in resolving:
                    raise ValueError("Tool schema contains an unresolved reference")
                expanded = expand(definitions[name], resolving | {name})
                if not isinstance(expanded, dict):
                    raise ValueError("Tool schema reference must resolve to an object")
                overrides = {
                    key: expand(item, resolving)
                    for key, item in value.items()
                    if key not in {"$ref", "title", "default"}
                }
                return {**expanded, **overrides}
            expanded: dict[str, object] = {}
            for key, item in value.items():
                if key in {"$defs", "title", "default"}:
                    continue
                if key == "properties" and isinstance(item, Mapping):
                    expanded[key] = {
                        property_name: expand(property_schema, resolving)
                        for property_name, property_schema in item.items()
                    }
                else:
                    expanded[key] = expand(item, resolving)
            return expanded
        if isinstance(value, list):
            return [expand(item, resolving) for item in value]
        return value

    expanded_schema = expand(schema)
    if not isinstance(expanded_schema, dict):
        raise ValueError("Tool schema must be an object")
    return expanded_schema


def _provider_error_message(
    response: httpx.Response,
    api_key: str,
) -> str | None:
    try:
        body = response.json()
    except ValueError:
        return None
    if not isinstance(body, dict):
        return None
    error = body.get("error")
    if not isinstance(error, dict):
        return None
    message = error.get("message")
    if not isinstance(message, str):
        return None
    message = " ".join(message.split())
    if api_key:
        message = message.replace(api_key, "[redacted]")
    return message[:300] or None


def create_openrouter_client(api_key: str) -> OpenRouterToolClient:
    """Create a client for OpenRouter's chat completions endpoint."""
    return OpenRouterClient(api_key)
