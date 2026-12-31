"""Source declarations still available when a Maven invocation cannot be proven."""

import pytest

from proofreadme.analysis import analyze
from proofreadme.analysis.scanner import scan
from proofreadme.generation import generate
from proofreadme.publication_report import publication
from proofreadme.verification import Context, run_verification
from proofreadme.verification.binding import trace
from proofreadme.verification.checks import sections
from proofreadme.verification.claims import read_claims

PROFILE = """<profiles><profile><id>other</id>
  <activation><jdk>17</jdk></activation>
</profile></profiles>"""
UNRESOLVED = """<dependencies><dependency>
  <groupId>other</groupId><artifactId>unknown</artifactId>
</dependency></dependencies>"""
BUILD = [
    "パッケージ形式の宣言 `jar` [`pom.xml`](./pom.xml#L6)",
    "Java コンパイル対象の宣言（`target`） `17` [`pom.xml`](./pom.xml#L7)",
]
TEST = [
    "テスト用ソースの配置 [`src/test/java`](./src/test/java/)",
    "JUnit Jupiter のテスト宣言 `example`",
    "[`src/test/java/demo/MainTest.java`](./src/test/java/demo/MainTest.java#L4)",
]


def project(root, name, *, body="", packaging="jar", tests=True):
    root.mkdir(parents=True, exist_ok=True)
    (root / "pom.xml").write_text(
        f"""<project>
  <modelVersion>4.0.0</modelVersion>
  <groupId>demo</groupId>
  <artifactId>{name}</artifactId>
  <version>1.0</version>
  <packaging>{packaging}</packaging>
  <properties><maven.compiler.target>17</maven.compiler.target></properties>
  {body}
</project>"""
    )
    if tests:
        path = root / "src/test/java/demo"
        path.mkdir(parents=True)
        (path / "MainTest.java").write_text(
            """package demo;
import org.junit.jupiter.api.Test;
public class MainTest {
    @Test public void example() {}
}
"""
        )


def render(root):
    store = analyze(root)
    audit, files = generate(store)
    blocks = sections(files["README.md"])
    assert {"build", "test"} <= set(audit.missing)
    assert not audit.guidance.executions
    assert not read_claims(blocks, store, audit, files)
    return store, audit, blocks, files


def test_unresolved_profile_displays_declarations_and_sources(tmp_path):
    project(tmp_path, "demo", body=PROFILE)
    store, audit, blocks, _ = render(tmp_path)
    assert store.lifecycles[0].reason == "unresolved_profile"
    assert not audit.guidance.commands
    for section, claims in (("build", BUILD), ("test", TEST)):
        text = blocks[section]
        assert all(claim in text for claim in claims)
        assert "プロファイルを確定できないため、コマンドは未掲載です" in text
        assert "実行未確認" in text
        assert all(word not in text for word in ("mvn", "件", "成功", "JDK", "実効値"))


def test_declarations_are_not_confirmation_even_when_no_extraction_gaps(
    tmp_path, syntax
):
    project(tmp_path, "demo")
    (tmp_path / ".mvn").mkdir()
    (tmp_path / ".mvn/maven.config").write_text("-DskipTests=true")
    store, audit, blocks, files = render(tmp_path)
    assert not store.unresolved and not audit.guidance.commands
    assert "追加設定" in blocks["build"] and "追加設定" in blocks["test"]
    assert "skipTests" not in files["README.md"]
    src = {
        "repository": "demo",
        "commit": "1" * 40,
        "environment": "synthetic",
        "profile": "default",
        "modules": ["."],
        "snapshot": store.snapshot,
    }
    context = Context.model_validate({"target": src, "source": src, "execution": None})
    verified = run_verification(tmp_path, context)
    report = publication(verified)
    assert report["decision"] == "PARTIAL"
    assert not report["input"]["hasExecutedTests"]
    assert all(report["input"]["sections"][k] == "MISSING" for k in ("build", "test"))


