"""Compare the public outputs and binding of two full pipeline runs."""

import os
import shutil
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from reactor import SECTIONS, SOURCE, context

from proofreadme.publication_report import publication
from proofreadme.verification import run_verification
from proofreadme.verification.checks import sections

pytestmark = pytest.mark.usefixtures("pipeline_syntax")
API = "api/src/main/java/demo/web/Accounts.java"


def replace(path, old, new):
    text = path.read_text()
    assert text.count(old) == 1
    path.write_text(text.replace(old, new))


def complete(source):
    result = run_verification(source, context(source))
    assert publication(result) == {
        "input": {
            "sections": dict.fromkeys(SECTIONS, "PASS"),
            "snapshotMatches": True,
            "safetyPassed": True,
            "hasExecutedTests": True,
        },
        "decision": "COMPLETE",
    }, result.report
    return result


@pytest.fixture
def original():
    return complete(SOURCE)


@pytest.fixture
def source(tmp_path):
    return shutil.copytree(SOURCE, tmp_path / "reactor")


def compare(original, source, *changed):
    """A new tree must get fresh evidence even for unchanged visible claims."""
    result = complete(source)
    assert original.audit.snapshot != result.audit.snapshot
    assert {e.id for e in original.store.evidence}.isdisjoint(
        e.id for e in result.store.evidence
    )
    before = sections(original.files["README.md"])
    after = sections(result.files["README.md"])
    assert before.keys() == after.keys() == set(SECTIONS)
    assert {key for key in before if before[key] != after[key]} == set(changed)
    assert {**original.files, "README.md": result.files["README.md"]} == result.files
    return result, after


def test_test_scope_adds_no_badge_or_edge(original, source):
    replace(
        source / "api/pom.xml",
        "</dependencies>",
        """
      <dependency><groupId>org.example</groupId><artifactId>ledger-jobs</artifactId>
        <version>1.2.0</version><scope>test</scope></dependency>
      <dependency><groupId>jakarta.ws.rs</groupId><artifactId>jakarta.ws.rs-api</artifactId>
        <version>3.1.0</version><scope>test</scope></dependency>
    </dependencies>""",
    )
    result, _ = compare(original, source)
    assert len(result.audit.guidance.test_dependencies) == 3
    added = [
        f
        for f in result.store.facts
        if f.id not in {x.id for x in original.store.facts}
    ]
    assert {f.object for f in added} == {
        "jakarta.ws.rs:jakarta.ws.rs-api:3.1.0",
        "org.example:ledger-jobs:1.2.0",
        "batch",
    }
    assert all(f.usage == f.scope == "test" for f in added)
    assert {f.id for f in added} <= {
        e.fact_id for e in result.audit.excluded if e.reason == "out_of_scope"
    }
    for key, rows in result.audit.sections:
        assert [c.fact_id for c in rows] == [
            c.fact_id for c in getattr(original.audit.sections, key)
        ]


@settings(max_examples=8, deadline=None, derandomize=True)
@given(segment=st.text(alphabet="abcdef", min_size=1, max_size=8))
def test_route_replaced_in_both_sections(segment):
    original = complete(SOURCE)
    with TemporaryDirectory() as folder:
        source = shutil.copytree(SOURCE, Path(folder).resolve() / "reactor")
        replace(source / API, '"/accounts"', f'"/{segment}"')
        result, after = compare(original, source, "features", "overview")
        old, new = "GET /accounts/{id}", f"GET /{segment}/{{id}}"
        for key in ("features", "overview"):
            assert new in after[key]
        assert original.files["README.md"].count(old) == 2
        assert result.files["README.md"] == original.files["README.md"].replace(
            old, new
        )


