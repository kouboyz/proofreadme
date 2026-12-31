from pathlib import Path

from proofreadme.analysis import analyze
from proofreadme.generation import generate
from proofreadme.generation.descriptions import build_request
from proofreadme.verification.checks import sections
from proofreadme.verification.claims import read_claims


def test_standard_draft_and_evidence():
    store = analyze(Path("fixtures/guidance/single/source"))
    audit, files = generate(store)
    md = files["README.md"]
    assert "```text\n./\n├── pom.xml\n└── src/" in md
    assert "Java（実装言語）" in md
    request = build_request(None, store, None, None, audit, [1])
    assert request["draft"] == md
    assert "trimsInput" not in str(request)
    assert "mvn test" in request["draft"]
    assert request["evidence"]
    for before, after, key in [
        ("├──", "└──", "tree"),
        ("src/", "fake/", "tree"),
        ("実装言語", "データベース", "badges"),
    ]:
        assert read_claims(
            sections(md.replace(before, after, 1)), store, audit, files
        ) == {key}


def test_jdbc_diagram_is_directional():
    store = analyze(Path("fixtures/phase7/batch/source"))
    audit, files = generate(store)
    md = files["README.md"]
    assert "```mermaid" in md and "JDBC INSERT" in md
    assert not read_claims(sections(md), store, audit, files)
    assert read_claims(sections(md.replace("-->", "<--")), store, audit, files) == {
        "architecture"
    }


def test_local_menu_rejects_invalid_selection():
    import pytest

    from proofreadme.generation.descriptions import review
    from proofreadme.generation.menu import Picks, menu

    store = analyze(Path("fixtures/guidance/single/source"))
    audit, _ = generate(store)
    request = build_request(None, store, None, None, audit, [1, 2, 3])
    prompt, decode = menu(request)
    assert "mvn test" in prompt and "trimsInput" not in prompt
    picks = Picks(ticket=request["request_id"], choices=[1] * 5)
    reply = decode(picks)
    assert not review(request, reply)[2]
    for changes in [{"ticket": "old"}, {"choices": [1]}, {"choices": [1, 1, 1, 1, 99]}]:
        with pytest.raises(ValueError):
            decode(picks.model_copy(update=changes))


def test_pinned_handwritten_examples_are_not_execution(tmp_path):
    import shutil

    from proofreadme.managed import Managed, sha, with_examples

    root = shutil.copytree(Path("fixtures/guidance/single/source"), tmp_path / "source")
    pom = root / "pom.xml"
    pom.write_text(
        pom.read_text().replace(
            "</project>",
            "<profiles><profile><id>other</id><activation><jdk>17</jdk></activation></profile></profiles></project>",
        )
    )
    raw = b"```bash\nmvn clean package -P production\nmvn test && other\nmvn test \nmvn clean package -P local \n```\n"
    path = root / "README.md"
    path.write_bytes(raw)
    spec = Managed(
        initialize=True, readme_sha256=sha(raw), managed_sha256=None, images={}
    )
    store = with_examples(root, spec, analyze(root))
    audit, files = generate(store)
    md = files["README.md"]
    assert "mvn clean package -P local" in md and "mvn test" in md
    assert "production" not in md and "&&" not in md
    assert not audit.guidance.commands and not audit.guidance.executions
    assert not read_claims(sections(md), store, audit, files)
    assert read_claims(
        sections(md.replace("mvn test", "mvn install")), store, audit, files
    ) == {"test"}
    path.write_bytes(raw + b"other")
    assert not with_examples(root, spec, analyze(root)).documented_commands


def test_method_clues_are_scoped_to_production_and_replayed(tmp_path):
    from proofreadme.analysis.scanner import scan
    from proofreadme.verification.binding import trace

    path = tmp_path / "src/main/java/Main.java"
    path.parent.mkdir(parents=True)
    path.write_text("""public class Main {
        public static void main(String[] args) {}
        private void readInputFile() {}
        private void writeErrorFile() {}
        private void writeSecretFile() {}
    }""")
    store = analyze(tmp_path)
    audit, files = generate(store)
    request = build_request(None, store, None, None, audit, [1])
    assert "readInputFile" in str(request) and "writeErrorFile" in str(request)
    assert "writeSecretFile" not in str(request)
    assert "メソッド名" in files["README.md"]
    assert trace(scan(tmp_path), store)
    assert not trace(scan(tmp_path), store.model_copy(update={"method_sites": []}))
    bad = files["README.md"].replace("readInputFile", "readFakeFile")
    assert read_claims(sections(bad), store, audit, files)


