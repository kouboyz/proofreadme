"""Offline end-to-end checks of post-selection exchanges and their recording."""

import json

import pytest
from test_protected import Tail

from proofreadme.analysis.evidence import digest
from proofreadme.report import InputError
from tools.feature_experiment import experiment


@pytest.fixture(scope="module")
def measured(tmp_path_factory):
    root = tmp_path_factory.mktemp("post") / "sample"
    model = Tail()
    report = experiment(root, model=model, post_select=True)
    assert len(model.requests) == 60
    return root, report


def test_rebuild_and_outcomes(measured, tmp_path):
    folder, report = measured
    assert list(report) == [
        "rules",
        "staged",
        "protect_one",
        "supplement",
        "batch_roles",
        "library_roles",
    ]
    assert sum(item["totals"]["scored"] for item in report.values()) == 180
    for name, row in report.items():
        assert row["checks"]["comparable"] and not row["eligible"]
        assert row["replayed"] == [True] * 3 and row["totals"]["unscored"] == 0
        assert row["totals"]["model_calls"] == (0 if name == "rules" else 12)
    trial = report["supplement"]["trials"][0]
    example = trial["results"]["api-many"]
    assert example["stages"][-1]["stage"] == "supplement"
    assert example["supplement"]["gained"] == ["cancel"]
    assert trial["vs_protect_one"]["api-many"] is not None
    assert "lost_primary" in trial["vs_staged"]["api-many"]
    assert experiment(tmp_path / "copy", recording=folder / "recording.json") == report
    for name in ("recording.json", "comparison.json"):
        assert (tmp_path / "copy" / name).read_bytes() == (folder / name).read_bytes()


@pytest.mark.parametrize("field", ["basis", "removed", "levels", "contract"])
def test_rehashed_post_selection_tampering(measured, tmp_path, field):
    folder, _ = measured
    data = json.loads((folder / "recording.json").read_text())
    plan = data["trials"]["supplement"][0]["cases"]["api-many"]["plan"]
    if field == "basis":
        plan["changes"][0]["basis"] = "public_type"
    elif field == "removed":
        plan["changes"][0]["removed"] = 1
    elif field == "levels":
        plan["levels"].pop()
    else:
        data["trials"]["library_roles"][0]["cases"]["library-many"]["plan"]["calls"][0][
            "request_digest"
        ] = data["trials"]["staged"][0]["cases"]["library-many"]["plan"]["calls"][0][
            "request_digest"
        ]
    del data["integrity"]
    data["integrity"] = digest(data)
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(data))
    with pytest.raises((InputError, ValueError)):
        experiment(tmp_path / "out", recording=path)
