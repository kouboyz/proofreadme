"""Expected Maven declarations from small handwritten models, without a build."""

import json
import shutil

import pytest
from maven_sources import offline_parents, write
from pydantic import ValidationError
from reactor import SOURCE, context

from proofreadme.__main__ import main
from proofreadme.analysis import analyze, extract
from proofreadme.analysis.evidence import EvidenceStore
from proofreadme.analysis.scanner import scan
from proofreadme.generation import generate
from proofreadme.publication_report import publication
from proofreadme.verification import run_verification
from proofreadme.verification.binding import trace

KAFKA = "org.apache.kafka:kafka-clients"
WEB = "org.springframework:spring-webmvc"
BATCH = "org.springframework.batch:spring-batch-core"


def coords(ga, version="1"):
    group, artifact = ga.split(":")
    fields = f"<groupId>{group}</groupId><artifactId>{artifact}</artifactId>"
    return fields + (f"<version>{version}</version>" if version else "")


def dep(ga, version="", scope=""):
    fields = coords(ga, version)
    if scope:
        fields += f"<scope>{scope}</scope>"
    return f"<dependency>{fields}</dependency>"


def bom(name="platform", version="1"):
    return (
        f"<dependency>{coords('org.demo:' + name, version)}"
        "<type>pom</type><scope>import</scope></dependency>"
    )


def manage(body):
    return f"<dependencyManagement><dependencies>{body}</dependencies></dependencyManagement>"


def direct(body):
    return f"<dependencies>{body}</dependencies>"


def properties(version):
    return f"<properties><lib.version>{version}</lib.version></properties>"


def model(name, body="", parent=None):
    header = ""
    if parent:
        header = f"<parent>{coords('org.demo:' + parent)}<relativePath/></parent>"
    return (
        f"<project><modelVersion>4.0.0</modelVersion>{header}"
        f"{coords('org.demo:' + name)}<packaging>pom</packaging>{body}</project>"
    )


def deps(store):
    return {
        (f.module, f.object, f.scope, f.usage)
        for f in store.facts
        if f.fact_type == "dependency"
    }


def origin(store, module, ga):
    (fact,) = [
        f
        for f in store.facts
        if f.module == module
        and f.fact_type == "dependency"
        and f.object.startswith(ga + ":")
    ]
    return store.dependency_origins[fact.id]


def test_local_bom_sources_are_separate_from_inherited_overrides(tmp_path):
    write(
        tmp_path,
        "pom.xml",
        model(
            "base",
            properties("2") + manage(bom() + dep(WEB, "${lib.version}", "runtime")),
        ),
    )
    write(
        tmp_path,
        "bom/pom.xml",
        model(
            "platform",
            properties("4")
            + manage(
                dep(KAFKA, "${lib.version}", "test") + dep(WEB, "1") + dep(BATCH, "9")
            ),
        ),
    )
    for name, override, version in [
        ("a", "", ""),
        ("b", properties("3"), ""),
        ("c", manage(dep(WEB, "5", "provided")), "6"),
    ]:
        write(
            tmp_path,
            name + "/pom.xml",
            f"""<project><modelVersion>4.0.0</modelVersion>
            <parent>{coords("org.demo:base")}</parent><artifactId>{name}</artifactId>
            {override}{direct(dep(WEB, version) + dep(KAFKA))}</project>""",
        )
    snapshot = scan(tmp_path)
    store = extract(snapshot)
    assert not store.unresolved
    assert deps(store) == {
        ("a", WEB + ":2", "runtime", "production"),
        ("b", WEB + ":3", "runtime", "production"),
        ("c", WEB + ":6", "provided", "production"),
        *((name, KAFKA + ":4", "test", "test") for name in "abc"),
    }
    files = generate(store)[1]
    assert "badges/spring-mvc.svg" in files
    assert not {"badges/kafka.svg", "badges/spring-batch.svg"} & files.keys()
    inherited = origin(store, "b", WEB)
    assert inherited.version_source == "management"
    assert [p.file for p in inherited.management] == ["pom.xml", "bom/pom.xml"]
    assert [p.file for p in inherited.version_properties] == ["b/pom.xml", "pom.xml"]
    explicit = origin(store, "c", WEB)
    assert (explicit.version_source, explicit.scope_source) == ("direct", "management")
    assert [p.file for p in explicit.management] == [
        "c/pom.xml",
        "pom.xml",
        "bom/pom.xml",
    ]
    imported = origin(store, "b", KAFKA)
    assert [p.file for p in imported.imports] == ["pom.xml"]
    assert [p.file for p in imported.version_properties] == ["bom/pom.xml"]
    assert trace(snapshot, EvidenceStore.model_validate_json(store.model_dump_json()))
    assert store.model_dump_json() == analyze(tmp_path).model_dump_json()
    inherited.management.reverse()
    assert not trace(snapshot, store)


