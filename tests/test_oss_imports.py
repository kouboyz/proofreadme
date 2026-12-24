"""Independent Java import checks on synthetic source trees only."""

import json

import pytest

from tools.oss_reference import Reference

SOURCE = "client/src-super/app/Caller.java"
TARGET = "core/src/lib/Value.java"
CALLER = "package app;\nimport lib.Value;\npublic class Caller {}\n"
TYPE = "package lib;\npublic interface Value {}\n"
CLAIM = {
    "sections": ["architecture"],
    "file": SOURCE,
    "line": 2,
    "symbol": "lib.Value",
    "module": "client",
    "subject": "client",
    "relation": "imports",
    "value": "core",
    "scope": None,
    "technology": None,
}


def write(root, name, text):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def project(root, module, build="", *, parent=""):
    write(
        root,
        f"{module}/pom.xml",
        f"""<project><modelVersion>4.0.0</modelVersion>{parent}<groupId>org.demo</groupId>
        <artifactId>{module}</artifactId><version>1</version><build>{build}</build></project>""",
    )


@pytest.fixture
def source(tmp_path):
    root = tmp_path / "source"
    project(root, "core", "<sourceDirectory>src</sourceDirectory>")
    project(root, "client")
    write(root, SOURCE, CALLER)
    write(root, TARGET, TYPE)
    return root


@pytest.mark.parametrize("declaration", ["public interface", "public abstract class"])
def test_import_needs_no_maven_edge_and_ignores_test_and_android_duplicates(
    source, declaration
):
    write(source, TARGET, TYPE.replace("public interface", declaration))
    for folder in (
        "android/core/src",
        "other/src/test/java",
        "other/test",
        "other/benchmark",
    ):
        write(source, f"{folder}/lib/Value.java", TYPE)
    project(source, "other", "<testSourceDirectory>benchmark</testSourceDirectory>")
    assert Reference(source).check(CLAIM, []) == "supported"


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"module": "core"}, "wrong_module"),
        ({"subject": "core"}, "wrong_module"),
        ({"value": "client"}, "wrong_target"),
        ({"value": "other"}, "wrong_target"),
        ({"symbol": "lib.Other"}, "wrong_import"),
        ({"line": 3}, "wrong_import"),
        ({"file": "absent.java"}, "missing_path"),
        ({"scope": "compile"}, "unchecked"),
        ({"technology": "Maven"}, "unchecked"),
    ],
)
def test_reference_rejects_wrong_direction_location_or_symbol(source, changes, reason):
    assert Reference(source).check({**CLAIM, **changes}, []) == reason


@pytest.mark.parametrize(
    "statement",
    [
        "import static lib.Value.ITEM;",
        "import lib.*;",
        "// import lib.Value;",
        "/* import lib.Value; */",
        'public class Text { String s = "import lib.Value;"; }',
    ],
)
def test_unsupported_or_spurious_import_is_never_confirmed(source, statement):
    write(source, SOURCE, CALLER.replace("import lib.Value;", statement))
    assert Reference(source).check(CLAIM, []) != "supported"


def test_text_block_and_wrong_line_do_not_establish_an_import(source):
    write(
        source,
        SOURCE,
        '''package app;
import lib.Other;
public class Caller {
    String text = """
import lib.Value;
""";
}''',
    )
    reference = Reference(source)
    assert reference.check(CLAIM, []) == "wrong_import"
    assert reference.check({**CLAIM, "line": 5}, []) != "supported"


@pytest.mark.parametrize(
    "code",
    [
        "package unrelated;\npublic interface Value {}",
        "package lib;\ninterface Value {}",
        "package lib;\npublic class Outer {\npublic interface Value {}\n}",
        "package lib;\n/* public interface Value {} */",
        'package lib;\npublic class Note { String text = """\npublic interface Value {}\n"""; }',
    ],
)
def test_target_requires_a_public_top_level_type_in_the_right_package(source, code):
    write(source, TARGET, code)
    assert Reference(source).check(CLAIM, []) == "unchecked"


@pytest.mark.parametrize(
    "folder", ["test", "src/test/java", "target/generated-sources", "samples"]
)
def test_test_or_nonproduction_target_is_not_sufficient(source, folder):
    (source / TARGET).unlink()
    write(source, f"core/{folder}/lib/Value.java", TYPE)
    assert Reference(source).check(CLAIM, []) == "unchecked"


