"""Test the selection boundary without prompts containing answers or source files."""

import json
from pathlib import Path

import pytest

from proofreadme.analysis import analyze
from proofreadme.generation import generate_baseline, render
from proofreadme.generation.selection import prepare
from proofreadme.generation.staged import choose_features
from proofreadme.generation_report import check_accounting


class Last:
    adapter = "offline"

    def __init__(self, replies=None):
        self.requests = []
        self.replies = replies or {}

    def describe(self):
        return {"model": "reverse:test"}

    def complete(self, *, system, prompt, schema, seed):
        payload = json.loads(prompt)
        self.requests.append((system, prompt, schema, seed))
        reply = self.replies.get(len(self.requests))
        if isinstance(reply, Exception):
            raise reply
        if reply is not None:
            return reply
        ids = [row["id"] for row in payload["candidates"]]
        return json.dumps({"features": ids[:-6:-1]})


def library(root, n):
    for i in range(n):
        name = f"Example{i:04}"
        (root / f"{name}.java").write_text(
            f"package sample; public class {name} {{ /* secret=hidden */ }}"
        )
    return analyze(root, "independent")


@pytest.mark.parametrize("size", range(7))
def test_boundaries(tmp_path, size):
    store = library(tmp_path, size)
    baseline, files = generate_baseline(store)
    for method in ("rules", "diverse", "staged"):
        model = Last()
        audit, plan = choose_features(store, prepare(store), method, 23, model=model)
        assert len(model.requests) == int(method == "staged" and size > 5)
        assert not plan.fallback
        assert len(audit.sections.features) == min(5, size)
        if size <= 5 or method == "rules":
            assert (audit, render(store, audit)) == (baseline, files)
        elif method == "staged":
            assert plan.selected == [2, 3, 4, 5, 6]
        assert audit.sections.model_dump(
            exclude={"features"}
        ) == baseline.sections.model_dump(exclude={"features"})


def test_diverse_recovers_late_package(tmp_path):
    for i in range(10):
        package = "later" if i == 9 else "early"
        (tmp_path / f"Item{i}.java").write_text(
            f"package {package}; public class Item{i} {{}}"
        )
    store = analyze(tmp_path)
    audit, plan = choose_features(store, prepare(store), "diverse", 47)
    assert not plan.calls and plan.selected == [1, 2, 3, 4, 10]
    check_accounting(store, audit)


@pytest.fixture(scope="module")
def many(tmp_path_factory):
    return library(tmp_path_factory.mktemp("library"), 601)


def test_no_truncation_and_original_ids(many):
    pool = prepare(many)
    model = Last()
    audit, plan = choose_features(many, pool, "staged", 47, model=model)
    assert len(plan.levels) >= 3 and plan.selected == list(range(597, 602))
    assert [c.model_dump() for c in audit.sections.features] == [
        {"fact_id": f.id, "evidence_id": f.evidence_id} for f in pool.candidates[-5:]
    ]
    assert not plan.fallback and len(plan.calls) == len(model.requests)
    current = list(range(1, 602))
    for stage, survivors in enumerate(plan.levels, 1):
        calls = [c for c in plan.calls if c.stage == stage]
        assert [i for c in calls for i in c.offered] == current
        assert survivors == sorted(i for c in calls for i in c.selected)
        assert len(survivors) < len(current)
        current = survivors
    for system, prompt, schema, seed in model.requests:
        assert seed == 47 and len((system + prompt).encode()) <= 3500
        assert not any(
            word in prompt for word in ("secret", "hidden", "independent", ".java")
        )
        assert schema["additionalProperties"] is False
        assert schema["required"] == ["features"]
        assert schema["properties"]["features"]["minItems"] == 5
        for candidate in json.loads(prompt)["candidates"]:
            assert candidate == {
                "id": candidate["id"],
                "module": ".",
                "relation": "declares_class",
                "object": f"sample.Example{candidate['id'] - 1:04}",
            }
    assert choose_features(many, pool, "staged", 47, replay=plan) == (audit, plan)
    bad = plan.model_copy(deep=True)
    bad.calls[-1].selected[0] = 1  # Valid global ID eliminated earlier.
    with pytest.raises(ValueError):
        choose_features(many, pool, "staged", 47, replay=bad)


