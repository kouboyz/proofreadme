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


def _check(tool: str, text: str, tools: SyntaxTools) -> str:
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
                (directory / ".markdownlint-cli2.jsonc").write_text(
                    '{"noInlineConfig":true}', encoding="utf-8"
                )
                (directory / "README.md").write_text(text, encoding="utf-8")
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


def _diagnose(key: str, tool: str, text: str, tools: SyntaxTools) -> str:
    outcome = _check(tool, text, tools)
    if outcome == "passed" and key == "markdownlint":
        # A no-op CLI (including an empty JS file) can exit 0 on every input.
        probe = _check(tool, "#Missing space\n", tools)
        if probe != "nonzero_exit":
            return "invalid_control" if probe == "passed" else probe
    if outcome != "nonzero_exit":
        return outcome
    # A wrapper that always exits 1 is not evidence of a document violation.
    if text != _CONTROLS[key]:
        outcome = _check(tool, _CONTROLS[key], tools)
    if outcome == "passed":
        return "document_violation"
    return "launch_failed" if outcome == "nonzero_exit" else outcome


def check_syntax(
    markdown: str,
    diagram: str | None,
    tools: SyntaxTools = SyntaxTools(),
    reasons: dict[str, str] | None = None,
) -> dict[str, str]:
    statuses = {}
    for key, tool, text in (
        ("markdownlint", "markdownlint-cli2", markdown),
        ("mermaid", "mmdc", diagram),
    ):
        if text is None:
            statuses[key] = "not_applicable"
            continue
        outcome = _diagnose(key, tool, text, tools)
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