def test_ambiguous_real_owner_is_unchecked_even_if_claim_points_to_one(source):
    project(source, "other")
    write(source, "other/src/main/java/lib/Value.java", TYPE)
    assert Reference(source).check(CLAIM, []) == "unchecked"


def test_source_must_be_production_even_if_the_import_is_real(source):
    test_file = "client/src/test/java/app/Caller.java"
    write(source, test_file, CALLER)
    assert Reference(source).check({**CLAIM, "file": test_file}, []) == "test_source"


def test_pilot_derives_and_records_the_destination_from_sources(
    source, tmp_path, syntax, monkeypatch
):
    from tools import oss_reference
    from tools.oss_pilot import measure

    (tmp_path / "features.json").write_text(json.dumps({"json": []}))
    monkeypatch.setattr(oss_reference, "DATA", tmp_path)
    row, _ = measure(source, "json", (4, 0), tmp_path / "results")
    evaluation = row["evaluation"]
    assert evaluation["unchecked"] == 0
    assert evaluation["errors"] == [0, len(evaluation["claims"])]
    (edge,) = [c for c in evaluation["claims"] if c["relation"] == "imports"]
    assert edge["symbol"] == "lib.Value" and edge["check"] == "supported"
    assert edge["target"] == {"file": TARGET, "line": 2, "kind": "interface"}


@pytest.mark.parametrize(
    "declaration",
    [
        "public\ninterface Value {}",
        "@Deprecated public class Value {}",
    ],
)
def test_uncertain_second_declaration_cannot_establish_uniqueness(source, declaration):
    project(source, "other")
    write(source, "other/src/main/java/lib/Value.java", f"package lib;\n{declaration}")
    assert Reference(source).check(CLAIM, []) == "unchecked"


@pytest.mark.parametrize("tail", ["", ";", " {", " {} }"])
def test_incomplete_declaration_never_validates_an_edge(source, tail):
    write(source, TARGET, "package lib;\npublic interface Value" + tail)
    assert Reference(source).check(CLAIM, []) == "unchecked"


@pytest.mark.parametrize(
    "prefix", ["", "./", "${basedir}/", "${project.basedir}/", "${unknown}/"]
)
def test_explicit_or_unresolved_test_source_is_not_import_evidence(source, prefix):
    project(
        source,
        "core",
        f"<sourceDirectory>src</sourceDirectory><testSourceDirectory>{prefix}src/lib</testSourceDirectory>",
    )
    assert Reference(source).check(CLAIM, []) == "unchecked"


@pytest.mark.parametrize(
    ("header", "line"),
    [
        ("package app; import lib.Value;", 1),
        ("package app;\nimport\nlib.Value;", 3),
        ("package app;\nimport lib.Value; import lib.Other;", 2),
    ],
)
def test_unsupported_import_layout_does_not_count_as_an_error(source, header, line):
    write(source, SOURCE, header + "\npublic class Caller {}")
    assert Reference(source).check({**CLAIM, "line": line}, []) == "unchecked"


def test_matching_parent_provides_the_flat_root_but_not_mismatched_parent(source):
    write(
        source,
        "pom.xml",
        """<project>
        <groupId>x</groupId><artifactId>base</artifactId><version>1</version>
        <packaging>pom</packaging><build><sourceDirectory>src</sourceDirectory>
        <testSourceDirectory>src/probes</testSourceDirectory></build></project>""",
    )
    child = """<project><parent><groupId>x</groupId><artifactId>base</artifactId>
        <version>1</version></parent><artifactId>core</artifactId></project>"""
    write(source, "core/pom.xml", child)
    write(source, "core/src/probes/Value.java", TYPE)
    assert Reference(source).check(CLAIM, []) == "supported"
    write(source, "core/pom.xml", child.replace("base", "external"))
    assert Reference(source).check(CLAIM, []) == "unchecked"


def test_non_test_duplicate_with_another_package_does_not_hide_target(source):
    project(source, "other")
    write(
        source, "other/src/main/java/another/Value.java", TYPE.replace("lib", "another")
    )
    assert Reference(source).check(CLAIM, []) == "supported"


def test_published_maven_edge_alone_is_not_import_evidence(source):
    write(
        source,
        "client/pom.xml",
        """<project><dependencies><dependency>
         <groupId>org.demo</groupId><artifactId>core</artifactId>
         <version>1</version></dependency></dependencies></project>""",
    )
    write(source, SOURCE, CALLER.replace("import lib.Value;", ""))
    reference = Reference(source)
    assert reference.direct("client/pom.xml", "core", "compile")
    assert reference.check(CLAIM, []) == "wrong_import"


