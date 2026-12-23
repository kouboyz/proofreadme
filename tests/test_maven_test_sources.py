"""Synthetic regression for Maven test source roots, without running a build."""

import pytest

from proofreadme.analysis import analyze
from proofreadme.analysis.scanner import scan
from proofreadme.generation import generate, save
from proofreadme.publication_report import publication
from proofreadme.verification import Context, run_verification


def write(root, name, text):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def pom(root, module, build="", parent=""):
    write(
        root,
        f"{module}/pom.xml",
        f"""<project xmlns="http://maven.apache.org/POM/4.0.0">
      <modelVersion>4.0.0</modelVersion>{parent}
      <groupId>example</groupId><artifactId>{module.split("/")[-1]}</artifactId>
      <version>1</version><build>{build}</build></project>""",
    )


def helper(*paths, goal="add-test-source"):
    sources = "".join(f"<source>{path}</source>" for path in paths)
    return f"""<plugins><plugin>
      <groupId>org.codehaus.mojo</groupId><artifactId>build-helper-maven-plugin</artifactId>
      <executions><execution>
        <goals><goal>{goal}</goal></goals>
        <configuration><sources>{sources}</sources></configuration>
      </execution></executions></plugin></plugins>"""


def verify(root, store, saved=None):
    target = {
        "repository": "local",
        "commit": "1" * 40,
        "snapshot": store.snapshot,
        "modules": store.modules,
        "profile": "default",
        "environment": "synthetic",
    }
    context = Context(target=target, source=target, execution=None)
    return run_verification(root, context, from_dir=saved)


@pytest.mark.usefixtures("pipeline_syntax")
def test_registered_test_types_and_imports_never_reach_readme(tmp_path):
    root = tmp_path / "input"
    write(
        root,
        "core/src/main/java/demo/Value.java",
        "package demo; public class Value {}",
    )
    write(
        root,
        "client/src/main/java/demo/App.java",
        "package demo; import demo.Value; public class App {}",
    )
    for module in ("load", "mobile/load"):
        pom(root, module, helper("benchmark"))
        write(
            root,
            f"{module}/benchmark/demo/Probe.java",
            """
package demo;
import demo.Value;
import org.springframework.web.bind.annotation.GetMapping;
public class Probe {
    @GetMapping("/probe") public int measure() {return 1;}
}""",
        )
    snapshot = scan(root)
    store = analyze(root)
    assert not store.unresolved
    assert {s.file for s in store.files if s.usage == "test"} == {
        "load/benchmark/demo/Probe.java",
        "mobile/load/benchmark/demo/Probe.java",
    }
    assert list(snapshot.files.values()) == store.files
    test_facts = [f for f in store.facts if f.usage == "test"]
    assert len(test_facts) == 6
    assert {(f.module, f.relation, f.object) for f in test_facts} == {
        (module, relation, value)
        for module in ("load", "mobile/load")
        for relation, value in (
            ("declares_class", "demo.Probe"),
            ("declares", "GET /probe"),
            ("imports", "core"),
        )
    }
    audit, files = generate(store)
    assert {f.id for f in test_facts} <= {
        e.fact_id for e in audit.excluded if e.reason == "out_of_scope"
    }
    assert {c.fact_id for _, items in audit.sections for c in items}.isdisjoint(
        f.id for f in test_facts
    )
    text = files["README.md"]
    assert "Probe" not in text and "/probe" not in text
    assert "badges/spring-mvc.svg" not in files
    assert "demo.App" in text and "demo.Value" in text
    assert text.count("-->") == 1 and "`client` から `core` への Java import" in text
    result = verify(root, store)
    assert result.files == files
    assert publication(result)["decision"] == "PARTIAL"
    saved = tmp_path / "saved"
    save(saved, audit, files, store)
    assert verify(root, store, saved) == result

    # Adding new test code changes the snapshot, but no visible section or image.
    write(
        root,
        "load/benchmark/demo/Another.java",
        "package demo; public class Another {}",
    )
    after = analyze(root)
    assert after.snapshot != store.snapshot
    assert verify(root, after).files == files


