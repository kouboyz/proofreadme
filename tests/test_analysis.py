import json
import shutil
import tempfile
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from proofreadme.analysis import analyze
from proofreadme.analysis.evidence import EvidenceStore

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
API = FIXTURES / "evaluation/api/source"
REACTOR = FIXTURES / "analysis/reactor/source"


def write(root, name, content):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def test_reactor_edges_types_scopes_and_provenance():
    store = analyze(REACTOR, "ledger")
    assert not store.unresolved
    assert store.modules == [".", "api", "batch", "common"]
    assert "common/src/main/java" in store.directories
    assert {f.language for f in store.files} == {None, "Java"}
    assert {f.build_tool for f in store.files} == {None, "Maven"}
    assert EvidenceStore.model_validate_json(store.model_dump_json()) == store
    refs = {r.id: r for r in store.evidence}
    for fact in store.facts:
        ref = refs[fact.evidence_id]
        source = (REACTOR / ref.file).read_text()
        assert ref.symbol in (source.splitlines()[ref.line - 1] if ref.line else source)
        assert ref.extractor and ref.version
    assert {
        (f.module, f.scope, f.usage)
        for f in store.facts
        if refs[f.evidence_id].technology == "Kafka"
    } == {("api", "test", "test")}
    assert {
        (f.subject, f.object, f.usage)
        for f in store.facts
        if f.relation == "depends_on"
    } == {("api", "common", "production"), ("batch", "common", "production")}
    assert {
        (f.subject, f.object, f.usage) for f in store.facts if f.relation == "imports"
    } == {
        ("api", "common", "production"),
        ("batch", "common", "production"),
        ("api", "common", "test"),
    }
    assert {
        (f.module, f.fact_type)
        for f in store.facts
        if f.fact_type in {"endpoint", "job", "step"}
    } == {("api", "endpoint"), ("batch", "job"), ("batch", "step")}
    assert all(
        "Builder" not in f.object and "Checks" not in f.object for f in store.facts
    )
    assert not any(f.relation in {"calls", "runs_at", "writes_to"} for f in store.facts)
    assert {
        f.module
        for f in store.facts
        if f.relation == "java_release" and f.object == "21"
    } == set(store.modules)
    assert {
        f.subject for f in store.facts if f.relation == "inherits" and f.object == "."
    } == {"api", "batch", "common"}
    assert {f.object for f in store.facts if f.relation == "aggregates"} == {
        "api",
        "batch",
        "common",
    }


def test_unknown_evidence_rejected():
    data = analyze(API).model_dump()
    data["facts"][0]["evidence_id"] = "unknown"
    with pytest.raises(ValidationError):
        EvidenceStore.model_validate(data)


def test_source_only_relocation_and_independence(tmp_path):
    clean = shutil.copytree(API, tmp_path / "copy")
    before = analyze(API)
    assert before == analyze(clean)
    for root in [tmp_path, clean]:
        for name in [
            "expected.json",
            "reference.json",
            "candidates/ci.json",
            "candidates/fake.java",
        ]:
            write(root, name, "public class Wrong {}")
    assert before == analyze(clean)
    assert {f.id for f in analyze(clean, "other").facts}.isdisjoint(
        f.id for f in before.facts
    )


@given(
    st.lists(
        st.sampled_from(["", "// @GET", "  ", "/* public class Fake {} */"]),
        min_size=1,
        max_size=8,
    )
)
def test_trivia_preserves_fact_identity(lines):
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory).resolve()
        for name in ["Entries.java", "pom.xml"]:
            data = (API / name).read_text()
            if name.endswith("java"):
                data = ("\n".join(lines) + "\n") + data
            else:
                data = "<!-- padding -->\n" + data
            write(root, name, data)
        old, new = analyze(API), analyze(root)
        assert old.snapshot != new.snapshot
        assert [f.id for f in old.facts] == [f.id for f in new.facts]
        assert old.evidence != new.evidence


def test_test_code_does_not_change_production(tmp_path):
    root = shutil.copytree(REACTOR, tmp_path / "r")

    def production():
        return {f.id for f in analyze(root).facts if f.usage == "production"}

    before = production()
    write(
        root,
        "batch/src/test/java/demo/core/Account.java",
        "package demo.core; public class Account {}",
    )
    write(
        root,
        "common/src/test/java/demo/Mock.java",
        "import demo.web.Accounts; public class Mock {}",
    )
    assert production() == before


