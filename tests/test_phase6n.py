"""Offline validation of the independently measured Phase 6n files."""

import json
from pathlib import Path

import pytest

from proofreadme.experiment import sha
from proofreadme.generation import json_text
from proofreadme.report import load
from tools.feature_experiment import Recording, experiment

ROOT = Path("docs/experiments/phase6n")
VARIANTS = ("job_balance", "read_balance", "update_balance")
METHODS = ("rules", "staged", "protect_one", "library_roles", *VARIANTS)


def read(path):
    return json.loads(path.read_bytes())


def tree(root):
    return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}


@pytest.mark.parametrize("suite", ["synthetic", "known", "holdout"])
def test_offline_byte_replay(suite, tmp_path):
    src = ROOT / suite
    copy = tmp_path / "copy"
    experiment(
        copy,
        recording=src / "recording.json",
        controls=None if suite == "synthetic" else suite,
    )
    assert tree(copy) == tree(src)


@pytest.mark.parametrize(
    ("suite", "planned"),
    [("synthetic", 210), ("oss", 105), ("known", 84), ("holdout", 336)],
)
def test_independent_schedule_and_claims(suite, planned):
    src = ROOT / suite
    record = load(src / "recording.json", Recording)
    report = read(src / "comparison.json")
    earlier = ROOT.parent / "phase6m"
    old = read(earlier / "synthetic/recording.json")
    assert (
        record.provider.model_dump() == old["provider"]
        and record.provider_check == "ok"
    )
    assert (
        record.version == "features-4"
        and record.seeds == [11, 23, 47]
        and record.suite == suite
    )
    if suite in ("synthetic", "oss"):
        assert (
            record.catalog
            == load(earlier / suite / "recording.json", Recording).catalog
        )
        assert tree(src / "rules") == tree(earlier / suite / "rules")
    assert set(record.trials) == set(report) == set(METHODS)
    starts = []
    for i in range(3):
        for method in METHODS:
            obs = record.trials[method][i].cases
            assert obs.keys() == record.catalog.keys()
            starts.extend(sorted(o.started_at for o in obs.values()))
    assert len(set(starts)) == planned and starts == sorted(starts)
    assert sum(it["totals"]["scored"] for it in report.values()) == planned
    for method in METHODS:
        item = report[method]
        totals = item["totals"]
        assert item["replayed"] == [True] * 3 and not item["eligible"]
        assert totals["cost_yen"] is None and totals["unscored"] == 0
        calls = []
        for i, t in enumerate(item["trials"]):
            s = t["summary"]
            assert s["errors"][0] == s["untraced"] == s["unchecked"] == 0
            saved = record.trials[method][i]
            if suite != "synthetic":
                assert (
                    sha(json_text({"score": None, "results": t["results"]}))
                    == saved.score_sha256
                )
            if suite == "oss":
                assert s["decisions"] == {"REJECT": 5}
            for key, obs in saved.cases.items():
                row = t["results"][key]
                p = obs.plan
                n = len(record.catalog[key].candidates)
                assert p.selected == sorted(set(p.selected)) == row["selected"]
                assert len(p.selected) == min(5, n)
                assert not p.fallback
                calls.extend(p.calls)
                assert (src / row["readme"]).is_file()
                if n <= 5 or method == "rules":
                    assert not (p.calls or p.balance)
                if method in VARIANTS:
                    ref = report["library_roles"]["trials"][i]["results"][key]
                    fixed = ref["fixed_e3"][method]
                    assert fixed["before"] == ref["selected"]
                    if row["balance"]["before"] == fixed["before"]:
                        assert fixed == row["balance"]
                    if n > 5:
                        assert p.selected == p.levels[-1]
                        assert p.balance.before == row["balance"]["before"]
                        before = set(p.balance.before)
                        assert len(before) == 5
                        for step in p.balance.steps:
                            if step.status == "applied":
                                assert (
                                    step.removed in before and step.added not in before
                                )
                                assert step.removed not in {s.id for s in p.protected}
                                assert set(step.witnesses) <= before
                                before.remove(step.removed)
                                before.add(step.added)
                        assert sorted(before) == p.selected
        assert len(calls) == totals["model_calls"]
        assert sum(c.prompt_tokens for c in calls) == totals["prompt_tokens"]
        assert sum(c.output_tokens for c in calls) == totals["output_tokens"]