@pytest.mark.parametrize(
    ("replacement", "status", "errors", "unchecked"),
    [
        ("import lib.Unrelated;", "wrong_import", 1, 0),
        ("import lib.*;", "unchecked", 0, 1),
    ],
)
def test_source_changes_are_detected_independently_of_frozen_extraction(
    source, tmp_path, monkeypatch, replacement, status, errors, unchecked
):
    from proofreadme.analysis import analyze
    from proofreadme.generation import generate
    from tools import oss_reference
    from tools.oss_pilot import evaluate_preview

    (tmp_path / "features.json").write_text(json.dumps({"json": []}))
    monkeypatch.setattr(oss_reference, "DATA", tmp_path)
    store = analyze(source)
    audit, files = generate(store)
    write(source, SOURCE, CALLER.replace("import lib.Value;", replacement))
    result = evaluate_preview(source, "json", store, audit, files)
    (edge,) = [row for row in result["claims"] if row["relation"] == "imports"]
    assert edge["check"] == status and "target" not in edge
    assert result["errors"] == [errors, len(result["claims"]) - unchecked]
    assert result["unchecked"] == unchecked


def test_declared_test_source_in_shared_build_helper_configuration(source):
    project(
        source,
        "core",
        """<sourceDirectory>src</sourceDirectory>
      <plugins><plugin><groupId>org.codehaus.mojo</groupId><artifactId>build-helper-maven-plugin</artifactId>
      <configuration><sources><source>${basedir}/src/lib</source>
      </sources></configuration><executions><execution><goals>
      <goal>add-test-source</goal></goals></execution></executions></plugin></plugins>""",
    )
    assert Reference(source).check(CLAIM, []) == "unchecked"


def test_ineligible_origin_cannot_support_the_edge(source):
    name = "android/client/src-super/app/Caller.java"
    project(source, "android/client")
    write(source, name, CALLER)
    item = {
        **CLAIM,
        "file": name,
        "module": "android/client",
        "subject": "android/client",
    }
    assert Reference(source).check(item, []) == "unchecked"


@pytest.mark.parametrize("build", ["pom.xml", "build.gradle", "build.gradle.kts"])
def test_unrecognized_nested_build_cannot_borrow_parent_ownership(source, build):
    write(source, f"core/src/lib/{build}", "unrecognized")
    assert Reference(source).check(CLAIM, []) == "unchecked"


def test_unsupported_java_escape_does_not_enable_a_claim(source):
    write(source, TARGET, r"// \u000a" + "\n" + TYPE)
    assert Reference(source).check(CLAIM, []) == "unchecked"


def test_test_sources_cannot_supply_a_claim_under_a_flat_production_root(source):
    project(
        source, "client", "<testSourceDirectory>src-super/app</testSourceDirectory>"
    )
    assert Reference(source).check(CLAIM, []) == "test_source"


def parent_project(source, build, packaging="pom", group="x"):
    write(
        source,
        "pom.xml",
        f"""<project><groupId>{group}</groupId><artifactId>base</artifactId>
        <version>1</version><packaging>{packaging}</packaging>
        <build><sourceDirectory>src</sourceDirectory>{build}</build></project>""",
    )
    write(
        source,
        "core/pom.xml",
        f"""<project><parent><groupId>{group}</groupId><artifactId>base</artifactId>
        <version>1</version></parent><artifactId>core</artifactId>
        <build><testSourceDirectory>tests</testSourceDirectory></build></project>""",
    )


@pytest.mark.parametrize(
    ("packaging", "group"), [("jar", "x"), ("pom", ""), ("pom", "${group}")]
)
def test_parent_must_have_concrete_coordinates_and_pom_packaging(
    source, packaging, group
):
    parent_project(source, "", packaging, group)
    assert Reference(source).check(CLAIM, []) == "unchecked"


@pytest.mark.parametrize(
    "build",
    [
        "<testSourceDirectory>src/lib</testSourceDirectory>",
        """<plugins><plugin><inherited>false</inherited><executions><execution>
    <goals><goal>add-test-source</goal></goals><configuration><sources>
    <source>src/lib</source></sources></configuration></execution></executions></plugin></plugins>""",
    ],
)
def test_overridden_and_noninherited_test_roots_do_not_hide_main_sources(source, build):
    parent_project(source, build)
    assert Reference(source).check(CLAIM, []) == "supported"


