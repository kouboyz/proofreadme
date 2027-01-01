"""Live publication and rollups for a synthetic reactor with long names."""

import json
import os
import shutil

import pytest
from reactor import SOURCE, context

from proofreadme.publication_report import publication
from proofreadme.publication_summary import summarize_publication
from proofreadme.single import run
from proofreadme.verification import run_verification
from proofreadme.verification.syntax import SyntaxResult

MODULE = (
    "financial-account-ledger-reconciliation/transaction-journal-reports-archive-common"
)
PACKAGE = (
    "demo.reconciliation.transaction.history.annual.selected.accounting.reports.core"
)
# Hand-checked markdownlint-cli2 0.18.1 diagnostics. Not every long line violates MD013.
WARNINGS = [
    {"rule": "MD013", "line": 21, "length": 184, "limit": 80},
    {"rule": "MD013", "line": 57, "length": 89, "limit": 80},
    {"rule": "MD013", "line": 60, "length": 89, "limit": 80},
]


@pytest.fixture
def project(tmp_path):
    src = shutil.copytree(SOURCE, tmp_path / "source")
    common = src / MODULE
    common.parent.mkdir()
    (src / "common").rename(common)
    pom = src / "pom.xml"
    pom.write_text(pom.read_text().replace(">common<", f">{MODULE}<"))
    child = common / "pom.xml"
    child.write_text(
        child.read_text().replace(
            "</parent>", "<relativePath>../../pom.xml</relativePath></parent>"
        )
    )
    for f in src.rglob("*.java"):
        f.write_text(f.read_text().replace("demo.core", PACKAGE))
    java = common / "src/main/java"
    package = java.joinpath(*PACKAGE.split("."))
    package.mkdir(parents=True)
    (java / "demo/core/Account.java").rename(package / "Account.java")
    return src, record(src)


def record(src):
    ctx = context(src)
    for target in (ctx.target, ctx.source, ctx.execution.target):
        target.modules = [".", "api", "batch", MODULE]
    return ctx


def lint(monkeypatch, failing=None):
    def check(markdown, diagram, tools, reasons):
        assert PACKAGE in markdown and diagram
        statuses = {"markdownlint": "passed", "mermaid": "passed"}
        if failing:
            statuses[failing] = "failed"
            reasons[failing] = "document_violation"
        return SyntaxResult(statuses, warnings=WARNINGS)

    monkeypatch.setattr("proofreadme.verification.checks.check_syntax", check)


def responder(provider, name, url, secret, system, prompt, output):
    if output.__name__ == "Choices":
        return output(features=[1, 2, 3, 4, 5])
    data = json.loads(prompt)
    if output.__name__ == "Ranking":
        return output(
            rows=[
                {"id": item["id"], "elements": item["elements"], "pattern": "standard"}
                for item in data["items"]
            ]
        )
    return output(
        version="proposal-1",
        request_id=data["request_id"],
        features=data["selected"],
        descriptions=[],
    )


@pytest.mark.parametrize("ai", [False, True])
@pytest.mark.parametrize("attest,decision", [(False, "PARTIAL"), (True, "COMPLETE")])
def test_long_names_survive_publication(
    project, tmp_path, monkeypatch, ai, attest, decision
):
    src, ctx = project
    if not attest:
        ctx.execution = None
    key = tmp_path / "record.json"
    key.write_text(ctx.model_dump_json())
    monkeypatch.setenv("PROOFREADME_MODEL", "ollama:test")
    for name in ("URL", "TIMEOUT", "MAX_CALLS", "RETRIES"):
        monkeypatch.delenv(f"PROOFREADME_OLLAMA_{name}", raising=False)
    monkeypatch.setattr("proofreadme.connection.ask", responder)
    out = tmp_path / "out"
    info = run(src, out, context=key, ai=ai)
    monkeypatch.setattr(
        "proofreadme.connection.ask", lambda *a, **k: pytest.fail("resampled")
    )
    if os.environ.get("PROOFREADME_REAL_SYNTAX") != "1":
        lint(monkeypatch)
    result = run_verification(src, ctx, from_dir=out, ai_digest=info.get("ai_digest"))
    assert publication(result)["decision"] == decision
    assert result.report["policy_version"] == ("verified-ai-2" if ai else "rules-3")
    assert result.report["issues"] == []
    lines = result.files["README.md"].splitlines()
    assert PACKAGE + ".Account" in lines[20]
    assert [len(lines[i - 1]) for i in (21, 57, 60)] == [184, 89, 89]
    assert (
        result.report["warnings"]
        == result.report["attempts"][-1]["warnings"]
        == WARNINGS
    )
    assert PACKAGE not in json.dumps(result.report)


