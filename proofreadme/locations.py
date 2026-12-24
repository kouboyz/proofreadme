"""Locate evidence independently of both the extractor and the scoring oracle."""

import json

from tree_sitter import Parser

from .analysis.evidence import Evidence, Fact
from .analysis.java import JAVA
from .analysis.records import parse_xml
from .analysis.scanner import Snapshot
from .maven_locations import project_locations

JAVA_NODES = {
    "declares_class": "class_declaration",
    "declares_record": "record_declaration",
    "declares_interface": "interface_declaration",
    "declares": "method_declaration",
    "imports": "import_declaration",
    "declares_job_bean": "method_declaration",
    "declares_step_bean": "method_declaration",
    "defines_job": "JobBuilder",
    "defines_step": "StepBuilder",
}


def locations(file: str, content: str) -> set[tuple[int | None, str, str | None]]:
    """Check physical locators independently of fact extraction and human IDs."""
    if file.endswith(".java"):
        result = set()
        nodes = [Parser(JAVA).parse(content.encode()).root_node]
        while nodes:
            node = nodes.pop()
            if node.type in {
                "class_declaration",
                "interface_declaration",
                "record_declaration",
                "method_declaration",
            }:
                name = node.child_by_field_name("name")
                if name:
                    result.add(
                        (name.start_point.row + 1, name.text.decode(), node.type)
                    )
            elif node.type == "object_creation_expression":
                # A Bean alias on the same line is not a builder name.
                args = node.child_by_field_name("arguments")
                typ = node.child_by_field_name("type")
                if args and typ:
                    first = next(
                        (c for c in args.named_children if not c.is_extra), None
                    )
                    if typ.type == "scoped_type_identifier":
                        typ = typ.named_children[-1]
                    if (
                        first
                        and first.type == "string_literal"
                        and typ.text in {b"JobBuilder", b"StepBuilder"}
                    ):
                        result.add(
                            (
                                first.start_point.row + 1,
                                first.text.decode()[1:-1],
                                typ.text.decode(),
                            )
                        )
            elif node.type == "import_declaration":
                parts = []
                stack = list(reversed(node.named_children))
                while stack:
                    piece = stack.pop()
                    if piece.type == "identifier":
                        parts.append(piece)
                    elif not piece.is_extra:
                        stack.extend(reversed(piece.named_children))
                if parts:
                    result.add(
                        (
                            parts[0].start_point.row + 1,
                            ".".join(p.text.decode() for p in parts),
                            node.type,
                        )
                    )
                continue
            nodes.extend(node.named_children)
        return result
    if file.endswith(".xml") or file.startswith("maven:"):
        xml = parse_xml(content)
        return {
            (None, symbol, None)
            for n in xml.iter()
            for symbol in (
                n.tag.rsplit("}", 1)[-1],
                (n.text or "").strip(),
                n.get("id", ""),
            )
            if symbol
        }
    if file == "ci.json":
        data = json.loads(content)
        return {(None, data.get("run_id", "argv"), None)}
    return set()


class Locations:
    """Check a physical locator in one snapshot, independent of claim scoring."""

    def __init__(self, snapshot: Snapshot):
        self.contents = snapshot.contents | snapshot.parent_contents
        self.projects = project_locations(snapshot)
        self.positions = {}

    def contains(self, fact: Fact, ref: Evidence) -> bool:
        if ref.file not in self.contents:
            return False
        if fact.fact_type in {"project", "parent"}:
            declaration = self.projects.get(fact.module)
            if not declaration or ref.file != declaration.source.file:
                return False
            target = declaration if fact.fact_type == "project" else declaration.parent
            return (
                target is not None
                and ref.line is None
                and ref.symbol == target.gav.split(":")[1]
            )
        if ref.file not in self.positions:
            self.positions[ref.file] = locations(ref.file, self.contents[ref.file])
        node = JAVA_NODES.get(fact.relation) if ref.extractor == "java" else None
        return (ref.line, ref.symbol, node) in self.positions[ref.file]
