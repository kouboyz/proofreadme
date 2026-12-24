"""One structured request to an explicitly selected Pydantic AI provider."""

import asyncio
import json
import logging

import httpx2
import pydantic_ai
from anthropic import AsyncAnthropic
from openai import AsyncOpenAI
from pydantic import BaseModel
from pydantic_ai import Agent, PromptedOutput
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


def _model(provider, name, base_url, key, http):
    options = {
        "api_key": key,
        "base_url": base_url,
        "http_client": http,
        "max_retries": 0,
        "timeout": 60,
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


async def _ask(provider, model, base_url, key, system, prompt, output):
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

    received = False

    async def response_status(response: httpx2.Response):
        nonlocal received
        received = response.is_success

    async with httpx2.AsyncClient(
        trust_env=False,
        follow_redirects=False,
        event_hooks={"request": [restrict], "response": [response_status]},
    ) as http:
        agent = Agent(
            _model(provider, model, base_url, key, http),
            output_type=PromptedOutput(output),
            instructions=system,
            retries=0,
        )
        try:
            result = await agent.run(prompt)
            # PromptedOutput validates the type but JSON decoding can discard
            # repeated keys. Keep the same strict wire format as staged replay.
            json.loads(result.response.text, object_pairs_hook=unique_keys)
            return result.output
        except (
            ModelTimeoutError,
            ModelRequestTimeout,
            TimeoutError,
            httpx2.TimeoutException,
        ):
            reason = "timeout"
        except Exception:  # noqa: BLE001 - never propagate SDK request or response data
            reason = "invalid_format" if received else "connection_error"
        raise ConnectionFailure(reason)


def ask(
    provider: str,
    model: str,
    base_url: str,
    key: str,
    system: str,
    prompt: str,
    output: type[BaseModel],
) -> BaseModel:
    """Leave validation retries and fallback to the caller."""
    # SDK debug logs include raw prompts. Restore the CLI's previous level
    # on every path, without retaining the exception or its request object.
    previous = logging.root.manager.disable
    banner = pydantic_ai.BANNER_ENABLED
    logging.disable()
    # In Pydantic AI 2.84 printing the banner starts a background update check.
    pydantic_ai.BANNER_ENABLED = False
    try:
        return asyncio.run(_ask(provider, model, base_url, key, system, prompt, output))
    except ConnectionFailure as exc:
        reason = str(exc)
    except Exception:  # noqa: BLE001 - sanitize client initialization errors too
        reason = "connection_error"
    finally:
        pydantic_ai.BANNER_ENABLED = banner
        logging.disable(previous)
    raise ConnectionFailure(reason)
