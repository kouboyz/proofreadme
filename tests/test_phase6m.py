"""Check measured Phase 6m outcomes independently from the selector."""

import json
from pathlib import Path

import pytest

from proofreadme.experiment import sha
from proofreadme.generation import json_text
from proofreadme.report import load
from tools.feature_experiment import Recording, experiment
from tools.supplement_controls import controls

ROOT = Path("docs/experiments/phase6m")
POST = ("supplement", "batch_roles", "library_roles")
METHODS = ("rules", "staged", "protect_one", *POST)


def read(path):
    return json.loads(path.read_bytes())


def test_measured_recoveries_and_remaining_primary_gap(tmp_path):
    src = ROOT / "synthetic"
    copy = tmp_path / "copy"
    report = experiment(copy, recording=src / "recording.json")
    assert {
        p.relative_to(src): p.read_bytes() for p in src.rglob("*") if p.is_file()
    } == {p.relative_to(copy): p.read_bytes() for p in copy.rglob("*") if p.is_file()}
    for method in POST:
        item = report[method]
        assert item["checks"]["non_regression"] and item["goals"]["retain_d1"]
        assert item["goals"]["retain_recovered"]
        for trial in item["trials"]:
            recovered = {
                key: r["groups"]
                for key, r in trial["d1_recoveries"].items()
                if r["groups"]
            }
            assert recovered == {
                "api-many": ["cancel"],
                "library-many": ["address"],
                "mixed-skew": ["events"],
            }
            for key, groups in recovered.items():
                row = trial["results"][key]
                assert row["supplement"]["gained"] == groups
                assert not row["supplement"]["lost"]
            assert trial["supplement"]["exchanges"] == 3
            assert trial["supplement"]["blocked"] == int(method != "supplement")
            assert trial["supplement"]["gained_primary"] == 0
            assert trial["vs_protect_one"]["batch-many"]["gained_primary"] == ["rate"]
            assert not trial["results"]["batch-many"]["supplement"]["changes"]
    for trial in report["library_roles"]["trials"]:
        assert trial["summary"]["coverage"] == [27, 30]
        assert trial["summary"]["primary"] == [19, 20]
        assert trial["vs_protect_one"]["library-many"]["gained_primary"] == [
            "geocode",
            "match",
        ]
        assert all(not p["lost_primary"] for p in trial["vs_staged"].values())
        assert trial["results"]["mixed"]["primary_missing"] == ["export"]
        assert trial["results"]["mixed"]["missing_analysis"] == ["export"]


@pytest.mark.parametrize(("suite", "count"), [("synthetic", 180), ("oss", 90)])
def test_saved_conditions_calls_and_reproduction(suite, count):
    src = ROOT / suite
    rec = load(src / "recording.json", Recording)
    old = load(ROOT.parent / "phase6l" / suite / "recording.json", Recording)
    report = read(src / "comparison.json")
    assert rec.version == "features-3" and rec.seeds == [11, 23, 47]
    assert rec.catalog == old.catalog and rec.provider == old.provider
    assert rec.provider_check == "ok" and rec.provider.model == "qwen4:35b-a3b-nvfp4"
    assert set(rec.trials) == set(report) == set(METHODS)
    starts = []
    for i in range(3):
        for method in METHODS:
            saved = rec.trials[method][i]
            assert saved.cases.keys() == rec.catalog.keys()
            starts.extend(sorted(o.started_at for o in saved.cases.values()))
    assert len(set(starts)) == count and starts == sorted(starts)
    assert sum(it["totals"]["scored"] for it in report.values()) == count
    for method, item in report.items():
        assert not item["eligible"] and item["replayed"] == [True] * 3
        totals = item["totals"]
        assert totals["cost_yen"] is None and not totals["unscored"]
        calls = []
        for saved, trial in zip(rec.trials[method], item["trials"], strict=True):
            if suite == "oss":
                assert saved.score_sha256 == sha(
                    json_text({"score": None, "results": trial["results"]})
                )
                assert trial["summary"]["decisions"] == {"REJECT": 5}
            s = trial["summary"]
            assert s["errors"][0] == s["unchecked"] == s["untraced"] == 0
            for key, obs in saved.cases.items():
                plan = obs.plan
                n = len(rec.catalog[key].candidates)
                row = trial["results"][key]
                assert not plan.fallback and plan.selected == row["selected"]
                assert len(set(plan.selected)) == len(plan.selected) == min(5, n)
                assert (src / row["readme"]).is_file()
                if n <= 5 or method == "rules":
                    assert not (plan.calls or plan.changes or plan.protected)
                    continue
                calls.extend(plan.calls)
                if method in POST:
                    assert plan.levels[-1] == plan.selected
                    assert set(range(1, n + 1)) == {
                        k for c in plan.calls if c.stage == 1 for k in c.offered
                    }
                    assert all(len(c.selected) == 5 for c in plan.calls)
        assert totals["model_calls"] == len(calls)
        assert totals["output_tokens"] == sum(c.output_tokens for c in calls)
        assert totals["prompt_tokens"] == sum(c.prompt_tokens for c in calls)


