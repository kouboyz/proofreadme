import pytest

from proofreadme.analysis import extract
from proofreadme.analysis.evidence import Collector, EvidenceStore
from proofreadme.analysis.scanner import scan
from proofreadme.analysis_report import Gold, match_facts
from proofreadme.verification import Context, run_verification
from proofreadme.verification.binding import trace


def project(root, parent_properties, child_properties=""):
    gav = "<groupId>demo</groupId><artifactId>parent</artifactId><version>1</version>"
    (root / "pom.xml").write_text(
        f"""<project xmlns="http://maven.apache.org/POM/4.0.0">
        <modelVersion>4.0.0</modelVersion>{gav}<packaging>pom</packaging>
        <properties>{parent_properties}</properties></project>"""
    )
    (root / "app").mkdir()
    (root / "app/pom.xml").write_text(
        f"""<project><modelVersion>4.0.0</modelVersion><parent>{gav}</parent>
        <artifactId>${{child.artifactId}}</artifactId>
        <properties>{child_properties}</properties>
        <name>unrelated</name></project>"""
    )
    return scan(root)


def verify(root, snapshot, monkeypatch):
    monkeypatch.setattr(
        "proofreadme.verification.checks.check_syntax",
        lambda *_: {"markdownlint": "passed", "mermaid": "not_applicable"},
    )
    target = {
        "repository": "demo",
        "commit": "1" * 40,
        "snapshot": snapshot.id,
        "modules": [".", "app"],
        "profile": "default",
        "environment": "synthetic",
    }
    ctx = Context.model_validate(
        {"target": target, "source": target, "execution": None}
    )
    return run_verification(root, ctx)


def test_project_artifact_from_parent_is_traceable(tmp_path, monkeypatch):
    snapshot = project(tmp_path, "<child.artifactId>widget</child.artifactId>")
    store = extract(snapshot)
    assert not store.unresolved
    assert "widget" not in snapshot.contents["app/pom.xml"]
    result = verify(tmp_path, snapshot, monkeypatch)
    assert result.report["issues"] == []
    assert result.report["final"] == "incomplete" and result.files
    gold = Gold.model_validate(
        {
            "required_features": [],
            "facts": [
                {
                    "id": "child",
                    "module": "app",
                    "fact_type": "project",
                    "usage": "build",
                    "subject": "app",
                    "relation": "maven_project",
                    "object": "demo:widget:1",
                    "file": "app/pom.xml",
                    "symbol": "widget",
                    "technology": "Maven",
                }
            ],
        }
    )
    answers, traced = match_facts(gold, store, snapshot)
    assert [a.id for a in answers.values()] == ["child"]
    assert traced == {f.id for f in store.facts}


def test_chain_resolves_in_each_child_scope(tmp_path):
    snapshot = project(
        tmp_path,
        "<child.artifactId>${base.artifactId}</child.artifactId>"
        "<base.artifactId>first</base.artifactId>",
        "<base.artifactId>second</base.artifactId>",
    )
    (tmp_path / "sibling").mkdir()
    (tmp_path / "sibling/pom.xml").write_text(
        snapshot.contents["app/pom.xml"].replace(
            "<base.artifactId>second</base.artifactId>", ""
        )
    )
    snapshot = scan(tmp_path)
    store = extract(snapshot)
    assert not store.unresolved
    assert {f.module: f.object for f in store.facts if f.fact_type == "project"} == {
        ".": "demo:parent:1",
        "app": "demo:second:1",
        "sibling": "demo:first:1",
    }
    assert trace(snapshot, store)