@pytest.mark.parametrize(
    ("delete_job", "removed", "kept"),
    [
        (True, "reconcileAccounts", "checkAccount"),
        (False, "checkAccount", "reconcileAccounts"),
    ],
)
def test_remove_one_bean(original, source, delete_job, removed, kept):
    path = source / "batch/src/main/java/demo/jobs/Reconcile.java"
    header, job, step = path.read_text().split("    @Bean")
    path.write_text(header + "    @Bean" + (step if delete_job else job + "}\n"))
    changes = ("features", "overview") if delete_job else ("features",)
    result, after = compare(original, source, *changes)
    assert removed in original.files["README.md"]
    assert removed not in result.files["README.md"]
    features = sections(original.files["README.md"])["features"].splitlines()
    assert after["features"].splitlines() == [
        line for line in features if removed not in line
    ]
    assert kept in after["features"] and "demo.core.Account" in after["features"]
    if delete_job:
        assert kept in after["overview"] and "GET /accounts/{id}" in after["overview"]
    assert {f.object for f in result.store.facts if f.fact_type in {"job", "step"}} == {
        kept
    }


def test_comment_moves_locations_only(original, source):
    replace(source / API, "@RestController", "// unrelated\n@RestController")
    result, _ = compare(original, source, "features")
    assert [f.id for f in result.store.facts] == [f.id for f in original.store.facts]

    def line(store):
        return next(
            e.line for e in store.evidence if e.file == API and e.symbol == "find"
        )

    assert line(result.store) == line(original.store) + 1
    before = original.files["README.md"]
    old = f"{API}#L{line(original.store)}"
    assert before.count(old) == 1
    assert result.files["README.md"] == before.replace(
        old, f"{API}#L{line(result.store)}"
    )


def test_directory_enumeration_order(monkeypatch):
    scandir = os.scandir

    def run(reverse):
        observed = []

        @contextmanager
        def entries(fd):
            with scandir(fd) as stream:
                items = sorted(stream, key=lambda entry: entry.name, reverse=reverse)
                if len(items) > 1:
                    observed.append([item.name for item in items])
                yield iter(items)

        with monkeypatch.context() as patch:
            patch.setattr(os, "scandir", entries)
            result = complete(SOURCE)
        assert observed
        return result, observed[0]

    ascending, first = run(False)
    descending, second = run(True)
    assert first == second[::-1]
    assert ascending == descending


def test_move_maven_edge_without_moving_java_import(original, source):
    replace(
        source / "api/pom.xml",
        "<artifactId>ledger-core</artifactId>",
        "<artifactId>ledger-jobs</artifactId><version>1.2.0</version>",
    )
    _, after = compare(original, source, "architecture")
    diagram = after["architecture"]
    assert [s.strip() for s in diagram.splitlines() if "-->" in s] == [
        'm0["api"] -->|"Maven 依存 (compile)"| m1["batch"]',
        'm0["api"] -->|"Java import"| m2["common"]',
        'm1["batch"] -->|"Maven 依存 (compile) / Java import"| m2["common"]',
    ]
    assert [s for s in diagram.splitlines() if s.startswith("- ")] == [
        "- `api` から `batch` への Maven 依存 (compile)",
        "- `api` から `common` への Java import",
        "- `batch` から `common` への Maven 依存 (compile)、Java import",
    ]


@pytest.mark.parametrize("condition", ["profile", "environment"])
def test_old_run_invalid_when_target_changes(original, condition):
    ctx = original.context.model_copy(deep=True)
    for target in (ctx.target, ctx.source):
        setattr(target, condition, "changed")
    stale = run_verification(SOURCE, ctx)
    assert stale.report["issues"] == ["snapshot_mismatch"]
    assert not stale.files and not publication(stale)["input"]["snapshotMatches"]
    assert publication(stale)["decision"] == "REJECT"

    ctx.execution = None
    partial = run_verification(SOURCE, ctx)
    assert publication(partial)["decision"] == "PARTIAL"
    assert publication(partial)["input"]["sections"] == {
        **dict.fromkeys(SECTIONS, "PASS"),
        "build": "MISSING",
        "test": "MISSING",
    }
    assert "mvn -B verify" not in partial.files["README.md"]
    assert not partial.report["executed_tests"]
