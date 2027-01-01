import json
from pathlib import Path

import pytest

from proofreadme.agent import exchange
from proofreadme.generation.descriptions import Reply
from proofreadme.single import run
from tools.phase7_score import score

BATCH = Path("fixtures/phase7/batch")
ALL = ["input", "transform", "output", "chunk"]


@pytest.mark.parametrize(
    ("case", "fixture", "included", "analysis", "selection"),
    [
        (
            "api",
            "benchmark/analysis/api-many",
            ["create", "lookup", "change", "confirm", "cancel"],
            [],
            [],
        ),
        ("library", "evaluation/library", ["money"], [], []),
        ("mixed", "evaluation/mixed", ["lookup"], ["export"], []),
        ("sparse", "benchmark/analysis/sparse", [], [], []),
    ],
)
def test_fixed(case, fixture, included, analysis, selection, tmp_path):
    out = tmp_path / "out"
    run(Path("fixtures") / fixture / "source", out)
    report = score(case, out)
    assert report["included"] == included
    assert report["analysis_misses"] == analysis
    assert report["selection_misses"] == selection
    assert report["errors"] == report["untraceable"] == []


def test_match_actual_text_and_citation(tmp_path):
    out = tmp_path / "out"
    run(Path("fixtures/evaluation/library/source"), out)
    path = out / "audit.json"
    data = json.loads(path.read_bytes())
    data["sections"]["features"][0]["evidence_id"] = "other"
    path.write_text(json.dumps(data))
    assert score("library", out)["untraceable"] == ["money"]
    md = out / "README.md"
    md.write_text(md.read_text().replace("money.Money", "money.MoneyCheck"))
    result = score("library", out)
    assert result["errors"] and not result["included"]


def test_wrong_connection_and_wrong_output(tmp_path):
    out = tmp_path / "out"
    run(BATCH / "source", out, template=BATCH / "template.md")
    report = score("batch", out)
    assert report["expected"] == report["included"] == ALL
    assert report["errors"] == report["untraceable"] == []
    path = out / "batch.json"
    data = json.loads(path.read_bytes())
    next(f for f in data["facts"] if f["kind"] == "reader")["step_id"] = "other"
    path.write_text(json.dumps(data))
    md = out / "README.md"
    md.write_text(md.read_text().replace("people", "orders") + "毎日午前2時に実行。")
    result = score("batch", out)
    assert result["included"] == ["transform", "chunk"]
    assert result["untraceable"] == ["input"]
    assert set(result["errors"]) == {"output", "schedule"}


@pytest.mark.parametrize("template", [False, True])
def test_session_traces_each_claim(template, tmp_path):
    repo = BATCH / "source"
    path = None
    if template:
        path = tmp_path / "custom.md"
        path.write_text("# 例\n## 概要\n## 入力\n## 変換\n## 出力\n## 登録先テーブル\n")
    request = exchange(repo, path)
    reply = Reply(
        version="proposal-1",
        request_id=request["request_id"],
        features=[] if template else [1, 2, 3, 4],
        descriptions=[
            {
                "field": slot["id"],
                "text": option["text"],
                "evidence": option["evidence"],
            }
            for slot in request["fields"]
            for option in slot["options"]
        ],
    )
    out = tmp_path / "out"
    exchange(repo, path, reply=reply, output=out)
    report = score("batch", out)
    assert (
        report["included"] == ALL and not report["untraceable"] and not report["errors"]
    )
    audit = out / "audit.json"
    data = json.loads(audit.read_bytes())
    if template:
        data["slots"][-1]["evidence"] = []
    else:
        data["proposal"]["descriptions"][0]["evidence"] = []
    audit.write_text(json.dumps(data))
    assert score("batch", out)["untraceable"] == (["output"] if template else ALL)


def test_no_credit_for_negated_or_reassigned_claim(tmp_path):
    out = tmp_path / "out"
    run(BATCH / "source", out, template=BATCH / "template.md")
    path = out / "README.md"
    text = path.read_text().replace("大文字に変換します", "大文字に変換しません")
    path.write_text(text.replace("`importNames` の Writer", "`publish` の Writer"))
    result = score("batch", out)
    assert set(result["errors"]) == {"transform", "output"}
    assert result["included"] == ["input", "chunk"]


def test_partial_overview_is_not_an_incorrect_claim(tmp_path):
    out = tmp_path / "out"
    run(BATCH / "source", out, template=BATCH / "template.md")
    path = out / "audit.json"
    audit = json.loads(path.read_bytes())
    ids = next(s["evidence"] for s in audit["slots"] if s["target"] == "input")[:-1]
    text = "`sample-data.csv` から `firstName, lastName` を読み取ります。"
    audit["slots"] = []
    audit["proposal"] = {
        "descriptions": [{"field": "overview", "text": text, "evidence": ids}]
    }
    path.write_text(json.dumps(audit))
    (out / "README.md").write_text("## 概要\n" + text)
    result = score("batch", out)
    assert result["included"] == ["input"]
    assert result["selection_misses"] == ["transform", "output", "chunk"]
    assert result["errors"] == result["untraceable"] == []


@pytest.mark.parametrize(
    ("before", "after", "wrong", "missing"),
    [
        ("チャンクサイズは3です。", "", [], ["chunk"]),
        ("チャンクサイズは3です。", "チャンクサイズは5です。", ["chunk"], []),
        (
            "チャンクサイズは3です。",
            "チャンクサイズは3です。チャンクサイズは5です。",
            ["chunk"],
            [],
        ),
        ("## 出力", "## 出力\n別テーブルへ UPDATE します。\n## 出力", ["output"], []),
        (
            "INSERT する設定です。",
            "INSERT する設定です。UPDATE します。",
            ["output"],
            [],
        ),
    ],
)
def test_batch_omissions_and_contradictions(tmp_path, before, after, wrong, missing):
    out = tmp_path / "out"
    run(BATCH / "source", out, template=BATCH / "template.md")
    md = out / "README.md"
    original = md.read_text()
    assert before in original
    md.write_text(original.replace(before, after))
    result = score("batch", out)
    assert result["errors"] == wrong
    assert result["selection_misses"] == missing
    assert result["included"] == [k for k in ALL if k not in wrong + missing]


@pytest.mark.parametrize("change", ["missing", "extra"])
def test_slot_must_confirm_the_claim(tmp_path, change):
    out = tmp_path / "out"
    run(BATCH / "source", out, template=BATCH / "template.md")
    path = out / "audit.json"
    audit = json.loads(path.read_bytes())
    slot = audit["slots"][-1]
    if change == "missing":
        slot["status"] = "missing"
    else:
        slot["evidence"].extend(
            next(s["evidence"] for s in audit["slots"] if s["target"] == "input")
        )
    path.write_text(json.dumps(audit))
    assert score("batch", out)["untraceable"] == ["output"]


def test_missing_input_heading_does_not_shift_remaining_citations(tmp_path):
    out = tmp_path / "out"
    run(BATCH / "source", out, template=BATCH / "template.md")
    md = out / "README.md"
    text = md.read_text()
    md.write_text(text[: text.index("## 入力")] + text[text.index("## 変換") :])
    report = score("batch", out)
    assert report["selection_misses"] == ["input", "chunk"]
    assert report["included"] == ["transform", "output"]
    assert report["errors"] == report["untraceable"] == []
