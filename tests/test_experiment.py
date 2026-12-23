import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from proofreadme.analysis.evidence import digest
from proofreadme.benchmark import evaluate_benchmark
from proofreadme.experiment import SEEDS, experiment, measure, recheck
from proofreadme.report import InputError

DATASET = Path("fixtures")


class Reverse:
    """An offline control. No access to inputs beyond the request."""

    def __init__(self):
        self.calls = []

    def describe(self):
        return {"model": "offline:test"}

    def complete(self, *, system, prompt, schema, seed):
        payload = json.loads(prompt)
        ids = [item["id"] for item in payload["candidates"]]
        self.calls.append((payload["limits"], ids, seed))
        return json.dumps({k: ids[::-1][:v] for k, v in payload["limits"].items()})


def test_full_experiment(tmp_path):
    model = Reverse()
    live = tmp_path / "live"
    results = experiment(DATASET, live, model=model)
    assert len(model.calls) == 90
    for seed in SEEDS:
        sizes = [len(ids) for _, ids, s in model.calls if s == seed]
        assert sizes == [2, 20, 2, 21, 1, 30, 3, 12, 4, 0] * 3
    for mode, row in results.items():
        assert row["totals"]["scored"] == 30
        assert row["totals"]["cost_yen"] is None
        assert not row["eligible"]
        assert row["checks"]["comparable"]
        assert row["replayed"] == [True] * 3
        score = json.loads((live / mode / "1/scores.json").read_text())
        assert score["overall"]["errors"]["numerator"] == 0
        assert "elapsed_ns" not in json.dumps(score)
        assert "failures" not in score["cases"][0]
        if mode == "rules":
            assert score["overall"]["coverage"]["numerator"] == 18
    assert results["both"]["stable_cases"] == 10
    replay = tmp_path / "replay"
    assert experiment(DATASET, replay, recording=live / "recording.json") == results
    for path in live.rglob("*"):
        if path.is_file():
            assert path.read_bytes() == (replay / path.relative_to(live)).read_bytes()
    assert recheck(DATASET, live) == results
    assert len(model.calls) == 90
    old = live / "both/2/api-many/audit.json"
    data = json.loads(old.read_text())
    data["excluded"][0]["reason"] = "failed_run"
    old.write_text(json.dumps(data))
    (live / "features/3/api/README.md").unlink()
    (live / "rules/1/scores.json").write_text("{}")
    changed = recheck(DATASET, live)
    assert changed["both"]["replayed"] == [True, False, True]
    assert changed["features"]["replayed"] == [True, True, False]
    assert changed["features"]["trials"][2]["failures"] == {"api": "missing_output"}
    assert changed["both"]["trials"][1]["failures"] == {"api-many": "render_mismatch"}
    assert changed["rules"]["replayed"] == [False, True, True]
    assert not any(v["eligible"] for v in changed.values())
    with pytest.raises((OSError, ValueError)):
        experiment(DATASET, live, model=model)
    assert len(model.calls) == 90


def test_failures_and_recording_validation(tmp_path):
    class Broken(Reverse):
        def complete(self, **kwargs):
            return '{"overview":[0],"untrusted":"privateValue"}'

    out = tmp_path / "out"
    result = experiment(DATASET, out, model=Broken(), yen_per_hour=90)
    for mode in ("features", "overview", "both"):
        row = result[mode]
        assert row["totals"]["initial_failures"] == row["totals"]["fallbacks"] == 30
        assert row["totals"]["retries"] == 60
        assert row["totals"]["final_failures"] == 30
        assert row["totals"]["cost_yen"] == pytest.approx(
            row["totals"]["elapsed_seconds"] / 40
        )
        assert not row["checks"]["accuracy"]
        assert row["checks"]["comparable"]
    recording = out / "recording.json"
    assert "privateValue" not in recording.read_text()
    data = json.loads(recording.read_text())
    data["trials"]["features"][0]["cases"]["api"]["failures"] = []
    data["integrity"] = digest({k: v for k, v in data.items() if k != "integrity"})
    recording.write_text(json.dumps(data))
    with pytest.raises((InputError, ValueError)):
        experiment(DATASET, tmp_path / "replay", recording=recording)


def test_cli_rejects_invalid_input_without_connecting(tmp_path):
    for args in (
        ["--model", "test:tag", "--output-dir", "fixtures/demo"],
        ["--recording", tmp_path / "missing", "--output-dir", tmp_path / "replay"],
        [
            "--model",
            "test:tag",
            "--yen-per-hour",
            "nan",
            "--output-dir",
            tmp_path / "demo",
        ],
    ):
        p = subprocess.run(
            [sys.executable, "-m", "proofreadme", "compare-selection", *args],
            check=False,
            capture_output=True,
        )
        assert p.returncode == 2
    assert not (tmp_path / "demo").exists()


@pytest.mark.parametrize("status", ["changed", "unavailable"])
def test_final_provider_check_and_one_failed_generation_keep_other_results(
    tmp_path, monkeypatch, status
):
    from proofreadme.generation import ai

    class Disconnected(Reverse):
        def describe(self):
            if self.calls:
                if status == "unavailable":
                    raise OSError("privateValue")
                return {"model": "offline:changed"}
            return super().describe()

    check = ai.check_inputs

    def reject_one(store):
        if store.repository == "api":
            raise ValueError("privateValue")
        check(store)

    monkeypatch.setattr(ai, "check_inputs", reject_one)
    output = tmp_path / "results"
    data = experiment(DATASET, output, model=Disconnected())
    assert data["rules"]["totals"]["scored"] == 30
    for mode in ("features", "overview", "both"):
        assert data[mode]["provider_check"] == status
        assert data[mode]["totals"]["scored"] == 27
        assert data[mode]["totals"]["unscored"] == 3
        assert data[mode]["totals"]["fallbacks"] == 0
        assert data[mode]["trials"][0]["failures"] == {"api": "processing_error"}
        assert not data[mode]["checks"]["comparable"] and not data[mode]["eligible"]
    assert "privateValue" not in (output / "recording.json").read_text()