@pytest.mark.parametrize(
    ("section", "before", "after"),
    [
        ("build", "pom.xml#L7", "pom.xml#L8"),
        ("build", "`17`", "`21`"),
        ("test", "`example`", "`imagined`"),
        ("test", "./src/test/java/)", "./src/main/java/)"),
        ("test", "実行未確認", "実行済み"),
        ("build", "プロファイル", "依存関係"),
    ],
)
def test_fallback_has_independent_source_checks(tmp_path, section, before, after):
    project(tmp_path, "demo", body=PROFILE)
    store, audit, blocks, files = render(tmp_path)
    assert before in blocks[section]
    blocks[section] = blocks[section].replace(before, after)
    assert read_claims(blocks, store, audit, files) == {section}


@pytest.mark.parametrize("problem", [PROFILE, UNRESOLVED])
def test_broken_reactor_does_not_erase_sibling_build_unit(tmp_path, problem):
    multi = tmp_path / "multi"
    project(
        multi,
        "multi",
        body="<modules><module>api</module><module>lib</module></modules>",
        packaging="pom",
        tests=False,
    )
    project(multi / "api", "api", body=problem)
    project(multi / "lib", "lib")
    project(tmp_path / "independent", "independent")
    _, audit, blocks, _ = render(tmp_path)
    assert [(r.cwd, r.targets, r.argv) for r in audit.guidance.commands] == [
        ("independent", ["independent"], ["mvn", "package"]),
        ("independent", ["independent"], ["mvn", "test"]),
    ]
    for section, phase in (("build", "package"), ("test", "test")):
        body = blocks[section]
        assert f"(cd independent && mvn {phase})" in body
        assert "コマンドは未掲載です" in body
        assert "](./multi/api/" in body and "(cd multi" not in body


@pytest.mark.parametrize("connection", ["dependency", "parent", "transitive"])
def test_other_unit_is_not_independent_if_linked_to_an_unresolved_pom(
    tmp_path, connection
):
    project(
        tmp_path / "broken",
        "broken",
        body=UNRESOLVED,
        packaging="pom" if connection == "parent" else "jar",
    )
    if connection == "parent":
        link = """<parent><groupId>demo</groupId><artifactId>broken</artifactId>
           <version>1.0</version><relativePath>../broken/pom.xml</relativePath></parent>"""
    else:
        link = """<dependencies><dependency><groupId>demo</groupId>
           <artifactId>broken</artifactId><version>1.0</version></dependency></dependencies>"""
        if connection == "transitive":
            project(tmp_path / "lib", "lib", body=link)
            link = link.replace("broken", "lib")
    project(tmp_path / "app", "app", body=link)
    _, audit, blocks, _ = render(tmp_path)
    assert not audit.guidance.commands
    assert "(cd app" not in blocks["test"] and "実行未確認" in blocks["build"]


def test_project_only_shows_a_declared_property_and_its_origin(tmp_path):
    project(tmp_path, "demo", body=PROFILE)
    pom = tmp_path / "pom.xml"
    pom.write_text(
        pom.read_text().replace(
            "<maven.compiler.target>17</maven.compiler.target>",
            "<lang.version>17</lang.version>\n<maven.compiler.target>${lang.version}</maven.compiler.target>",
        )
    )
    _, _, blocks, _ = render(tmp_path)
    assert "pom.xml#L7" in blocks["build"] and "pom.xml#L8" in blocks["build"]
    assert "17" in blocks["build"]


def test_undetermined_test_framework_does_not_become_a_declaration(tmp_path):
    project(tmp_path, "demo", body=PROFILE)
    path = tmp_path / "src/test/java/demo/MainTest.java"
    path.write_text("package demo; public class MainTest {}")
    _, _, blocks, _ = render(tmp_path)
    assert TEST[0] in blocks["test"]
    assert all(t not in blocks["test"] for t in ("JUnit", "件", "example"))


