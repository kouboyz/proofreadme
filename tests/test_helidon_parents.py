"""Handwritten Helidon-shaped POMs. No external XML or network required."""

import hashlib
import json
import socket

import pytest
from maven_sources import verify

from proofreadme import parent_poms
from proofreadme.analysis import analyze, extract
from proofreadme.analysis.scanner import scan
from proofreadme.verification.binding import trace

CHAIN = (
    "io.helidon.applications:helidon-mp:3.0.1",
    "io.helidon.applications:helidon-applications-project:3.0.1",
    "io.helidon:helidon-dependencies:3.0.1",
    "io.helidon:helidon-bom:3.0.1",
    "io.helidon:helidon-parent:3.0.1",
)
HEADER = "<project><modelVersion>4.0.0</modelVersion>"
MANAGEMENT = """<dependencyManagement><dependencies>
<dependency><groupId>demo</groupId><artifactId>catalog</artifactId>
<version>1</version><type>pom</type><scope>import</scope></dependency>
<dependency><groupId>demo</groupId><artifactId>item</artifactId>
<version>${missing.version}</version></dependency>
</dependencies></dependencyManagement>"""


def coords(gav):
    group, artifact, version = gav.split(":")
    return (
        f"<groupId>{group}</groupId><artifactId>{artifact}</artifactId>"
        f"<version>{version}</version>"
    )


@pytest.fixture
def chain(tmp_path, monkeypatch):
    monkeypatch.setattr(socket, "socket", lambda *_: pytest.fail("network"))
    repo, cache = tmp_path / "source", tmp_path / "cache"
    repo.mkdir()
    cache.mkdir()
    (repo / "pom.xml").write_text(
        HEADER + f"<parent>{coords(CHAIN[0])}<relativePath/></parent>"
        "<artifactId>demo</artifactId></project>"
    )
    manifest = tmp_path / "approved.json"
    monkeypatch.setattr(parent_poms, "MANIFEST", manifest)
    pins = {}

    def pin(gav, parent=None, path=None, extra=""):
        relative = "" if path is None else f"<relativePath>{path}</relativePath>"
        header = f"<parent>{coords(parent)}{relative}</parent>" if parent else ""
        data = (
            HEADER
            + header
            + coords(gav)
            + "<packaging>pom</packaging>"
            + extra
            + "</project>"
        ).encode()
        pins[gav] = hashlib.sha256(data).hexdigest()
        (cache / f"{pins[gav]}.pom").write_bytes(data)
        manifest.write_text(json.dumps(pins))

    pin(CHAIN[0], CHAIN[1])
    pin(CHAIN[1], CHAIN[2], "../dependencies/pom.xml")
    pin(CHAIN[2], CHAIN[3], "../bom/pom.xml")
    pin(CHAIN[3], CHAIN[4], "../parent/pom.xml")
    pin(
        CHAIN[4],
        extra="<properties><maven.compiler.release>17</maven.compiler.release></properties>",
    )
    return repo, cache, pins, pin


def test_full_chain_is_traceable_and_management_gaps_stay_visible(chain):
    repo, cache, pins, pin = chain
    pin(CHAIN[2], CHAIN[3], "../bom/pom.xml", MANAGEMENT)
    snapshot = scan(repo, parent_cache=cache)
    store = extract(snapshot)
    assert trace(snapshot, store)
    assert [issue.reason for issue in store.unresolved] == [
        "unresolved_bom_import",
        "unresolved_management",
    ]
    (link,) = store.external_parents
    assert link.file == "pom.xml"
    assert [(p.gav, p.sha256) for p in link.chain] == list(pins.items())
    assert [
        (f.relation, f.object) for f in store.facts if f.fact_type == "java_version"
    ] == [("java_release", "17")]
    assert {e.file for e in store.evidence} == {"pom.xml", "maven:" + CHAIN[4]}
    assert store == analyze(repo, parent_cache=cache)


@pytest.mark.parametrize("damage", ["missing", "tampered"])
def test_intermediate_cache_loss_invalidates_the_snapshot(chain, syntax, damage):
    repo, cache, pins, _ = chain
    store = analyze(repo, parent_cache=cache)
    assert verify(repo, store, parent_cache=cache).report["final"] == "incomplete"
    middle = cache / f"{pins[CHAIN[2]]}.pom"
    if damage == "missing":
        middle.unlink()
    else:
        middle.write_bytes(middle.read_bytes() + b" ")
    current = analyze(repo, parent_cache=cache)
    assert not current.facts and not current.external_parents
    assert [i.reason for i in current.unresolved] == ["unresolved_parent"]
    assert verify(repo, store, parent_cache=cache).report["issues"] == [
        "snapshot_mismatch"
    ]


