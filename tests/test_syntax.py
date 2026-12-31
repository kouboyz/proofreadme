import json
import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest

from proofreadme.verification import syntax

MARKDOWN = "# 文書\n"
DIAGRAM = "flowchart LR\n    m0 --> m1"


@pytest.fixture
def raw_tools(tmp_path, monkeypatch):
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


@pytest.fixture
def tools(raw_tools, monkeypatch):
    """Supply a valid formatter report for the process-isolation tests."""

    def with_report(argv, *, cwd, **kwargs):
        result = raw_tools(argv, cwd=cwd, **kwargs)
        if Path(argv[1]).name == "markdownlint-cli2":
            rows = [["README.md", "MD018", 1, None]] if result.returncode == 1 else []
            (cwd / "lint.json").write_text(json.dumps([len(rows), rows]))
        return result

    monkeypatch.setattr(syntax.subprocess, "run", with_report)
    return raw_tools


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
            options = json.loads(config)
            assert options["noInlineConfig"] is True
            assert options["config"]["MD013"]["line_length"] == 80
            assert options["outputFormatters"] == [["./report.cjs"]]
            assert (directory / "report.cjs").is_file()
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


LONG = "# Title\n\n" + "a" * 75 + "🧪" + " here " + "🧪" + "\n"
# Two astral characters count as two UTF-16 units each for markdownlint.
ROW = ["README.md", "MD013", 3, [81, 5]]
WARNING = {"rule": "MD013", "line": 3, "length": 85, "limit": 80}


def diagnostics(raw_tools, raw, code=1):
    def run(argv, *, cwd, **kwargs):
        source = (cwd / "README.md").read_text()
        if source == LONG:
            if raw is not None:
                (cwd / "lint.json").write_bytes(raw)
            # Never classify by looking for MD013 in human-readable output.
            return subprocess.CompletedProcess(
                argv, code, stderr=b"README.md:3:81 MD013/line-length PRIVATE"
            )
        rows = (
            [["README.md", "MD018", 1, None]] if source.startswith("#Missing") else []
        )
        (cwd / "lint.json").write_text(json.dumps([len(rows), rows]))
        return subprocess.CompletedProcess(argv, int(bool(rows)))

    raw_tools.side_effect = run


def test_complete_line_warning_keeps_lint_passed_and_hides_text(raw_tools):
    diagnostics(raw_tools, json.dumps([1, [ROW]]).encode())
    reasons = {}
    result = syntax.check_syntax(LONG, None, reasons=reasons)
    assert result["markdownlint"] == "passed"
    assert result.warnings == [WARNING]
    assert not reasons
    assert raw_tools.call_count == 3


def test_other_rules_still_block_but_retain_warnings(raw_tools):
    diagnostics(
        raw_tools, json.dumps([2, [ROW, ["README.md", "MD009", 3, None]]]).encode()
    )
    reasons = {}
    result = syntax.check_syntax(LONG, None, reasons=reasons)
    assert result["markdownlint"] == "failed"
    assert reasons == {"markdownlint": "document_violation"}
    assert result.warnings == [WARNING]


@pytest.mark.parametrize(
    ("result", "code"),
    [
        ([1, [ROW]], 0),
        ([0, []], 1),
        ([2, [ROW]], 1),
        ([1, [ROW, None]], 1),
        ([2, [ROW, ROW]], 1),
        ([1, [["other.md", "MD013", 3, [81, 5]]]], 1),
        ([1, [["README.md", "MD013", 3, [81, 3]]]], 1),
        ([1, [["README.md", "MD013", 3, [80, 6]]]], 1),
        ([1, [["README.md", "MD013", 3, None]]], 1),
        ([1, [["README.md", "MD013", 0, [81, 5]]]], 1),
        ([1, [["README.md", "MD013", True, [81, 5]]]], 1),
        ([1, [["README.md", "MD013", 1, [81, 5]]]], 1),
        ([1, [["README.md", "MD013", 5, [81, 5]]]], 1),
        ([1, [["README.md", "MD013/line-length", 3, [81, 5]]]], 1),
        ([1, [["README.md", "MD013", 3, [81.0, 5]]]], 1),
        ([2, [ROW, ["README.md", "PRIVATE", 3, None]]], 1),
        ([True, [ROW]], 1),
        ({"PRIVATE": "MD013"}, 1),
    ],
)
def test_untrusted_report_never_downgrades_to_warning(raw_tools, result, code):
    diagnostics(raw_tools, json.dumps(result).encode(), code)
    reasons = {}
    checked = syntax.check_syntax(LONG, None, reasons=reasons)
    assert checked["markdownlint"] == "unavailable"
    assert not checked.warnings
    assert reasons == {"markdownlint": "invalid_report"}


@pytest.mark.parametrize(
    ("raw", "code", "reason"),
    [
        (b"PRIVATE MD013", 1, "invalid_report"),
        (b"\xff", 1, "invalid_report"),
        (b"", 0, "invalid_report"),
        (None, 1, "launch_failed"),
        (None, 0, "invalid_report"),
        (json.dumps([1, [ROW]]).encode(), 2, "launch_failed"),
    ],
)
def test_result_parsing_and_launch_failures_stop_lint(raw_tools, raw, code, reason):
    diagnostics(raw_tools, raw, code)
    reasons = {}
    result = syntax.check_syntax(LONG, None, reasons=reasons)
    assert result["markdownlint"] == "unavailable"
    assert not result.warnings
    assert reasons == {"markdownlint": reason}


def test_counts_each_reported_line_once_in_document_order(raw_tools):
    def run(argv, *, cwd, **kwargs):
        source = (cwd / "README.md").read_text()
        if source.startswith("# Title"):
            rows = [["README.md", "MD013", 4, [81, 2]], ROW]
        elif source.startswith("#Missing"):
            rows = [["README.md", "MD018", 1, None]]
        else:
            rows = []
        (cwd / "lint.json").write_text(json.dumps([len(rows), rows]))
        return subprocess.CompletedProcess(argv, int(bool(rows)))

    raw_tools.side_effect = run
    text = (LONG + "x" * 80 + " b\n").replace("\n", "\r\n")
    result = syntax.check_syntax(text, None)
    assert result["markdownlint"] == "passed"
    assert result.warnings == [WARNING, {**WARNING, "line": 4, "length": 82}]


@pytest.mark.parametrize("failure", ["invalid_control", "timeout", "launch_failed"])
def test_line_warning_cannot_substitute_for_completed_controls(raw_tools, failure):
    def run(argv, *, cwd, **kwargs):
        text = (cwd / "README.md").read_text()
        rows = [ROW] if text == LONG else []
        (cwd / "lint.json").write_text(json.dumps([len(rows), rows]))
        if failure == "timeout":
            raise subprocess.TimeoutExpired(argv, 30, stderr=b"PRIVATE MD013")
        if not rows and failure == "launch_failed":
            return subprocess.CompletedProcess(argv, 2)
        return subprocess.CompletedProcess(argv, int(bool(rows)))

    raw_tools.side_effect = run
    reasons = {}
    checked = syntax.check_syntax(LONG, None, reasons=reasons)
    assert checked["markdownlint"] == "unavailable"
    assert reasons == {"markdownlint": failure}
