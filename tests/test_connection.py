"""Run the actual SDK and Pydantic AI against an in-memory transport."""

import json
import logging
import socket

import httpx2
import pydantic_ai
import pytest
from pydantic import BaseModel, ConfigDict

from proofreadme.connection import ConnectionFailure, ask


class Choice(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    features: list[int]


ROUTES = {
    "ollama": ("http://127.0.0.1:11434/v1", "local"),
    "strata": ("http://127.0.0.1:8080/v1", "local"),
    "openai": ("https://api.openai.com/v1", "example"),
    "anthropic": ("https://api.anthropic.com", "example"),
}


def call(provider):
    return ask(
        provider, "sample", *ROUTES[provider], "instructions", "private-input", Choice
    )


def reply(provider, content):
    if provider == "anthropic":
        return {
            "id": "response",
            "type": "message",
            "role": "assistant",
            "model": "sample",
            "content": [{"type": "text", "text": content}],
            "stop_reason": "end_turn",
            "stop_sequence": None,
            "usage": {"input_tokens": 20, "output_tokens": 6},
        }
    return {
        "id": "response",
        "object": "chat.completion",
        "model": "sample",
        "created": 1,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 20, "completion_tokens": 6, "total_tokens": 26},
    }


@pytest.fixture
def transport(monkeypatch):
    requests = []

    def install(result):
        async def send(self, request):
            if pydantic_ai.BANNER_ENABLED:
                pytest.fail("SDK version check must remain disabled")
            requests.append(request)
            if isinstance(result, Exception):
                raise result
            return result

        monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", send)
        return requests

    monkeypatch.setattr(
        socket, "getaddrinfo", lambda *args: pytest.fail("unexpected DNS")
    )
    for name in (
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_AUTH_TOKEN",
        "OPENAI_PROJECT_ID",
        "OPENAI_ORG_ID",
        "OLLAMA_API_KEY",
    ):
        monkeypatch.setenv(name, "ambient")
    for sdk in ("OPENAI", "ANTHROPIC", "OLLAMA"):
        monkeypatch.setenv(sdk + "_BASE_URL", "https://ambient.invalid")
        monkeypatch.setenv(
            sdk + "_CUSTOM_HEADERS", "X-Other: ambient\nAuthorization: Bearer ambient"
        )
    monkeypatch.setenv("HTTPS_PROXY", "https://ambient.invalid")
    return install


@pytest.mark.parametrize("provider", ROUTES)
def test_only_configured_provider_receives_one_structured_request(
    provider, transport, caplog
):
    caplog.set_level(logging.DEBUG)
    requests = transport(
        httpx2.Response(200, json=reply(provider, '{"features":[2,1]}'))
    )
    assert call(provider) == Choice(features=[2, 1])
    (request,) = requests
    base, key = ROUTES[provider]
    assert request.method == "POST"
    assert "ambient" not in str(request.headers.raw)
    if provider == "anthropic":
        assert str(request.url) == base + "/v1/messages"
        assert request.headers["x-api-key"] == key
        assert "authorization" not in request.headers
    else:
        assert str(request.url) == base + "/chat/completions"
        assert request.headers["authorization"] == f"Bearer {key}"
        assert "x-api-key" not in request.headers
    payload = json.loads(request.content)
    assert payload["model"] == "sample"
    assert "features" in str(payload)
    assert "private-input" in str(payload)
    assert "private-input" not in caplog.text
    assert "ambient" not in caplog.text


@pytest.mark.parametrize("provider", ["strata", "anthropic"])
@pytest.mark.parametrize(
    ("result", "reason"),
    [
        (httpx2.ConnectError("private-error"), "connection_error"),
        (httpx2.ReadTimeout("private-error"), "timeout"),
        (
            httpx2.Response(307, headers={"location": "https://redirect.invalid"}),
            "connection_error",
        ),
        (httpx2.Response(500, text="private-error"), "connection_error"),
        (httpx2.Response(200, text="private-error"), "invalid_format"),
        (httpx2.Response(200, json={}), "invalid_format"),
        ('{"features":[1],"features":[2]}', "invalid_format"),
        ('{"features":["1"]}', "invalid_format"),
        ('{"features":[1],"extra":"private-error"}', "invalid_format"),
        ("private-error", "invalid_format"),
    ],
)
def test_no_retries_redirects_or_raw_details(
    provider, result, reason, transport, caplog
):
    caplog.set_level(logging.DEBUG)
    if isinstance(result, str):
        result = httpx2.Response(200, json=reply(provider, result))
    requests = transport(result)
    with pytest.raises(ConnectionFailure) as error:
        call(provider)
    assert str(error.value) == reason
    assert error.value.__context__ is None
    assert logging.root.manager.disable == logging.NOTSET
    assert len(requests) == 1
    assert "private-error" not in caplog.text
    assert "private-input" not in caplog.text


@pytest.mark.parametrize(
    ("result", "retryable"),
    [
        (httpx2.ConnectError("unreachable"), True),
        (httpx2.ReadTimeout("slow"), True),
        (httpx2.Response(429), True),
        (httpx2.Response(503), True),
        (httpx2.Response(401), False),
        (httpx2.Response(400), False),
        (httpx2.Response(307, headers={"location": "https://other.invalid"}), False),
        (httpx2.Response(200, text="invalid"), False),
    ],
)
def test_transport_signals_for_local_retries(result, retryable, transport):
    requests = transport(result)
    with pytest.raises(ConnectionFailure) as error:
        call("ollama")
    assert error.value.retryable is retryable
    assert len(requests) == 1


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (httpx2.ReadError("hidden"), "connection_error"),
        (httpx2.ReadTimeout("hidden"), "timeout"),
    ],
)
def test_connection_lost_after_success_headers(transport, error, reason):
    class BrokenStream(httpx2.AsyncByteStream):
        async def __aiter__(self):
            yield b'{"choices":'
            raise error

    requests = transport(httpx2.Response(200, stream=BrokenStream()))
    with pytest.raises(ConnectionFailure) as result:
        call("ollama")
    assert str(result.value) == reason
    assert result.value.retryable
    assert len(requests) == 1


@pytest.mark.parametrize("status", [401, 307])
def test_permanent_http_status_precedes_body_timeout(transport, status):
    class BrokenStream(httpx2.AsyncByteStream):
        async def __aiter__(self):
            yield b"invalid"
            raise httpx2.ReadTimeout("hidden")

    requests = transport(httpx2.Response(status, stream=BrokenStream()))
    with pytest.raises(ConnectionFailure) as result:
        call("ollama")
    assert not result.value.retryable
    assert str(result.value) == "connection_error"
    assert len(requests) == 1
