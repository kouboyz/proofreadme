"""Model ordering is separate from extracting and certifying architecture."""

import hashlib
import json

import pytest

from proofreadme.analysis import analyze
from proofreadme.generation import json_text
from proofreadme.publication_report import publication
from proofreadme.single import run
from proofreadme.verification import Context, run_verification


@pytest.fixture
def project(tmp_path, monkeypatch):
    for name in ("URL", "TIMEOUT", "MAX_CALLS", "RETRIES"):
        monkeypatch.delenv(f"PROOFREADME_OLLAMA_{name}", raising=False)
    monkeypatch.setenv("PROOFREADME_MODEL", "ollama:demo")
    repo = tmp_path / "source"
    src = repo / "src/main/java/demo"
    src.mkdir(parents=True)
    for name, body in {
        "ImportMain": """public static void main(String[] args) {
            String raw = CsvReader.read();
            Converter.convert(raw);
        }""",
        "CsvReader": 'public static String read() { return "private"; }',
        "Converter": "public static String convert(String raw) { return raw; }",
    }.items():
        (src / f"{name}.java").write_text(
            f"package demo; public class {name} {{ {body} }}"
        )
    test = repo / "src/test/java/demo"
    test.mkdir(parents=True)
    (test / "Ignore.java").write_text(
        "package demo; public class Ignore { public static void main(String[] args) {} }"
    )
    return repo


def context(project):
    target = {
        "repository": "example",
        "commit": "7" * 40,
        "profile": "default",
        "environment": "synthetic",
        "snapshot": analyze(project, "example").snapshot,
        "modules": ["."],
    }
    key = project.parent / "context.json"
    key.write_text(json.dumps({"target": target, "source": target, "execution": None}))
    return key


# IDs are local to the architecture catalog. They do not expose paths or Java symbols.
MENU = {
    "patterns": ["standard", "compact"],
    "items": [
        {"id": 1, "kind": "entry", "elements": [1]},
        {"id": 2, "kind": "call", "elements": [1, 2]},
        {"id": 3, "kind": "call", "elements": [1, 3]},
        {"id": 4, "kind": "transfer", "elements": [2, 3]},
    ],
}


def simulated(monkeypatch, edit=lambda rows: None):
    calls = []

    def ask(provider, name, url, key, system, prompt, output):
        data = json.loads(prompt)
        if output.__name__ == "Reply":
            return output(
                version="proposal-1",
                request_id=data["request_id"],
                features=data["selected"],
                descriptions=[],
            )
        calls.append(data)
        assert data == MENU
        rows = [
            {"id": i["id"], "elements": i["elements"], "pattern": "compact"}
            for i in data["items"]
        ]
        rows[1], rows[2] = rows[2], rows[1]
        edit(rows)
        return output(rows=rows)

    monkeypatch.setattr("proofreadme.connection.ask", ask)
    return calls


def offline(monkeypatch):
    monkeypatch.setattr(
        "proofreadme.connection.ask", lambda *a, **k: pytest.fail("inference on replay")
    )


@pytest.mark.parametrize("bound", [True, False])
def test_closed_architecture_prompt_and_offline_choice(
    project, tmp_path, monkeypatch, syntax, bound
):
    key = context(project) if bound else None
    fixed = tmp_path / "fixed"
    run(project, fixed, context=key)
    calls = simulated(monkeypatch)
    out = tmp_path / "proposal"
    info = run(project, out, context=key, ai=True)
    assert calls == [MENU]
    assert info["ai"]["architecture"]["accepted"] == 4
    saved = json.loads((out / "audit.json").read_bytes())
    choice = saved["proposal"]["architecture"]
    assert [r["id"] for r in choice["rows"]] == [1, 3, 2, 4]
    document = (out / "README.md").read_text()
    assert "Ignore" not in document and "private" not in document
    assert (
        document.split("## アーキテクチャ")[1]
        != (fixed / "README.md").read_text().split("## アーキテクチャ")[1]
    )
    offline(monkeypatch)
    if bound:
        result = run_verification(
            project,
            Context.model_validate_json(key.read_bytes()),
            from_dir=out,
            ai_digest=info["ai_digest"],
        )
        assert publication(result)["decision"] == "PARTIAL"
        assert result.report["sections"]["architecture"] == "missing"
        assert result.files["README.md"] == document
    else:
        again = tmp_path / "again"
        run(project, again, replay=out / "audit.json")
        assert (again / "README.md").read_bytes() == document.encode()


@pytest.mark.parametrize(
    ("edit", "reason"),
    [
        (lambda rows: rows[-1].update(id=99), "unknown_relation"),
        (lambda rows: rows[-1]["elements"].reverse(), "wrong_direction"),
        (lambda rows: rows[1].update(elements=[1, 99]), "unknown_element"),
        (lambda rows: rows.pop(), "incomplete_selection"),
        (lambda rows: rows.reverse(), "invalid_order"),
    ],
)
def test_invalid_architecture_reverts_to_fixed_and_replays(
    project, tmp_path, monkeypatch, edit, reason
):
    simulated(monkeypatch, edit)
    out = tmp_path / "proposal"
    info = run(project, out, ai=True)
    assert reason in info["ai"]["architecture"]["reasons"]
    record = json.loads((out / "audit.json").read_text())
    assert record["proposal"]["architecture"] == {"rows": [], "fallback": reason}
    offline(monkeypatch)
    fixed = tmp_path / "fixed"
    run(project, fixed)
    assert (fixed / "README.md").read_text().split("## アーキテクチャ")[1] == (
        out / "README.md"
    ).read_text().split("## アーキテクチャ")[1]
    run(project, tmp_path / "replay", replay=out / "audit.json")
    assert (tmp_path / "replay" / "README.md").read_bytes() == (
        out / "README.md"
    ).read_bytes()


