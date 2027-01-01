"""Handwritten goals and structural perturbations for the five-slot summary."""

import json
from pathlib import Path

import pytest

from proofreadme.analysis import analyze
from proofreadme.analysis.scanner import scan
from proofreadme.generation import generate, save
from proofreadme.publication_report import publication
from proofreadme.verification import Context, run_verification
from proofreadme.verification.binding import trace

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def selected(store):
    audit, _ = generate(store)
    by_id = {f.id: f for f in store.facts}
    return [by_id[c.fact_id].object for c in audit.sections.features]


def write(root, name, text, scope="main"):
    source = root / f"src/{scope}/java/example/{name}.java"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text(f"package example; {text}")


def test_renamed_routes_and_reversed_input_preserve_the_menu(tmp_path):
    write(
        tmp_path,
        "Catalog",
        """import jakarta.ws.rs.*;
@Path("/v3/parts") public interface Catalog {
    @DELETE @Path("/{key}/a/{a}") void a();
    @DELETE @Path("/{key}/b/{b}") void b();
    @DELETE @Path("/{key}/c/{c}") void c();
    @DELETE @Path("/{key}") void remove();
    @GET String list();
    @GET @Path("/{key}") String one();
    @POST void create();
    @POST @Path("/{key}/publish") void publish();
    @PUT @Path("/{key}") void replace();
}""",
    )
    store = analyze(tmp_path)
    assert not store.unresolved
    menu = selected(store)
    assert set(menu) == {
        "GET /v3/parts/{key}",
        "POST /v3/parts",
        "PUT /v3/parts/{key}",
        "DELETE /v3/parts/{key}",
        "POST /v3/parts/{key}/publish",
    }
    assert set(menu[:2]) == {"GET /v3/parts/{key}", "POST /v3/parts"}
    store.facts.reverse()
    store.evidence.reverse()
    assert selected(store) == menu


def test_maintenance_jobs_are_kept_when_there_is_room(tmp_path):
    folder = tmp_path / "src/main/resources/META-INF/batch-jobs"
    folder.mkdir(parents=True)
    names = {"sendMessages", "syncProducts", "formatRows", "fetchMail", "buildIndex"}
    for name in sorted(names | {"cleanupHistory", "archiveLogs"}):
        (folder / f"{name}.xml").write_text(
            f'<job xmlns="https://jakarta.ee/xml/ns/jakartaee" id="{name}"/>'
        )
    assert set(selected(analyze(tmp_path))) == names
    for name in ["sendMessages", "fetchMail"]:
        (folder / f"{name}.xml").unlink()
    assert {"cleanupHistory", "archiveLogs"} <= set(selected(analyze(tmp_path)))


def test_public_contracts_use_distinct_local_record_signatures(tmp_path):
    for name in ["A", "B", "Start", "End", "Point", "Link"]:
        write(tmp_path, name, f"public record {name}(int value) {{}}")
    for name, method in {
        "Forward": "End apply(Start s);",
        "Reverse": "Start apply(End e);",
        "Track": "Link map(Point p, Start s);",
        "Format": "String format(End e);",
        "Describe": "String apply(Start s);",
        "Other": "B apply(A a);",
    }.items():
        write(tmp_path, name, f"public interface {name} {{ {method} }}")
    write(tmp_path, "Fake", "public interface Fake { A use(B b); }", scope="test")
    store = analyze(tmp_path)
    assert not store.unresolved
    assert set(selected(store)) == {
        f"example.{n}" for n in ["Forward", "Track", "Other", "Start", "End"]
    }
    assert trace(scan(tmp_path), store)
    store.signature_records.clear()
    assert not trace(scan(tmp_path), store)


@pytest.mark.parametrize(
    "body",
    [
        "private A hide(B b) { return null; }",
        "<A, B> A apply(B b);",
        "class A {} class B {} A apply(B b);",
        "A[] apply(B[] b);",
    ],
)
def test_ignore_shadowed_private_and_indirect_record_types(tmp_path, body):
    for name in "AB":
        write(tmp_path, name, f"public record {name}(int x) {{}}")
    write(tmp_path, "Reader", f"public interface Reader {{ {body} }}")
    assert not analyze(tmp_path).signature_records


def test_old_version_and_forged_ranking_are_not_accepted(tmp_path, syntax):
    repo = FIXTURES / "benchmark/analysis/api-many/source"
    context = Context.model_validate_json(
        (FIXTURES / "verification/api-many.json").read_bytes()
    )
    result = run_verification(repo, context, bind_context=True)
    assert publication(result)["decision"] == "PARTIAL"
    folder = tmp_path / "old"
    save(folder, result.audit, result.files, result.store)
    saved = result.audit.model_dump()
    for policy in ("rules-2", "rules-3"):
        saved["policy_version"] = policy
        if policy == "rules-3":
            saved["sections"]["features"].reverse()
        (folder / "audit.json").write_text(json.dumps(saved))
        blocked = run_verification(repo, context, from_dir=folder)
        assert publication(blocked)["decision"] == "REJECT"