@pytest.mark.parametrize(
    "override",
    [
        "${missing.artifactId}",
        "${child.artifactId}",
        "${alias.artifactId}",
        "${project.artifactId}",
        "first</child.artifactId><child.artifactId>second",
        "first<unexpected/>",
    ],
)
def test_invalid_override_never_uses_inherited_default(tmp_path, monkeypatch, override):
    snapshot = project(
        tmp_path,
        "<child.artifactId>widget</child.artifactId>"
        "<alias.artifactId>${child.artifactId}</alias.artifactId>",
        f"<child.artifactId>{override}</child.artifactId>",
    )
    store = extract(snapshot)
    assert [(i.file, i.reason) for i in store.unresolved] == [
        ("app/pom.xml", "invalid_pom")
    ]
    assert all(f.module != "app" for f in store.facts)
    assert override not in store.model_dump_json()
    result = verify(tmp_path, snapshot, monkeypatch)
    assert result.report["final"] == "blocked" and not result.files
    assert [a["issues"] for a in result.report["attempts"]] == [["extraction_gap"]] * 2


@pytest.mark.parametrize(
    "file, symbol, gav",
    [
        ("app/pom.xml", "unrelated", "demo:unrelated:1"),
        ("app/pom.xml", "parent", "demo:parent:1"),
        ("app/pom.xml", "local", "demo:local:2"),
        ("pom.xml", "widget", "demo:widget:1"),
    ],
)
def test_other_literals_do_not_prove_coordinate(tmp_path, file, symbol, gav):
    snapshot = project(
        tmp_path,
        "<child.artifactId>widget</child.artifactId>",
        "<child.artifactId>local</child.artifactId>",
    )
    store = extract(snapshot)
    assert not store.unresolved and trace(snapshot, store)
    # Forge a consistent ID pair, so rejecting the record requires source checks.
    original = next(
        f for f in store.facts if f.module == "app" and f.fact_type == "project"
    )
    out = Collector(store.repository, store.snapshot, [])
    out.add(
        snapshot.files[file],
        "maven",
        symbol,
        "project",
        "app",
        "maven_project",
        gav,
        module="app",
        technology="Maven",
    )
    store.facts.remove(original)
    store.facts.extend(out.facts.values())
    store.evidence = [e for e in store.evidence if e.id != original.evidence_id]
    store.evidence.extend(out.evidence.values())
    assert not trace(
        snapshot, EvidenceStore.model_validate_json(store.model_dump_json())
    )


@pytest.mark.parametrize("missing", ["parent", "project"])
def test_missing_parent_proof_is_detected(tmp_path, missing):
    snapshot = project(tmp_path, "<child.artifactId>widget</child.artifactId>")
    store = extract(snapshot)
    assert trace(snapshot, store)
    fact = next(
        f
        for f in store.facts
        if f.fact_type == missing and (missing == "parent" or f.module == ".")
    )
    store.facts.remove(fact)
    assert not trace(snapshot, store)
    store.evidence = [e for e in store.evidence if e.id != fact.evidence_id]
    assert not trace(snapshot, store)


@pytest.mark.parametrize("kind", ["project", "parent"])
def test_wrong_project_extractor_version_rejected(tmp_path, kind):
    snapshot = project(tmp_path, "<child.artifactId>widget</child.artifactId>")
    store = extract(snapshot)
    fact = next(f for f in store.facts if f.fact_type == kind and f.module == "app")
    ref = next(e for e in store.evidence if e.id == fact.evidence_id)
    ref.version = "wrong"
    assert not trace(snapshot, store)


def test_grandparent_and_explicit_relative_path(tmp_path):
    snapshot = project(
        tmp_path,
        "<child.artifactId>${base.artifactId}</child.artifactId>"
        "<base.artifactId>top</base.artifactId>",
    )
    (tmp_path / "config").mkdir()
    (tmp_path / "config/pom.xml").write_text(
        snapshot.contents["app/pom.xml"]
        .replace("${child.artifactId}", "config")
        .replace(
            "<properties>",
            "<packaging>pom</packaging><properties>"
            "<base.artifactId>nearest</base.artifactId>",
        )
    )
    (tmp_path / "app/pom.xml").write_text(
        snapshot.contents["app/pom.xml"]
        .replace(">parent<", ">config<")
        .replace("</parent>", "<relativePath>../config/pom.xml</relativePath></parent>")
    )
    snapshot = scan(tmp_path)
    store = extract(snapshot)
    assert not store.unresolved and trace(snapshot, store)
    assert {f.relation: f.object for f in store.facts if f.module == "app"} == {
        "inherits": "config",
        "maven_project": "demo:nearest:1",
    }


