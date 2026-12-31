import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from proofreadme.analysis import analyze
from proofreadme.analysis.evidence import EvidenceStore, fact_id
from proofreadme.generation import generate, save

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def test_samples_cannot_contain_or_be_inside_the_dataset(tmp_path):
    # The first case would save its files directly in the dataset root.
    dataset = shutil.copytree(FIXTURES, tmp_path / "api")
    before = set(tmp_path.rglob("*"))
    for output in (tmp_path, dataset, dataset / "samples"):
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "proofreadme",
                "evaluate-generation",
                "--dataset",
                dataset,
                "--samples-dir",
                output,
            ],
            capture_output=True,
            check=False,
        )
        assert result.returncode == 2
        assert set(tmp_path.rglob("*")) == before


def test_combining_marks_in_java_names_are_preserved(tmp_path):
    package = "Cafe\u0301"
    (tmp_path / "Example.java").write_text(
        f"package {package}; public class Example {{}}"
    )
    store = analyze(tmp_path)
    assert not store.unresolved
    _, files = generate(store)
    assert f"`{package}.Example`" in files["README.md"]


@pytest.mark.parametrize("package", ["\u0301bad", "a..b", "a\u202eb", "a`b", "a\nb"])
def test_malformed_java_qualified_names_are_rejected(package):
    store = analyze(FIXTURES / "evaluation/library/source")
    fact = next(f for f in store.facts if f.fact_type == "java_type")
    ref = next(e for e in store.evidence if e.id == fact.evidence_id)
    fact.object = f"{package}.{ref.symbol}"
    fact.id = fact_id(store.repository, fact, ref.file, ref.symbol)
    with pytest.raises(ValueError, match="invalid declaration"):
        generate(store)


def test_scope_limits_and_missing_evidence(tmp_path):
    audit, files = generate(analyze(tmp_path))
    assert len(audit.missing) == 7
    assert files["README.md"].count("未確認") == 7
    assert "```mermaid" not in files["README.md"]
    for index in reversed(range(7)):
        (tmp_path / f"Item{index}.java").write_text(f"public class Item{index} {{}}")
    for folder in ("target", "test", "sample"):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "Dummy.java").write_text("public class Dummy {}")
    audit, files = generate(analyze(tmp_path))
    text = files["README.md"]
    assert len(audit.sections.features) == 5
    assert text.index("Item0") < text.index("Item4")
    assert "Dummy" not in text
    assert sum(e.reason == "out_of_scope" for e in audit.excluded) == 3
    assert sum(e.reason == "feature_limit" for e in audit.excluded) == 2


@pytest.mark.parametrize(
    ("extra", "reason"),
    [
        ({}, "definition_only"),
        ({"exit_code": 1, "run_id": "r", "tests_run": 4}, "failed_run"),
        ({"exit_code": 0, "run_id": "r", "tests_run": 0}, "tests_not_verified"),
    ],
)
def test_command_gate(tmp_path, extra, reason):
    (tmp_path / "ci.json").write_text(
        json.dumps({"module": ".", "cwd": ".", "argv": ["mvn", "verify"], **extra})
    )
    from proofreadme.generation.selection import prepare

    store = analyze(tmp_path)
    assert reason in {e.reason for e in prepare(store).excluded}
    audit, files = generate(store)
    assert not audit.sections.build and not audit.sections.test
    if extra:
        assert "mvn" not in files["README.md"]
        assert "unverified_run" in {e.reason for e in audit.excluded}
    else:
        assert "設定上の手順" in files["README.md"]
        assert "\nmvn verify\n" in files["README.md"]
        assert not audit.guidance.executions


@pytest.mark.parametrize(
    "field", ["argv", "artifact", "cwd", "endpoint", "module", "repository"]
)
def test_recomputed_id_cannot_authorize_arbitrary_markup_or_commands(field):
    store = analyze(FIXTURES / "analysis/reactor/source")
    f = next(
        item
        for item in store.facts
        if item.fact_type == ("endpoint" if field == "endpoint" else "ci_run")
    )
    ref = next(e for e in store.evidence if e.id == f.evidence_id)
    value = "`\n![hiddenValue](https://example.org)"
    if field == "argv":
        f.command.argv.append("test; echo hiddenValue")
    elif field == "artifact":
        f.command.artifact = value
    elif field == "cwd":
        f.command.cwd = "batch"
    elif field == "endpoint":
        f.object = f"GET /{value}"
    elif field == "module":
        store.modules.append(value)
    else:
        store = analyze(FIXTURES / "analysis/reactor/source")
        store.repository = value
        with pytest.raises(ValueError):
            generate(store)
        return
    f.id = fact_id(store.repository, f, ref.file, ref.symbol)
    valid = EvidenceStore.model_validate_json(store.model_dump_json())
    with pytest.raises(ValueError):
        generate(valid)


