"""Handwritten expectations for the extra exchanges after E3."""

import json
from pathlib import Path

import pytest
from test_protected import Tail, fixture, types
from test_supplement import jobs, run

from proofreadme.analysis import analyze
from proofreadme.generation import generate_baseline
from proofreadme.generation.selection import prepare

METHODS = ("job_balance", "read_balance", "update_balance")


@pytest.mark.parametrize("method", METHODS)
@pytest.mark.parametrize("key", ["buoys", "tickets"])
def test_known_exchanges_follow_e3_only_once(method, key):
    store = analyze(Path("fixtures/phase6m") / key / "source")
    selected = [1, 2, 3, 5, 6] if key == "buoys" else [1, 4, 5, 8, 9]
    original = Tail({1: json.dumps({"features": selected})})
    _, e = run(store, "library_roles", model=original)
    model = Tail({1: json.dumps({"features": selected})})
    audit, plan = run(store, method, model=model)
    assert model.requests == original.requests
    assert plan.calls == e.calls and plan.protected == e.protected
    assert plan.balance.before == e.selected == selected
    if key == "buoys":
        assert plan.selected == (selected if method == METHODS[0] else [1, 3, 5, 6, 7])
    else:
        assert plan.selected == (
            [3, 4, 5, 6, 9] if method == METHODS[2] else [1, 4, 5, 6, 9]
        )
    assert run(store, method, replay=plan) == (audit, plan)
    for field in ("before", "audit", "result"):
        bad = plan.model_copy(deep=True)
        if field == "before":
            bad.balance.before.reverse()
        elif field == "audit":
            bad.balance.steps.clear()
        else:
            bad.selected[0] = 100
        with pytest.raises(ValueError):
            run(store, method, replay=bad)


@pytest.mark.parametrize("method", METHODS)
def test_failures_do_not_balance(tmp_path, method):
    store = fixture(tmp_path, 100)
    for replies in (
        {1: OSError("private")},
        dict.fromkeys([1, 2, 3], '{"features":[1,1,2,3,4]}'),
    ):
        audit, p = run(store, method, model=Tail(replies))
        assert p.balance is None and p.fallback
        assert (
            audit == generate_baseline(store)[0]
            and "private" not in p.model_dump_json()
        )
        assert run(store, method, replay=p) == (audit, p)


@pytest.mark.parametrize("size", [0, 5, 6])
def test_balance_boundary_and_invalid_id(tmp_path, size):
    if size:
        types(tmp_path, list("ABCDEF")[:size])
    store = analyze(tmp_path)
    model = Tail({1: '{"features":[1,2,3,4,7]}'})
    _, p = run(store, "update_balance", model=model)
    if size <= 5:
        assert not model.requests and p.balance is None
    else:
        assert len(model.requests) == 2 and p.calls[0].error == "unknown_id"
        assert p.balance.before == p.selected


def test_xml_selection_ambiguous_or_already_represented(tmp_path):
    jobs(tmp_path, ["a", "b", "c"])
    types(tmp_path, ["Y", "Z", "X"])
    store = analyze(tmp_path)
    for answer in ([1, 4, 7, 8, 9], [1, 2, 4, 6, 9], [1, 2, 4, 5, 9]):
        _, p = run(store, "job_balance", reply=answer)
        assert p.selected == answer


def test_never_guess_between_duplicate_jobs(tmp_path):
    jobs(tmp_path, ["a", "b"])
    directory = tmp_path / "META-INF/batch-jobs"
    (directory / "second.xml").write_bytes((directory / "b.xml").read_bytes())
    types(tmp_path, ["X", "Y", "Z"])
    store = analyze(tmp_path)
    _, p = run(store, "job_balance", reply=[1, 3, 5, 6, 7])
    assert p.selected == [1, 3, 5, 6, 7]


@pytest.mark.parametrize("prefix", ["/parts", "/"])
def test_http_requires_exact_matching_segments_and_a_unique_target(tmp_path, prefix):
    (tmp_path / "Ops.java").write_text("""package demo;
import jakarta.ws.rs.*;
@Path("/parts")
public interface Ops {
    @GET String list();
    @GET @Path("/{id}") String detail();
    @GET @Path("/{id}/color") String option();
    @GET @Path("/{id}/kind") String kind();
    @POST void add();
    @POST @Path("/{id}/open") void open();
    @POST @Path("/{id}/close") void close();
}""")
    path = tmp_path / "Ops.java"
    path.write_text(path.read_text().replace("/parts", prefix))
    store = analyze(tmp_path)
    assert len(prepare(store).candidates) == 7
    _, p = run(store, "update_balance", reply=[1, 2, 3, 4, 5])
    assert p.selected == [1, 2, 3, 4, 5]
    assert p.balance.steps[1].status == "ambiguous"
    path.write_text(path.read_text().replace("/{id}/close", "/{id}/other/close"))
    _, p = run(analyze(tmp_path), "read_balance", reply=[1, 2, 3, 4, 5])
    assert p.selected == [1, 3, 4, 5, 6]


