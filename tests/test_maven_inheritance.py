"""Synthetic POMs with the same parent supplied locally or by an offline pin."""

import pytest
from maven_sources import helper, offline_parents, verify, write

from proofreadme.analysis import extract
from proofreadme.analysis.evidence import EvidenceStore, fact_id
from proofreadme.analysis.scanner import scan
from proofreadme.generation import generate, save
from proofreadme.verification.binding import trace

MODEL = "<modelVersion>4.0.0</modelVersion>"
BASE = "<groupId>org.demo</groupId><artifactId>base</artifactId><version>1</version>"
KAFKA = "<groupId>org.apache.kafka</groupId><artifactId>kafka-clients</artifactId>"
TEST = "<version>1</version><scope>test</scope>"
RELEASE = "<release>17</release>"
PARAMETERS = "<parameters>true</parameters>"


def dependency(fields=""):
    return f"<dependencies><dependency>{KAFKA}{fields}</dependency></dependencies>"


def management(fields):
    return f"<dependencyManagement>{dependency(fields)}</dependencyManagement>"


def compiler(fields, attributes=""):
    return (
        "<build><plugins><plugin><artifactId>maven-compiler-plugin</artifactId>"
        f"<configuration{attributes}>{fields}</configuration>"
        "</plugin></plugins></build>"
    )


@pytest.fixture(params=["local", "external"])
def family(request, tmp_path, monkeypatch):
    repo, cache, pin = offline_parents(tmp_path, monkeypatch)
    external = request.param == "external"

    def prepare(parent_body, child_body="", namespace=""):
        parent = (
            f"<project{namespace}>{MODEL}{BASE}<packaging>pom</packaging>"
            f"{parent_body}</project>"
        )
        if external:
            pin("base", parent)
        else:
            write(repo, "pom.xml", parent)
        path = "<relativePath/>" if external else ""
        write(
            repo,
            "app/pom.xml",
            f"<project>{MODEL}<parent>{BASE}{path}</parent>"
            f"<artifactId>app</artifactId>{child_body}</project>",
        )
        return scan(repo, parent_cache=cache if external else None)

    return prepare


def checked(snapshot):
    store = extract(snapshot)
    restored = EvidenceStore.model_validate_json(store.model_dump_json())
    assert restored == store and trace(snapshot, restored)
    return restored


@pytest.mark.parametrize(
    "namespace", ["", ' xmlns="http://maven.apache.org/POM/4.0.0"']
)
def test_opaque_plugin_xml_preserves_project_and_inherited_facts(family, namespace):
    plugin = """<build><plugins><plugin><artifactId>maven-antrun-plugin</artifactId>
      <executions><execution><configuration><target>
        <ivy:resolve xmlns:ivy="antlib:org.apache.ivy.ant"/>
      </target></configuration></execution></executions>
      <configuration><custom xmlns="urn:plugin"><release>99</release></custom></configuration>
    </plugin></plugins></build>"""
    parent = (
        management("<version>2</version>")
        + "<properties><maven.compiler.release>17</maven.compiler.release></properties>"
    )
    store = checked(family(parent + plugin, dependency(), namespace))
    assert not store.unresolved
    assert {(f.relation, f.object) for f in store.facts if f.module == "app"} == {
        ("maven_project", "org.demo:app:1"),
        ("inherits_external", "org.demo:base:1")
        if store.external_parents
        else ("inherits", "."),
        ("java_release", "17"),
        ("declares_dependency", "org.apache.kafka:kafka-clients:2"),
    }
    _, files = generate(store)
    assert {"badges/maven.svg", "badges/kafka.svg"} <= files.keys()
    assert "ivy" not in store.model_dump_json()


@pytest.mark.parametrize(
    "section",
    [
        "<dependencyManagement/>",
        "<dependencyManagement><dependencies/></dependencyManagement>",
    ],
)
def test_empty_management_does_not_hide_parent_or_dependencies(family, section):
    store = checked(family(section, section + dependency("<version>1</version>")))
    assert not store.unresolved
    assert [f.object for f in store.facts if f.fact_type == "dependency"] == [
        "org.apache.kafka:kafka-clients:1"
    ]
    assert "badges/maven.svg" in generate(store)[1]


