"""Independent synthetic parent chains. No downloads or OSS fixtures."""

import hashlib
import json
import socket

import pytest
from pydantic import ValidationError

from proofreadme.analysis import analyze, extract
from proofreadme.analysis.evidence import EvidenceStore
from proofreadme.analysis.scanner import scan
from proofreadme.generation import generate, save
from proofreadme.verification import Context, run_verification
from proofreadme.verification.binding import trace

HEADER = "<project><modelVersion>4.0.0</modelVersion>"
GAV = "<groupId>org.demo</groupId><artifactId>{}</artifactId><version>1</version>"
LIB = "<groupId>org.example</groupId><artifactId>lib</artifactId>"
MANAGEMENT = (
    "<dependencyManagement><dependencies><dependency>"
    + LIB
    + "<version>${lib.version}</version><scope>${lib.scope}</scope>"
    "</dependency></dependencies></dependencyManagement>"
)


def parent(name, relative="<relativePath/>"):
    return f"<parent>{GAV.format(name)}{relative}</parent>"


def model(name, body=""):
    return (
        HEADER + GAV.format(name) + "<packaging>pom</packaging>" + body + "</project>"
    )


def child(properties="", extra="", direct="", relative="<relativePath/>"):
    return (
        HEADER + parent("base", relative) + "<artifactId>${app.artifactId}</artifactId>"
        f"<properties>{properties}</properties>{extra}"
        f"<dependencies><dependency>{LIB}{direct}</dependency></dependencies></project>"
    )


DEFAULTS = (
    "<properties><lib.version>2</lib.version><lib.scope>compile</lib.scope>"
    "<java.version>17</java.version><app.artifactId>client</app.artifactId></properties>"
    + MANAGEMENT
)
BASE = (
    parent("defaults", "") + "<properties>"
    "<maven.compiler.release>${java.version}</maven.compiler.release></properties>"
)


@pytest.fixture
def setup(tmp_path, monkeypatch):
    from proofreadme import parent_poms

    def offline(*args, **kwargs):
        pytest.fail("network in analysis")

    monkeypatch.setattr(socket, "socket", offline)
    repo = tmp_path / "src"
    cache = tmp_path / "parents"
    repo.mkdir()
    cache.mkdir()
    approved = {}
    monkeypatch.setattr(parent_poms, "pins", lambda: approved)

    def pin(name, body):
        gav = f"org.demo:{name}:1"
        sha = hashlib.sha256(body.encode()).hexdigest()
        approved[gav] = parent_poms.ParentPin(
            gav=gav,
            sha256=sha,
            url=f"https://repo.maven.apache.org/maven2/org/demo/{name}/1/{name}-1.pom",
        )
        path = cache / f"{sha}.pom"
        path.write_text(body)
        return path

    pin("defaults", model("defaults", DEFAULTS))
    pin("base", model("base", BASE))
    (repo / "pom.xml").write_text(child())
    return repo, cache, pin


def values(store, module="."):
    return {
        (f.relation, f.object, f.scope, f.usage)
        for f in store.facts
        if f.module == module
    }


def test_inheritance_overrides_trace_and_isolation(setup):
    repo, cache, pin = setup
    (repo / "pom.xml").write_text(
        child(
            "<lib.version>8</lib.version><lib.scope>test</lib.scope><java.version>21</java.version>"
        )
    )
    (repo / "other").mkdir()
    (repo / "other/pom.xml").write_text(child())
    snapshot = scan(repo, parent_cache=cache)
    store = extract(snapshot)
    assert not store.unresolved and trace(snapshot, store)
    assert store.modules == [".", "other"]
    assert {f.file for f in store.files} == {"pom.xml", "other/pom.xml"}
    common = {
        ("inherits_external", "org.demo:base:1", None, "build"),
        ("maven_project", "org.demo:client:1", None, "build"),
    }
    assert values(store) == common | {
        ("declares_dependency", "org.example:lib:8", "test", "test"),
        ("java_release", "21", None, "build"),
    }
    assert values(store, "other") == common | {
        ("declares_dependency", "org.example:lib:2", "compile", "production"),
        ("java_release", "17", None, "build"),
    }
    for link in store.external_parents:
        assert [p.gav for p in link.chain] == ["org.demo:base:1", "org.demo:defaults:1"]
        for p in link.chain:
            assert (
                hashlib.sha256((cache / (p.sha256 + ".pom")).read_bytes()).hexdigest()
                == p.sha256
            )
    assert {link.file for link in store.external_parents} == {
        "pom.xml",
        "other/pom.xml",
    }
    assert {e.file for e in store.evidence if e.symbol == "maven.compiler.release"} == {
        "maven:org.demo:base:1"
    }
    assert EvidenceStore.model_validate_json(store.model_dump_json()) == store
    assert (
        analyze(repo, parent_cache=cache).model_dump_json() == store.model_dump_json()
    )
    audit, files = generate(store)
    assert not audit.sections.architecture
    assert "org.demo:base" not in str(files) and "defaults" not in str(files)
    pin("unused", model("unused"))
    assert analyze(repo, parent_cache=cache) == store


