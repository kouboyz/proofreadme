"""One structured request to an explicitly selected Pydantic AI provider."""

import asyncio
import json
import logging

import httpx2
import pydantic_ai
from anthropic import AsyncAnthropic
from openai import AsyncOpenAI
from pydantic import BaseModel
from pydantic_ai import Agent, NativeOutput, PromptedOutput
from pydantic_ai.exceptions import (
    ModelRequestTimeout,
    ModelTimeoutError,
)
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.models.ollama import OllamaModel
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.anthropic import AnthropicProvider
from pydantic_ai.providers.ollama import OllamaProvider
from pydantic_ai.providers.openai import OpenAIProvider
from pydantic_ai.providers.openai_compatible import OpenAICompatibleProvider

from .models import unique_keys


class ConnectionFailure(Exception):
    """Safe status code without any part of the provider exception."""

    def __init__(self, reason, *, retryable=None):
        if reason not in {
            "connection_error",
            "timeout",
            "invalid_format",
            "budget_exhausted",
        }:
            reason, retryable = "connection_error", False
        self.retryable = (
            reason in {"connection_error", "timeout"}
            if retryable is None
            else retryable
        )
        super().__init__(reason)


def _model(provider, name, base_url, key, http, timeout):
    options = {
        "api_key": key,
        "base_url": base_url,
        "http_client": http,
        "max_retries": 0,
        "timeout": timeout,
    }
    if provider == "anthropic":
        client = AsyncAnthropic(**options, webhook_key="")
        return AnthropicModel(name, provider=AnthropicProvider(anthropic_client=client))
    client = AsyncOpenAI(
        **options, admin_api_key="", organization="", project="", webhook_secret=""
    )
    if provider == "ollama":
        return OllamaModel(name, provider=OllamaProvider(openai_client=client))
    if provider == "strata":
        route = OpenAICompatibleProvider("strata", openai_client=client)
    elif provider == "openai":
        route = OpenAIProvider(openai_client=client)
    else:
        raise ValueError("unknown provider")
    return OpenAIChatModel(name, provider=route)


async def _ask(provider, model, base_url, key, system, prompt, output, timeout):
    decode = None
    from .generation.descriptions import Reply

    if provider == "ollama" and output is Reply:
        from .generation.menu import SYSTEM, menu, selection_schema

        request = json.loads(prompt)
        if "draft" in request and request["selected"] is not None:
            prompt, decode = menu(request)
            system, output = SYSTEM, selection_schema(request)
    messages = provider == "anthropic"
    endpoint = httpx2.URL(
        base_url.rstrip("/") + ("/v1/messages" if messages else "/chat/completions")
    )

    async def restrict(request: httpx2.Request):
        # Even explicitly configured SDK clients merge *_CUSTOM_HEADERS from
        # the environment. Only attach the chosen credentials to this route.
        if request.method != "POST" or request.url != endpoint:
            raise ValueError("wrong endpoint")
        request.headers.clear()
        request.headers.update(
            {
                "host": endpoint.netloc.decode("ascii"),
                "content-type": "application/json",
                "content-length": str(len(request.content)),
                "accept": "application/json",
            }
        )
        if messages:
            request.headers.update(
                {"anthropic-version": "2023-06-01", "x-api-key": key}
            )
        else:
            request.headers["authorization"] = f"Bearer {key}"

    status = None

    async def response_status(response: httpx2.Response):
        nonlocal status
        status = response.status_code

    async with httpx2.AsyncClient(
        trust_env=False,
        follow_redirects=False,
        event_hooks={"request": [restrict], "response": [response_status]},
    ) as http:
        agent = Agent(
            _model(provider, model, base_url, key, http, timeout),
            output_type=NativeOutput(output) if decode else PromptedOutput(output),
            instructions=system,
            retries=0,
        )
        try:
            async with asyncio.timeout(timeout):
                result = await agent.run(prompt)
            # PromptedOutput validates the type but JSON decoding can discard
            # repeated keys. Keep the same strict wire format as staged replay.
            json.loads(result.response.text, object_pairs_hook=unique_keys)
            return decode(result.output) if decode else result.output
        except (
            ModelTimeoutError,
            ModelRequestTimeout,
            TimeoutError,
            httpx2.TimeoutException,
        ):
            reason, retryable = "timeout", True
        except Exception as error:  # noqa: BLE001 - never propagate SDK request or response data
            received = status is not None and 200 <= status < 300
            reason = "invalid_format" if received else "connection_error"
            retryable = False
            # The SDK wraps transport failures. Do not retry redirects, credentials,
            # malformed requests, or errors while initializing the provider.
            for _ in range(8):
                if error is None:
                    break
                if isinstance(error, httpx2.TimeoutException):
                    reason, retryable = "timeout", True
                    break
                if isinstance(error, (httpx2.NetworkError, httpx2.RemoteProtocolError)):
                    reason, retryable = "connection_error", True
                error = error.__cause__
        # A response with a known permanent status must never be retried,
        # even when reading its error body timed out.
        if status is not None and not 200 <= status < 300:
            reason, retryable = "connection_error", status in {408, 429, 502, 503, 504}
        raise ConnectionFailure(reason, retryable=retryable)


def ask(
    provider: str,
    model: str,
    base_url: str,
    key: str,
    system: str,
    prompt: str,
    output: type[BaseModel],
    *,
    timeout: int = 60,
) -> BaseModel:
    """Leave validation retries and fallback to the caller."""
    # SDK debug logs include raw prompts. Restore the CLI's previous level
    # on every path, without retaining the exception or its request object.
    if type(timeout) is not int or not 1 <= timeout <= 600:
        raise ValueError("invalid inference timeout")
    previous = logging.root.manager.disable
    banner = pydantic_ai.BANNER_ENABLED
    logging.disable()
    # In Pydantic AI 2.84 printing the banner starts a background update check.
    pydantic_ai.BANNER_ENABLED = False
    try:
        return asyncio.run(
            _ask(provider, model, base_url, key, system, prompt, output, timeout)
        )
    except ConnectionFailure as exc:
        reason, retryable = str(exc), exc.retryable
    except Exception:  # noqa: BLE001 - sanitize client initialization errors too
        reason, retryable = "connection_error", False
    finally:
        pydantic_ai.BANNER_ENABLED = banner
        logging.disable(previous)
    raise ConnectionFailure(reason, retryable=retryable)
