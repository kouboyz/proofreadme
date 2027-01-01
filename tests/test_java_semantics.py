"""Canonical Java wording can itself be wrong, even with a matching AI reply."""

import importlib
import shutil

import pytest
from reactor import SOURCE, context
from test_verified_ai import propose

from proofreadme.generation import descriptions, draft, roles
from proofreadme.publication_report import publication
from proofreadme.single import run
from proofreadme.verification import claims, run_verification

pytestmark = pytest.mark.usefixtures("pipeline_syntax")


def wrong_export(monkeypatch):
    # Simulate a change in the shared function, including existing import aliases.
    real = draft.io_feature

    def invented(fact, store):
        if fact.object == "demo.web.Export":
            return (
                "[`api`](./api/src/main/java/demo/web/Export.java#L4) "
                "で商品情報を取得し、差分ファイルに書き込みます。"
            )
        return real(fact, store)

    renderer = importlib.import_module("proofreadme.generation.render")
    for module in (renderer, draft, descriptions, claims):
        if getattr(module, "io_feature", None) is real:
            monkeypatch.setattr(module, "io_feature", invented)


def wrong_getter(monkeypatch):
    real = roles.meaning

    def meaning(name):
        if name == "isInputFile":
            return "get", "入力ファイル"
        return real(name)

    monkeypatch.setattr(roles, "meaning", meaning)


@pytest.mark.parametrize("ai", [False, True])
@pytest.mark.parametrize(
    "methods,fault,marker",
    [
        (
            """public static void main(String[] args) {}
            private void unused() { if (false) { writer.writeFile(null); } }""",
            wrong_export,
            "商品情報を取得し、差分ファイルに書き込みます。",
        ),
        (
            "public boolean isInputFile() { return true; }",
            wrong_getter,
            "入力ファイルの取得",
        ),
    ],
    ids=["unused", "predicate"],
)
def test_independently_reject_generator_fault(
    tmp_path, monkeypatch, ai, methods, fault, marker
):
    src = shutil.copytree(SOURCE, tmp_path / "source")
    java = src / "api/src/main/java/demo/web/Export.java"
    java.write_text("package demo.web;\npublic class Export {\n" + methods + "\n}")
    ctx = context(src)
    clean = run_verification(src, ctx)
    assert publication(clean)["decision"] == "COMPLETE"
    assert marker not in clean.files["README.md"]
    fault(monkeypatch)
    if ai:
        monkeypatch.setenv("PROOFREADME_MODEL", "ollama:test")
        _, out, info = propose(src, monkeypatch)
        pin = info["ai_digest"]
    else:
        out = tmp_path / "candidate"
        key = tmp_path / "context.json"
        key.write_text(ctx.model_dump_json())
        run(src, out, context=key)
        pin = None
    # The incorrect text is not edited in after generation. Regeneration and,
    # for AI, the saved proposal, trusted digest and candidate IDs all agree.
    assert marker in (out / "README.md").read_text()
    result = run_verification(src, ctx, from_dir=out, ai_digest=pin)
    assert result.report["issues"] == ["unsupported_claim"]
    assert result.report["sections"]["features"] == "contradiction"
    assert result.report["syntax"]["markdownlint"] == "unchecked"
    assert publication(result)["decision"] == "REJECT"


def test_repeated_wrong_accessor_source_still_blocks_ai(tmp_path, monkeypatch):
    src = shutil.copytree(SOURCE, tmp_path / "source")
    java = src / "api/src/main/java/demo/web/Export.java"
    java.write_text(
        "package demo.web; public interface Export { boolean isInputFile(); }"
    )
    ctx = context(src)
    real = descriptions.java_sources

    def incomplete(*args, **kwargs):
        ids = real(*args, **kwargs)
        return [value for value in ids if not value.startswith("#/public_members/")]

    monkeypatch.setattr(descriptions, "java_sources", incomplete)
    monkeypatch.setenv("PROOFREADME_MODEL", "ollama:test")
    _, out, info = propose(src, monkeypatch)
    assert "入力ファイルの判定" in (out / "README.md").read_text()
    result = run_verification(src, ctx, from_dir=out, ai_digest=info["ai_digest"])
    assert result.report["issues"] == ["unsupported_claim"]
    assert result.report["sections"]["features"] == "contradiction"
    assert publication(result)["decision"] == "REJECT"


