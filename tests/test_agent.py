import io
import json
import shutil
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from proofreadme.__main__ import main

BATCH = Path("fixtures/phase7/batch")


@pytest.fixture
def cli(monkeypatch, capsys):
    monkeypatch.delenv("PROOFREADME_MODEL", raising=False)

    def forbidden(*args, **kwargs):
        pytest.fail("unexpected external call")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    monkeypatch.setattr("proofreadme.direct.configure", forbidden)

    def call(*args, data=None, fail=False):
        monkeypatch.setattr(sys, "argv", ["proofreadme", "agent", *map(str, args)])
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(data)))
        if fail:
            with pytest.raises(SystemExit, match="2"):
                main()
            assert "injected" not in capsys.readouterr().err
            return
        assert main() == 0
        return json.loads(capsys.readouterr().out)

    return call


def proposal(req):
    selected = [c["id"] for c in req["candidates"]][: req["limit"]]
    return {
        "version": "proposal-1",
        "request_id": req["request_id"],
        "features": selected,
        "descriptions": [
            {"field": f["id"], "text": o["text"], "evidence": o["evidence"]}
            for f in req["fields"]
            for o in f["options"]
            if "candidate" not in o or o["candidate"] in selected
        ],
    }


@pytest.mark.parametrize("custom", [True, False])
def test_session(tmp_path, cli, custom, monkeypatch):
    repo = shutil.copytree(BATCH / "source", tmp_path / "repo")
    (repo / "README.md").write_text("handwritten")
    monkeypatch.chdir(repo)
    before = {p: p.read_bytes() for p in repo.iterdir()}
    path = tmp_path / "template.md"
    path.write_text("## 取込元ファイル\n## 登録先テーブル\n## 注意\n手書きの指示\n")
    args = ["--template", path] if custom else []
    req = cli("prepare", *args)
    assert "手書き" not in str(req) and "handwritten" not in str(req)
    out = tmp_path / "out"
    reply = proposal(req)
    result = cli("render", *args, "--output-dir", out, data=reply)
    assert result["preview"] and result["inferences"] == 0
    assert result["rejected"] == []
    text = (out / "README.md").read_text()
    assert "people" in text and ("手書きの指示" in text) == custom
    assert before == {p: p.read_bytes() for p in repo.iterdir()}
    assert not any((out / p).exists() for p in ("request.json", "reply.json"))
    assert json.loads((out / "audit.json").read_text())["method"] == "agent"


def test_stale_and_tampered(tmp_path, cli):
    repo = shutil.copytree(BATCH / "source", tmp_path / "repo")
    other = shutil.copytree(repo, tmp_path / "copy")
    path = tmp_path / "template.md"
    path.write_text("## 入力\n")
    args = ["--repo", repo, "--template", path]
    req = cli("prepare", *args)
    out = tmp_path / "out"
    reply = proposal(req)
    cli(
        "render",
        "--repo",
        other,
        "--template",
        path,
        "--output-dir",
        out,
        data=reply,
        fail=True,
    )
    cli(
        "render",
        *args,
        "--output-dir",
        out,
        data={**reply, "features": [1, 1, 2, 3]},
        fail=True,
    )
    path.write_text("## 出力\n")
    cli("render", *args, "--output-dir", out, data=reply, fail=True)
    path.write_text("## 入力\n")
    (repo / "Name.java").write_text("class Changed {}")
    cli("render", *args, "--output-dir", out, data=reply, fail=True)
    assert not out.exists()


@pytest.mark.parametrize(
    "key,value,reason",
    [
        ("text", "$(injected)", "unsupported_text"),
        ("evidence", ["missing"], "wrong_evidence"),
    ],
)
def test_refuse_untrusted_content(tmp_path, cli, key, value, reason):
    repo = BATCH / "source"
    reply = proposal(cli("prepare", "--repo", repo))
    reply["descriptions"][0][key] = value
    out = tmp_path / "out"
    info = cli("render", "--repo", repo, "--output-dir", out, data=reply)
    assert info["rejected"][0]["reason"] == reason
    assert (
        "injected"
        not in (out / "README.md").read_text() + (out / "audit.json").read_text()
    )


