"""Locate evidence independently of both the extractor and the scoring oracle."""

import json

from tree_sitter import Parser

from .analysis.java import JAVA
from .analysis.records import parse_xml


def locations(file: str, content: str) -> set[tuple[int | None, str]]:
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
                    result.add((name.start_point.row + 1, name.text.decode()))
            elif node.type == "string_literal":
                result.add((node.start_point.row + 1, node.text.decode()[1:-1]))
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
                        )
                    )
                continue
            nodes.extend(node.named_children)
        return result
    if file.endswith(".xml"):
        xml = parse_xml(content)
        return {
            (None, symbol)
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
        return {(None, data.get("run_id", "argv"))}
    return set()