@pytest.mark.parametrize(
    "folder",
    [
        "sample",
        "generated-test-sources",
        "IntegrationTest",
        "test-fixtures",
        "generated-Sources",
        "build",
        "demo-app",
    ],
)
def test_flat_production_directory_does_not_admit_special_source_sets(source, folder):
    (source / TARGET).unlink()
    write(source, f"core/src/{folder}/lib/Value.java", TYPE)
    assert Reference(source).check(CLAIM, []) == "unchecked"


def test_package_segment_in_a_standard_production_root_is_not_a_source_set(source):
    (source / TARGET).unlink()
    project(source, "core")
    write(
        source,
        "core/src/main/java/org/example/Value.java",
        TYPE.replace("lib", "org.example"),
    )
    write(source, SOURCE, CALLER.replace("lib", "org.example"))
    assert (
        Reference(source).check({**CLAIM, "symbol": "org.example.Value"}, [])
        == "supported"
    )


@pytest.mark.parametrize(
    ("group", "artifact", "reason"),
    [
        ("org.codehaus.mojo", "build-helper-maven-plugin", "test_source"),
        ("org.other", "different-plugin", "unchecked"),
    ],
)
def test_only_a_known_plugin_can_prove_a_test_source_violation(
    source, group, artifact, reason
):
    project(
        source,
        "client",
        f"""<plugins><plugin><groupId>{group}</groupId><artifactId>{artifact}</artifactId>
        <executions><execution><goals><goal>add-test-source</goal></goals>
        <configuration><sources><source>src-super/app</source></sources></configuration>
        </execution></executions></plugin></plugins>""",
    )
    assert Reference(source).check(CLAIM, []) == reason


@pytest.fixture(
    params=[
        ("src", "org.example"),
        ("src", "org.sample"),
        ("src", "org.test"),
        ("src", "org.it"),
        ("src", "it.demo"),
        ("src", "sample"),
        ("src", "org.build"),
        ("src", "org.target"),
        ("src", "org.generated"),
        ("code", "test.java.util"),
    ]
)
def flat_package(tmp_path, request):
    directory, package = request.param
    path = package.replace(".", "/") + "/Value.java"
    project(tmp_path, "client")
    project(tmp_path, "core")
    project(tmp_path, "other", f"<sourceDirectory>{directory}</sourceDirectory>")
    write(tmp_path, SOURCE, CALLER.replace("lib", package))
    declaration = TYPE.replace("lib", package)
    write(tmp_path, f"core/src/main/java/{path}", declaration)
    return (
        {**CLAIM, "symbol": package + ".Value"},
        f"other/{directory}/{path}",
        declaration,
    )


def test_flat_package_duplicate_suppresses_generated_reference(tmp_path, flat_package):
    from proofreadme.analysis import analyze
    from proofreadme.generation import generate

    claim, duplicate, declaration = flat_package
    original = analyze(tmp_path)
    assert [f.object for f in original.facts if f.relation == "imports"] == ["core"]
    assert "-->" in generate(original)[1]["README.md"]

    write(tmp_path, duplicate, declaration)
    store = analyze(tmp_path)
    assert not any(f.relation == "imports" for f in store.facts)
    assert [(i.file, i.line, i.reason) for i in store.unresolved] == [
        (SOURCE, 2, "ambiguous_import")
    ]
    assert "-->" not in generate(store)[1]["README.md"]

    # Leave the flat root as the only production declaration.
    (tmp_path / "core/src/main/java" / duplicate.split("/", 2)[2]).unlink()
    unique = analyze(tmp_path)
    assert [f.object for f in unique.facts if f.relation == "imports"] == ["other"]
    assert claim["symbol"] in generate(unique)[1]["README.md"]


def test_flat_package_duplicate_invalidates_frozen_reference(tmp_path, flat_package):
    claim, duplicate, declaration = flat_package
    assert Reference(tmp_path).check(claim, []) == "supported"
    write(tmp_path, duplicate, declaration)
    reference = Reference(tmp_path)
    assert reference.check(claim, []) == "unchecked"
    assert not reference.imports.confirmed
    (tmp_path / "core/src/main/java" / duplicate.split("/", 2)[2]).unlink()
    assert Reference(tmp_path).check(claim, []) == "wrong_target"
    assert Reference(tmp_path).check({**claim, "value": "other"}, []) == "supported"


