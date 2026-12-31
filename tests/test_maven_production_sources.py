"""Resolve production roots only from local Maven models in synthetic source trees."""

import shutil

import pytest
from maven_sources import helper, pom, verify, write
from reactor import SOURCE, context

from proofreadme.analysis import analyze
from proofreadme.analysis.evidence import fact_id
from proofreadme.analysis.scanner import scan
from proofreadme.generation import generate, save
from proofreadme.publication_report import publication
from proofreadme.verification import run_verification
from proofreadme.verification.binding import trace

PARENT = """<parent><groupId>example</groupId><artifactId>base</artifactId>
<version>1</version></parent>"""
SRC = "<sourceDirectory>src</sourceDirectory>"


def parent(root, extra=""):
    pom(root, "base", SRC + extra, packaging="pom")


def types(store):
    return {f.object: f.usage for f in store.facts if f.fact_type == "java_type"}


@pytest.mark.usefixtures("pipeline_syntax")
def test_inherited_source_root_and_test_imports_through_publication(tmp_path):
    root = tmp_path / "input"
    parent(root, "<testSourceDirectory>src/checks</testSourceDirectory>")
    pom(root, "base/core", helper("benchmark", "src/probes"), PARENT)
    pom(root, "base/client", parent=PARENT)
    write(
        root,
        "base/core/src/org/demo/Value.java",
        "package org.demo; public class Value {}",
    )
    write(
        root,
        "base/client/src/org/demo/App.java",
        "package org.demo; import org.demo.Value; public class App {}",
    )
    for folder, name in [
        ("benchmark", "Measure"),
        ("src/checks", "Check"),
        ("src/probes", "Probe"),
        ("src/test/java", "Test"),
    ]:
        write(
            root,
            f"base/core/{folder}/org/demo/{name}.java",
            f"package org.demo; import org.demo.App; public class {name} {{}}",
        )

    snapshot = scan(root)
    store = analyze(root)
    assert not store.unresolved
    assert list(snapshot.files.values()) == store.files
    assert types(store) == {
        "org.demo.Value": "production",
        "org.demo.App": "production",
        "org.demo.Measure": "test",
        "org.demo.Check": "test",
        "org.demo.Probe": "test",
        "org.demo.Test": "test",
    }
    assert [
        (f.module, f.object)
        for f in store.facts
        if f.relation == "imports" and f.usage == "production"
    ] == [("base/client", "base/core")]
    assert (
        len([f for f in store.facts if f.relation == "imports" and f.usage == "test"])
        == 4
    )
    audit, files = generate(store)
    assert {f.id for f in store.facts if f.usage == "test"} <= {
        e.fact_id for e in audit.excluded if e.reason == "out_of_scope"
    }
    text = files["README.md"]
    assert (
        "org.demo.Value" in text and "org.demo.App" in text and text.count("-->") == 1
    )
    assert all(name not in text for name in ("Measure", "Probe", "Check", "Test"))
    result = verify(root, store)
    assert result.files == files and publication(result)["decision"] == "PARTIAL"
    bundle = tmp_path / "bundle"
    save(bundle, audit, files, store)
    assert verify(root, store, bundle) == result


@pytest.mark.parametrize(
    "root",
    ["src/lib", "./src/lib/", "${basedir}/src/lib", "${project.basedir}/src/lib"],
)
def test_local_override_is_exact_and_cannot_cross_build_boundaries(tmp_path, root):
    parent(tmp_path)
    pom(tmp_path, "base/app", f"<sourceDirectory>{root}</sourceDirectory>", PARENT)
    pom(tmp_path, "base/app/src/lib/nested")
    pom(tmp_path, "base/other")
    paths = {
        "base/app/src/lib/org/Value": "production",
        "base/app/src/library/org/Adjacent": "unknown",
        "base/app/src/lib/nested/Child": "unknown",
        "base/other/src/org/Peer": "unknown",
        "base/app/src/lib/test/Trial": "test",
        "base/app/src/lib/samples/Sample": "sample",
        "base/app/src/lib/generated/Auto": "generated",
    }
    for path in paths:
        name = path.split("/")[-1]
        write(tmp_path, f"{path}.java", f"public class {name} {{}}")
    write(tmp_path, "base/app/src/lib/org/Script.kt", "")
    snapshot = scan(tmp_path)
    assert {path: snapshot.files[path + ".java"].usage for path in paths} == paths
    assert snapshot.files["base/app/src/lib/org/Script.kt"].usage == "unknown"
    assert "公開クラス `Value`" in generate(analyze(tmp_path))[1]["README.md"]


