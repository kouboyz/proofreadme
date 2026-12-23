"""Distinguish seven previously surviving mutations from the intended checks."""

import json
import shutil

import pytest
from reactor import SOURCE, context

from proofreadme.analysis import extract
from proofreadme.generation import generate, save
from proofreadme.publication_report import publication
from proofreadme.verification import run_verification


@pytest.mark.parametrize(("count", "decision"), [(0, "PARTIAL"), (1, "COMPLETE")])
def test_executed_boundary_and_publication_recount(syntax, tmp_path, count, decision):
    source = shutil.copytree(SOURCE, tmp_path / "input")
    path = source / "ci.json"
    path.write_text(json.dumps({**json.loads(path.read_bytes()), "tests_run": count}))
    result = run_verification(source, context(source))
    assert result.report["executed_tests"] is (count == 1)
    verdict = publication(result)
    assert verdict["input"]["safetyPassed"]
    assert verdict["input"]["sections"]["test"] == ("PASS" if count else "MISSING")
    assert verdict["decision"] == decision


def blocked(result, reason, calls):
    assert result.report["issues"] == [reason]
    assert result.report["final"] == "blocked" and not calls and not result.files
    assert publication(result)["decision"] == "REJECT"


def test_consistent_but_incomplete_acquisition(syntax):
    ctx = context()
    for target in (ctx.target, ctx.source, ctx.execution.target):
        target.modules = [".", "api", "batch"]
    blocked(run_verification(SOURCE, ctx), "snapshot_mismatch", syntax)


def test_wrong_location_stops_before_render(monkeypatch, syntax):
    def misplaced(snapshot, name):
        store = extract(snapshot, name)
        next(e for e in store.evidence if e.symbol == "find").line = 999
        return store

    monkeypatch.setattr("proofreadme.verification.extract", misplaced)
    blocked(run_verification(SOURCE, context()), "evidence_conflict", syntax)


def test_unsafe_name_stops_before_syntax(syntax, tmp_path):
    source = shutil.copytree(SOURCE, tmp_path / "input")
    (source / "Password.java").touch()
    blocked(run_verification(source, context(source)), "unsafe_input", syntax)


def test_sensitive_content_precedes_file_mismatch(syntax, tmp_path):
    result = run_verification(SOURCE, context())
    assert publication(result)["decision"] == "COMPLETE"
    folder = tmp_path / "bundle"
    save(folder, *generate(result.store), result.store)
    syntax.clear()
    path = folder / "README.md"
    path.write_text(path.read_text() + "password=synthetic")
    blocked(
        run_verification(SOURCE, context(), from_dir=folder), "sensitive_output", syntax
    )
