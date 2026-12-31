"""Independent source positions and counterexamples for a straight-line Java main."""

import json
import shutil
from pathlib import Path

import pytest

from proofreadme.analysis import analyze
from proofreadme.analysis.batch_store import analyze_flow, verify_flow
from proofreadme.analysis.evidence import EvidenceStore, digest, evidence_id
from proofreadme.analysis.scanner import scan
from proofreadme.generation import generate, save
from proofreadme.generation.flow import passages, verify_slots
from proofreadme.single import run
from proofreadme.verification import Context, run_verification
from proofreadme.verification.binding import trace
from proofreadme.verification.checks import sections
from proofreadme.verification.claims import read_claims

FIXTURE = Path("fixtures/phase7/java-main")
SOURCE = FIXTURE / "source"
FILE = "src/main/java/demo/Export.java"
TEMPLATE = FIXTURE / "template.md"


def changed(tmp_path, before, after):
    source = shutil.copytree(SOURCE, tmp_path / "source")
    path = source / FILE
    assert before in path.read_text()
    path.write_text(path.read_text().replace(before, after))
    return source


def test_java_entry_and_dataflow(tmp_path, pipeline_syntax):
    store = analyze(SOURCE)
    assert not store.unresolved
    audit, files = generate(store)
    (citation,) = audit.sections.features
    evidence = next(e for e in store.evidence if e.id == citation.evidence_id)
    assert (evidence.file, evidence.symbol, evidence.line) == (FILE, "Export", 6)
    assert evidence.main_flow.model_dump() == {
        "version": "java-main-1",
        "entry_line": 7,
        "input": {"call_line": 9, "path_line": 8, "path": "data/names.txt"},
        "transform": {
            "call_line": 10,
            "method": "normalize",
            "declaration_line": 14,
            "operation_line": 15,
            "operation": "toUpperCase",
        },
        "output": {"call_line": 11, "path_line": 11, "path": "upper.txt"},
    }
    assert not any(e.main_flow for e in store.evidence if e.file != FILE)
    assert "unused.txt" not in store.model_dump_json()
    assert "test-only.txt" not in store.model_dump_json()
    assert generate(EvidenceStore.model_validate_json(store.model_dump_json())) == (
        audit,
        files,
    )
    assert trace(scan(SOURCE), store)
    body = files["README.md"]
    feature = sections(body)["features"]
    assert all(
        s in feature
        for s in [
            "demo.Export",
            "`main`",
            "data/names.txt",
            "`normalize`",
            "大文字",
            "upper.txt",
        ]
    )
    assert not read_claims(sections(body), store, audit, files)
    for original, replacement in [
        ("upper.txt", "unused.txt"),
        ("大文字", "小文字"),
        ("main", "unused"),
    ]:
        assert read_claims(
            sections(body.replace(original, replacement)), store, audit, files
        ) == (
            {"features", "architecture", "tree"} if original == "main" else {"features"}
        )
    target = {
        "repository": "local",
        "commit": "1" * 40,
        "snapshot": store.snapshot,
        "modules": ["."],
        "profile": "default",
        "environment": "example",
    }
    ctx = Context(target=target, source=target, execution=None)
    save(tmp_path / "saved", ctx.bind(audit), files, store)
    report = run_verification(SOURCE, ctx, from_dir=tmp_path / "saved").report
    assert report["final"] == "incomplete"
    assert report["sections"]["features"] == "verified"
    (tmp_path / "saved/README.md").write_text(body.replace("upper.txt", "unused.txt"))
    assert (
        run_verification(SOURCE, ctx, from_dir=tmp_path / "saved").report["final"]
        == "blocked"
    )


def test_java_template_and_citations(tmp_path):
    store, data = analyze_flow(SOURCE)
    result = run(SOURCE, tmp_path / "custom", template=TEMPLATE)
    assert not result["missing"]
    slots = [s for s in result["slots"] if s["status"] == "filled"]
    assert [s["target"] for s in slots] == ["entry", "input", "transform", "output"]
    assert len({tuple(s["evidence"]) for s in slots}) == 4
    verify_slots(store, data, slots)
    slots[-1]["evidence"] = slots[1]["evidence"]
    with pytest.raises(ValueError):
        verify_slots(store, data, slots)
    first = tmp_path / "first"
    second = tmp_path / "second"
    for out in (first, second):
        run(SOURCE, out)
    for name in ("README.md", "audit.json", "evidence.json"):
        assert (first / name).read_bytes() == (second / name).read_bytes()


