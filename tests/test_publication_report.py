import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from proofreadme.publication import decide
from proofreadme.publication_report import evaluate_publication, policy_input
from proofreadme.report import load
from proofreadme.verification import Context, run_verification
from proofreadme.verification.binding import Run

ROOT = Path("fixtures")
SOURCE = ROOT / "analysis/reactor/source"
NAMES = [
    "api",
    "api-many",
    "batch",
    "batch-many",
    "library",
    "library-many",
    "mixed",
    "mixed-skew",
    "reactor",
    "sparse",
]
PASS = dict.fromkeys(
    ("badges", "overview", "features", "tree", "architecture", "build", "test"), "PASS"
)


@pytest.fixture
def syntax(monkeypatch):
    def check(markdown, diagram, *_):
        return {
            "markdownlint": "passed",
            "mermaid": "passed" if diagram else "not_applicable",
        }

    monkeypatch.setattr("proofreadme.verification.checks.check_syntax", check)


def attested():
    ctx = load(ROOT / "verification/reactor.json", Context)
    ctx.execution = Run(
        target=ctx.target,
        module="api",
        run_id="web-verify-12",
        ci_sha256="280a2222c8ff69be6a408eff16966aae502683e91d6a837cf0b54dd8d64e4049",
    )
    return ctx


def test_attested_positive_control_and_incomplete_counterpart(syntax):
    ctx = attested()
    complete = policy_input(run_verification(SOURCE, ctx))
    assert complete == {
        "sections": PASS,
        "snapshotMatches": True,
        "safetyPassed": True,
        "hasExecutedTests": True,
    }
    assert decide(complete) == "COMPLETE"
    ctx.execution = None
    partial = policy_input(run_verification(SOURCE, ctx))
    assert partial == {
        **complete,
        "sections": {**PASS, "build": "MISSING", "test": "MISSING"},
        "hasExecutedTests": False,
    }
    assert decide(partial) == "PARTIAL"


def test_comparison_only_ai_is_not_eligible(syntax):
    class All:
        def complete(self, **request):
            return '{"features":[4,3,2,1],"overview":[1,2]}'

    result = run_verification(SOURCE, attested(), model=All(), bind_context=False)
    assert result.report["final"] == "verified"
    assert decide(policy_input(result)) == "REJECT"


@pytest.mark.parametrize(
    ("key", "change"),
    [
        ("final", "blocked"),
        ("snapshot_matches", False),
        ("safety_passed", False),
        ("executed_tests", None),
        ("executed_tests", 1),
        ("issues", ["unattested_run"]),
        ("syntax", {}),
        ("syntax", {"markdownlint": "passed", "mermaid": "not_applicable"}),
        ("sections", {}),
        ("policy_version", "ai-1"),
    ],
)
def test_inconsistent_or_missing_checks_do_not_pass(syntax, key, change):
    result = run_verification(SOURCE, attested())
    result.report[key] = change
    assert decide(policy_input(result)) == "REJECT"


def test_unverified_status_and_changed_output_do_not_pass(syntax):
    result = run_verification(SOURCE, attested())
    result.report["sections"]["overview"] = "unchecked"
    assert policy_input(result)["sections"]["overview"] == "FAIL"
    result = run_verification(SOURCE, attested())
    result.files["README.md"] += "untrusted"
    assert decide(policy_input(result)) == "REJECT"


def test_original_ten_have_no_proof_of_execution_environment(syntax):
    data = evaluate_publication(ROOT)
    assert [r["case_id"] for r in data["cases"]] == NAMES
    assert data["totals"] == {"planned": 10, "COMPLETE": 0, "PARTIAL": 10, "REJECT": 0}
    for row in data["cases"]:
        assert row["decision"] == "PARTIAL"
        assert row["input"]["safetyPassed"] and row["input"]["snapshotMatches"]
        assert not row["input"]["hasExecutedTests"]
        assert row["input"]["sections"]["test"] == "MISSING"
    sparse = data["cases"][-1]
    assert sparse["input"]["sections"] == dict.fromkeys(PASS, "MISSING")
    assert evaluate_publication(ROOT) == data


