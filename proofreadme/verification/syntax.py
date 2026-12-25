"""Run local syntax tools only on already checked, canonical generated content."""

import json
import os
import subprocess
from pathlib import Path
from shutil import which
from tempfile import TemporaryDirectory

_BIN = Path(__file__).resolve().parents[2] / "reports/tools/node_modules/.bin"
_CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


def _check(tool: str, text: str) -> str:
    try:
        node = which("node")
        cli = _BIN / tool
        if not node or not Path(node).is_absolute() or not cli.is_file():
            return "unavailable"
        with TemporaryDirectory() as temp:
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
                if not chrome.is_absolute() or not chrome.is_file():
                    return "unavailable"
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
                return "failed"
            if tool == "mmdc":
                output = directory / "diagram.svg"
                # Mermaid can exit zero after rendering only a size warning.
                svg = output.read_bytes() if output.is_file() else b""
                if not svg or b"Maximum text size in diagram exceeded" in svg:
                    return "failed"
            return "passed"
    except (OSError, subprocess.TimeoutExpired):
        return "unavailable"


def check_syntax(markdown: str, diagram: str | None) -> dict[str, str]:
    return {
        "markdownlint": _check("markdownlint-cli2", markdown),
        "mermaid": "not_applicable" if diagram is None else _check("mmdc", diagram),
    }
