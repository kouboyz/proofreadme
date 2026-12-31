import json
import shutil
from pathlib import Path

import pytest

from proofreadme.analysis import extract
from proofreadme.analysis.scanner import scan
from proofreadme.analysis_report import Gold
from proofreadme.generation import generate_baseline
from proofreadme.generation.contract import Citation
from proofreadme.generation_report import (
    GenerationManifest,
    evaluate_generation,
    generate_fixture,
    score_generation,
)
from proofreadme.report import load

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def case(name="api"):
    snapshot = scan(FIXTURES / f"evaluation/{name}/source")
    store = extract(snapshot, name)
    audit, _ = generate_fixture(store)
    gold = load(FIXTURES / f"analysis/{name}.json", Gold)
    allowed = load(FIXTURES / "generation/manifest.json", GenerationManifest).cases[
        name
    ]
    return gold, allowed, snapshot, store, audit


def test_missing_generation_is_not_missing_analysis():
    inputs = case()
    audit = inputs[-1]
    audit.sections.features.pop()
    result = score_generation(*inputs)
    assert result["missing_analysis"] == []
    assert result["missing_generation"] == ["detail"]
    assert result["inclusion"]["rate"] == result["coverage"]["rate"] == 0.5
    assert result["errors"]["numerator"] == 0
    for _, items in audit.sections:
        items.clear()
    result = score_generation(*inputs)
    assert result["coverage"]["rate"] == 0
    assert result["errors"]["rate"] is result["traceability"]["rate"] is None
    assert result["missing_generation"] == ["detail", "list"]


def test_duplicate_and_faulty_citations():
    inputs = case()
    store, audit = inputs[-2:]
    features = audit.sections.features
    features.append(features[0])
    assert score_generation(*inputs)["errors"]["denominator"] == 5
    kafka = next(f for f in store.facts if f.scope == "test")
    audit.sections.badges.append(
        Citation(fact_id=kafka.id, evidence_id=kafka.evidence_id)
    )
    features[0].evidence_id = features[1].evidence_id
    result = score_generation(*inputs)
    assert result["errors"]["numerator"] == 2
    assert result["traceability"] == {"numerator": 5, "denominator": 6, "rate": 5 / 6}
    assert result["missing_generation"] == ["list"]
    assert result["findings"] == sorted(
        [
            {"id": kafka.id, "section": "badges", "reason": "wrong_section"},
            {
                "id": features[0].fact_id,
                "section": "features",
                "reason": "evidence_mismatch",
            },
        ],
        key=lambda r: r["id"],
    )


def test_wrong_edge_and_unknown_fact():
    inputs = case("mixed")
    store, audit = inputs[-2:]
    edge = next(f for f in store.facts if f.relation == "imports")
    edge.subject, edge.object = edge.object, edge.subject
    audit.sections.features.append(
        Citation(fact_id="f_" + "a" * 64, evidence_id=edge.evidence_id)
    )
    result = score_generation(*inputs)
    assert result["errors"]["numerator"] == 2
    assert {r["reason"] for r in result["findings"]} == {
        "fact_mismatch",
        "unknown_fact",
    }
    assert result["traceability"]["rate"] == 7 / 8
    assert result["missing_analysis"] == ["export"]


def test_invalid_record_and_absent_source(tmp_path):
    data = shutil.copytree(FIXTURES, tmp_path / "fixtures")
    (data / "analysis/reactor.json").write_text("{")
    (data / "evaluation/batch/source").rename(tmp_path / "offline")
    result = evaluate_generation(data)
    assert result["overall"]["failures"] == {"invalid_gold": 1, "unreadable_source": 1}
    assert len(result["cases"]) == 5 and result["overall"]["scored"] == 3
    assert sum(row["module_coverage"] is None for row in result["cases"]) == 2


@pytest.mark.parametrize("field", ["missing", "excluded", "unresolved_count"])
def test_saved_audit_accounting(tmp_path, field):
    evaluate_generation(FIXTURES, samples_dir=tmp_path)
    path = tmp_path / "api/audit.json"
    audit = json.loads(path.read_text())
    audit[field] = 1 if field == "unresolved_count" else []
    path.write_text(json.dumps(audit))
    result = evaluate_generation(FIXTURES, from_dir=tmp_path)
    assert result["overall"]["failures"] == {"invalid_audit": 1}


def test_broken_render_must_not_score(monkeypatch):
    import proofreadme.generation_report as report

    def broken(store):
        audit, files = generate_fixture(store)
        files["README.md"] = files["README.md"].replace("GET /entries", "POST /entries")
        return audit, files

    monkeypatch.setattr(report, "generate_fixture", broken)
    result = report.evaluate_generation(FIXTURES)
    assert result["overall"]["failures"] == {"render_mismatch": 2}
    assert result["overall"]["scored"] == 3


def test_saved_exclusion_reason_is_consistent(tmp_path):
    evaluate_generation(FIXTURES, samples_dir=tmp_path)
    path = tmp_path / "api/audit.json"
    audit = json.loads(path.read_text())
    audit["excluded"][0]["reason"] = "failed_run"
    path.write_text(json.dumps(audit))
    assert evaluate_generation(FIXTURES, from_dir=tmp_path)["overall"]["failures"] == {
        "invalid_audit": 1
    }