@pytest.fixture
def cached(tmp_path, monkeypatch):
    repo, cache, pin = offline_parents(tmp_path, monkeypatch)
    pin("base", model("base", properties("1") + manage(bom(version="${lib.version}"))))
    pin("platform", model("platform", manage(bom("nested") + bom("second"))))
    pin("second", model("second", manage(dep(KAFKA, "99"))))
    pin("defaults", model("defaults", properties("5")))
    nested = pin(
        "nested",
        model("nested", manage(dep(KAFKA, "${lib.version}", "test")), "defaults"),
    )
    write(repo, "pom.xml", model("app", direct(dep(KAFKA)), "base"))
    return repo, cache, pin, nested


def test_pinned_nested_bom_uses_own_parent_and_first_import(cached):
    repo, cache, _pin, nested = cached
    snap = scan(repo, parent_cache=cache)
    store = extract(snap)
    assert not store.unresolved and trace(snap, store)
    assert store.modules == ["."]
    assert deps(store) == {(".", KAFKA + ":5", "test", "test")}
    assert [p.file for p in origin(store, ".", KAFKA).imports] == [
        "maven:org.demo:base:1",
        "maven:org.demo:platform:1",
    ]
    assert {p.gav for b in store.external_boms for p in b.chain} == {
        "org.demo:" + name + ":1"
        for name in ("platform", "nested", "second", "defaults")
    }
    broken = store.model_dump()
    broken["external_boms"][0]["chain"][0]["sha256"] = "1" * 64
    with pytest.raises(ValidationError):
        EvidenceStore.model_validate(broken)
    snap.parent_contents["maven:org.demo:nested:1"] += " "
    assert not trace(snap, store)
    # A local look-alike cannot fill a missing import in an external model.
    write(repo, "fake/pom.xml", model("nested", manage(dep(KAFKA, "99"))))
    nested.write_text(nested.read_text() + " ")
    other = analyze(repo, parent_cache=cache)
    assert not deps(other)
    assert {i.reason for i in other.unresolved} == {
        "unresolved_bom_import",
        "unresolved_dependency",
    }


@pytest.mark.parametrize(
    "failure",
    ["missing", "cycle", "expression", "wrong_coordinate", "symlink", "unknown_scope"],
)
def test_bad_import_never_invents_a_default_scope(cached, failure):
    repo, cache, pin, nested = cached
    if failure == "missing":
        nested.unlink()
    elif failure == "cycle":
        pin("nested", model("nested", manage(bom("platform") + dep(KAFKA, "1"))))
    elif failure == "wrong_coordinate":
        pin("nested", model("elsewhere", manage(dep(KAFKA, "1"))))
    elif failure == "symlink":
        moved = nested.rename(cache / "other.pom")
        nested.symlink_to(moved)
    elif failure == "unknown_scope":
        pin("nested", model("nested", manage(dep(KAFKA, "1", "${env.privateSecret}"))))
    else:
        pin(
            "platform", model("platform", manage(bom("nested", "${env.privateSecret}")))
        )
    write(
        repo,
        "pom.xml",
        model("app", direct(dep(KAFKA, "7") + dep(WEB, "3", "test")), "base"),
    )
    store = analyze(repo, parent_cache=cache)
    assert deps(store) == {(".", WEB + ":3", "test", "test")}
    assert "privateSecret" not in store.model_dump_json()
    assert "unresolved_dependency" in {i.reason for i in store.unresolved}


def profile(body, name="audit"):
    return f"<profiles><profile><id>{name}</id>{body}</profile></profiles>"


