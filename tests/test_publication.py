"""Independent decision table and properties from publication-policy.md."""

import json
from collections import Counter
from copy import deepcopy
from itertools import product
from pathlib import Path

import pytest

from proofreadme.publication import decide, parse_input

SECTIONS = ("badges", "overview", "features", "tree", "architecture", "build", "test")
FLAGS = ("snapshotMatches", "safetyPassed", "hasExecutedTests")
VALID = {"sections": dict.fromkeys(SECTIONS, "PASS"), **dict.fromkeys(FLAGS, True)}
CASES = json.loads(Path("fixtures/publication-cases.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["id"])
def test_fixed_cases(case):
    assert len(CASES) == len({item["id"] for item in CASES}) == 12
    data = deepcopy(case["input"])
    assert parse_input(json.dumps(data).encode()) == data
    assert decide(data) == case["expected"]
    assert data == case["input"]


def test_decision_table_and_properties_for_every_input():
    # Enumerate the allowed region independently, outside it all entries reject.
    table = {
        (*states, True, True, executed): "PARTIAL"
        for states in product(("PASS", "MISSING"), repeat=7)
        for executed in (True, False)
    }
    table[("PASS",) * 7 + (True, True, True)] = "COMPLETE"
    counts = Counter()
    for states in product(("PASS", "MISSING", "FAIL"), repeat=7):
        for flags in product((False, True), repeat=3):
            data = {
                "sections": dict(zip(SECTIONS, states, strict=True)),
                **dict(zip(FLAGS, flags, strict=True)),
            }
            result = decide(data)
            assert result == table.get(states + flags, "REJECT"), data
            counts[result] += 1

            matches, safe, executed = flags
            rejected = "FAIL" in states or not matches or not safe
            assert (result == "COMPLETE") == (states.count("PASS") == 7 and all(flags))
            assert (result == "REJECT") == rejected
            assert (result == "PARTIAL") == (
                not rejected and ("MISSING" in states or not executed)
            )
    assert counts.total() == 17_496
    assert counts == {"COMPLETE": 1, "PARTIAL": 255, "REJECT": 17_240}


def assert_invalid(value):
    assert decide(value) == "REJECT"
    assert parse_input(json.dumps(value)) is None


@pytest.mark.parametrize("key", [*FLAGS, "sections", *SECTIONS])
def test_missing_keys_and_wrong_types(key):
    data = deepcopy(VALID)
    container = data["sections"] if key in SECTIONS else data
    del container[key]
    assert_invalid(data)
    for value in [None, {}, [], 0, 1, 1.0, "true", "false", "pass", "PASS ", "UNKNOWN"]:
        container[key] = value
        assert_invalid(data)
    if key not in FLAGS:
        container[key] = True
        assert_invalid(data)


def test_unknown_keys_and_wrong_root():
    assert_invalid({**VALID, "complete": True})
    assert_invalid({**VALID, "sections": {**VALID["sections"], "unknown": "PASS"}})
    for value in [None, True, 1, [], [VALID], json.dumps(VALID)]:
        assert_invalid(value)


def test_strict_json():
    valid = json.dumps(VALID)
    for raw in [
        '{"safetyPassed": false, ' + valid[1:],
        valid.replace('"test":', r'"\u0074est": "FAIL", "test":'),
        valid.replace("true", "NaN"),
        valid + "{}",
        "[",
        "[" * 10_000,
        b"\xff",
        valid.encode("utf-16"),
    ]:
        assert parse_input(raw) is None