def test_bad_overview_does_not_erase_correct_feature():
    inputs = case()
    items = inputs[-1].sections.overview
    items[0].evidence_id = items[1].evidence_id
    result = score_generation(*inputs)
    assert result["errors"]["numerator"] == 1
    assert result["missing_generation"] == []
    assert result["inclusion"]["rate"] == 1
    assert result["findings"] == [
        {"id": items[0].fact_id, "section": "overview", "reason": "evidence_mismatch"}
    ]


def test_eligible_sections_and_omitted_test():
    gold, allowed, snapshot, store, audit = case()
    base = score_generation(gold, allowed, snapshot, store, audit)
    assert base["unavailable_sections"] == ["architecture", "build", "test"]
    audit.sections.tree = []
    omitted = score_generation(gold, allowed, snapshot, store, audit)
    assert omitted["omitted_sections"] == ["tree"]
    assert omitted["coverage"]["rate"] == 1
    result = evaluate_generation(FIXTURES)
    assert result["overall"]["sections"] == {
        "numerator": 25,
        "denominator": 25,
        "rate": 1,
    }
    assert result["overall"]["module_coverage"] == {
        "numerator": 9,
        "denominator": 9,
        "rate": 1,
    }
    assert result["overall"]["coverage"] == {
        "numerator": 9,
        "denominator": 10,
        "rate": 0.9,
    }
    assert result["overall"]["by_section"]["test"] == {
        "numerator": 1,
        "denominator": 1,
        "rate": 1,
    }


def test_late_module_under_five_item_limit(tmp_path):
    # Standalone stress case. A later public record in module b is required by the reference.
    for module, names in (("a", "ABCDE"), ("b", "Z")):
        directory = tmp_path / module / "src/main/java"
        directory.mkdir(parents=True)
        for name in names:
            (directory / f"{name}.java").write_text(
                f"public record {name}(long value) {{}}"
            )
    gold = Gold.model_validate(
        {
            "required_features": ["last"],
            "facts": [
                {
                    "id": name.lower(),
                    "module": module,
                    "usage": "production",
                    "fact_type": "java_type",
                    "subject": module,
                    "relation": "declares_record",
                    "object": name,
                    "feature": "last" if name == "Z" else None,
                    "file": f"{module}/src/main/java/{name}.java",
                    "symbol": name,
                    "technology": "Java",
                }
                for module, names in (("a", "ABCDE"), ("b", "Z"))
                for name in names
            ],
        }
    )
    from proofreadme.generation_report import Allowed

    allowed = Allowed(
        badges=["a"],
        features=list("abcdez"),
        tree=["a", "z"],
        architecture=[],
        build=[],
        test=[],
    )
    snapshot = scan(tmp_path)
    store = extract(snapshot)
    baseline, _ = generate_baseline(store)
    result = score_generation(gold, allowed, snapshot, store, baseline)
    assert result["missing_analysis"] == [] and result["missing_generation"] == ["last"]
    assert result["inclusion"]["rate"] == 0 and result["errors"]["rate"] == 0
    audit, _ = generate_fixture(store)
    result = score_generation(gold, allowed, snapshot, store, audit)
    assert result["missing_analysis"] == result["missing_generation"] == []
    assert result["coverage"] == {"numerator": 1, "denominator": 1, "rate": 1}
    assert result["errors"]["rate"] == 0
    assert audit.module_coverage.model_dump() == {
        "numerator": 2,
        "denominator": 2,
        "rate": 1,
    }


def test_invalid_selection_preserves_findings(tmp_path):
    evaluate_generation(FIXTURES, samples_dir=tmp_path)
    path = tmp_path / "api/audit.json"
    audit = json.loads(path.read_text())
    item = audit["sections"]["overview"][0]
    item["fact_id"] = "f_" + "a" * 64
    path.write_text(json.dumps(audit))
    result = evaluate_generation(FIXTURES, from_dir=tmp_path)
    row = next(r for r in result["cases"] if r["case_id"] == "api")
    assert row["failure"] == "invalid_selection"
    assert row["findings"] == [
        {"id": item["fact_id"], "reason": "unknown_fact", "section": "overview"}
    ]


def test_recheck_standalone_output_without_local_store_copy(tmp_path):
    first = evaluate_generation(FIXTURES, samples_dir=tmp_path)
    (tmp_path / "reactor/evidence.json").unlink()
    assert first == evaluate_generation(FIXTURES, from_dir=tmp_path)


def test_legacy_generation_rejected_even_when_single_module_text_matches(tmp_path):
    evaluate_generation(FIXTURES, samples_dir=tmp_path)
    store = case("library")[-2]
    legacy, files = generate_baseline(store)
    directory = tmp_path / "library"
    assert (directory / "README.md").read_text() == files["README.md"]
    (directory / "audit.json").write_text(legacy.model_dump_json())
    report = evaluate_generation(FIXTURES, from_dir=tmp_path)
    assert report["overall"]["failures"] == {"invalid_audit": 1}
    assert report["overall"]["scored"] == 4
