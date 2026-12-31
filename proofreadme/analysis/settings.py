"""Source sites for explicit settings and test declarations. Never infer a run."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Literal, Self

from pydantic import Field, model_validator

from ..models import Record, require_unique
from .safety import safe

if TYPE_CHECKING:
    from xml.etree.ElementTree import Element

    from tree_sitter import Node

    from .evidence import Evidence, Fact, Issue, SourceFile
    from .java_names import Unit
    from .maven import Project
    from .scanner import Snapshot

Kind = Literal[
    "compiler_release",
    "compiler_source",
    "compiler_target",
    "packaging",
    "junit_jupiter",
]
PACKAGING = {"jar", "war", "pom", "ear", "ejb", "ejb-client", "rar", "maven-plugin"}


def _path(name: str) -> bool:
    return safe(name) and bool(re.fullmatch(r"\w[\w.-]*(?:/\w[\w.-]*)*", name))


def _method(name: str) -> bool:
    return safe(name) and bool(re.fullmatch(r"[^\W\d]\w*", name))


class Setting(Record):
    id: str = Field(pattern=r"^s_[a-f0-9]{64}$")
    kind: Kind
    value: str
    module: str
    file: str
    line: int = Field(ge=1)
    property_file: str | None = None
    property_line: int | None = Field(default=None, ge=1)
    declaration_only: bool = Field(default=False, exclude_if=lambda v: not v)

    @model_validator(mode="after")
    def validate_site(self) -> Self:
        from .evidence import digest

        if self.id != "s_" + digest(self.model_dump(exclude={"id"})):
            raise ValueError("inconsistent setting ID")
        if not _path(self.file) or not (self.module == "." or _path(self.module)):
            raise ValueError("invalid source location")
        if (self.property_file is None) != (self.property_line is None) or (
            self.property_file is not None and not _path(self.property_file)
        ):
            raise ValueError("invalid property location")
        if self.kind == "junit_jupiter":
            valid = _method(self.value) and self.property_line is None
        elif self.kind == "packaging":
            valid = self.value in PACKAGING and self.property_line is None
        else:
            valid = bool(re.fullmatch(r"(?:1\.)?[1-9][0-9]?", self.value))
        if not valid:
            raise ValueError("invalid setting")
        return self


def _incomplete_sites(issues: list[Issue]) -> tuple[set[str], set[str]]:
    missing_parent = {i.file for i in issues if i.reason == "unresolved_parent"}
    profiles = {i.file for i in issues if i.reason == "profiles_not_evaluated"}
    unknown = {i.file for i in issues if i.reason == "unresolved_java_version"}
    unsafe = {i.file for i in issues if i.reason == "unsafe_value"}
    return missing_parent - unsafe, (profiles & unknown) - unsafe


def validate_settings(
    settings: list[Setting],
    files: list[SourceFile],
    facts: list[Fact],
    evidence: list[Evidence],
    issues: list[Issue],
) -> None:
    if not settings:
        return
    require_unique([s.id for s in settings])
    sources = {s.file: s for s in files}
    refs = {r.id: r for r in evidence}
    poms = {
        f.module: refs[f.evidence_id].file
        for f in facts
        if f.fact_type == "project" and f.usage == "build"
    }
    levels = {
        (f.module, f.object)
        for f in facts
        if f.fact_type == "java_version" and f.usage == "build"
    }
    parents = {f.module: f.object for f in facts if f.relation == "inherits"}
    missing_parent, profiles = _incomplete_sites(issues)
    resolved = {module for module, _ in levels}
    for s in settings:
        # In-memory records can change between extraction and rendering.
        Setting.model_validate(s.model_dump())
        source = sources.get(s.file)
        if source is None:
            raise ValueError("unknown setting source")
        if s.declaration_only:
            path = "pom.xml" if s.module == "." else s.module + "/pom.xml"
            if not (
                s.kind != "junit_jupiter"
                and s.property_file is None
                and s.module not in resolved
                and source.module == s.module
                and source.usage == "build"
                and source.build_tool == "Maven"
                and s.file == path
                and (
                    (s.file in missing_parent and s.module not in poms)
                    or (
                        s.file in profiles
                        and poms.get(s.module) == path
                        and s.kind != "packaging"
                    )
                )
            ):
                raise ValueError("invalid local declaration")
            continue
        if s.kind == "junit_jupiter":
            if not (
                source.module == s.module
                and source.language == "Java"
                and source.usage == "test"
                and s.file.endswith(".java")
            ):
                raise ValueError("not a Java test source")
            continue
        if (
            source.usage != "build"
            or source.build_tool != "Maven"
            or s.module not in poms
        ):
            raise ValueError("not a build POM")
        if s.kind == "packaging":
            if poms[s.module] != s.file:
                raise ValueError("packaging must be local")
            continue
        visited = set()
        module = s.module
        while module in poms and poms[module] not in visited:
            visited.add(poms[module])
            module = parents.get(module)
        if (
            (s.module, s.value) not in levels
            or s.file not in visited
            or s.property_file is not None
            and s.property_file not in visited
        ):
            raise ValueError("invalid compiler source")


def _setting(
    kind: Kind,
    value: str,
    module: str,
    file: str,
    line: int,
    property_file: str | None = None,
    property_line: int | None = None,
    *,
    declaration_only: bool = False,
) -> Setting:
    from .evidence import digest

    fields = {
        "kind": kind,
        "value": value,
        "module": module,
        "file": file,
        "line": line,
        "property_file": property_file,
        "property_line": property_line,
    }
    if declaration_only:
        fields["declaration_only"] = True
    return Setting(id="s_" + digest(fields), **fields)


def _literal_model(xml: Element) -> bool:
    """A failed parent lookup can precede the normal coordinate checks."""
    from .maven import COORDINATES, field, mixed_content
    from .records import identifier

    properties = xml.find("properties")
    if mixed_content(xml) or (properties is not None and mixed_content(properties)):
        return False
    try:
        parent = xml.find("parent")
        if parent is not None:
            header = [field(parent, key) for key in COORDINATES]
            path = field(parent, "relativePath")
            if (
                mixed_content(parent)
                or not all(map(identifier, header))
                or not safe(":".join(header))
                or path
                and (not safe(path) or not re.fullmatch(r"[\w.-]+(?:/[\w.-]+)*", path))
            ):
                return False
        # Never derive missing identifiers from the unresolved parent.
        fields = [
            field(xml, key)
            for key in COORDINATES
            if parent is None or key == "artifactId" or xml.find(key) is not None
        ]
        return all(map(identifier, fields)) and safe(":".join(fields))
    except ValueError:
        return False


class PomSites:
    """Line numbers for elements in already accepted, DTD-free local POMs."""

    def __init__(self, snapshot: Snapshot):
        self.contents = snapshot.contents
        self.lines: dict[Element, int] = {}

    def _line(self, owner: Project, node: Element) -> int:
        return self._site(owner.source, owner.xml, node)

    def _site(self, src: SourceFile, xml: Element, node: Element) -> int:
        from xml.parsers.expat import ParserCreate

        if node not in self.lines:
            # XML element ordering ignores comments and PIs in both parsers.
            # Reuse Maven's exact winning element rather than searching text.
            parser = ParserCreate()
            tags = iter(xml.iter())

            def start(name, attrs):
                self.lines[next(tags)] = parser.CurrentLineNumber

            parser.StartElementHandler = start
            parser.Parse(self.contents[src.file], True)
        return self.lines[node]

    def declarations(
        self, poms: list[tuple[SourceFile, Element | None]], issues: list[Issue]
    ) -> list[Setting]:
        """Keep explicit base literals without creating projects or effective levels."""
        missing_parent, profiles = _incomplete_sites(issues)
        result = []
        for src, xml in poms:
            if (
                xml is None
                or src.file not in self.contents
                or src.usage != "build"
                or not _path(src.file)
                or (src.file not in missing_parent and src.file not in profiles)
                or not _literal_model(xml)
            ):
                continue
            options = [
                ("compiler_" + key, "properties/maven.compiler." + key)
                for key in ("release", "target", "source")
            ]
            if src.file in missing_parent:
                options.append(("packaging", "packaging"))
            for kind, path in options:
                nodes = xml.findall(path)
                if len(nodes) != 1 or len(nodes[0]) or nodes[0].attrib:
                    continue
                node = nodes[0]
                value = (node.text or "").strip()
                if kind == "packaging":
                    if value not in PACKAGING:
                        continue
                elif not re.fullmatch(r"(?:1\.)?[1-9][0-9]?", value):
                    continue
                result.append(
                    _setting(
                        kind,
                        value,
                        src.module,
                        src.file,
                        self._site(src, xml, node),
                        declaration_only=True,
                    )
                )
        return result

    def packaging(self, project: Project) -> list[Setting]:
        src = project.source
        if src.usage != "build" or not safe(project.gav):
            return []
        nodes = project.xml.findall("packaging")
        if len(nodes) != 1 or len(nodes[0]):
            return []
        value = (nodes[0].text or "").strip()
        if value not in PACKAGING:
            return []
        return [
            _setting(
                "packaging", value, src.module, src.file, self._line(project, nodes[0])
            )
        ]

    def compiler(
        self,
        project: Project,
        settings: list[tuple[str, str, str, SourceFile, Element | None]],
    ) -> list[Setting]:
        from .maven import property_key

        if project.source.usage != "build" or not all(
            safe(p.gav) for p in project.lineage() if p.source.file in self.contents
        ):
            return []
        # The Maven resolver only reaches here for a single unambiguous level.
        # A java.version property alone is not a compiler configuration.
        for kind in ("release", "target", "source"):
            for key, relation, value, source, element in settings:
                if (
                    relation != "java_" + kind
                    or source.file not in self.contents
                    or not value.isascii()
                ):
                    continue
                owner = next(
                    p for p in project.lineage() if p.source.file == source.file
                )
                if key.startswith("maven.compiler."):
                    element = _property(owner, key)
                if element is None:
                    # A configuration isolated to one execution may be testCompile.
                    continue
                name = property_key((element.text or "").strip())
                prop_file = prop_line = None
                if name is not None:
                    if name.startswith("project.") or name not in project.properties:
                        continue
                    raw, origin = project.properties[name]
                    prop_file = origin.file
                    if raw != value or prop_file not in self.contents:
                        continue
                    layer = next(
                        p for p in project.lineage() if p.source.file == prop_file
                    )
                    declaration = _property(layer, name)
                    if declaration is None:
                        continue
                    prop_line = self._line(layer, declaration)
                return [
                    _setting(
                        "compiler_" + kind,
                        value,
                        project.source.module,
                        source.file,
                        self._line(owner, element),
                        prop_file,
                        prop_line,
                    )
                ]
        return []


def _property(owner: Project, key: str) -> Element | None:
    for _, layer in reversed(list(owner.profiles.layers(owner.xml))):
        found = [n for n in layer.findall("properties/*") if n.tag == key]
        if found:
            return found[0] if len(found) == 1 else None
    return None


JUPITER = "org.junit.jupiter.api.Test"


def _jupiter(unit: Unit, hidden: set[str], name: str) -> bool:
    # Protect both the short annotation name and the first component of a
    # qualified name from local, imported and inherited member types.
    first = name.partition(".")[0]
    if first in hidden or unit.shadowed(first):
        return False
    if name == JUPITER:
        return (
            first not in unit.imports
            and not unit.declared(unit.package + first)
            and not unit.static_conflict(first, unit.static_stars)
            and not any(unit.declared(f"{star}.{first}") for star in unit.stars)
        )
    if name != "Test":
        return False
    if name in unit.imports:
        return unit.imports[name] == JUPITER and name not in unit.static_imports
    return (
        unit.stars == {"org.junit.jupiter.api"}
        and not unit.declared(unit.package + name)
        and not unit.static_conflict(name, unit.static_stars)
    )


def junit_settings(snapshot: Snapshot, unit: Unit, root: Node) -> list[Setting]:
    src = unit.source
    if src.usage != "test":
        return []
    from .java_names import (
        children,
        line,
        modifiers,
        qualified_name,
        text,
        type_declarations,
        type_entries,
        type_parameters,
    )

    if (
        not _path(src.file)
        or unit.incomplete_scope
        or unit.declared(JUPITER)
        or JUPITER in snapshot.withheld_public_types
        or snapshot.uncertain_java_names.intersection({"org", "Test"})
    ):
        return []
    result = {}
    for name, owner in type_entries(root):
        if owner.type != "class_declaration" or any(
            m.type == "abstract" for m in modifiers(owner)
        ):
            continue
        inherited = unit.inherited(unit.package + name)
        if not inherited.complete:
            continue
        body = owner.child_by_field_name("body")
        hidden = (
            inherited.names | type_parameters(owner) | type_declarations(body).keys()
        )
        for method in children(body):
            if method.type != "method_declaration":
                continue
            mods = modifiers(method)
            symbol = text(method.child_by_field_name("name"))
            if (
                any(m.type in {"private", "static", "abstract"} for m in mods)
                or method.child_by_field_name("body") is None
                or text(method.child_by_field_name("type")) != "void"
                or not _method(symbol)
            ):
                continue
            for mod in mods:
                if mod.type not in {"annotation", "marker_annotation"}:
                    continue
                anno = qualified_name(mod.child_by_field_name("name"))
                if children(mod.child_by_field_name("arguments")) or not _jupiter(
                    unit, hidden | type_parameters(method), anno
                ):
                    continue
                setting = _setting(
                    "junit_jupiter", symbol, src.module, src.file, line(mod)
                )
                result[setting.id] = setting
                break
    return list(result.values())
