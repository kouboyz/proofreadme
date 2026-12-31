"""Hand-checked control scores and malformed inputs, without reading the sealed set."""

import json
from pathlib import Path
from shutil import copytree

import pytest

from proofreadme.analysis import extract
from proofreadme.analysis.scanner import scan
from proofreadme.generation import generate_baseline
from tools.balance_controls import control_result, control_sources

KNOWN = Path("fixtures/phase6m")


def inputs(source):
    store = extract(scan(source), source.parent.name)
    return store, generate_baseline(store)[0]


def test_sources_dont_require_expectations_or_sources_to_be_opened(tmp_path):
    assert list(control_sources(tmp_path, "known")) == [
        "buoys",
        "survey",
        "spectrum",
        "tickets",
    ]
    sources = control_sources(tmp_path, "holdout")
    assert len(sources) == 16
    assert sources["mixed-04"] == tmp_path / "phase6n/mixed-04/source"
    with pytest.raises(ValueError):
        control_sources(tmp_path, "unknown")


@pytest.mark.parametrize(
    ("key", "included", "missing"),
    [
        ("buoys", ["depth", "inventory"], ["calibration", "install", "relocation"]),
        ("survey", ["output", "privacy", "release"], ["input"]),
        ("spectrum", ["band", "filtering", "frame"], ["detection", "transform"]),
        ("tickets", ["age", "report", "severity"], ["notification", "ticket"]),
    ],
)
def test_all_known_baselines_count_declarations_and_groups_separately(
    key, included, missing
):
    source = KNOWN / key / "source"
    store, audit = inputs(source)
    result, groups = control_result(source, store, audit, holdout=False)
    assert result["covered"] == included and result["missing"] == missing
    assert result["errors"] == [0, 5]
    assert result["coverage"] == [len(included), len(included) + len(missing)]
    assert result["extraction"] == [len(included) + len(missing)] * 2
    assert result["unresolved"] == result["untraced"] == result["unchecked"] == 0
    assert set(groups.values()) == set(included + missing)
    assert "primary" not in result


@pytest.fixture
def substitute(tmp_path):
    # Only a known example is used to exercise the extra scoring schema.
    root = tmp_path / "phase6n"
    source = root / "api-01/source"
    copytree(KNOWN / "buoys/source", source)
    (root / "api-01.json").write_bytes((KNOWN / "buoys.json").read_bytes())
    primary = {
        key: ["inventory", "install"] for key in control_sources(tmp_path, "holdout")
    }
    (root / "primary.json").write_text(json.dumps(primary))
    return source, *inputs(source)


def test_primary_only_changes_scoring_and_contract_digest(substitute):
    source, store, audit = substitute
    result, groups = control_result(source, store, audit, holdout=True)
    assert result["primary"] == [1, 2]
    assert result["primary_covered"] == ["inventory"]
    assert result["primary_missing"] == ["install"]
    path = source.parents[1] / "primary.json"
    primary = json.loads(path.read_bytes())
    primary["api-01"] = ["depth"]
    path.write_text(json.dumps(primary))
    changed, answers = control_result(source, store, audit, holdout=True)
    assert changed["expectation_digest"] != result["expectation_digest"]
    assert changed["primary"] == [1, 1] and changed["primary_covered"] == ["depth"]
    assert answers == groups and changed["covered"] == result["covered"]


@pytest.mark.parametrize(
    "fault",
    [
        "extra",
        "missing",
        "repeated_key",
        "empty",
        "repeated_group",
        "unknown_group",
        "all",
    ],
)
def test_primary_schema_is_strict(substitute, fault):
    source, store, audit = substitute
    path = source.parents[1] / "primary.json"
    primary = json.loads(path.read_bytes())
    if fault == "extra":
        primary["api-05"] = ["inventory"]
    if fault == "missing":
        del primary["mixed-04"]
    if fault == "empty":
        primary["api-01"] = []
    if fault == "repeated_group":
        primary["api-01"] = ["depth"] * 2
    if fault == "unknown_group":
        primary["api-01"] = ["absent"]
    if fault == "all":
        primary["api-01"] = [
            "depth",
            "inventory",
            "install",
            "calibration",
            "relocation",
        ]
    text = json.dumps(primary)
    if fault == "repeated_key":
        text = '{"api-01":["depth"],' + text[1:]
    path.write_text(text)
    with pytest.raises(ValueError):
        control_result(source, store, audit, holdout=True)


@pytest.mark.parametrize(
    "fault", ["duplicate", "evidence", "short", "absent", "gold", "source"]
)
def test_no_credit_on_inconsistent_evidence(substitute, fault):
    source, store, audit = substitute
    cited = audit.sections.features
    if fault == "duplicate":
        cited[1] = cited[0]
    if fault == "evidence":
        cited[1].evidence_id = cited[0].evidence_id
    if fault == "short":
        cited.pop()
    if fault == "absent":
        cited[1].fact_id = "f_" + "0" * 64
    if fault == "gold":
        path = source.parents[1] / "api-01.json"
        gold = json.loads(path.read_bytes())
        gold["facts"][-1]["symbol"] = "unmatched"
        path.write_text(json.dumps(gold))
    if fault == "source":
        (source / "Other.java").write_text("public class Other {}")
    with pytest.raises(ValueError):
        control_result(source, store, audit, holdout=True)
