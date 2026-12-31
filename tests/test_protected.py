"""Hand-specified declarations and expected protection, independent of benchmark gold."""

import json

import pytest

from proofreadme.analysis import analyze
from proofreadme.generation import generate_baseline, render
from proofreadme.generation.selection import prepare
from proofreadme.generation.staged import choose_features
from proofreadme.generation_report import check_accounting


class Tail:
    adapter = "offline"

    def __init__(self, errors=None):
        self.requests = []
        self.errors = errors or {}

    def describe(self):
        return {"model": "tail:test"}

    def complete(self, *, system, prompt, schema, seed):
        size = schema["properties"]["features"]["minItems"]
        ids = [row["id"] for row in json.loads(prompt)["candidates"]]
        self.requests.append((ids, size, system, prompt, schema))
        reply = self.errors.get(len(self.requests))
        if isinstance(reply, Exception):
            raise reply
        if reply is not None:
            return reply
        return json.dumps({"features": ids[::-1][:size]})


def types(root, names, package="sample"):
    root.mkdir(parents=True, exist_ok=True)
    for name in names:
        (root / f"{name}.java").write_text(
            f"package {package}; public class {name} {{ /* password=hidden */ }}"
        )


def fixture(root, n=6):
    types(
        root,
        [
            "A",
            "B",
            "C",
            "Core",
            "CoreNode",
            "CoreView",
            *[f"Z{i:04}" for i in range(n - 6)],
        ],
        "demo.core",
    )
    return analyze(root)


def select(store, method="protect_two", *, model=None, replay=None):
    return choose_features(
        store, prepare(store), method, 11, model=model, replay=replay
    )


@pytest.mark.parametrize("n", range(6))
@pytest.mark.parametrize("method", ["protect_one", "protect_two"])
def test_no_selection_under_cap(tmp_path, method, n):
    types(tmp_path, ["Core", "CoreA", "CoreB", "X", "Y"][:n], "demo.core")
    store = analyze(tmp_path)
    model = Tail()
    audit, plan = select(store, method, model=model)
    assert not model.requests and not plan.calls and not plan.protected
    assert plan.selected == list(range(1, n + 1))
    assert (audit, render(store, audit)) == generate_baseline(store)
    assert select(store, method, replay=plan) == (audit, plan)


def test_partial_protection_and_multiple_reasons_once(tmp_path):
    store = fixture(tmp_path)
    for method in ("protect_one", "protect_two"):
        model = Tail()
        audit, plan = select(store, method, model=model)
        assert [(p.id, p.reason) for p in plan.protected] == [(4, "package_type")]
        assert [(ids, n) for ids, n, *_ in model.requests] == [([1, 2, 3, 5, 6], 4)]
        assert plan.selected == [2, 3, 4, 5, 6] and plan.levels == [plan.selected]
        assert audit.sections.overview == generate_baseline(store)[0].sections.overview
        check_accounting(store, audit)
        assert select(store, method, replay=plan) == (audit, plan)


def test_absent_signal_no_filler_and_only_baseline_is_eligible(tmp_path):
    types(tmp_path, ["A", "B", "C", "D", "E", "Sample", "SampleOne", "SampleTwo"])
    store = analyze(tmp_path)
    actual = select(store, model=Tail())
    assert actual == select(store, "staged", model=Tail())
    assert not actual[1].protected


def test_precedence_and_two_protected_of_six(tmp_path):
    types(tmp_path, ["Alpha", "AlphaBar", "AlphaFoo", "Sample", "Y", "Z"])
    store = analyze(tmp_path)
    assert [p.id for p in select(store, "protect_one", model=Tail())[1].protected] == [
        4
    ]
    model = Tail()
    audit, plan = select(store, model=model)
    assert [(p.id, p.reason) for p in plan.protected] == [
        (4, "package_type"),
        (1, "type_family"),
    ]
    assert [(ids, n) for ids, n, *_ in model.requests] == [([2, 3, 5, 6], 3)]
    assert plan.selected == [1, 3, 4, 5, 6]
    assert select(store, replay=plan) == (audit, plan)


def test_api_prioritizes_less_common_verbs_then_distinct_child_paths(tmp_path):
    (tmp_path / "Api.java").write_text("""package demo;
import jakarta.ws.rs.*;
@Path("/objects")
public interface Api {
    @DELETE @Path("/{x}") void remove();
    @GET String list();
    @GET @Path("/{x}") String detail();
    @GET @Path("/{x}/a") String child();
    @GET @Path("/{x}/b") String sibling();
    @GET @Path("/{x}/c") String last();
}""")
    store = analyze(tmp_path)
    plan = select(store, model=Tail())[1]
    assert [(p.id, p.reason) for p in plan.protected] == [
        (1, "parameterized_route"),
        (4, "parameterized_route"),
    ]