def test_source_changes_outside_production_do_not_change_body(tmp_path):
    (tmp_path / "Foo.java").write_text("public interface Foo {}")
    before, files = generate(analyze(tmp_path))
    (tmp_path / "test").mkdir()
    (tmp_path / "test/FooTest.java").write_text("public class FooTest {}")
    (tmp_path / "Bad.java").write_text("public class Bad { /* hiddenValue")
    after, new = generate(analyze(tmp_path))
    assert files == new
    assert before.snapshot != after.snapshot
    assert after.unresolved_count == 1
    assert "hiddenValue" not in after.model_dump_json()


def test_no_partial_files_when_destination_conflicts(tmp_path):
    store = analyze(FIXTURES / "evaluation/library/source")
    audit, files = generate(store)
    folder = tmp_path / "out"
    folder.mkdir()
    (folder / "badges").symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError):
        save(folder, audit, files)
    assert not (folder / "README.md").exists()
    assert not (tmp_path / "java.svg").exists()


def test_steps_in_distinct_jobs_are_not_duplicates(tmp_path):
    folder = tmp_path / "META-INF/batch-jobs"
    folder.mkdir(parents=True)
    for job in ("daily", "weekly"):
        (folder / f"{job}.xml").write_text(
            f'<job xmlns="https://jakarta.ee/xml/ns/jakartaee" id="{job}"><step id="load"/></job>'
        )
    audit, files = generate(analyze(tmp_path))
    assert len(audit.sections.features) == 4
    for job in ("daily", "weekly"):
        assert f"Job `{job}` に Step `load`" in files["README.md"]


def test_mutated_store_is_rejected_before_render():
    store = analyze(FIXTURES / "evaluation/api/source")
    next(f for f in store.facts if f.fact_type == "endpoint").object = "POST /arbitrary"
    with pytest.raises(ValueError):
        generate(store)


@pytest.mark.parametrize(
    "change", ["snapshot", "evidence", "test_only", "budget", "ci"]
)
def test_render_rejects_out_of_scope_selections(change):
    from proofreadme.generation import render
    from proofreadme.generation.contract import Citation

    store = analyze(FIXTURES / "evaluation/api/source")
    audit, _ = generate(store)
    if change == "snapshot":
        audit.snapshot = "0" * 64
    elif change == "evidence":
        audit.sections.features[0].evidence_id = audit.sections.features[1].evidence_id
    elif change == "budget":
        audit.sections.features *= 3
    elif change == "ci":
        store = analyze(FIXTURES / "evaluation/batch/source")
        audit, _ = generate(store)
        run = next(f for f in store.facts if f.command)
        audit.sections.test.append(
            Citation(fact_id=run.id, evidence_id=run.evidence_id)
        )
    else:
        kafka = next(f for f in store.facts if f.scope == "test")
        audit.sections.badges.append(
            Citation(fact_id=kafka.id, evidence_id=kafka.evidence_id)
        )
    with pytest.raises(ValueError):
        render(store, audit)


@pytest.mark.parametrize("relation", ["depends_on", "imports"])
def test_recomputed_id_does_not_authorize_contradictory_edge(relation):
    store = analyze(FIXTURES / "analysis/reactor/source")
    edge = next(
        f
        for f in store.facts
        if f.relation == relation and f.subject == "api" and f.usage == "production"
    )
    ref = next(r for r in store.evidence if r.id == edge.evidence_id)
    edge.object = "batch"
    edge.id = fact_id(store.repository, edge, ref.file, ref.symbol)
    valid = EvidenceStore.model_validate_json(store.model_dump_json())
    with pytest.raises(ValueError):
        generate(valid)


@pytest.mark.parametrize(
    ("name", "kind", "field", "value"),
    [
        ("batch", "step", "subject", "anotherJob"),
        ("batch", "job", "object", "anotherJob"),
        ("library", "java_type", "object", "money.Other"),
    ],
)
def test_declaration_must_match_source_symbol_and_enclosing_job(
    name, kind, field, value
):
    store = analyze(FIXTURES / f"evaluation/{name}/source")
    fact = next(f for f in store.facts if f.fact_type == kind)
    ref = next(r for r in store.evidence if r.id == fact.evidence_id)
    setattr(fact, field, value)
    fact.id = fact_id(store.repository, fact, ref.file, ref.symbol)
    with pytest.raises(ValueError):
        generate(store)