def test_explicit_profile_and_unknown_activation(tmp_path):
    active = (
        properties("8")
        + manage(dep(KAFKA, "${lib.version}", "test"))
        + direct(dep(KAFKA))
    )
    write(tmp_path, "pom.xml", model("app", properties("1") + profile(active)))
    plain = analyze(tmp_path)
    assert not deps(plain)
    assert [i.reason for i in plain.unresolved] == ["profiles_not_evaluated"]
    chosen = analyze(tmp_path, maven_profile="audit")
    assert chosen.maven_profile == "audit" and chosen.snapshot != plain.snapshot
    assert not chosen.unresolved
    assert deps(chosen) == {(".", KAFKA + ":8", "test", "test")}
    assert origin(chosen, ".", KAFKA).direct.profile == 1
    assert trace(scan(tmp_path, maven_profile="audit"), chosen)
    assert not trace(scan(tmp_path), chosen)
    write(
        tmp_path,
        "pom.xml",
        model(
            "app",
            profile(
                "<activation><jdk>21</jdk></activation>"
                + manage(dep(KAFKA, "1", "test"))
            )
            + direct(dep(KAFKA, "1")),
        ),
    )
    other = analyze(tmp_path)
    assert not deps(other)
    assert {i.reason for i in other.unresolved} == {
        "unresolved_dependency",
        "profiles_not_evaluated",
    }


def test_diagnostic_groups_preserve_positions_and_multiplicity(tmp_path):
    for module in ["a", "b"]:
        write(
            tmp_path,
            module + "/pom.xml",
            model(
                module,
                manage(
                    dep(WEB, "${env.privateSecret}")
                    + dep(BATCH, "${env.privateSecret}")
                )
                + direct(dep(WEB) + dep(BATCH)),
            ),
        )
    snap = scan(tmp_path)
    store = extract(snap)
    assert len(store.unresolved) == 8
    assert "privateSecret" not in store.model_dump_json()
    assert {
        (g.module, g.reason, g.count, tuple(p.index for p in g.declarations))
        for g in store.maven_diagnostics
    } == {
        (module, reason, 2, (1, 2))
        for reason in ("unresolved_management", "unresolved_dependency")
        for module in ("a", "b")
    }
    assert trace(snap, store)
    store.maven_diagnostics[0].declarations.pop()
    assert not trace(snap, store)


def test_cli_binds_profile_cache_and_saved_provenance(
    cached, tmp_path, monkeypatch, capsys, syntax
):
    repo, cache, _pin, nested = cached
    write(repo, "pom.xml", model("app", profile(direct(dep(KAFKA))), "base"))
    args = [
        "--repo",
        str(repo),
        "--parent-cache",
        str(cache),
        "--maven-profile",
        "audit",
    ]

    def invoke(command, *flags, code=0):
        monkeypatch.setattr(
            "sys.argv", ["proofreadme", command, *args, *map(str, flags)]
        )
        assert main() == code
        return json.loads(capsys.readouterr().out)

    analysis = invoke("analyze")
    target = {
        "repository": "local",
        "commit": "1" * 40,
        "modules": ["."],
        "snapshot": analysis["snapshot"],
        "profile": "audit",
        "environment": "synthetic",
    }
    ctx = tmp_path / "ctx.json"
    ctx.write_text(json.dumps({"target": target, "source": target, "execution": None}))
    saved = tmp_path / "saved"
    invoke("generate", "--context", ctx, "--output-dir", saved)
    flags = ("--context", ctx, "--from-dir", saved)
    assert invoke("verify-readme", *flags)["publication"]["decision"] == "PARTIAL"
    args[-1] = "other"
    assert invoke("verify-readme", *flags, code=1)["issues"] == ["snapshot_mismatch"]
    args[-1] = "audit"
    source = saved / "evidence.json"
    evidence = json.loads(source.read_bytes())
    del evidence["dependency_origins"]
    source.write_text(json.dumps(evidence))
    assert (
        invoke("verify-readme", *flags, code=1)["publication"]["decision"] == "REJECT"
    )
    nested.unlink()
    assert invoke("verify-readme", *flags, code=1)["issues"] == ["snapshot_mismatch"]


