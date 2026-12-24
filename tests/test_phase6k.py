"""Offline audits of the published measurements, without loading any OSS archive."""

import json
from pathlib import Path

import pytest

from proofreadme.analysis.evidence import digest
from proofreadme.report import load
from tools.feature_experiment import Recording, experiment

ROOT = Path("docs/experiments/phase6k")
OSS = ROOT / "oss"
SYNTHETIC = ROOT / "synthetic"
SIZES = {"rest": 3, "batch": 6, "json": 24, "jsoup": 69, "guava": 601}


def read(path):
    return json.loads(path.read_bytes())


def test_saved_synthetic_selection_rebuilds_offline(tmp_path):
    output = tmp_path / "synthetic"
    report = experiment(output, recording=SYNTHETIC / "recording.json")
    for name, values in {
        "rules": [18, 18, 18],
        "diverse": [21, 21, 21],
        "staged": [22, 23, 22],
    }.items():
        assert [t["summary"]["coverage"][0] for t in report[name]["trials"]] == values
        assert not report[name]["eligible"]
        assert report[name]["replayed"] == [True] * 3

    def files(folder):
        return {
            f.relative_to(folder): f.read_bytes()
            for f in folder.rglob("*")
            if f.is_file()
        }

    assert files(output) == files(SYNTHETIC)


def test_saved_oss_reference_credit_and_publication():
    base = {r["key"]: r for r in read(ROOT.parent / "phase6j/comparison.json")["cases"]}
    expected = read(Path("fixtures/oss/features.json"))
    record = load(OSS / "recording.json", Recording)
    assert record.suite == "oss" and record.provider.adapter == "ollama"
    assert record.provider_check == "ok" and record.seeds == [11, 23, 47]
    assert {k: len(c.candidates) for k, c in record.catalog.items()} == SIZES
    reports = read(OSS / "comparison.json")
    for method, count, checked in (
        ("rules", 4, 39),
        ("diverse", 6, 44),
        ("staged", 10, 45),
    ):
        report = reports[method]
        assert not report["eligible"]
        assert report["checks"]["accuracy"] and report["checks"]["non_regression"]
        assert report["stable_cases"] == (3 if method == "staged" else 5)
        assert report["replayed"] == [True] * 3
        for trial, saved in zip(report["trials"], record.trials[method], strict=True):
            assert trial["summary"] == {
                "planned": 5,
                "scored": 5,
                "unscored": 0,
                "unchecked": 0,
                "untraced": 0,
                "unresolved": 461,
                "extraction": [12, 13],
                "errors": [0, checked],
                "coverage": [count, 13],
                "decisions": {"REJECT": 5},
            }
            for key, result in trial["results"].items():
                origin = base[key]
                plan = saved.cases[key].plan
                catalog = record.catalog[key]
                assert catalog.snapshot == origin["analysis"]["snapshot"]
                assert catalog.candidates_digest == digest(
                    [[c.fact_id, c.evidence_id] for c in catalog.candidates]
                )
                assert result["publication"]["issues"] == ["extraction_gap"]
                assert result["publication"]["decision"] == "REJECT"
                assert (
                    result["publication"]["syntax"]
                    == origin["verification"]["attempts"][0]["syntax"]
                )
                fixed = (ROOT.parent / "phase6j" / key / "README.md").read_text()
                current = (OSS / result["readme"]).read_text()
                if method == "rules":
                    assert (
                        current == fixed
                        and result["claims"] == origin["evaluation"]["claims"]
                    )
                before, features = current.split("## 主要機能\n")
                assert fixed.startswith(before) and fixed.endswith(
                    features.split("## ディレクトリ")[1]
                )
                features = features.split("## ディレクトリ")[0].strip().splitlines()
                selected = {
                    c["fact_id"]: c
                    for c in result["claims"]
                    if "features" in c["sections"]
                }
                assert len(selected) == len(features) == min(5, SIZES[key])
                assert result["selected"] == plan.selected == sorted(set(plan.selected))
                for index, line in zip(plan.selected, features, strict=True):
                    item = catalog.candidates[index - 1]
                    claim = selected[item.fact_id]
                    assert claim["evidence_id"] == item.evidence_id
                    assert (
                        claim["check"] == "supported" and f"`{claim['value']}`" in line
                    )
                # Independently read the frozen anchors and credited section.
                matches = sorted(
                    name
                    for name, _, value, path, _ in expected[key]
                    if any(
                        c["value"] == value and c["file"] == path
                        for c in selected.values()
                    )
                )
                assert matches == result["covered"]
                assert not trial["cases"][key]["lost"]


@pytest.mark.parametrize("suite", ["synthetic", "oss"])
def test_all_calls_accounted_for_and_no_reindexing(suite):
    folder = ROOT / suite
    record = load(folder / "recording.json", Recording)
    report = read(folder / "comparison.json")
    for method, trials in record.trials.items():
        calls = []
        for trial in trials:
            for key, obs in trial.cases.items():
                remaining = list(range(1, len(record.catalog[key].candidates) + 1))
                assert not obs.plan.fallback
                if method != "staged" or len(remaining) <= 5:
                    assert not obs.plan.calls
                    continue
                calls.extend(obs.plan.calls)
                for stage, survivors in enumerate(obs.plan.levels, 1):
                    batch = [c for c in obs.plan.calls if c.stage == stage]
                    assert [i for c in batch for i in c.offered] == remaining
                    for call in batch:
                        assert (
                            not call.error
                            and len(set(call.selected)) == len(call.selected) == 5
                        )
                        assert set(call.selected) <= set(call.offered)
                    remaining = sorted(i for call in batch for i in call.selected)
                    assert survivors == remaining
                assert remaining == obs.plan.selected
        totals = report[method]["totals"]
        assert len(calls) == totals["model_calls"]
        assert sum(c.prompt_tokens for c in calls) == totals["prompt_tokens"]
        assert sum(c.output_tokens for c in calls) == totals["output_tokens"]
        assert totals["cost_yen"] is None
        assert (
            totals["initial_failures"]
            == totals["retries"]
            == totals["fallbacks"]
            == totals["final_failures"]
            == 0
        )


@pytest.mark.parametrize("field", ["extraction", "expectation_digest"])
def test_changed_reference_invalidates_same_seed_pairs(field):
    from tools.feature_scores import compare_oss

    report = read(OSS / "comparison.json")
    runs = {k: [t["results"] for t in v["trials"]] for k, v in report.items()}
    runs["rules"][1]["rest"][field] = [0, 1] if field == "extraction" else "0" * 64
    results = compare_oss(
        runs, {k: [[]] * 3 for k in runs}, {k: [True] * 3 for k in runs}
    )
    for result in results.values():
        assert not result["checks"]["comparable"]
        assert result["trials"][1]["cases"]["rest"] is None