@pytest.mark.parametrize(
    "body",
    [
        "<dependencyManagement/>" * 2,
        "<dependencyManagement><dependencies/><dependencies/></dependencyManagement>",
        "<dependencyManagement><dependency/></dependencyManagement>",
        "<dependencyManagement>text</dependencyManagement>",
        "<dependencyManagement><dependencies/>text</dependencyManagement>",
        management('<version>1</version><scope xmlns="urn:wrong">test</scope>'),
        '<dependencies xmlns="urn:wrong"/>',
        "<dependencyManagement><dependencies>text</dependencies></dependencyManagement>",
        "<build>"
        + helper("test").replace("<sources>", '<sources xmlns="urn:wrong">')
        + "</build>",
    ],
)
def test_invalid_parent_declarations_still_fail_closed(family, body):
    store = checked(family(body, dependency("<version>1</version>")))
    assert not store.facts
    assert ("app/pom.xml", "unresolved_parent") in {
        (i.file, i.reason) for i in store.unresolved
    }


@pytest.mark.usefixtures("pipeline_syntax")
def test_child_management_replaces_entire_entry(family, tmp_path):
    repo = tmp_path / "src"
    write(
        repo,
        "library/pom.xml",
        f"<project>{MODEL}{KAFKA}<version>2</version></project>",
    )
    snapshot = family(
        management(TEST), management("<version>2</version>") + dependency()
    )
    store = checked(snapshot)
    assert not store.unresolved
    edges = [
        f for f in store.facts if f.fact_type in {"dependency", "module_dependency"}
    ]
    assert {(f.relation, f.object, f.scope, f.usage) for f in edges} == {
        (
            "declares_dependency",
            "org.apache.kafka:kafka-clients:2",
            "compile",
            "production",
        ),
        ("depends_on", "library", "compile", "production"),
    }
    audit, files = generate(store)
    assert "![Kafka](badges/kafka.svg)" in files["README.md"]
    assert ">Kafka</text>" in files["badges/kafka.svg"]
    assert "-->" in files["README.md"]
    bundle = tmp_path / "bundle"
    save(bundle, audit, files, store)
    cache = tmp_path / "parents" if store.external_parents else None
    result = verify(repo, store, bundle, parent_cache=cache)
    assert result.files == files and result.report["issues"] == []

    # Even internally consistent stale test-scope IDs must fail source replay.
    for fact in edges:
        fact.scope = fact.usage = "test"
        ref = next(e for e in store.evidence if e.id == fact.evidence_id)
        fact.id = fact_id(store.repository, fact, ref.file, ref.symbol)
    assert not trace(
        snapshot, EvidenceStore.model_validate_json(store.model_dump_json())
    )
    stale_audit, stale_files = generate(store)
    assert (
        "badges/kafka.svg" not in stale_files and "-->" not in stale_files["README.md"]
    )
    legacy = tmp_path / "legacy"
    save(legacy, stale_audit, stale_files)
    rejected = verify(repo, store, legacy, parent_cache=cache)
    assert rejected.report["issues"] == ["invalid_audit"] and not rejected.files


@pytest.mark.parametrize(
    "section",
    [
        "",
        "<dependencyManagement/>",
        "<dependencyManagement><dependencies/></dependencyManagement>",
    ],
)
def test_direct_version_still_receives_managed_test_scope(family, section):
    store = checked(
        family(management(TEST), section + dependency("<version>2</version>"))
    )
    assert not store.unresolved
    (fact,) = [f for f in store.facts if f.fact_type == "dependency"]
    assert (fact.object, fact.scope, fact.usage) == (
        "org.apache.kafka:kafka-clients:2",
        "test",
        "test",
    )
    audit, files = generate(store)
    assert "Kafka" not in files["README.md"] and "badges/kafka.svg" not in files
    assert fact.id in {e.fact_id for e in audit.excluded if e.reason == "out_of_scope"}


def test_missing_managed_version_cannot_reuse_replaced_entry(family):
    store = checked(
        family(management(TEST), management("<scope>runtime</scope>") + dependency())
    )
    # Maven requires a version on the resulting dependency, not on a management entry.
    assert [i.reason for i in store.unresolved] == ["unresolved_dependency"]
    assert not any(f.fact_type == "dependency" for f in store.facts)


