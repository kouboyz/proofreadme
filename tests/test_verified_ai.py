"""Positive and adversarial publication checks using a local scripted responder."""

import hashlib
import json
import shutil

import pytest
from reactor import SOURCE, context

from proofreadme.publication_report import publication
from proofreadme.single import run
from proofreadme.verification import Context, run_verification


@pytest.fixture
def project(tmp_path, monkeypatch):
    repo = shutil.copytree(SOURCE, tmp_path / "source")
    monkeypatch.setenv("PROOFREADME_MODEL", "ollama:test")
    for name in ("URL", "TIMEOUT", "MAX_CALLS", "RETRIES"):
        monkeypatch.delenv(f"PROOFREADME_OLLAMA_{name}", raising=False)
    return repo


def configured(repo, attest=True, managed=False):
    ctx = context(repo).model_dump()
    if not attest:
        ctx["execution"] = None
    if managed:
        ctx["managed"] = {
            "initialize": True,
            "readme_sha256": hashlib.sha256(
                (repo / "README.md").read_bytes()
            ).hexdigest(),
            "managed_sha256": None,
            "images": {},
        }
    path = repo.parent / "context.json"
    path.write_text(json.dumps(ctx))
    return path


def propose(repo, monkeypatch, attest=True, managed=False):
    key = configured(repo, attest, managed)
    out = repo.parent / "proposal"

    def model(provider, name, url, secret, system, prompt, output):
        assert "private-runbook" not in prompt
        if output.__name__ == "Choices":
            return output(features=[1, 2, 3, 4, 5])
        request = json.loads(prompt)
        if output.__name__ == "Ranking":
            return output(
                rows=[
                    {
                        "id": row["id"],
                        "elements": row["elements"],
                        "pattern": "standard",
                    }
                    for row in request["items"]
                ]
            )
        rows = []
        for slot in request["fields"]:
            for option in slot["options"]:
                rows.append(
                    {
                        "field": slot["id"],
                        "evidence": option["evidence"],
                        "text": option["text"],
                    }
                )
        rows.append(
            {
                "field": "features",
                "evidence": [],
                "text": "writes to production every hour",
            }
        )
        return output(
            version="proposal-1",
            features=request["selected"],
            request_id=request["request_id"],
            descriptions=rows,
        )

    monkeypatch.setattr("proofreadme.connection.ask", model)
    info = run(repo, out, ai=True, context=key)
    monkeypatch.setattr(
        "proofreadme.connection.ask", lambda *a, **k: pytest.fail("resampled")
    )
    return key, out, info


def verify(repo, key, out, pin):
    return run_verification(
        repo, Context.model_validate_json(key.read_bytes()), from_dir=out, ai_digest=pin
    )


@pytest.mark.parametrize(
    ("attest", "decision"), [(False, "PARTIAL"), (True, "COMPLETE")]
)
def test_reverify_after_removing_unproven_text(
    project, monkeypatch, attest, decision, syntax
):
    key, out, info = propose(project, monkeypatch, attest)
    pin = info["ai_digest"]
    assert pin == hashlib.sha256((out / "audit.json").read_bytes()).hexdigest()
    assert "wrong_evidence" in [r["reason"] for r in info["rejected"]]
    assert "writes to production" not in (out / "audit.json").read_text()
    assert info["publication"] == "not_evaluated"
    for _ in range(2):
        result = verify(project, key, out, pin)
        assert publication(result)["decision"] == decision
        assert result.report["policy_version"] == "verified-ai-2"
        assert result.report["ai_digest"] == pin
        assert all(
            (out / name).read_bytes() == text.encode()
            for name, text in result.files.items()
        )
    assert len(syntax) == 2
    assert syntax[0][0] == (out / "README.md").read_text()
    assert "writes to production" not in syntax[0][0]
    assert publication(verify(project, key, out, None))["decision"] == "REJECT"


