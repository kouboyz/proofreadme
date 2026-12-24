import json
import socket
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
