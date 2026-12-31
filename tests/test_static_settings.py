"""Hand-written static declarations are distinct from completed CI tasks."""

import pytest

from proofreadme.analysis import analyze


def write(root, file, body):
    path = root / file
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(body)


def pom(root, settings):
    write(
        root,
        "pom.xml",
        f"""<project xmlns="http://maven.apache.org/POM/4.0.0">
<modelVersion>4.0.0</modelVersion>
<groupId>demo</groupId><artifactId>imports</artifactId><version>1</version>
{settings}
</project>""",
    )


def observed(root):
    return [
        (s.module, s.kind, s.value, s.file, s.line, s.property_line)
        for s in analyze(root).settings
    ]


def test_declared_config_and_test_only(tmp_path):
    pom(
        tmp_path,
        """<!-- <packaging>war</packaging> -->
<packaging>jar</packaging>
<properties>
<java.version>17</java.version>
<maven.compiler.release>${java.version}</maven.compiler.release>
</properties>""",
    )
    file = "src/test/java/demo/ImportTest.java"
    write(
        tmp_path,
        file,
        """package demo;
import org.junit.jupiter.api.Test;
class ImportTest {
    @Test
    void readsRows() {}
    void helper() {}
}""",
    )
    assert observed(tmp_path) == [
        (".", "packaging", "jar", "pom.xml", 5, None),
        (".", "compiler_release", "17", "pom.xml", 8, 7),
        (".", "junit_jupiter", "readsRows", file, 4, None),
    ]


@pytest.mark.parametrize(
    ("body", "kind", "value"),
    [
        (
            "<properties><maven.compiler.target>1.8</maven.compiler.target></properties>",
            "compiler_target",
            "1.8",
        ),
        (
            "<properties><maven.compiler.source>11</maven.compiler.source></properties>",
            "compiler_source",
            "11",
        ),
        (
            (
                "<properties><maven.compiler.source>17</maven.compiler.source>"
                "<maven.compiler.target>17</maven.compiler.target></properties>"
            ),
            "compiler_target",
            "17",
        ),
        (
            (
                "<build><plugins><plugin><artifactId>maven-compiler-plugin</artifactId>"
                "<configuration><target>21</target></configuration></plugin></plugins></build>"
            ),
            "compiler_target",
            "21",
        ),
    ],
)
def test_compiler_setting_provenance(tmp_path, body, kind, value):
    pom(tmp_path, body)
    assert observed(tmp_path) == [(".", kind, value, "pom.xml", 4, None)]


def test_explicit_plugin_value_from_overriding_child(tmp_path):
    pom(
        tmp_path,
        """<packaging>pom</packaging>
<properties><java.version>11</java.version></properties>
<build><plugins><plugin><artifactId>maven-compiler-plugin</artifactId>
<configuration>
<release>${java.version}</release>
</configuration></plugin></plugins></build>""",
    )
    write(
        tmp_path,
        "sub/pom.xml",
        """<project><modelVersion>4.0.0</modelVersion>
<parent><groupId>demo</groupId><artifactId>imports</artifactId><version>1</version></parent>
<artifactId>sub</artifactId>
<properties><java.version>17</java.version></properties>
</project>""",
    )
    assert observed(tmp_path) == [
        (".", "packaging", "pom", "pom.xml", 4, None),
        (".", "compiler_release", "11", "pom.xml", 8, 5),
        ("sub", "compiler_release", "17", "pom.xml", 8, 4),
    ]
    assert analyze(tmp_path).settings[-1].property_file == "sub/pom.xml"