def test_recording_metadata_and_metering_are_bound_to_experiment(tmp_path):
    from proofreadme.experiment import Recording

    out = tmp_path / "run"
    experiment(DATASET, out, model=Reverse())
    path = out / "recording.json"
    data = json.loads(path.read_text())
    original = json.loads(path.read_text())
    data["yen_per_hour"] = 0.0
    with pytest.raises(ValueError):
        Recording.model_validate(data)
    data["provider"]["api_key"] = "privateValue"
    data["integrity"] = digest({k: v for k, v in data.items() if k != "integrity"})
    with pytest.raises(ValueError):
        Recording.model_validate(data)
    original["trials"]["both"][1]["cases"]["api"]["elapsed_ns"] += 1
    with pytest.raises(ValueError):
        Recording.model_validate(original)
    hand = tmp_path / "README.md"
    hand.write_text("handwritten")
    for target in (hand, out / "comparison.json"):
        p = subprocess.run(
            [
                sys.executable,
                "-m",
                "proofreadme",
                "verify-selection",
                "--from-dir",
                out,
                "--output",
                target,
            ],
            capture_output=True,
            check=False,
        )
        assert p.returncode == 2
    assert hand.read_text() == "handwritten"


def test_render_failure_is_counted_after_valid_choice(monkeypatch):
    from proofreadme import experiment as module
    from proofreadme.analysis import analyze

    observations = {}
    store = analyze(DATASET / "evaluation/library/source", "library")

    def broken(*args):
        raise ValueError("privateValue")

    monkeypatch.setattr(module, "render", broken)
    producer = module.measure("features", 11, Reverse(), observations)
    with pytest.raises(ValueError):
        producer(store)
    item = observations["library"]
    assert item.selected == {"features": [1]}
    assert item.generation_failed and item.measurement("library", None)["final_failure"]
    assert not item.fallback


def test_archived_selections_replay_including_unchanged_fields(tmp_path):
    def sections(path):
        return {b.split("\n", 1)[0]: b for b in path.read_text().split("\n## ")[1:]}

    result = experiment(
        DATASET, tmp_path / "archive", recording=Path("docs/experiments/phase4.json")
    )
    baseline = json.loads((DATASET / "benchmark/baseline.json").read_text())
    for mode, summary in result.items():
        assert all(summary["replayed"]) and summary["checks"]["comparable"]
        for i in range(1, 4):
            root = tmp_path / "archive" / mode / str(i)
            score = json.loads((root / "scores.json").read_text())
            if mode == "rules":
                for row in score["cases"]:
                    del row["choices"], row["overview_text"]
                assert score == baseline
            for row in score["cases"]:
                name = row["case_id"]

                before = sections(tmp_path / "archive/rules/1" / name / "README.md")
                after = sections(root / name / "README.md")
                assert len(before) == len(after) == 7
                for k in before:
                    if k == "概要" and mode in ("overview", "both"):
                        continue
                    if k == "主要機能" and mode in ("features", "both"):
                        continue
                    assert before[k] == after[k]
    # A Phase 4 audit is never accepted as rules-1.
    rejected = evaluate_benchmark(DATASET, from_dir=tmp_path / "archive/both/1")
    assert rejected["overall"]["unscored"] == 10


def test_model_requests_do_not_depend_on_gold_or_prior_scores(tmp_path):
    requests = []

    class Recorder(Reverse):
        def complete(self, **kwargs):
            requests.append(kwargs)
            return super().complete(**kwargs)

    dataset = shutil.copytree(DATASET, tmp_path / "fixtures")
    before = evaluate_benchmark(dataset, producer=measure("both", 11, Recorder(), {}))
    (dataset / "benchmark/baseline.json").unlink()
    labels = dataset / "benchmark/priorities.json"
    data = json.loads(labels.read_text())
    data["api"].update(primary=[], overview=[], rationale="privateValue")
    labels.write_text(json.dumps(data))
    after = evaluate_benchmark(dataset, producer=measure("both", 11, Recorder(), {}))
    assert before["cases"][0]["primary_covered"] == ["detail", "list"]
    assert after["cases"][0]["primary_covered"] == []
    assert len(requests) == 20 and requests[:10] == requests[10:]
    assert "privateValue" not in json.dumps(requests)


def test_verify_selection_checks_saved_comparison(tmp_path):
    root = tmp_path / "run"
    expected = experiment(DATASET, root, model=Reverse())
    saved = root / "comparison.json"

    def verify(code):
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "proofreadme",
                "verify-selection",
                "--from-dir",
                root,
            ],
            capture_output=True,
            check=False,
        )
        assert result.returncode == code
        return json.loads(result.stdout)

    assert verify(0) == expected
    original = saved.read_bytes()
    saved.unlink()

    def expect_error(error):
        for row in verify(1).values():
            assert row["comparison_error"] == error
            assert all(row["replayed"])
            assert not row["eligible"]

    expect_error("missing_output")
    saved.write_bytes(original + b" ")
    expect_error("render_mismatch")
    saved.unlink()
    copy = tmp_path / "copy"
    copy.write_bytes(original)
    saved.symlink_to(copy)
    expect_error("missing_output")