@pytest.mark.parametrize(
    "value",
    [
        "../outside",
        "/outside",
        "${env.PRIVATE_DIR}",
        "bad\\path",
        "",
        "<path>src</path>",
        "src</sourceDirectory><sourceDirectory>other",
    ],
)
def test_invalid_override_masks_parent_without_disclosing_value(
    tmp_path, value, syntax
):
    parent(tmp_path)
    pom(tmp_path, "base/app", f"<sourceDirectory>{value}</sourceDirectory>", PARENT)
    write(tmp_path, "base/app/src/org/Hidden.java", "public class Hidden {}")
    store = analyze(tmp_path)
    assert types(store) == {"Hidden": "unknown"}
    assert [(i.file, i.reason) for i in store.unresolved] == [
        ("base/app/pom.xml", "unresolved_source_directory")
    ]
    if value:
        assert value not in store.model_dump_json()
    assert publication(verify(tmp_path, store))["decision"] == "REJECT"


def test_mismatched_parent_cannot_supply_root(tmp_path):
    parent(tmp_path)
    pom(tmp_path, "base/app", parent=PARENT.replace("example", "other"))
    write(tmp_path, "base/app/src/org/Hidden.java", "public class Hidden {}")
    store = analyze(tmp_path)
    assert types(store) == {"Hidden": "unknown"}
    assert [i.reason for i in store.unresolved] == ["unresolved_parent"]


def test_duplicate_production_owners_do_not_guess_import_target(tmp_path):
    for name in ("mobile", "core"):
        pom(tmp_path, name, SRC)
        write(
            tmp_path, f"{name}/src/org/Value.java", "package org; public class Value {}"
        )
    write(
        tmp_path, "app/src/main/java/App.java", "import org.Value; public class App {}"
    )
    store = analyze(tmp_path)
    assert [i.reason for i in store.unresolved] == ["ambiguous_import"]
    assert not any(f.relation == "imports" for f in store.facts)


@pytest.mark.parametrize(
    ("root", "package"),
    [
        ("src", "org.build"),
        ("src", "org.target"),
        ("src", "org.generated"),
        ("code", "test.java.util"),
    ],
)
def test_package_below_source_root_cannot_hide_a_duplicate(tmp_path, root, package):
    pom(tmp_path, "other", f"<sourceDirectory>{root}</sourceDirectory>")
    path = package.replace(".", "/") + "/Value.java"
    declaration = f"package {package}; public class Value {{}}"
    write(tmp_path, f"other/{root}/{path}", declaration)
    write(
        tmp_path,
        "app/src/main/java/App.java",
        f"import {package}.Value; public class App {{}}",
    )
    unique = analyze(tmp_path)
    assert types(unique)[package + ".Value"] == "production"
    assert [f.object for f in unique.facts if f.relation == "imports"] == ["other"]
    assert "-->" in generate(unique)[1]["README.md"]

    write(tmp_path, f"core/src/main/java/{path}", declaration)
    ambiguous = analyze(tmp_path)
    assert [i.reason for i in ambiguous.unresolved] == ["ambiguous_import"]
    assert not any(f.relation == "imports" for f in ambiguous.facts)
    assert "-->" not in generate(ambiguous)[1]["README.md"]


