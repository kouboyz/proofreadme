"""Hand-counted module coverage and versioned replay, using synthetic trees only."""

import json

import pytest
from reactor import SOURCE, context

from proofreadme.analysis import analyze
from proofreadme.generation import generate, save
from proofreadme.publication_report import publication
from proofreadme.single import run
from proofreadme.verification import run_verification
from proofreadme.verification.checks import sections
from proofreadme.verification.claims import read_claims


def write(root, path, text):
    source = root / path
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text(text)


def entries(root, modules, *, reverse=False):
    for module in reversed(modules) if reverse else modules:
        for j in reversed(range(5)) if reverse else range(5):
            write(
                root,
                f"{module}/src/main/java/Entry{j}.java",
                f"package demo{module.split('/')[-1]}; public class Entry{j} {{}}",
            )


def selected(store, audit):
    facts = {f.id: f for f in store.facts}
    result = []
    for item in audit.sections.features:
        fact = facts[item.fact_id]
        assert fact.evidence_id == item.evidence_id and fact.usage == "production"
        result.append((fact.module, fact.object))
    return result


def test_five_equal_modules_in_either_creation_order(tmp_path):
    modules = [f"m{i}" for i in range(5)]
    outputs = []
    for reverse in (False, True):
        root, output = tmp_path / f"repo{reverse}", tmp_path / f"out{reverse}"
        entries(root, modules, reverse=reverse)
        assert run(root, output)["unresolved"] == 0
        outputs.append(
            {
                file.relative_to(output): file.read_bytes()
                for file in output.rglob("*")
                if file.is_file()
            }
        )
        store = analyze(root)
        audit, files = generate(store)
        assert selected(store, audit) == [(m, f"demo{m}.Entry0") for m in modules]
        assert audit.sections.overview == audit.sections.features[:2]
        assert (output / "README.md").read_text() == files["README.md"]
        data = json.loads((output / "audit.json").read_bytes())
        assert data == audit.model_dump()
        assert (
            data["policy_version"] == "rules-3" and data["template_version"] == "ja-2"
        )
        assert data["module_coverage"] == {"numerator": 5, "denominator": 5, "rate": 1}
        assert data["module_status"] == dict.fromkeys(modules, "selected")
        assert sum(e.reason == "feature_limit" for e in audit.excluded) == 20
        for items in (store.facts, store.evidence, store.modules, store.files):
            items.reverse()
        assert generate(store) == (audit, files)
    assert outputs[0] == outputs[1]


def test_nested_index_and_audit_distinguish_omissions(tmp_path):
    modules = [f"services/m{i:02}" for i in range(20)]
    entries(tmp_path, modules)
    write(tmp_path, "support/src/test/java/Fake.java", "public class Fake {}")
    write(tmp_path, "internal/src/main/java/Hidden.java", "class Hidden {}")
    store = analyze(tmp_path)
    assert not store.unresolved
    audit, files = generate(store)
    assert [m for m, _ in selected(store, audit)] == modules[:5]
    data = audit.model_dump()
    assert data["module_coverage"] == {"numerator": 5, "denominator": 20, "rate": 0.25}
    assert data["module_status"] == {
        **dict.fromkeys(modules[:5], "selected"),
        **dict.fromkeys(modules[5:], "feature_limit"),
        "support": "out_of_scope",
        "internal": "no_candidate",
    }
    markdown = files["README.md"]
    assert "Fake" not in markdown and "Hidden" not in markdown
    tree = sections(markdown)["tree"]
    assert tree.split("モジュール索引\n\n")[1].strip().splitlines() == [
        f"- [`{m}`](./{m}/)" for m in ["internal", *modules, "support"]
    ]
    assert read_claims(sections(markdown), store, audit, files) == set()
    forged = markdown.replace("(./services/m19/)", "(./services/m18/)")
    assert read_claims(sections(forged), store, audit, files) == {"tree"}


def test_api_and_job_take_precedence_over_lower_priority_modules(tmp_path):
    entries(tmp_path, ["common", "data", "lib"])
    write(tmp_path, "sandbox/src/test/java/Fake.java", "public class Fake {}")
    write(
        tmp_path,
        "api/src/main/java/Api.java",
        """import jakarta.ws.rs.*;
@Path("/entries") public interface Api {
    @GET @Path("/a") String a();
    @GET @Path("/b") String b();
    @GET @Path("/c") String c();
    @GET @Path("/d") String d();
    @GET @Path("/e") String e();
    @GET @Path("/{id}") String detail();
}""",
    )
    write(
        tmp_path,
        "jobs/src/main/resources/META-INF/batch-jobs/run.xml",
        '<job xmlns="https://jakarta.ee/xml/ns/jakartaee" id="daily"><step id="read"/></job>',
    )
    store = analyze(tmp_path)
    assert not store.unresolved
    audit, files = generate(store)
    assert set(selected(store, audit)) == {
        ("api", "GET /entries/a"),
        ("api", "GET /entries/b"),
        ("api", "GET /entries/c"),
        ("api", "GET /entries/{id}"),
        ("jobs", "daily"),
    }
    assert "Fake" not in files["README.md"]
    assert audit.model_dump()["module_coverage"] == {
        "numerator": 2,
        "denominator": 5,
        "rate": 0.4,
    }


def test_no_candidate_rate_is_undefined(tmp_path):
    write(tmp_path, "support/src/test/java/Fake.java", "public class Fake {}")
    write(tmp_path, "internal/src/main/java/Hidden.java", "class Hidden {}")
    store = analyze(tmp_path)
    audit, files = generate(store)
    assert not audit.sections.features
    assert audit.model_dump()["module_coverage"] == {
        "numerator": 0,
        "denominator": 0,
        "rate": None,
    }
    assert not read_claims(sections(files["README.md"]), store, audit, files)


