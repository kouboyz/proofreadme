import json
import sys

import pytest

from proofreadme.__main__ import main
from proofreadme.single import run


@pytest.fixture
def repo(tmp_path, monkeypatch):
    repo = tmp_path / "input"
    repo.mkdir()
    for i in range(6):
        (repo / f"Widget{i}.java").write_text(
            f"public class Widget{i} {{ /* private comment */ }}"
        )
    monkeypatch.setenv("PROOFREADME_MODEL", "ollama:demo:7b")
    monkeypatch.delenv("PROOFREADME_OLLAMA_URL", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "unrelated")
    return repo


def test_default_disabled_and_unconfigured(repo, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr("proofreadme.connection.ask", lambda *_: pytest.fail("network"))
    (repo / ".env").write_text("PROOFREADME_MODEL=openai:ignored")
    for i, flag in enumerate([[], ["--no-ai"], ["--ai"], ["--ai", "x"]]):
        if i == 2:
            monkeypatch.delenv("PROOFREADME_MODEL")
        monkeypatch.setattr(
            sys,
            "argv",
            [
                "proofreadme",
                "generate",
                "--repo",
                str(repo),
                "--output-dir",
                str(tmp_path / str(i)),
                *flag,
            ],
        )
        if i < 2:
            assert main() == 0
        else:
            with pytest.raises(SystemExit, match="2"):
                main()
            if i == 2:
                assert "PROOFREADME_MODEL" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("reply", "failure", "calls"),
    [
        ([2, 3, 4, 5, 6], None, 1),
        ([2, 3, 4, 5, 7], "unknown_id", 3),
        ([2, 2, 3, 4, 5], "duplicate_id", 3),
        ([1], "wrong_count", 3),
        ("timeout", "timeout", 1),
        ("invalid_format", "invalid_format", 3),
        ("connection_error", "connection_error", 1),
    ],
)
def test_selection_and_fallback(repo, monkeypatch, tmp_path, reply, failure, calls):
    from proofreadme.connection import ConnectionFailure

    requests = []

    def ask(provider, name, url, key, system, prompt, output):
        if output.__name__ == "Reply":
            request = json.loads(prompt)
            return output(
                version=request["version"],
                request_id=request["request_id"],
                features=request["selected"],
                descriptions=[],
            )
        requests.append((provider, name, key, json.loads(prompt)))
        if isinstance(reply, str):
            raise ConnectionFailure(reply)
        return output(features=reply)

    monkeypatch.setattr("proofreadme.connection.ask", ask)
    out = tmp_path / "preview"
    result = run(repo, out, ai=True)
    assert len(requests) == calls
    assert all(r[:3] == ("ollama", "demo:7b", "local") for r in requests)
    assert "private comment" not in str(requests)
    assert result["preview"] and result["ai"]["error"] == failure
    assert bool(result["ai"]["fallback"]) == bool(failure)
    saved = (out / "audit.json").read_text()
    assert (
        "unrelated" not in saved
        and "private comment" not in saved
        and 'prompt"' not in saved
    )
    assert (
        "Widget5" in (out / "README.md").read_text().split("## ディレクトリ")[0]
    ) == (failure is None)
    assert json.loads(saved)["ai"]["model"] == "demo:7b"


def test_skip_and_reject_unsafe_destination(repo, monkeypatch, tmp_path):
    monkeypatch.setattr("proofreadme.connection.ask", lambda *_: pytest.fail("network"))
    with pytest.raises(ValueError):
        run(repo, repo / "out", ai=True)
    # Five or fewer candidates need no selection. A format with only badges
    # has no prose fields either.
    template = tmp_path / "badges.md"
    template.write_text("## 主要技術")
    (repo / "Widget5.java").unlink()
    assert run(repo, tmp_path / "ok", ai=True, template=template)["ai"]["calls"] == 0


@pytest.mark.parametrize(
    "spec", ["ollama:demo-cloud", "unsupported:x", "openai:bad name", "strata:demo"]
)
def test_config_rejects_implicit_routes(spec, monkeypatch):
    from proofreadme.direct import ConfigurationError, configure

    monkeypatch.setenv("PROOFREADME_MODEL", spec)
    monkeypatch.setenv("PROOFREADME_STRATA_URL", "http://other.invalid/v1")
    with pytest.raises(ConfigurationError):
        configure()


def test_tampered_input_and_forbidden_values_stop_before_sending(repo, monkeypatch):
    from proofreadme.analysis import analyze
    from proofreadme.direct import Direct, select

    monkeypatch.setattr(Direct, "request", lambda *_: pytest.fail("network"))
    client = Direct("openai", "demo", "https://api.openai.com/v1", "Widget0")
    store = analyze(repo)
    with pytest.raises(ValueError):
        select(store, client)
    client.key = "local"
    store.facts[0].object = "Changed"
    with pytest.raises(ValueError):
        select(store, client)


@pytest.mark.parametrize(
    ("spec", "endpoint", "key"),
    [
        ("strata:local-model", "http://127.0.0.1:8080/v1", "strata"),
        ("anthropic:sample", "https://api.anthropic.com", "anthropic"),
        ("openai:sample", "https://api.openai.com/v1", "openai"),
    ],
)
def test_explicit_keys_only(monkeypatch, spec, endpoint, key):
    from proofreadme.direct import configure

    monkeypatch.setenv("PROOFREADME_MODEL", spec)
    monkeypatch.setenv("PROOFREADME_STRATA_URL", "http://127.0.0.1:8080/v1")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://unapproved.invalid")
    for name in ("strata", "anthropic", "openai"):
        monkeypatch.setenv(f"PROOFREADME_{name.upper()}_API_KEY", name)
    c = configure()
    assert (c.url, c.key) == (endpoint, key)


def test_ai_requires_exact_opt_in(repo, monkeypatch, tmp_path):
    monkeypatch.setattr("proofreadme.connection.ask", lambda *_: pytest.fail("network"))
    out = tmp_path / "abbreviated"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "proofreadme",
            "generate",
            "--repo",
            str(repo),
            "--output-dir",
            str(out),
            "--a",
        ],
    )
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 2
    assert not out.exists()


@pytest.mark.parametrize("source", ["## アーキテクチャ\n", "## 主要機能\n\n手書き\n"])
def test_no_selection_for_unused_features(repo, monkeypatch, tmp_path, source):
    monkeypatch.setattr("proofreadme.connection.ask", lambda *_: pytest.fail("network"))
    template = tmp_path / "template.md"
    template.write_text(source)
    result = run(repo, tmp_path / "out", template=template, ai=True)
    assert result["ai"]["calls"] == 0
