import json
import socket
import sys
from pathlib import Path

import pytest

from tools import phase7

SAVED = Path("docs/experiments/phase7")


@pytest.fixture
def results(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("unexpected network")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
    return phase7.evaluate(tmp_path / "comparison")


def test_complete_matrix_and_saved_replay(results):
    assert results["planned"] == results["completed"] == 30
    assert results["failed"] == 0
    assert results == json.loads((SAVED / "comparison.json").read_bytes())
    assert len(results["cases"]) == 30
    for r in results["cases"]:
        assert r["rerender"] and r["reinference_change"] is None
        assert r["inferences"] == 0
        assert r["tokens"] is None and r["cost"] is None
        assert r["preview"] == (r["method"] != "fixed" or r["format"] == "custom")
        assert r["errors"] == r["untraceable"] == []
        assert r["mock_calls"] == 0 or r["method"] == "direct"
        if r["case"] == "batch":
            expected = 0 if not r["preview"] else 4
            assert len(r["included"]) == expected
            assert len(r["selection_misses"]) == 4 - expected
        if r["case"] == "sparse":
            assert r["unknown"] and not r["included"]
        if r["case"] == "mixed":
            assert len(r["analysis_misses"]) == 1
        if r["case"] == "api":
            assert len(r["included"]) == (2 if r["method"] == "fixed" else 5)


def test_failure_accounting(tmp_path, monkeypatch):
    original = phase7.trial

    def injected(case, method, fmt, *args):
        if (case, method, fmt) == ("mixed", "agent", "custom"):
            raise OSError("private details")
        return original(case, method, fmt, *args)

    monkeypatch.setattr(phase7, "trial", injected)
    result = phase7.evaluate(tmp_path / "failures")
    assert result["planned"] == len(result["cases"]) == 30
    assert result["completed"] == 29 and result["failed"] == 1
    assert "private details" not in str(result)
    failed = [r for r in result["cases"] if not r["completed"]]
    assert failed[0]["included"] is None and failed[0]["errors"] is None


def test_negative_controls(results):
    assert results["controls"] == {
        "crossed_io": "wrong_evidence",
        "schedule": "unsupported_text",
        "altered_template": "rejected",
        "stale": "rejected",
        "invalid_model": "retry_limit",
        "execution_failure": "failed",
    }


def test_missing_source_keeps_all_six_rows(tmp_path, monkeypatch):
    monkeypatch.setitem(phase7.SOURCES, "batch", tmp_path / "absent")
    result = phase7.evaluate(tmp_path / "comparison")
    assert result["failed"] == 6
    assert result["controls"] == {"status": "unavailable"}
    assert all(t["expected"] == 12 and t["unscored"] == 4 for t in result["totals"])


def test_examples_markdown_line_length():
    for name in (SAVED / "batch").rglob("README.md"):
        assert all(len(line) <= 80 for line in name.read_text().splitlines()), name


def test_fixed_does_not_require_mock_recordings(tmp_path, monkeypatch):
    for name in ("outline.md", "expected.json"):
        (tmp_path / name).write_bytes((phase7.DATA / name).read_bytes())
    monkeypatch.setattr(phase7, "DATA", tmp_path)
    for fmt in ("standard", "custom"):
        row = phase7.measure("api", "fixed", fmt, tmp_path)
        assert row["completed"] and row["rerender"]
        assert row["included"] == ["lookup", "cancel"]
        assert row["mock_calls"] == row["inferences"] == 0


def test_zero_call_direct_still_validates_recording(tmp_path, monkeypatch):
    recordings = json.loads((phase7.DATA / "responses.json").read_bytes())
    path = tmp_path / "responses.json"
    monkeypatch.setattr(phase7, "DATA", tmp_path)
    path.write_text(json.dumps(recordings))
    valid = phase7.measure("sparse", "direct", "standard", tmp_path)
    assert valid["completed"] and valid["mock_calls"] == 0
    record = recordings["sparse"]["standard"]
    for key in ("snapshot", "template_id", "version"):
        recordings["sparse"]["standard"] = {**record, key: "stale"}
        path.write_text(json.dumps(recordings))
        row = phase7.measure("sparse", "direct", "standard", tmp_path)
        assert not row["completed"], key
        assert row["included"] is None and row["errors"] is None


def test_missing_control_field_keeps_all_results(tmp_path, monkeypatch):
    original = phase7.exchange
    controls = phase7.controls

    def without_output(*args, **kwargs):
        request = original(*args, **kwargs)
        request["fields"] = [f for f in request["fields"] if f["target"] != "output"]
        return request

    def incomplete_controls():
        with monkeypatch.context() as scoped:
            scoped.setattr(phase7, "exchange", without_output)
            return controls()

    monkeypatch.setattr(phase7, "controls", incomplete_controls)
    out = tmp_path / "comparison"
    result = phase7.evaluate(out)
    assert result["planned"] == result["completed"] == len(result["cases"]) == 30
    assert result["controls"] == {"status": "unavailable"}
    assert json.loads((out / "comparison.json").read_bytes()) == result


def test_missing_control_key_fails_cli(tmp_path, monkeypatch):
    # Both stale and altered_template normally report "rejected".
    # Dropping one leaves the same set of values, but loses a required control.
    checks = phase7.controls()
    assert checks.pop("stale") == checks["altered_template"] == "rejected"
    monkeypatch.setattr(phase7, "controls", lambda: checks)
    monkeypatch.setattr(sys, "argv", ["phase7", "--output-dir", str(tmp_path / "out")])
    assert phase7.main() == 1
