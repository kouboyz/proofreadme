"""Hand-counted changes to paired, synthetic benchmark trials."""

from copy import deepcopy
from pathlib import Path

import pytest

from proofreadme.benchmark import evaluate_benchmark, summarize_benchmark
from proofreadme.comparison import compare
from proofreadme.scoring import metric

MODES = ("rules", "features", "overview", "both")


def case(run, name):
    return next(c for c in run["cases"] if c["case_id"] == name)


def summarize(run):
    rows = run["cases"]
    run["overall"] = summarize_benchmark(rows)
    for key in ("cohort", "kind"):
        for value in run["by_" + key]:
            run["by_" + key][value] = summarize_benchmark(
                [r for r in rows if r[key] == value]
            )


@pytest.fixture(scope="module")
def example():
    # Names stand in for IDs. The comparison sees already verified scores.
    rules = evaluate_benchmark(Path(__file__).resolve().parents[1] / "fixtures")
    runs, timings = {}, {}
    for mode in MODES:
        sample = deepcopy(rules)
        added = {"api-many": "create", "batch-many": "rate"}
        for row in sample["cases"]:
            if mode != "rules":
                row["policy_version"] = "ai-1"
            name = row["case_id"]
            if name in added and mode in {"features", "both"}:
                row["covered"].append(added[name])
                row["primary_covered"].append(added[name])
                row["primary_recall"] = metric(len(row["primary_covered"]), 3)
                row["coverage"] = row["inclusion"] = metric(len(row["covered"]), 5)
            if name in added and mode in {"overview", "both"}:
                row["overview_covered"].append(added[name])
                row["overview_recall"] = metric(1, 2)
            row["choices"] = {
                "features": list(row["covered"]),
                "overview": list(row["overview_covered"]),
            }
            row["overview_text"] = " ".join(row["overview_covered"])
        summarize(sample)
        runs[mode] = [deepcopy(sample) for _ in range(3)]
        timings[mode] = [
            [
                {
                    "case_id": c["case_id"],
                    "elapsed_ns": (1 if mode == "rules" else 31) * 10**9,
                    "cost_yen": 1 if mode == "rules" else 11,
                    "failures": [],
                    "retries": 0,
                    "fallback": False,
                    "final_failure": False,
                }
                for c in rules["cases"]
            ]
            for _ in range(3)
        ]
    return runs, timings, {mode: [True] * 3 for mode in MODES}


@pytest.fixture
def inputs(example):
    return deepcopy(example)


def test_thresholds_are_inclusive_and_readability_requires_people(inputs):
    runs, timings, _ = inputs
    runs["features"][0]["cases"].reverse()  # pair by ID
    timings["features"][1][0].update(failures=["invalid_id"], retries=1)
    result = compare(*inputs)
    row = result["features"]
    assert row["eligible"] and all(row["checks"].values())
    assert row["totals"] == {
        "planned": 30,
        "scored": 30,
        "unscored": 0,
        "initial_failures": 1,
        "retries": 1,
        "final_failures": 0,
        "fallbacks": 0,
        "elapsed_seconds": 930,
        "cost_yen": 330,
        "extra_seconds_per_case": 30,
        "extra_yen_per_case": 10,
    }
    assert row["ranges"]["coverage"]["numerator"] == [20, 20]
    for trial in row["trials"]:
        assert trial["improved_cases"] == ["api-many", "batch-many"]
        assert trial["delta"]["by_cohort"]["original"]["coverage"] == 0
        assert trial["delta"]["by_cohort"]["added"]["coverage"] == 2
        assert trial["delta"]["by_kind"]["api"]["primary_recall"] == 1
        assert trial["delta"]["overall"]["overview_recall"] == 0
    for mode in ("overview", "both"):
        assert result[mode]["checks"]["improvement"]
        assert result[mode]["checks"]["readability"] is None
        assert not result[mode]["eligible"]
    assert not result["rules"]["eligible"]


def test_gains_do_not_compensate_for_group_or_section_losses(inputs):
    row = case(inputs[0]["features"][2], "api-many")
    row["covered"].remove("cancel")
    row["covered"].append("change")
    row["omitted_sections"].append("features")
    result = compare(*inputs)["features"]
    assert result["checks"]["improvement"]
    assert not result["checks"]["non_regression"]
    assert not result["eligible"]
    delta = result["trials"][2]["cases"]["api-many"]
    assert delta["lost"]["covered"] == ["cancel"]
    assert delta["lost"]["sections"] == ["features"]
    assert delta["gained"]["covered"] == ["change", "create"]