def test_last_read_guard_and_direct_invalid_ids():
    from proofreadme.generation.balance import balance
    from proofreadme.generation.protection import Protection

    store = analyze(Path("fixtures/phase6m/tickets/source"))
    pool = prepare(store)
    ids = [1, 4, 5, 8, 9]
    after, log = balance(
        pool, ids, [Protection(id=1, reason="parameterized_route")], METHODS[2]
    )
    assert after == [1, 4, 5, 6, 9] and log.steps[-1].status == "protected"
    for bad in (
        [1, 1, 4, 5, 8],
        [1, 4, 5, 8, 10],
        [True, 4, 5, 8, 9],
        ids[::-1],
        ids[:4],
    ):
        with pytest.raises(ValueError):
            balance(pool, bad, [], METHODS[2])


def test_large_budget_and_fallback_match_e3(tmp_path, monkeypatch):
    store = fixture(tmp_path, 120)
    first, second = Tail(), Tail()
    _, e = run(store, "library_roles", model=first)
    _, p = run(store, "update_balance", model=second)
    assert e.calls == p.calls and first.requests == second.requests
    assert len(p.levels) > 1 and p.balance.before == e.selected
    monkeypatch.setattr("proofreadme.generation.staged.INPUT_BYTES", 50)
    audit, p = run(store, "job_balance", model=Tail())
    assert (
        p.fallback == "input_budget"
        and p.balance is None
        and audit == generate_baseline(store)[0]
    )


def test_named_java_job_is_not_an_xml_alternative(tmp_path):
    jobs(tmp_path, ["first"])
    types(tmp_path, ["A", "B", "C"])
    (tmp_path / "Flow.java").write_text("""package demo;
import org.springframework.context.annotation.Bean;
import org.springframework.batch.core.job.Job;
import org.springframework.batch.core.job.builder.JobBuilder;
import org.springframework.batch.core.step.Step;
import org.springframework.batch.core.repository.JobRepository;

public class Flow {
    @Bean
    public Job run(JobRepository store, Step first) {
        return new JobBuilder("xOther", store).start(first).build();
    }
}
""")
    store = analyze(tmp_path)
    pool = prepare(store)
    assert [pool.evidence[f.evidence_id].extractor for f in pool.candidates[:3]] == [
        "batch_xml",
        "java",
        "batch_xml",
    ]
    answer = [1, 3, 4, 5, 6]
    _, p = run(store, "job_balance", reply=answer)
    assert p.selected == answer


@pytest.mark.parametrize("update", ["/{id}", "/{id}/color", "/{id}/color/more"])
def test_already_shown_put_prevents_the_last_get_exchange(tmp_path, update):
    from proofreadme.generation.balance import balance

    code = """package inventory;
import jakarta.ws.rs.*;
@Path("/assets")
public interface Endpoint {
  @GET @Path("/{id}") String read();
  @PUT @Path("PATH") void write();
  @POST void add();
  @PATCH @Path("/{id}/flag") void flag();
}"""
    (tmp_path / "Endpoint.java").write_text(code.replace("PATH", update))
    types(tmp_path, ["A", "B"])
    pool = prepare(analyze(tmp_path))
    assert [f.object for f in pool.candidates[:4]] == [
        "GET /assets/{id}",
        "PATCH /assets/{id}/flag",
        "POST /assets",
        "PUT /assets" + update,
    ]
    answer = [1, 3, 4, 5, 6]
    selected, log = balance(pool, answer, [], METHODS[2])
    assert selected == answer
    assert log.steps[-1].status == "no_match"


def test_do_not_assume_that_a_last_get_is_expendable(tmp_path):
    # An adversarial control: the only query may itself be required. This
    # documents a risk of the experimental rule without leaking labels to it.
    (tmp_path / "Inbox.java").write_text("""package demo;
import jakarta.ws.rs.*;
@Path("/messages")
public interface Inbox {
  @GET @Path("/{id}") String read();
  @POST void create();
  @PATCH @Path("/{id}/color") void color();
}""")
    jobs(tmp_path, ["digest"])
    types(tmp_path, ["A"])
    store = analyze(tmp_path)
    pool = prepare(store)
    answer = [1, 3, 4, 5, 6]
    assert pool.candidates[0].object == "GET /messages/{id}"
    assert pool.candidates[1].object == "PATCH /messages/{id}/color"
    for method in ("library_roles", "read_balance"):
        _, plan = run(store, method, reply=answer)
        assert [p.reason for p in plan.protected] == ["job"]
        assert plan.selected == answer
    audit, plan = run(store, "update_balance", reply=answer)
    assert plan.balance.before == answer
    assert plan.selected == [2, 3, 4, 5, 6] and plan.balance.steps[-1].witnesses == [3]
    assert not any(
        pool.candidates[i - 1].object.startswith("GET ") for i in plan.selected
    )
    assert run(store, "update_balance", replay=plan) == (audit, plan)
