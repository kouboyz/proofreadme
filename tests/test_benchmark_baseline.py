"""The frozen report captures drift. Independent hand counts live in test_benchmark_data."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "fixtures"
BASELINE = FIXTURES / "benchmark/baseline.json"


def run_benchmark(seed: int, *args: str | Path) -> bytes:
    return subprocess.run(
        [sys.executable, "-m", "proofreadme", "evaluate-benchmark", *args],
        cwd=ROOT,
        env={**os.environ, "PYTHONHASHSEED": str(seed)},
        capture_output=True,
        check=True,
    ).stdout


def test_benchmark_matches_frozen_report_without_reading_it(tmp_path):
    output = tmp_path / "benchmark.json"
    run_benchmark(1, "--output", output)
    frozen = BASELINE.read_bytes()
    assert output.read_bytes() == frozen

    # The baseline is not a scoring input. Re-evaluate from a different root.
    dataset = shutil.copytree(
        FIXTURES, tmp_path / "fixtures", ignore=shutil.ignore_patterns("baseline.json")
    )
    assert run_benchmark(2, "--dataset", dataset) == frozen


def test_baseline_records_all_cases_and_comparison_inputs():
    report = json.loads(BASELINE.read_bytes())
    assert report["benchmark_version"] == "1"
    assert report["extractor_versions"] == {
        "maven": "2",
        "java": "1",
        "batch_xml": "1",
        "ci": "1",
    }
    assert report["dataset_versions"] == {
        "original": {"analysis": "1", "generation": "1"},
        "added": {"analysis": "1", "generation": "1"},
    }
    assert report["limits"] == {
        "features": 5,
        "overview": 2,
        "overview_characters": 120,
    }
    assert report["overall"]["scored"] == report["overall"]["planned"] == 10
    assert len({row["case_id"] for row in report["cases"]}) == 10
    for row in report["cases"]:
        assert row["policy_version"] == "rules-1"
        assert row["template_version"] == "ja-1"
        for key in (
            "snapshot",
            "evidence_digest",
            "candidates_digest",
            "expectation_digest",
            "selection_digest",
            "output_digest",
        ):
            assert len(bytes.fromhex(row[key])) == 32
