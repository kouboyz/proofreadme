"""Opt-in model settings and a narrow bridge to the staged selector."""

import os
import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from .analysis.safety import CREDENTIAL, safe
from .generation.selection import prepare
from .generation.staged import choose_features
from .models import Record

CLOUD = {
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com",
}


class ConfigurationError(ValueError):
    pass


class Choices(Record):
    features: list[int]


@dataclass
class Direct:
    provider: str
    model: str
    url: str = field(repr=False)
    key: str = field(repr=False)
    failure: str | None = None

    def describe(self):
        return {"provider": self.provider, "model": self.model}

    def request(self, system, prompt, output):
        from .connection import ask

        return ask(
            self.provider, self.model, self.url, self.key, system, prompt, output
        )

    def complete(self, *, system, prompt, schema, seed):
        from .connection import ConnectionFailure

        try:
            return self.request(system, prompt, Choices).model_dump_json()
        except ConnectionFailure as exc:
            if str(exc) == "invalid_format":
                return ""
            self.failure = "timeout" if str(exc) == "timeout" else "connection_error"
            raise


def configure() -> Direct:
    provider, _, model = os.getenv("PROOFREADME_MODEL", "").partition(":")
    if not (safe(model) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,127}", model)):
        raise ConfigurationError
    if provider in CLOUD:
        url = CLOUD[provider]
        key = os.getenv(f"PROOFREADME_{provider.upper()}_API_KEY")
        if not key:
            raise ConfigurationError
    elif provider in ("ollama", "strata"):
        url = os.getenv(
            f"PROOFREADME_{provider.upper()}_URL",
            "http://127.0.0.1:11434/v1" if provider == "ollama" else "",
        )
        try:
            endpoint = urlsplit(url)
            local = endpoint.hostname in {"127.0.0.1", "::1", "localhost"}
            if (
                not endpoint.hostname
                or endpoint.username is not None
                or endpoint.path != "/v1"
                or endpoint.query
                or endpoint.fragment
                or endpoint.port == 0
                or endpoint.scheme not in ({"http", "https"} if local else {"https"})
                or (provider == "ollama" and (not local or "cloud" in model.lower()))
                or not re.fullmatch(r"https?://[\w.\[\]:-]+/v1", url, re.ASCII)
            ):
                raise ConfigurationError
        except ValueError:
            raise ConfigurationError from None
        key = (
            os.getenv("PROOFREADME_STRATA_API_KEY", "local")
            if provider == "strata"
            else "local"
        )
    else:
        raise ConfigurationError
    if not key or (key != "local" and key in model):
        raise ConfigurationError
    return Direct(provider, model, url, key)


def select(store, client, *, features=True):
    pool = prepare(store)
    store.references()
    if features and any(
        CREDENTIAL.search(v) or (client.key != "local" and client.key in v)
        for fact in pool.candidates
        for v in (fact.module, fact.object, fact.subject)
    ):
        raise ValueError("unsafe candidates")
    method = "staged" if features else "rules"
    audit, plan = choose_features(
        store, pool, method, 0, model=client if features else None
    )
    error = client.failure or (plan.calls[-1].error if plan.calls else None)
    info = {
        **client.describe(),
        "calls": len(plan.calls),
        "fallback": plan.fallback,
        "error": error,
    }
    return audit, plan, info
