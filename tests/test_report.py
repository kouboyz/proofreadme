import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from proofreadme import report

DATASET = Path(__file__).resolve().parents[1] / "fixtures/evaluation"


def metric(n, d):
    return {"numerator": n, "denominator": d, "rate": n / d if d else None}


def summary(scored, errors, coverage, **failures):
    unscored = sum(failures.values())
    return {
        "planned": scored + unscored,
        "scored": scored,
        "unscored": unscored,
        "failures": failures,
        "errors": metric(*errors),
        "coverage": metric(*coverage),
    }


def test_all_fixed_candidates_match_hand_calculations():
    result = report.evaluate(DATASET)
    assert result["dataset_version"] == "1"
    assert result["overall"] == summary(11, (7, 21), (10, 18))
    assert result["by_kind"] == {
        "api": summary(5, (1, 6), (5, 10)),
        "batch": summary(2, (2, 5), (2, 2)),
        "library": summary(2, (1, 2), (1, 2)),
        "mixed": summary(2, (3, 8), (2, 4)),
    }

    expected_cases = []
    for kind in ("api", "batch", "library", "mixed"):
        expected = json.loads((DATASET / kind / "expected.json").read_bytes())
        assert "valid" in expected
        for name, values in sorted(expected.items()):
            if name == "valid":
                assert values["findings"] == values["missing"] == []
                assert values["errors"][0] == 0
                assert values["coverage"][0] == values["coverage"][1] > 0
            expected_cases.append(
                {
                    "case_id": kind,
                    "kind": kind,
                    "candidate_id": name,
                    "status": "scored",
                    "failure": None,
                    **values,
                    "errors": metric(*values["errors"]),
                    "coverage": metric(*values["coverage"]),
                }
            )
    assert result["cases"] == expected_cases


def test_reference_locators_point_to_the_synthetic_sources():
    for path in DATASET.glob("*/reference.json"):
        reference = json.loads(path.read_bytes())
        for locator in reference["evidence"].values():
            name, symbol = locator.split("#", 1)
            source = (path.parent / name).resolve()
            assert source.is_relative_to(path.parent / "source")
            assert symbol and symbol in source.read_text(encoding="utf-8")


@pytest.fixture
def dataset(tmp_path):
    # The evaluator needs neither source files nor the test oracle.
    return shutil.copytree(
        DATASET,
        tmp_path / "data",
        ignore=shutil.ignore_patterns("expected.json", "source"),
    )


def test_prohibition_and_wrong_evidence_count_as_one_error(dataset):
    path = dataset / "api/candidates/with_kafka.json"
    data = json.loads(path.read_bytes())
    data["facts"][1]["evidence_id"] = "list-route"
    path.write_text(json.dumps(data))
    rows = report.evaluate(dataset)["cases"]
    case = next(row for row in rows if row["candidate_id"] == "with_kafka")
    assert case["errors"] == metric(1, 2)
    assert case["findings"] == [
        {"id": "production-kafka", "reason": "evidence_mismatch"},
        {"id": "production-kafka", "reason": "test_only"},
    ]


def test_planned_cases_survive_missing_and_invalid_inputs(dataset):
    api = dataset / "api/candidates"
    (api / "duplicate.json").unlink()
    (api / "list_only.json").write_bytes(b'{"facts":')
    (api / "with_kafka.json").write_bytes((api / "valid.json").read_bytes())
    (dataset / "library/reference.json").write_bytes(b"{}")
    result = report.evaluate(dataset)
    assert result["by_kind"]["api"] == summary(
        2, (0, 2), (2, 4), missing_candidate=1, invalid_json=1, invalid_candidate=1
    )
    assert result["by_kind"]["library"] == summary(
        0, (0, 0), (0, 0), invalid_reference=2
    )
    assert result["overall"] == summary(
        6,
        (5, 15),
        (6, 10),
        missing_candidate=1,
        invalid_json=1,
        invalid_candidate=1,
        invalid_reference=2,
    )
    failures = {}
    for case in result["cases"]:
        if case["status"] == "unscored":
            failures[case["case_id"], case["candidate_id"]] = case["failure"]
            for key in ("findings", "covered", "missing", "errors", "coverage"):
                assert case[key] is None
    assert failures == {
        ("api", "duplicate"): "missing_candidate",
        ("api", "list_only"): "invalid_json",
        ("api", "with_kafka"): "invalid_candidate",
        ("library", "valid"): "invalid_reference",
        ("library", "internal"): "invalid_reference",
    }
    assert len(result["cases"]) == 11


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        (
            b'{"case_id":"api","candidate_id":"empty","facts":[],"facts":[]}',
            "invalid_json",
        ),
        (b'{"case_id":"api","candidate_id":"empty"}', "invalid_candidate"),
        (b'{"case_id":"batch","candidate_id":"empty","facts":[]}', "invalid_candidate"),
    ],
)
def test_bad_input_is_never_treated_as_empty(dataset, content, reason):
    (dataset / "api/candidates/empty.json").write_bytes(content)
    result = report.evaluate(dataset)
    assert result["overall"] == summary(10, (7, 21), (10, 16), **{reason: 1})


def test_processing_failure_is_local_and_not_a_zero_score(monkeypatch):
    original = report.score

    def fail_one(reference, candidate):
        if candidate.candidate_id == "empty":
            raise RuntimeError("not for the report")
        return original(reference, candidate)

    monkeypatch.setattr(report, "score", fail_one)
    result = report.evaluate(DATASET)
    assert result["overall"] == summary(10, (7, 21), (10, 16), processing_error=1)
    assert "not for the report" not in json.dumps(result)


def run_cli(dataset, *args):
    return subprocess.run(
        [sys.executable, "-m", "proofreadme", "--dataset", dataset, *args],
        capture_output=True,
        check=False,
    )


def test_cli_reproducible_bytes_and_input_order(dataset, tmp_path):
    output = tmp_path / "reports/evaluation.json"
    first = run_cli(dataset, "--output", output)
    assert first.returncode == 0, first.stderr
    second = run_cli(dataset)
    assert second.returncode == 0, second.stderr
    assert output.read_bytes() == second.stdout
    assert json.loads(second.stdout) == report.evaluate(DATASET)
    assert str(tmp_path).encode() not in second.stdout

    path = dataset / "manifest.json"
    data = json.loads(path.read_bytes())
    data["cases"].reverse()
    for case in data["cases"]:
        case["candidates"].reverse()
    path.write_text(json.dumps(data))
    assert run_cli(dataset).stdout == second.stdout


def test_cli_failure_exit_codes(dataset):
    (dataset / "batch/reference.json").unlink()
    partial = run_cli(dataset)
    assert partial.returncode == 1
    assert json.loads(partial.stdout)["overall"]["failures"] == {"missing_reference": 2}

    (dataset / "manifest.json").write_bytes(b"{}")
    invalid = run_cli(dataset)
    assert invalid.returncode == 2
    assert invalid.stderr and not invalid.stdout
