"""Resolve production roots only from local Maven models in synthetic source trees."""

import pytest

from proofreadme.analysis import analyze
from proofreadme.analysis.evidence import fact_id
from proofreadme.analysis.scanner import scan
from proofreadme.generation import generate, save
from proofreadme.publication_report import publication
from proofreadme.verification.binding import trace
from test_maven_test_sources import helper, pom, verify, write

PARENT = """<parent><groupId>example</groupId><artifactId>base</artifactId>
<version>1</version></parent>"""
SRC = "<sourceDirectory>src</sourceDirectory>"


def parent(root, extra=""):
    pom(root, "base", SRC + extra)
    path = root / "base/pom.xml"
    path.write_text(
        path.read_text().replace("<build>", "<packaging>pom</packaging><build>")
    )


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
