"""The runner must never credit a broken setup or a surviving change."""

import pytest

from tools.mutations import CHANGES, classify, summarize


@pytest.mark.parametrize(
    ("status", "xml", "expected"),
    [
        (
            1,
            '<testcase name="x"><failure message="assert False"/></testcase>',
            "detected",
        ),
        (1, '<testcase name="x"><error/></testcase>', "unevaluated"),
        (
            1,
            '<testcase name="x"><failure message="KeyError"/></testcase>',
            "unevaluated",
        ),
        (1, "", "unevaluated"),
        (0, "", "unevaluated"),
        (5, '<testcase name="x"/>', "unevaluated"),
        (0, '<testcase name="x"/>', "passed"),
    ],
)
def test_outcome_requires_evidence(status, xml, expected):
    assert classify(status, f"<testsuite>{xml}</testsuite>")[0] == expected


def test_mutation_plan_and_exhaustive_accounting():
    assert len({item.name for item in CHANGES}) == len(CHANGES)
    assert {item.name for item in CHANGES if item.equivalent} == {"positive_integer"}
    assert {f"constant_{value}" for value in ("COMPLETE", "REJECT", "PARTIAL")} <= {
        item.name for item in CHANGES
    }
    rows = [
        {"status": value}
        for value in ("detected", "equivalent", "missed", "unevaluated")
    ]
    assert summarize(rows) == {
        "planned": 4,
        "detected": 1,
        "missed": 1,
        "equivalent": 1,
        "unevaluated": 1,
    }


def test_changes_are_single_replacements_with_current_sources():
    from tools.mutations import ROOT

    assert len(CHANGES) == 19
    for change in CHANGES:
        source = (ROOT / "proofreadme" / change.path).read_text()
        assert source.count(change.old) == 1
        modified = source.replace(change.old, change.new)
        assert modified != source
        compile(modified, change.path, "exec")


def test_unavailable_control_keeps_every_row(monkeypatch):
    from tools import mutations

    monkeypatch.setattr(mutations, "run", lambda *_: ("unevaluated", "test_error"))
    result = mutations.measure(original=False)
    assert not result["baseline_passed"]
    assert result["totals"]["unevaluated"] == len(CHANGES)
    assert all(item["detail"] == "baseline_failed" for item in result["cases"])


def test_setup_failure_is_not_a_kill(monkeypatch):
    from tools import mutations

    def unavailable(*args, **kwargs):
        raise OSError("synthetic")

    monkeypatch.setattr(mutations.shutil, "copytree", unavailable)
    assert mutations.trial([], CHANGES[0]) == ("unevaluated", "copy_error")
    assert mutations.measure(original=True)["totals"]["unevaluated"] == 19