@pytest.mark.parametrize("tool", ["markdownlint", "mermaid"])
def test_other_syntax_failure_blocks_and_preserves_warning(project, monkeypatch, tool):
    src, ctx = project
    lint(monkeypatch, tool)
    result = run_verification(src, ctx)
    assert publication(result)["decision"] == "REJECT"
    assert f"{tool}_error" in result.report["issues"]
    assert result.report["warnings"] == WARNINGS


def test_failed_execution_keeps_line_warnings(project, monkeypatch):
    src, _ = project
    ci = src / "ci.json"
    ci.write_text(json.dumps({**json.loads(ci.read_bytes()), "exit_code": 1}))
    if os.environ.get("PROOFREADME_REAL_SYNTAX") != "1":
        lint(monkeypatch)
    result = run_verification(src, record(src))
    assert publication(result)["decision"] == "REJECT"
    assert "failed_tests" in result.report["issues"]
    assert result.report["warnings"] == WARNINGS


def test_summary_counts_findings_including_rejections(project, tmp_path, monkeypatch):
    src, ctx = project
    key = tmp_path / "context.json"
    key.write_text(ctx.model_dump_json())
    run(src, tmp_path / "out", context=key)
    case = {"repo": "source", "context": key.name, "from_dir": "out"}
    plan = tmp_path / "plan.json"
    plan.write_text(
        json.dumps({"cases": {"checked": case, "failed": dict(case, from_dir=None)}})
    )
    for tool, decision in [(None, "COMPLETE"), ("markdownlint", "REJECT")]:
        lint(monkeypatch, tool)
        report = summarize_publication(plan)
        assert report["totals"][decision] == 1
        assert report["totals"]["not_evaluated"] == 1
        assert report["totals"]["warnings"] == {"MD013": 3}
        assert report["totals"]["markdown_checked"] == 1
        assert [r["warnings"] for r in report["cases"]] == [{"MD013": 3}, None]
        assert PACKAGE not in json.dumps(report)


def test_warning_lines_match_managed_readme(project, tmp_path, monkeypatch):
    from proofreadme.managed import Managed, sha

    src, ctx = project
    original = b"Private runbook\r\nDetails stay here\r\n"
    (src / "README.md").write_bytes(original)
    ctx.managed = Managed(
        initialize=True, readme_sha256=sha(original), managed_sha256=None, images={}
    )
    key = tmp_path / "record.json"
    key.write_text(ctx.model_dump_json())
    out = tmp_path / "out"
    run(src, out, context=key)
    if os.environ.get("PROOFREADME_REAL_SYNTAX") != "1":
        lint(monkeypatch)
    result = run_verification(src, ctx, from_dir=out)
    assert publication(result)["decision"] == "COMPLETE"
    assert result.report["handwritten_changes"] == 0
    assert result.report["warnings"] == [dict(w, line=w["line"] + 4) for w in WARNINGS]
    assert "Private runbook" not in json.dumps(result.report)
    readme = out / "README.md"
    assert readme.read_bytes().startswith(original)
    readme.write_bytes(readme.read_bytes().replace(b"Private", b"Edited"))
    changed = run_verification(src, ctx, from_dir=out)
    assert publication(changed)["decision"] == "REJECT"
    assert changed.report["issues"] == ["managed_change_scope"]
    assert changed.report["warnings"] == []