def test_batch_and_mixed_prefer_another_module(tmp_path):
    (tmp_path / "pom.xml").write_text(
        "<project><artifactId>multi</artifactId></project>"
    )
    jobs = tmp_path / "META-INF/batch-jobs"
    jobs.mkdir(parents=True)
    for name in ("one", "two"):
        (jobs / f"{name}.xml").write_text(
            f'<job xmlns="https://jakarta.ee/xml/ns/jakartaee" id="{name}" version="2.0"><step id="read"/></job>'
        )
    child = tmp_path / "child"
    types(child, ["Sample", "Z"])
    (child / "pom.xml").write_text("<project><artifactId>child</artifactId></project>")
    store = analyze(tmp_path)
    assert [(p.id, p.reason) for p in select(store, model=Tail())[1].protected] == [
        (1, "job"),
        (5, "package_type"),
    ]


@pytest.mark.parametrize(
    ("bad", "code"),
    [
        ("[1,2,3,4]", "unknown_id"),
        ("[1,2,3,7]", "unknown_id"),
        ("[1,2,3,3]", "duplicate_id"),
        ("[1,2,3]", "wrong_count"),
        ("[1,2,3,5,6]", "wrong_count"),
        ("[1,2,3,true]", "invalid_format"),
    ],
)
def test_bad_remaining_ids_retried_then_fixed(tmp_path, bad, code):
    store = fixture(tmp_path)
    model = Tail(dict.fromkeys([1, 2, 3], '{"features":' + bad + "}"))
    audit, plan = select(store, model=model)
    assert [c.error for c in plan.calls] == [code] * 3
    assert plan.fallback == "retry_limit" and plan.retries == 2
    assert plan.selected == [1, 2, 3, 4, 5] and audit == generate_baseline(store)[0]
    assert select(store, replay=plan) == (audit, plan)


def test_protected_from_first_round_and_late_failure(tmp_path):
    store = fixture(tmp_path, 300)
    model = Tail()
    audit, plan = select(store, model=model)
    assert len(plan.levels) >= 3 and all(4 in ids for ids in plan.levels)
    assert plan.selected == [4, 297, 298, 299, 300]
    for i, (ids, size, system, prompt, schema) in enumerate(model.requests, 1):
        assert (
            4 not in ids and "hidden" not in prompt and 'demo.core.Core"' not in prompt
        )
        assert size == schema["properties"]["features"]["maxItems"]
        assert size == (4 if i == len(plan.calls) else 5)
        assert ("four" if size == 4 else "five") in system
        assert (
            len((system + prompt + json.dumps(schema, separators=(",", ":"))).encode())
            <= 3500
        )
    assert select(store, replay=plan) == (audit, plan)
    model = Tail({1: "x", len(plan.calls) + 1: OSError("hidden")})
    fixed, failed = select(store, model=model)
    assert failed.fallback == "model_error" and failed.retries == 1
    assert failed.levels == plan.levels[:-1] and fixed == generate_baseline(store)[0]
    assert "hidden" not in failed.model_dump_json()
    assert select(store, replay=failed) == (fixed, failed)


def test_unfit_final_request_is_not_sent(tmp_path):
    types(tmp_path, ["A", "B", "C", "Core", "Y", "Z"], "例題." * 80 + "core")
    store = analyze(tmp_path)
    model = Tail()
    audit, plan = select(store, model=model)
    assert len(plan.protected) == 1
    assert not model.requests and plan.fallback == "input_budget"
    assert audit == generate_baseline(store)[0]
    assert select(store, replay=plan) == (audit, plan)


def test_tampering_with_protection_or_stage_is_detected(tmp_path):
    store = fixture(tmp_path)
    _, plan = select(store, model=Tail())
    for field in ("id", "reason", "levels", "call", "selected"):
        bad = plan.model_copy(deep=True)
        if field == "id":
            bad.protected[0].id = 1
        elif field == "reason":
            bad.protected[0].reason = "type_family"
        elif field == "levels":
            bad.levels[0].remove(4)
        elif field == "call":
            bad.calls[0].selected[0] = 4
        else:
            bad.selected.reverse()
        with pytest.raises(ValueError):
            select(store, replay=bad)


def test_family_requires_same_package_and_module(tmp_path):
    types(tmp_path, ["Atom", "B", "C", "D"], "org.demo")
    types(tmp_path, ["Reader", "Writer"], "org.demo.AtomTools")
    store = analyze(tmp_path)
    assert len(prepare(store).candidates) == 6
    assert select(store, model=Tail()) == select(store, "staged", model=Tail())


@pytest.mark.parametrize("method", ["protect_one", "protect_two"])
@pytest.mark.parametrize("change", ["order", "evidence"])
def test_corrupt_pool_rejected_before_protection(tmp_path, method, change):
    store = fixture(tmp_path)
    pool = prepare(store)
    if change == "order":
        pool.candidates.reverse()
    else:
        pool.candidates[3].evidence_id = pool.candidates[0].evidence_id
    model = Tail()
    with pytest.raises(ValueError):
        choose_features(store, pool, method, 11, model=model)
    assert not model.requests