@pytest.mark.parametrize(
    ("relative", "external"),
    [
        ("", False),
        ("<relativePath>../pom.xml</relativePath>", False),
        ("<relativePath/>", True),
        ("<relativePath> </relativePath>", True),
    ],
)
def test_empty_relative_path_ignores_matching_local_parent(setup, relative, external):
    repo, cache, _ = setup
    (repo / "pom.xml").write_text(model("base", DEFAULTS.replace(">2<", ">9<")))
    (repo / "app").mkdir()
    (repo / "app/pom.xml").write_text(child(relative=relative))
    snapshot = scan(repo, parent_cache=cache)
    store = extract(snapshot)
    assert trace(snapshot, store) and not store.unresolved
    assert bool(store.external_parents) == external
    assert (
        "declares_dependency",
        "org.example:lib:" + ("2" if external else "9"),
        "compile",
        "production",
    ) in values(store, "app")
    assert {f.object for f in store.facts if f.fact_type == "parent"} == (
        {"org.demo:base:1"} if external else {"."}
    )


def test_default_path_missing_and_mixed_local_chain(setup):
    repo, cache, _ = setup
    (repo / "pom.xml").write_text(
        child(extra="<packaging>pom</packaging>", relative="")
    )
    (repo / "app").mkdir()
    (repo / "app/pom.xml").write_text(
        child("<lib.version>3</lib.version>", relative="")
        .replace(">base<", ">client<")
        .replace("${app.artifactId}", "app")
    )
    snapshot = scan(repo, parent_cache=cache)
    store = extract(snapshot)
    assert trace(snapshot, store) and not store.unresolved
    assert (
        "declares_dependency",
        "org.example:lib:3",
        "compile",
        "production",
    ) in values(store, "app")
    assert ("inherits", ".", None, "build") in values(store, "app")
    assert [p.file for p in store.external_parents] == ["pom.xml"]
    from tools.oss_pilot import parent_evidence

    assert {
        row["value"] for row in parent_evidence(store) if row["module"] == "app"
    } == {".", "org.demo:app:1", "org.example:lib:3", "17"}


@pytest.mark.parametrize(
    "relative",
    [
        "",
        "<relativePath>../pom.xml</relativePath>",
        "<relativePath>../../etc</relativePath>",
        "<relativePath/><relativePath/>",
    ],
)
def test_local_mismatch_and_malformed_path_never_fall_back(setup, relative):
    repo, cache, _ = setup
    (repo / "pom.xml").write_text(model("wrong"))
    (repo / "app").mkdir()
    (repo / "app/pom.xml").write_text(child(relative=relative))
    store = analyze(repo, parent_cache=cache)
    assert not values(store, "app") and not store.external_parents
    assert [(i.file, i.reason) for i in store.unresolved] == [
        ("app/pom.xml", "unresolved_parent")
    ]


