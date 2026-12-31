"""Independent Phase 5c controls. The model only sees supplied candidates."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from proofreadme.analysis import analyze
from proofreadme.analysis.evidence import digest
from proofreadme.experiment import experiment, measure, recheck
from proofreadme.generation import generate_baseline
from proofreadme.report import InputError

DATASET = Path("fixtures")
MODES = (
    "rules",
    "features",
    "overview",
    "both",
    "adaptive",
    "fixed_order",
    "adaptive_fixed_order",
)


class LastFirst:
    adapter = "offline"

    def __init__(self):
        self.calls = []

    def describe(self):
        return {"model": "reverse:test"}

    def complete(self, *, system, prompt, schema, seed):
        payload = json.loads(prompt)
        size = len(payload["candidates"])
        assert [c["id"] for c in payload["candidates"]] == list(range(1, size + 1))
        self.calls.append((size, payload["limits"], seed))
        return json.dumps(
            {
                k: list(range(size, max(0, size - limit), -1))
                for k, limit in payload["limits"].items()
            }
        )


@pytest.mark.parametrize("size", range(7))
def test_candidate_count_boundaries_and_fixed_order(tmp_path, size):
    for name in "ABCDEF"[:size]:
        (tmp_path / f"{name}.java").write_text(f"public interface {name} {{}}")
    store = analyze(tmp_path, "example")
    baseline, files = generate_baseline(store)
    for mode in ("adaptive", "adaptive_fixed_order"):
        model, observations = LastFirst(), {}
        audit, rendered = measure(mode, 23, model, observations)(store)
        item = observations["example"]
        assert not item.fallback and not item.failures and not item.generation_failed
        if size <= 2:
            assert not model.calls and item.selected is None
            assert (audit, rendered) == (baseline, files)
            continue
        expected = {"overview": [size, size - 1]}
        limits = {"overview": 2}
        if size <= 5:
            assert audit.sections.features == baseline.sections.features
        else:
            expected["features"] = [6, 5, 4, 3, 2]
            limits["features"] = 5
        assert model.calls == [(size, limits, 23)]
        if mode == "adaptive_fixed_order":
            expected = {k: sorted(v) for k, v in expected.items()}
        assert item.selected == audit.selected == expected


def test_fixed_order_keeps_membership_not_original_ranking_or_first_five():
    store = analyze(DATASET / "benchmark/analysis/api-many/source", "api-many")
    result = {}
    for mode in ("both", "fixed_order"):
        model = LastFirst()
        audit, _ = measure(mode, 11, model, {})(store)
        result[mode] = audit.selected
        assert model.calls == [(20, {"features": 5, "overview": 2}, 11)]
    assert result["both"] == {"features": [20, 19, 18, 17, 16], "overview": [20, 19]}
    assert result["fixed_order"] == {
        "features": [16, 17, 18, 19, 20],
        "overview": [19, 20],
    }


@pytest.fixture(scope="module")
def live(tmp_path_factory):
    output = tmp_path_factory.mktemp("extended") / "live"
    model = LastFirst()
    result = experiment(DATASET, output, model=model, extended=True)
    return output, result, model


def test_seven_methods_same_budget_seed_and_incumbent(live):
    output, result, model = live
    assert tuple(result) == MODES
    record = json.loads((output / "recording.json").read_text())
    assert record["version"] == "2"
    assert record["provider"]["adapter"] == "offline"
    assert len(model.calls) == 156
    all_counts = [2, 20, 2, 21, 1, 30, 3, 12, 4, 0]
    active = [20, 21, 30, 3, 12, 4]
    for seed in [11, 23, 47]:
        assert [
            n for n, _, s in model.calls if s == seed
        ] == all_counts * 3 + active + all_counts + active
    for method, expected_calls in zip(MODES, [0, 30, 30, 30, 18, 30, 18], strict=True):
        row = result[method]
        totals = row["totals"]
        assert totals["model_calls"] == expected_calls
        assert totals["planned"] == totals["scored"] == 30
        assert (
            totals["initial_failures"] == totals["fallbacks"] == totals["retries"] == 0
        )
        assert row["stable_cases"] == 10 and all(row["replayed"])
        assert row["checks"]["comparable"] and row["checks"]["accuracy"]
        assert row["checks"]["cost"] is None and not row["eligible"]
        if method in MODES[4:]:
            assert row["checks"]["readability"] is None
            assert not row["checks"]["non_regression"]
        if method.startswith("adaptive"):
            assert row["trials"][0]["cases"]["api-many"]["lost"]["covered"] == [
                "cancel",
                "lookup",
            ]
            for name in ("api", "batch", "library", "sparse"):
                assert (output / method / "1" / name / "audit.json").read_bytes() == (
                    output / "rules" / "1" / name / "audit.json"
                ).read_bytes()


def test_offline_replay_selects_design_from_recording(live, tmp_path):
    output, result, model = live
    replay = tmp_path / "replay"
    cli = subprocess.run(
        [
            sys.executable,
            "-m",
            "proofreadme",
            "compare-selection",
            "--recording",
            output / "recording.json",
            "--output-dir",
            replay,
        ],
        check=False,
        capture_output=True,
    )
    assert cli.returncode == 0, cli.stderr
    assert recheck(DATASET, replay) == result
    for path in output.rglob("*"):
        if path.is_file():
            assert path.read_bytes() == (replay / path.relative_to(output)).read_bytes()
    assert len(model.calls) == 156


@pytest.mark.parametrize(
    "error", ["unsorted", "skipped", "unexpected", "wrong_prompt", "wrong_methods"]
)
def test_corrupt_selection_cannot_change_design(live, tmp_path, error):
    output, _, _ = live
    data = json.loads((output / "recording.json").read_text())
    cases = data["trials"]["adaptive_fixed_order"][0]["cases"]
    if error == "unsorted":
        cases["mixed"]["selected"]["overview"].reverse()
    elif error == "skipped":
        cases["mixed"]["selected"] = None
    elif error == "unexpected":
        cases["api"]["selected"] = {"overview": [1]}
    elif error == "wrong_prompt":
        data["prompt_digest"] = "0" * 64
    else:
        del data["trials"]["adaptive"]
    data["integrity"] = digest({k: v for k, v in data.items() if k != "integrity"})
    path = tmp_path / "recording.json"
    path.write_text(json.dumps(data))
    if error in {"wrong_prompt", "wrong_methods"}:
        with pytest.raises(InputError):
            experiment(DATASET, tmp_path / "out", recording=path)
    else:
        row = experiment(DATASET, tmp_path / "out", recording=path)[
            "adaptive_fixed_order"
        ]
        assert not row["eligible"] and not row["checks"]["comparable"]
        assert row["totals"]["unscored"] == 1
        assert not row["replayed"][0]


def test_invalid_ids_retry_before_ordering_and_skips_are_not_fallbacks(tmp_path):
    class Invalid(LastFirst):
        def complete(self, **kwargs):
            super().complete(**kwargs)
            return '{"features":[1,1],"overview":[1]}'

    model = Invalid()
    result = experiment(
        DATASET, tmp_path / "live", model=model, extended=True, yen_per_hour=45
    )
    for method in ("adaptive", "adaptive_fixed_order"):
        row = result[method]
        totals = row["totals"]
        assert totals["model_calls"] == 54
        assert (
            totals["initial_failures"]
            == totals["fallbacks"]
            == totals["final_failures"]
            == 18
        )
        assert totals["retries"] == 36
        assert totals["cost_yen"] == pytest.approx(totals["elapsed_seconds"] / 80)
        assert not row["checks"]["accuracy"] and not row["eligible"]
        assert row["checks"]["comparable"] and all(row["replayed"])


def test_live_cli_adapter_is_allowlisted(monkeypatch, tmp_path):
    from proofreadme.__main__ import main
    from proofreadme.providers import PROVIDERS

    output = tmp_path / "out"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "proofreadme",
            "compare-selection",
            "--extended",
            "--model",
            "reverse:test",
            "--provider",
            "offline",
            "--output-dir",
            str(output),
        ],
    )
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 2 and not output.exists()
    monkeypatch.setitem(PROVIDERS, "offline", lambda name: LastFirst())
    assert main() == 0
    assert (
        json.loads((output / "recording.json").read_text())["provider"]["adapter"]
        == "offline"
    )


@pytest.mark.parametrize("method", ["adaptive", "fixed_order", "adaptive_fixed_order"])
def test_new_methods_require_gains_on_both_axes_and_protect_skipped_fields(
    live, method
):
    from copy import deepcopy

    from proofreadme.benchmark import summarize_benchmark
    from proofreadme.comparison import trial
    from proofreadme.scoring import metric

    baseline = json.loads((live[0] / "rules/1/scores.json").read_text())
    run = deepcopy(baseline)
    rows = {row["case_id"]: row for row in run["cases"]}
    logs = [
        {"case_id": name, "fallback": False, "final_failure": False, "retries": 0}
        for name in rows
    ]
    for name, row in rows.items():
        if method == "fixed_order" or name in {
            "api-many",
            "batch-many",
            "library-many",
            "mixed-skew",
            "mixed",
            "reactor",
        }:
            row["policy_version"] = "ai-1"

    def compare_trial():
        run["overall"] = summarize_benchmark(run["cases"])
        run["by_cohort"]["added"] = summarize_benchmark(
            [r for r in run["cases"] if r["cohort"] == "added"]
        )
        return trial(method, baseline, run, logs)

    for name in ("api-many", "batch-many"):
        rows[name]["overview_recall"] = metric(1, 2)
    first = compare_trial()
    assert first["improved_cases"] == ["api-many", "batch-many"]
    assert not first["improvement"]
    rows["api-many"]["primary_recall"] = metric(2, 3)
    assert compare_trial()["improvement"]
    if method != "fixed_order":
        rows["mixed"]["choices"]["features"].reverse()
        assert not compare_trial()["comparable"]
        rows["mixed"]["choices"]["features"].reverse()
        rows["api"]["output_digest"] = "changed"
        assert not compare_trial()["comparable"]


def test_extended_adapter_and_replay_parameters_are_strict(tmp_path, live):
    from proofreadme.providers import create_model

    model = LastFirst()
    model.adapter = "private_key"
    directory = tmp_path / "live"
    with pytest.raises(ValueError):
        experiment(DATASET, directory, model=model, extended=True)
    with pytest.raises(ValueError):
        create_model("unknown", "offline")
    with pytest.raises(ValueError):
        experiment(
            DATASET, directory, recording=live[0] / "recording.json", extended=True
        )
    assert not model.calls and not directory.exists()


@pytest.mark.parametrize("option", [float("nan"), float("inf"), float("-inf")])
def test_nonfinite_adapter_options_are_rejected_before_calls(option, tmp_path):
    class BadOptions(LastFirst):
        def describe(self):
            return {"model": "test:abc", "options": {"temperature": option}}

    model = BadOptions()
    with pytest.raises(ValueError):
        experiment(DATASET, tmp_path / "out", model=model, extended=True)
    assert not model.calls and not (tmp_path / "out").exists()


@pytest.mark.parametrize("retries", [0, 1, 2])
def test_model_calls_include_valid_ids_before_failed_reconstruction(
    monkeypatch, retries
):
    from proofreadme.generation import ai

    class InvalidFirst(LastFirst):
        def complete(self, **kwargs):
            answer = super().complete(**kwargs)
            return "{}" if len(self.calls) <= retries else answer

    def fail(*args):
        raise ValueError("failed reconstruction")

    monkeypatch.setattr(ai, "reconstruct", fail)
    model = InvalidFirst()
    store = analyze(DATASET / "benchmark/analysis/api-many/source", "api-many")
    observations = {}
    with pytest.raises(ValueError, match="failed reconstruction"):
        measure("adaptive", 11, model, observations)(store)
    item = observations["api-many"]
    metrics = item.measurement("api-many", None)
    assert metrics["model_calls"] == 1 + retries == len(model.calls)
    assert metrics["retries"] == retries
    assert item.generation_failed and metrics["final_failure"] and not item.fallback


@pytest.mark.parametrize("name", ["qwen3.6", "qwen3.8", "qwen4"])
def test_saved_extended_runs_preserve_fixed_controls(name, tmp_path):
    source = Path("docs/experiments") / f"phase5c-{name}.json"
    root = tmp_path / "replay"
    result = experiment(DATASET, root, recording=source)
    assert source.read_bytes() == (root / "recording.json").read_bytes()
    assert len(result) == 7
    for method, row in result.items():
        assert all(row["replayed"]) and row["checks"]["comparable"]
        assert row["totals"]["scored"] == 30
        assert row["totals"]["cost_yen"] is None and not row["eligible"]
        assert row["totals"]["model_calls"] == (
            0 if method == "rules" else 18 if method.startswith("adaptive") else 30
        )
    for i in (1, 2, 3):
        rules = json.loads((root / "rules" / str(i) / "scores.json").read_bytes())
        for case in rules["cases"]:
            del case["choices"], case["overview_text"]
        assert rules == json.loads((DATASET / "benchmark/baseline.json").read_bytes())


def test_sensitive_platform_metadata_is_not_archived(tmp_path, monkeypatch):
    monkeypatch.setattr("platform.release", lambda: "dummy_secret")
    model = LastFirst()
    directory = tmp_path / "run"
    with pytest.raises(ValueError):
        experiment(DATASET, directory, model=model, extended=True)
    assert not model.calls and not directory.exists()
