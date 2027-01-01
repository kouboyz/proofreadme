"""Plan Markdown insertions without evaluating template code."""

import hashlib
import re
from collections import Counter
from dataclasses import dataclass
from io import StringIO
from pathlib import Path

from markdown_it import MarkdownIt
from pydantic import Field, SerializeAsAny

from ..models import Record
from .contract import Audit
from .flow import LABELS, Passage
from .render import HEADINGS, bodies, wrap_overview

TARGETS = {label: key for key, label in (HEADINGS | LABELS).items()}
VARIABLE = re.compile(r"\{\{\s*([a-z_]+)\s*\}\}")


class Slot(Record):
    line: int
    end: int
    target: str | None
    status: str
    evidence: list[str] = Field(default_factory=list, exclude_if=lambda x: not x)
    explicit: bool = False
    heading: str = Field(default="", exclude=True)


class Preview(Record):
    template_version: str = "markdown-1"
    template_id: str
    slots: list[Slot]
    selection: SerializeAsAny[Audit]
    ai: dict | None = Field(default=None, exclude_if=lambda x: x is None)
    plan: dict | None = Field(default=None, exclude_if=lambda x: x is None)

    method: str = "fixed"
    proposal: dict | None = None
    rejected: list[dict] = Field(default_factory=list)

    @property
    def missing(self):
        if self.template_id in {"ja-1", "ja-2"}:
            return self.selection.missing
        return [s.line for s in self.slots if s.status not in ("filled", "handwritten")]


@dataclass
class Template:
    id: str
    lines: list[str]
    slots: list[Slot]


def plan(path: Path) -> Template:
    if any(p.is_symlink() for p in (path, *path.absolute().parents)):
        raise ValueError("unsafe template path")
    info = path.stat()
    if not path.is_file() or info.st_nlink != 1 or info.st_size > 256 * 1024:
        raise ValueError("invalid template")
    raw = path.read_bytes()
    source = raw.decode()
    # Parse only block boundaries. Copy the original lines to preserve endings
    # and spacing, including literal examples nested under lists and quotes.
    lines = StringIO(source, newline="").readlines()
    tokens = MarkdownIt("commonmark").disable("inline").parse(source)
    headings = []
    slots = []
    for index, token in enumerate(tokens):
        if token.level != 0 or not token.map:
            continue
        start, end = token.map
        if token.type == "heading_open" and token.markup.startswith("#"):
            headings.append((start + 1, len(token.markup), tokens[index + 1].content))
        if token.type != "paragraph_open":
            continue
        for pos in range(start, end):
            text = lines[pos].strip()
            if "{{" not in text and "{%" not in text:
                continue
            var = VARIABLE.fullmatch(text)
            target = var[1] if var and var[1] in TARGETS.values() else None
            slots.append(
                Slot(
                    line=pos + 1,
                    end=pos + 1,
                    target=target,
                    explicit=True,
                    status="ready" if target else "invalid_variable",
                )
            )
    if len(headings) + len(slots) > 256:
        raise ValueError("too many insertions")
    names = Counter(name for _, _, name in headings)
    for index, (start, level, name) in enumerate(headings):
        end = headings[index + 1][0] - 1 if index + 1 < len(headings) else len(lines)
        target = TARGETS.get(name)
        if any(line.strip() for line in lines[start:end]) or (
            level == 1 and index == 0 and not target
        ):
            status = "handwritten"
        elif names[name] > 1:
            status = "duplicate"
        elif target:
            status = "ready"
        elif sum(label in name for label in TARGETS) > 1:
            status = "ambiguous"
        else:
            status = "unknown"
        slots.append(
            Slot(line=start, end=end, target=target, status=status, heading=name)
        )
    return Template(
        hashlib.sha256(raw).hexdigest(), lines, sorted(slots, key=lambda s: s.line)
    )


def custom(
    store,
    audit: Audit,
    template: Template,
    flow: dict[str, Passage] | None = None,
    *,
    overrides: dict[str, Passage] | None = None,
    aliases: dict[str, str] | None = None,
) -> tuple[Preview, dict[str, str]]:
    sections, images = bodies(store, audit, standalone=True)
    slots = [s.model_copy() for s in template.slots]
    lines = template.lines.copy()
    files = {}
    for slot in slots:
        if slot.status in ("handwritten", "invalid_variable"):
            continue
        body = "未確認"
        if aliases and slot.status == "unknown" and slot.heading in aliases:
            slot.target = aliases[slot.heading]
            slot.status = "missing"
        if overrides and str(slot.line) in overrides:
            entry = overrides[str(slot.line)]
            slot.evidence = entry.ids
            slot.status = "filled"
            body = entry.text
        elif slot.status == "ready" and slot.target in LABELS:
            if flow and slot.target in flow:
                entry = flow[slot.target]
                slot.evidence = entry.ids
                body = entry.text
                slot.status = "filled"
            else:
                slot.status = "missing"
        elif slot.status == "ready":
            body = sections[slot.target]
            slot.status = "missing" if slot.target in audit.missing else "filled"
            if slot.target == "badges":
                files.update(images)
        if slot.target in LABELS or slot.target == "overview":
            body = wrap_overview(body)
        i = slot.line - 1
        ending = lines[i][len(lines[i].rstrip("\r\n")) :]
        newline = ending or "\n"
        body = body.replace("\n", newline)
        if slot.explicit:
            lines[i] = body + ending
        else:
            lines[i] = lines[i].rstrip("\r\n") + newline * 2 + body + newline
            if slot.end == slot.line and slot.end < len(lines):
                lines[i] += newline
    files["README.md"] = "".join(lines)
    return Preview(template_id=template.id, slots=slots, selection=audit), files