@pytest.mark.parametrize(
    "key", ["project.parent.artifactId", "project.modelVersion", "pom.artifactId"]
)
def test_reserved_expressions_do_not_use_user_properties(tmp_path, monkeypatch, key):
    snapshot = project(
        tmp_path,
        f"<{key}>fake</{key}><child.artifactId>${{{key}}}</child.artifactId>",
    )
    store = extract(snapshot)
    assert [(i.file, i.reason) for i in store.unresolved] == [
        ("app/pom.xml", "invalid_pom")
    ]
    assert "fake" not in store.model_dump_json()
    result = verify(tmp_path, snapshot, monkeypatch)
    assert result.report["final"] == "blocked" and not result.files
    assert result.report["issues"] == ["extraction_gap"]


def test_project_expressions_use_the_child_coordinates(tmp_path):
    snapshot = project(
        tmp_path,
        "<child.artifactId>${project.groupId}</child.artifactId>"
        "<project.groupId>fake</project.groupId>"
        "<project.artifactId>fake</project.artifactId>"
        "<project.version>fake</project.version>",
    )
    (tmp_path / "app/pom.xml").write_text(
        snapshot.contents["app/pom.xml"].replace(
            "</project>",
            """<version>2</version><dependencies><dependency>
            <groupId>other</groupId><artifactId>${project.artifactId}</artifactId>
            <version>${project.version}</version>
            </dependency></dependencies></project>""",
        )
    )
    snapshot = scan(tmp_path)
    store = extract(snapshot)
    assert not store.unresolved and trace(snapshot, store)
    assert {f.relation: f.object for f in store.facts if f.module == "app"} == {
        "inherits": ".",
        "maven_project": "demo:demo:2",
        "declares_dependency": "other:demo:2",
    }


@pytest.mark.parametrize("parent_first", [True, False])
def test_parent_depth_is_independent_of_module_order(tmp_path, parent_first):
    names = [f"m{i:02}" for i in range(51)]
    if not parent_first:
        names.reverse()
    for depth, name in enumerate(names):
        folder = tmp_path / name
        folder.mkdir()
        prefix = "<groupId>demo</groupId><version>1</version>"
        if depth:
            parent = names[depth - 1]
            prefix = (
                f"<parent>{prefix}<artifactId>{parent}</artifactId>"
                f"<relativePath>../{parent}/pom.xml</relativePath></parent>"
            )
        (folder / "pom.xml").write_text(
            f"""<project><modelVersion>4.0.0</modelVersion>{prefix}
            <artifactId>{name}</artifactId><packaging>pom</packaging></project>"""
        )
    snapshot = scan(tmp_path)
    store = extract(snapshot)
    assert {(i.file, i.reason) for i in store.unresolved} == {
        (f"{name}/pom.xml", "unresolved_parent") for name in names[49:]
    }
    assert {f.module for f in store.facts if f.fact_type == "project"} == set(
        names[:49]
    )
    assert trace(snapshot, store)


def test_cyclic_parent_paths_do_not_provide_properties(tmp_path):
    for name, parent in [("left", "right"), ("right", "left")]:
        folder = tmp_path / name
        folder.mkdir()
        (folder / "pom.xml").write_text(
            f"""<project><modelVersion>4.0.0</modelVersion>
            <parent><groupId>demo</groupId><artifactId>{parent}</artifactId>
            <version>1</version><relativePath>../{parent}/pom.xml</relativePath></parent>
            <artifactId>${{own.artifactId}}</artifactId><packaging>pom</packaging>
            <properties><own.artifactId>{name}</own.artifactId></properties></project>"""
        )
    snapshot = scan(tmp_path)
    store = extract(snapshot)
    assert not store.facts and trace(snapshot, store)
    assert [(i.file, i.reason) for i in store.unresolved] == [
        ("left/pom.xml", "unresolved_parent"),
        ("right/pom.xml", "unresolved_parent"),
    ]
