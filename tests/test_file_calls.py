from pathlib import Path

import pytest

from proofreadme.analysis import extract
from proofreadme.analysis.scanner import scan
from proofreadme.generation import generate
from proofreadme.generation.descriptions import build_request
from proofreadme.verification.binding import trace
from proofreadme.verification.checks import sections
from proofreadme.verification.claims import read_claims


def source(root: Path, statement: str, usage="main"):
    src = root / f"src/{usage}/java/Export.java"
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_text(
        """public class Export extends UnknownBase {
    public static void main(String... args) {}
    public void export() {
        """
        + statement
        + """
    }
}"""
    )
    return scan(root)


def test_invocation_is_not_a_verified_entry_or_runtime_effect(tmp_path):
    snapshot = source(
        tmp_path, 'writer.writeFile("hidden.csv"); writer.writeFile("next.csv");'
    )
    store = extract(snapshot)
    assert not store.entries
    audit, files = generate(store)
    md = files["README.md"]
    assert "ファイル出力" in md and "`writeFile`" in md
    assert "[`writeFile`](./src/main/java/Export.java#L4)" in md
    assert read_claims(sections(md.replace("#L4", "#L5")), store, audit, files) == {
        "features"
    }
    assert not read_claims(sections(md), store, audit, files)
    assert "hidden.csv" not in md and "main`" not in md
    request = build_request(None, store, None, None, audit, [1])
    assert "hidden.csv" not in str(request)
    assert "writeFile" in str(request["evidence"])
    assert trace(snapshot, store)
    assert not trace(snapshot, store.model_copy(update={"io_calls": {}}))
    assert read_claims(
        sections(md.replace("writeFile", "readFile")), store, audit, files
    ) == {"overview", "features"}
    assert not trace(source(tmp_path, "writer.readFile();"), store)


@pytest.mark.parametrize(
    "statement",
    [
        'String x="writer.writeFile()"; // writeFile()',
        "Runnable x = () -> writer.writeFile();",
        "class Inner { void go() { writer.writeFile(); } }",
        "Object obj=new Object(){void go(){readFile();}};",
        "writer.writeSecretFile();",
        "writer::writeFile;",
    ],
)
def test_skip_non_invocations_or_different_owners(tmp_path, statement):
    store = extract(source(tmp_path, statement))
    assert not store.io_calls


def test_never_use_test_call_sites(tmp_path):
    assert not extract(source(tmp_path, "writer.writeFile();", "test")).io_calls


def test_link_the_call_even_when_the_method_declaration_is_known(tmp_path):
    src = tmp_path / "src/main/java/Export.java"
    src.parent.mkdir(parents=True)
    src.write_text("""public class Export {
    public static void run() { writeOutputFile(); }
    public static void main(String[] args) {}
    public static void writeOutputFile() {}
}""")
    store = extract(scan(tmp_path))
    assert store.method_sites
    audit, files = generate(store)
    md = files["README.md"]
    assert "[`writeOutputFile`](./src/main/java/Export.java#L2)" in md
    assert not read_claims(sections(md), store, audit, files)


def test_call_links_cannot_be_reused_across_modules(tmp_path):
    for module, name in ((".", "readFile"), ("batch", "writeFile")):
        root = tmp_path / module
        java = root / "src/main/java/demo/Main.java"
        java.parent.mkdir(parents=True)
        (root / "pom.xml").write_text(
            f"<project><modelVersion>4.0.0</modelVersion><groupId>demo</groupId>"
            f"<artifactId>{root.name}</artifactId><version>1</version></project>"
        )
        java.write_text(
            f"package demo; public class Main {{ void run() {{ {name}(); }} }}"
        )
    store = extract(scan(tmp_path))
    assert not store.unresolved
    audit, files = generate(store)
    blocks = sections(files["README.md"])
    assert not read_claims(blocks, store, audit, files)
    first = "[`readFile`](./src/main/java/demo/Main.java#L1)"
    second = "[`writeFile`](./batch/src/main/java/demo/Main.java#L1)"
    assert first in blocks["features"] and second in blocks["features"]
    blocks["features"] = blocks["features"].replace(second, first)
    assert read_claims(blocks, store, audit, files) == {"features"}