@pytest.mark.parametrize(
    ("attributes", "fields", "level", "issues"),
    [
        (' combine.self="override"', PARAMETERS, None, []),
        (' combine.self="override"', "<source>21</source>", "21", []),
        ("", PARAMETERS, "17", []),
        (' combine.children="append"', PARAMETERS, None, ["unresolved_java_version"]),
        (' combine.self="${unknown}"', PARAMETERS, None, ["unresolved_java_version"]),
        (
            "",
            '<release combine.self="${unknown}">21</release>',
            None,
            ["unresolved_java_version"],
        ),
        (
            "",
            '<release combine.self="remove">21</release>',
            None,
            ["unresolved_java_version"],
        ),
        ("", '<release combine.self="override">21</release>', "21", []),
    ],
)
def test_compiler_configuration_inheritance(family, attributes, fields, level, issues):
    store = checked(family(compiler(RELEASE), compiler(fields, attributes)))
    versions = {
        f.module: f.object for f in store.facts if f.fact_type == "java_version"
    }
    if not store.external_parents:
        assert versions.pop(".") == "17"
    assert versions == ({"app": level} if level else {})
    assert [(i.file, i.reason) for i in store.unresolved] == [
        ("app/pom.xml", reason) for reason in issues
    ]
    audit, files = generate(store)
    assert "badges/java.svg" not in files
    # These are declared compiler levels, never a JDK badge or a build result.
    # A child override cannot change the local parent's own declaration.
    expected = []
    if not store.external_parents:
        expected.append((".", "compiler_release", "17", "pom.xml", 1))
    if level == "17" and not store.external_parents:
        expected.append(("app", "compiler_release", "17", "pom.xml", 1))
    if level == "21":
        source = fields == "<source>21</source>"
        kind = "compiler_source" if source else "compiler_release"
        expected.append(("app", kind, "21", "app/pom.xml", 1))
    assert [
        (s.module, s.kind, s.value, s.file, s.line)
        for s in audit.guidance.settings
        if s.kind.startswith("compiler_")
    ] == expected
    build = files["README.md"].split("## ビルド\n", 1)[1].split("## テスト", 1)[0]
    assert "Java の" not in build and "JDK" not in build
    assert "build" in audit.missing


@pytest.mark.parametrize(
    "key", ["<type>test-jar</type>", "<classifier>tests</classifier>"]
)
def test_other_management_keys_cannot_replace_ordinary_jar(family, key):
    store = checked(
        family(
            management(TEST), management("<version>2</version>" + key) + dependency()
        )
    )
    assert [i.reason for i in store.unresolved] == ["unresolved_management"]
    assert [
        (f.object, f.scope, f.usage) for f in store.facts if f.fact_type == "dependency"
    ] == [("org.apache.kafka:kafka-clients:1", "test", "test")]


def test_foreign_compiler_field_cannot_fall_back_to_parent(family):
    store = checked(
        family(compiler(RELEASE), compiler('<release xmlns="urn:other">21</release>'))
    )
    assert store.unresolved
    assert not any(
        f.module == "app" and f.fact_type == "java_version" for f in store.facts
    )


def plugin_management(settings):
    return settings.replace("<plugins>", "<pluginManagement><plugins>").replace(
        "</plugins>", "</plugins></pluginManagement>"
    )


@pytest.mark.parametrize("managed_child", [False, True])
def test_override_does_not_reintroduce_plugin_management_defaults(
    family, managed_child
):
    child = compiler(PARAMETERS, ' combine.self="override"')
    store = checked(
        family(
            plugin_management(compiler(RELEASE)),
            plugin_management(child) if managed_child else child,
        )
    )
    assert not store.unresolved
    assert not any(
        f.module == "app" and f.fact_type == "java_version" for f in store.facts
    )


def test_override_only_affects_matching_plugin(family):
    other = compiler(PARAMETERS, ' combine.self="override"').replace(
        "<artifactId>", "<groupId>org.other</groupId><artifactId>"
    )
    store = checked(family(compiler(RELEASE), other))
    assert not store.unresolved
    assert [
        f.object
        for f in store.facts
        if f.module == "app" and f.fact_type == "java_version"
    ] == ["17"]


def execution(settings):
    return settings.replace(
        "<configuration",
        "<executions><execution><id>default-compile</id><configuration",
    ).replace("</configuration>", "</configuration></execution></executions>")


def test_execution_override_cannot_be_treated_as_plugin_defaults(family):
    child = execution(compiler(PARAMETERS, ' combine.self="override"'))
    store = checked(family(compiler(RELEASE), child))
    assert [i.reason for i in store.unresolved] == ["unresolved_java_version"]
    assert not any(
        f.module == "app" and f.fact_type == "java_version" for f in store.facts
    )