@pytest.mark.usefixtures("pipeline_syntax")
def test_generated_tree_and_package_have_different_publication_outcomes(tmp_path):
    root = shutil.copytree(SOURCE, tmp_path / "repo")
    # The original reactor exposes only common to api. Make both production
    # definitions visible so that the generated-source distinction is tested.
    api = root / "api/pom.xml"
    original = api.read_text()
    api.write_text(
        original.replace(
            "</dependencies>",
            """<dependency><groupId>org.example</groupId>
            <artifactId>ledger-jobs</artifactId><version>1.2.0</version>
            </dependency></dependencies>""",
        )
    )
    build = root / "batch/pom.xml"
    build.write_text(
        build.read_text().replace("</project>", f"<build>{SRC}</build></project>")
    )
    client = root / "api/src/main/java/demo/web/Accounts.java"
    client.write_text(
        client.read_text().replace(
            "import demo.core.Account;",
            "import org.build.Value;\nimport demo.core.Account;",
        )
    )
    declaration = "package org.build; public class Value {}"
    write(root, "common/src/main/java/org/build/Value.java", declaration)
    write(root, "batch/src/generated/org/build/Value.java", declaration)
    result = run_verification(root, context(root))
    assert publication(result)["decision"] == "COMPLETE"

    write(root, "batch/src/org/build/Value.java", declaration)
    result = run_verification(root, context(root))
    assert result.report["issues"] == ["extraction_gap"]
    assert publication(result)["decision"] == "REJECT" and not result.files

    api.write_text(original)
    result = run_verification(root, context(root))
    assert publication(result)["decision"] == "COMPLETE"
    refs = {ref.id: ref for ref in result.store.evidence}
    assert [
        (fact.module, fact.object)
        for fact in result.store.facts
        if fact.relation == "imports"
        and refs[fact.evidence_id].symbol == "org.build.Value"
    ] == [("api", "common")]


def test_package_name_cannot_override_module_test_or_generated_root(tmp_path):
    pom(
        tmp_path,
        "other",
        SRC + "<testSourceDirectory>src/org/build</testSourceDirectory>",
    )
    pom(tmp_path, "gen", "<sourceDirectory>target/generated-sources</sourceDirectory>")
    for folder, package, name in [
        ("other/src/test/java/util", "test.java.util", "Conventional"),
        ("other/src/org/build", "org.build", "Configured"),
        ("gen/target/generated-sources/org/build", "org.build", "Generated"),
    ]:
        write(
            tmp_path,
            f"{folder}/{name}.java",
            f"package {package}; public class {name} {{}}",
        )
    assert types(analyze(tmp_path)) == {
        "test.java.util.Conventional": "test",
        "org.build.Configured": "test",
        "org.build.Generated": "generated",
    }


@pytest.mark.parametrize("package", ["org.example", "org.test", "org.generated"])
def test_unreadable_potential_competitor_holds_import_until_test_root_is_known(
    tmp_path, package
):
    pom(tmp_path, "other", SRC)
    folder = "src/" + package.replace(".", "/")
    peer = f"other/{folder}/Value.java"
    declaration = f"package {package}; public class Value {{}}"
    write(
        tmp_path,
        f"core/src/main/java/{package.replace('.', '/')}/Value.java",
        declaration,
    )
    write(
        tmp_path,
        "app/src/main/java/App.java",
        f"import {package}.Value; public class App {{}}",
    )
    (tmp_path / peer).parent.mkdir(parents=True)
    (tmp_path / peer).write_bytes(declaration.encode() + b"// \xff")
    store = analyze(tmp_path)
    assert {(i.file, i.reason) for i in store.unresolved} == {
        (peer, "invalid_encoding"),
        ("app/src/main/java/App.java", "ambiguous_import"),
    }
    assert "-->" not in generate(store)[1]["README.md"]

    pom(tmp_path, "other", SRC + f"<testSourceDirectory>{folder}</testSourceDirectory>")
    explicit = analyze(tmp_path)
    assert [i.reason for i in explicit.unresolved] == ["invalid_encoding"]
    assert [f.object for f in explicit.facts if f.relation == "imports"] == ["core"]