def test_batch_menu_replays_source_and_keeps_execution_missing(
    tmp_path, pipeline_syntax
):
    import json
    import shutil

    from proofreadme.analysis.scanner import scan
    from proofreadme.generation import render, save
    from proofreadme.generation.descriptions import SavedReply
    from proofreadme.generation.menu import menu, selection_schema
    from proofreadme.generation.selection import prepare
    from proofreadme.generation.staged import choose_features
    from proofreadme.publication_report import publication
    from proofreadme.verification import Context, run_verification
    from proofreadme.verification.ai import pin, proposal_request, reconstruct
    from proofreadme.verification.binding import trace

    src = shutil.copytree(Path("fixtures/phase7/batch/source"), tmp_path / "repo")
    pom = src / "pom.xml"
    pom.write_text(
        "<project><modelVersion>4.0.0</modelVersion><groupId>demo</groupId><artifactId>job</artifactId><version>1.0</version><packaging>jar</packaging></project>"
    )
    store = analyze(src)
    assert trace(scan(src), store)
    assert not trace(scan(src), store.model_copy(update={"batch_links": []}))
    target = {
        "repository": "local",
        "commit": "1" * 40,
        "modules": store.modules,
        "environment": "synthetic",
        "snapshot": store.snapshot,
        "profile": "default",
    }
    ctx = Context(target=target, source=target, execution=None)
    _, plan = choose_features(store, prepare(store), "staged", 0)
    _, request, _ = proposal_request(store, ctx, plan)
    prompt, decode = menu(request)
    assert {"input", "uppercase", "insert"} <= {
        e.get("relation") for e in json.loads(prompt)["evidence"]
    }
    result = selection_schema(request)(
        ticket=request["request_id"], choices=[1] * len(json.loads(prompt)["rows"])
    )
    proposal = SavedReply(**decode(result).model_dump())
    audit, replacements, rejected = reconstruct(store, ctx, plan, proposal)
    assert not rejected
    files = render(store, audit, replacements=replacements)
    md = files["README.md"]
    assert (
        "sample-data.csv" in replacements["overview"]
        and "people" in replacements["overview"]
    )
    assert "JAR" in md and "JDBC INSERT" in md
    out = tmp_path / "out"
    save(out, audit, files, store)
    verified = run_verification(src, ctx, from_dir=out, ai_digest=pin(audit))
    assert verified.report["syntax"]["mermaid"] == "passed"
    assert publication(verified)["decision"] == "PARTIAL"
    assert verified.report["sections"]["architecture"] == "missing"
    assert not verified.report["executed_tests"]


def test_same_entry_in_two_modules_retains_its_scope(tmp_path):
    for module in ("api", "batch"):
        root = tmp_path / module
        java = root / "src/main/java/demo/Main.java"
        java.parent.mkdir(parents=True)
        (root / "pom.xml").write_text(
            f"<project><modelVersion>4.0.0</modelVersion><groupId>demo</groupId>"
            f"<artifactId>{module}</artifactId><version>1</version></project>"
        )
        java.write_text("""package demo;
public class Main {
    public static void main(String[] args) {}
    private void readInputFile() {}
}""")
    store = analyze(tmp_path)
    assert not store.unresolved
    audit, files = generate(store)
    blocks = sections(files["README.md"])
    assert not read_claims(blocks, store, audit, files)
    for module in ("api", "batch"):
        assert f"`{module}` の `demo.Main`" in blocks["features"]
    blocks["features"] = blocks["features"].replace("`batch`", "`api`")
    assert read_claims(blocks, store, audit, files) == {"features"}


def test_preview_omits_unverified_ci_from_choices_and_evidence(tmp_path):
    from proofreadme.analysis.batch_store import analyze_flow
    from proofreadme.generation.selection import prepare
    from proofreadme.generation.staged import choose_features

    java = tmp_path / "src/main/java/demo/Main.java"
    java.parent.mkdir(parents=True)
    java.write_text("package demo; public class Main {}")
    (tmp_path / "ci.json").write_text(
        '{"module":".","cwd":".","argv":["mvn","package"],'
        '"run_id":"unverified-deploy-1","exit_code":0,"artifact":"target/a.jar"}'
    )
    store, flow = analyze_flow(tmp_path)
    assert any(f.relation == "recorded" for f in store.facts)
    audit, plan = choose_features(store, prepare(store), "staged", 0)
    request = build_request(tmp_path, store, flow, None, audit, plan.selected)
    assert "Java" in request["draft"]
    assert "unverified-deploy-1" not in str(request)
    assert "Maven" not in str(request)


def test_pinned_examples_without_explicit_packaging_or_test_sources(tmp_path):
    from proofreadme.managed import Managed, sha, with_examples

    (tmp_path / "pom.xml").write_text(
        "<project><modelVersion>4.0.0</modelVersion><groupId>demo</groupId>"
        "<artifactId>app</artifactId><version>1</version>"
        "<profiles><profile><id>other</id><activation><jdk>17</jdk></activation>"
        "</profile></profiles></project>"
    )
    raw = b"```sh\nmvn clean package\nmvn test\n```\n"
    (tmp_path / "README.md").write_bytes(raw)
    spec = Managed(
        initialize=True, readme_sha256=sha(raw), managed_sha256=None, images={}
    )
    store = with_examples(tmp_path, spec, analyze(tmp_path))
    audit, files = generate(store)
    blocks = sections(files["README.md"])
    for key, command in (("build", "mvn clean package"), ("test", "mvn test")):
        assert "記載例" in blocks[key] and command in blocks[key]
        assert key in audit.missing
    assert not audit.guidance.commands and not audit.guidance.executions
    assert not read_claims(blocks, store, audit, files)
