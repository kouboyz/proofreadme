"""Exercise verification through the CLI without running Node or a browser."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from proofreadme.__main__ import main
from proofreadme.verification import syntax


@pytest.mark.parametrize("source", ["explicit", "repo_node", "repo_tool"])
def test_verify_tool_origins(source, tmp_path, monkeypatch, capsys):
    repo = shutil.copytree("fixtures/analysis/reactor/source", tmp_path / "repo")
    tools = tmp_path / "node_modules/.bin"
    tools.mkdir(parents=True)
    node, chrome = tmp_path / "node", tmp_path / "chrome"
    for path in (node, chrome, repo / "node", tools / "markdownlint-cli2"):
        path.touch(mode=0o755)
    if source == "repo_tool":
        (tools / "mmdc").symlink_to(repo / "node")
    else:
        (tools / "mmdc").touch(mode=0o755)
    monkeypatch.setenv("PATH", str(repo))
    monkeypatch.setenv("PUPPETEER_EXECUTABLE_PATH", str(chrome))
    calls = []

    def run(argv, *, cwd, **kwargs):
        assert Path(argv[0]) == node
        cli = Path(argv[1])
        assert cli.parent == tools and not cli.resolve().is_relative_to(repo)
        calls.append(cli.name)
        if cli.name == "markdownlint-cli2":
            bad = (cwd / "README.md").read_text().startswith("#Missing")
            rows = [["README.md", "MD018", 1, None]] if bad else []
            (cwd / "lint.json").write_text(json.dumps([len(rows), rows]))
            return subprocess.CompletedProcess(argv, int(bad))
        if cli.name == "mmdc":
            assert (cwd / argv[argv.index("-p") + 1]).is_file()
            assert "flowchart LR" in (cwd / argv[argv.index("-i") + 1]).read_text()
            (cwd / argv[argv.index("-o") + 1]).write_text("<svg/>")
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(syntax.subprocess, "run", run)
    args = [
        "proofreadme",
        "verify-readme",
        "--repo",
        str(repo),
        "--context",
        "fixtures/verification/reactor.json",
        "--tools-dir",
        str(tools),
    ]
    if source != "repo_node":
        args.extend(["--node", str(node)])
    monkeypatch.setattr("sys.argv", args)
    status = main()
    captured = capsys.readouterr()
    assert str(tmp_path) not in captured.out + captured.err
    report = json.loads(captured.out)
    assert report["snapshot_matches"]
    if source == "explicit":
        assert status == 0
        assert report["publication"]["decision"] == "PARTIAL"
        assert calls == ["markdownlint-cli2", "markdownlint-cli2", "mmdc"] * 2
    else:
        assert status == 1
        assert report["publication"]["decision"] == "REJECT"
        if source == "repo_node":
            assert "markdownlint_unsafe_tool_path" in report["issues"]
            assert calls == []
        else:
            assert "mermaid_unsafe_tool_path" in report["issues"]
            assert "mmdc" not in calls


def test_doctor_refuses_implicit_node_under_cwd(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "node").touch(mode=0o700)
    (tmp_path / "markdownlint-cli2").touch()
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr(
        syntax.subprocess, "run", lambda *a, **k: pytest.fail("ran local tool")
    )
    monkeypatch.setattr(
        "sys.argv", ["proofreadme", "doctor", "--json", "--tools-dir", str(tmp_path)]
    )
    assert main() == 1
    assert (
        json.loads(capsys.readouterr().out)["reasons"]["markdownlint"]
        == "unsafe_tool_path"
    )