def test_same_name_in_production_and_test_does_not_hide_import(tmp_path):
    pom(tmp_path, "extra", helper("custom"))
    for folder in ("extra/custom", "main/src/main/java"):
        write(
            tmp_path,
            folder + "/demo/Widget.java",
            "package demo; public class Widget {}",
        )
    write(
        tmp_path,
        "client/src/main/java/demo/Use.java",
        "package demo; import demo.Widget; public class Use {}",
    )
    store = analyze(tmp_path)
    assert not store.unresolved
    assert [(f.module, f.object) for f in store.facts if f.relation == "imports"] == [
        ("client", "main")
    ]


@pytest.mark.parametrize(
    "build",
    [
        helper("benchmark"),
        helper("./benchmark/", "other"),
        helper("${project.basedir}/benchmark"),
        helper("${basedir}/benchmark"),
        "<testSourceDirectory>benchmark</testSourceDirectory>",
    ],
)
def test_only_declared_root_and_module_are_test_sources(tmp_path, build):
    pom(tmp_path, "left", build)
    pom(tmp_path, "right")
    for path in (
        "left/benchmark",
        "left/benchmark-extra",
        "right/benchmark",
        "left/src/main/java/demo/benchmark",
        "left/benchmark/child",
    ):
        write(tmp_path, path + "/Example.java", "public class Example {}")
    pom(tmp_path, "left/benchmark/child")
    result = analyze(tmp_path)
    assert not result.unresolved
    assert {s.file: s.usage for s in result.files if s.language == "Java"} == {
        "left/benchmark/Example.java": "test",
        "left/benchmark-extra/Example.java": "production",
        "right/benchmark/Example.java": "production",
        "left/src/main/java/demo/benchmark/Example.java": "production",
        "left/benchmark/child/Example.java": "production",
    }


@pytest.mark.parametrize(
    "build",
    [
        helper("benchmark", goal="add-source"),
        helper("benchmark").replace("org.codehaus.mojo", "unrelated"),
        helper("benchmark").replace("build-helper-maven-plugin", "unrelated"),
        "<pluginManagement>" + helper("benchmark") + "</pluginManagement>",
        helper("benchmark", goal="add-source").replace(
            "</executions>",
            "<execution><goals><goal>add-test-source</goal></goals><configuration><sources><source>other</source></sources></configuration></execution></executions>",
        ),
    ],
)
def test_unrelated_configuration_cannot_suppress_production(tmp_path, build):
    pom(tmp_path, "product", build)
    write(tmp_path, "product/benchmark/Real.java", "public class Real {}")
    store = analyze(tmp_path)
    assert not store.unresolved
    assert "公開クラス `Real`" in generate(store)[1]["README.md"]


@pytest.mark.parametrize(
    "value", ["../sibling", "/outside", "${env.PRIVATE_DIR}", "bad\\path"]
)
def test_unresolved_roots_are_redacted_and_cannot_reach_siblings(tmp_path, value):
    pom(tmp_path, "app", helper(value, "valid"))
    write(tmp_path, "sibling/Outside.java", "public class Outside {}")
    write(tmp_path, "app/valid/Inside.java", "public class Inside {}")
    store = analyze(tmp_path)
    assert [(i.file, i.reason) for i in store.unresolved] == [
        ("app/pom.xml", "unresolved_test_source")
    ]
    assert value not in store.model_dump_json()
    assert {(f.object, f.usage) for f in store.facts if f.fact_type == "java_type"} == {
        ("Outside", "production"),
        ("Inside", "test"),
    }


