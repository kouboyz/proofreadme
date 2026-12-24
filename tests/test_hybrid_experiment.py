"""Exercise versioned trials and replay without an installed model or archives."""

import json

import pytest
from test_protected import Tail

from proofreadme.analysis.evidence import digest
from proofreadme.report import InputError
from tools.feature_experiment import experiment


@pytest.fixture(scope="module")
def hybrid(tmp_path_factory):
    folder = tmp_path_factory.mktemp("hybrid") / "live"
    model = Tail()
    result = experiment(folder, model=model, hybrid=True)
    return folder, result, model


def test_independent_five_way_measurement_and_replay(hybrid, tmp_path):
    folder, result, model = hybrid
    assert list(result) == ["rules", "diverse", "staged", "protect_one", "protect_two"]
    assert len(model.requests) == 36
    assert sum(v["totals"]["planned"] for v in result.values()) == 150
    for name, report in result.items():
        assert report["checks"]["comparable"] and not report["eligible"]
        assert report["replayed"] == [True] * 3
        assert [t["seed"] for t in report["trials"]] == [11, 23, 47]
        assert report["totals"]["model_calls"] == (
            0 if name in ("rules", "diverse") else 12
        )
        for trial in report["trials"]:
            assert trial["summary"]["extraction"] == [29, 30]
            assert trial["summary"]["overview"] == [8, 16]
            assert trial["summary"]["unscored"] == 0
            assert trial["protection"]["applied_cases"] == (
                4 if name.startswith("protect") else 0
            )
    record = folder / "recording.json"
    assert json.loads(record.read_text())["version"] == "features-2"
    replay = tmp_path / "replay"
    assert experiment(replay, recording=record) == result
    for path in folder.rglob("*"):
        if path.is_file():
            assert path.read_bytes() == (replay / path.relative_to(folder)).read_bytes()


@pytest.mark.parametrize(
    "field", ["version", "methods", "protected", "reason", "selected", "levels"]
)
def test_rehashed_recording_is_revalidated(hybrid, tmp_path, field):
    folder, _, _ = hybrid
    data = json.loads((folder / "recording.json").read_bytes())
    plan = data["trials"]["protect_two"][0]["cases"]["api-many"]["plan"]
    if field == "version":
        data["version"] = "features-1"
    elif field == "methods":
        del data["trials"]["protect_one"]
    elif field == "protected":
        plan["protected"].pop()
    elif field == "reason":
        plan["protected"][0]["reason"] = "job"
    elif field == "selected":
        plan["calls"][0]["selected"][0] = plan["protected"][0]["id"]
    else:
        plan["levels"][-1].reverse()
    del data["integrity"]
    data["integrity"] = digest(data)
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(data))
    with pytest.raises((InputError, ValueError)):
        experiment(tmp_path / "replay", recording=bad)
    assert not (tmp_path / "replay/recording.json").exists()


def test_missing_inputs_remain_in_all_denominators(tmp_path):
    model = Tail()
    report = experiment(
        tmp_path / "output",
        model=model,
        hybrid=True,
        archives=tmp_path / "archives",
        parent_cache=tmp_path / "cache",
    )
    assert len(report) == 5 and not model.requests
    for item in report.values():
        assert item["totals"]["unscored"] == 15
        assert not item["checks"]["comparable"] and not any(item["goals"].values())


def test_transport_failure_is_not_a_comparison_against_staged(tmp_path):
    model = Tail({1: OSError("hidden"), 5: OSError("hidden")})
    report = experiment(tmp_path / "output", model=model, hybrid=True)
    for method in ("staged", "protect_one"):
        assert report[method]["totals"]["fallbacks"] == 1
        assert not report[method]["checks"]["accuracy"]
        assert report[method]["replayed"] == [True] * 3
    trial = report["protect_two"]["trials"][0]
    assert trial["vs_staged"]["api-many"] is None
    assert trial["vs_staged"]["library-many"] is not None
    assert trial["protection"]["gained_over_staged"] is None
    assert "hidden" not in (tmp_path / "output/recording.json").read_text()