@pytest.mark.parametrize(
    "failure",
    [
        "disabled",
        "missing",
        "tampered",
        "cycle",
        "depth",
        "unknown",
        "doctype",
        "packaging",
        "gav",
        "expression",
        "duplicate",
        "traversal",
    ],
)
def test_chains_fail_closed_without_values(setup, failure):
    repo, cache, pin = setup
    path = pin("defaults", model("defaults", DEFAULTS))
    if failure == "disabled":
        cache = None
    if failure == "missing":
        path.unlink()
    if failure == "tampered":
        path.write_text(model("defaults", DEFAULTS.replace(">2<", ">7<")))
    if failure == "cycle":
        pin("defaults", model("defaults", parent("base")))
    if failure == "depth":
        for i in range(10):
            pin(f"d{i}", model(f"d{i}", parent(f"d{i + 1}") if i < 9 else DEFAULTS))
        pin("defaults", model("defaults", parent("d0")))
    if failure == "unknown":
        pin("defaults", model("defaults", parent("privateSecret")))
    if failure == "doctype":
        pin("defaults", "<!DOCTYPE project>" + model("defaults", DEFAULTS))
    if failure == "packaging":
        pin("defaults", model("defaults", DEFAULTS).replace(">pom<", ">jar<"))
    if failure == "gav":
        pin("defaults", model("wrong", DEFAULTS))
    if failure == "duplicate":
        pin("defaults", model("defaults", DEFAULTS + "<version>1</version>"))
    if failure in {"expression", "traversal"}:
        (repo / "pom.xml").write_text(
            child().replace(
                ">base<",
                ">${env.privateSecret}<"
                if failure == "expression"
                else ">../privateSecret<",
            )
        )
    snapshot = scan(repo, parent_cache=cache)
    store = extract(snapshot)
    assert not store.facts and not store.external_parents and trace(snapshot, store)
    assert [(i.file, i.reason) for i in store.unresolved] == [
        ("pom.xml", "unresolved_parent")
    ]
    assert "privateSecret" not in store.model_dump_json()


def test_child_management_and_direct_fields_take_priority(setup):
    repo, cache, _ = setup
    override = MANAGEMENT.replace("${lib.version}", "5").replace(
        "${lib.scope}", "provided"
    )
    (repo / "pom.xml").write_text(child(extra=override, direct="<version>8</version>"))
    store = analyze(repo, parent_cache=cache)
    assert not store.unresolved
    assert (
        "declares_dependency",
        "org.example:lib:8",
        "provided",
        "production",
    ) in values(store)


@pytest.mark.parametrize(
    "override",
    ["${lib.version}", "${env.privateSecret}", "8</lib.version><lib.version>9"],
)
def test_invalid_child_no_inherited_fallback(setup, override):
    repo, cache, _ = setup
    (repo / "pom.xml").write_text(child(f"<lib.version>{override}</lib.version>"))
    store = analyze(repo, parent_cache=cache)
    assert [i.reason for i in store.unresolved] == [
        "unresolved_dependency",
        "unresolved_management",
    ]
    assert "privateSecret" not in store.model_dump_json()
    assert not any(f.fact_type == "dependency" for f in store.facts)


def test_unknown_import_does_not_invalidate_independent_management(setup):
    repo, cache, pin = setup
    bom = (
        "<dependency><groupId>other</groupId><artifactId>catalog</artifactId>"
        "<version>2</version><type>pom</type><scope>import</scope></dependency>"
    )
    pin(
        "defaults",
        model(
            "defaults",
            DEFAULTS.replace("</dependencies>", bom + "</dependencies>")
            + "<profiles><profile/></profiles>",
        ),
    )
    (repo / "pom.xml").write_text(
        child().replace(
            "</dependencies>",
            "<dependency><groupId>other</groupId><artifactId>item</artifactId></dependency></dependencies>",
        )
    )
    store = analyze(repo, parent_cache=cache)
    assert [i.reason for i in store.unresolved] == [
        "profiles_not_evaluated",
        "unresolved_bom_import",
        "unresolved_dependency",
    ]
    assert (
        "declares_dependency",
        "org.example:lib:2",
        "compile",
        "production",
    ) in values(store)
    assert not any("catalog" in f.object or "other" in f.object for f in store.facts)


