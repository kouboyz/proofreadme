import json
import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest

from proofreadme.verification import syntax

MARKDOWN = "# 文書\n"
DIAGRAM = "flowchart LR\n    m0 --> m1"


@pytest.fixture
def tools(tmp_path, monkeypatch):
    node = tmp_path / "node"
    chrome = tmp_path / "chrome"
    chrome.touch()
    assert (
        syntax._BIN
        == Path(__file__).resolve().parents[1] / "reports/tools/node_modules/.bin"
    )
    monkeypatch.setattr(syntax, "_BIN", tmp_path)
    (tmp_path / "markdownlint-cli2").touch()
    (tmp_path / "mmdc").touch()
    monkeypatch.setenv("PUPPETEER_EXECUTABLE_PATH", str(chrome))
    monkeypatch.setenv("NODE_OPTIONS", "--require=malicious.js")
    monkeypatch.setenv("SECRET", "hidden")
    monkeypatch.setattr(syntax, "which", lambda name: str(node))
    run = Mock(return_value=subprocess.CompletedProcess([], 0))
    monkeypatch.setattr(syntax.subprocess, "run", run)
    return run


def test_isolated_local_tools(tools, tmp_path):
    folders = []

    def execute(argv, **kwargs):
        directory = kwargs["cwd"]
        folders.append(directory)
        assert directory != Path.cwd()
        assert not kwargs.get("shell")
        assert 0 < kwargs["timeout"] <= 60
        for stream in ("stdin", "stdout", "stderr"):
            assert kwargs[stream] == subprocess.DEVNULL
        assert kwargs["env"]["HOME"] == str(directory)
        assert "NODE_OPTIONS" not in kwargs["env"]
        assert "SECRET" not in kwargs["env"]
        assert Path(argv[0]) == tmp_path / "node"
        relative = Path(argv[1]).relative_to(tmp_path)
        if relative.name == "markdownlint-cli2":
            assert (directory / argv[-1]).read_text() == MARKDOWN
            config = (directory / ".markdownlint-cli2.jsonc").read_text()
            assert json.loads(config)["noInlineConfig"] is True
        else:
            assert relative.name == "mmdc"
            assert kwargs["env"]["PUPPETEER_EXECUTABLE_PATH"] == str(
                tmp_path / "chrome"
            )
            assert (directory / argv[argv.index("-i") + 1]).read_text() == DIAGRAM
            config = json.loads((directory / argv[argv.index("-p") + 1]).read_text())
            assert "--disable-background-networking" in config["args"]
            assert config["pipe"] is True
            (directory / argv[argv.index("-o") + 1]).write_text("<svg/>")
        return subprocess.CompletedProcess(argv, 0)

    tools.side_effect = execute
    assert syntax.check_syntax(MARKDOWN, DIAGRAM) == {
        "markdownlint": "passed",
        "mermaid": "passed",
    }
    assert len(folders) == 2
    assert not any(folder.exists() for folder in folders)


def test_mermaid_size_warning_is_not_a_rendered_diagram(tools):
    def render_warning(argv, **kwargs):
        (kwargs["cwd"] / "diagram.svg").write_text(
            "<svg><text>Maximum text size in diagram exceeded</text></svg>"
        )
        return subprocess.CompletedProcess(argv, 0)

    tools.side_effect = render_warning
    assert syntax.check_syntax(MARKDOWN, DIAGRAM)["mermaid"] == "failed"


def test_skip_only_when_diagram_absent(tools):
    assert syntax.check_syntax(MARKDOWN, None) == {
        "markdownlint": "passed",
        "mermaid": "not_applicable",
    }
    assert tools.call_count == 1
    # A successful process without rendered SVG must not pass.
    assert syntax.check_syntax(MARKDOWN, DIAGRAM)["mermaid"] == "failed"


@pytest.mark.parametrize(
    "error", [FileNotFoundError, subprocess.TimeoutExpired("mmdc", 30)]
)
def test_violations_and_unavailable_tools_are_separate(tools, error):
    tools.side_effect = [subprocess.CompletedProcess([], 1), error]
    assert syntax.check_syntax(MARKDOWN, DIAGRAM) == {
        "markdownlint": "failed",
        "mermaid": "unavailable",
    }
    tools.side_effect = [error, subprocess.CompletedProcess([], 1)]
    assert syntax.check_syntax(MARKDOWN, DIAGRAM) == {
        "markdownlint": "unavailable",
        "mermaid": "failed",
    }


def test_missing_node(tools, monkeypatch):
    monkeypatch.setattr(syntax, "which", lambda name: None)
    assert syntax.check_syntax(MARKDOWN, DIAGRAM) == {
        "markdownlint": "unavailable",
        "mermaid": "unavailable",
    }
    tools.assert_not_called()