def test_unreadable_competitor_cannot_confirm_a_frozen_import(source):
    project(source, "other", "<sourceDirectory>src</sourceDirectory>")
    name = "other/src/org/example/Value.java"
    write(source, name, TYPE.replace("lib", "org.example"))
    assert Reference(source).check(CLAIM, []) == "supported"
    (source / name).write_bytes(b"// \xff\n")
    assert Reference(source).check(CLAIM, []) == "unchecked"


@pytest.mark.parametrize("directory", ["src", "some/code/src"])
def test_pilot_accepts_both_class_and_import_from_package_named_test(
    source, tmp_path, monkeypatch, directory
):
    from proofreadme.analysis import analyze
    from proofreadme.generation import generate
    from tools import oss_reference
    from tools.oss_pilot import evaluate_preview

    (source / SOURCE).unlink()
    project(source, "client", f"<sourceDirectory>{directory}</sourceDirectory>")
    path = f"client/{directory}/test/app/Caller.java"
    write(source, path, CALLER.replace("package app", "package test.app"))
    anchor = ["caller", "java_type", "test.app.Caller", path, 3]
    (tmp_path / "features.json").write_text(json.dumps({"json": [], "lib": [anchor]}))
    monkeypatch.setattr(oss_reference, "DATA", tmp_path)
    store = analyze(source)
    result = evaluate_preview(source, "json", store, *generate(store))
    assert {
        c["relation"]: c["check"] for c in result["claims"] if c["file"] == path
    } == {"declares_class": "supported", "imports": "supported"}
    assert result["errors"] == [0, 4]
    assert Reference(source).required("lib") == [anchor]


@pytest.mark.parametrize("directory", ["src", "some/code/src"])
def test_import_scope_follows_package_changes_at_any_root_depth(source, directory):
    project(source, "client", f"<sourceDirectory>{directory}</sourceDirectory>")
    name = f"client/{directory}/tests/app/Caller.java"
    claim = {**CLAIM, "file": name}
    write(source, name, CALLER.replace("package app", "package tests.app"))
    assert Reference(source).check(claim, []) == "supported"
    write(source, name, CALLER)
    assert Reference(source).check(claim, []) == "unchecked"


@pytest.mark.parametrize(
    ("folder", "test"),
    [
        ("src/test/java", ""),
        ("src/checks", "<testSourceDirectory>src/checks</testSourceDirectory>"),
    ],
)
def test_local_test_evidence_survives_unresolved_parent(source, folder, test):
    name = f"client/{folder}/app/Caller.java"
    write(source, name, CALLER)
    claim = {**CLAIM, "file": name}
    build = "<sourceDirectory>src</sourceDirectory>" + test
    project(source, "client", build)
    assert Reference(source).check(claim, []) == "test_source"
    parent = "<parent><groupId>x</groupId><artifactId>p</artifactId><version>1</version></parent>"
    project(source, "client", build, parent=parent)
    assert Reference(source).check(claim, []) == "test_source"
    assert Reference(source).check(CLAIM, []) == "unchecked"
    write(source, f"client/{folder}/build.gradle", "")
    assert Reference(source).check(claim, []) == "unchecked"


@pytest.mark.parametrize(
    ("folder", "usage"),
    [
        ("org/example", "test"),
        ("test/java/org/example", "test"),
        ("generated/org/example", "generated"),
        ("samples/org/example", "sample"),
    ],
)
def test_excluded_duplicate_does_not_hide_unique_production_import(
    tmp_path, folder, usage
):
    from proofreadme.analysis import analyze

    project(tmp_path, "client")
    project(tmp_path, "core")
    project(
        tmp_path,
        "other",
        "<sourceDirectory>src</sourceDirectory>"
        "<testSourceDirectory>src/org/example</testSourceDirectory>",
    )
    write(tmp_path, SOURCE, CALLER.replace("lib", "org.example"))
    declaration = TYPE.replace("lib", "org.example")
    write(tmp_path, "core/src/main/java/org/example/Value.java", declaration)
    duplicate = f"other/src/{folder}/Value.java"
    write(tmp_path, duplicate, declaration)
    store = analyze(tmp_path)
    assert next(s.usage for s in store.files if s.file == duplicate) == usage
    assert [f.object for f in store.facts if f.relation == "imports"] == ["core"]
    assert (
        Reference(tmp_path).check({**CLAIM, "symbol": "org.example.Value"}, [])
        == "supported"
    )


