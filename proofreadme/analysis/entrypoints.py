"""Evidence for direct, intramodule static calls from a production Java main."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Self

from pydantic import Field, model_validator
from tree_sitter import Node, Parser

from ..models import Record, Text, require_unique
from .safety import safe

if TYPE_CHECKING:
    from .evidence import Collector, Evidence, Fact, SourceFile
    from .java_names import Unit
    from .scanner import Snapshot


_PLATFORM_LEAVES = frozenset(
    {"Object", "java.lang.Object", "Runnable", "java.lang.Runnable"}
)


def _owner(name: str) -> bool:
    return safe(name) and bool(
        re.fullmatch(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*", name, re.ASCII)
    )


def _file(path: str) -> bool:
    return safe(path) and bool(re.fullmatch(r"(?:\w[\w.-]*/)*\w[\w.-]*\.java", path))


class Call(Record):
    owner: Text
    method: Text
    file: Text
    line: int = Field(ge=1)
    call_line: int = Field(ge=1)


class Transfer(Record):
    """Indexes in calls and argument lists are zero-based. Lines start at one."""

    source: int = Field(ge=0)
    target: int = Field(ge=0)
    argument: int = Field(ge=0)
    line: int = Field(ge=1)


class Entry(Record):
    id: str = Field(pattern=r"^a_[a-f0-9]{64}$")
    fact_id: Text
    evidence_id: Text
    module: Text
    file: Text
    owner: Text
    line: int = Field(ge=1)
    calls: list[Call]
    transfers: list[Transfer]

    @model_validator(mode="after")
    def valid(self) -> Self:
        from .evidence import digest

        if self.id != "a_" + digest(self.model_dump(exclude={"id"})):
            raise ValueError("invalid entry ID")
        if not _file(self.file) or not _owner(self.owner):
            raise ValueError("invalid main source")
        for call in self.calls:
            if not (
                _file(call.file)
                and _owner(call.owner)
                and _owner(call.method)
                and "." not in call.method
                and call.call_line >= self.line
            ):
                raise ValueError("invalid call source")
        arguments = set()
        for edge in self.transfers:
            if (
                not edge.source < edge.target < len(self.calls)
                or edge.line < self.calls[edge.target].call_line
                or (edge.target, edge.argument) in arguments
            ):
                raise ValueError("invalid argument source")
            arguments.add((edge.target, edge.argument))
        return self


def validate_entries(
    entries: list[Entry],
    files: list[SourceFile],
    facts: list[Fact],
    evidence: list[Evidence],
) -> None:
    """Validate references in saved evidence. Verification also replays the source."""
    if not entries:
        return
    require_unique([e.fact_id for e in entries])
    sources = {
        f.file: f.module
        for f in files
        if f.language == "Java" and f.usage == "production"
    }
    refs = {e.id: e for e in evidence}
    classes = {f.id: f for f in facts if _public_class(f)}
    for entry in entries:
        Entry.model_validate(entry.model_dump())
        fact = classes.get(entry.fact_id)
        ref = refs.get(entry.evidence_id)
        if not (
            fact
            and ref
            and fact.evidence_id == ref.id
            and ref.extractor == "java"
            and ref.file == entry.file
            and fact.module == entry.module
            and fact.object == entry.owner
            and ref.line
            and ref.line <= entry.line
            and sources.get(entry.file) == entry.module
            and all(sources.get(c.file) == entry.module for c in entry.calls)
        ):
            raise ValueError("unbound Java entry")


def _public_class(fact: Fact) -> bool:
    return (
        fact.fact_type == "java_type"
        and fact.usage == "production"
        and fact.relation == "declares_class"
    )


@dataclass(frozen=True)
class _Method:
    file: str
    line: int
    access: str
    params: tuple[str, ...]
    result: str


def _type(node: Node, unit: Unit) -> str:
    from .java_names import text
    from .main_flow import STRING, jdk

    if node.child_by_field_name("dimensions"):
        return ""
    typ = node.child_by_field_name("type")
    name = text(typ)
    if name == "var" and node.type == "local_variable_declaration":
        return name
    if name in {
        "boolean",
        "byte",
        "short",
        "int",
        "long",
        "float",
        "double",
        "char",
        "void",
    }:
        return name
    if (
        typ
        and typ.type == "array_type"
        and text(typ.child_by_field_name("dimensions")) == "[]"
    ):
        element = text(typ.child_by_field_name("element"))
        return "String[]" if jdk(unit, element, STRING) else ""
    return "String" if jdk(unit, name, STRING) else ""


def _mods(node: Node) -> set[str]:
    from .java_names import modifiers

    return {m.type for m in modifiers(node)}


def _methods(node: Node, methods: list[Node], unit: Unit) -> dict[str, _Method]:
    """Only index call targets when no inherited overload can compete."""
    from .java_names import children, line, supertypes
    from .main_flow import name, unique_method

    if supertypes(node):
        return {}
    path = unit.source.file
    groups = {}
    for child in methods:
        groups.setdefault(name(child), []).append(child)
    found = {}
    for label, group in groups.items():
        method = unique_method(group, label)
        if not method or not method.child_by_field_name("body") or not _owner(label):
            continue
        params = children(method.child_by_field_name("parameters"))
        if any(p.type != "formal_parameter" for p in params):
            continue
        result = _type(method, unit)
        signature = tuple(_type(p, unit) for p in params)
        if not result or not all(signature):
            continue
        mods = _mods(method)
        access = "private" if "private" in mods else "package"
        if "public" in mods and "public" in _mods(node):
            access = "public"
        found[label] = _Method(
            path,
            line(method.child_by_field_name("name")),
            access,
            signature,
            result,
        )
    return found


class EntryIndex:
    """Reuse the Java name index and retain signatures, never entire source trees."""

    def __init__(self, snapshot: Snapshot, units: list[Unit]):
        self.snapshot = snapshot
        valid = {u.source.file for u in units}
        self.missing = {
            (s.module, s.usage)
            for s in snapshot.files.values()
            if s.usage == "production" and s.language == "Java" and s.file not in valid
        }
        self.tables = {
            unit.source.module: {}
            for unit in units
            if unit.source.usage == "production"
            and re.search(r"\bmain\b", snapshot.contents[unit.source.file])
        }
        self.mains = {}

    def collect(self, unit: Unit, root: Node) -> None:
        from .java_names import (
            children,
            type_declarations,
            type_entries,
            type_parameters,
        )
        from .main_flow import name

        src = unit.source
        if (
            src.module not in self.tables
            or src.usage != "production"
            or not _file(src.file)
            or unit.incomplete_scope
            or not unit.scopes.isdisjoint(self.missing)
            or {"String", "java"} & self.snapshot.uncertain_java_names
            or {"java.lang.String", unit.package + "String", unit.package + "java"}
            & self.snapshot.withheld_public_types
            or unit.static_stars
            or unit.stars - {"java.io", "java.util", "java.nio.file", "java.lang"}
        ):
            return
        table = self.tables[src.module]
        for simple, cls in type_entries(root):
            owner = unit.package + simple
            if (
                cls.type != "class_declaration"
                or not _owner(owner)
                or owner in self.snapshot.withheld_public_types
                or simple in self.snapshot.uncertain_java_names
                or sum(scope in unit.scopes for scope, _ in unit.types[owner]) != 1
            ):
                continue
            body = cls.child_by_field_name("body")
            declarations = [m for m in children(body) if m.type == "method_declaration"]
            member = replace(
                unit,
                local=unit.local
                | type_declarations(body).keys()
                | type_parameters(cls),
            )
            methods = _methods(cls, declarations, member)
            if methods:
                table[owner] = methods
            if "public" in _mods(cls) and any(name(m) == "main" for m in declarations):
                inherited = unit.inherited(owner, known_leaves=_PLATFORM_LEAVES)
                # An unknown base can supply a member type String. A qualified
                # java.lang.String still needs a verified, unshadowed prefix.
                if not inherited.complete:
                    inherited.names.add("String")
                self.mains[src.file, owner] = replace(
                    member, local=member.local | inherited.names
                )

    def emit(self, out: Collector, parser: Parser) -> None:
        from .java_names import type_declarations

        if not self.mains:
            return
        # Group by file so even a compilation unit with many top-level main
        # declarations is parsed only once after all targets have been indexed.
        groups = {}
        for fact in out.facts.values():
            if _public_class(fact):
                ref = out.evidence[fact.evidence_id]
                unit = self.mains.get((ref.file, fact.object))
                if unit is not None:
                    groups.setdefault(ref.file, []).append((fact, ref, unit))
        for path, items in groups.items():
            root = parser.parse(self.snapshot.contents[path].encode()).root_node
            classes = type_declarations(root)
            for fact, ref, unit in items:
                cls = classes[ref.symbol]
                entry = _entry(fact, ref, cls, self.tables[fact.module], unit)
                if entry:
                    out.entries.append(entry)


def _entry(
    fact: Fact, ref: Evidence, cls: Node, table: dict, unit: Unit
) -> Entry | None:
    from .evidence import digest
    from .java_names import (
        children,
        line,
        supertypes,
        type_declarations,
        type_parameters,
    )
    from .main_flow import declared_main, name

    body = cls.child_by_field_name("body")
    members = children(body)
    signature = declared_main(
        unit, [m for m in members if m.type == "method_declaration"]
    )
    if not signature:
        return None
    main, param = signature
    hidden = type_parameters(cls) | type_declarations(body).keys()
    hidden.add(param)
    hidden.update(
        name(d)
        for f in members
        if f.type == "field_declaration"
        for d in f.children_by_field_name("declarator")
    )

    # A base can add an overload or shadow a receiver with a field. Its
    # absence from the call table does not invalidate an explicit main.
    calls, transfers = [], []
    if not supertypes(cls):
        calls, transfers = _calls(main, fact.object, table, unit, hidden, param)
    # A Path local may stop our simple type resolver. The more specialized
    # Java file-flow analysis already traced the exact private transformation.
    if ref.main_flow and not calls:
        transform = ref.main_flow.transform
        calls.append(
            Call(
                owner=fact.object,
                method=transform.method,
                file=ref.file,
                line=transform.declaration_line,
                call_line=transform.call_line,
            )
        )
    data = {
        "fact_id": fact.id,
        "evidence_id": ref.id,
        "module": fact.module,
        "file": ref.file,
        "owner": fact.object,
        "line": line(main.child_by_field_name("name")),
        "calls": [call.model_dump() for call in calls],
        "transfers": [edge.model_dump() for edge in transfers],
    }
    return Entry(id="a_" + digest(data), **data)


def _calls(
    main: Node,
    owner: str,
    table: dict,
    unit: Unit,
    hidden: set[str],
    param: str,
) -> tuple[list[Call], list[Transfer]]:
    from .java_names import children, line, text
    from .main_flow import args, name, receiver

    package = owner.rpartition(".")[0]
    calls, transfers = [], []
    # Uninitialized, reassigned or unrecognized expressions cannot establish a transfer.
    values = {param: ("String[]", None)}

    def follow(expr: Node, depth: int = 0) -> tuple[str, int | None]:
        if expr.type == "identifier":
            return values.get(text(expr), ("", None))
        if expr.type == "string_literal":
            return "String", None
        if (
            expr.type == "array_access"
            and text(expr.child_by_field_name("array")) == param
        ):
            return "String", None
        if expr.type != "method_invocation" or depth >= 16:
            return "", None
        actual = args(expr)
        inputs = [follow(arg, depth + 1) for arg in actual]
        obj = receiver(expr)
        if (
            obj in hidden
            or obj in unit.static_imports
            or (obj and not obj.isidentifier())
        ):
            return "", None
        target = unit.imports.get(obj, unit.package + obj) if obj else owner
        method = table.get(target, {}).get(name(expr))
        if (
            not method
            or any(not typ for typ, _ in inputs)
            or method.params != tuple(typ for typ, _ in inputs)
        ):
            return "", None
        if method.access == "private" and owner != target:
            return "", None
        if method.access != "public" and target.rpartition(".")[0] != package:
            return "", None
        index = len(calls)
        calls.append(
            Call(
                owner=target,
                method=name(expr),
                file=method.file,
                line=method.line,
                call_line=line(expr.child_by_field_name("name")),
            )
        )
        for pos, (_, source) in enumerate(inputs):
            if source is not None:
                transfers.append(
                    Transfer(
                        source=source,
                        target=index,
                        argument=pos,
                        line=line(actual[pos]),
                    )
                )
        return ("", None) if method.result == "void" else (method.result, index)

    for stmt in children(main.child_by_field_name("body")):
        pending = [stmt]
        while pending:
            current = pending.pop()
            if current.type in {"assignment_expression", "update_expression"}:
                return calls, transfers
            pending.extend(children(current))
        if (
            stmt.type == "local_variable_declaration"
            and len(stmt.children_by_field_name("declarator")) == 1
        ):
            decl = stmt.child_by_field_name("declarator")
            expr = decl.child_by_field_name("value")
            if not expr or name(decl) in values:
                break
            hidden.add(name(decl))
            actual, source = follow(expr)
            declared = _type(stmt, unit)
            if decl.child_by_field_name("dimensions") or not declared:
                break
            if declared != "var" and actual and actual != declared:
                break
            values[name(decl)] = (actual if declared == "var" else declared, source)
        elif stmt.type == "expression_statement" and len(children(stmt)) == 1:
            follow(children(stmt)[0])
        else:
            break
    return calls, transfers