@pytest.mark.parametrize(
    ("folder", "usage"),
    [
        ("src/main/java/org/example", "production"),
        ("src/test/java", "test"),
        ("src/integrationTest/java", "test"),
        ("src/custom/java", "unknown"),
        ("samples/src/main/java", "sample"),
        ("src/main/generated", "generated"),
        ("target/generated-sources", "generated"),
    ],
)
def test_source_sets(tmp_path, folder, usage):
    write(tmp_path, folder + "/Foo.java", "public class Foo {}")
    assert analyze(tmp_path).facts[0].usage == usage


def test_broken_files_are_local(tmp_path):
    write(tmp_path, "bad/pom.xml", "<project>")
    write(tmp_path, "bad/Broken.java", "public class Broken {")
    (tmp_path / "Encoding.java").write_bytes(b"\xff")
    write(tmp_path, "Good.java", "public interface Good {}")
    write(tmp_path, "META-INF/batch-jobs/job.xml", "<job/>")
    store = analyze(tmp_path)
    assert [f.object for f in store.facts] == ["Good"]
    assert {d.reason for d in store.unresolved} == {
        "invalid_java",
        "invalid_encoding",
        "invalid_pom",
        "invalid_job",
    }


@pytest.mark.parametrize("replacement", ["${missing}", "", "${env.KEY}", "[1,2)"])
def test_unresolved_version_is_not_a_dependency(tmp_path, replacement):
    write(
        tmp_path, "pom.xml", (API / "pom.xml").read_text().replace("3.8.0", replacement)
    )
    store = analyze(tmp_path)
    assert [d.reason for d in store.unresolved] == ["unresolved_dependency"]
    assert not any("kafka" in f.object for f in store.facts)
    assert any("jakarta" in f.object for f in store.facts)


def test_missing_parent_and_version_mismatch(tmp_path):
    root = shutil.copytree(REACTOR, tmp_path / "repo")
    pom = root / "api/pom.xml"
    pom.write_text(
        pom.read_text().replace(
            "<parent>", "<parent><relativePath>../../outside/pom.xml</relativePath>"
        )
    )
    pom = root / "batch/pom.xml"
    pom.write_text(
        pom.read_text().replace(
            "ledger-core</artifactId>", "ledger-core</artifactId><version>2</version>"
        )
    )
    store = analyze(root)
    assert {d.reason for d in store.unresolved} == {
        "unresolved_parent",
        "unresolved_module",
        "unresolved_module_dependency",
    }
    assert not any(f.relation == "depends_on" for f in store.facts)


def test_qualified_annotations_dynamic_path_and_false_friends(tmp_path):
    write(
        tmp_path,
        "Demo.java",
        """
        import fake.GET;
        import jakarta.ws.rs.Path;
        @Path("/v1") public class Demo {
            @GET public void wrong() {}
            @jakarta.ws.rs.POST @Path(ROUTE) public void dynamic() {}
            @jakarta.ws.rs.POST @Path("send") public void send() {}
            @jakarta.ws.rs.DELETE private void hidden() {}
            public class Inner { @jakarta.ws.rs.GET public void fake() {} }
        }
    """,
    )
    result = analyze(tmp_path)
    assert [f.object for f in result.facts if f.fact_type == "endpoint"] == [
        "POST /v1/send"
    ]
    assert [d.reason for d in result.unresolved] == ["unresolved_endpoint"]


def test_spring_request_mapping(tmp_path):
    write(
        tmp_path,
        "Demo.java",
        """
        import org.springframework.web.bind.annotation.*;
        @RestController public class Demo {
            @RequestMapping(value="/send", method=RequestMethod.PUT) public void send(){}
            @GetMapping({"/many","/paths"}) public void search(){}
        }
    """,
    )
    result = analyze(tmp_path)
    assert [f.object for f in result.facts if f.fact_type == "endpoint"] == [
        "PUT /send"
    ]
    assert [d.reason for d in result.unresolved] == ["unresolved_endpoint"]