@pytest.mark.parametrize("package", ["org.example", "org.test", "test.client", "it"])
def test_flat_root_importer_uses_declared_package_and_test_override(source, package):
    from proofreadme.analysis import analyze
    from proofreadme.generation import generate

    (source / SOURCE).unlink()
    folder = "src/" + package.replace(".", "/")
    origin = f"client/{folder}/Caller.java"
    write(source, origin, CALLER.replace("package app", f"package {package}"))
    build = "<sourceDirectory>src</sourceDirectory>"
    project(source, "client", build)
    claim = {**CLAIM, "file": origin}
    assert Reference(source).check(claim, []) == "supported"
    assert "-->" in generate(analyze(source))[1]["README.md"]

    project(
        source, "client", build + f"<testSourceDirectory>{folder}</testSourceDirectory>"
    )
    assert Reference(source).check(claim, []) == "test_source"
    assert "-->" not in generate(analyze(source))[1]["README.md"]


def test_uncertain_package_under_flat_root_cannot_prove_uniqueness(source):
    project(source, "other", "<sourceDirectory>src</sourceDirectory>")
    write(
        source,
        "other/src/org/example/Value.java",
        "package org.\nexample;\npublic class Value {}",
    )
    assert Reference(source).check(CLAIM, []) == "unchecked"


@pytest.mark.parametrize(
    "other",
    [
        "public enum Value { A }",
        "public @interface Value {}",
        "public class Value {",
    ],
)
def test_unpublishable_competitor_cannot_make_core_unique(source, other):
    from proofreadme.analysis import analyze
    from proofreadme.generation import generate

    project(source, "other", "<sourceDirectory>src</sourceDirectory>")
    for module in ("core", "other"):
        body = other if module == "other" else "public class Value {}"
        write(
            source,
            f"{module}/src/org/example/Value.java",
            "package org.example;\n" + body,
        )
    write(source, SOURCE, CALLER.replace("lib", "org.example"))
    assert (
        Reference(source).check({**CLAIM, "symbol": "org.example.Value"}, [])
        == "unchecked"
    )
    store = analyze(source)
    assert not any(f.relation == "imports" for f in store.facts)
    assert any(
        i.reason == "ambiguous_import" and i.file == SOURCE for i in store.unresolved
    )
    assert "-->" not in generate(store)[1]["README.md"]


def test_no_implicit_package_proof_for_reclassified_importer(source):
    from proofreadme.analysis import analyze
    from proofreadme.analysis.evidence import fact_id
    from proofreadme.generation import generate

    project(source, "client", "<sourceDirectory>src</sourceDirectory>")
    (source / SOURCE).unlink()
    name = "client/src/sample/app/Caller.java"
    write(source, name, CALLER.replace("public class", "class"))
    store = analyze(source)
    edge = next(f for f in store.facts if f.relation == "imports")
    assert edge.usage == "sample"
    next(s for s in store.files if s.file == name).usage = edge.usage = "production"
    edge.id = fact_id(store.repository, edge, name, "lib.Value")
    with pytest.raises(ValueError):
        generate(store)

    # A real package-private unit has no public type witness in saved evidence.
    write(
        source,
        name,
        CALLER.replace("app", "sample.app").replace("public class", "class"),
    )
    store = analyze(source)
    assert any(i.reason == "unresolved_import_source" for i in store.unresolved)
    assert "-->" not in generate(store)[1]["README.md"]


def test_import_without_optional_technology_is_still_checked(source):
    claim = CLAIM.copy()
    del claim["technology"]
    assert Reference(source).check(claim, []) == "supported"


def test_explicit_source_root_wins_over_gwt_overlay(source):
    project(source, "other", "<sourceDirectory>src-super/main/java</sourceDirectory>")
    for module, folder in (("core", "src"), ("other", "src-super/main/java")):
        write(
            source,
            f"{module}/{folder}/org/build/Value.java",
            TYPE.replace("lib", "org.build"),
        )
    write(source, SOURCE, CALLER.replace("lib", "org.build"))
    claim = {**CLAIM, "symbol": "org.build.Value"}
    assert Reference(source).check(claim, []) == "unchecked"
    (source / "core/src/org/build/Value.java").unlink()
    assert Reference(source).check({**claim, "value": "other"}, []) == "supported"