@pytest.mark.parametrize(
    "body",
    [
        "",
        "<properties><java.version>17</java.version></properties>",
        (
            "<properties><maven.compiler.release>17</maven.compiler.release>"
            "<maven.compiler.target>11</maven.compiler.target></properties>"
        ),
        "<properties><maven.compiler.release>${env.JDK}</maven.compiler.release></properties>",
        "<packaging>jar</packaging><packaging>war</packaging>",
        "<packaging>${unresolved}</packaging>",
        "<packaging>secretValue</packaging>",
        (
            "<build><plugins><plugin><artifactId>other</artifactId>"
            "<configuration><release>21</release></configuration></plugin></plugins></build>"
        ),
        (
            "<build><plugins><plugin><artifactId>maven-compiler-plugin</artifactId><executions>"
            "<execution><goals><goal>testCompile</goal></goals><configuration><release>21</release>"
            "</configuration></execution></executions></plugin></plugins></build>"
        ),
        (
            "<dependencies><dependency><groupId>org.junit.jupiter</groupId>"
            "<artifactId>junit-jupiter-api</artifactId><scope>test</scope>"
            "<version>5.11.0</version></dependency></dependencies>"
        ),
    ],
)
def test_no_effective_version_or_test_inference(tmp_path, body):
    pom(tmp_path, body)
    assert not observed(tmp_path)


@pytest.mark.parametrize(
    "body",
    [
        "class ImportTest { void reads() {} }",
        "class ImportTest { @Test void reads() {} }",
        "import org.junit.Test; class ImportTest { @Test void reads() {} }",
        'import org.junit.jupiter.api.Test; class ImportTest { String label = "@Test"; }',
        "import org.junit.jupiter.api.Test; class ImportTest { @interface Test {} @Test void reads() {} }",
        "import org.junit.jupiter.api.Test; class ImportTest { @Test static void reads() {} }",
        "import org.junit.jupiter.api.Test; class ImportTest { @Test int reads() { return 0; } }",
        "import org.junit.jupiter.api.Test; class ImportTest { @Test private void reads() {} }",
        "import org.junit.jupiter.api.Test; class ImportTest { @Test void secretValue() {} }",
        "import org.junit.jupiter.api.Test; class ImportTest { /* @Test */ void reads() {} }",
        (
            r"import org.junit.jupiter.api.Test; class ImportTest { @Test \u002f\u002f"
            "\n void reads() {} }"
        ),
    ],
)
def test_no_name_or_annotation_inference(tmp_path, body):
    write(tmp_path, "src/test/java/demo/ImportTest.java", "package demo; " + body)
    assert not observed(tmp_path)


def test_only_test_scope_and_real_jupiter(tmp_path):
    java = "package demo; class Tests { @org.junit.jupiter.api.Test void runs() {} }"
    file = "app/src/test/java/demo/Tests.java"
    write(tmp_path, file, java)
    write(tmp_path, "app/src/main/java/demo/Other.java", java.replace("Tests", "Other"))
    assert observed(tmp_path) == [("app", "junit_jupiter", "runs", file, 1, None)]
    write(
        tmp_path,
        "app/src/test/java/org/junit/jupiter/api/Test.java",
        "package org.junit.jupiter.api; public @interface Test {}",
    )
    assert not observed(tmp_path)


def test_site_and_scope_must_be_traceable(tmp_path):
    from proofreadme.analysis.evidence import EvidenceStore

    pom(tmp_path, "<packaging>jar</packaging>")
    model = analyze(tmp_path).model_dump()
    model["settings"][0]["line"] = 500
    with pytest.raises(ValueError):
        EvidenceStore.model_validate(model)


def test_mutating_an_existing_record_cannot_publish_another_value(tmp_path):
    pom(tmp_path, "<packaging>jar</packaging>")
    data = analyze(tmp_path)
    data.settings[0].value = "war"
    with pytest.raises(ValueError):
        data.references()


def test_non_ascii_version_is_not_a_valid_target(tmp_path):
    pom(
        tmp_path,
        "<properties><maven.compiler.target>1２</maven.compiler.target></properties>",
    )
    assert not observed(tmp_path)