def test_generation_needs_layout_evidence_and_trace_rechecks_the_pom(tmp_path):
    pom(tmp_path, "core", SRC)
    write(tmp_path, "core/src/org/Value.java", "public class Value {}")
    store = analyze(tmp_path)
    snapshot = scan(tmp_path)
    assert trace(snapshot, store)
    root = next(f for f in store.facts if f.fact_type == "source_directory")
    ref = next(e for e in store.evidence if e.id == root.evidence_id)
    assert (root.object, ref.file, ref.symbol) == (
        "src",
        "core/pom.xml",
        "sourceDirectory",
    )
    root.object = "src/org"
    root.id = fact_id(store.repository, root, ref.file, ref.symbol)
    store.references()
    assert not trace(snapshot, store)
    store.facts.remove(root)
    store.evidence.remove(ref)
    store.references()
    with pytest.raises(ValueError):
        generate(store)
    assert not trace(snapshot, store)


def test_inherited_test_roots_win_even_outside_src_and_on_main_paths(tmp_path):
    parent(
        tmp_path,
        "<testSourceDirectory>src/checks</testSourceDirectory>" + helper("benchmark"),
    )
    pom(tmp_path, "base/app", parent=PARENT)
    write(tmp_path, "base/app/src/checks/main/Check.java", "public class Check {}")
    write(tmp_path, "base/app/benchmark/org/Measure.java", "public class Measure {}")
    write(tmp_path, "base/app/src/org/Value.java", "public class Value {}")
    store = analyze(tmp_path)
    assert not store.unresolved
    assert types(store) == {"Check": "test", "Measure": "test", "Value": "production"}
    text = generate(store)[1]["README.md"]
    assert "Value" in text and "Check" not in text and "Measure" not in text


@pytest.mark.parametrize("tag", ["plugin", "execution"])
def test_child_test_override_and_non_inherited_plugin(tmp_path, tag):
    plugin = helper("src/internal").replace(
        f"<{tag}>", f"<{tag}><inherited>false</inherited>"
    )
    parent(tmp_path, "<testSourceDirectory>src/checks</testSourceDirectory>" + plugin)
    pom(
        tmp_path,
        "base/app",
        "<testSourceDirectory>src/probes</testSourceDirectory>",
        PARENT,
    )
    write(tmp_path, "base/src/internal/Local.java", "public class Local {}")
    write(tmp_path, "base/app/src/checks/Value.java", "public class Value {}")
    write(tmp_path, "base/app/src/probes/Probe.java", "public class Probe {}")
    write(tmp_path, "base/app/src/internal/Core.java", "public class Core {}")
    store = analyze(tmp_path)
    assert not store.unresolved
    assert types(store) == {
        "Value": "production",
        "Probe": "test",
        "Local": "test",
        "Core": "production",
    }


def test_rehashed_test_type_cannot_change_the_trusted_inventory(tmp_path):
    from proofreadme.analysis import extract

    pom(tmp_path, "core", SRC + helper("src/probes"))
    name = "core/src/probes/Trial.java"
    write(tmp_path, name, "public class Trial {}")
    snapshot = scan(tmp_path)
    store = extract(snapshot)
    claim = next(f for f in store.facts if f.object == "Trial")
    assert claim.usage == "test"
    forged = next(src for src in store.files if src.file == name)
    forged.usage = "production"
    with pytest.raises(ValueError, match="invalid registered test source"):
        store.references()
    # Removing the registration and rehashing still cannot fool source replay.
    forged.test_root = None
    claim.usage = "production"
    claim.id = fact_id(store.repository, claim, name, "Trial")
    store.references()
    assert not trace(snapshot, store)
    assert snapshot.files[name].usage == "test"