@pytest.mark.parametrize(
    ("literal", "role", "pos", "row"),
    [
        ('"data/names.txt"', "input", 8, 5),
        ('"upper.txt"', "output", 11, 9),
    ],
)
@pytest.mark.parametrize(
    "unknown",
    ['System.getenv("PRIVATE_SETTING")', '"../private.txt"', '"password.txt"'],
)
def test_unknown_path_only(tmp_path, literal, role, pos, row, unknown):
    repo = changed(tmp_path, literal, unknown)
    store, data = analyze_flow(repo)
    assert [(i.file, i.line, i.reason) for i in store.unresolved] == [
        (FILE, pos, "unresolved_main_" + role)
    ]
    assert set(passages(store, data)) == {"input", "transform", "output", "entry"} - {
        role
    }
    out = tmp_path / "out"
    result = run(repo, out, template=TEMPLATE)
    assert result["missing"] == [row]
    assert result["unresolved"] == 1
    assert (out / "README.md").read_text().count("未確認") == 1
    _, files = generate(store)
    assert "未確認" in sections(files["README.md"])["features"]
    assert "大文字" in files["README.md"]
    for name in ("README.md", "audit.json", "evidence.json", "batch.json"):
        assert unknown.strip('"') not in (out / name).read_text()
        assert "PRIVATE_SETTING" not in (out / name).read_text()


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("public static void main", "public void main"),
        ("String[] args", "String args"),
        ("static String normalize", "String normalize"),
        ("return names.toUpperCase();", 'return "fixed";'),
        ("return names.toUpperCase();", 'return "other".toUpperCase();'),
        ("return names.toUpperCase();", "return names;"),
        ("normalize(names)", 'normalize("other")'),
        ("normalize(names)", "Other.normalize(names)"),
        ("normalize(names)", "names"),
        (", result);", ", names);"),
        (", result);", ', "ignored");'),
        ("Files.writeString", "if (false) Files.writeString"),
        ("String result =", 'names = "other"; String result ='),
        ("String result =", "String result = normalize(names); result ="),
        ("import java.nio.file.Files;", "import other.Files;"),
        ("import java.nio.file.Path;", "import other.Path;"),
        ("package demo;", "package demo; import other.String;"),
        ("public class Export {", "public class Export { static Fake Files;"),
        ("public class Export {", "public class Export { static class Path {}"),
        (
            "public class Export {",
            "public class Export { static String normalize(Object x){return null;}",
        ),
    ],
)
def test_no_flow_from_names_or_disconnected_expressions(tmp_path, before, after):
    repo = changed(tmp_path, before, after)
    store, data = analyze_flow(repo)
    assert not passages(store, data)
    features = sections(generate(store)[1]["README.md"])["features"]
    assert "demo.Export" in features
    assert all(
        v not in features
        for v in ("大文字", "upper.txt", "data/names.txt", "normalize", "main")
    )


def test_nested_expression_and_path_alias(tmp_path):
    src = (SOURCE / FILE).read_text()
    statements = src[src.index("Path input =") : src.index("    }")]
    repo = changed(
        tmp_path,
        statements,
        """
        var output = Path.of("new.txt");
        Files.writeString(output, Export.normalize(Files.readString(Path.of("old.txt"))));
""",
    )
    flow = passages(*analyze_flow(repo))
    assert "old.txt" in flow["input"].text
    assert "new.txt" in flow["output"].text
    assert "大文字" in flow["transform"].text


def test_ambiguous_entry_never_merges_two_sources(tmp_path):
    repo = shutil.copytree(SOURCE, tmp_path / "source")
    (repo / "src/test/java/demo/Example.java").rename(
        repo / "src/main/java/demo/Example.java"
    )
    store, data = analyze_flow(repo)
    assert not passages(store, data)
    text = sections(generate(store)[1]["README.md"])["features"]
    first, second = text.split("- ")[1:]
    assert "Example" in first and "小文字" in first and "upper.txt" not in first
    assert "Export" in second and "大文字" in second and "test-only.txt" not in second


