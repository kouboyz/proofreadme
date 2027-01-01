import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from proofreadme.analysis import extract
from proofreadme.analysis.evidence import EvidenceStore
from proofreadme.analysis.scanner import scan
from proofreadme.analysis_report import Gold
from proofreadme.benchmark import (
    Priority,
    evaluate_benchmark,
    overview_checks,
    score_priorities,
)
from proofreadme.generation import Audit, generate_baseline, render
from proofreadme.generation.contract import Citation
from proofreadme.generation_report import GenerationManifest, score_sections
from proofreadme.report import InputError, load

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))


@pytest.fixture
def dataset(tmp_path):
    # Use the independent Phase 2 and 3 references, including two facts for one Job.
    root = tmp_path / "fixtures"
    allowed = json.loads((FIXTURES / "generation/manifest.json").read_text())["cases"]
    priorities = {}
    for base, name, groups in [
        (root, "api", ["list", "detail"]),
        (root / "benchmark", "batch", ["export"]),
    ]:
        write(
            base / "analysis/manifest.json",
            {
                "version": "1",
                "cases": [{"case_id": name, "kind": name, "dataset": "analysis"}],
            },
        )
        write(
            base / "generation/manifest.json",
            {"version": "1", "cases": {name: allowed[name]}},
        )
        shutil.copy(FIXTURES / f"analysis/{name}.json", base / "analysis")
        shutil.copytree(
            FIXTURES / f"evaluation/{name}/source", base / "analysis" / name / "source"
        )
        priorities[name] = {
            "primary": groups,
            "overview": groups,
            "rationale": "提供機能",
        }
    write(root / "benchmark/priorities.json", priorities)
    return root


def rewrite_api(samples, edit):
    api = samples / "api"
    store = load(api / "evidence.json", EvidenceStore)
    audit = load(api / "audit.json", Audit)
    edit(audit.sections)
    audit.missing = [key for key, items in audit.sections if not items]
    write(api / "audit.json", audit.model_dump())
    (api / "README.md").write_text(render(store, audit)["README.md"])


def test_hand_counted_cohorts():
    result = evaluate_benchmark(FIXTURES)
    original, added = (result["by_cohort"][cohort] for cohort in ("original", "added"))
    combined = result["overall"]
    assert combined["planned"] == combined["scored"] == 10
    assert combined["unscored"] == combined["unresolved"] == 0
    assert original["planned"] == added["planned"] == 5
    assert result["limits"] == {
        "features": 5,
        "overview": 2,
        "overview_characters": 120,
    }
    assert "naturalness" in result["not_evaluated"]
    for key, counts in {
        "errors": [(0, 29), (0, 25), (0, 54)],
        "traceability": [(29, 29), (25, 25), (54, 54)],
        "coverage": [(9, 10), (9, 20), (18, 30)],
        "inclusion": [(9, 9), (9, 20), (18, 29)],
        "primary_recall": [(7, 8), (4, 12), (11, 20)],
        "overview_recall": [(7, 8), (1, 8), (8, 16)],
        "overview_format": [(5, 5), (4, 4), (9, 9)],
    }.items():
        for group, (n, d) in zip((original, added, combined), counts, strict=True):
            assert group[key] == {"numerator": n, "denominator": d, "rate": n / d}
    sparse = next(row for row in result["cases"] if row["case_id"] == "sparse")
    assert sparse["overview_checks"]["unknown"]
    assert sparse["overview_checks"]["passes"] is None
    assert sparse["overview_format"]["rate"] is sparse["primary_recall"]["rate"] is None