def test_sources_and_external_identities_cannot_be_substituted(
    setup, tmp_path, monkeypatch
):
    repo, cache, pin = setup
    monkeypatch.setattr(
        "proofreadme.verification.checks.check_syntax",
        lambda *_: {"markdownlint": "passed", "mermaid": "not_applicable"},
    )
    original = scan(repo, parent_cache=cache)
    store = extract(original)
    target = {
        "repository": "local",
        "commit": "a" * 40,
        "snapshot": original.id,
        "modules": ["."],
        "profile": "default",
        "environment": "synthetic",
    }
    context = Context(target=target, source=target, execution=None)
    result = run_verification(repo, context, parent_cache=cache)
    assert result.report["final"] == "incomplete" and result.files
    bundle = tmp_path / "bundle"
    save(bundle, result.audit, result.files, result.store)
    assert (
        run_verification(repo, context, parent_cache=cache, from_dir=bundle).files
        == result.files
    )
    data = json.loads(store.model_dump_json())
    data["external_parents"][0]["chain"][0]["sha256"] = "0" * 64
    with pytest.raises(ValidationError):
        EvidenceStore.model_validate(data)
    store.external_parents[0].chain.reverse()
    assert not trace(original, store)
    path = pin("defaults", model("defaults", DEFAULTS))
    path.write_text(path.read_text() + " ")
    assert run_verification(repo, context, parent_cache=cache, from_dir=bundle).report[
        "issues"
    ] == ["snapshot_mismatch"]
    pin("defaults", model("defaults", DEFAULTS) + " ")
    updated = analyze(repo, parent_cache=cache)
    assert {f.id for f in updated.facts} == {f.id for f in result.store.facts}
    assert updated.snapshot != original.id
    assert run_verification(repo, context, parent_cache=cache).report["issues"] == [
        "snapshot_mismatch"
    ]


@pytest.mark.parametrize("name", ["base", "defaults"])
def test_child_repeating_ancestor_gav_is_a_cycle(setup, name):
    repo, cache, _ = setup
    (repo / "pom.xml").write_text(child(f"<app.artifactId>{name}</app.artifactId>"))
    snapshot = scan(repo, parent_cache=cache)
    store = extract(snapshot)
    assert not store.facts and trace(snapshot, store)
    assert [i.reason for i in store.unresolved] == ["unresolved_parent"]


def test_ambiguous_management_is_not_last_wins(setup):
    repo, cache, pin = setup
    second = f"<dependency>{LIB}<version>1</version></dependency>"
    pin(
        "defaults",
        model(
            "defaults", DEFAULTS.replace("</dependencies>", second + "</dependencies>")
        ),
    )
    store = analyze(repo, parent_cache=cache)
    assert [i.reason for i in store.unresolved] == [
        "unresolved_dependency",
        "unresolved_management",
    ]
    assert not any(f.fact_type == "dependency" for f in store.facts)


@pytest.mark.parametrize("field", ["java_version", "dependency"])
def test_modified_fact_with_new_ids_fails_source_trace(setup, field):
    from proofreadme.analysis.evidence import fact_id

    repo, cache, _ = setup
    snapshot = scan(repo, parent_cache=cache)
    store = extract(snapshot)
    fact = next(f for f in store.facts if f.fact_type == field)
    fact.object += "1"
    evidence = next(e for e in store.evidence if e.id == fact.evidence_id)
    fact.id = fact_id(store.repository, fact, evidence.file, evidence.symbol)
    assert not trace(
        snapshot, EvidenceStore.model_validate_json(store.model_dump_json())
    )


def test_memory_snapshot_must_still_match_parent_digests(setup):
    repo, cache, _ = setup
    snapshot = scan(repo, parent_cache=cache)
    store = extract(snapshot)
    snapshot.parent_contents["maven:org.demo:defaults:1"] += " "
    assert not trace(snapshot, store)


@pytest.mark.parametrize("kind", ["parent", "child"])
def test_only_local_dependencies_are_candidates(setup, kind):
    repo, cache, pin = setup
    body = (
        "<dependencies><dependency><groupId>org.apache.kafka</groupId>"
        "<artifactId>kafka-clients</artifactId><version>2</version></dependency></dependencies>"
    )
    if kind == "parent":
        pin("base", model("base", BASE + body))
    else:
        (repo / "pom.xml").write_text(
            child().replace("</dependencies>", body.removeprefix("<dependencies>"))
        )
    store = analyze(repo, parent_cache=cache)
    _, files = generate(store)
    assert ("Kafka" in files["README.md"]) == (kind == "child")
    assert [i.reason for i in store.unresolved] == (
        ["unsupported_parent_dependencies"] if kind == "parent" else []
    )