def test_unreadable_coordinates_cannot_prove_an_externally_named_dependency_independent(
    tmp_path,
):
    project(
        tmp_path / "broken",
        "broken",
        body="""<parent>
        <groupId>demo</groupId><artifactId>missing</artifactId><version>1</version>
        <relativePath/></parent>""",
    )
    project(
        tmp_path / "app",
        "app",
        body="""<dependencies><dependency><groupId>demo</groupId>
           <artifactId>broken</artifactId><version>1.0</version></dependency></dependencies>""",
    )
    project(tmp_path / "standalone", "standalone")
    store, audit, blocks, _ = render(tmp_path)
    assert any(
        i.file == "broken/pom.xml" and i.reason == "unresolved_parent"
        for i in store.unresolved
    )
    assert [c.targets for c in audit.guidance.commands] == [
        ["standalone"],
        ["standalone"],
    ]
    assert "(cd app" not in blocks["build"]


def test_no_known_lifecycle_still_preserves_local_sites(tmp_path):
    project(tmp_path, "archive", packaging="ear")
    _, audit, blocks, _ = render(tmp_path)
    assert not audit.guidance.commands
    assert "パッケージ形式の宣言 `ear`" in blocks["build"]
    assert BUILD[1] in blocks["build"]
    assert TEST[0] in blocks["test"]
    assert "mvn" not in blocks["build"] + blocks["test"]


def test_no_notes_or_test_inference_from_dependency_only(tmp_path):
    project(
        tmp_path,
        "demo",
        tests=False,
        body=PROFILE
        + """<dependencies>
        <dependency><groupId>org.junit.jupiter</groupId><artifactId>junit-jupiter</artifactId>
        <version>5.11.0</version><scope>test</scope></dependency></dependencies>""",
    )
    _, audit, blocks, _ = render(tmp_path)
    assert audit.guidance.test_dependencies
    assert blocks["test"].split("\n", 1)[1].strip() == "未確認です。"


def test_static_definition_on_one_unit_does_not_hide_unresolved_sibling_sources(
    tmp_path,
):
    project(tmp_path / "broken", "broken", body=UNRESOLVED)
    project(tmp_path / "ready", "ready")
    (tmp_path / "ci.json").write_text(
        '{"module":"ready","cwd":"ready","argv":["mvn","-B","package"]}'
    )
    _, audit, blocks, _ = render(tmp_path)
    assert audit.guidance.commands[0].origin == "definition"
    assert "(cd ready && mvn -B package)" in blocks["build"]
    assert "(cd broken" not in blocks["build"]
    assert "./broken/pom.xml#L6" in blocks["build"]


@pytest.mark.parametrize(
    "shape",
    [
        "outside",
        "profile",
        "file",
        "duplicate",
        "outside-profile",
        "outside-file",
        "outside-profile-file",
    ],
)
def test_unproven_aggregation_stays_scoped_to_affected_projects(tmp_path, shape):
    owner = tmp_path / "broken"
    module = "../child" if "outside" in shape else "child"
    if "file" in shape.split("-"):
        module += "/pom.xml"
    modules = f"<modules><module>{module}</module></modules>"
    if "profile" in shape:
        body = PROFILE.replace("</profile>", modules + "</profile>")
    elif shape == "duplicate":
        body = modules
        project(owner / "child" / "nested", "nested")
        project(
            owner / "child",
            "child",
            packaging="pom",
            body="<modules><module>nested</module></modules>",
        )
        body = body.replace("</modules>", "<module>child/nested</module></modules>")
    else:
        body = modules + UNRESOLVED
    project(owner, "broken", packaging="pom", tests=False, body=body)
    if shape != "duplicate":
        project(tmp_path / "child" if "outside" in shape else owner / "child", "child")
    project(tmp_path / "ready", "ready")
    store, audit, _, _ = render(tmp_path)
    assert [c.targets for c in audit.guidance.commands] == [["ready"], ["ready"]]
    assert trace(scan(tmp_path), store)
    if shape in {"outside-profile", "outside-file", "outside-profile-file"}:
        assert not any(f.relation == "aggregates" for f in store.facts)
        (possible,) = [f for f in store.facts if f.relation == "mentions_module"]
        assert (possible.module, possible.object) == ("broken", "child")
        store.facts.remove(possible)
        assert not trace(scan(tmp_path), store)


