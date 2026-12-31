"""Resolve framework names against the scoped Java declarations in a snapshot."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import tree_sitter_java
from tree_sitter import Language, Node, Parser

from .evidence import Collector, SourceFile, Usage
from .maven import LocalDependencies
from .safety import MAX_VALUE

if TYPE_CHECKING:
    from .scanner import Snapshot

JAVA = Language(tree_sitter_java.language())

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
BATCH = "org.springframework.batch.core."
BATCH_RESULTS = {
    "Job": {BATCH + "Job", BATCH + "job.Job"},
    "Step": {BATCH + "Step", BATCH + "step.Step"},
}
BUILDERS = {
    "JobBuilder": BATCH + "job.builder.JobBuilder",
    "StepBuilder": BATCH + "step.builder.StepBuilder",
}
JOB_REPOSITORY = BATCH + "repository.JobRepository"
SPRING_BEAN_TYPES = {
    **BATCH_RESULTS,
    **{name: {target} for name, target in BUILDERS.items()},
    "JobRepository": {JOB_REPOSITORY},
    "Bean": {BEAN},
}
SPRING_NAMES = set().union(*SPRING_BEAN_TYPES.values())
BEAN_PACKAGES = {target.rpartition(".")[0] for target in SPRING_NAMES}
REPEAT_STATUS = "org.springframework.batch.repeat.RepeatStatus"
FRAMEWORK_TYPES = {
    *SPRING_BEAN_TYPES,
    "Path",
    "RequestMethod",
    *VERBS,
    *(key.removeprefix(MVC) for key in MAPPINGS),
}


def framework_name(name: str) -> bool:
    return name in SPRING_NAMES or name.startswith((MVC, REST))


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


def package_name(root: Node) -> str:
    for node in children(root):
        if node.type == "package_declaration":
            return qualified_name(children(node)[-1])
    return ""


def modifiers(node: Node) -> list[Node]:
    for child in node.named_children:
        if child.type == "modifiers":
            return child.children
    return []


def line(node: Node) -> int:
    return node.start_point.row + 1


def type_entries(container: Node) -> Iterator[tuple[str, Node]]:
    if container.type == "enum_body":
        for child in children(container):
            if child.type == "enum_body_declarations":
                yield from type_entries(child)
                return
    for node in children(container):
        if node.type in TYPE_DECLARATIONS:
            yield text(node.child_by_field_name("name")), node


def type_declarations(container: Node) -> dict[str, Node]:
    return dict(type_entries(container))


def type_parameters(node: Node) -> set[str]:
    return {
        text(name)
        for parameter in children(node.child_by_field_name("type_parameters"))
        for name in children(parameter)
        if name.type == "type_identifier"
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
class InheritedTypes:
    names: set[str] = field(default_factory=set)
    complete: bool = True


@dataclass
class Unit:
    source: SourceFile
    out: Collector
    package: str
    local: set[str]
    types: dict[str, list[tuple[Scope, SourceType]]]
    scopes: set[Scope]
    incomplete_scope: bool = False
    imports: dict[str, str] = field(default_factory=dict)
    stars: set[str] = field(default_factory=set)
    static_stars: set[str] = field(default_factory=set)
    static_imports: dict[str, str] = field(default_factory=dict)

    def declared(self, name: str) -> bool:
        return any(scope in self.scopes for scope, _ in self.types.get(name, ()))

    def has_bases(self, owner: str) -> bool:
        return any(
            declaration.bases
            for scope, declaration in self.types.get(owner, ())
            if scope in self.scopes
        )

    def base_names(self, current: str, declaration: SourceType, base: str) -> list[str]:
        # Member types of the enclosing declarations precede imports.
        enclosing = []
        prefix = current.rpartition(".")[0]
        while len(prefix) > len(declaration.package):
            if self.declared(prefix + "." + base):
                return [*enclosing, prefix + "." + base]
            # An enclosing type may inherit this name. Keep ordinary lookup
            # as a candidate until the enclosing type's bases are traversed.
            if self.has_bases(prefix):
                enclosing.append(prefix + "." + base)
            prefix = prefix.rpartition(".")[0]
        first, dot, rest = base.partition(".")
        if first in declaration.imports:
            return [*enclosing, declaration.imports[first] + dot + rest]
        if self.declared(declaration.package + first):
            return [*enclosing, declaration.package + base]
        if self.declared(base):
            return [*enclosing, base]
        # A wildcard owner may inherit the requested base (Alias.* -> Parent.Base).
        candidates = [
            star + "." + base
            for star in declaration.stars
            if self.declared(star + "." + first) or self.has_bases(star)
        ]
        return enclosing + (candidates or [base])

    def inherited(
        self, owner: str, *, known_leaves: frozenset[str] = frozenset()
    ) -> InheritedTypes:
        """Find potentially shadowing member types in local base declarations."""
        result = InheritedTypes()
        pending = [(owner, frozenset())]
        seen = set()
        while pending:
            current, expanding = pending.pop()
            if current in seen:
                continue
            if len(current) > MAX_VALUE:
                result.complete = False
                continue
            seen.add(current)
            # A nested base may itself be inherited. In Child.Base, look
            # for Base on Child's parents without importing their other members.
            prefix = current
            while prefix and not self.declared(prefix):
                prefix = prefix.rpartition(".")[0]
            suffix = current[len(prefix) :]
            # A caller can recognize a platform type without member types.
            # A visible source declaration always takes precedence.
            if not prefix and current in known_leaves:
                continue
            # Stop cyclic imports from extending an unresolved suffix forever.
            if not prefix or (suffix and prefix in expanding):
                result.complete = False
                continue
            expanding = expanding | {prefix} if suffix else frozenset()
            for scope, base_type in self.types.get(prefix, ()):
                if scope not in self.scopes:
                    continue
                if current != owner and not suffix:
                    result.names.update(base_type.members)
                    if base_type.package == self.package:
                        result.names.update(base_type.package_members)
                for base in base_type.bases:
                    pending.extend(
                        (candidate + suffix, expanding)
                        for candidate in self.base_names(prefix, base_type, base)
                    )
        return result

    def static_conflict(self, name: str, owners: set[str]) -> bool:
        # A static import can bring a nested type into scope. If we only
        # know the external owner by name, its members are not available.
        for owner in owners:
            if not self.declared(owner):
                return True
            for scope, declaration in self.types[owner]:
                if scope in self.scopes and (
                    name in declaration.members
                    or (
                        self.package == declaration.package
                        and name in declaration.package_members
                    )
                ):
                    return True
            if self.has_bases(owner):
                inherited = self.inherited(owner)
                if not inherited.complete or name in inherited.names:
                    return True
        return False

    def shadowed(self, name: str) -> bool:
        return name in self.local or (
            name in self.static_imports
            and self.static_conflict(
                name, {self.static_imports[name].rpartition(".")[0]}
            )
        )

    def wildcard_type(self, name: str) -> str:
        owners = self.static_stars
        # RepeatStatus.* imports constants. A source-defined RepeatStatus
        # still needs to be checked for shadowing member types.
        if name in SPRING_BEAN_TYPES and not self.declared(REPEAT_STATUS):
            owners = owners - {REPEAT_STATUS}
        if name in FRAMEWORK_TYPES and (
            self.declared(self.package + name) or self.static_conflict(name, owners)
        ):
            return ""
        if len(self.stars) == 1:
            return next(iter(self.stars)) + "." + name
        # The supported Spring packages export these names unambiguously.
        # Do not guess about an additional unknown wildcard.
        if self.stars <= BEAN_PACKAGES and not any(
            self.declared(pkg + "." + name) for pkg in self.stars
        ):
            # Both core.* and core.job.* can supply Job (likewise Step).
            targets = [
                t
                for t in SPRING_BEAN_TYPES.get(name, ())
                if t.rpartition(".")[0] in self.stars
            ]
            if len(targets) == 1:
                return targets[0]
        return ""

    def spring_candidate(self, name: str) -> bool:
        """An import or qualified use can signal intent even when shadowed."""
        simple = name.rpartition(".")[2]
        if simple not in SPRING_BEAN_TYPES:
            return False
        targets = SPRING_BEAN_TYPES[simple]
        if "." in name:
            return name in targets
        if name in self.imports:
            return not self.imports[name] or self.imports[name] in targets
        return any(t.rpartition(".")[0] in self.stars for t in targets)

    def possible_spring_type(self, name: str) -> bool:
        """An ambiguous wildcard can hide a competitor. A known local type cannot."""
        if "." in name:
            return self.qualify(name) in SPRING_NAMES
        if (
            name in self.local
            or self.declared(self.static_imports.get(name, ""))
            or (name not in self.imports and self.declared(self.package + name))
        ):
            return False
        return self.spring_candidate(name)

    def qualify(self, name: str) -> str:
        # JLS 6.4.1, 7.5. A member type can shadow even a single import.
        # A single import wins over a package peer in *another* unit.
        tracked = name in FRAMEWORK_TYPES
        if "." in name:
            if not framework_name(name):
                return name
            first = name.partition(".")[0]
            if (
                self.shadowed(first)
                or first in self.imports
                or self.declared(self.package + first)
                or any(
                    (
                        self.declared(pkg + "." + first)
                        and (
                            not self.declared(pkg) or self.static_conflict(first, {pkg})
                        )
                    )
                    or (self.has_bases(pkg) and first in self.inherited(pkg).names)
                    for pkg in self.stars | self.static_stars
                )
            ):
                return ""
            resolved = name
        elif tracked and self.shadowed(name):
            return ""
        elif name in self.imports:
            resolved = self.imports[name]
        elif self.stars:
            resolved = self.wildcard_type(name)
        else:
            return ""
        # A source declaration under the framework's own name is not proof
        # that the external framework type is in use.
        if framework_name(resolved) and self.declared(resolved):
            return ""
        return resolved

    def annotations(
        self, node: Node, *, report: bool = True
    ) -> tuple[dict[str, Node], bool, bool]:
        annotations = {}
        unresolved = False
        possible_bean = False
        for mod in modifiers(node):
            if mod.type not in {"annotation", "marker_annotation"}:
                continue
            name = qualified_name(mod.child_by_field_name("name"))
            resolved = self.qualify(name)
            simple = name.rpartition(".")[2]
            if (
                report
                and not resolved
                and (simple in VERBS or simple == "Path" or simple.endswith("Mapping"))
            ):
                unresolved = True
                self.out.issue(self.source.file, "unresolved_annotation", line(mod))
            elif not resolved and simple == "Bean" and self.spring_candidate(name):
                possible_bean |= self.possible_spring_type(name)
                if report:
                    self.out.issue(self.source.file, "unresolved_annotation", line(mod))
            if resolved:
                annotations[resolved] = mod
        return annotations, unresolved, possible_bean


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
        for name, node in type_entries(container):
            if len(prefix) + len(name) > MAX_VALUE:
                unit.out.issue(unit.source.file, "unsafe_value", line(node))
                continue
            owner = prefix + name
            body = node.child_by_field_name("body")
            members, package_members = set(), set()
            nested = type_declarations(body)
            if nested:
                pending.append((owner + ".", body))
            for member, child in nested.items():
                access = {m.type for m in modifiers(child)}
                if "private" in access:
                    continue
                if node.type in {
                    "interface_declaration",
                    "annotation_type_declaration",
                } or access & {"public", "protected"}:
                    members.add(member)
                else:
                    package_members.add(member)
            # A package-private declaration can collide with a public one in
            # the very same source set, even within one compilation unit.
            declaration = SourceType(
                unit.package, members, package_members, supertypes(node), imports, stars
            )
            unit.types[owner].append((scope, declaration))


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
        if s.language == "Java"
        and s.usage != "excluded"
        and s.file in snapshot.contents
    ]
    visible = source_scopes(dependencies, {(s.module, s.usage) for s in sources})

    # An explicitly visible excluded dependency could supply a type that would
    # otherwise appear to resolve uniquely. Preserve public declarations.
    excluded = {(module, "production") for module in snapshot.excluded_java_modules}
    incomplete = {
        scope for scope, targets in visible.items() if not excluded.isdisjoint(targets)
    }

    # Index non-public declarations too, before resolving any wildcard.
    # Store names only so we can release each syntax tree after indexing.
    types: dict[str, list[tuple[Scope, SourceType]]] = defaultdict(list)
    units = []
    for source in sources:
        path = source.file
        root = parser.parse(snapshot.contents[path].encode()).root_node
        if root.has_error:
            out.issue(path, "invalid_java")
            continue
        package = package_name(root)
        if package:
            package += "."
        scope = (source.module, source.usage)
        declared = type_declarations(root)
        unit = Unit(
            source,
            out,
            package,
            set(declared),
            types,
            visible[scope],
            incomplete_scope=scope in incomplete,
        )
        if unit.incomplete_scope:
            out.issue(path, "excluded_java_dependency")
        read_imports(unit, root, [] if unit.incomplete_scope else references)
        index_types(unit, root)
        units.append(unit)

    return units, references