def test_missing_inputs_and_validation_failures_remain_in_denominator(syntax, tmp_path):
    dataset = shutil.copytree(ROOT, tmp_path / "fixtures")
    (dataset / "verification/library.json").unlink()
    shutil.rmtree(dataset / "benchmark/analysis/batch-many/source")
    (dataset / "verification/reactor.json").write_bytes(
        (dataset / "verification/api.json").read_bytes()
    )
    data = evaluate_publication(dataset)
    assert data["totals"] == {"planned": 10, "COMPLETE": 0, "PARTIAL": 7, "REJECT": 3}
    assert [r["case_id"] for r in data["cases"] if r["decision"] == "REJECT"] == [
        "batch-many",
        "library",
        "reactor",
    ]
    assert all(
        r["verification"]["issues"] for r in data["cases"] if r["decision"] == "REJECT"
    )


def test_evaluation_cli_keeps_syntax_failures_and_deterministic_json(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("PATH", "")
    command = [sys.executable, "-m", "proofreadme", "evaluate-publication"]
    result = subprocess.run(command, check=False, capture_output=True)
    assert result.returncode == 1
    assert json.loads(result.stdout)["totals"]["REJECT"] == 10
    path = tmp_path / "results.json"
    second = subprocess.run([*command, "--output", path], check=False)
    assert second.returncode == 1 and result.stdout == path.read_bytes()


def test_policy_cli_strict_json_and_input_protection(tmp_path):
    path = tmp_path / "input.json"
    command = [
        sys.executable,
        "-m",
        "proofreadme",
        "decide-publication",
        "--input",
        path,
    ]
    for case in json.loads((ROOT / "publication-cases.json").read_text()):
        path.write_text(json.dumps(case["input"]))
        run = subprocess.run(command, check=False, capture_output=True)
        assert run.returncode == int(case["expected"] != "COMPLETE")
        assert json.loads(run.stdout) == {"decision": case["expected"], "valid": True}
    path.write_text('{"secret":"privateValue"}')
    invalid = subprocess.run(command, check=False, capture_output=True)
    assert invalid.returncode == 1 and json.loads(invalid.stdout) == {
        "decision": "REJECT",
        "valid": False,
    }
    assert b"privateValue" not in invalid.stderr
    protected = subprocess.run(
        [*command, "--output", path], check=False, capture_output=True
    )
    assert protected.returncode == 2 and "privateValue" in path.read_text()


@pytest.mark.parametrize(
    "change",
    [
        "missing_store",
        "other_store",
        "stale_store",
        "no_digest",
        "empty",
        "last",
        "bad_version",
        "null_sections",
        "invalid_state",
        "tampered_run",
    ],
)
def test_missing_or_contradictory_verification_records_fail_closed(syntax, change):
    result = run_verification(SOURCE, attested())
    report = result.report
    if change == "missing_store":
        result.store = None
    elif change == "other_store":
        result.store.repository = "other"
    elif change == "stale_store":
        result.store.facts.clear()
    elif change == "no_digest":
        del report["context_digest"]
    elif change == "empty":
        report["attempts"] = []
    elif change == "last":
        report["attempts"][-1]["snapshot_matches"] = False
    elif change == "bad_version":
        report["version"] = "999"
    elif change == "null_sections":
        report["sections"] = None
    elif change == "invalid_state":
        report["sections"]["overview"] = []
    else:
        report["attempts"][-1]["executed_tests"] = False
    assert decide(policy_input(result)) == "REJECT"


def test_context_inside_source_cannot_be_trusted_via_link(tmp_path, syntax):
    dataset = shutil.copytree(ROOT, tmp_path / "fixtures")
    alias = dataset / "verification/reactor.json"
    untrusted = dataset / "analysis/reactor/source/.claim.json"
    untrusted.write_text(attested().model_dump_json())
    alias.unlink()
    alias.symlink_to(untrusted)
    report = evaluate_publication(dataset)
    row = next(item for item in report["cases"] if item["case_id"] == "reactor")
    assert row["decision"] == "REJECT"
    assert row["verification"]["issues"] == ["invalid_context"]


def test_executed_flag_requires_run_even_if_attempt_agrees(syntax):
    result = run_verification(SOURCE, load(ROOT / "verification/reactor.json", Context))
    result.report["attempts"][-1]["executed_tests"] = True
    result.report["executed_tests"] = True
    assert decide(policy_input(result)) == "REJECT"
