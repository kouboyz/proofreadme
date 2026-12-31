"""Local inference controls, with no real model, network, or credentials."""

import json
import sys

import pytest

from proofreadme.__main__ import main
from proofreadme.connection import ConnectionFailure
from proofreadme.direct import ConfigurationError, configure
from proofreadme.single import run

SELECTED = [2, 3, 4, 5, 6]


@pytest.fixture
def source(tmp_path, monkeypatch):
    root = tmp_path / "source"
    root.mkdir()
    for i in range(6):
        (root / f"Entry{i}.java").write_text(f"public class Entry{i} {{}}")
    monkeypatch.setenv("PROOFREADME_MODEL", "ollama:local-test")
    for name in ["MAX_CALLS", "RETRIES", "TIMEOUT", "URL"]:
        monkeypatch.delenv(f"PROOFREADME_OLLAMA_{name}", raising=False)
    return root


def scripted(monkeypatch, *events):
    calls = []

    def request(provider, model, url, key, system, prompt, output, **settings):
        calls.append((url, output.__name__, settings))
        if len(calls) > len(events):
            pytest.fail("unexpected network attempt")
        event = events[len(calls) - 1]
        if isinstance(event, Exception):
            raise event
        if output.__name__ == "Choices":
            return output(features=event)
        data = json.loads(prompt)
        rows = [
            {
                "field": slot["id"],
                "text": option["text"],
                "evidence": option["evidence"],
            }
            for slot in data["fields"]
            for option in slot["options"]
        ]
        if event in ("partial", "none"):
            if event == "none":
                rows.clear()
            rows.append(
                {"field": "wrong", "text": "private response", "evidence": ["abc"]}
            )
        return output(
            version="proposal-1",
            request_id=data["request_id"],
            features=data["selected"],
            descriptions=rows,
        )

    monkeypatch.setattr("proofreadme.connection.ask", request)
    return calls


def test_timeout_then_reuse_only_the_same_selection(
    source, tmp_path, monkeypatch, capsys
):
    calls = scripted(monkeypatch, SELECTED, ConnectionFailure("timeout"), "valid")
    first = tmp_path / "first"
    initial = run(source, first, ai=True)
    assert (
        initial["generation"] == "generated"
        and initial["publication"] == "not_evaluated"
    )
    assert initial["ai"]["error"] is None and not initial["ai"]["fallback"]
    assert initial["ai"]["selection"]["accepted"] == 5
    assert initial["ai"]["descriptions"] == {
        "status": "timeout",
        "calls": 1,
        "accepted": 0,
        "reasons": ["timeout"],
        "retryable": True,
    }
    record = first / "audit.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "proofreadme",
            "generate",
            "--repo",
            str(source),
            "--ai",
            "--reuse-selection",
            str(record),
            "--output-dir",
            str(tmp_path / "second"),
        ],
    )
    assert main() == 0
    retry = json.loads(capsys.readouterr().out)
    assert retry["ai"]["selection"]["status"] == "reused"
    assert retry["ai"]["calls"] == 0 and retry["description_calls"] == 1
    assert [c[1] for c in calls] == ["Choices", "Reply", "Reply"]
    (source / "Entry0.java").unlink()
    with pytest.raises(ValueError):
        run(source, tmp_path / "third", ai=True, reuse_selection=record)
    assert len(calls) == 3


@pytest.mark.parametrize(
    ("event", "status"),
    [("valid", "accepted"), ("partial", "partial"), ("none", "rejected")],
)
def test_distinguish_description_results(source, tmp_path, monkeypatch, event, status):
    scripted(monkeypatch, SELECTED, event)
    report = run(source, tmp_path / "out", ai=True)
    details = report["ai"]["descriptions"]
    assert details["status"] == status
    assert (details["accepted"] > 0) == (event != "none")
    assert not details["retryable"]
    assert "private response" not in json.dumps(report)