def test_missing_project_evidence_cannot_supply_packaging(tmp_path):
    pom(tmp_path, "<packaging>jar</packaging>")
    file = tmp_path / "pom.xml"
    file.write_text(file.read_text().replace("demo", "abc." * 126 + "d"))
    record = analyze(tmp_path)
    assert not record.settings
    assert "unsafe_value" in {issue.reason for issue in record.unresolved}


def test_explicit_profile_chooses_the_cited_declaration(tmp_path):
    pom(
        tmp_path,
        """<properties><maven.compiler.release>11</maven.compiler.release></properties>
<profiles><profile><id>audit</id>
<properties><maven.compiler.release>21</maven.compiler.release></properties>
</profile></profiles>""",
    )
    unresolved = analyze(tmp_path)
    (local,) = unresolved.settings
    assert local.declaration_only and (local.kind, local.value, local.line) == (
        "compiler_release",
        "11",
        4,
    )
    assert not any(f.fact_type == "java_version" for f in unresolved.facts)
    (s,) = analyze(tmp_path, maven_profile="audit").settings
    assert (s.kind, s.value, s.line) == ("compiler_release", "21", 6)


def test_colliding_wildcard_or_inherited_type_is_not_jupiter(tmp_path):
    path = "src/test/java/demo/Example.java"
    write(
        tmp_path,
        path,
        """package demo;
import org.junit.jupiter.api.*;
class Example { @Test void checks() {} }""",
    )
    assert observed(tmp_path) == [(".", "junit_jupiter", "checks", path, 3, None)]
    write(tmp_path, "src/test/java/demo/Test.java", "package demo; @interface Test {}")
    assert not observed(tmp_path)
    write(
        tmp_path,
        path,
        """package demo;
import org.junit.jupiter.api.Test;
class Base { @interface Test {} }
class Example extends Base { @Test void checks() {} }""",
    )
    assert not observed(tmp_path)


@pytest.mark.parametrize(
    ("java", "import_name"),
    [
        (r"package demo; // \u000a @interface Test {}", "*"),
        (r"package org.junit.jupiter.api; // \u000a public @interface Test {}", "Test"),
        (r"package demo; // \u000a public class org {}", None),
    ],
)
def test_ambiguous_lexer_in_peer_does_not_create_test(tmp_path, java, import_name):
    directory = "src/test/java/demo/"
    write(tmp_path, directory + "Test.java", java)
    imports = f"import org.junit.jupiter.api.{import_name};" if import_name else ""
    annotation = "Test" if imports else "org.junit.jupiter.api.Test"
    write(
        tmp_path,
        directory + "Other.java",
        f"""package demo;
{imports}
class Other {{ @{annotation} void check() {{}} }}""",
    )
    assert not observed(tmp_path)


def test_maven_test_source_root_is_not_a_production_test(tmp_path):
    pom(
        tmp_path,
        "<build><testSourceDirectory>specs</testSourceDirectory></build>",
    )
    test = "specs/demo/Example.java"
    java = (
        "package demo; class Example { @org.junit.jupiter.api.Test void checks() {} }"
    )
    write(tmp_path, test, java)
    write(tmp_path, "src/main/java/demo/Other.java", java.replace("Example", "Other"))
    assert observed(tmp_path) == [(".", "junit_jupiter", "checks", test, 1, None)]


@pytest.mark.parametrize("change", ["drop", "relabel"])
def test_replay_binds_even_rehashed_or_missing_settings(tmp_path, change):
    from proofreadme.analysis.evidence import EvidenceStore, digest
    from proofreadme.analysis.scanner import scan
    from proofreadme.verification.binding import trace

    pom(tmp_path, "<packaging>jar</packaging>")
    data = analyze(tmp_path).model_dump()
    if change == "drop":
        del data["settings"]
    else:
        changed = data["settings"][0]
        changed["value"] = "war"
        del changed["id"]
        changed["id"] = "s_" + digest(changed)
    assert not trace(scan(tmp_path), EvidenceStore.model_validate(data))
