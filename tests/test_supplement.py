"""Expected IDs from small, manually specified production declarations."""

import json

import pytest
from test_protected import Tail, fixture, types

from proofreadme.analysis import analyze
from proofreadme.generation import generate_baseline, render
from proofreadme.generation.selection import prepare
from proofreadme.generation.staged import choose_features

METHODS = ("supplement", "batch_roles", "library_roles")


def run(store, method="supplement", *, reply=None, model=None, replay=None):
    if reply:
        model = Tail({1: json.dumps({"features": reply})})
    return choose_features(
        store, prepare(store), method, 23, model=model, replay=replay
    )


def jobs(root, names):
    folder = root / "META-INF/batch-jobs"
    folder.mkdir(parents=True)
    for name in names:
        (folder / f"{name}.xml").write_text(
            f'<job xmlns="https://jakarta.ee/xml/ns/jakartaee" id="{name}" version="2.0"><step id="read"/></job>'
        )


@pytest.mark.parametrize("method", METHODS)
@pytest.mark.parametrize("size", [0, 5, 6])
def test_small_or_already_chosen(tmp_path, method, size):
    if size:
        types(tmp_path, ["A", "B", "C", "Core", "D", "E"][:size], "demo.core")
    store = analyze(tmp_path)
    model = Tail()
    audit, plan = run(store, method, model=model)
    assert not plan.changes
    if size <= 5:
        assert not model.requests and not plan.protected
        assert (audit, render(store, audit)) == generate_baseline(store)
    else:
        assert [p.id for p in plan.protected] == [4]
        assert model.requests[0][:2] == ([1, 2, 3, 4, 5, 6], 5)
        assert audit == run(store, "staged", model=Tail())[0]
    assert run(store, method, replay=plan) == (audit, plan)


def test_route_replacement_uses_segment_boundary_and_method(tmp_path):
    (tmp_path / "Ops.java").write_text("""package demo;
import jakarta.ws.rs.*;
@Path("/assets")
public interface Ops {
    @DELETE @Path("/{id}") void remove();
    @GET @Path("/path") String browse();
    @GET @Path("/path/{id}") String load();
    @GET @Path("/paths") String other();
    @POST @Path("/path/start/x") void edit();
    @PUT @Path("/paths") void save();
}""")
    store = analyze(tmp_path)
    audit, plan = run(store, model=Tail())
    assert plan.levels == [[2, 3, 4, 5, 6], [1, 2, 4, 5, 6]]
    assert plan.changes[0].model_dump() == {
        "target": 1,
        "added": 1,
        "removed": 3,
        "reason": "baseline",
        "basis": "route_variant",
    }
    assert run(store, replay=plan) == (audit, plan)


def test_protect_original_id_even_if_eliminated_in_first_round(tmp_path):
    store = fixture(tmp_path, 180)
    model = Tail()
    audit, plan = run(store, model=model)
    other = Tail()
    _, c = run(store, "staged", model=other)
    assert model.requests == other.requests and len(c.levels) >= 2
    assert c.levels == plan.levels[:-1]
    assert 4 not in c.levels[0] and plan.selected == [4, 176, 177, 178, 179]
    assert plan.changes[0].basis == "module_balance"
    assert run(store, replay=plan) == (audit, plan)
    for field, value in [
        ("added", 1),
        ("target", 2),
        ("removed", 179),
        ("basis", "xml_step"),
    ]:
        bad = plan.model_copy(deep=True)
        setattr(bad.changes[0], field, value)
        with pytest.raises(ValueError):
            run(store, replay=bad)


def test_library_preserves_interfaces_and_uses_a_bounded_final_instruction(tmp_path):
    types(tmp_path, ["A", "B", "Core", "Unit", "UnitHelper"], "demo.core")
    for name, kind in [
        ("UnitSource", "interface"),
        ("Vault", "interface"),
        ("View", "record"),
    ]:
        (tmp_path / f"{name}.java").write_text(
            f"package demo.core; public {kind} {name}{'()' if kind == 'record' else ''} {{}}"
        )
    store = analyze(tmp_path)
    prompts = []
    for method in METHODS:
        model = Tail()
        audit, plan = run(store, method, model=model)
        assert plan.levels == [[4, 5, 6, 7, 8], [3, 4, 6, 7, 8]]
        assert plan.changes[0].basis == "type_variant"
        prompts.append(model.requests[0][2])
        assert run(store, method, replay=plan) == (audit, plan)
    assert prompts[0] == prompts[1] != prompts[2]
    assert len(prompts[2].encode()) <= len(prompts[0].encode())
    assert "interface" in prompts[2].lower() and "record" in prompts[2].lower()
    with pytest.raises(ValueError):
        run(store, "batch_roles", replay=plan)


@pytest.mark.parametrize("method", METHODS)
def test_single_batch_pair_and_exactly_five_exposed_ids(tmp_path, method):
    jobs(tmp_path, ["task"])
    types(tmp_path, ["A", "B", "C", "D"])
    store = analyze(tmp_path)
    audit, plan = run(store, method, reply=[1, 3, 4, 5, 6])
    if method == "supplement":
        assert plan.selected == [1, 3, 4, 5, 6] and not plan.changes
    else:
        assert plan.selected == [1, 2, 3, 4, 5]
        assert plan.changes[0].reason == "unique_step"
        assert plan.changes[0].basis == "public_type"
    assert run(store, method, replay=plan) == (audit, plan)


def test_no_blanket_batch_protection(tmp_path):
    jobs(tmp_path, ["first", "second"])
    types(tmp_path, ["A", "B", "C"])
    store = analyze(tmp_path)
    _, plan = run(store, "batch_roles", reply=[1, 2, 5, 6, 7])
    assert not plan.changes


