"""Audit the measured plans, pinned inputs and previews without running a model."""

import json
from pathlib import Path

import pytest

from proofreadme.generation import json_text
from proofreadme.report import load
from tools.feature_experiment import Recording, experiment

ROOT = Path("docs/experiments/phase6l")
METHODS = ("rules", "diverse", "staged", "protect_one", "protect_two")


def read(path):
    return json.loads(path.read_bytes())


def test_saved_synthetic_byte_replay_and_case_losses(tmp_path):
    source = ROOT / "synthetic"
    dest = tmp_path / "replay"
    report = experiment(dest, recording=source / "recording.json")
    assert {
        p.relative_to(source): p.read_bytes() for p in source.rglob("*") if p.is_file()
    } == {p.relative_to(dest): p.read_bytes() for p in dest.rglob("*") if p.is_file()}
    for name, coverage, primary in (("protect_one", 24, 16), ("protect_two", 23, 15)):
        item = report[name]
        assert item["checks"]["non_regression"] and not item["goals"]["primary"]
        assert item["stable_cases"] == 10
        for trial in item["trials"]:
            assert trial["summary"]["coverage"] == [coverage, 30]
            assert trial["summary"]["primary"] == [primary, 20]
            assert trial["protection"]["gained_over_staged"] == 3
            assert all(not pair["lost"] for pair in trial["vs_rules"].values())
            gains = {
                k: v["gained"] for k, v in trial["vs_staged"].items() if v["gained"]
            }
            assert gains == {
                "api-many": ["cancel"],
                "library-many": ["address"],
                "mixed-skew": ["events"],
            }


@pytest.mark.parametrize(("suite", "planned"), [("oss", 75), ("synthetic", 150)])
def test_measured_inputs_order_and_calls(suite, planned):
    source = ROOT / suite
    record = load(source / "recording.json", Recording)
    earlier = load(ROOT.parent / "phase6k" / suite / "recording.json", Recording)
    assert record.version == "features-2" and record.seeds == [11, 23, 47]
    assert record.catalog == earlier.catalog and record.provider == earlier.provider
    assert (
        record.provider_check == "ok" and record.provider.model == "qwen4:35b-a3b-nvfp4"
    )
    report = read(source / "comparison.json")
    assert set(report) == set(record.trials) == set(METHODS)
    assert sum(item["totals"]["scored"] for item in report.values()) == planned
    started = []
    for index in range(3):
        for name in METHODS:
            cases = record.trials[name][index].cases
            assert cases.keys() == record.catalog.keys()
            started.extend(sorted(o.started_at for o in cases.values()))
    assert len(set(started)) == planned and started == sorted(started)
    for name in METHODS:
        item = report[name]
        assert item["replayed"] == [True] * 3 and not item["eligible"]
        totals = item["totals"]
        assert totals["cost_yen"] is None and totals["unscored"] == 0
        calls = []
        for saved, trial in zip(record.trials[name], item["trials"], strict=True):
            assert trial["summary"]["errors"][0] == 0
            for key, obs in saved.cases.items():
                row = trial["results"][key]
                n = len(record.catalog[key].candidates)
                plan = obs.plan
                assert plan.fallback is None
                assert plan.selected == row["selected"] == sorted(set(plan.selected))
                assert len(plan.selected) == min(n, 5)
                reserved = {s.id for s in plan.protected}
                assert len(reserved) == len(plan.protected)
                assert len(reserved) <= {"protect_one": 1, "protect_two": 2}.get(
                    name, 0
                )
                assert reserved <= set(plan.selected)
                if n <= 5 or name in ("rules", "diverse"):
                    assert not plan.calls and not reserved
                    continue
                active = set(range(1, n + 1)) - reserved
                for level, ids in enumerate(plan.levels, 1):
                    batch = [c for c in plan.calls if c.stage == level]
                    offered = [i for c in batch for i in c.offered]
                    assert len(offered) == len(set(offered)) and set(offered) <= active
                    # Small groups pass through without a request.
                    active -= set(offered)
                    budget = 5 - len(reserved) if level == len(plan.levels) else 5
                    for call in batch:
                        assert call.error is None
                        assert len(call.selected) == len(set(call.selected)) == budget
                        assert set(call.selected) <= set(call.offered)
                        active.update(call.selected)
                    calls.extend(batch)
                    assert ids == sorted(active | reserved)
                    assert row["stages"][level]["count"] == len(ids)
                assert plan.levels[-1] == plan.selected
        assert totals["model_calls"] == len(calls)
        assert totals["output_tokens"] == sum(c.output_tokens for c in calls)
        assert totals["prompt_tokens"] == sum(c.prompt_tokens for c in calls)


def test_oss_saved_diagnostic_previews_and_reference():
    from proofreadme.experiment import sha

    source = ROOT / "oss"
    record = load(source / "recording.json", Recording)
    gold = read(Path("fixtures/oss/features.json"))
    for method, item in read(source / "comparison.json").items():
        for saved, trial in zip(record.trials[method], item["trials"], strict=True):
            assert saved.score_sha256 == sha(
                json_text({"score": None, "results": trial["results"]})
            )
            assert trial["summary"]["decisions"] == {"REJECT": 5}
            for key, row in trial["results"].items():
                text = (source / row["readme"]).read_text()
                fixed = (ROOT.parent / "phase6j" / key / "README.md").read_text()
                head, rest = text.split("## 主要機能\n")
                features, tail = rest.split("## ディレクトリ\n")
                assert fixed.startswith(head + "## 主要機能\n") and fixed.endswith(
                    "## ディレクトリ\n" + tail
                )
                claims = {
                    c["fact_id"]: c
                    for c in row["claims"]
                    if "features" in c["sections"]
                }
                for i, line in zip(
                    row["selected"], features.strip().splitlines(), strict=True
                ):
                    citation = record.catalog[key].candidates[i - 1]
                    claim = claims[citation.fact_id]
                    assert claim["evidence_id"] == citation.evidence_id
                    assert (
                        claim["check"] == "supported" and f"`{claim['value']}`" in line
                    )
                assert row["covered"] == sorted(
                    group
                    for group, _, value, path, _ in gold[key]
                    if any(
                        c["value"] == value and c["file"] == path
                        for c in claims.values()
                    )
                )


def test_saved_oss_loss_and_guava_survivors():
    reports = read(ROOT / "oss/comparison.json")
    for name in ("staged", "protect_one", "protect_two"):
        item = reports[name]
        hybrid = name != "staged"
        assert item["stable_cases"] == (5 if hybrid else 3)
        assert item["goals"]["coverage"] is not hybrid
        for trial in item["trials"]:
            assert trial["summary"]["coverage"] == [9 if hybrid else 10, 13]
            assert trial["protection"]["slots"] == (2 if hybrid else 0)
            assert trial["protection"]["gained_over_staged"] == 0
            for key, pair in trial["vs_staged"].items():
                assert not pair["gained"]
                lost = ["import-step"] if hybrid and key == "batch" else []
                assert pair["lost"] == trial["vs_rules"][key]["lost"] == lost
            guava = trial["results"]["guava"]
            assert not guava["protection"]["slots"]
            assert [(s["count"], s["groups"]) for s in guava["stages"]] == [
                (601, ["cache", "collection", "concurrency"]),
                (175, ["cache", "collection"]),
                (60, ["collection"]),
                (20, ["collection"]),
                (5, ["collection"]),
            ]