def test_cannot_drop_or_reorder_approved_chain_in_saved_store(setup):
    repo, cache, pin = setup
    pin("base", model("base", parent("defaults", "")))
    pin(
        "defaults",
        model("defaults", DEFAULTS.replace("<java.version>17</java.version>", "")),
    )
    store = analyze(repo, parent_cache=cache)
    assert not store.unresolved
    for change in ("drop", "reverse", "omit"):
        data = store.model_dump()
        if change == "drop":
            del data["external_parents"]
        elif change == "reverse":
            data["external_parents"][0]["chain"].reverse()
        else:
            data["external_parents"][0]["chain"].pop()
        with pytest.raises(ValidationError):
            EvidenceStore.model_validate(data)


def compiler(value, options=""):
    return (
        "<build><plugins><plugin>"
        + options
        + "<artifactId>maven-compiler-plugin</artifactId>"
        f"<configuration><release>{value}</release></configuration>"
        "</plugin></plugins></build>"
    )


@pytest.mark.parametrize(
    ("settings", "override", "level", "issues"),
    [
        (compiler("17", "<inherited>false</inherited>"), "", None, []),
        (compiler("17", "<groupId>org.fake</groupId>"), "", None, []),
        (compiler("17<extra/>"), "", None, ["unresolved_java_version"]),
        (compiler("17"), compiler("21"), "21", []),
        (compiler("17"), "", "17", []),
    ],
)
def test_compiler_plugin_inheritance(setup, settings, override, level, issues):
    repo, cache, pin = setup
    pin("base", model("base", settings))
    (repo / "pom.xml").write_text(
        HEADER
        + parent("base")
        + "<artifactId>app</artifactId>"
        + override
        + "</project>"
    )
    store = analyze(repo, parent_cache=cache)
    assert [i.reason for i in store.unresolved] == issues
    assert [f.object for f in store.facts if f.fact_type == "java_version"] == (
        [level] if level else []
    )


def test_unresolved_import_cannot_imply_compile_scope(setup):
    repo, cache, pin = setup
    body = (
        "<dependencyManagement><dependencies><dependency><groupId>other</groupId>"
        "<artifactId>catalog</artifactId><version>1</version><type>pom</type>"
        "<scope>import</scope></dependency></dependencies></dependencyManagement>"
    )
    pin("base", model("base", body))
    (repo / "pom.xml").write_text(
        child(direct="<version>1</version>").replace("${app.artifactId}", "client")
    )
    store = analyze(repo, parent_cache=cache)
    assert [i.reason for i in store.unresolved] == [
        "unresolved_bom_import",
        "unresolved_dependency",
    ]
    assert not any(f.fact_type == "dependency" for f in store.facts)


@pytest.mark.parametrize("where", ["management", "direct"])
def test_complete_child_override_of_broken_management(setup, where):
    repo, cache, pin = setup
    pin(
        "defaults",
        model("defaults", DEFAULTS.replace("${lib.version}", "${missing.version}")),
    )
    direct = "<version>4</version><scope>test</scope>"
    extra = MANAGEMENT.replace("${lib.version}", "4").replace("${lib.scope}", "test")
    (repo / "pom.xml").write_text(
        child(
            extra=extra if where == "management" else "",
            direct=direct if where == "direct" else "",
        )
    )
    store = analyze(repo, parent_cache=cache)
    assert ("declares_dependency", "org.example:lib:4", "test", "test") in values(store)
    assert [i.reason for i in store.unresolved] == (
        [] if where == "management" else ["unresolved_management"]
    )


def test_cumulative_external_work_is_bounded_across_children(setup, monkeypatch):
    repo, cache, _ = setup
    monkeypatch.setattr("proofreadme.analysis.maven.MAX_EXTERNAL_ELEMENTS", 1)
    snapshot = scan(repo, parent_cache=cache)
    store = extract(snapshot)
    assert trace(snapshot, store)
    assert [i.reason for i in store.unresolved] == ["unresolved_parent"]
    assert not store.facts


@pytest.mark.parametrize(
    "value",
    [
        DEFAULTS.replace("<scope>", '<scope xmlns="urn:unexpected">'),
        DEFAULTS.replace("<dependencies>", "").replace("</dependencies>", ""),
        DEFAULTS.replace("<scope>", "<scop>").replace("</scope>", "</scop>"),
    ],
)
def test_invalid_management_structure_never_implies_compile(setup, value):
    repo, cache, pin = setup
    pin("defaults", model("defaults", value))
    (repo / "pom.xml").write_text(child(direct="<version>4</version>"))
    store = analyze(repo, parent_cache=cache)
    assert [i.reason for i in store.unresolved] == ["unresolved_parent"]
    assert not store.facts