@pytest.mark.parametrize("change", ["old", "label", "status", "count", "index"])
def test_bound_replay_recomputes_policy_and_module_evidence(tmp_path, syntax, change):
    ctx = context()
    fresh = run_verification(SOURCE, ctx, bind_context=True)
    assert publication(fresh)["decision"] == "COMPLETE"
    assert fresh.report["policy_version"] == "rules-3"
    assert fresh.report["module_coverage"] == {
        "numerator": 3,
        "denominator": 3,
        "rate": 1,
    }
    folder = tmp_path / "bundle"
    save(folder, fresh.audit, fresh.files, fresh.store)

    def replay():
        return run_verification(SOURCE, ctx, bind_context=True, from_dir=folder)

    assert replay().report == fresh.report
    path = folder / "audit.json"
    audit = json.loads(path.read_bytes())
    if change == "old":
        from proofreadme.generation import generate_baseline

        legacy, old_files = generate_baseline(fresh.store)
        assert legacy.policy_version == "rules-1"
        audit = legacy.model_dump() | {"context_digest": audit["context_digest"]}
        (folder / "README.md").write_text(old_files["README.md"])
    elif change == "label":
        audit["policy_version"] = "rules-1"
    elif change == "status":
        audit["module_status"]["."] = "out_of_scope"
    elif change == "count":
        audit["module_coverage"]["numerator"] = 0
    else:
        readme = folder / "README.md"
        readme.write_text(readme.read_text().replace("(./api/)", "(./batch/)"))
    path.write_text(json.dumps(audit))
    syntax.clear()
    blocked = replay()
    assert publication(blocked)["decision"] == "REJECT"
    assert blocked.report["policy_version"] is None
    assert blocked.report["module_coverage"] is None
    assert not blocked.files and not syntax


@pytest.mark.parametrize(
    ("annotation", "suffix"), [("", ""), ('@Path("/{id}") ', "/{id}")]
)
def test_reserved_job_counts_before_distributing_tied_routes(
    tmp_path, annotation, suffix
):
    for module in ["m0", "m1", "m2", "m3", "m4"]:
        write(
            tmp_path,
            f"{module}/src/main/java/Api.java",
            f"""package demo{module}; import jakarta.ws.rs.*;
@Path("/entries") public interface Api {{
    @GET {annotation}String list();
}}""",
        )
    write(
        tmp_path,
        "m0/src/main/resources/META-INF/batch-jobs/run.xml",
        '<job xmlns="https://jakarta.ee/xml/ns/jakartaee" id="daily"/>',
    )
    store = analyze(tmp_path)
    audit, _ = generate(store)
    assert set(selected(store, audit)) == {
        ("m0", "daily"),
        ("m1", "GET /entries" + suffix),
        ("m2", "GET /entries" + suffix),
        ("m3", "GET /entries" + suffix),
        ("m4", "GET /entries" + suffix),
    }


def test_module_inventory_requires_local_source(tmp_path):
    entries(tmp_path, ["m0", "m1"])
    store = analyze(tmp_path)
    store.modules.append("nonexistent")
    with pytest.raises(ValueError, match="invalid module inventory"):
        generate(store)


def test_saved_old_selection_cannot_be_relabelled(tmp_path, syntax):
    from proofreadme.generation import generate_baseline
    from proofreadme.verification import Context

    modules = [f"m{i}" for i in range(5)]
    source = tmp_path / "multi"
    entries(source, modules)
    store = analyze(source)
    target = {
        "repository": "local",
        "commit": "1" * 40,
        "profile": "default",
        "environment": "synthetic",
        "snapshot": store.snapshot,
        "modules": modules,
    }
    ctx = Context(target=target, source=target, execution=None)
    legacy, files = generate_baseline(store)
    assert [m for m, _ in selected(store, legacy)] == ["m0"] * 5
    old = tmp_path / "old"
    save(old, legacy, files, store)
    replay = run_verification(
        source, ctx, from_dir=old, bind_context=False, baseline=True
    )
    assert replay.report["policy_version"] == "rules-1"
    assert replay.audit == legacy and replay.files == files
    assert "module_coverage" not in replay.report

    current = run_verification(source, ctx, bind_context=True)
    assert publication(current)["decision"] == "PARTIAL"
    folder = tmp_path / "changed"
    save(folder, current.audit, current.files, current.store)
    raw = current.audit.model_dump()
    raw["sections"]["features"] = legacy.sections.model_dump()["features"]
    (folder / "audit.json").write_text(json.dumps(raw))
    syntax.clear()
    blocked = run_verification(source, ctx, from_dir=folder, bind_context=True)
    assert blocked.report["issues"] == ["invalid_audit"]
    assert publication(blocked)["decision"] == "REJECT"
    assert not syntax


def test_protected_job_can_cover_a_module_without_http_routes(tmp_path):
    for i in range(4):
        write(
            tmp_path,
            f"m{i}/src/main/java/Api.java",
            f"""package demo{i}; import jakarta.ws.rs.*;
@Path("/entries") public interface Api {{
    @GET String list();
}}""",
        )
    for i in (0, 4):
        write(
            tmp_path,
            f"m{i}/src/main/resources/META-INF/batch-jobs/run.xml",
            '<job xmlns="https://jakarta.ee/xml/ns/jakartaee" id="daily"/>',
        )
    store = analyze(tmp_path)
    audit, _ = generate(store)
    assert set(selected(store, audit)) == {
        ("m4", "daily"),
        *((f"m{i}", "GET /entries") for i in range(4)),
    }
