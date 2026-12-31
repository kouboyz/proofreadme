"""Run local syntax tools only on already checked, canonical generated content."""

import json
import os
import subprocess
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from shutil import which
from tempfile import TemporaryDirectory

from ..paths import overlaps
from . import markdownlint

_BIN = Path(__file__).resolve().parents[2] / "reports/tools/node_modules/.bin"
_CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

_CONTROLS = {
    "markdownlint": "# Proofreadme\n\nSyntax check.\n",
    "mermaid": "flowchart LR\n    a --> b\n",
}


@dataclass(frozen=True)
class SyntaxTools:
    node: Path | None = None
    tools_dir: Path | None = None
    protected: tuple[Path, ...] = ()

    def paths(self) -> list[Path]:
        """Preflight shared tools against every input tree before processing a plan."""
        node = self.node or which("node")
        directory = self.tools_dir or _BIN
        return [
            *([Path(node)] if node else []),
            directory / "markdownlint-cli2",
            directory / "mmdc",
            Path(os.environ.get("PUPPETEER_EXECUTABLE_PATH", _CHROME)),
            Path("/tmp"),
        ]

    def unsafe(self, path: Path) -> bool:
        return not path.is_absolute() or any(
            overlaps(path, root) for root in self.protected
        )


def _valid_svg(path: Path) -> bool:
    if path.is_symlink() or not path.is_file():
        return False
    svg = path.read_bytes()
    if b"Maximum text size in diagram exceeded" in svg:
        return False
    try:
        return ET.fromstring(svg).tag in {"svg", "{http://www.w3.org/2000/svg}svg"}
    except (ET.ParseError, LookupError, ValueError):
        return False


class SyntaxResult(dict[str, str]):
    """Keep the existing per-tool mapping and carry safe diagnostics separately."""

    def __init__(self, statuses=(), *, warnings: list[dict] | None = None):
        super().__init__(statuses)
        self.warnings = [] if warnings is None else warnings


def _check(
    tool: str, text: str, tools: SyntaxTools, warnings: list[dict] | None = None
) -> str:
    """Return a stable reason code without exposing input, paths or tool output."""
    try:
        node = str(tools.node) if tools.node else which("node")
        cli = (tools.tools_dir or _BIN) / tool
        if not node:
            return "missing_dependency"
        if (
            tools.unsafe(Path(node))
            or tools.unsafe(cli)
            or (
                not tools.node
                and not tools.protected
                and overlaps(Path(node), Path.cwd())
            )
        ):
            return "unsafe_tool_path"
        if not cli.is_file() or not Path(node).is_file():
            return "missing_dependency"
        # Never inherit a TMPDIR pointing at an untrusted input.
        temp_root = Path("/tmp").resolve(strict=True)
        if tools.unsafe(temp_root):
            return "unsafe_tool_path"
        with TemporaryDirectory(dir=temp_root) as temp:
            directory = Path(temp)
            env = {"HOME": temp, "TMPDIR": temp, "PATH": os.defpath}
            args = [node, str(cli)]
            if tool == "markdownlint-cli2":
                markdownlint.prepare(directory, text)
                args.extend(["README.md"])
            else:
                chrome = Path(os.environ.get("PUPPETEER_EXECUTABLE_PATH", _CHROME))
                if tools.unsafe(chrome):
                    return "unsafe_tool_path"
                if not chrome.is_file():
                    return "missing_dependency"
                env["PUPPETEER_EXECUTABLE_PATH"] = str(chrome)
                # Stop configuration search here. Keep Chrome's sandbox enabled.
                (directory / ".puppeteerrc.json").write_text("{}", encoding="utf-8")
                config = {
                    "pipe": True,
                    "args": [
                        "--disable-background-networking",
                        "--disable-component-update",
                        "--host-resolver-rules=MAP * ~NOTFOUND",
                    ],
                }
                (directory / "chrome.json").write_text(
                    json.dumps(config), encoding="utf-8"
                )
                (directory / "diagram.mmd").write_text(text, encoding="utf-8")
                args.extend(
                    ["-p", "chrome.json", "-i", "diagram.mmd", "-o", "diagram.svg"]
                )

            process = subprocess.run(
                args,
                check=False,
                cwd=directory,
                env=env,
                timeout=30,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            if tool == "markdownlint-cli2":
                return markdownlint.diagnose(
                    directory, text, process.returncode, warnings
                )
            if process.returncode:
                return "nonzero_exit" if process.returncode == 1 else "launch_failed"
            if tool == "mmdc" and not _valid_svg(directory / "diagram.svg"):
                return "invalid_svg"
            return "passed"
    except subprocess.TimeoutExpired:
        return "timeout"
    except FileNotFoundError:
        return "missing_dependency"
    except (OSError, RuntimeError):
        return "launch_failed"


def _diagnose(
    key: str, tool: str, text: str, tools: SyntaxTools, warnings: list[dict]
) -> str:
    outcome = _check(tool, text, tools, warnings)
    if outcome in {"nonzero_exit", "warnings_only"}:
        # A wrapper that always exits 1 is not evidence of a document violation.
        if text == _CONTROLS[key]:
            return "launch_failed"
        control = _check(tool, _CONTROLS[key], tools)
        if control in {"nonzero_exit", "warnings_only"}:
            return "launch_failed"
        if control != "passed":
            return control
        if outcome == "nonzero_exit":
            return "document_violation"
        outcome = "passed"
    if outcome == "passed" and key == "markdownlint":
        # A no-op CLI must not pass the known-bad Markdown control.
        probe = _check(tool, "#Missing space\n", tools)
        if probe != "nonzero_exit":
            return "invalid_control" if probe in {"passed", "warnings_only"} else probe
    return outcome


def check_syntax(
    markdown: str,
    diagram: str | None,
    tools: SyntaxTools = SyntaxTools(),
    reasons: dict[str, str] | None = None,
) -> SyntaxResult:
    statuses = SyntaxResult()
    for key, tool, text in (
        ("markdownlint", "markdownlint-cli2", markdown),
        ("mermaid", "mmdc", diagram),
    ):
        if text is None:
            statuses[key] = "not_applicable"
            continue
        outcome = _diagnose(key, tool, text, tools, statuses.warnings)
        if outcome == "passed":
            statuses[key] = "passed"
            continue
        if reasons is not None:
            reasons[key] = outcome
        statuses[key] = (
            "failed"
            if outcome in {"document_violation", "invalid_svg"}
            else "unavailable"
        )
    return statuses


def doctor(tools: SyntaxTools) -> dict:
    reasons = {}
    statuses = check_syntax(
        _CONTROLS["markdownlint"], _CONTROLS["mermaid"], tools, reasons
    )
    return {"ok": not reasons, "syntax": statuses, "reasons": reasons}