@pytest.mark.parametrize(
    "bad",
    [
        bom().replace("<groupId>", "<groupId>other</groupId><groupId>"),
        bom().replace(">import<", ">${env.privateSecret}<"),
        bom().replace("<version>1</version>", ""),
        bom().replace("<type>pom</type>", ""),
        bom() * 2,
    ],
)
def test_malformed_import_never_authorizes_compile(tmp_path, bad):
    write(tmp_path, "pom.xml", model("app", manage(bad) + direct(dep(KAFKA, "1"))))
    write(tmp_path, "bom/pom.xml", model("platform", manage(dep(KAFKA, "1", "test"))))
    store = analyze(tmp_path)
    assert not deps(store)
    assert "privateSecret" not in store.model_dump_json()
    assert {i.reason for i in store.unresolved} == {
        "unresolved_bom_import",
        "unresolved_dependency",
    }


@pytest.mark.parametrize("order", ["forward", "reverse"])
def test_bom_import_depth_is_independent_of_module_order(tmp_path, order):
    for i in range(10):
        folder = str(i if order == "forward" else 9 - i)
        imports = bom(f"b{i + 1}") if i < 9 else dep(KAFKA, "2")
        write(
            tmp_path,
            f"{folder}/pom.xml",
            model(f"b{i}", manage(imports) + direct(dep(KAFKA))),
        )
    store = analyze(tmp_path)
    assert {(i.file, i.reason) for i in store.unresolved} == {
        ("0/pom.xml" if order == "forward" else "9/pom.xml", reason)
        for reason in ("unresolved_bom_import", "unresolved_dependency")
    }
    assert len(deps(store)) == 9


def test_profile_property_changes_a_coordinate_and_parent_import(tmp_path, monkeypatch):
    repo, cache, pin = offline_parents(tmp_path, monkeypatch)
    pin(
        "base",
        model("base", profile(properties("1") + manage(bom(version="${lib.version}")))),
    )
    pin("platform", model("platform", manage(dep(WEB, "3"))))
    write(
        repo,
        "pom.xml",
        model("app", profile(properties("1")) + direct(dep(WEB)), "base").replace(
            "<artifactId>app</artifactId><version>1",
            "<artifactId>app</artifactId><version>${lib.version}",
        ),
    )
    snap = scan(repo, parent_cache=cache, maven_profile="audit")
    store = extract(snap)
    assert not store.unresolved and trace(snap, store)
    assert deps(store) == {(".", WEB + ":3", "compile", "production")}
    proof = origin(store, ".", WEB)
    assert proof.imports[0].profile == 1
    assert [p.file for p in proof.import_properties[0]] == [
        "pom.xml",
        "maven:org.demo:base:1",
    ]


def test_duplicate_direct_declarations_keep_both_positions(tmp_path):
    write(
        tmp_path,
        "pom.xml",
        model("app", direct(dep(KAFKA, "2") + dep(KAFKA, "3", "test"))),
    )
    store = analyze(tmp_path)
    assert not deps(store)
    (group,) = store.maven_diagnostics
    assert group.reason == "unresolved_dependency" and group.count == 1
    assert [d.index for d in group.declarations] == [1, 2]


def test_profile_options_do_not_accept_conflicting_or_unsafe_values(
    tmp_path, monkeypatch, capsys
):
    write(tmp_path, "pom.xml", model("app", profile(direct(dep(WEB, "1")))))
    for values in (["privateSecret"], ["one", "audit"]):
        flags = [arg for profile in values for arg in ("--maven-profile", profile)]
        monkeypatch.setattr(
            "sys.argv", ["proofreadme", "analyze", "--repo", str(tmp_path), *flags]
        )
        with pytest.raises(SystemExit) as exc:
            main()
        output = capsys.readouterr()
        assert (
            exc.value.code == 2 and not output.out and "privateSecret" not in output.err
        )


