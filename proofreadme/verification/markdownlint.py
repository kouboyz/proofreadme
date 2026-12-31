"""Exchange numeric findings with a trusted formatter in the isolated CLI directory."""

import json
import re
from pathlib import Path

_LIMIT = 80

# The CLI's default human-readable output can contain arbitrary document text.
# Select safe fields directly from the complete results instead. The formatter
# runs for clean documents too. It never loads code supplied by the repository.
_FORMATTER = """\
module.exports = ({ results }) => {
  const rows = results.map(({fileName, ruleNames, lineNumber, errorRange}) =>
    [fileName, ruleNames[0], lineNumber, ruleNames[0] === "MD013" ? errorRange : null]
  );
  require("node:fs").writeFileSync("lint.json", JSON.stringify([results.length, rows]),
    { flag: "wx" });
};
"""


def prepare(directory: Path, text: str) -> None:
    config = {
        "noInlineConfig": True,
        "config": {"MD013": {"line_length": _LIMIT}},
        "outputFormatters": [["./report.cjs"]],
    }
    (directory / ".markdownlint-cli2.jsonc").write_text(
        json.dumps(config), encoding="utf-8"
    )
    (directory / "report.cjs").write_text(_FORMATTER, encoding="utf-8")
    (directory / "README.md").write_text(text, encoding="utf-8")


def _parse(data: object, text: str, code: int) -> list[dict]:
    if not isinstance(data, list) or len(data) != 2:
        raise ValueError
    count, rows = data
    if (
        type(count) is not int
        or not isinstance(rows, list)
        or count != len(rows)
        or int(bool(count)) != code
    ):
        raise ValueError

    lines = re.split(r"\r\n?|\n", text.removeprefix("\ufeff"))
    warnings = {}
    for row in rows:
        if not isinstance(row, list) or len(row) != 4:
            raise ValueError
        source, rule, line, span = row
        if (
            source != "README.md"
            or not isinstance(rule, str)
            or not re.fullmatch(r"MD[0-9]{3}", rule)
            or type(line) is not int
            or not 1 <= line <= len(lines)
        ):
            raise ValueError
        if rule != "MD013":
            if span is not None:
                raise ValueError
            continue
        # markdownlint measures both the column and excess in JavaScript
        # UTF-16 code units. In particular, astral characters count twice.
        length = len(lines[line - 1].encode("utf-16-le")) // 2
        if (
            line in warnings
            or length <= _LIMIT
            or span != [_LIMIT + 1, length - _LIMIT]
            or any(type(n) is not int for n in span)
        ):
            raise ValueError
        warnings[line] = {"rule": rule, "line": line, "length": length, "limit": _LIMIT}
    return [warnings[line] for line in sorted(warnings)]


def diagnose(directory: Path, text: str, code: int, warnings: list[dict] | None) -> str:
    path = directory / "lint.json"
    if code not in (0, 1) or (code == 1 and not path.exists()):
        return "launch_failed"
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 8 * 1024 * 1024:
        return "invalid_report"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        found = _parse(data, text, code)
    except (ValueError, RecursionError):
        return "invalid_report"
    if warnings is not None:
        warnings.extend(found)
    if not code:
        return "passed"
    return "warnings_only" if len(found) == data[0] else "nonzero_exit"