@pytest.mark.parametrize(
    "host,folder",
    [("codex", ".agents"), ("claude", ".claude"), ("copilot", ".copilot")],
)
def test_skill_is_optional_and_never_overwritten(
    tmp_path, cli, monkeypatch, host, folder
):
    monkeypatch.setenv("HOME", str(tmp_path))
    cli("install-skill", host)
    file = tmp_path / folder / "skills/proofreadme/SKILL.md"
    assert "proofreadme agent prepare" in file.read_text()
    file.write_text("mine")
    cli("install-skill", host, fail=True)
    assert file.read_text() == "mine"


def test_large_pool_and_invalid_wire(cli, tmp_path):
    from proofreadme.agent import decode

    with pytest.raises(ValueError):
        decode('{"version":"proposal-1","version":"proposal-1"}')
    with pytest.raises(ValueError):
        decode(" " * 300000)
    repo = tmp_path / "repo"
    repo.mkdir()
    for i in range(8):
        (repo / f"Type{i}.java").write_text(f"public class Type{i} {{}}")
    req = cli("prepare", "--repo", repo)
    assert len(req["candidates"]) == 8 and req["limit"] == 5
    req["candidates"].reverse()
    data = proposal(req)
    out = tmp_path / "preview"
    cli("render", "--repo", repo, "--output-dir", out, data=data)
    md = (
        (out / "README.md")
        .read_text()
        .split("## 主要機能")[1]
        .split("## ディレクトリ")[0]
    )
    assert "Type7" in md and "Type0" not in md
    assert (out / "audit.json").exists()


def test_prepare_excludes_candidates_when_no_feature_slot(tmp_path, cli):
    repo = Path("fixtures/benchmark/analysis/api-many/source")
    template = tmp_path / "outline.md"
    template.write_text("## 概要\n\n## 主要機能\n\n手書きです。\n")
    args = ["--repo", repo, "--template", template]
    req = cli("prepare", *args)
    assert req["limit"] == 0 and req["candidates"] == []
    assert [s["target"] for s in req["fields"]] == ["overview"]
    out = tmp_path / "preview"
    reply = proposal(req)
    cli(
        "render", *args, "--output-dir", out, data={**reply, "features": [1]}, fail=True
    )
    cli("render", *args, "--output-dir", out, data=reply)
    assert (out / "README.md").read_text().endswith("手書きです。\n")


@pytest.mark.parametrize("link", ["parent", "hard"])
def test_agent_refuses_linked_templates(tmp_path, cli, link):
    repo = shutil.copytree(BATCH / "source", tmp_path / "repo")
    other = tmp_path / "other"
    other.mkdir()
    path = other / "sample.md"
    path.write_text("## 入力\n\n手書きです。\n")
    if link == "parent":
        (repo / "forms").symlink_to(other, target_is_directory=True)
        template = repo / "forms" / path.name
    else:
        template = repo / path.name
        template.hardlink_to(path)
    cli("prepare", "--repo", repo, "--template", template, fail=True)


def test_prepare_respects_reply_row_limit(tmp_path, cli):
    repo = tmp_path / "repo"
    repo.mkdir()
    for i in range(5):
        (repo / f"Example{i}.java").write_text(f"public class Example{i} {{}}")
    template = tmp_path / "outline.md"
    args = ["--repo", repo, "--template", template]
    template.write_text("{{ features }}\n" * 52)
    cli("prepare", *args, fail=True)
    template.write_text("{{ features }}\n" * 51)
    reply = proposal(cli("prepare", *args))
    assert len(reply["descriptions"]) == 255
    result = cli("render", *args, "--output-dir", tmp_path / "preview", data=reply)
    assert not result["rejected"]
