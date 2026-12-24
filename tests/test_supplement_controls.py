"""Extra synthetic controls are scored against new, hand-written declarations."""

import json

import pytest
from test_protected import Tail

from proofreadme.analysis.evidence import digest
from proofreadme.generation import json_text
from tools import supplement_controls as runner
from tools.supplement_controls import controls


def test_new_cases_and_offline_reproduction(tmp_path, monkeypatch):
    model = Tail()
    result = controls(model=model)
    assert len(model.requests) == 60
    assert result["provider_check"] == "ok"
    assert len(result["trials"]) == 18
    for trial in result["trials"]:
        assert trial["coverage"][1] == 19 and trial["unscored"] == 0
        if trial["method"] == "rules":
            assert trial["coverage"] == [11, 19]
            assert {key: row["covered"] for key, row in trial["cases"].items()} == {
                "buoys": ["depth", "inventory"],
                "survey": ["output", "privacy", "release"],
                "spectrum": ["band", "filtering", "frame"],
                "tickets": ["age", "report", "severity"],
            }
    path = tmp_path / "controls.json"
    path.write_text(json_text(result))

    def no_model(*args, **kwargs):
        pytest.fail("replay attempted live inference")

    monkeypatch.setattr("proofreadme.generation.staged.invoke", no_model)
    assert json_text(controls(recording=path)) == path.read_text()
    for field in ("sequence", "absent", "null", "plan", "checksum", "score"):
        saved = json.loads(json_text(result))
        cases = saved["trials"][1]["cases"]
        row = cases["survey"]
        if field == "sequence":
            row["plan"]["selected"].reverse()
        elif field == "absent":
            del cases["survey"]
        elif field == "null":
            cases["survey"] = None
        elif field == "plan":
            row["plan"] = None
        elif field == "score":
            row["coverage"] = [0, 4]
        del saved["integrity"]
        saved["integrity"] = "0" * 64 if field == "checksum" else digest(saved)
        path.write_text(json.dumps(saved))
        with pytest.raises(ValueError):
            controls(recording=path)
    assert len(model.requests) == 60


def test_credit_is_applied_after_selection(monkeypatch):
    first, other = Tail(), Tail()
    actual = runner._case("survey", "batch_roles", 11, first, None)
    load = runner.load

    def no_credit(path, schema):
        return load(path, schema).model_copy(update={"required_features": []})

    monkeypatch.setattr(runner, "load", no_credit)
    changed = runner._case("survey", "batch_roles", 11, other, None)
    assert actual["covered"] and not changed["covered"]
    assert first.requests == other.requests
    assert actual["plan"] == changed["plan"]
    assert actual["output_digest"] == changed["output_digest"]


def test_unreadable_source_and_model_failure_are_counted(tmp_path, monkeypatch):
    scan = runner.scan

    def missing(path):
        if path.parent.name == "tickets":
            raise OSError("hidden")
        return scan(path)

    monkeypatch.setattr(runner, "scan", missing)
    result = controls(model=Tail({1: OSError("hidden")}))
    assert all(t["unscored"] == 1 and t["coverage"][1] == 14 for t in result["trials"])
    assert result["trials"][1]["cases"]["buoys"]["plan"]["fallback"] == "model_error"
    assert "hidden" not in json_text(result)
    path = tmp_path / "incomplete.json"
    path.write_text(json_text(result))
    with pytest.raises(ValueError):
        controls(recording=path)


def test_drift_during_a_live_control_run_is_unscored(monkeypatch):
    load = runner.load
    reads = 0

    def drift(path, schema):
        nonlocal reads
        gold = load(path, schema)
        if path.stem == "survey":
            reads += 1
            if reads == 2:
                return gold.model_copy(update={"required_features": []})
        return gold

    monkeypatch.setattr(runner, "load", drift)
    result = controls(model=Tail())
    assert sum(t["unscored"] for t in result["trials"]) == 1
    assert result["trials"][1]["cases"]["survey"] == {"failure": "unscored"}
    assert result["trials"][1]["coverage"][1] == 15
