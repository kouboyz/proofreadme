"""Resolve framework names against the scoped Java declarations in a snapshot."""

from collections import defaultdict
from dataclasses import dataclass, field

from tree_sitter import Node, Parser

from .evidence import Collector, SourceFile, Usage
from .maven import LocalDependencies
from .scanner import Snapshot

type Reference = tuple[SourceFile, str, int]
type Scope = tuple[str, Usage]

TYPES = {
    "class_declaration": "class",
    "interface_declaration": "interface",
    "record_declaration": "record",
}
TYPE_DECLARATIONS = {*TYPES, "annotation_type_declaration", "enum_declaration"}
REST = "jakarta.ws.rs."
MVC = "org.springframework.web.bind.annotation."
VERBS = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}
MAPPINGS = {
    MVC + v.title() + "Mapping": v for v in ("GET", "POST", "PUT", "PATCH", "DELETE")
}
MAPPINGS[MVC + "RequestMapping"] = ""
BEAN = "org.springframework.context.annotation.Bean"
FRAMEWORK_TYPES = {
    "Bean",
    "Path",
    "RequestMethod",
    *VERBS,
    *(key.removeprefix(MVC) for key in MAPPINGS),
}


def text(node: Node | None) -> str:
    return node.text.decode() if node is not None else ""


def children(node: Node | None) -> list[Node]:
    return [c for c in node.named_children if not c.is_extra] if node else []


def qualified_name(node: Node) -> str:
    # Extract identifiers, never comments/whitespace inside a scoped name.
    pending = [node]
    names = []
    while pending:
        part = pending.pop()
        if part.type in {"identifier", "type_identifier"}:
            names.append(text(part))
        elif part.type not in {"type_arguments", "annotation", "marker_annotation"}:
            pending.extend(reversed(children(part)))
    return ".".join(names)


def modifiers(node: Node) -> list[Node]:
    for child in node.named_children:
        if child.type == "modifiers":
            return child.children
    return []


def line(node: Node) -> int:
    return node.start_point.row + 1


def type_declarations(container: Node) -> dict[str, Node]:
    if container.type == "enum_body":
        for child in children(container):
            if child.type == "enum_body_declarations":
                return type_declarations(child)
    return {
        text(node.child_by_field_name("name")): node
        for node in children(container)
        if node.type in TYPE_DECLARATIONS
    }


def supertypes(node: Node) -> list[str]:
    bases = []
    for clause in children(node):
        if clause.type == "superclass":
            bases.append(qualified_name(clause))
        elif clause.type in {"extends_interfaces", "super_interfaces"}:
            for group in children(clause):
                bases.extend(qualified_name(t) for t in children(group))
    return bases


@dataclass
class SourceType:
    package: str
    members: set[str]
    package_members: set[str]
    bases: list[str]
    imports: dict[str, str]
    stars: set[str]