@pytest.mark.parametrize(
    ("child", "parent", "path"),
    [
        (0, 1, ""),
        (1, 2, "../bom/pom.xml"),
        (1, 2, "../dependencies/./pom.xml"),
        (1, 3, "../dependencies/pom.xml"),
        (2, 3, None),
        (2, 3, ""),
        (2, None, None),
        (3, 2, "../parent/pom.xml"),
    ],
)
def test_even_pinned_bytes_must_declare_the_expected_edge(chain, child, parent, path):
    repo, cache, _, pin = chain
    pin(CHAIN[child], CHAIN[parent] if parent is not None else None, path)
    store = analyze(repo, parent_cache=cache)
    assert not store.facts and not store.external_parents
    assert [(i.file, i.reason) for i in store.unresolved] == [
        ("pom.xml", "unresolved_parent")
    ]


def test_maven_central_pins_for_helidon_mp_301():
    expected = [
        "63ce699ea36f1747794852ce8e76df81adc9712c93ae83730a94a031d5ac5e77",
        "5b8800ce0843c7a3d70f6b1be24862a858024cff935f6fa41440ae1766c6be75",
        "0ba095947ef4b0b7e8432994017319b57676c2bf2ea83d19dcabc4a3056b07e0",
        "e5081a395ff0f9e655ace9e59b93527b580b77c2c7c1418e53c34ba702ca4357",
        "8fb4fd0c9b93a3ab5c876aed1c7f2f9aa06f51ed908e749980045790285aceea",
    ]
    approved = parent_poms.pins()
    assert [approved[gav].sha256 for gav in CHAIN] == expected
    assert approved[CHAIN[0]].url == (
        "https://repo.maven.apache.org/maven2/io/helidon/applications/"
        "helidon-mp/3.0.1/helidon-mp-3.0.1.pom"
    )


@pytest.mark.parametrize("with_parent", [False, True])
@pytest.mark.parametrize("arg", ["String[]", "String..."])
def test_entry_and_maven_fallback_matrix(chain, tmp_path, with_parent, arg):
    """Same application in all four cases, with a synthetic pinned parent chain."""
    from proofreadme.single import run

    repo, cache, _, pin = chain
    pin(
        CHAIN[4],
        extra="<profiles><profile><id>optional</id>"
        "<activation><jdk>21</jdk></activation></profile></profiles>",
    )
    parent = (
        f"<parent>{coords(CHAIN[0])}<relativePath/></parent>" if with_parent else ""
    )
    (repo / "pom.xml").write_text(
        f"""{HEADER}
{parent}
{coords("demo:app:1.0")}
<packaging>jar</packaging>
<properties><maven.compiler.target>17</maven.compiler.target></properties>
</project>"""
    )
    main = repo / "src/main/java/demo/Main.java"
    test = repo / "src/test/java/demo/MainTest.java"
    main.parent.mkdir(parents=True)
    test.parent.mkdir(parents=True)
    main.write_text(
        f"""package demo;
public class Main {{
    public static void main({arg} args) {{ print("sample"); }}
    public static void print(String value) {{ System.out.println(value); }}
}}
"""
    )
    test.write_text(
        """package demo;
import org.junit.jupiter.api.Test;
public class MainTest {
    @Test public void example() {}
}
"""
    )
    out = tmp_path / "out"
    run(repo, out, parent_cache=cache)
    text = (out / "README.md").read_text()
    evidence = json.loads((out / "evidence.json").read_bytes())
    audit = json.loads((out / "audit.json").read_bytes())
    guidance = audit["guidance"]
    assert "Main.java#L3" in text and "demo.Main.print" in text
    assert {"build", "test"} <= set(audit["missing"]) and not guidance["executions"]
    if with_parent:
        assert evidence["lifecycles"][0]["reason"] == "unresolved_profile"
        assert guidance["commands"] == [] and "mvn " not in text
        assert "MainTest.java" not in text and "`example`" not in text
        for clue in (
            "プロファイル",
            "`jar`",
            "`17`",
            "pom.xml#L4",
            "pom.xml#L5",
            "./src/test/java/",
        ):
            assert clue in text
    else:
        assert not evidence["unresolved"]
        assert [row["argv"] for row in guidance["commands"]] == [
            ["mvn", "package"],
            ["mvn", "test"],
        ]