@pytest.mark.parametrize(
    "extra",
    [
        "<groupId>y</groupId>",
        "<version>2</version>",
        "<relativePath>../pom.xml<x/></relativePath>",
    ],
)
def test_parent_fields_must_be_unique_and_literal(source, extra):
    parent_project(source, "")
    path = source / "core/pom.xml"
    path.write_text(path.read_text().replace("</parent>", extra + "</parent>"))
    assert Reference(source).check(CLAIM, []) == "unchecked"


def test_local_parent_coordinates_ignore_surrounding_whitespace_only(source):
    parent_project(source, "", group=" ")
    assert Reference(source).check(CLAIM, []) == "unchecked"
    parent_project(source, "")
    path = source / "pom.xml"
    path.write_text(path.read_text().replace(">x<", "> x <"))
    assert Reference(source).check(CLAIM, []) == "supported"


def test_standalone_standard_test_tree_is_not_a_production_declaration(tmp_path):
    name = "module/src/test/java/lib/Value.java"
    write(tmp_path, name, TYPE)
    claim = {
        **CLAIM,
        "file": name,
        "module": ".",
        "sections": ["features"],
        "relation": "declares_interface",
        "technology": "Java",
        "value": "lib.Value",
    }
    assert Reference(tmp_path).check(claim, []) == "test_source"


def test_unknown_owner_of_a_different_package_does_not_hide_unique_type(source):
    project(source, "other", parent="<parent/>")
    name = "other/src/different/Value.java"
    write(source, name, TYPE.replace("lib", "different"))
    assert Reference(source).check(CLAIM, []) == "supported"
    write(source, name, TYPE)
    assert Reference(source).check(CLAIM, []) == "unchecked"


def test_unreadable_parent_keeps_local_test_evidence_and_build_boundary(source):
    parent_project(source, "")
    name = "core/tests/lib/Caller.java"
    write(source, name, CALLER)
    (source / "pom.xml").write_bytes(b"\xff")
    reference = Reference(source)
    assert reference.test_source(name)
    assert Reference(source).check(CLAIM, []) == "unchecked"


@pytest.mark.parametrize("folder", ["generated-sources", "generated/org.build"])
def test_impossible_package_is_excluded_even_if_unreadable(source, folder):
    project(source, "other", "<sourceDirectory>src</sourceDirectory>")
    name = f"other/src/{folder}/Value.java"
    write(source, name, TYPE)
    (source / name).write_bytes(b"\xff")
    assert Reference(source).check(CLAIM, []) == "supported"


@pytest.mark.parametrize("inherited", ["false</inherited><inherited>true", "false<x/>"])
def test_ambiguous_plugin_inheritance_does_not_prove_production(source, inherited):
    parent_project(
        source,
        f"""<plugins><plugin><inherited>{inherited}</inherited>
      <groupId>org.codehaus.mojo</groupId><artifactId>build-helper-maven-plugin</artifactId>
      <configuration><sources><source>src/lib</source></sources></configuration>
      <executions><execution><goals><goal>add-test-source</goal></goals>
      </execution></executions></plugin></plugins>""",
    )
    assert Reference(source).check(CLAIM, []) == "unchecked"


@pytest.mark.parametrize(
    ("group", "verdict"),
    [
        (" org.codehaus.mojo ", "test_source"),
        ("org.codehaus.mojo</groupId><groupId>fake", "unchecked"),
    ],
)
def test_local_plugin_needs_unambiguous_coordinates(source, group, verdict):
    project(
        source,
        "client",
        f"""<plugins><plugin><groupId>{group}</groupId>
      <artifactId>build-helper-maven-plugin</artifactId>
      <configuration><sources><source>src-super/app</source></sources></configuration>
      <executions><execution><goals><goal>add-test-source</goal></goals>
      </execution></executions></plugin></plugins>""",
        parent="<parent/>",
    )
    assert Reference(source).check(CLAIM, []) == verdict


def test_nested_pom_does_not_make_a_generated_tree_production(source):
    project(source, "target/replica")
    write(source, "target/replica/src/main/java/lib/Value.java", TYPE)
    assert Reference(source).check(CLAIM, []) == "supported"
    (source / TARGET).unlink()
    assert (
        Reference(source).check({**CLAIM, "value": "target/replica"}, []) == "unchecked"
    )