def test_local_test_root_survives_unresolved_parent_and_implicit_src_module(tmp_path):
    parent = """<parent><groupId>x</groupId><artifactId>external</artifactId>
       <version>1</version></parent>"""
    pom(tmp_path, "lib", helper("checks/src/main/java"), parent)
    write(tmp_path, "lib/checks/src/main/java/Probe.java", "public class Probe {}")
    store = analyze(tmp_path)
    assert [issue.reason for issue in store.unresolved] == ["unresolved_parent"]
    assert [(f.object, f.usage) for f in store.facts] == [("Probe", "test")]


def test_plugin_level_sources_require_an_active_execution(tmp_path):
    build = """<plugins><plugin>
       <groupId>org.codehaus.mojo</groupId><artifactId>build-helper-maven-plugin</artifactId>
       <configuration><sources><source>probes</source></sources></configuration>
       <executions><execution><goals><goal>add-test-source</goal></goals></execution></executions>
    </plugin></plugins>"""
    pom(tmp_path, "lib", build)
    write(tmp_path, "lib/probes/Probe.java", "public class Probe {}")
    assert scan(tmp_path).files["lib/probes/Probe.java"].usage == "test"
    pom(tmp_path, "lib", build.replace("add-test-source", "add-source"))
    assert scan(tmp_path).files["lib/probes/Probe.java"].usage == "production"


@pytest.mark.parametrize(
    "sources",
    [
        "",
        "<sources/>",
        "<sources>privateFolder</sources>",
        "<sources><dir>privateFolder</dir></sources>",
        "<sources><source><value>privateFolder</value></source></sources>",
    ],
)
def test_unreadable_source_list_prevents_publication(tmp_path, sources, syntax):
    config = helper("privateFolder").replace(
        "<sources><source>privateFolder</source></sources>", sources
    )
    pom(tmp_path, "app", config)
    write(tmp_path, "app/src/main/java/Public.java", "public class Public {}")
    store = analyze(tmp_path)
    assert [item.reason for item in store.unresolved] == ["unresolved_test_source"]
    assert "privateFolder" not in store.model_dump_json()
    result = verify(tmp_path, store)
    assert result.report["issues"] == ["extraction_gap"]
    assert publication(result)["decision"] == "REJECT" and not result.files


def test_shared_sources_processed_once_even_with_many_executions(tmp_path):
    executions = "".join(
        f"<execution><id>execution-{i}</id><goals><goal>add-test-source</goal></goals></execution>"
        for i in range(3)
    )
    build = f"""<plugins><plugin>
       <groupId>org.codehaus.mojo</groupId><artifactId>build-helper-maven-plugin</artifactId>
       <configuration><sources><source>probes</source><source>../bad</source></sources></configuration>
       <executions>{executions}</executions>
    </plugin></plugins>"""
    pom(tmp_path, "lib", build)
    write(tmp_path, "lib/probes/Probe.java", "public class Probe {}")
    store = analyze(tmp_path)
    assert [item.reason for item in store.unresolved] == ["unresolved_test_source"]
    assert next(f.usage for f in store.facts if f.object == "Probe") == "test"


def test_legacy_bundle_rejected_even_if_snapshot_matches(tmp_path, syntax):
    from proofreadme.analysis import extract

    source = tmp_path / "input"
    pom(source, "lib", helper("probe"))
    write(source, "lib/probe/Trial.java", "public class Trial {}")
    write(source, "lib/src/main/java/Real.java", "public class Real {}")
    snapshot = scan(source)
    # Reproduce the old path-only classification with the same source bytes.
    snapshot.files["lib/probe/Trial.java"].usage = "production"
    old = extract(snapshot)
    old_audit, old_files = generate(old)
    assert "Trial" in old_files["README.md"]
    bundle = tmp_path / "legacy"
    save(bundle, old_audit, old_files)
    fresh = analyze(source)
    assert old.snapshot == fresh.snapshot
    assert "Trial" not in generate(fresh)[1]["README.md"]
    rejected = verify(source, fresh, bundle)
    assert rejected.report["issues"] == ["invalid_audit"] and not syntax
    assert publication(rejected)["decision"] == "REJECT"