def test_e3_synthetic_baseline_keeps_its_primary_and_required_groups():
    report = read(ROOT / "synthetic/comparison.json")
    for method in VARIANTS:
        assert report[method]["stable_cases"] == 10
        for trial in report[method]["trials"]:
            assert trial["summary"]["coverage"] == [27, 30]
            assert trial["summary"]["primary"] == [19, 20]
            assert trial["balance"]["exchanges"] == trial["fixed_e3"]["exchanges"] == 0
            for pair in trial["vs_library_roles"].values():
                assert not pair["lost"] and not pair["lost_primary"]


def test_known_exchanges_account_for_the_increment_in_all_three_trials():
    report = read(ROOT / "known/comparison.json")
    for i in range(3):
        src = report["library_roles"]["trials"][i]
        assert src["summary"]["coverage"] == [15, 19]
        for j, name in enumerate(VARIANTS, 1):
            t = report[name]["trials"][i]
            assert t["summary"]["coverage"] == [15 + j, 19]
            assert t["balance"] == t["fixed_e3"]
            assert t["balance"]["exchanges"] == t["balance"]["gained"] == j
            assert t["balance"]["lost"] == 0
            assert t["vs_library_roles"]["tickets"]["gained"] == (
                ["notification", "severity"] if j == 3 else ["notification"]
            )
            assert t["vs_library_roles"]["buoys"]["gained"] == (
                ["calibration"] if j >= 2 else []
            )
        assert t["results"]["buoys"]["missing"] == ["relocation"]
    assert all(report["update_balance"]["goals"].values())
    assert report["update_balance"]["stretch"] is False


def test_oss_preserves_step_but_fails_order_goal():
    report = read(ROOT / "oss/comparison.json")
    for method in ("library_roles", *VARIANTS):
        item = report[method]
        assert item["stable_cases"] == 4 and set(item["changed"]) == {"guava"}
        assert not item["goals"]["stable"]
        for trial in item["trials"]:
            assert trial["summary"]["coverage"] == [10, 13]
            assert trial["results"]["batch"]["covered"] == ["import-job", "import-step"]
            assert trial["vs_protect_one"]["batch"]["gained"] == ["import-step"]
            assert [
                (s["count"], s["groups"]) for s in trial["results"]["guava"]["stages"]
            ] == [
                (601, ["cache", "collection", "concurrency"]),
                (175, ["cache", "collection"]),
                (60, ["collection"]),
                (20, ["collection"]),
                (5, ["collection"]),
            ]
            if method in VARIANTS:
                assert (
                    trial["balance"]["exchanges"] == trial["fixed_e3"]["exchanges"] == 0
                )


def test_holdout_gain_is_not_an_exchange():
    report = read(ROOT / "holdout/comparison.json")
    for name in VARIANTS:
        item = report[name]
        assert item["goals"]["improvement"] is None and item["goals"]["stable"]
        for t in item["trials"]:
            assert t["summary"]["coverage"] == [52, 71]
            assert t["summary"]["primary"] == [28, 40]
            assert t["balance"]["exchanges"] == t["fixed_e3"]["exchanges"] == 0
            assert t["opportunities"] == 0
            assert t["improved_over_e3"] == (["mixed-02"] if t["seed"] == 11 else [])
            assert all(not pair["lost"] for pair in t["vs_library_roles"].values())
            assert sum(len(pair["lost"]) for pair in t["vs_rules"].values()) == 8
            assert (
                sum(len(pair["lost_primary"]) for pair in t["vs_rules"].values()) == 7
            )
