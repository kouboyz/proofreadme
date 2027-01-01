"""Only counters and closed diagnostics about this generation may be shared."""

import json
from pathlib import Path

import pytest
from reactor import SOURCE

from proofreadme.connection import ConnectionFailure
from proofreadme.feedback_stages import ai_feedback
from proofreadme.generation import Audit
from proofreadme.generation.templates import Preview
from proofreadme.single import run
from proofreadme.verification.ai import ProposedAudit


@pytest.fixture
def source(tmp_path, monkeypatch):
    monkeypatch.setenv("PROOFREADME_MODEL", "ollama:private-model")
    for name in ("URL", "TIMEOUT", "MAX_CALLS", "RETRIES"):
        monkeypatch.delenv(f"PROOFREADME_OLLAMA_{name}", raising=False)
    repo = tmp_path / "private-root"
    src = repo / "src/main/java/demo"
    src.mkdir(parents=True)
    (src / "Main.java").write_text(
        "package demo; public class Main { public static void main(String[] args) {} }"
    )
    for i in range(5):
        (src / f"Entry{i}.java").write_text(f"package demo; public class Entry{i} {{}}")
    return repo


def responder(provider, model, url, key, system, prompt, output):
    if output.__name__ == "Choices":
        return output(features=[2, 3, 4, 5, 6])
    if output.__name__ == "Ranking":
        return output(rows=[])
    request = json.loads(prompt)
    slot = next(field for field in request["fields"] if field["target"] == "overview")
    option = slot["options"][0]
    return output(
        version="proposal-1",
        features=request["selected"],
        request_id=request["request_id"],
        descriptions=[
            {
                "field": slot["id"],
                "text": option["text"],
                "evidence": option["evidence"],
            },
            {"field": "private-field", "text": "private-text", "evidence": []},
            {"field": "private-field", "text": "private-text", "evidence": []},
        ],
    )


def feedback(out, result, kind=Preview):
    audit = kind.model_validate_json((out / "audit.json").read_bytes())
    report = ai_feedback(audit, result)
    text = json.dumps(report)
    assert "private" not in text and "ollama" not in text
    return report


def test_disabled_and_bound(source, tmp_path, monkeypatch):
    fixed = tmp_path / "fixed"
    report = feedback(fixed, run(source, fixed), Audit)
    assert report["mode"] == "disabled" and report["calls"] == 0
    assert report["selection"]["status"] == "skipped"

    monkeypatch.setattr("proofreadme.connection.ask", responder)
    proposal = tmp_path / "proposal"
    info = run(
        SOURCE, proposal, ai=True, context=Path("fixtures/verification/reactor.json")
    )
    report = feedback(proposal, info, ProposedAudit)
    assert report["mode"] == "bound"
    assert report["descriptions"]["accepted"] == 1
    assert report["rejected"] == {"unknown_field": 2}
    assert report["architecture"]["status"] == "skipped"
    assert info["ai_digest"] not in json.dumps(report)


def test_fresh_reused_and_offline(source, tmp_path, monkeypatch):
    monkeypatch.setattr("proofreadme.connection.ask", responder)
    out = tmp_path / "out"
    report = feedback(out, run(source, out, ai=True))
    assert report["mode"] == "direct" and report["calls"] == 3
    assert report["selection"] == {
        "status": "accepted",
        "calls": 1,
        "accepted": 5,
        "reasons": {},
        "retryable": False,
    }
    assert report["descriptions"]["status"] == "partial"
    assert report["descriptions"]["accepted"] == 1
    assert report["descriptions"]["reasons"] == {"unknown_field": 2}
    assert report["rejected"] == {"unknown_field": 2}
    assert report["architecture"]["status"] == "fallback"
    assert report["architecture"]["reasons"] == {"incomplete_selection": 1}

    path = out / "audit.json"
    saved = json.loads(path.read_bytes())
    saved["ai"]["selection"].update(calls=99, reasons=["private-error", "timeout"])
    saved["rejected"] = [{"reason": "private-error"}]
    path.write_text(json.dumps(saved))
    reused = tmp_path / "reused"
    report = feedback(reused, run(source, reused, ai=True, reuse_selection=path))
    assert report["mode"] == "reuse_selection" and report["calls"] == 2
    assert report["selection"]["status"] == "reused"
    assert report["selection"]["reasons"] == {}

    monkeypatch.setattr(
        "proofreadme.connection.ask", lambda *args: pytest.fail("offline")
    )
    replay = tmp_path / "replay"
    result = run(source, replay, replay=path)
    report = feedback(replay, result)
    assert report["mode"] == "replay" and report["calls"] == 0
    assert report["rejected"] == {}
    for name in ("selection", "descriptions", "architecture"):
        assert report[name]["status"] == "replay"
        assert report[name]["accepted"] is None
        assert report[name]["reasons"] == {}
    assert feedback(replay, {**result, "ai": saved["ai"]}) == report


def test_retry_and_allowlist(source, tmp_path, monkeypatch):
    def timeout(*args):
        raise ConnectionFailure("timeout")

    monkeypatch.setattr("proofreadme.connection.ask", timeout)
    monkeypatch.setenv("PROOFREADME_OLLAMA_RETRIES", "1")
    out = tmp_path / "out"
    info = run(source, out, ai=True)
    report = feedback(out, info)
    assert report["calls"] == 2 and report["fallback"] == "model_error"
    assert report["selection"]["reasons"] == {"timeout": 2}
    assert report["selection"]["retryable"] is True
    assert report["descriptions"]["status"] == "skipped"
    assert report["architecture"]["reasons"] == {"selection_failed": 1}

    info["ai"]["selection"].update(
        status="private",
        calls="private",
        accepted="private",
        reasons=["private", {"private": 1}],
        retryable="private",
    )
    info["ai"]["fallback"] = "private"
    info["rejected"] = [{"reason": "private", "field": "private"}]
    redacted = feedback(out, info)
    assert redacted["selection"]["status"] == redacted["fallback"] == "other"
    assert redacted["selection"]["reasons"] == {"other": 2}
    assert redacted["rejected"] == {"other": 1}


def test_reuse_even_when_protection_restores_fixed_selection(
    source, tmp_path, monkeypatch
):
    def unprotected(provider, model, url, key, system, prompt, output):
        if output.__name__ == "Choices":
            return output(features=[1, 2, 3, 4, 5])  # Omits the only main.
        return responder(provider, model, url, key, system, prompt, output)

    monkeypatch.setattr("proofreadme.connection.ask", unprotected)
    out = tmp_path / "first"
    first = feedback(out, run(source, out, ai=True))
    assert first["mode"] == "direct" and first["fallback"] == "protected_features"
    second = tmp_path / "second"
    info = run(source, second, ai=True, reuse_selection=out / "audit.json")
    reused = feedback(second, {**info, "reuse_selection": True})
    assert reused["mode"] == "reuse_selection"
    assert reused["fallback"] == "protected_features"
    assert reused["selection"]["status"] == "fallback"
    assert reused["selection"]["calls"] == reused["selection"]["accepted"] == 0