@pytest.mark.parametrize(
    ("group", "artifact", "key"),
    [
        ("org.other", "maven-compiler-plugin", "target"),
        ("org.other", "build-helper-maven-plugin", "sources"),
        ("org.other", "${plugin.artifactId}", "target"),
        ("org.apache.maven.plugins", "${plugin.artifactId}", "target"),
    ],
)
def test_custom_plugin_payload_cannot_invalidate_parent(family, group, artifact, key):
    plugin = f"""<properties><plugin.artifactId>custom</plugin.artifactId></properties>
      <build><plugins><plugin><groupId>{group}</groupId><artifactId>{artifact}</artifactId>
      <configuration><{key}><task xmlns="urn:custom"/></{key}></configuration>
      </plugin></plugins></build>"""
    store = checked(family(plugin, compiler(RELEASE)))
    assert not store.unresolved
    assert [f.object for f in store.facts if f.relation == "java_release"] == ["17"]


@pytest.mark.parametrize("owner", ["plugin", "execution"])
def test_middle_plugin_can_stop_inheritance_without_a_level(family, tmp_path, owner):
    grandchild(tmp_path)
    parent, middle = compiler(RELEASE), compiler(PARAMETERS)
    if owner == "execution":
        parent, middle = execution(parent), execution(middle)
    middle = "<packaging>pom</packaging>" + middle.replace(
        f"<{owner}>", f"<{owner}><inherited>false</inherited>"
    )
    store = checked(family(parent, middle))
    assert not store.unresolved
    assert [
        (f.module, f.object)
        for f in store.facts
        if f.module != "." and f.fact_type == "java_version"
    ] == [("app", "17")]


def test_scope_only_management_can_supply_direct_dependency_with_version(family):
    store = checked(
        family(
            management(TEST),
            management("<scope>runtime</scope>") + dependency("<version>2</version>"),
        )
    )
    assert not store.unresolved
    assert [
        (f.object, f.scope, f.usage) for f in store.facts if f.fact_type == "dependency"
    ] == [("org.apache.kafka:kafka-clients:2", "runtime", "production")]
    assert "badges/kafka.svg" in generate(store)[1]


def test_unrelated_plugin_merge_does_not_mask_compiler(family):
    other = compiler(PARAMETERS, ' combine.self="override"').replace(
        "<artifactId>maven-compiler-plugin",
        "<groupId>${other.groupId}</groupId><artifactId>maven-antrun-plugin",
    )
    store = checked(family(compiler(RELEASE), other))
    assert not store.unresolved
    assert [
        f.object
        for f in store.facts
        if f.module == "app" and f.fact_type == "java_version"
    ] == ["17"]


@pytest.mark.parametrize("same_expression", [False, True])
def test_management_keys_are_compared_before_interpolation(family, same_expression):
    props = "<properties><lib.artifactId>kafka-clients</lib.artifactId></properties>"
    parent = props + management(TEST).replace("kafka-clients", "${lib.artifactId}")
    child = management("<version>2</version>")
    if same_expression:
        child = child.replace("kafka-clients", "${lib.artifactId}")
    store = checked(family(parent, child + dependency()))
    if same_expression:
        assert not store.unresolved
        assert [
            (f.object, f.scope) for f in store.facts if f.fact_type == "dependency"
        ] == [("org.apache.kafka:kafka-clients:2", "compile")]
    else:
        assert [i.reason for i in store.unresolved] == [
            "unresolved_dependency",
            "unresolved_management",
        ]
        assert not any(f.fact_type == "dependency" for f in store.facts)
        assert "badges/kafka.svg" not in generate(store)[1]


def test_explicit_execution_inheritance_can_conflict_with_child_level(family):
    parent = (
        execution(compiler(RELEASE))
        .replace("<plugin>", "<plugin><inherited>false</inherited>")
        .replace("<execution>", "<execution><inherited>true</inherited>")
    )
    store = checked(family(parent, compiler("<release>21</release>")))
    assert [i.reason for i in store.unresolved] == ["unresolved_java_version"]
    assert not any(
        f.module == "app" and f.fact_type == "java_version" for f in store.facts
    )