@pytest.mark.parametrize(
    "change",
    [
        "selection",
        "text",
        "citation",
        "order",
        "commit",
        "badge",
        "extra",
        "legacy",
        "readme",
        "candidates",
        "flag",
        "missing_evidence",
    ],
)
def test_tampering_fails_even_if_caller_rehashes(project, monkeypatch, change, syntax):
    key, out, _ = propose(project, monkeypatch)
    path = out / "audit.json"
    data = json.loads(path.read_bytes())
    if change == "selection":
        data["plan"]["selected"][0] = 99999
    elif change == "citation":
        data["proposal"]["descriptions"][0]["evidence"] = ["0" * 64]
    elif change == "text":
        data["proposal"]["descriptions"][0]["text"] = "unverified"
    elif change == "order":
        data["sections"]["features"].reverse()
    elif change == "commit":
        record = json.loads(key.read_bytes())
        for t in (record["target"], record["source"], record["execution"]["target"]):
            t["commit"] = "a" * 40
        key.write_text(json.dumps(record))
    elif change == "extra":
        (out / "review.md").write_text("approved")
    elif change == "legacy":
        data["policy_version"] = "ai-1"
    elif change == "flag":
        data["approved"] = True
    elif change == "candidates":
        data["candidates_digest"] = "0" * 64
    elif change == "readme":
        with (out / "README.md").open("a") as stream:
            stream.write("extra")
    elif change == "badge":
        next((out / "badges").glob("*.svg")).write_text("<svg/>")
    elif change == "missing_evidence":
        (out / "evidence.json").unlink()
    path.write_text(
        json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    )
    pin = hashlib.sha256(path.read_bytes()).hexdigest()
    result = verify(project, key, out, pin)
    assert publication(result)["decision"] == "REJECT"
    if change == "commit":
        assert result.report["issues"] == ["context_mismatch"]
        assert not result.report["snapshot_matches"]


def test_managed_ai_checks_the_handwritten_bytes(project, monkeypatch, syntax):
    notes = b"private-runbook\r\n"
    (project / "README.md").write_bytes(notes)
    key, out, info = propose(project, monkeypatch, managed=True)
    result = verify(project, key, out, info["ai_digest"])
    assert publication(result)["decision"] == "COMPLETE"
    assert result.report["changes"] == info["changes"]
    assert (out / "README.md").read_bytes().startswith(notes)
    assert "private-runbook" not in syntax[0][0]
    p = out / "README.md"
    p.write_bytes(p.read_bytes()[1:])
    assert (
        publication(verify(project, key, out, info["ai_digest"]))["decision"]
        == "REJECT"
    )