@pytest.mark.parametrize(
    ("count", "exit_code", "verified"),
    [(0, 0, False), (3, 0, True), (2, 1, False), (None, 0, False)],
)
def test_ci_execution(tmp_path, count, exit_code, verified):
    row = {
        "run_id": "run1",
        "cwd": ".",
        "module": ".",
        "argv": ["mvn", "-B", "test"],
        "exit_code": exit_code,
        "tests_run": count,
    }
    write(tmp_path, "ci.json", json.dumps(row))
    fact = analyze(tmp_path).facts[0]
    assert fact.command.tests_verified is verified
    assert fact.command.argv == row["argv"]
    assert fact.command.exit_code == exit_code
    assert fact.command.tests_run == count


def test_definition_separate_from_execution(tmp_path):
    row = {"cwd": ".", "module": ".", "argv": ["mvn", "package"]}
    path = write(tmp_path, "ci.json", json.dumps(row))
    store = analyze(tmp_path)
    assert [f.fact_type for f in store.facts] == ["command_definition"]
    assert store.facts[0].command.argv == row["argv"]
    assert "tests_verified" not in store.facts[0].command.model_dump()
    path.write_text(json.dumps({**row, "exit_code": 0}))
    assert [i.reason for i in analyze(tmp_path).unresolved] == ["command_without_run"]


@pytest.mark.parametrize(
    "folder", ["api/src/test/resources", "samples/foo", "target/generated"]
)
def test_non_build_pom_cannot_shadow_real_modules(tmp_path, folder):
    root = shutil.copytree(REACTOR, tmp_path / "copy")
    baseline = analyze(root)
    write(
        root,
        folder + "/pom.xml",
        """<project><modelVersion>4.0.0</modelVersion>
    <groupId>org.example</groupId><artifactId>ledger-core</artifactId>
    <version>1.2.0</version></project>""",
    )

    def production(store):
        return [f.id for f in store.facts if f.usage == "production"]

    assert production(analyze(root)) == production(baseline)


def test_unknown_managed_test_dependency_cannot_default_to_production(tmp_path):
    pom = (API / "pom.xml").read_text().replace("<scope>test</scope>", "")
    managed = """<dependencyManagement><dependencies><dependency>
        <groupId>org.apache.kafka</groupId><artifactId>kafka-clients</artifactId>
        <scope>test</scope><version>${missing}</version>
        </dependency></dependencies></dependencyManagement>"""
    write(tmp_path, "pom.xml", pom.replace("</project>", managed + "</project>"))
    result = analyze(tmp_path)
    assert any(i.reason == "unresolved_management" for i in result.unresolved)
    assert not any(
        f.usage == "production" and "kafka" in f.object for f in result.facts
    )


@pytest.fixture
def managed_parent(tmp_path):
    write(
        tmp_path,
        "pom.xml",
        """<project><modelVersion>4.0.0</modelVersion>
        <groupId>demo</groupId><artifactId>parent</artifactId><version>1</version>
        <packaging>pom</packaging>
        <properties><dep.version>1</dep.version><dep.scope>compile</dep.scope></properties>
        <dependencyManagement><dependencies><dependency>
          <groupId>org.apache.kafka</groupId><artifactId>kafka-clients</artifactId>
          <version>${dep.version}</version><scope>${dep.scope}</scope>
        </dependency></dependencies></dependencyManagement>
        </project>""",
    )

    def child(name, properties="", overrides=""):
        write(
            tmp_path,
            f"{name}/pom.xml",
            f"""<project><modelVersion>4.0.0</modelVersion>
            <parent><groupId>demo</groupId><artifactId>parent</artifactId><version>1</version></parent>
            <artifactId>{name}</artifactId><properties>{properties}</properties>
            <dependencies><dependency>
              <groupId>org.apache.kafka</groupId><artifactId>kafka-clients</artifactId>
              {overrides}
            </dependency></dependencies></project>""",
        )

    return child


def test_inherited_management_uses_each_child_properties(tmp_path, managed_parent):
    overrides = "<dep.version>2</dep.version><dep.scope>test</dep.scope>"
    managed_parent("api", overrides)
    managed_parent("batch")
    managed_parent("explicit", overrides, "<version>3</version><scope>runtime</scope>")
    store = analyze(tmp_path)
    assert not store.unresolved
    assert {e.version for e in store.evidence if e.extractor == "maven"} == {"2"}
    assert {
        (f.module, f.object, f.scope, f.usage)
        for f in store.facts
        if f.fact_type == "dependency"
    } == {
        ("api", "org.apache.kafka:kafka-clients:2", "test", "test"),
        ("batch", "org.apache.kafka:kafka-clients:1", "compile", "production"),
        ("explicit", "org.apache.kafka:kafka-clients:3", "runtime", "production"),
    }


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("dep.version", "${missing.version}"),
        ("dep.scope", "${env.DEP_SCOPE}"),
        ("dep.scope", "${dep.scope}"),
    ],
)
def test_invalid_child_property_cannot_restore_parent_defaults(
    tmp_path, managed_parent, key, value
):
    managed_parent("api", f"<{key}>{value}</{key}>")
    store = analyze(tmp_path)
    assert not any(f.fact_type == "dependency" for f in store.facts)
    assert [(d.file, d.reason) for d in store.unresolved] == [
        ("api/pom.xml", "unresolved_dependency"),
        ("api/pom.xml", "unresolved_management"),
    ]
    assert value not in store.model_dump_json()


