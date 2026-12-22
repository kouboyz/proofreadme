"""Register reviewed model adapters explicitly. Never run a user-supplied command."""

from collections.abc import Callable
from typing import Protocol

from .generation.ai import Model
from .ollama import Ollama


class Adapter(Model, Protocol):
    adapter: str


PROVIDERS: dict[str, Callable[[str], Adapter]] = {"ollama": Ollama}


def create_model(provider: str, name: str) -> Adapter:
    if provider not in PROVIDERS:
        raise ValueError("unknown provider")
    model = PROVIDERS[provider](name)
    if model.adapter != provider:
        raise ValueError("wrong provider")
    return model
