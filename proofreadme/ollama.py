"""Non-streaming structured selection with an already installed local model."""

import json
import re
from http.client import HTTPConnection, HTTPException

from .analysis.evidence import safe
from .models import unique_keys

MAX_BYTES = 1 << 20
OPTIONS = {"temperature": 0, "num_predict": 128, "num_ctx": 4096}


def _request(path: str, payload: dict | None = None) -> dict:
    # Direct loopback only. Do not inherit proxy settings or follow redirects.
    client = HTTPConnection("127.0.0.1", 11434, timeout=60)
    try:
        if payload is None:
            client.request("GET", path)
        else:
            client.request(
                "POST",
                path,
                body=json.dumps(payload).encode(),
                headers={"Content-Type": "application/json"},
            )
        response = client.getresponse()
        if response.status != 200:
            raise ValueError
        data = response.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError
        result = json.loads(data, object_pairs_hook=unique_keys)
        if not isinstance(result, dict) or "error" in result:
            raise ValueError
        return result
    except (OSError, HTTPException):
        raise OSError("Ollama unavailable") from None
    except (ValueError, RecursionError):
        raise ValueError("invalid Ollama response") from None
    finally:
        client.close()


class Ollama:
    adapter = "ollama"

    def __init__(self, model: str):
        if not (
            safe(model)
            and re.fullmatch(r"[\w.-]+:[\w.-]+", model, re.ASCII)
            and "cloud" not in model.lower()
        ):
            raise ValueError("expected local model:tag")
        self.model = model
        self._digest = None
        self.last_usage = (None, None)

    def _local_digest(self) -> str:
        models = _request("/api/tags").get("models")
        if not isinstance(models, list) or not models:
            raise ValueError("invalid model list")
        matches = [
            m for m in models if isinstance(m, dict) and m.get("name") == self.model
        ]
        if len(matches) != 1:
            raise ValueError("local model not found")
        entry = matches[0]
        digest = entry.get("digest")
        details = entry.get("details")
        if not (
            entry.get("model") == self.model
            and not entry.get("remote_host")
            and not entry.get("remote_model")
            and isinstance(details, dict)
            and details.get("format") in ("safetensors", "gguf")
            and isinstance(digest, str)
            and re.fullmatch("[a-f0-9]{64}", digest)
            and self._digest in (None, digest)
        ):
            raise ValueError("remote, invalid or changed model")
        self._digest = digest
        return digest

    def describe(self) -> dict:
        version = _request("/api/version").get("version")
        if not isinstance(version, str) or not re.fullmatch(
            r"[0-9]{1,6}(\.[0-9]{1,6}){2}", version
        ):
            raise ValueError("invalid Ollama version")
        return {
            "model": self.model,
            "digest": self._local_digest(),
            "version": version,
            "options": OPTIONS.copy(),
            "think": False,
            "stream": False,
        }

    def complete(self, *, system: str, prompt: str, schema: dict, seed: int) -> str:
        self.last_usage = (None, None)
        self._local_digest()
        result = _request(
            "/api/chat",
            {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": prompt},
                ],
                "format": schema,
                "options": {**OPTIONS, "seed": seed},
                "think": False,
                "stream": False,
            },
        )

        def count(key, limit):
            value = result.get(key)
            return (
                value if type(value) is int and 0 <= value <= OPTIONS[limit] else None
            )

        self.last_usage = (
            count("prompt_eval_count", "num_ctx"),
            count("eval_count", "num_predict"),
        )
        message = result.get("message")
        if not (
            result.get("model") == self.model
            and result.get("done") is True
            and result.get("done_reason") == "stop"
            and isinstance(message, dict)
            and message.get("role") == "assistant"
            and not message.get("tool_calls")
            and isinstance(message.get("content"), str)
        ):
            raise ValueError("incomplete Ollama response")
        return message["content"]