def rehash(store, ref):
    fact = next(f for f in store.facts if f.evidence_id == ref.id)
    ref.id = fact.evidence_id = evidence_id(
        store.repository,
        store.snapshot,
        ref.file,
        ref.line,
        ref.symbol,
        ref.extractor,
        ref.version,
        ref.technology,
        ref.main_flow,
    )
    for entry in store.entries:
        if entry.fact_id == fact.id:
            entry.evidence_id = ref.id
            entry.id = "a_" + digest(entry.model_dump(exclude={"id"}))
    store.references()


def test_source_recheck_rejects_rehashed_flow():
    store, data = analyze_flow(SOURCE)
    ref = next(e for e in store.evidence if e.main_flow)
    ref.main_flow.output.path = "unused.txt"
    with pytest.raises(ValueError):
        store.references()
    rehash(store, ref)
    assert not trace(scan(SOURCE), store)
    with pytest.raises(ValueError):
        verify_flow(SOURCE, store, data)


def test_ai_cannot_add_unverified_main_behavior(tmp_path, monkeypatch):
    monkeypatch.setenv("PROOFREADME_MODEL", "ollama:demo")
    monkeypatch.delenv("PROOFREADME_OLLAMA_URL", raising=False)

    def ask(provider, model, url, key, system, prompt, output):
        request = json.loads(prompt)
        assert "unused.txt" not in prompt and "test-only.txt" not in prompt
        rows = [
            {"field": slot["id"], "text": item["text"], "evidence": item["evidence"]}
            for slot in request["fields"]
            for item in slot["options"]
        ]
        assert len(rows) == 4
        rows[-1]["text"] += "毎晩実行し unused.txt にも書き込みます。"
        rows[-2]["evidence"] = rows[-1]["evidence"]
        return output.model_validate(
            {
                "version": "proposal-1",
                "request_id": request["request_id"],
                "features": request["selected"],
                "descriptions": rows,
            }
        )

    monkeypatch.setattr("proofreadme.connection.ask", ask)
    out = tmp_path / "ai"
    result = run(SOURCE, out, ai=True, template=TEMPLATE)
    rejected = [
        {"index": 2, "reason": "wrong_evidence"},
        {"index": 3, "reason": "unsupported_text"},
    ]
    assert result["rejected"] == rejected
    assert json.loads((out / "audit.json").read_text())["rejected"] == rejected
    for name in ("audit.json", "README.md"):
        text = (out / name).read_text()
        assert (
            "毎晩" not in text
            and "unused.txt" not in text
            and "upper.txt" in (out / "README.md").read_text()
        )


def test_method_name_with_no_body_is_not_a_transform(tmp_path):
    repo = changed(
        tmp_path,
        "private static String normalize(String names) {\n        return names.toUpperCase();\n    }",
        "private static native String normalize(String names);",
    )
    store, flow = analyze_flow(repo)
    assert not passages(store, flow)
    assert not any(ref.main_flow for ref in store.evidence)
    assert run(repo, tmp_path / "out", template=TEMPLATE)["missing"] == [3, 5, 7, 9]


def test_opaque_setting_for_path_preserves_other_slots(tmp_path):
    repo = changed(
        tmp_path, 'Path.of("upper.txt")', 'settings.get("UNRESOLVED_SETTING")'
    )
    store, flow = analyze_flow(repo)
    assert set(passages(store, flow)) == {"entry", "input", "transform"}
    assert "UNRESOLVED_SETTING" not in store.model_dump_json()
    assert [(i.reason, i.line) for i in store.unresolved] == [
        ("unresolved_main_output", 11)
    ]


def test_body_level_assignment_blocks_dataflow(tmp_path):
    repo = changed(tmp_path, 'Path.of("upper.txt")', 'Path.of(result = "other.txt")')
    assert not passages(*analyze_flow(repo))


def test_spring_and_main_are_not_joined(tmp_path):
    repo = shutil.copytree(SOURCE, tmp_path / "source")
    shutil.copytree("fixtures/phase7/batch/source", repo / "other")
    store, flow = analyze_flow(repo)
    assert any(ref.main_flow for ref in store.evidence)
    assert any(f.kind == "start" for f in flow.facts)
    assert not passages(store, flow)