def test_no_request_is_distinct_from_failure(source, tmp_path, monkeypatch):
    scripted(monkeypatch)
    template = tmp_path / "badges"
    template.write_text("## 主要技術")
    result = run(source, tmp_path / "out", ai=True, template=template)
    for stage in ("selection", "descriptions"):
        assert result["ai"][stage]["status"] == "skipped"
        assert result["ai"][stage]["calls"] == 0


def test_shared_budget_includes_invalid_selection_and_transport_retries(
    source, tmp_path, monkeypatch
):
    monkeypatch.setenv("PROOFREADME_OLLAMA_RETRIES", "3")
    monkeypatch.setenv("PROOFREADME_OLLAMA_MAX_CALLS", "4")
    monkeypatch.setenv("PROOFREADME_OLLAMA_TIMEOUT", "90")
    calls = scripted(
        monkeypatch,
        [1],
        ConnectionFailure("timeout"),
        SELECTED,
        ConnectionFailure("connection_error"),
    )
    out = run(source, tmp_path / "out", ai=True)
    assert calls == [
        ("http://127.0.0.1:11434/v1", name, {"timeout": 90})
        for name in ["Choices"] * 3 + ["Reply"]
    ]
    assert out["ai"]["selection"]["status"] == "accepted"
    assert out["ai"]["selection"]["calls"] == 3
    assert out["ai"]["descriptions"]["status"] == "connection_error"
    assert out["ai"]["descriptions"]["retryable"]
    assert out["description_calls"] == 1


def test_no_attempt_left_after_selection(source, tmp_path, monkeypatch):
    monkeypatch.setenv("PROOFREADME_OLLAMA_MAX_CALLS", "1")
    scripted(monkeypatch, SELECTED)
    result = run(source, tmp_path / "out", ai=True)
    assert result["ai"]["descriptions"]["status"] == "budget_exhausted"
    assert result["description_calls"] == 0


def test_retryable_fallback_preserves_legacy_fields(source, tmp_path, monkeypatch):
    monkeypatch.setenv("PROOFREADME_OLLAMA_RETRIES", "1")
    calls = scripted(
        monkeypatch, ConnectionFailure("timeout"), ConnectionFailure("timeout")
    )
    result = run(source, tmp_path / "out", ai=True)
    assert len(calls) == 2 and result["ai"]["fallback"] == "model_error"
    assert result["ai"]["selection"]["status"] == "timeout"
    assert result["ai"]["selection"]["retryable"]
    assert result["ai"]["descriptions"]["status"] == "skipped"


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("RETRIES", "-1"),
        ("RETRIES", "99"),
        ("MAX_CALLS", "0"),
        ("MAX_CALLS", "9999"),
        ("TIMEOUT", "NaN"),
        ("TIMEOUT", "99999"),
    ],
)
def test_reject_unbounded_or_invalid_limits(source, monkeypatch, name, value):
    monkeypatch.setenv("PROOFREADME_OLLAMA_" + name, value)
    with pytest.raises(ConfigurationError):
        configure()


def test_permanent_connection_failure_never_retried(source, tmp_path, monkeypatch):
    monkeypatch.setenv("PROOFREADME_OLLAMA_RETRIES", "2")
    calls = scripted(
        monkeypatch, ConnectionFailure("connection_error", retryable=False)
    )
    result = run(source, tmp_path / "out", ai=True)
    assert len(calls) == 1
    assert not result["ai"]["selection"]["retryable"]


def test_invalid_format_retry_cannot_overdraw_budget(source, tmp_path, monkeypatch):
    monkeypatch.setenv("PROOFREADME_OLLAMA_MAX_CALLS", "2")
    calls = scripted(monkeypatch, [2, 2, 3, 4, 5], [1])
    first = tmp_path / "out"
    result = run(source, first, ai=True)
    assert len(calls) == result["ai"]["calls"] == 2
    assert result["ai"]["selection"]["status"] == "budget_exhausted"
    assert result["ai"]["fallback"]
    with pytest.raises(ValueError):
        run(source, tmp_path / "other", ai=True, reuse_selection=first / "audit.json")
    offline = tmp_path / "offline"
    run(source, offline, replay=first / "audit.json")
    assert (first / "README.md").read_bytes() == (offline / "README.md").read_bytes()