@dataclass
class Unit:
    source: SourceFile
    out: Collector
    package: str
    local: set[str]
    types: dict[str, dict[Scope, SourceType]]
    scopes: set[Scope]
    imports: dict[str, str] = field(default_factory=dict)
    stars: set[str] = field(default_factory=set)
    static_stars: set[str] = field(default_factory=set)
    static_imports: dict[str, str] = field(default_factory=dict)

    def declared(self, name: str) -> bool:
        return name in self.types and not self.scopes.isdisjoint(self.types[name])

    def base_names(self, current: str, declaration: SourceType, base: str) -> list[str]:
        # Member types of the enclosing declarations precede imports.
        enclosing = []
        prefix = current.rpartition(".")[0]
        while len(prefix) > len(declaration.package):
            if self.declared(prefix + "." + base):
                return [*enclosing, prefix + "." + base]
            # An enclosing type may inherit this name. Keep ordinary lookup
            # as a candidate until the enclosing type's bases are traversed.
            if any(t.bases for t in self.types.get(prefix, {}).values()):
                enclosing.append(prefix + "." + base)
            prefix = prefix.rpartition(".")[0]
        first, dot, rest = base.partition(".")
        if first in declaration.imports:
            return [*enclosing, declaration.imports[first] + dot + rest]
        if self.declared(declaration.package + first):
            return [*enclosing, declaration.package + base]
        if self.declared(base):
            return [*enclosing, base]
        candidates = [
            star + "." + base
            for star in declaration.stars
            if self.declared(star + "." + first)
        ]
        return enclosing + (candidates or [base])

    def inherited(self, owner: str) -> set[str]:
        """Find potentially shadowing member types in local base declarations."""
        names = set()
        pending = [owner]
        seen = set()
        while pending:
            current = pending.pop()
            if current in seen or len(current) > 512:
                continue
            seen.add(current)
            # A nested base may itself be inherited. In Child.Base, look
            # for Base on Child's parents without importing their other members.
            prefix = current
            while prefix and not self.declared(prefix):
                prefix = prefix.rpartition(".")[0]
            suffix = current[len(prefix) :]
            for scope, base_type in self.types.get(prefix, {}).items():
                if scope not in self.scopes:
                    continue
                if current != owner and not suffix:
                    names.update(base_type.members)
                    if base_type.package == self.package:
                        names.update(base_type.package_members)
                for base in base_type.bases:
                    pending.extend(
                        candidate + suffix
                        for candidate in self.base_names(prefix, base_type, base)
                    )
        return names

    def static_conflict(self, name: str, owners: set[str]) -> bool:
        # A static import can bring a nested type into scope. If we only
        # know the external owner by name, its members are not available.
        for owner in owners:
            if not self.declared(owner):
                return True
            for scope, declaration in self.types[owner].items():
                if scope in self.scopes and (
                    declaration.bases
                    or name in declaration.members
                    or (
                        self.package == declaration.package
                        and name in declaration.package_members
                    )
                ):
                    return True
        return False

    def qualify(self, name: str) -> str:
        # JLS 6.4.1, 7.5. A member type can shadow even a single import.
        # A single import wins over a package peer in *another* unit.
        tracked = name in FRAMEWORK_TYPES
        if "." in name:
            if name != BEAN and not name.startswith((MVC, REST)):
                return name
            first = name.partition(".")[0]
            if (
                first in self.local
                or first in self.imports
                or self.declared(self.package + first)
            ):
                return ""
            resolved = name
        elif tracked and (
            name in self.local
            or (
                name in self.static_imports
                and self.static_conflict(
                    name, {self.static_imports[name].rpartition(".")[0]}
                )
            )
        ):
            return ""
        elif name in self.imports:
            resolved = self.imports[name]
        elif len(self.stars) == 1:
            if tracked and (
                self.declared(self.package + name)
                or self.static_conflict(name, self.static_stars)
            ):
                return ""
            resolved = next(iter(self.stars)) + "." + name
        else:
            return ""
        # A source declaration under the framework's own name is not proof
        # that the external framework annotation is in use.
        if (resolved == BEAN or resolved.startswith((MVC, REST))) and self.declared(
            resolved
        ):
            return ""
        return resolved

    def annotations(self, node: Node) -> tuple[dict[str, Node], bool]:
        annotations = {}
        unresolved = False
        for mod in modifiers(node):
            if mod.type not in {"annotation", "marker_annotation"}:
                continue
            name = qualified_name(mod.child_by_field_name("name"))
            resolved = self.qualify(name)
            simple = name.rpartition(".")[2]
            if not resolved and (
                simple in VERBS or simple == "Path" or simple.endswith("Mapping")
            ):
                unresolved = True
                self.out.issue(self.source.file, "unresolved_annotation", line(mod))
            elif (
                not resolved
                and simple == "Bean"
                and (
                    name == BEAN
                    or self.imports.get(name) == BEAN
                    or BEAN.rpartition(".")[0] in self.stars
                )
            ):
                self.out.issue(self.source.file, "unresolved_annotation", line(mod))
            if resolved:
                annotations[resolved] = mod
        return annotations, unresolved