@pytest.mark.parametrize("bound", [False, True])
@pytest.mark.parametrize("same_set", [False, True])
def test_ai_retains_distinct_operations_and_overview(
    tmp_path, monkeypatch, bound, same_set, syntax
):
    from proofreadme.single import run

    repo = FIXTURES / "benchmark/analysis/api-many/source"
    ctx = FIXTURES / "verification/api-many.json"
    monkeypatch.setenv("PROOFREADME_MODEL", "ollama:example")
    monkeypatch.delenv("PROOFREADME_OLLAMA_URL", raising=False)

    def respond(provider, model, url, key, system, prompt, output):
        message = json.loads(prompt)
        if output.__name__ == "Choices":
            if same_set:
                return output(features=[1, 5, 14, 15, 18])
            return output(features=[item["id"] for item in message["candidates"][:5]])
        return output(
            version=message["version"],
            request_id=message["request_id"],
            features=message["selected"],
            descriptions=[],
        )

    monkeypatch.setattr("proofreadme.connection.ask", respond)
    out = tmp_path / "proposal"
    info = run(repo, out, ai=True, context=ctx if bound else None)
    assert info["ai"]["fallback"] == (None if same_set else "protected_features")
    assert info["ai"]["selection"]["accepted"] == (5 if same_set else 0)
    audit = json.loads((out / "audit.json").read_bytes())
    sections = (audit if bound else audit["selection"])["sections"]
    assert sections["features"][:2] == sections["overview"]
    refs = {
        f["id"]: f["object"]
        for f in json.loads((out / "evidence.json").read_bytes())["facts"]
    }
    assert [refs[c["fact_id"]] for c in sections["overview"]] == [
        "GET /reservations/{id}",
        "POST /reservations",
    ]
    monkeypatch.setattr(
        "proofreadme.connection.ask", lambda *a: pytest.fail("resampled")
    )
    readme = (out / "README.md").read_bytes()
    assert b"POST /reservations/{id}/confirm" in readme
    assert b"DELETE /reservations/{id}/guests" not in readme
    if bound:
        result = run_verification(
            repo,
            Context.model_validate_json(ctx.read_bytes()),
            from_dir=out,
            ai_digest=info["ai_digest"],
        )
        assert publication(result)["decision"] == "PARTIAL"
        assert result.audit.selection_fallback is not same_set
    else:
        run(repo, tmp_path / "replay", replay=out / "audit.json")
        assert (tmp_path / "replay/README.md").read_bytes() == readme


def test_mixed_overview_keeps_http_without_a_path_parameter(tmp_path):
    write(
        tmp_path / "api",
        "Api",
        """import jakarta.ws.rs.*; import core.Shape;
@Path("/items") public interface Api {
    @GET @Path("/a") Shape a();
    @GET @Path("/b") Shape b();
    @GET @Path("/c") Shape c();
    @GET @Path("/d") Shape d();
    @GET @Path("/e") Shape e();
}""",
    )
    folder = tmp_path / "common/src/main/java/core"
    folder.mkdir(parents=True)
    (folder / "Shape.java").write_text("package core; public record Shape(int x) {}")
    jobs = tmp_path / "batch/src/main/resources/META-INF/batch-jobs"
    jobs.mkdir(parents=True)
    (jobs / "daily.xml").write_text(
        '<job xmlns="https://jakarta.ee/xml/ns/jakartaee" id="daily"/>'
    )
    store = analyze(tmp_path)
    assert not store.unresolved
    menu = selected(store)
    assert "core.Shape" in menu
    assert set(menu[:2]) == {"GET /items/a", "daily"}


def test_ai_does_not_replace_a_dedicated_action_with_a_nested_collection():
    from proofreadme.generation.selection import prepare
    from proofreadme.generation.staged import Plan
    from proofreadme.verification.ai import protected_order

    store = analyze(FIXTURES / "benchmark/analysis/api-many/source")
    pool = prepare(store)
    # Same module and verbs, but the guests resource already has multiple methods.
    ids, fallback = protected_order(store, pool, Plan(selected=[1, 4, 14, 16, 18]))
    assert fallback
    assert "POST /reservations/{id}/confirm" in {
        pool.candidates[i - 1].object for i in ids
    }
    ids, fallback = protected_order(store, pool, Plan(selected=[1, 4, 14, 15, 18]))
    assert not fallback and ids == [1, 4, 14, 15, 18]


@pytest.mark.parametrize("prefix", ["Alpha", "Zulu"])
@pytest.mark.parametrize("record", [True, False])
def test_utility_mains_do_not_displace_public_contract(tmp_path, prefix, record):
    for name in ("Input", "Result"):
        code = (
            f"public record {name}(int value) {{}}"
            if record
            else f"public class {name} {{}}"
        )
        write(tmp_path, name, code)
    write(tmp_path, "Calculate", "public interface Calculate { Result cost(Input x); }")
    for i in range(6):
        name = f"{prefix}{i}"
        write(
            tmp_path,
            name,
            f"public class {name} {{ public static void main(String[] args) {{}} }}",
        )
    menu = selected(analyze(tmp_path))
    assert {"example.Calculate", "example.Input", "example.Result"} <= set(menu)


def test_job_titles_beat_undocumented_entry_points(tmp_path):
    for i in range(7):
        heading = "/** ジョブ名：明細作成 */\n" if i == 6 else ""
        write(
            tmp_path,
            f"Task{i}",
            f"\n{heading}public class Task{i} {{ public static void main(String[] args) {{}} }}",
        )
    assert "example.Task6" in selected(analyze(tmp_path))


def test_prefer_distinct_documented_types_across_modules(tmp_path):
    for module in ["sales", "returns"]:
        (tmp_path / module).mkdir()
        (tmp_path / module / "pom.xml").write_text(
            "<project><modelVersion>4.0.0</modelVersion><groupId>demo</groupId><artifactId>"
            + module
            + "</artifactId><version>1</version></project>"
        )
        for name in ["A", "B", "C"]:
            write(
                tmp_path / module,
                name,
                f"public class {name} {{ public String getJobName() {{return null;}} }}",
            )
        write(
            tmp_path / module,
            "Tool",
            "public class Tool { public static void main(String[] args) {} }",
        )
    store = analyze(tmp_path)
    menu = selected(store)
    assert len(menu) == 5 and len(set(menu[:2])) == 2
    assert "example.Tool" not in menu