def test_unresolved_type_cannot_imply_compile(setup):
    repo, cache, pin = setup
    pin(
        "defaults",
        model(
            "defaults", DEFAULTS.replace("<scope>", "<type>${lib.type}</type><scope>")
        ),
    )
    (repo / "pom.xml").write_text(child(direct="<version>4</version>"))
    store = analyze(repo, parent_cache=cache)
    assert [i.reason for i in store.unresolved] == [
        "unresolved_dependency",
        "unresolved_management",
    ]
    assert not any(f.fact_type == "dependency" for f in store.facts)


def test_omitted_diagnostics_fail_replay_including_multiplicity(setup):
    repo, cache, pin = setup
    pin("base", model("base", BASE + "<profiles><profile/></profiles>"))
    pin("defaults", model("defaults", DEFAULTS + "<profiles><profile/></profiles>"))
    snapshot = scan(repo, parent_cache=cache)
    store = extract(snapshot)
    assert [i.reason for i in store.unresolved] == ["profiles_not_evaluated"] * 2
    assert trace(snapshot, store)
    store.unresolved.pop()
    assert not trace(snapshot, store)


def test_an_unpublishable_literal_cannot_mask_other_managed_keys(setup):
    repo, cache, pin = setup
    long = "a" * 48
    other = (
        f"<dependency><groupId>org.demo</groupId><artifactId>{long}</artifactId>"
        "<version>2</version></dependency>"
    )
    pin(
        "defaults",
        model("defaults", DEFAULTS.replace("<dependencies>", "<dependencies>" + other)),
    )
    store = analyze(repo, parent_cache=cache)
    assert [i.reason for i in store.unresolved] == ["unresolved_management"]
    assert long not in store.model_dump_json()
    assert (
        "declares_dependency",
        "org.example:lib:2",
        "compile",
        "production",
    ) in values(store)


def test_compiler_origin_cannot_point_at_a_different_modules_parent(setup):
    from proofreadme.analysis.evidence import fact_id

    repo, cache, pin = setup
    pin("second", model("second", BASE))
    (repo / "other").mkdir()
    (repo / "other/pom.xml").write_text(child().replace(">base<", ">second<"))
    store = analyze(repo, parent_cache=cache)
    facts = [f for f in store.facts if f.fact_type == "java_version"]
    left, right = facts
    left.evidence_id, right.evidence_id = right.evidence_id, left.evidence_id
    for fact in facts:
        evidence = next(e for e in store.evidence if e.id == fact.evidence_id)
        fact.id = fact_id(store.repository, fact, evidence.file, evidence.symbol)
    with pytest.raises(ValidationError):
        EvidenceStore.model_validate_json(store.model_dump_json())


def test_duplicate_direct_dependency_cannot_promote_a_test_dependency(setup):
    repo, cache, _ = setup
    other = f"<dependency>{LIB}<scope>compile</scope></dependency>"
    (repo / "pom.xml").write_text(
        child("<lib.scope>test</lib.scope>").replace(
            "</dependencies>", other + "</dependencies>"
        )
    )
    store = analyze(repo, parent_cache=cache)
    assert [i.reason for i in store.unresolved] == ["unresolved_dependency"]
    assert not any(f.fact_type == "dependency" for f in store.facts)


def test_missing_parent_diagnosis_is_required_even_after_rejected_bytes(setup):
    repo, cache, pin = setup
    pin("base", model("base", BASE)).unlink()
    snapshot = scan(repo, parent_cache=cache)
    store = extract(snapshot)
    assert [i.reason for i in store.unresolved] == ["unresolved_parent"]
    assert trace(snapshot, store)
    store.unresolved.clear()
    assert not trace(snapshot, store)