def test_declared_source_directory_wins_over_inferred_src_boundary(tmp_path):
    pom(tmp_path, "core", "<sourceDirectory>code/src</sourceDirectory>")
    write(tmp_path, "core/code/src/org/Value.java", "public class Value {}")
    write(tmp_path, "core/code/src/test/java/Check.java", "public class Check {}")
    store = analyze(tmp_path)
    assert types(store) == {"Value": "production", "Check": "test"}
    assert next(f.module for f in store.facts if f.object == "Value") == "core"
    assert "公開クラス `Value`" in generate(store)[1]["README.md"]


def test_inherited_source_must_match_declaration_all_the_way_to_origin(tmp_path):
    parent(tmp_path)
    pom(tmp_path, "base/app", parent=PARENT)
    write(tmp_path, "base/app/src/org/Value.java", "public class Value {}")
    store = analyze(tmp_path)
    root = next(
        f
        for f in store.facts
        if f.fact_type == "source_directory" and f.module == "base/app"
    )
    root.object = "src/org"
    root.id = fact_id(store.repository, root, "base/pom.xml", "sourceDirectory")
    store.references()
    assert not trace(scan(tmp_path), store)
    with pytest.raises(ValueError):
        generate(store)


def shadowed_mapping(root, peer="core/code/src/GetMapping.java"):
    pom(root, "core", "<sourceDirectory>code/src</sourceDirectory>")
    write(
        root,
        peer,
        "package my; @interface GetMapping { String value(); }",
    )
    write(
        root,
        "core/code/src/my/App.java",
        """package my;
import org.springframework.web.bind.annotation.*;
public class App {
    @GetMapping("/false") public void handle() {}
}""",
    )


@pytest.mark.usefixtures("pipeline_syntax")
def test_declared_root_keeps_package_annotation_visible_to_wildcard_import(tmp_path):
    shadowed_mapping(tmp_path)
    store = analyze(tmp_path)
    assert not any(f.fact_type == "endpoint" for f in store.facts)
    assert store.modules == ["core"]
    assert [(i.file, i.line, i.reason) for i in store.unresolved] == [
        ("core/code/src/my/App.java", 4, "unresolved_annotation")
    ]
    preview = generate(store)[1]
    assert "/false" not in preview["README.md"]
    assert "badges/spring-mvc.svg" not in preview
    result = verify(tmp_path, store)
    assert result.report["issues"] == ["extraction_gap"]
    assert publication(result)["decision"] == "REJECT" and not result.files

    # A single-type import takes precedence over a package peer in another unit.
    app = tmp_path / "core/code/src/my/App.java"
    app.write_text(app.read_text().replace("annotation.*;", "annotation.GetMapping;"))
    explicit = analyze(tmp_path)
    assert not explicit.unresolved
    result = verify(tmp_path, explicit)
    assert publication(result)["decision"] == "PARTIAL"
    assert "GET /false" in result.files["README.md"]


def test_declared_root_assigns_owner_independently_of_java_usage(tmp_path):
    directory = "<sourceDirectory>code/src</sourceDirectory>"
    pom(tmp_path, "base", directory, packaging="pom")
    pom(tmp_path, "base/core", helper("code/src/probes"), PARENT)
    folder = "base/core/code/src"
    pom(tmp_path, f"{folder}/nested")
    expected = {
        "Direct.java": "production",
        "main/java/Main.java": "production",
        "org/Value.java": "production",
        "test/Check.java": "test",
        "probes/Probe.java": "test",
        "examples/Sample.java": "sample",
        "generated/Auto.java": "generated",
    }
    for path in expected:
        name = path.split("/")[-1].removesuffix(".java")
        write(tmp_path, f"{folder}/{path}", f"public class {name} {{}}")
    write(tmp_path, f"{folder}/nested/Other.java", "public class Other {}")
    snapshot = scan(tmp_path)
    for path, usage in expected.items():
        source = snapshot.files[f"{folder}/{path}"]
        assert (source.module, source.usage) == ("base/core", usage)
    assert snapshot.files[f"{folder}/nested/Other.java"].module == f"{folder}/nested"
    store = analyze(tmp_path)
    assert not store.unresolved and trace(snapshot, store)