@pytest.mark.parametrize("fault", ["operation", "declared_only", "getter"])
def test_generated_overview_and_features_are_checked_separately(
    tmp_path, monkeypatch, fault
):
    from proofreadme.analysis import analyze
    from proofreadme.generation import generate
    from proofreadme.verification.checks import sections

    java = tmp_path / "src/main/java/demo/Library.java"
    java.parent.mkdir(parents=True)
    if fault == "operation":
        code = """import jakarta.ws.rs.*;
@Path("/rows") public interface Library { @GET String getRows(); }"""
        monkeypatch.setattr(
            roles,
            "action",
            lambda f, ref: "削除" if f.fact_type == "endpoint" else None,
        )
        wrong = "削除"
    elif fault == "getter":
        code = "public interface Library { boolean isInputFile(); }"
        wrong_getter(monkeypatch)
        wrong = "入力ファイルの取得"
    else:
        code = """public class Library {
            public static void main(String[] args) {}
            private void writeReport() {}
        }"""
        monkeypatch.setattr(draft, "_called_sites", lambda s, e: s.method_sites)
        wrong = "レポートの出力"
    java.write_text("package demo;\n" + code)
    store = analyze(tmp_path)
    audit, files = generate(store)
    text = files["README.md"]
    assert wrong in text
    invalid = claims.read_claims(sections(text), store, audit, files)
    assert invalid == (
        {"features"} if fault == "declared_only" else {"features", "overview"}
    )


def test_direct_helper_description_requires_same_entry_and_role(tmp_path):
    from proofreadme.analysis import analyze
    from proofreadme.generation import generate
    from proofreadme.verification.checks import sections

    java = tmp_path / "src/main/java/demo/Library.java"
    java.parent.mkdir(parents=True)
    java.write_text("""package demo;
public class Library {
    public static void main(String[] args) { writeReport(); }
    public static void writeReport() {}
    private static void loadData() {}
}""")
    store = analyze(tmp_path)
    audit, files = generate(store)
    text = files["README.md"]
    assert "レポートの出力（`writeReport`）" in text
    assert not claims.read_claims(sections(text), store, audit, files)
    for bad in ("データの読み込み（`loadData`）", "データの読み込み（`writeReport`）"):
        wrong = text.replace("レポートの出力（`writeReport`）", bad)
        assert claims.read_claims(sections(wrong), store, audit, files) == {"features"}


@pytest.mark.parametrize("kind", ["entry", "main_flow", "declaration"])
@pytest.mark.parametrize("broken", [False, True])
def test_ai_must_cite_the_entry_or_flow_it_describes(
    tmp_path, monkeypatch, kind, broken
):
    from proofreadme.verification import ai

    src = shutil.copytree(SOURCE, tmp_path / "source")
    java = src / "api/src/main/java/demo/web/Export.java"
    if kind == "main_flow":
        fixture = (
            SOURCE.parents[2] / "phase7/java-main/source/src/main/java/demo/Export.java"
        )
        code = fixture.read_text().replace("package demo;", "package demo.web;")
    else:
        main = "public static void main(String[] args) {}" if kind == "entry" else ""
        code = f"package demo.web; public class Export {{ {main} }}"
    java.write_text(code)
    ctx = context(src)
    real = ai.build_request
    seen = []

    def menu(repo, store, *args, **kwargs):
        request = real(repo, store, *args, **kwargs)
        fact = next(f for f in store.facts if f.object == "demo.web.Export")
        target = next(
            slot for slot in request["fields"] if slot["target"] == "features"
        )
        option = next(o for o in target["options"] if o["evidence"][0] == fact.id)
        expected = [fact.id]
        if kind == "entry":
            expected.append(next(e.id for e in store.entries if e.fact_id == fact.id))
            assert "処理の入口" in option["text"]
        elif kind == "main_flow":
            expected.append(fact.evidence_id)
            assert "upper.txt" in option["text"]
        assert option["evidence"] == expected
        seen.append(option["text"])
        if broken:
            # The faulty evidence list is shared by generation and re-verification.
            option["evidence"] = expected[:-1]
        return request

    monkeypatch.setattr(ai, "build_request", menu)
    monkeypatch.setenv("PROOFREADME_MODEL", "ollama:test")
    _, out, info = propose(src, monkeypatch)
    assert seen[0] in (out / "README.md").read_text()
    result = run_verification(src, ctx, from_dir=out, ai_digest=info["ai_digest"])
    assert len(seen) >= 2 and len(set(seen)) == 1
    assert publication(result)["decision"] == ("REJECT" if broken else "COMPLETE")
    assert result.report["issues"] == (["unsupported_claim"] if broken else [])
