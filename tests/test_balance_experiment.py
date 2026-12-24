"""Live offline doubles and independent reconstruction of features-4."""

import json

import pytest
from test_protected import Tail

from proofreadme.analysis.evidence import digest
from proofreadme.generation.balance import BALANCE_METHODS, VARIANTS
from proofreadme.report import InputError
from tools.feature_experiment import experiment


class Known(Tail):
    def complete(self, **kwargs):
        rows = json.loads(kwargs["prompt"])["candidates"]
        if kwargs["schema"]["properties"]["features"]["minItems"] == 5:
            if len(rows) == 9:
                return '{"features":[1,4,5,8,9]}'
            if "buoys" in kwargs["prompt"]:
                return '{"features":[1,2,3,5,6]}'
        return super().complete(**kwargs)


@pytest.fixture(scope="module")
def measured(tmp_path_factory):
    root = tmp_path_factory.mktemp("known") / "run"
    report = experiment(root, model=Known(), balanced=True, controls="known")
    return root, report


def test_independent_and_matched_trials(measured, tmp_path):
    root, report = measured
    assert list(report) == list(BALANCE_METHODS)
    assert sum(x["totals"]["scored"] for x in report.values()) == 84
    for method in VARIANTS:
        item = report[method]
        assert item["replayed"] == [True] * 3 and not item["eligible"]
        assert item["totals"]["model_calls"] == 12
        for trial in item["trials"]:
            e3 = report["library_roles"]["trials"][0]["results"]
            assert trial["opportunities"] == (1 if method == VARIANTS[0] else 2)
            for key, row in trial["results"].items():
                paired = e3[key]["fixed_e3"][method]
                assert row["balance"] == paired
                assert (root / row["readme"]).is_file()
    for trial in report["update_balance"]["trials"]:
        assert trial["results"]["tickets"]["balance"]["gained"] == [
            "notification",
            "severity",
        ]
        assert trial["results"]["tickets"]["stages"][-1]["stage"] == "balance"
        assert trial["results"]["buoys"]["balance"]["gained"] == ["calibration"]
    dest = tmp_path / "replay"
    assert (
        experiment(dest, recording=root / "recording.json", controls="known") == report
    )
    assert {
        p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()
    } == {p.relative_to(dest): p.read_bytes() for p in dest.rglob("*") if p.is_file()}


@pytest.mark.parametrize("field", ["before", "exchange", "witness", "suite", "score"])
def test_rehashed_tamper_is_rejected(measured, tmp_path, field):
    root, _ = measured
    data = json.loads((root / "recording.json").read_bytes())
    trial = data["trials"]["update_balance"][0]
    log = trial["cases"]["tickets"]["plan"]["balance"]
    if field == "before":
        log["before"][0] = 3
    elif field == "exchange":
        log["steps"][-1]["added"] = 2
    elif field == "witness":
        log["steps"][0]["witnesses"] = []
    elif field == "suite":
        data["suite"] = "synthetic"
    else:
        trial["score_sha256"] = "0" * 64
    del data["integrity"]
    data["integrity"] = digest(data)
    path = tmp_path / "recording.json"
    path.write_text(json.dumps(data))
    with pytest.raises((InputError, ValueError)):
        experiment(tmp_path / "copy", recording=path, controls="known")


def test_design_flags_cannot_mix_with_controls(tmp_path):
    for opts in (
        {"hybrid": True},
        {"post_select": True},
        {"archives": tmp_path},
        {"balanced": True, "hybrid": True},
    ):
        with pytest.raises(ValueError):
            experiment(tmp_path / "out", model=Tail(), controls="known", **opts)


def test_synthetic_smoke_and_partial_model_failure(tmp_path):
    # First E3 selection follows two complete four-call methods.
    result = experiment(
        tmp_path / "syn", model=Tail({9: OSError("hidden")}), balanced=True
    )
    ref = result["library_roles"]
    assert ref["totals"]["fallbacks"] == 1 and not ref["checks"]["accuracy"]
    for name in VARIANTS:
        trial = result[name]["trials"][0]
        assert trial["fixed_e3"] is None and trial["opportunities"] is None
        assert trial["improved_over_e3"] is None
        assert result[name]["totals"]["extra_calls_vs_e3"] is None
    assert "hidden" not in (tmp_path / "syn/comparison.json").read_text()


def test_skip_control_inference_when_store_has_unresolved_issues(tmp_path, monkeypatch):
    from proofreadme.analysis.evidence import Issue
    from tools import feature_experiment as runner

    extract = runner.extract

    def unresolved(snapshot, key):
        store = extract(snapshot, key)
        if key == "buoys":
            store.unresolved.append(Issue(file="missing.java", reason="unreadable"))
        return store

    monkeypatch.setattr(runner, "extract", unresolved)
    # Ensure the preflight branch is independent of a later successful trace.
    monkeypatch.setattr(runner, "trace", lambda *_: True)
    model = Tail()
    report = experiment(
        tmp_path / "invalid", model=model, balanced=True, controls="known"
    )
    assert len(model.requests) == 3 * 3 * 6
    for item in report.values():
        assert item["totals"]["unscored"] == 3 and not item["eligible"]
        for trial in item["trials"]:
            assert trial["results"]["buoys"] == {"failure": "input_error"}
            assert trial["vs_library_roles"]["buoys"] is None


def test_incompatible_f_trial_withholds_its_effect_only(measured):
    from copy import deepcopy

    from tools.balance_effects import aggregate_effects

    report = deepcopy(measured[1])
    report["update_balance"]["replayed"][1] = False
    aggregate_effects(report)
    bad = report["update_balance"]["trials"][1]
    assert bad["balance"] is None
    assert bad["fixed_e3"]["changed"] == 2
    assert report["update_balance"]["trials"][0]["balance"]["changed"] == 2
