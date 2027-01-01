"""An AI sentence must retain the declarations behind its role and links."""

import json
import shutil

import pytest
from reactor import SOURCE, context

from proofreadme.analysis import analyze
from proofreadme.generation import generate
from proofreadme.generation.descriptions import Reply, build_request, review
from proofreadme.generation.menu import menu, selection_schema
from proofreadme.publication_report import publication
from proofreadme.single import run
from proofreadme.verification import run_verification

FILE = "src/main/java/demo/Context.java"
DECLARATIONS = """package demo;
public interface Context {
    String getJobName();
    boolean isInputFile();
    void setStepName(String name);
}
"""


def source(repo, code=DECLARATIONS):
    path = repo / FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(code)


def options(request):
    return next(f["options"] for f in request["fields"] if f["target"] == "features")


def request_for(repo):
    store = analyze(repo)
    audit, _ = generate(store)
    req = build_request(None, store, None, None, audit, [1])
    return req, audit.sections.features[0]


def test_each_accessor_links_its_own_role_and_line(tmp_path):
    source(tmp_path)
    req, fact = request_for(tmp_path)
    (choice,) = options(req)
    expected = (
        "`Context` の公開メソッド例は、"
        f"ジョブ名の取得（[`getJobName`](./{FILE}#L3)）、"
        f"入力ファイルの判定（[`isInputFile`](./{FILE}#L4)）、"
        f"ステップ名の設定（[`setStepName`](./{FILE}#L5)）です。"
    )
    assert expected in choice["alternatives"]
    assert choice["evidence"] == [
        fact.fact_id,
        fact.evidence_id,
        "#/public_members/" + fact.fact_id,
    ]
    prompt, decode = menu(req)
    rows = json.loads(prompt)["rows"]
    picks = [
        next((int(i) for i, text in row["options"].items() if text == expected), 0)
        for row in rows
    ]
    result = selection_schema(req)(ticket=req["request_id"], choices=picks)
    overrides, _, rejected = review(req, decode(result))
    assert not rejected and overrides["features"].text == "- " + expected


@pytest.mark.parametrize(
    "code",
    [
        "String isInputFile();",
        "String getJobName(); void close();",
        "String getJobName(); int MAX_RETRIES = 3;",
        "String getJobName(); String getJobId(); String getStepName(); String getTimeout();",
    ],
)
def test_unsupported_or_long_member_lists_use_the_original_options(tmp_path, code):
    source(tmp_path, "package demo; public interface Context {" + code + "}")
    req, _ = request_for(tmp_path)
    assert "公開メソッド例" not in str(req)


@pytest.mark.parametrize(
    ("code", "field"),
    [
        (DECLARATIONS, "public_members"),
        ("package demo; /** 商品検索 */ public interface Context {}", "java_titles"),
        (
            "package demo; public class Context {public void run(){ writer.writeFile(); }}",
            "io_calls",
        ),
    ],
)
def test_type_alone_cannot_supply_a_role_or_invocation(tmp_path, code, field):
    source(tmp_path, code)
    req, fact = request_for(tmp_path)
    for slot in req["fields"]:
        if slot["target"] not in {"overview", "features"}:
            continue
        (item,) = slot["options"]
        row = {"text": item["text"], "evidence": [fact.fact_id], "field": slot["id"]}
        reply = Reply(
            version="proposal-1",
            request_id=req["request_id"],
            features=[1],
            descriptions=[row],
        )
        overrides, accepted, rejected = review(req, reply)
        assert not overrides and not accepted.descriptions
        assert rejected == [{"index": 0, "reason": "wrong_evidence"}]
        assert item["evidence"] == [
            fact.fact_id,
            fact.evidence_id,
            f"#/{field}/{fact.fact_id}",
        ]


def test_bound_member_choice_replays_offline_and_rejects_swapped_link(
    tmp_path, monkeypatch, syntax
):
    repo = shutil.copytree(SOURCE, tmp_path / "source")
    source(repo / "api")
    ctx = context(repo)
    record = tmp_path / "context.json"
    record.write_text(ctx.model_dump_json())
    monkeypatch.setenv("PROOFREADME_MODEL", "ollama:demo")
    monkeypatch.delenv("PROOFREADME_OLLAMA_URL", raising=False)

    def answer(provider, name, url, secret, system, prompt, output):
        req = json.loads(prompt)
        rows = []
        for item in options(req):
            label = next(
                (v for v in item["alternatives"] if "公開メソッド例" in v), item["text"]
            )
            rows.append(
                {"field": "features", "text": label, "evidence": item["evidence"]}
            )
        return output(
            version="proposal-1",
            request_id=req["request_id"],
            features=req["selected"],
            descriptions=rows,
        )

    monkeypatch.setattr("proofreadme.connection.ask", answer)
    out = tmp_path / "proposal"
    result = run(repo, out, ai=True, context=record)
    monkeypatch.setattr(
        "proofreadme.connection.ask", lambda *a: pytest.fail("resampled")
    )
    assert not result["rejected"]
    readme = out / "README.md"
    md = readme.read_text()
    assert f"入力ファイルの判定（[`isInputFile`](./api/{FILE}#L4)）" in md

    def decision():
        checked = run_verification(
            repo, ctx, from_dir=out, ai_digest=result["ai_digest"]
        )
        return publication(checked)["decision"]

    assert decision() == "COMPLETE"
    readme.write_text(md.replace("Context.java#L4", "Context.java#L3"))
    assert decision() == "REJECT"


def test_bound_handler_cannot_borrow_a_sibling_declaration(tmp_path):
    for module in ("left", "right"):
        source(
            tmp_path / module,
            """package demo;
import jakarta.ws.rs.*;
@Path("/users") public interface Context {
    @GET String getUser();
}""",
        )
    store = analyze(tmp_path)
    audit, _ = generate(store)
    req = build_request(None, store, None, None, audit, [1, 2])
    left, right = options(req)
    owner, sibling = audit.sections.features
    assert left["evidence"] == [owner.fact_id, owner.evidence_id]
    assert right["evidence"] == [sibling.fact_id, sibling.evidence_id]
    rows = [
        {"field": "features", "text": o["text"], "evidence": o["evidence"]}
        for o in (left, right)
    ]
    reply = Reply(
        version="proposal-1",
        request_id=req["request_id"],
        features=[1, 2],
        descriptions=rows,
    )
    assert not review(req, reply)[2]
    reply.descriptions[0].evidence[1] = sibling.evidence_id
    overrides, kept, rejected = review(req, reply)
    assert not overrides and not kept.descriptions
    assert rejected == [
        {"index": 0, "reason": "wrong_evidence"},
        {"field": "features", "reason": "incomplete_features"},
    ]
    source(tmp_path / "right", DECLARATIONS)
    updated = analyze(tmp_path)
    audit, _ = generate(updated)
    changed = build_request(None, updated, None, None, audit, [1, 2])
    with pytest.raises(ValueError, match="stale request"):
        review(changed, reply)