def test_saved_new_inputs_are_independent_and_replayable():
    path = ROOT / "controls.json"
    result = controls(recording=path)
    assert json_text(result).encode() == path.read_bytes()
    assert result["provider"] == read(ROOT / "synthetic/recording.json")["provider"]
    assert result["provider_check"] == "ok"
    assert [(t["seed"], t["method"]) for t in result["trials"]] == [
        (s, m) for s in (11, 23, 47) for m in METHODS
    ]
    for trial in result["trials"]:
        assert trial["unscored"] == 0 and trial["coverage"][1] == 19
        assert len(trial["cases"]) == 4
        for row in trial["cases"].values():
            assert row["plan"]["fallback"] is None
            assert len(row["plan"]["selected"]) == 5


def test_oss_cited_features_and_other_sections_match_the_fixed_preview():
    src = ROOT / "oss"
    report = read(src / "comparison.json")
    rec = load(src / "recording.json", Recording)
    gold = read(Path("fixtures/oss/features.json"))
    for method in METHODS:
        for trial in report[method]["trials"]:
            for key, row in trial["results"].items():
                page = (src / row["readme"]).read_text()
                original = (ROOT.parent / "phase6j" / key / "README.md").read_text()
                head, remaining = page.split("## 主要機能\n")
                features, tail = remaining.split("## ディレクトリ\n")
                assert original.startswith(head + "## 主要機能\n")
                assert original.endswith("## ディレクトリ\n" + tail)
                claims = {
                    c["fact_id"]: c
                    for c in row["claims"]
                    if "features" in c["sections"]
                }
                for i, line in zip(
                    row["selected"], features.strip().splitlines(), strict=True
                ):
                    reference = rec.catalog[key].candidates[i - 1]
                    claim = claims[reference.fact_id]
                    assert claim["check"] == "supported"
                    assert claim["evidence_id"] == reference.evidence_id
                    assert f"`{claim['value']}`" in line
                assert row["covered"] == sorted(
                    group
                    for group, _, value, path, _ in gold[key]
                    if any(
                        c["value"] == value and c["file"] == path
                        for c in claims.values()
                    )
                )


def test_step_is_present_before_any_oss_exchange():
    report = read(ROOT / "oss/comparison.json")
    for method in POST:
        item = report[method]
        assert item["stable_without_failure"] == 5 and all(item["goals"].values())
        for trial in item["trials"]:
            assert trial["summary"]["coverage"] == [10, 13]
            assert trial["vs_protect_one"]["batch"]["gained"] == ["import-step"]
            assert trial["results"]["batch"]["covered"] == ["import-job", "import-step"]
            assert (
                trial["supplement"]["exchanges"] == trial["supplement"]["blocked"] == 0
            )
            assert all(not p["lost"] for p in trial["vs_staged"].values())
            assert [
                (s["count"], s["groups"]) for s in trial["results"]["guava"]["stages"]
            ] == [
                (601, ["cache", "collection", "concurrency"]),
                (175, ["cache", "collection"]),
                (60, ["collection"]),
                (20, ["collection"]),
                (5, ["collection"]),
            ]


def test_new_controls_retain_the_losses_behind_the_aggregate_gain():
    trials = read(ROOT / "controls.json")["trials"]
    for seed in (11, 23, 47):
        by_method = {t["method"]: t for t in trials if t["seed"] == seed}
        d1, e3 = (by_method[m] for m in ("protect_one", "library_roles"))
        assert d1["coverage"] == [14, 19] and e3["coverage"] == [15, 19]
        assert {
            k: set(r["covered"]) - set(e3["cases"][k]["covered"])
            for k, r in d1["cases"].items()
        } == {
            "buoys": {"calibration"},
            "tickets": {"notification"},
            "survey": set(),
            "spectrum": set(),
        }
        assert "privacy" in e3["cases"]["survey"]["covered"]
        assert not e3["cases"]["spectrum"]["missing"]