def test_budgeted_alternative_can_include_facts_beyond_first_five():
    # Start at the frozen five-fact prefix. Only the scorer sees the alternative.
    root = FIXTURES / "benchmark"
    gold = load(root / "analysis/api-many.json", Gold)
    allowed = load(root / "generation/manifest.json", GenerationManifest).cases[
        "api-many"
    ]
    priority = Priority(
        primary=["create", "lookup", "confirm"],
        overview=["create", "lookup"],
        rationale="予約の作成と照会",
    )
    snapshot = scan(root / "analysis/api-many/source")
    store = extract(snapshot, "api-many")
    audit, _ = generate_baseline(store)
    choices = {
        f.object: Citation(fact_id=f.id, evidence_id=f.evidence_id)
        for f in store.facts
        if f.fact_type == "endpoint"
    }
    assert choices["POST /reservations"] not in audit.sections.features
    audit.sections.features = [
        choices[name]
        for name in [
            "POST /reservations",
            "GET /reservations",
            "POST /reservations/{id}/confirm",
            "PUT /reservations/{id}",
            "DELETE /reservations/{id}",
        ]
    ]
    audit.sections.overview = audit.sections.features[:2]
    result, overview = score_sections(gold, allowed, snapshot, store, audit)
    credit = score_priorities(priority, set(result["covered"]), overview)
    assert result["errors"]["rate"] == 0 and result["coverage"]["rate"] == 1
    assert credit["primary_recall"]["rate"] == credit["overview_recall"]["rate"] == 1
    audit.sections.features.append(choices["GET /reservations/{id}"])
    with pytest.raises(InputError, match="budget_exceeded"):
        score_sections(gold, allowed, snapshot, store, audit)
    audit.sections.features.clear()
    audit.sections.overview.clear()
    result, overview = score_sections(gold, allowed, snapshot, store, audit)
    empty = score_priorities(priority, set(result["covered"]), overview)
    assert empty["primary_recall"]["rate"] == empty["overview_recall"]["rate"] == 0


def test_primary_and_overview_are_scored_independently(dataset, tmp_path):
    samples = tmp_path / "generated"
    result = evaluate_benchmark(dataset, samples_dir=samples)
    api, batch = result["cases"]
    assert api["primary_covered"] == api["overview_covered"] == ["detail", "list"]
    assert batch["overview_covered"] == ["export"]
    assert batch["overview_format"]["rate"] == 1  # Job and Step are distinct.
    assert result["overall"]["overview_recall"] == {
        "numerator": 3,
        "denominator": 3,
        "rate": 1,
    }
    assert result["overall"]["candidate_count"] == 4

    def repeat(choices):
        choices.features = [choices.features[0]] * 2
        choices.overview = [choices.overview[1]] * 2

    rewrite_api(samples, repeat)
    report = evaluate_benchmark(dataset, from_dir=samples)
    row = report["cases"][0]
    assert row["primary_missing"] == row["missing_generation"] == ["detail"]
    assert row["overview_missing"] == ["list"]
    assert row["missing_analysis"] == []
    assert row["primary_recall"]["rate"] == row["overview_recall"]["rate"] == 0.5
    assert row["overview_format"]["rate"] == 0
    assert row["overview_checks"]["duplicate_fact"]
    assert row["errors"]["rate"] == 0
    assert row["selection_digest"] != api["selection_digest"]
    assert row["output_digest"] != api["output_digest"]
    assert row["candidates_digest"] == api["candidates_digest"]
    assert report["overall"]["primary_recall"]["rate"] == 2 / 3
    assert report["by_cohort"]["original"]["overview_recall"]["rate"] == 0.5
    assert report["by_cohort"]["added"]["overview_recall"]["rate"] == 1

    rewrite_api(samples, lambda sections: sections.overview.clear())
    # Removing the last use of "detail" without an exclusion invalidates the audit.
    assert (
        evaluate_benchmark(dataset, from_dir=samples)["cases"][0]["failure"]
        == "invalid_audit"
    )

    samples = tmp_path / "omission"
    evaluate_benchmark(dataset, samples_dir=samples)
    rewrite_api(samples, lambda sections: sections.overview.clear())
    result = evaluate_benchmark(dataset, from_dir=samples)["cases"][0]
    assert result["overview_recall"]["rate"] == result["overview_format"]["rate"] == 0
    assert result["overview_checks"]["unknown"]
    assert result["omitted_sections"] == ["overview"]
    assert result["primary_recall"]["rate"] == 1