def read_imports(unit: Unit, root: Node, references: list[Reference]) -> None:
    for node in children(root):
        if node.type != "import_declaration":
            continue
        parts = children(node)
        name = qualified_name(parts[0])
        static = any(n.type == "static" for n in node.children)
        if parts[-1].type == "asterisk":
            if static:
                unit.static_stars.add(name)
            else:
                unit.stars.add(name)
            continue
        simple = name.rpartition(".")[2]
        imports = unit.static_imports if static else unit.imports
        imports[simple] = name if imports.get(simple, name) == name else ""
        if not static:
            references.append((unit.source, name, line(parts[0])))


def index_types(unit: Unit, root: Node) -> None:
    # Nested types can be named as bases, but are never public API facts.
    scope = (unit.source.module, unit.source.usage)
    imports = unit.static_imports | unit.imports
    stars = unit.static_stars | unit.stars
    pending = [(unit.package, root)]
    while pending:
        prefix, container = pending.pop()
        for name, node in type_declarations(container).items():
            owner = prefix + name
            if len(owner) > 512:
                unit.out.issue(unit.source.file, "unsafe_value", line(node))
                continue
            body = node.child_by_field_name("body")
            members, package_members = set(), set()
            nested = type_declarations(body)
            if nested:
                pending.append((owner + ".", body))
            for member, child in nested.items():
                access = {m.type for m in modifiers(child)}
                if "private" in access:
                    continue
                if node.type == "interface_declaration" or access & {
                    "public",
                    "protected",
                }:
                    members.add(member)
                else:
                    package_members.add(member)
            unit.types[owner][scope] = SourceType(
                unit.package, members, package_members, supertypes(node), imports, stars
            )


def source_scopes(
    dependencies: LocalDependencies, scopes: set[Scope]
) -> dict[Scope, set[Scope]]:
    # Follow known local edges only for possible name conflicts. Do not
    # publish inherited or transitive dependencies as new declarations.
    visible = {}
    for scope in scopes:
        module, usage = scope
        visible[scope] = {scope}
        if usage not in {"production", "test"}:
            continue
        visible[scope].add((module, "production"))
        pending = [(module, True, frozenset())]
        seen = {}
        while pending:
            current, direct, excluded = pending.pop()
            previous = seen.get((current, direct))
            if previous is not None:
                # Only exclusions shared by every route can rule out a type.
                # Revisit when a less restricted route becomes available.
                excluded = previous & excluded
                if excluded == previous:
                    continue
            seen[current, direct] = excluded
            for edge in dependencies.get(current, []):
                if edge.ga in excluded or (edge.optional and not direct):
                    continue
                if edge.scope == "compile" or (
                    direct and (edge.scope == "provided" or usage == "test")
                ):
                    visible[scope].add((edge.target, "production"))
                    pending.append((edge.target, False, excluded | edge.exclusions))
    return visible


def index_units(
    snapshot: Snapshot, out: Collector, parser: Parser, dependencies: LocalDependencies
) -> tuple[list[Unit], list[Reference]]:
    references = []
    sources = [
        s
        for s in snapshot.files.values()
        if s.language == "Java" and s.file in snapshot.contents
    ]
    visible = source_scopes(dependencies, {(s.module, s.usage) for s in sources})

    # Index non-public declarations too, before resolving any wildcard.
    # Store names only so we can release each syntax tree after indexing.
    types: dict[str, dict[Scope, SourceType]] = defaultdict(dict)
    units = []
    for source in sources:
        path = source.file
        root = parser.parse(snapshot.contents[path].encode()).root_node
        if root.has_error:
            out.issue(path, "invalid_java")
            continue
        package = ""
        for node in children(root):
            if node.type == "package_declaration":
                package = qualified_name(children(node)[-1]) + "."
                break
        scope = (source.module, source.usage)
        declared = type_declarations(root)
        unit = Unit(source, out, package, set(declared), types, visible[scope])
        read_imports(unit, root, references)
        index_types(unit, root)
        units.append(unit)

    return units, references