def test_candidate_order_and_replay_calls_are_recomputed(project, monkeypatch, syntax):
    package = project / "common/src/main/java/demo/core"
    for name in ("Service", "User"):
        (package / f"{name}.java").write_text(
            f"package demo.core; public class {name} {{}}"
        )
    key, out, info = propose(project, monkeypatch)
    audit = out / "audit.json"
    saved = json.loads(audit.read_bytes())
    assert saved["plan"]["calls"][0]["offered"] == [1, 2, 3, 4, 5, 6]
    assert (
        publication(verify(project, key, out, info["ai_digest"]))["decision"]
        == "COMPLETE"
    )
    saved["plan"]["calls"][0]["selected"] = [6, 5, 4, 3, 2]
    audit.write_text(
        json.dumps(saved, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    )
    new_pin = hashlib.sha256(audit.read_bytes()).hexdigest()
    assert publication(verify(project, key, out, new_pin))["decision"] == "REJECT"


def test_cli_checks_external_approval_digest(project, monkeypatch, syntax, capsys):
    from proofreadme.__main__ import main

    key, out, info = propose(project, monkeypatch)
    args = [
        "proofreadme",
        "verify-readme",
        "--repo",
        str(project),
        "--context",
        str(key),
        "--from-dir",
        str(out),
        "--ai-digest",
    ]
    monkeypatch.setattr("sys.argv", args + [info["ai_digest"]])
    assert main() == 0
    assert json.loads(capsys.readouterr().out)["publication"]["decision"] == "COMPLETE"
    monkeypatch.setattr("sys.argv", args + ["0" * 64])
    assert main() == 1
    assert json.loads(capsys.readouterr().out)["publication"]["decision"] == "REJECT"


def test_canonical_approval_records_cannot_be_reserialized(
    project, monkeypatch, syntax
):
    key, out, info = propose(project, monkeypatch)
    path = out / "audit.json"
    path.write_bytes(path.read_bytes() + b" ")
    assert (
        publication(verify(project, key, out, info["ai_digest"]))["decision"]
        == "REJECT"
    )


def test_syntax_is_still_mandatory(project, monkeypatch):
    key, out, info = propose(project, monkeypatch)
    monkeypatch.setattr(
        "proofreadme.verification.checks.check_syntax",
        lambda *_: {"markdownlint": "unavailable", "mermaid": "passed"},
    )
    result = verify(project, key, out, info["ai_digest"])
    assert "markdownlint_error" in result.report["issues"]
    assert publication(result)["decision"] == "REJECT"


def test_no_promotion_of_unbound_previews(project, monkeypatch, syntax):
    key = configured(project)
    out = project.parent / "preview"

    def model(provider, name, url, secret, system, prompt, output):
        data = json.loads(prompt)
        return output(
            version="proposal-1",
            request_id=data["request_id"],
            features=data["selected"],
            descriptions=[],
        )

    monkeypatch.setattr("proofreadme.connection.ask", model)
    run(project, out, ai=True)
    pin = hashlib.sha256((out / "audit.json").read_bytes()).hexdigest()
    assert publication(verify(project, key, out, pin))["decision"] == "REJECT"
    assert not syntax


def test_context_proposal_from_cli_preserves_protected_features(
    project, monkeypatch, syntax, capsys
):
    from proofreadme.__main__ import main

    package = project / "common/src/main/java/demo/core"
    for name in ("Service", "User"):
        (package / f"{name}.java").write_text(
            f"package demo.core; public class {name} {{}}"
        )
    key = configured(project)
    out = project.parent / "out"

    def model(provider, name, url, secret, system, prompt, output):
        if output.__name__ == "Choices":
            return output(features=[2, 3, 4, 5, 6])
        data = json.loads(prompt)
        assert 1 in data["selected"]
        return output(
            version="proposal-1",
            request_id=data["request_id"],
            features=data["selected"],
            descriptions=[],
        )

    monkeypatch.setattr("proofreadme.connection.ask", model)
    monkeypatch.setattr(
        "sys.argv",
        [
            "proofreadme",
            "generate",
            "--ai",
            "--repo",
            str(project),
            "--context",
            str(key),
            "--output-dir",
            str(out),
        ],
    )
    assert main() == 0
    info = json.loads(capsys.readouterr().out)
    assert info["ai"]["fallback"] == "protected_features"
    assert verify(project, key, out, info["ai_digest"]).report["ai"]["fallback"] is True
    assert "GET /accounts/{id}" in (out / "README.md").read_text()
    assert (
        publication(verify(project, key, out, info["ai_digest"]))["decision"]
        == "COMPLETE"
    )


def test_java_main_and_other_features_are_checked_together(
    project, monkeypatch, syntax
):
    from pathlib import Path

    source = Path("fixtures/phase7/java-main/source/src/main/java/demo/Export.java")
    shutil.copyfile(source, project / "common/src/main/java/demo/Export.java")
    key, out, info = propose(project, monkeypatch)
    result = verify(project, key, out, info["ai_digest"])
    assert "upper.txt" in (out / "README.md").read_text()
    assert info["ai"]["architecture"]["accepted"] == 2
    assert publication(result)["decision"] == "COMPLETE"
    assert "upper.txt" in syntax[0][0]