@pytest.mark.parametrize(
    ("body", "passes"),
    [
        ("一つ。", True),
        ("一つ。二つ。", True),
        ("一つ。二つ。三つ。", False),
        ("同じ。 同じ。", False),
        ("文末なし", False),
        ("終わり。続き", False),
        ("。。", False),
        (" `" + "あ" * 119 + "`。 ", True),
        ("あ" * 120 + "。", False),
    ],
)
def test_overview_body_limits(body, passes):
    markdown = f"## 概要\n\n{body}\n\n## 主要機能\n\n- 例"
    checks = overview_checks(markdown, ["id"])
    assert checks["passes"] is passes


@pytest.mark.parametrize(
    ("body", "citations"),
    [("", ["id"]), ("提供機能は未確認です。", ["id"]), ("事実。", [])],
)
def test_body_and_audit_must_agree(body, citations):
    with pytest.raises(InputError, match="render_mismatch"):
        overview_checks(f"## 概要\n\n{body}\n\n## 主要機能\n", citations)


def test_missing_target_in_template_is_caught_even_when_rerender_matches(
    dataset, monkeypatch
):
    # Simulate a renderer defect shared by generation and replay.
    import importlib

    template = importlib.import_module("proofreadme.generation.render")
    monkeypatch.setattr(
        template, "overview", lambda facts, store: "機能を定義しています。"
    )
    result = evaluate_benchmark(dataset)
    assert result["overall"]["failures"] == {"render_mismatch": 2}
    assert all(r["overview_recall"] is None for r in result["cases"])


def test_wrong_section_gets_no_credit_even_with_valid_source(dataset, tmp_path):
    samples = tmp_path / "samples"
    evaluate_benchmark(dataset, samples_dir=samples)
    rewrite_api(
        samples, lambda sections: setattr(sections, "overview", [sections.badges[0]])
    )
    api = evaluate_benchmark(dataset, from_dir=samples)["cases"][0]
    assert [(item["reason"], item["section"]) for item in api["findings"]] == [
        ("wrong_section", "overview")
    ]
    assert api["errors"]["rate"] == 1 / 5
    assert api["traceability"]["rate"] == api["primary_recall"]["rate"] == 1
    assert api["overview_recall"]["rate"] == 0
    assert api["overview_format"]["rate"] == 1


def test_identical_endpoints_have_visible_module_specific_credit(dataset, tmp_path):
    cases = dataset / "analysis"
    source = cases / "api/source"
    source.rename(tmp_path / "original-api")
    facts = []
    for module in ("sales", "support"):
        file = f"{module}/src/main/java/Items.java"
        path = source / file
        path.parent.mkdir(parents=True)
        path.write_text(
            'import jakarta.ws.rs.*; @Path("/items") public interface Items { @GET String list(); }'
        )
        common = {"module": module, "usage": "production", "file": file}
        facts.extend(
            [
                dict(
                    common,
                    id=f"{module}-type",
                    fact_type="java_type",
                    subject=module,
                    relation="declares_interface",
                    object="Items",
                    symbol="Items",
                    technology="Java",
                ),
                dict(
                    common,
                    id=module,
                    feature=module,
                    fact_type="endpoint",
                    subject="Items",
                    relation="declares",
                    object="GET /items",
                    symbol="list",
                    technology="Jakarta REST",
                ),
            ]
        )
    write(
        cases / "api.json", {"required_features": ["sales", "support"], "facts": facts}
    )
    path = dataset / "generation/manifest.json"
    manifest = json.loads(path.read_text())
    manifest["cases"]["api"].update(
        features=["sales", "support"],
        badges=["sales", "sales-type"],
        tree=["sales-type", "support-type"],
    )
    write(path, manifest)
    path = dataset / "benchmark/priorities.json"
    priorities = json.loads(path.read_text())
    priorities["api"].update(primary=["sales", "support"], overview=["sales"])
    write(path, priorities)
    samples = tmp_path / "samples"
    evaluate_benchmark(dataset, samples_dir=samples)
    for index, (module, expected) in enumerate([("sales", ["sales"]), ("support", [])]):

        def select_one(sections, i=index):
            sections.overview = [sections.features[i]]

        rewrite_api(samples, select_one)
        row = evaluate_benchmark(dataset, from_dir=samples)["cases"][0]
        assert row["status"] == "scored" and row["errors"]["rate"] == 0
        assert row["overview_covered"] == expected
        text = (samples / "api/README.md").read_text()
        assert f"## 概要\n\n`{module}` で HTTP マッピング `GET /items`" in text


