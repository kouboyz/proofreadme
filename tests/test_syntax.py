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
    node.touch(mode=0o700)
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
            if len(folders) == 2:
                assert (directory / argv[-1]).read_text().startswith("#Missing")
                return subprocess.CompletedProcess(argv, 1)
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
    assert len(folders) == 3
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
    tools.side_effect = [
        subprocess.CompletedProcess([], code) for code in [0, 1, 0, 1, 0]
    ]
    assert syntax.check_syntax(MARKDOWN, None) == {
        "markdownlint": "passed",
        "mermaid": "not_applicable",
    }
    assert tools.call_count == 2
    # A successful process without rendered SVG must not pass.
    assert syntax.check_syntax(MARKDOWN, DIAGRAM)["mermaid"] == "failed"


@pytest.mark.parametrize(
    "error", [FileNotFoundError, subprocess.TimeoutExpired("mmdc", 30)]
)
def test_violations_and_unavailable_tools_are_separate(tools, error):
    ok, bad = (subprocess.CompletedProcess([], code) for code in (0, 1))
    tools.side_effect = [bad, ok, error]
    assert syntax.check_syntax(MARKDOWN, DIAGRAM) == {
        "markdownlint": "failed",
        "mermaid": "unavailable",
    }

    def run(argv, **kwargs):
        if "-o" not in argv:
            raise error
        directory = kwargs["cwd"]
        if (directory / "diagram.mmd").read_text() == DIAGRAM:
            return bad
        (directory / "diagram.svg").write_text("<svg/>")
        return ok

    tools.side_effect = run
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


@pytest.mark.parametrize(
    ("failure", "reason"),
    [
        (FileNotFoundError("hidden"), "missing_dependency"),
        (PermissionError("hidden"), "launch_failed"),
        (subprocess.TimeoutExpired("hidden", 30), "timeout"),
        (subprocess.CompletedProcess([], 1), "launch_failed"),
    ],
)
def test_doctor_reports_only_reason_codes(tools, failure, reason):
    tools.side_effect = [failure, failure]
    result = syntax.doctor(syntax.SyntaxTools())
    assert not result["ok"]
    assert result["reasons"] == {"markdownlint": reason, "mermaid": reason}
    assert "hidden" not in json.dumps(result)
    assert tools.call_count == 2


@pytest.mark.parametrize("svg", ["", "not an image", "<html/>", "<svg>"])
def test_doctor_requires_actual_svg(tools, svg):
    def render(argv, **kwargs):
        if "-o" in argv:
            (kwargs["cwd"] / "diagram.svg").write_text(svg)
        elif (kwargs["cwd"] / "README.md").read_text().startswith("#Missing"):
            return subprocess.CompletedProcess(argv, 1)
        return subprocess.CompletedProcess(argv, 0)

    tools.side_effect = render
    result = syntax.doctor(syntax.SyntaxTools())
    assert not result["ok"]
    assert result["reasons"] == {"mermaid": "invalid_svg"}


@pytest.mark.parametrize(
    ("probe_exit", "status", "reason"),
    [(0, "failed", "document_violation"), (1, "unavailable", "launch_failed")],
)
def test_nonzero_exit_uses_known_good_control(tools, probe_exit, status, reason):
    checked = []

    def run(argv, **kwargs):
        checked.append((kwargs["cwd"] / "README.md").read_text())
        return subprocess.CompletedProcess(argv, 1 if len(checked) == 1 else probe_exit)

    tools.side_effect = run
    reasons = {}
    assert syntax.check_syntax("bad", None, syntax.SyntaxTools(), reasons) == {
        "markdownlint": status,
        "mermaid": "not_applicable",
    }
    assert reasons == {"markdownlint": reason}
    assert len(checked) == 2 and checked[0] == "bad" and checked[1].startswith("# ")


def test_protected_tmpdir_is_not_used(tools, tmp_path, monkeypatch):
    import tempfile

    repo = tmp_path / "source"
    repo.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(repo))
    syntax.check_syntax(MARKDOWN, None, syntax.SyntaxTools(protected=(repo,)))
    assert not tools.call_args.kwargs["cwd"].is_relative_to(repo)


def test_failed_control_preserves_timeout_category(tools):
    tools.side_effect = [
        subprocess.CompletedProcess([], 1),
        subprocess.TimeoutExpired("hidden", 30),
    ]
    reasons = {}
    statuses = syntax.check_syntax("bad", None, syntax.SyntaxTools(), reasons)
    assert statuses["markdownlint"] == "unavailable"
    assert reasons == {"markdownlint": "timeout"}


@pytest.mark.parametrize("diagnostics", [False, True])
@pytest.mark.parametrize("exit_code", [0, 1])
def test_constant_exit_cannot_validate_markdown(tools, diagnostics, exit_code):
    tools.return_value = subprocess.CompletedProcess([], exit_code)
    reasons = {} if diagnostics else None
    assert syntax.check_syntax(MARKDOWN, None, reasons=reasons) == {
        "markdownlint": "unavailable",
        "mermaid": "not_applicable",
    }
    if diagnostics:
        assert reasons == {
            "markdownlint": "launch_failed" if exit_code else "invalid_control"
        }
    assert (
        syntax.doctor(syntax.SyntaxTools())["syntax"]["markdownlint"] == "unavailable"
    )
