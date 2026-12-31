import json
from pathlib import Path

import pytest

from proofreadme.analysis import analyze
from proofreadme.single import run
from proofreadme.verification.bundle import read_bundle

SOURCE = Path("fixtures/analysis/reactor/source")


def preview(tmp_path, text, repo=SOURCE, name="out"):
    template = tmp_path / "format.md"
    template.write_bytes(text.encode())
    out = tmp_path / name
    summary = run(repo, out, template=template)
    assert summary["preview"] and not summary.get("inferences", 0)
    assert template.read_bytes() == text.encode()
    with pytest.raises(ValueError):
        read_bundle(out, analyze(repo))
    return (out / "README.md").read_bytes().decode(), json.loads(
        (out / "audit.json").read_text()
    )


def test_custom_template(tmp_path):
    contact = "## 障害時の連絡先\r\n\r\n運用チームに連絡してください。\r\n"
    text = (
        "# 取込バッチ\r\n## 概要\r\n\r\n### 主要機能\r\n## アーキテクチャ\r\n" + contact
    )
    md, a = preview(tmp_path, text)
    assert md.startswith("# 取込バッチ\r\n## 概要") and md.endswith(contact)
    assert md.index("GET /accounts") < md.index("### 主要機能") < md.index("mermaid")
    assert "## テスト" not in md and not (tmp_path / "out/badges").exists()
    assert (
        a["template_version"] == "markdown-1"
        and a["slots"][-1]["status"] == "handwritten"
    )
    assert a["slots"][-1]["line"] == 6 and a["slots"][-1]["end"] == 8
    md2, b = preview(tmp_path, "## 使い方\n{{ features }}\n", name="again")
    assert a["template_id"] != b["template_id"] and "GET /accounts" in md2


def test_diagnostics(tmp_path):
    repo = tmp_path / "empty"
    repo.mkdir()
    md, a = preview(
        tmp_path, "## 概要\n## 概要\n## 概要・テスト\n## 担当\n## 主要機能\n", repo
    )
    assert [s["status"] for s in a["slots"]] == [
        "duplicate",
        "duplicate",
        "ambiguous",
        "unknown",
        "missing",
    ]
    assert "未確認" in md


def test_literal_fences_and_expressions(tmp_path):
    raw = "~~~~md\n## 概要\n~~~\n{{ features }}\n~~~~\n```\n## 主要技術\n```\n"
    raw += "{{ typo }}\n{{ open('x') }}\n{% include 'secret' %}\n"
    md, a = preview(
        tmp_path,
        raw
        + "## 手順\n{{ test }}\n## 図\n{{ architecture }}\n## 紹介\n{{ overview }}\n",
    )
    assert md.startswith(raw) and "上記のビルド" not in md and "mvn -B verify" not in md
    assert "mvn -pl api -am test" in md and "設定上の手順（実行未確認）" in md
    assert "mermaid" in md and "reconcileAccounts" in md
    assert [s["status"] for s in a["slots"]][:3] == ["invalid_variable"] * 3


def test_template_cli_never_uses_network(tmp_path, monkeypatch, capsys):
    import socket
    import sys

    from proofreadme.__main__ import main

    monkeypatch.setattr(socket.socket, "connect", lambda *_: pytest.fail("network"))
    path = tmp_path / "outline.md"
    path.write_text("## 独自\n{{ badges }}\n\n## 概要\n自分の説明\n")
    out = tmp_path / "result"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "proofreadme",
            "generate",
            "--repo",
            str(SOURCE),
            "--template",
            str(path),
            "--output-dir",
            str(out),
        ],
    )
    assert main() == 0
    info = json.loads(capsys.readouterr().out)
    assert info["preview"] and info["missing"] == []
    assert (out / "badges/java.svg").is_file()
    assert (out / "README.md").read_text().endswith("## 概要\n自分の説明\n")


@pytest.mark.parametrize(
    "sample",
    [
        "- ```markdown\n  {{ overview }}\n  ## 主要機能\n  ```\n",
        "10. ~~~\n    {{ overview }}\n    ~~~\n",
        "    {{ overview }}\n    ## 主要機能\n",
        "\t{{ overview }}\n",
        "> ```\n> {{ overview }}\n> ```\n",
    ],
)
def test_markdown_examples_are_literal(tmp_path, sample):
    text = sample + "\n## 概要\n"
    md, a = preview(tmp_path, text)
    assert md.startswith(sample)
    assert "GET /accounts" in md
    assert [s["target"] for s in a["slots"]] == ["overview"]


def test_cr_and_unicode_line_boundaries(tmp_path):
    text = "表題\u2028## 概要\r\r{{ overview }}\r## 主要機能\r"
    md, a = preview(tmp_path, text)
    assert md.startswith("表題\u2028## 概要\r\r")
    assert "\r## 主要機能\r" in md and "\n" not in md
    assert [s["line"] for s in a["slots"]] == [3, 4]