@pytest.mark.parametrize("bound", [True, False])
def test_rehashed_reversal_is_rejected(project, tmp_path, monkeypatch, syntax, bound):
    key = context(project) if bound else None
    simulated(monkeypatch)
    out = tmp_path / "proposal"
    run(project, out, ai=True, context=key)
    audit = out / "audit.json"
    record = json.loads(audit.read_bytes())
    for choice in (
        record["proposal"]["architecture"],
        (record if bound else record["selection"])["architecture_choice"],
    ):
        choice["rows"][-1]["elements"].reverse()
    audit.write_text(json_text(record))
    offline(monkeypatch)
    if bound:
        digest = hashlib.sha256(audit.read_bytes()).hexdigest()
        result = run_verification(
            project,
            Context.model_validate_json(key.read_bytes()),
            from_dir=out,
            ai_digest=digest,
        )
        assert publication(result)["decision"] == "REJECT"
    else:
        with pytest.raises(ValueError):
            run(project, tmp_path / "again", replay=audit)


def test_architecture_shares_ollama_call_budget(project, tmp_path, monkeypatch):
    monkeypatch.setenv("PROOFREADME_OLLAMA_MAX_CALLS", "1")
    calls = simulated(monkeypatch)
    result = run(project, tmp_path / "proposal", ai=True)
    assert not calls
    assert result["ai"]["architecture"]["reasons"] == ["budget_exhausted"]
    assert result["ai"]["architecture"]["calls"] == 0


def test_bound_bad_direction_saves_only_a_diagnostic(
    project, tmp_path, monkeypatch, syntax
):
    simulated(monkeypatch, lambda rows: rows[-1]["elements"].reverse())
    key = context(project)
    folder = tmp_path / "proposal"
    result = run(project, folder, ai=True, context=key)
    assert result["ai"]["architecture"]["status"] == "fallback"
    saved = json.loads((folder / "audit.json").read_bytes())
    assert saved["architecture_choice"] == {"rows": [], "fallback": "wrong_direction"}
    offline(monkeypatch)
    checked = run_verification(
        project,
        Context.model_validate_json(key.read_bytes()),
        from_dir=folder,
        ai_digest=result["ai_digest"],
    )
    assert publication(checked)["decision"] == "PARTIAL"
    assert checked.report["sections"]["architecture"] == "missing"
    fixed = tmp_path / "fixed"
    run(project, fixed, context=key)
    assert (fixed / "README.md").read_bytes() == (folder / "README.md").read_bytes()


def test_architecture_failure_does_not_replace_description_status(
    project, tmp_path, monkeypatch
):
    from proofreadme.connection import ConnectionFailure

    def timeout(rows):
        raise ConnectionFailure("timeout")

    simulated(monkeypatch, timeout)
    result = run(project, tmp_path / "proposal", ai=True)
    assert result["ai"]["architecture"]["reasons"] == ["timeout"]
    assert result["ai"]["architecture"]["retryable"]
    assert result["ai"]["descriptions"]["reasons"] == ["empty_proposal"]
    assert not result["ai"]["descriptions"]["retryable"]


def test_entries_must_keep_their_own_relations_grouped(project):
    from proofreadme.generation.architecture_choice import Choice, order

    second = project / "src/main/java/demo/Start.java"
    second.write_text(
        "package demo; public class Start { public static void main(String[] args) {} }"
    )
    entries = analyze(project).entries
    assert [entry.owner for entry in entries] == ["demo.ImportMain", "demo.Start"]
    assert order(entries) == [
        (0, "entry", 0, "standard"),
        (0, "call", 0, "standard"),
        (0, "call", 1, "standard"),
        (0, "transfer", 0, "standard"),
        (1, "entry", 0, "standard"),
    ]
    rows = [{"id": 5, "elements": [5], "pattern": "standard"}]
    rows += [
        {"id": i["id"], "elements": i["elements"], "pattern": "compact"}
        for i in MENU["items"]
    ]
    assert order(entries, Choice(rows=rows))[0] == (1, "entry", 0, "standard")
    rows[1], rows[0] = rows[0], rows[1]
    with pytest.raises(ValueError):
        order(entries, Choice(rows=rows))


def test_custom_ai_slots_do_not_expose_unattested_ci(project, tmp_path, monkeypatch):
    from reactor import SOURCE

    offline(monkeypatch)
    layout = tmp_path / "template.md"
    layout.write_text("## テスト\n\n## ビルド\n\n## アーキテクチャ\n")
    result = run(SOURCE, tmp_path / "preview", template=layout, ai=True)
    assert result["missing"] == [1, 3]
    text = (tmp_path / "preview/README.md").read_text()
    assert "mvn -B verify" not in text and "3件" not in text
    assert "mvn package" in text and "mvn -pl api -am test" in text
    assert "mermaid" in text
    run(
        SOURCE,
        tmp_path / "again",
        replay=tmp_path / "preview/audit.json",
        template=layout,
    )
    assert (tmp_path / "again/README.md").read_text() == text


def test_unsolicited_model_text_is_not_persisted(project, tmp_path, monkeypatch):
    simulated(monkeypatch, lambda rows: rows[-1].update(text="untrusted-model-content"))
    out = tmp_path / "proposal"
    result = run(project, out, ai=True)
    assert result["ai"]["architecture"]["reasons"] == ["invalid_format"]
    for path in ("audit.json", "README.md"):
        assert "untrusted-model-content" not in (out / path).read_text()