def test_external_import_without_external_parent_must_be_approved(
    tmp_path, monkeypatch
):
    repo, cache, pin = offline_parents(tmp_path, monkeypatch)
    write(repo, "pom.xml", model("app", manage(bom()) + direct(dep(WEB))))
    raw = model("platform", manage(dep(WEB, "17", "provided")))
    write(cache, "platform.pom", raw)
    before = analyze(repo, parent_cache=cache)
    assert not deps(before) and not before.external_boms
    pin("platform", raw)
    snap = scan(repo, parent_cache=cache)
    store = extract(snap)
    assert deps(store) == {(".", WEB + ":17", "provided", "production")}
    assert not store.external_parents and not store.unresolved and trace(snap, store)
    assert store.snapshot != before.snapshot
    pin("unrelated", model("unrelated"))
    assert store == analyze(repo, parent_cache=cache)
    snap.external_boms["org.demo:platform:1"].chain.clear()
    assert not trace(snap, store)


def test_no_ambiguous_local_bom_or_non_build_substitution(tmp_path):
    write(tmp_path, "pom.xml", model("app", manage(bom()) + direct(dep(KAFKA))))
    write(tmp_path, "tests/pom.xml", model("platform", manage(dep(KAFKA, "7"))))
    assert not deps(analyze(tmp_path))
    write(tmp_path, "a/pom.xml", model("platform", manage(dep(KAFKA, "8"))))
    assert deps(analyze(tmp_path)) == {(".", KAFKA + ":8", "compile", "production")}
    write(tmp_path, "b/pom.xml", model("platform", manage(dep(KAFKA, "9"))))
    assert not deps(analyze(tmp_path))


def test_saved_metadata_rejects_unbound_pom_paths(cached):
    repo, cache, _, _ = cached
    store = analyze(repo, parent_cache=cache)
    record = origin(store, ".", KAFKA)
    record.management[0].file = "maven:org.demo:unknown:1"
    with pytest.raises(ValidationError):
        EvidenceStore.model_validate_json(store.model_dump_json())


def test_bom_work_is_bounded_without_falling_back_to_compile(tmp_path, monkeypatch):
    write(tmp_path, "pom.xml", model("app", manage(bom()) + direct(dep(WEB, "3"))))
    write(tmp_path, "catalog/pom.xml", model("platform", manage(dep(WEB, "1", "test"))))
    monkeypatch.setattr("proofreadme.analysis.maven.MAX_EXTERNAL_ELEMENTS", 1)
    store = analyze(tmp_path)
    assert not deps(store)
    assert [i.reason for i in store.unresolved] == [
        "unresolved_bom_import",
        "unresolved_dependency",
    ]


def test_same_explicit_profile_required_for_attested_reactor(tmp_path, syntax):
    repo = shutil.copytree(SOURCE, tmp_path / "source")
    api = repo / "api/pom.xml"
    api.write_text(
        api.read_text().replace(
            "</project>",
            profile(direct(dep("org.demo:extra", "7", "test"))) + "</project>",
        )
    )
    ctx = context(repo)
    snapshot = scan(repo, maven_profile="audit")
    for target in [ctx.target, ctx.source, ctx.execution.target]:
        target.snapshot = snapshot.id
        target.profile = "audit"
    args = {"bind_context": True, "maven_profile": "audit"}
    approved = run_verification(repo, ctx, **args)
    assert publication(approved)["decision"] == "COMPLETE"
    assert ("api", "org.demo:extra:7", "test", "test") in deps(approved.store)
    for target in [ctx.target, ctx.source, ctx.execution.target]:
        target.profile = "other"
    rejected = run_verification(repo, ctx, **args)
    assert publication(rejected)["decision"] == "REJECT"
    assert rejected.report["issues"] == ["snapshot_mismatch"]


def test_child_and_parent_diagnostics_retain_the_affected_modules(tmp_path):
    write(tmp_path, "pom.xml", model("base", manage(dep(WEB, "${missing.version}"))))
    write(
        tmp_path,
        "app/pom.xml",
        f"""<project><modelVersion>4.0.0</modelVersion>
          <parent>{coords("org.demo:base")}</parent><artifactId>app</artifactId>
          {direct(dep(WEB))}</project>""",
    )
    store = analyze(tmp_path)
    assert {
        (g.module, g.reason, g.count, g.declarations[0].file)
        for g in store.maven_diagnostics
    } == {
        (".", "unresolved_management", 1, "pom.xml"),
        ("app", "unresolved_management", 1, "pom.xml"),
        ("app", "unresolved_dependency", 1, "app/pom.xml"),
    }