def test_saved_store_cannot_drop_parent_fact_or_add_virtual_file(setup):
    repo, cache, pin = setup
    pin("base", model("base", DEFAULTS.replace("<java.version>17</java.version>", "")))
    store = analyze(repo, parent_cache=cache)
    for action in ("delete", "insert"):
        data = store.model_dump()
        if action == "delete":
            fact = next(
                f for f in data["facts"] if f["relation"] == "inherits_external"
            )
            data["facts"].remove(fact)
            data["evidence"] = [
                r for r in data["evidence"] if r["id"] != fact["evidence_id"]
            ]
        else:
            data["files"].append({**data["files"][0], "file": "maven:org.demo:base:1"})
        with pytest.raises(ValidationError):
            EvidenceStore.model_validate(data)


@pytest.mark.parametrize("key", ["order", "name"])
def test_in_memory_parent_index_is_bound_to_snapshot(setup, key):
    repo, cache, _ = setup
    snapshot = scan(repo, parent_cache=cache)
    if key == "order":
        snapshot.parent_contents = dict(reversed(snapshot.parent_contents.items()))
    else:
        snapshot.external_parents["other"] = snapshot.external_parents.pop("pom.xml")
    with pytest.raises(ValueError):
        extract(snapshot)


@pytest.mark.parametrize(
    "scope", ['<scope xmlns="urn:wrong">test</scope>', "<scop>test</scop>"]
)
def test_child_invalid_scope_cannot_be_replaced_by_management(setup, scope):
    repo, cache, _ = setup
    (repo / "pom.xml").write_text(child(direct=scope))
    store = analyze(repo, parent_cache=cache)
    assert store.unresolved
    assert not any(f.fact_type == "dependency" for f in store.facts)


def test_unknown_child_bom_cannot_prove_scope_of_other_dependencies(setup):
    repo, cache, pin = setup
    pin("base", model("base"))
    management = (
        "<dependencyManagement><dependencies><dependency>"
        "<groupId>other</groupId><artifactId>other</artifactId><version>1</version>"
        "<type>pom</type><scope>import</scope></dependency></dependencies></dependencyManagement>"
    )
    (repo / "pom.xml").write_text(
        child(extra=management, direct="<version>2</version>").replace(
            "${app.artifactId}", "app"
        )
    )
    store = analyze(repo, parent_cache=cache)
    assert not any(f.fact_type == "dependency" for f in store.facts)
    assert [i.reason for i in store.unresolved] == [
        "unresolved_dependency",
        "unresolved_management",
    ]


@pytest.mark.parametrize("mode", ["management", "nonliteral", "duplicate"])
def test_unknown_compiler_inheritance_is_held(setup, mode):
    repo, cache, pin = setup
    flag = {
        "management": "",
        "nonliteral": "<inherited>${flag}</inherited>",
        "duplicate": "<inherited>true</inherited>" * 2,
    }[mode]
    pin("base", model("base", compiler("17", flag)))
    managed = (
        compiler("21")
        .replace("<plugins>", "<pluginManagement><plugins>")
        .replace("</plugins>", "</plugins></pluginManagement>")
        if mode == "management"
        else ""
    )
    (repo / "pom.xml").write_text(
        HEADER
        + parent("base")
        + "<artifactId>app</artifactId>"
        + managed
        + "</project>"
    )
    store = analyze(repo, parent_cache=cache)
    assert [i.reason for i in store.unresolved] == ["unresolved_java_version"]
    assert not any(f.fact_type == "java_version" for f in store.facts)


@pytest.mark.parametrize("resolved", [True, False])
@pytest.mark.parametrize("field", ["artifactId", "groupId"])
def test_child_compiler_coordinates_use_project_properties(setup, field, resolved):
    repo, cache, pin = setup
    pin("base", model("base", compiler("17")))
    name = (
        "maven-compiler-plugin" if field == "artifactId" else "org.apache.maven.plugins"
    )
    key = "plugin." + field
    props = f"<properties><{key}>{name}</{key}></properties>" if resolved else ""
    config = compiler("21", "<groupId>org.apache.maven.plugins</groupId>").replace(
        name, "${" + key + "}"
    )
    (repo / "pom.xml").write_text(
        HEADER
        + parent("base")
        + "<artifactId>app</artifactId>"
        + props
        + config
        + "</project>"
    )
    store = analyze(repo, parent_cache=cache)
    assert [f.object for f in store.facts if f.fact_type == "java_version"] == (
        ["21"] if resolved else []
    )
    assert [i.reason for i in store.unresolved] == (
        [] if resolved else ["unresolved_java_version"]
    )