def test_overview_cannot_distinguish_xml_steps_without_their_jobs(tmp_path):
    evaluate_benchmark(FIXTURES, samples_dir=tmp_path)
    directory = tmp_path / "batch-many"
    store = load(directory / "evidence.json", EvidenceStore)
    audit = load(directory / "audit.json", Audit)
    choices = {
        (f.subject, f.object): Citation(fact_id=f.id, evidence_id=f.evidence_id)
        for f in store.facts
    }

    def score(*keys):
        audit.sections.overview = [choices[key] for key in keys]
        text = render(store, audit)["README.md"]
        (directory / "README.md").write_text(text)
        write(directory / "audit.json", audit.model_dump())
        report = evaluate_benchmark(FIXTURES, from_dir=tmp_path)
        row = next(r for r in report["cases"] if r["case_id"] == "batch-many")
        assert row["status"] == "scored" and row["errors"]["rate"] == 0
        assert row["overview_format"]["rate"] == 1
        return text, row["overview_covered"]

    export = ("exportInvoices", "readInvoices")
    validate = ("validateInvoices", "readInvoices")
    text, credit = score(export)
    other_text, other_credit = score(validate)
    assert text == other_text
    assert "Step `readInvoices` を定義しています。" in text
    assert credit == other_credit == []
    assert score(export, validate)[1] == []
    assert score((".", "exportInvoices"), export)[1] == ["export"]
    assert score(("exportInvoices", "writeInvoices"))[1] == ["export"]

    # The features section does print the parent of each step.
    root = FIXTURES / "benchmark"
    snapshot = scan(root / "analysis/batch-many/source")
    gold = load(root / "analysis/batch-many.json", Gold)
    allowed = load(root / "generation/manifest.json", GenerationManifest).cases[
        "batch-many"
    ]
    audit.sections.features = [choices[export], choices[validate]]
    audit.sections.overview = [choices[export]]
    result, groups = score_sections(gold, allowed, snapshot, store, audit)
    assert result["covered"] == ["export", "validate"] and groups == set()


def test_priority_labels_are_not_selector_inputs(dataset):
    first = evaluate_benchmark(dataset)
    path = dataset / "benchmark/priorities.json"
    values = json.loads(path.read_text())
    values["api"]["rationale"] = "これは採点専用"
    write(path, values)
    second = evaluate_benchmark(dataset)
    before = first["cases"][0].pop("expectation_digest")
    assert before != second["cases"][0].pop("expectation_digest")
    assert first == second
    values["api"].update(primary=["detail"], overview=[])
    write(path, values)
    third = evaluate_benchmark(dataset)["cases"][0]
    assert third["primary_covered"] == ["detail"]
    assert third["overview_recall"]["rate"] is None
    for key in [
        "evidence_digest",
        "candidates_digest",
        "selection_digest",
        "output_digest",
    ]:
        assert third[key] == second["cases"][0][key]