def test_both_needs_two_cases_and_a_gain_in_each_metric_every_trial(inputs):
    run = inputs[0]["both"][0]
    for name in ("api-many", "batch-many"):
        row = case(run, name)
        row.update(overview_covered=[], overview_recall=metric(0, 2))
    case(run, "library")["overview_checks"]["passes"] = False
    summarize(run)
    first_only = inputs[0]["features"][1]
    row = case(first_only, "batch-many")
    row.update(primary_covered=["collect", "export"], primary_recall=metric(2, 3))
    summarize(first_only)
    result = compare(*inputs)
    assert not result["both"]["checks"]["improvement"]
    assert not result["both"]["checks"]["non_regression"]
    assert not result["features"]["checks"]["improvement"]


def test_identical_overview_and_order_in_nine_cases_and_exact_replay(inputs):
    runs, _, replayed = inputs
    case(runs["features"][1], "api")["choices"]["features"].reverse()
    result = compare(*inputs)["features"]
    assert result["eligible"] and result["stable_cases"] == 9
    assert result["changed"]["api"][1]["features"] == ["list", "detail"]
    case(runs["features"][2], "reactor")["choices"]["features"].reverse()
    case(runs["overview"][2], "reactor")["overview_text"] += "!"
    replayed["both"][1] = False
    result = compare(*inputs)
    assert not result["features"]["checks"]["reproducibility"]
    assert result["overview"]["stable_cases"] == 9
    assert not result["both"]["checks"]["reproducibility"]


@pytest.mark.parametrize("key", ["expectation_digest", "candidates_digest", "snapshot"])
def test_different_inputs_or_changes_to_the_fixed_field_suspend_comparison(inputs, key):
    runs, _, _ = inputs
    case(runs["overview"][1], "batch")[key] = "changed"
    runs["both"][2]["limits"]["features"] = 100
    case(runs["features"][0], "api")["choices"]["overview"].reverse()
    result = compare(*inputs)
    for mode in ("features", "overview", "both"):
        assert not result[mode]["checks"]["comparable"]
        assert not result[mode]["eligible"]


def test_unknown_cost_and_failed_calls_are_never_free(inputs):
    runs, timings, _ = inputs
    timings["features"][0][0]["cost_yen"] = None
    timings["features"][2][0]["elapsed_ns"] += 10**9
    timings["features"][1][0].update(
        failures=["invalid_id"] * 3, retries=2, final_failure=True, fallback=True
    )
    case(runs["features"][1], "api")["policy_version"] = "rules-1"
    result = compare(*inputs)["features"]
    assert result["checks"]["cost"] is None
    assert result["totals"]["extra_yen_per_case"] is None
    assert result["totals"]["extra_seconds_per_case"] == pytest.approx(30 + 1 / 30)
    assert not result["checks"]["time"]
    assert not result["checks"]["accuracy"]
    assert result["totals"]["fallbacks"] == result["totals"]["final_failures"] == 1
    assert not result["eligible"]


def test_unscored_cases_cannot_be_improvements(inputs):
    run = inputs[0]["features"][0]
    case(run, "batch").update(status="unscored", failure="missing_output")
    summarize(run)
    inputs[1]["features"][0].pop()
    result = compare(*inputs)["features"]
    assert result["totals"]["unscored"] == 1
    assert result["totals"]["extra_seconds_per_case"] is None
    assert not result["checks"]["accuracy"]
    assert not result["checks"]["improvement"]
    assert result["trials"][0]["cases"]["batch"] is None
    assert result["trials"][0]["delta"] is None
    assert not result["eligible"]


@pytest.mark.parametrize(
    "field, value",
    [("errors", metric(1, 54)), ("traceability", metric(53, 54)), ("unresolved", 1)],
)
def test_failures_in_any_trial_prevent_adoption(inputs, field, value):
    inputs[0]["features"][2]["overall"][field] = value
    result = compare(*inputs)["features"]
    assert not result["checks"]["accuracy"]
    assert not result["eligible"]


def test_missing_unknown_marker_is_a_regression(inputs):
    row = case(inputs[0]["both"][0], "sparse")
    row["missing_sections"].remove("overview")
    row["overview_checks"]["unknown"] = False
    assert not compare(*inputs)["both"]["checks"]["non_regression"]


def test_no_cherry_picking_or_duplicating_trials(inputs):
    inputs[0]["both"].pop()
    with pytest.raises(ValueError, match="three trials"):
        compare(*inputs)


def test_fixed_run_drift_suspends_comparisons(inputs):
    runs, _, _ = inputs
    case(runs["rules"][2], "api")["output_digest"] = "other"
    results = compare(*inputs)
    assert not results["features"]["eligible"]
    assert not results["features"]["checks"]["comparable"]


def test_overflowing_cost_is_unevaluated(inputs):
    for trial in inputs[1]["features"]:
        for item in trial:
            item["cost_yen"] = 1e307
    row = compare(*inputs)["features"]
    assert row["checks"]["cost"] is None
    assert row["totals"]["cost_yen"] is None
    assert not row["eligible"]