@pytest.mark.parametrize(
    ("reply", "error"),
    [
        ('{"features":[1,2,3,4,true]}', "invalid_format"),
        ('{"features":[1,2,3,4,5.0]}', "invalid_format"),
        ('{"features":[],"features":[1,2,3,4,5]}', "invalid_format"),
        ('{"features":[1,2,3,4,5],"prose":"hidden"}', "invalid_format"),
        ('{"features":[1,2,3,4,4]}', "duplicate_id"),
        ('{"features":[1,2,3,4,601]}', "unknown_id"),
        ('{"features":[1,2,3,4]}', "wrong_count"),
        ('{"features":[1,2,3,4,5,6]}', "over_budget"),
        ("[" * 5000, "invalid_format"),
    ],
)
def test_invalid_choices_are_not_saved(many, reply, error):
    model = Last({1: reply, 2: reply, 3: reply})
    audit, plan = choose_features(many, prepare(many), "staged", 11, model=model)
    assert plan.fallback and audit == generate_baseline(many)[0]
    assert [c.error for c in plan.calls] == [error] * 3
    assert plan.retries == 2 and plan.selected == [1, 2, 3, 4, 5]
    assert "hidden" not in plan.model_dump_json()
    assert json.loads(model.requests[1][1])["previous_error"] == error
    assert choose_features(many, prepare(many), "staged", 11, replay=plan) == (
        audit,
        plan,
    )


def test_case_wide_retry_budget_and_late_failure(many):
    model = Last({1: "x", 3: "x", 5: "x"})
    fixed, plan = choose_features(many, prepare(many), "staged", 11, model=model)
    assert plan.fallback and plan.retries == 2 and len(plan.calls) == 5
    assert fixed == generate_baseline(many)[0]
    model = Last({2: OSError("hidden")})
    _, plan = choose_features(many, prepare(many), "staged", 11, model=model)
    assert plan.fallback and len(plan.calls) == 2 and plan.retries == 0
    assert (
        plan.calls[-1].error == "model_error" and "hidden" not in plan.model_dump_json()
    )


def test_corrupted_pool_never_sent():
    store = analyze(Path("fixtures/benchmark/analysis/api-many/source"))
    pool = prepare(store)
    pool.candidates.reverse()
    model = Last()
    with pytest.raises(ValueError):
        choose_features(store, pool, "staged", 11, model=model)
    assert not model.requests


@pytest.mark.parametrize("depth", [32, 59])
def test_long_fields_shrink_when_six_fit(tmp_path, depth):
    for i in range(10):
        (tmp_path / f"Example{i}.java").write_text(
            f"package {'sample.' * depth}last; public class Example{i} {{}}"
        )
    store = analyze(tmp_path)
    model = Last()
    audit, plan = choose_features(store, prepare(store), "staged", 23, model=model)
    if depth == 32:
        assert plan.selected == [6, 7, 8, 9, 10] and len(model.requests) == 2
        assert all(
            len((s + p + json.dumps(schema)).encode()) <= 3500
            for s, p, schema, _ in model.requests
        )
    else:
        assert not model.requests and plan.fallback == "input_budget"
    assert choose_features(store, prepare(store), "staged", 23, replay=plan) == (
        audit,
        plan,
    )


def test_retry_at_final_stage_cannot_restore_eliminated_id(many):
    pool = prepare(many)
    _, original = choose_features(many, pool, "staged", 11, model=Last())
    final = len(original.calls)
    assert 1 not in original.calls[-1].offered
    bad = '{"features":[1,598,599,600,601]}'
    model = Last({final: bad})
    audit, plan = choose_features(many, pool, "staged", 11, model=model)
    assert (
        not plan.fallback and plan.retries == 1 and plan.selected == original.selected
    )
    assert plan.calls[-2].error == "unknown_id"
    assert plan.calls[-1].offered == plan.calls[-2].offered
    assert choose_features(many, pool, "staged", 11, replay=plan) == (audit, plan)
    with pytest.raises(ValueError):
        choose_features(many, pool, "staged", 23, replay=plan)
    model = Last({final: bad, final + 1: bad, final + 2: bad})
    fixed, plan = choose_features(many, pool, "staged", 11, model=model)
    assert plan.fallback == "retry_limit" and plan.levels == original.levels[:-1]
    assert plan.selected == [1, 2, 3, 4, 5] and fixed == generate_baseline(many)[0]


def test_changed_evidence_before_model(tmp_path):
    store = library(tmp_path, 6)
    pool = prepare(store)
    pool.candidates[0].evidence_id = pool.candidates[1].evidence_id
    model = Last()
    with pytest.raises(ValueError):
        choose_features(store, pool, "staged", 11, model=model)
    assert not model.requests