def test_unknown_module_target_does_not_prove_independence(tmp_path):
    modules = "<modules><module>../${selectedChild}</module></modules>"
    project(tmp_path / "root", "root", packaging="pom", body=modules, tests=False)
    project(tmp_path / "other", "other")
    store, audit, _, files = render(tmp_path)
    assert not audit.guidance.commands
    assert "unknown_module_target" in {i.reason for i in store.unresolved}
    assert "selectedChild" not in files["README.md"] + store.model_dump_json()


IMPORT = """<dependencyManagement><dependencies>
    <dependency><groupId>demo</groupId><artifactId>lib</artifactId>
    <version>1.0</version><type>pom</type><scope>import</scope></dependency>
    </dependencies></dependencyManagement>"""
MANAGEMENT = """<dependencyManagement><dependencies>
    <dependency><groupId>org.example</groupId><artifactId>util</artifactId>
    <version>2.0</version></dependency></dependencies></dependencyManagement>"""
UTIL = """<dependencies><dependency><groupId>org.example</groupId>
    <artifactId>util</artifactId></dependency></dependencies>"""


@pytest.mark.parametrize("inherited", [True, False])
@pytest.mark.parametrize("used", [True, False])
@pytest.mark.parametrize("error", [True, False])
def test_even_unused_local_bom_is_part_of_build_unit(tmp_path, inherited, used, error):
    project(
        tmp_path / "lib",
        "lib",
        packaging="pom",
        tests=False,
        body=MANAGEMENT + (UNRESOLVED if error else ""),
    )
    if inherited:
        project(
            tmp_path / "parent", "parent", body=IMPORT, tests=False, packaging="pom"
        )
        body = """<parent><groupId>demo</groupId><artifactId>parent</artifactId>
            <version>1.0</version><relativePath>../parent/pom.xml</relativePath></parent>"""
    else:
        body = IMPORT
    project(tmp_path / "app", "app", body=body + (UTIL if used else ""))
    project(tmp_path / "ready", "ready")
    store, audit, blocks, _ = render(tmp_path)
    assert trace(scan(tmp_path), store)
    assert [c.targets for c in audit.guidance.commands] == (
        [["ready"]] * 2 if error else [["app"], ["ready"]] * 2
    )
    assert "imports_bom" not in blocks["architecture"]
    assert not any(
        f.fact_type == "module_dependency" and f.object == "lib" for f in store.facts
    )
    (link,) = [
        f for f in store.facts if f.module == "app" and f.relation == "imports_bom"
    ]
    refs = {e.id: e for e in store.evidence}
    assert link.object == "lib" and link.usage == "build"
    assert refs[link.evidence_id].file == (
        "parent/pom.xml" if inherited else "app/pom.xml"
    )
    store.facts.remove(link)
    assert not trace(scan(tmp_path), store)


def test_rehashed_bom_cannot_name_a_jar_project(tmp_path):
    from proofreadme.analysis.evidence import fact_id

    project(tmp_path / "lib", "lib", packaging="pom")
    project(tmp_path / "app", "app", body=IMPORT)
    project(tmp_path / "other", "other")
    store = analyze(tmp_path)
    (link,) = [f for f in store.facts if f.relation == "imports_bom"]
    ref = next(e for e in store.evidence if e.id == link.evidence_id)
    link.object = "other"
    link.id = fact_id(store.repository, link, ref.file, ref.symbol)
    with pytest.raises(ValueError, match="invalid local BOM"):
        generate(store)