def test_inherited_scope_is_applied_to_module_edges(tmp_path):
    root = shutil.copytree(REACTOR, tmp_path / "repo")
    parent = root / "pom.xml"
    parent.write_text(
        parent.read_text()
        .replace("<properties>", "<properties><dep.scope>compile</dep.scope>")
        .replace("<dependency>", "<dependency><scope>${dep.scope}</scope>")
    )
    api = root / "api/pom.xml"
    api.write_text(
        api.read_text().replace(
            "<dependencies>",
            "<properties><dep.scope>test</dep.scope></properties><dependencies>",
        )
    )
    store = analyze(root)
    assert not store.unresolved
    assert {
        (f.module, f.object, f.scope, f.usage)
        for f in store.facts
        if f.fact_type == "module_dependency"
    } == {
        ("api", "common", "test", "test"),
        ("batch", "common", "compile", "production"),
    }


def test_root_alias_and_ci_goals(tmp_path):
    write(tmp_path, "pom.xml", (API / "pom.xml").read_text())
    record = {
        "module": "api",
        "cwd": ".",
        "argv": ["mvn", "test"],
        "tests_run": 4,
        "run_id": "run1",
        "exit_code": 0,
    }
    for bad in [
        {"module": "ghost"},
        {"module": "bad/name"},
        {"argv": ["mvn", "clean"]},
    ]:
        write(tmp_path, "ci.json", json.dumps({**record, **bad}))
        store = analyze(tmp_path)
        assert store.unresolved
        assert all(not f.command for f in store.facts)
    write(tmp_path, "ci.json", json.dumps(record))
    store = analyze(tmp_path)
    ci_fact = next(f for f in store.facts if f.command)
    assert ci_fact.module == "." and ci_fact.subject == "api"
    assert ci_fact.command.tests_verified


def test_java_import_comment_preserves_semantics(tmp_path):
    root = shutil.copytree(REACTOR, tmp_path / "copy")
    before = analyze(root)
    path = root / "api/src/main/java/demo/web/Accounts.java"
    path.write_text(
        path.read_text().replace("import demo.core.", "import demo./* doc */core.\n")
    )
    assert [f.id for f in before.facts] == [f.id for f in analyze(root).facts]


def test_endpoint_trailing_slash_and_unknown_base(tmp_path):
    java = """import org.springframework.web.bind.annotation.*;
    import org.springframework.web.bind.annotation.GetMapping;
    @RequestMapping("/base") public class Web {
        @GetMapping("/thing/") public void one(){}
        @GetMapping("/thing") public void two(){}
    }"""
    path = write(tmp_path, "Web.java", java)
    assert {f.object for f in analyze(tmp_path).facts if f.fact_type == "endpoint"} == {
        "GET /base/thing",
        "GET /base/thing/",
    }
    path.write_text("import java.util.*;\n" + java)
    result = analyze(tmp_path)
    assert [i.reason for i in result.unresolved] == ["unresolved_annotation"]
    assert not any(f.fact_type == "endpoint" for f in result.facts)


def test_compiler_plugin_conflict(tmp_path):
    pom = (API / "pom.xml").read_text()
    config = """<properties><maven.compiler.release>21</maven.compiler.release></properties>
    <build><plugins><plugin><artifactId>maven-compiler-plugin</artifactId>
    <configuration><release>17</release></configuration></plugin></plugins></build>"""
    write(tmp_path, "pom.xml", pom.replace("</project>", config + "</project>"))
    store = analyze(tmp_path)
    assert any(i.reason == "unresolved_java_version" for i in store.unresolved)
    assert not any(f.fact_type == "java_version" for f in store.facts)