@pytest.mark.parametrize(
    "bad",
    [
        {"primary": ["other"], "overview": []},
        {"primary": ["list"], "overview": ["detail"]},
        {"primary": ["list", "list"]},
        {"overview": ["detail", "detail"]},
        {"rationale": " "},
        {"unexpected": True},
    ],
)
def test_invalid_priority_is_a_case_failure(dataset, bad):
    path = dataset / "benchmark/priorities.json"
    values = json.loads(path.read_text())
    values["api"].update(bad)
    write(path, values)
    result = evaluate_benchmark(dataset)
    assert result["overall"]["failures"] == {"invalid_priority": 1}
    assert result["overall"]["scored"] == 1
    assert result["cases"][0]["overview_recall"] is None
    assert result["by_kind"]["api"]["primary_recall"]["rate"] is None


@pytest.mark.parametrize(("primary", "overview"), [("abcdef", "ab"), ("abc", "abc")])
def test_budget_limits_on_reference(primary, overview):
    with pytest.raises(ValidationError):
        Priority(primary=list(primary), overview=list(overview), rationale="優先機能")


def test_missing_priority_retains_case_and_duplicate_case_rejects_manifest(dataset):
    path = dataset / "benchmark/priorities.json"
    values = json.loads(path.read_text())
    del values["api"]
    write(path, values)
    assert evaluate_benchmark(dataset)["overall"]["failures"] == {"missing_priority": 1}
    shutil.copy(dataset / "analysis/manifest.json", dataset / "benchmark/analysis")
    with pytest.raises(InputError, match="duplicate_case"):
        evaluate_benchmark(dataset)


def invoke(*args):
    return subprocess.run(
        [sys.executable, "-m", "proofreadme", "evaluate-benchmark", *args],
        capture_output=True,
        check=False,
    )


def test_cli_saved_inputs_reproducible_and_failures_retained(dataset, tmp_path):
    args = ["--dataset", dataset]
    samples = tmp_path / "generated"
    report = tmp_path / "result.json"
    first = invoke(*args, "--samples-dir", samples, "--output", report)
    assert first.returncode == 0
    saved = [*args, "--from-dir", samples]
    assert report.read_bytes() == invoke(*saved).stdout == invoke(*args).stdout
    assert invoke(*saved, "--output", samples / "api/audit.json").returncode == 2
    assert invoke(*args, "--samples-dir", dataset).returncode == 2
    assert invoke(*args, "--samples-dir", dataset.parent).returncode == 2

    (samples / "api/README.md").write_text("hiddenValue")
    (samples / "batch/audit.json").unlink()
    broken = invoke(*saved)
    assert broken.returncode == 1
    assert b"hiddenValue" not in broken.stdout + broken.stderr
    result = json.loads(broken.stdout)
    assert len(result["cases"]) == result["overall"]["unscored"] == 2
    assert result["overall"]["failures"] == {"render_mismatch": 1, "missing_output": 1}
    assert result["overall"]["overview_format"]["rate"] is None


def test_overview_distinguishes_a_pair_of_namesake_steps():
    from proofreadme.analysis import analyze
    from proofreadme.generation import select

    store = analyze(FIXTURES / "benchmark/analysis/batch-many/source", "batch-many")
    audit = select(store)
    by_job = {
        f.subject: Citation(fact_id=f.id, evidence_id=f.evidence_id)
        for f in store.facts
        if f.relation == "has_step" and f.object == "readInvoices"
    }
    for a, b in [
        ("exportInvoices", "validateInvoices"),
        ("validateInvoices", "exportInvoices"),
    ]:
        audit.sections.overview = [by_job[a], by_job[b]]
        text = (
            render(store, audit)["README.md"].split("## 概要\n\n")[1].split("\n\n")[0]
        )
        assert text.replace("\n", " ") == (
            f"Job `{a}` の Step `readInvoices` と Job `{b}` の Step `readInvoices` を定義しています。"
        )