@pytest.mark.parametrize(
    ("peer", "build_tool"),
    [
        ("core/code/src/GetMapping.java", None),
        ("core/code/src/main/GetMapping.java", "Gradle"),
    ],
)
def test_saved_inventory_cannot_hide_a_package_annotation_in_an_inferred_module(
    tmp_path, peer, build_tool
):
    from proofreadme.analysis import extract

    shadowed_mapping(tmp_path, peer)
    previous = scan(tmp_path)
    # Reproduce the old module assignment, including the non-public annotation
    # that has no standalone fact for the generation checks to inspect.
    previous.files[peer].module = "core/code"
    stale = extract(previous)
    next(s for s in stale.files if s.file == peer).build_tool = build_tool
    stale.references()
    assert any(f.object == "GET /false" for f in stale.facts)
    with pytest.raises(ValueError):
        generate(stale)
    assert not trace(scan(tmp_path), stale)


@pytest.mark.parametrize(
    ("directory", "suffix", "package", "usage"),
    [
        ("src/custom/other/generated", "org/build", "org.build", "generated"),
        ("src/my/java", "generated/org/build", "org.build", "generated"),
        ("src/my/java", "tests/app", "app", "test"),
        ("src/my/java", "tests/app", "tests.app", "production"),
        ("src", "generated/org.build", "generated.org.build", "generated"),
        ("src", "test/org.example", "test.org.example", "test"),
    ],
)
def test_match_package_components_only_below_the_entire_declared_root(
    tmp_path, directory, suffix, package, usage
):
    pom(tmp_path, "other", f"<sourceDirectory>{directory}</sourceDirectory>")
    name = f"other/{directory}/{suffix}/Value.java"
    write(tmp_path, name, f"package {package}; public class Value {{}}")
    write(
        tmp_path,
        "app/src/main/java/App.java",
        f"import {package}.Value; public class App {{}}",
    )
    store = analyze(tmp_path)
    assert types(store)[package + ".Value"] == usage
    assert ("-->" in generate(store)[1]["README.md"]) == (usage == "production")


@pytest.mark.parametrize("folder", ["generated", "generated-sources"])
def test_damaged_generated_body_does_not_hide_real_target(tmp_path, folder):
    pom(tmp_path, "other", SRC)
    declaration = "package org.build; public class Value {}"
    write(tmp_path, "core/src/main/java/org/build/Value.java", declaration)
    name = f"other/src/{folder}/org/build/Value.java"
    write(tmp_path, name, declaration[:-1])
    write(
        tmp_path,
        "app/src/main/java/App.java",
        "import org.build.Value; public class App {}",
    )
    store = analyze(tmp_path)
    assert [(i.file, i.reason) for i in store.unresolved] == [(name, "invalid_java")]
    assert [f.object for f in store.facts if f.relation == "imports"] == ["core"]


@pytest.mark.parametrize("header", [r"package org.\u0062uild;", "package org.;"])
def test_damaged_package_is_not_a_reliable_source_exclusion(tmp_path, header):
    pom(tmp_path, "other", SRC)
    write(
        tmp_path,
        "core/src/main/java/org/build/Value.java",
        "package org.build; public class Value {}",
    )
    write(tmp_path, "other/src/org/build/Value.java", header + " public class Value {}")
    write(
        tmp_path,
        "app/src/main/java/App.java",
        "import org.build.Value; public class App {}",
    )
    store = analyze(tmp_path)
    assert {i.reason for i in store.unresolved} == {"invalid_java", "ambiguous_import"}
    assert "-->" not in generate(store)[1]["README.md"]