def test_distinct_modules_cannot_be_erased(tmp_path):
    for i in range(6):
        child = tmp_path / f"unit{i}"
        types(child, ["Sample"])
        (child / "pom.xml").write_text(
            f"<project><artifactId>unit{i}</artifactId></project>"
        )
    store = analyze(tmp_path)
    audit, plan = run(store, model=Tail())
    assert plan.selected == [2, 3, 4, 5, 6]
    assert plan.changes[0].basis == "blocked" and plan.changes[0].added is None
    assert run(store, replay=plan) == (audit, plan)


@pytest.mark.parametrize("method", METHODS)
def test_failure_abandons_all_replacements(tmp_path, method):
    store = fixture(tmp_path, 100)
    for replies, code in [
        ({2: OSError("hidden")}, "model_error"),
        (dict.fromkeys([1, 2, 3], '{"features":[1,2,3,4,4]}'), "retry_limit"),
    ]:
        audit, plan = run(store, method, model=Tail(replies))
        assert plan.fallback == code and not plan.changes
        assert (
            audit == generate_baseline(store)[0]
            and "hidden" not in plan.model_dump_json()
        )
        assert run(store, method, replay=plan) == (audit, plan)


def test_exchange_parented_xml_only_with_matching_job(tmp_path):
    jobs(tmp_path, ["one", "two"])
    types(tmp_path, ["X", "Y", "Z"])
    store = analyze(tmp_path)
    # Job one is missing, but read of Job two is redundant.
    audit, plan = run(store, "batch_roles", reply=[2, 3, 4, 5, 6])
    assert plan.changes[0].basis == "xml_step"
    assert plan.selected == [1, 2, 3, 5, 6]
    assert run(store, "batch_roles", replay=plan) == (audit, plan)


def test_sole_module_prevents_reinserting_xml_step():
    from pathlib import Path

    store = analyze(Path("fixtures/benchmark/analysis/mixed-skew/source"))
    audit, plan = run(store, "batch_roles", reply=[1, 7, 10, 11, 12])
    assert plan.selected == [1, 3, 7, 10, 12]
    assert [c.basis for c in plan.changes] == ["xml_step", "blocked"]
    assert run(store, "batch_roles", replay=plan) == (audit, plan)


def test_library_partition_and_intermediate_requests_match_c(tmp_path):
    types(tmp_path, [f"Port{i:04}" for i in range(100)])
    for name in ("Alpha", "Beta"):
        (tmp_path / f"{name}.java").write_text(
            f"package sample; public interface {name} {{}}"
        )
    (tmp_path / "Node.java").write_text("package sample; public record Node() {}")
    store = analyze(tmp_path)
    c, e = Tail(), Tail()
    run(store, "staged", model=c)
    audit, plan = run(store, "library_roles", model=e)
    assert len(c.requests) > 1 and c.requests[:-1] == e.requests[:-1]
    assert (
        c.requests[-1][0] == e.requests[-1][0]
        and c.requests[-1][2] != e.requests[-1][2]
    )
    assert run(store, "library_roles", replay=plan) == (audit, plan)


def test_batch_uniqueness_is_checked_before_deduplication(tmp_path):
    jobs(tmp_path, ["one"])
    directory = tmp_path / "META-INF/batch-jobs"
    (directory / "other.xml").write_bytes((directory / "one.xml").read_bytes())
    types(tmp_path, ["A", "B", "C", "D"])
    store = analyze(tmp_path)
    pool = prepare(store)
    assert len(pool.candidates) == 6
    assert sum(f.fact_type in {"job", "step"} for f in pool.active) == 4
    _, plan = run(store, "batch_roles", reply=[1, 3, 4, 5, 6])
    assert not plan.changes


def test_batch_exchange_cannot_remove_a_protected_public_type(tmp_path):
    from proofreadme.generation.protection import Protection
    from proofreadme.generation.supplement import supplement

    jobs(tmp_path, ["one"])
    types(tmp_path, ["A", "B", "Core"], "demo.core")
    (tmp_path / "Z.java").write_text("package demo.core; public interface Z {}")
    pool = prepare(analyze(tmp_path))
    protected = [Protection(id=5, reason="package_type")]
    chosen, changes = supplement(pool, [1, 3, 4, 5, 6], protected, batch=True)
    assert chosen == [1, 2, 3, 5, 6] and changes[0].removed == 4


def test_every_five_of_six_batch_bean_choices(tmp_path):
    from itertools import combinations
    from pathlib import Path

    source = Path("fixtures/phase6m/survey/source")
    bean = next(source.rglob("SurveyFlow.java"))
    (tmp_path / bean.name).write_bytes(bean.read_bytes())
    types(tmp_path, ["A", "B", "C", "D"], "census")
    store = analyze(tmp_path)
    assert [f.fact_type for f in prepare(store).candidates] == [
        "job",
        "step",
        "java_type",
        "java_type",
        "java_type",
        "java_type",
    ]
    for answer in combinations(range(1, 7), 5):
        for method in METHODS:
            audit, plan = run(store, method, reply=answer)
            restore_step = method != "supplement" and 2 not in answer
            if 1 not in answer or restore_step:
                assert plan.selected == [1, 2, 3, 4, 5]
                assert len(plan.changes) == 1 and plan.changes[0].removed == 6
                reason = "unique_step" if restore_step else "baseline"
                assert plan.changes[0].reason == reason
            else:
                assert plan.selected == list(answer) and not plan.changes
            assert run(store, method, replay=plan) == (audit, plan)