def grandchild(tmp_path, settings=""):
    write(
        tmp_path / "src",
        "app/child/pom.xml",
        f"""<project>{MODEL}
      <parent><groupId>org.demo</groupId><artifactId>app</artifactId><version>1</version></parent>
      <artifactId>child</artifactId>{settings}</project>""",
    )


@pytest.mark.parametrize("opt_in", ["ancestor", "middle"])
def test_noninherited_plugin_preserves_opted_in_execution(family, tmp_path, opt_in):
    grandchild(tmp_path, compiler("<release>21</release>"))
    parent, middle = execution(compiler(RELEASE)), execution(compiler(PARAMETERS))
    opt = "<execution><inherited>true</inherited>"
    if opt_in == "ancestor":
        parent = parent.replace("<execution>", opt)
    else:
        middle = middle.replace("<execution>", opt)
    middle = "<packaging>pom</packaging>" + middle.replace(
        "<plugin>", "<plugin><inherited>false</inherited>"
    )
    store = checked(family(parent, middle))
    assert [(i.file, i.reason) for i in store.unresolved] == [
        ("app/child/pom.xml", "unresolved_java_version")
    ]
    assert not any(
        f.module == "app/child" and f.fact_type == "java_version" for f in store.facts
    )


def test_foreign_level_cannot_hide_behind_a_valid_sibling(family):
    store = checked(
        family("", compiler(RELEASE + '<release xmlns="urn:other">21</release>'))
    )
    assert [i.reason for i in store.unresolved] == ["unresolved_java_version"]
    assert not any(f.fact_type == "java_version" for f in store.facts)


def test_consistent_compiler_levels_keep_release_provenance(family):
    store = checked(family("", compiler("<target>17</target>" + RELEASE)))
    assert not store.unresolved
    assert [
        (f.relation, f.object) for f in store.facts if f.fact_type == "java_version"
    ] == [("java_release", "17")]


def test_reporting_plugin_configuration_is_opaque(family):
    reports = """<reporting><plugins><plugin><artifactId>custom-report</artifactId>
      <reportSets><reportSet><configuration><format xmlns="urn:custom"/></configuration>
      </reportSet></reportSets></plugin></plugins></reporting>"""
    store = checked(family(reports))
    assert not store.unresolved
    assert any(f.module == "app" and f.fact_type == "project" for f in store.facts)


def test_library_version_prefix_keeps_child_and_masked_origins(family):
    parent = (
        "<properties><version.lib.demo-core>1.0</version.lib.demo-core></properties>"
        + management("<version>${version.lib.demo-core}</version>")
    )
    child = (
        "<properties><version.lib.demo-core>${release.version}</version.lib.demo-core>"
        "<release.version>2.1.Final</release.version></properties>" + dependency()
    )
    snapshot = family(parent, child)
    store = checked(snapshot)
    assert not store.unresolved
    (fact,) = [f for f in store.facts if f.fact_type == "dependency"]
    assert fact.object == "org.apache.kafka:kafka-clients:2.1.Final"
    origin = store.dependency_origins[fact.id]
    assert origin.version_source == "management"
    first, masked, last = origin.version_properties
    assert first.file == last.file == "app/pom.xml"
    assert masked.file in {"pom.xml", "maven:org.demo:base:1"}
    assert [first.index, masked.index, last.index] == [1, 1, 2]
    origin.version_properties.pop()
    assert not trace(snapshot, store)


@pytest.mark.parametrize(
    "key,value",
    [
        ("version.lib.demo", "not-a-version"),
        ("version.lib.demo", "${version.lib.demo}"),
        ("version.lib.secret", "2.0"),
        ("version.lib.demo", "1.0-${suffix}"),
        ("version.plugin.demo", "1.0"),
        ("version.lib..demo", "1.0"),
    ],
)
def test_library_version_does_not_publish_unverified_values(family, key, value):
    props = f"<properties><{key}>{value}</{key}></properties>"
    store = checked(family(props, dependency("<version>${" + key + "}</version>")))
    assert not [f for f in store.facts if f.fact_type == "dependency"]
    assert any(i.reason == "unresolved_dependency" for i in store.unresolved)


def test_library_version_property_is_not_a_dependency_key(family):
    props = "<properties><version.lib.demo>1.0</version.lib.demo></properties>"
    store = checked(
        family(
            props,
            dependency("<version>1</version>").replace(
                "kafka-clients", "${version.lib.demo}"
            ),
        )
    )
    assert not [f for f in store.facts if f.fact_type == "dependency"]