@pytest.mark.parametrize(
    ("kind", "classifier", "inherits", "reasons"),
    [
        ("pom", "", False, ["unresolved_dependency", "unresolved_management"]),
        ("jar", "", True, []),
        ("pom", "tests", True, ["unresolved_management"]),
    ],
)
def test_child_management_key_overrides_import_before_scope_check(
    tmp_path, kind, classifier, inherits, reasons
):
    write(tmp_path, "pom.xml", model("base", manage(bom())))
    write(tmp_path, "bom/pom.xml", model("platform", manage(dep(KAFKA, "4"))))
    override = (
        bom(version="2").replace(">pom<", f">{kind}<").replace(">import<", ">test<")
    )
    if classifier:
        override = override.replace(
            "</dependency>", f"<classifier>{classifier}</classifier></dependency>"
        )
    child = model("app", manage(override) + direct(dep(KAFKA)), "base").replace(
        "<relativePath/>", ""
    )
    write(tmp_path, "app/pom.xml", child)
    snap = scan(tmp_path)
    store = extract(snap)
    assert deps(store) == (
        {("app", KAFKA + ":4", "compile", "production")} if inherits else set()
    )
    assert ("badges/kafka.svg" in generate(store)[1]) is inherits
    assert [i.reason for i in store.unresolved] == reasons
    assert trace(snap, store)


def test_non_import_child_avoids_reading_replaced_pinned_bom(cached):
    repo, cache, _, _ = cached
    replacement = bom().replace("<scope>import</scope>", "")
    write(
        repo, "pom.xml", model("app", manage(replacement) + direct(dep(KAFKA)), "base")
    )
    snap = scan(repo, parent_cache=cache)
    store = extract(snap)
    assert list(snap.parent_contents) == ["maven:org.demo:base:1"]
    assert not store.external_boms and not deps(store)
    assert [i.reason for i in store.unresolved] == [
        "unresolved_dependency",
        "unresolved_management",
    ]
    assert trace(snap, store)


def test_unproved_import_type_and_scope_cannot_supply_compile(tmp_path):
    props = (
        "<properties><lib.type>pom</lib.type><lib.scope>import</lib.scope></properties>"
    )
    uncertain = (
        bom().replace(">pom<", ">${lib.type}<").replace(">import<", ">${lib.scope}<")
    )
    write(
        tmp_path,
        "pom.xml",
        model("app", props + manage(uncertain) + direct(dep(KAFKA, "2"))),
    )
    write(tmp_path, "bom/pom.xml", model("platform", manage(dep(KAFKA, "4", "test"))))
    snap = scan(tmp_path)
    store = extract(snap)
    assert not deps(store)
    assert "badges/kafka.svg" not in generate(store)[1]
    assert [i.reason for i in store.unresolved] == [
        "unresolved_bom_import",
        "unresolved_dependency",
    ]
    assert trace(snap, store)


@pytest.mark.parametrize("affects_management", [False, True])
def test_pinned_library_versions_and_unresolved_bom_profiles(
    cached, affects_management
):
    repo, cache, pin, _ = cached
    version = "<properties><version.lib.demo>1</version.lib.demo></properties>"
    pin("base", model("base", version + manage(bom(version="${version.lib.demo}"))))
    extra = (
        manage(dep(KAFKA, "9")) if affects_management else "<build><plugins/></build>"
    )
    props = "<properties><jackson.version>2.13.2</jackson.version><jackson.version.module.scala>${jackson.version}</jackson.version.module.scala></properties>"
    pin(
        "platform",
        model(
            "platform",
            props
            + manage(dep(KAFKA, "${jackson.version.module.scala}"))
            + profile(extra),
        ),
    )
    snap = scan(repo, parent_cache=cache)
    store = extract(snap)
    assert trace(snap, store)
    reasons = {i.reason for i in store.unresolved}
    assert "profiles_not_evaluated" in reasons
    if affects_management:
        assert not deps(store) and "unresolved_bom_import" in reasons
    else:
        assert deps(store) == {(".", KAFKA + ":2.13.2", "compile", "production")}
        proof = origin(store, ".", KAFKA)
        assert len(proof.import_properties[0]) == 1
        assert [p.index for p in proof.version_properties] == [2, 1]
        assert reasons == {"profiles_not_evaluated"}
