"""Expectations for per-section guidance, not CI frequency or publication."""

import json
import shutil
from pathlib import Path

import pytest
from reactor import SOURCE

from proofreadme.analysis import analyze
from proofreadme.feedback_commands import command_feedback
from proofreadme.generation import generate
from proofreadme.managed import Managed, sha, with_examples
from proofreadme.verification.checks import selection

SINGLE = Path("fixtures/guidance/single/source")


def test_source_ci_does_not_turn_one_reactor_command_into_three_runs():
    store = analyze(SOURCE)
    audit, _ = generate(store)
    assert command_feedback(store, audit) == {
        "build": {
            "source": "pom",
            "instructions": 1,
            "target_modules": 3,
            "omissions": {},
            "execution": "none",
        },
        "test": {
            "source": "pom",
            "instructions": 1,
            "target_modules": 1,
            "omissions": {},
            "execution": "none",
            "has_skips": False,
        },
    }
    audit.guidance = None
    assert command_feedback(store, audit) == {
        "build": {"source": "unknown"},
        "test": {"source": "unknown"},
    }


def test_definition_and_absent_test_sources_do_not_confirm_runs(tmp_path):
    repo = shutil.copytree(SINGLE, tmp_path / "repo")
    shutil.rmtree(repo / "src/test")
    (repo / "ci.json").write_text(
        json.dumps({"module": "imports", "cwd": ".", "argv": ["mvn", "-B", "verify"]})
    )
    store = analyze(repo)
    audit, _ = generate(store)
    report = command_feedback(store, audit)
    assert report["build"]["source"] == "definition"
    assert report["build"]["execution"] == "none"
    assert report["test"]["source"] == "none"
    assert report["test"]["instructions"] == report["test"]["target_modules"] == 0
    assert not report["test"]["omissions"]


def module(root, name, extra=""):
    repo = shutil.copytree(SINGLE, root / name)
    pom = repo / "pom.xml"
    pom.write_text(
        pom.read_text()
        .replace("imports", name)
        .replace("</project>", extra + "</project>")
    )
    return repo


def test_mixed_omissions_are_per_module_and_redacted(tmp_path):
    module(tmp_path, "hidden")
    for name in ("sensitive", "another"):
        repo = module(tmp_path, name)
        (repo / ".mvn").mkdir()
        (repo / ".mvn/maven.config").write_text("-DskipTests=true")
    store = analyze(tmp_path)
    audit, _ = generate(store)
    report = command_feedback(store, audit)
    for summary in report.values():
        assert summary["source"] == "pom"
        assert summary["target_modules"] == 1
        assert summary["omissions"] == {"extra_settings": 2}
    assert not any(
        value in json.dumps(report)
        for value in (
            "hidden",
            "sensitive",
            "another",
            "mvn",
            "skipTests",
            store.snapshot,
        )
    )


@pytest.mark.parametrize("documented", [False, True])
def test_example_is_one_example_and_does_not_report_suppressed_omissions(
    tmp_path, documented
):
    profile = """<profiles><profile><id>local</id>
        <activation><activeByDefault>true</activeByDefault></activation>
    </profile></profiles>"""
    repo = module(tmp_path, "private", profile)
    if documented:
        raw = b"```sh\nmvn clean package -P local\nmvn test\n```\n"
        (repo / "README.md").write_bytes(raw)
        spec = Managed(
            initialize=True, readme_sha256=sha(raw), managed_sha256=None, images={}
        )
        store = with_examples(repo, spec, analyze(repo))
    else:
        module(tmp_path, "second", profile)
        store = analyze(tmp_path)
    audit, files = generate(store)
    assert not audit.guidance.commands and "mvn" in files["README.md"]
    for summary in command_feedback(store, audit).values():
        assert summary["source"] == (
            "documented_example" if documented else "local_example"
        )
        assert summary["instructions"] == summary["target_modules"] == 1
        assert summary["omissions"] == {}
        assert summary["execution"] == "none"


@pytest.mark.parametrize(
    ("change", "build", "test", "skipped"),
    [
        ({}, "confirmed", "confirmed", False),
        ({"tests_run": 0, "tests_skipped": 2}, "confirmed", "zero_tests", True),
        ({"tests_skipped": 1}, "confirmed", "confirmed", True),
        ({"exit_code": 1}, "failed", "failed", False),
        ({"tests_run": None}, "confirmed", "unconfirmed", False),
        ({"artifact": None}, "unconfirmed", "confirmed", False),
    ],
)
def test_only_attested_applicable_results_are_confirmed(
    tmp_path, change, build, test, skipped
):
    repo = shutil.copytree(SOURCE, tmp_path / "repo")
    ci = repo / "ci.json"
    ci.write_text(json.dumps(json.loads(ci.read_bytes()) | change))
    store = analyze(repo)
    audit = selection(store, None, omit_run=False)
    report = command_feedback(store, audit)
    assert report["test"]["has_skips"] is skipped
    for section, outcome in (("build", build), ("test", test)):
        summary = report[section]
        assert summary["execution"] == outcome
        assert (summary["source"] == "execution") == (outcome == "confirmed")
        assert not summary["omissions"]
    assert "web-verify" not in str(report) and "ledger" not in str(report)


def test_skip_setting_is_not_an_execution_and_unknown_labels_do_not_escape(tmp_path):
    repo = module(tmp_path, "private")
    pom = repo / "pom.xml"
    pom.write_text(
        pom.read_text().replace(
            "</properties>", "<skipTests>true</skipTests></properties>"
        )
    )
    store = analyze(repo)
    audit, _ = generate(store)
    report = command_feedback(store, audit)
    assert report["test"] == {
        "source": "none",
        "instructions": 0,
        "target_modules": 0,
        "omissions": {"skipped": 1},
        "execution": "none",
        "has_skips": False,
    }
    audit.guidance.commands[0].origin = "private"
    store.lifecycles[0].reason = "private"
    assert "private" not in str(command_feedback(store, audit))


def test_missing_execution_citation_cannot_be_confirmed():
    store = analyze(SOURCE)
    audit = selection(store, None, omit_run=False)
    audit.guidance.executions[0].fact_id = "f_" + "0" * 64
    assert command_feedback(store, audit) == {
        "build": {"source": "unknown"},
        "test": {"source": "unknown"},
    }