@pytest.mark.parametrize(
    ("before", "after", "expected"),
    [
        ("import java.nio.file.Files;", "import java.nio.file.*;", "upper.txt"),
        ("import java.nio.file.Path;", "import java.nio.file.Paths;", "upper.txt"),
        ("return names.toUpperCase();", "return names.trim();", "String.trim"),
        ("return names.toUpperCase();", "return names.strip();", "String.strip"),
        (
            'Path.of("upper.txt")',
            'Path.of("a/b/c/d/e/file-name-with-a-moderately-long-path.txt")',
            "a/b/c/d/e/",
        ),
    ],
)
def test_alternate_paths_and_string_operations(tmp_path, before, after, expected):
    repo = changed(tmp_path, before, after)
    if "Paths;" in after:
        path = repo / FILE
        path.write_text(
            path.read_text()
            .replace("Path.of(", "Paths.get(")
            .replace("Path input", "var input")
        )
    store, data = analyze_flow(repo)
    assert not store.unresolved
    assert len(passages(store, data)) == 4
    audit, files = generate(store)
    text = files["README.md"]
    assert expected in text
    assert not read_claims(sections(text), store, audit, files)


@pytest.mark.parametrize(
    "separator",
    [r"\u000a", r"\uuuu000D", "\r"],
    ids=["escaped-lf", "escaped-cr", "bare-cr"],
)
def test_comment_cannot_hide_reassignment(tmp_path, separator):
    repo = changed(
        tmp_path,
        "String result = normalize(names);",
        "String result = normalize(names);\n        // comment"
        + separator
        + " result = names;",
    )
    store, data = analyze_flow(repo)
    assert not any(e.main_flow for e in store.evidence)
    assert not passages(store, data)
    assert "大文字" not in generate(store)[1]["README.md"]
    assert [(i.file, i.reason, i.line) for i in store.unresolved] == [
        (FILE, "unresolved_main_source", None)
    ]

    # Reattaching the old flow with new, internally consistent IDs must fail
    # source verification even when a parser would still see the same calls.
    ref = next(e for e in store.evidence if e.file == FILE)
    ref.main_flow = next(e.main_flow for e in analyze(SOURCE).evidence if e.main_flow)
    ref.main_flow.output.call_line += 1
    ref.main_flow.output.path_line += 1
    ref.main_flow.transform.declaration_line += 1
    ref.main_flow.transform.operation_line += 1
    rehash(store, ref)
    assert not trace(scan(repo), store)
    with pytest.raises(ValueError):
        verify_flow(repo, store, data)


def test_bare_cr_has_no_flow_but_crlf_retains_physical_lines(tmp_path):
    repo = shutil.copytree(SOURCE, tmp_path / "source")
    path = repo / FILE
    source = path.read_bytes()
    path.write_bytes(source.replace(b"\n", b"\r\n"))
    store = analyze(repo)
    (flow,) = [e.main_flow for e in store.evidence if e.main_flow]
    assert (
        flow.entry_line,
        flow.input.call_line,
        flow.transform.operation_line,
        flow.output.call_line,
    ) == (7, 9, 15, 11)
    assert trace(scan(repo), store)
    path.write_bytes(source.replace(b"\n", b"\r"))
    other = analyze(repo)
    assert not any(e.main_flow for e in other.evidence)
    assert [(i.file, i.reason, i.line) for i in other.unresolved] == [
        (FILE, "unresolved_main_source", None)
    ]


@pytest.mark.parametrize("ignored", ["\u200c", "\u200d", "\u00ad", "\ufeff"])
def test_ignorable_character_cannot_hide_files_field(tmp_path, ignored):
    repo = changed(
        tmp_path,
        "public class Export {",
        "public class Export {\n"
        f"    static Fake F{ignored}iles = new Fake();\n"
        "    static class Fake {\n"
        '        String readString(Path p) { return "fake"; }\n'
        "        void writeString(Path p, String s) {}\n"
        "    }",
    )
    store, data = analyze_flow(repo)
    assert not passages(store, data)
    assert not any(e.main_flow for e in store.evidence)
    assert "upper.txt" not in generate(store)[1]["README.md"]


def test_ignorable_character_in_wildcard_competitor(tmp_path):
    repo = changed(tmp_path, "import java.nio.file.Files;", "import java.nio.file.*;")
    peer = (
        "package demo; class F\u200ciles { "
        'static String readString(java.nio.file.Path p) { return "fake"; } '
        "static void writeString(java.nio.file.Path p, String s) {} }"
    )
    (repo / "src/test/java/demo/Peer.java").write_text(peer)
    assert len(passages(*analyze_flow(repo))) == 4
    (repo / "src/main/java/demo/Peer.java").write_text(peer)
    assert not passages(*analyze_flow(repo))
