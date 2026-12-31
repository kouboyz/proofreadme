"""Hand counts for the independent benchmark, before running extraction or selection."""

import json
from pathlib import Path

from proofreadme.analysis_report import Gold, evaluate_analysis
from proofreadme.benchmark import evaluate_benchmark
from proofreadme.generation_report import GenerationManifest, evaluate_generation
from proofreadme.report import load

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
ADDED = FIXTURES / "benchmark"

# All these facts should be extractable. Each large case has five required
# groups but only room for one representative per group in an ideal selection.
# Facts, published facts, available sections, covered groups, missed groups.
ADDED_COUNTS = {
    "api-many": (23, 6, 4, ["cancel", "lookup"], ["change", "confirm", "create"]),
    "batch-many": (21, 5, 4, ["collect", "export", "import"], ["rate", "validate"]),
    "library-many": (
        30,
        5,
        4,
        ["address", "coordinates"],
        ["geocode", "match", "plan"],
    ),
    # Four routes plus the Job. The Job was already cited by badges and tree,
    # leaving eight distinct facts across all sections, including the import.
    "mixed-skew": (14, 8, 5, ["dispatch", "events", "lookup"], ["parcel", "register"]),
    "sparse": (2, 0, 0, [], []),
}

# Candidates, primary hits / targets, overview hits / targets, format.
# Distinct declarations from the same group count once for recall, even
# when the overview satisfies all format requirements.
PRIORITY_COUNTS = {
    "api": (2, (2, 2), (2, 2), (1, 1)),
    "batch": (2, (1, 1), (1, 1), (1, 1)),
    "library": (1, (1, 1), (1, 1), (1, 1)),
    "mixed": (3, (1, 2), (1, 2), (1, 1)),
    "reactor": (4, (2, 2), (2, 2), (1, 1)),
    "api-many": (20, (1, 3), (0, 2), (1, 1)),
    "batch-many": (21, (2, 3), (0, 2), (1, 1)),
    "library-many": (30, (0, 3), (0, 2), (1, 1)),
    "mixed-skew": (12, (1, 3), (1, 2), (1, 1)),
    "sparse": (0, (0, 0), (0, 0), (0, 0)),
}


def ratio(n, d):
    return {"numerator": n, "denominator": d, "rate": n / d if d else None}


def test_added_analysis_and_generation(tmp_path):
    analyzed = {r["case_id"]: r for r in evaluate_analysis(ADDED)["cases"]}
    report = evaluate_generation(ADDED, samples_dir=tmp_path)
    generated = {r["case_id"]: r for r in report["cases"]}
    assert analyzed.keys() == generated.keys() == ADDED_COUNTS.keys()
    for name, (facts, published, sections, covered, missed) in ADDED_COUNTS.items():
        source, output = analyzed[name], generated[name]
        required = len(covered) + len(missed)
        assert source["status"] == output["status"] == "scored"
        assert source["unresolved"] == source["fp"] == source["fn"] == 0
        assert source["tp"] == facts
        assert source["traceability"] == ratio(facts, facts)
        assert source["covered"] == sorted(covered + missed)
        assert source["coverage"] == ratio(required, required)
        assert output["errors"] == ratio(0, published)
        assert output["traceability"] == ratio(published, published)
        assert output["findings"] == output["missing_analysis"] == []
        assert output["sections"] == ratio(sections, sections)
        assert output["covered"] == covered
        assert output["missing_generation"] == missed
        assert (
            output["coverage"] == output["inclusion"] == ratio(len(covered), required)
        )

    assert generated["mixed-skew"]["module_coverage"] == ratio(2, 3)
    assert generated["sparse"]["module_coverage"] == ratio(0, 0)
    api = (tmp_path / "api-many/README.md").read_text()
    assert "DELETE /reservations/{id}" in api
    assert "DELETE /all" not in api and "ResetApi" not in api
    sparse = (tmp_path / "sparse/README.md").read_text()
    assert "提供機能は未確認です。" in sparse
    assert all(text not in sparse for text in ("PaymentApi", "/payments", "Spring MVC"))


def test_priorities_are_attainable_in_added_cases():
    priorities = json.loads((ADDED / "priorities.json").read_text())
    assert priorities.keys() == PRIORITY_COUNTS.keys()
    cases = load(ADDED / "generation/manifest.json", GenerationManifest).cases
    assert cases.keys() == ADDED_COUNTS.keys()
    for name, allowed in cases.items():
        gold = load(ADDED / f"analysis/{name}.json", Gold)
        priority = priorities[name]
        candidates = {f.id: f for f in gold.facts if f.id in allowed.features}
        assert len(candidates) == len(allowed.features) == PRIORITY_COUNTS[name][0]
        assert all(f.usage == "production" for f in candidates.values())
        groups = {f.feature for f in candidates.values() if f.feature}
        assert groups == set(gold.required_features)
        assert set(priority["overview"]) <= set(priority["primary"]) <= groups
        assert len(groups) <= 5 and len(priority["overview"]) <= 2


def test_fixed_selection_priorities():
    rows = {r["case_id"]: r for r in evaluate_benchmark(FIXTURES)["cases"]}
    assert rows.keys() == PRIORITY_COUNTS.keys()
    # The Phase 3.5 experiment still selects five routes with no Job.
    assert rows["mixed-skew"]["covered"] == ["events", "lookup"]
    assert rows["mixed-skew"]["errors"] == ratio(0, 9)
    for name, (candidates, primary, overview, form) in PRIORITY_COUNTS.items():
        row = rows[name]
        assert row["candidate_count"] == candidates
        assert row["primary_recall"] == ratio(*primary)
        assert row["overview_recall"] == ratio(*overview)
        assert row["overview_format"] == ratio(*form)
