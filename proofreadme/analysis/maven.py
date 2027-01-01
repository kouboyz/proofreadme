"""Resolve Maven declarations in a verified snapshot. Never invoke Maven."""

from __future__ import annotations

import posixpath
import re
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from dataclasses import field as default_field
from functools import cached_property
from pathlib import PurePosixPath
from typing import TYPE_CHECKING
from xml.etree.ElementTree import Element

from .evidence import (
    MAX_EXTERNAL_DEPTH,
    MAX_PARENT_DEPTH,
    Collector,
    DependencyOrigin,
    Issue,
    MavenLocation,
    SourceFile,
    safe,
)
from .lifecycle import lifecycle, lifecycle_build
from .records import identifier, parse_xml
from .settings import PomSites

if TYPE_CHECKING:
    from .scanner import Snapshot

NS = "{http://maven.apache.org/POM/4.0.0}"
COORDINATES = ("groupId", "artifactId", "version")
PROJECT_FIELDS = {"project." + name for name in COORDINATES}
MAX_INTERPOLATION = 12
MAX_EXTERNAL_ELEMENTS = 500_000
COMPILER_FIELDS = ("release", "source", "target")
TECH = {
    "org.apache.kafka:kafka-clients": "Kafka",
    "jakarta.ws.rs:jakarta.ws.rs-api": "Jakarta REST",
    "jakarta.batch:jakarta.batch-api": "Jakarta Batch",
    "org.springframework:spring-webmvc": "Spring MVC",
    "org.springframework.batch:spring-batch-core": "Spring Batch",
    "org.springframework.boot:spring-boot-starter-web": "Spring Web",
    "org.springframework.boot:spring-boot-starter-batch": "Spring Batch",
}


@dataclass
class Project:
    source: SourceFile
    xml: Element
    gav: str
    properties: dict[str, tuple[str, SourceFile]]
    managed: dict[str, tuple[str, str] | None]
    parent: Project | None
    depth: int
    profiles: Profiles
    incomplete_management: bool = False
    origins: dict[str, list[MavenLocation]] = default_field(default_factory=dict)
    winners: dict[str, Winner] = default_field(default_factory=dict)
    imports: list[Entry] = default_field(default_factory=list)
    issues: list[tuple[str, tuple[MavenLocation, ...]]] = default_field(
        default_factory=list
    )

    def issue(self, reason: str, *places: MavenLocation) -> None:
        self.issues.append((reason, places))

    def profile_issues(self, owner: Project) -> None:
        if owner.profiles.unresolved:
            self.issue(
                "profiles_not_evaluated",
                *(
                    MavenLocation(file=owner.source.file, section="profile", index=i)
                    for i, _ in owner.profiles.unresolved
                ),
            )

    def lineage(self) -> Iterator[Project]:
        current = self
        while current:
            yield current
            current = current.parent

    @cached_property
    def property_positions(self) -> dict[str, list[MavenLocation]]:
        """Index each layer once. A single property can serve many declarations."""
        positions = defaultdict(list)
        for profile, layer in reversed(list(self.profiles.layers(self.xml))):
            for index, node in enumerate(layer.findall("properties/*"), 1):
                positions[node.tag].append(
                    MavenLocation(
                        file=self.source.file,
                        section="property",
                        index=index,
                        profile=profile,
                    )
                )
        return positions

    def entries(self, section: str) -> Iterator[Entry]:
        path = "dependencies/dependency"
        if section == "management":
            path = "dependencyManagement/" + path
        for profile, xml in self.profiles.layers(self.xml):
            for index, node in enumerate(xml.findall(path), 1):
                yield Entry(
                    node,
                    MavenLocation(
                        file=self.source.file,
                        section=section,
                        index=index,
                        profile=profile,
                    ),
                )


@dataclass(frozen=True)
class Entry:
    node: Element
    location: MavenLocation


@dataclass(frozen=True)
class Winner:
    entry: Entry
    model: Project
    imports: tuple[tuple[Entry, Project], ...] = ()


class ParentBudget:
    """Bound amplification when many local projects consume a large external model."""

    def __init__(self, snapshot: Snapshot):
        self.external = snapshot.parent_contents
        self.costs = {}
        self.remaining = MAX_EXTERNAL_ELEMENTS

    def check(
        self, source: SourceFile, xml: Element, parent: SourceFile | None
    ) -> None:
        cost = self.costs.get(parent.file, 0) if parent else 0
        if source.file in self.external:
            cost += sum(1 for _ in xml.iter())
        else:
            if cost > self.remaining:
                raise ValueError("external inheritance budget exceeded")
            self.remaining -= cost
        self.costs[source.file] = cost


def repeats_gav(gav: str, parent) -> bool:
    while parent is not None:
        if parent.gav == gav:
            return True
        parent = parent.parent
    return False


def field(node: Element, key: str, default: str = "") -> str:
    children = node.findall(key)
    if not children:
        return default
    if len(children) > 1 or len(children[0]):
        raise ValueError("invalid field")
    return (children[0].text or "").strip()


def property_key(value: str, *, library: bool = False) -> str | None:
    """Return a permitted whole reference, None for literals, or "" for blocked keys."""
    match = re.fullmatch(r"\$\{([\w.-]+)\}", value)
    if not match:
        return None
    # Unsupported model expressions cannot be proven by a same-named property.
    if match[1].startswith(("project.", "pom.")):
        return match[1] if match[1] in PROJECT_FIELDS else ""
    if (
        library
        and safe(match[1])
        and re.fullmatch(
            r"(?:version\.lib|jackson\.version)(?:\.[A-Za-z0-9][A-Za-z0-9_-]*)+",
            match[1],
        )
    ):
        return match[1]
    key = match[1].lower()
    if (
        not safe(key)
        or key.startswith("env.")
        or not key.endswith(
            (
                "version",
                "revision",
                "release",
                "source",
                "target",
                "scope",
                "groupid",
                "artifactid",
            )
        )
    ):
        return ""
    return match[1]


def resolve(
    value: str, properties: dict[str, tuple[str, SourceFile]], *, library: bool = False
) -> str:
    seen = set()
    # Extra library aliases cannot widen the syntax for project fields or scope.
    prefixed = False
    for _ in range(MAX_INTERPOLATION):
        key = property_key(value, library=library)
        if key is None:
            if prefixed and not re.fullmatch(
                r"[0-9][A-Za-z0-9]*(?:[._+-][A-Za-z0-9]+)*", value
            ):
                return ""
            return value
        prefixed |= (
            library
            and key.startswith(("version.lib.", "jackson.version."))
            and property_key(value) == ""
        )
        if key in seen or key not in properties:
            return ""
        seen.add(key)
        value = properties[key][0]
    return ""


def local(module: str, path: str) -> str:
    if not re.fullmatch(r"[\w.-]+(?:/[\w.-]+)*", path):
        raise ValueError("invalid path")
    target = posixpath.normpath(posixpath.join(module, path))
    if target == ".." or target.startswith("../"):
        raise ValueError("outside root")
    return target


def parent_module(module: str, header: Element) -> str:
    path = local(module, field(header, "relativePath", "../pom.xml"))
    if posixpath.basename(path) == "pom.xml":
        return posixpath.dirname(path) or "."
    return path


def parent_key(snapshot: Snapshot, source: SourceFile, header: Element) -> str:
    if (
        source.file in snapshot.external_parents
        or source.file in snapshot.parent_contents
    ):
        return "maven:" + ":".join(field(header, k) for k in COORDINATES)
    return parent_module(source.module, header)


def coordinate(
    xml: Element,
    source: SourceFile,
    props: dict[str, tuple[str, SourceFile]],
    parent: Project | None,
) -> str:
    # project.* belongs to this project, even during interpolation. Seed
    # all raw expressions first to expose references back to self.
    defaults = parent.gav.split(":") if parent else ["", "", ""]
    defaults[1] = ""  # artifactId cannot be inherited.
    for key, default in zip(COORDINATES, defaults, strict=True):
        props["project." + key] = (field(xml, key, default), source)
    values = [resolve(props["project." + key][0], props) for key in COORDINATES]
    if not all(identifier(s) for s in values):
        raise ValueError("invalid coordinate")
    for key, value in zip(COORDINATES, values, strict=True):
        props["project." + key] = (value, source)
    return ":".join(values)


def dependency_key(node: Element, project: Project) -> str:
    group, artifact = (
        resolve(field(node, k), project.properties) for k in ("groupId", "artifactId")
    )
    if not identifier(group) or not identifier(artifact):
        raise ValueError("unknown dependency key")
    return f"{group}:{artifact}"


def dependency_values(node: Element, ga: str, project: Project) -> tuple[str, str]:
    """Inject missing fields of a direct dependency from the winning entry."""
    if (node.find("scope") is None or node.find("version") is None) and (
        "*" in project.managed
        or (project.incomplete_management and ga not in project.managed)
    ):
        raise ValueError("unknown management")
    managed = project.managed.get(ga, ("", "compile"))
    # A complete explicit override needs neither invalid field.
    return jar_values(node, project, managed or ("", ""))


def jar_values(
    node: Element, project: Project, defaults: tuple[str, str] | None = None
) -> tuple[str, str]:
    """A management entry may omit the version. A direct jar must obtain one."""
    props = project.properties
    ver, scope = defaults or ("", "compile")
    version = resolve(field(node, "version", ver), props, library=True)
    scope = resolve(field(node, "scope", scope), props)
    version_required = defaults is not None or node.find("version") is not None
    if (
        (version_required and not identifier(version))
        or version in {"LATEST", "RELEASE"}
        or scope not in {"test", "compile", "runtime", "provided"}
        or field(node, "type", "jar") != "jar"
        or node.find("classifier") is not None
    ):
        raise ValueError("unresolved dependency")
    return version, scope


def normalize_namespaces(xml: Element) -> None:
    """Plugin payloads are arbitrary XML except for the fields we interpret."""
    namespaced = xml.tag.startswith(NS)
    foreign = False
    for item in xml.iter():
        if namespaced and item.tag.startswith(NS):
            item.tag = item.tag.removeprefix(NS)
        elif namespaced or item.tag.startswith("{"):
            foreign = True
            # Also distinguish an explicit xmlns="" from a Maven field.
            if not item.tag.startswith("{"):
                item.tag = "{}" + item.tag
    if not foreign:
        return

    # Compiler fields are checked after resolving the plugin coordinates.
    opaque = set(xml.findall(".//plugins/plugin/configuration"))
    opaque.update(xml.findall(".//plugins/plugin/executions/execution/configuration"))
    opaque.update(xml.findall(".//plugins/plugin/reportSets/reportSet/configuration"))
    pending = [xml]
    for plugin in xml.findall("build/plugins/plugin"):
        if build_helper(plugin):
            for config in plugin_configurations(plugin):
                pending.extend(c for c in config if local_name(c) == "sources")
    while pending:
        node = pending.pop()
        if node.tag.startswith("{"):
            raise ValueError("foreign element")
        if node not in opaque:
            pending.extend(node)


def local_name(node: Element) -> str:
    return node.tag.rsplit("}", 1)[-1]


def plugin_configurations(plugin: Element) -> list[Element]:
    return plugin.findall("configuration") + plugin.findall(
        "executions/execution/configuration"
    )


def mixed_content(node: Element) -> bool:
    return bool((node.text or "").strip() or any((c.tail or "").strip() for c in node))


def release_plugins_only(profile: Element) -> bool:
    """Recognize only a plain build/plugins list with no activation or model changes."""
    build = profile.find("build")
    plugins = profile.find("build/plugins")
    if (
        len(profile) != 2
        or build is None
        or len(build) != 1
        or plugins is None
        or not len(plugins)
        or any(n.attrib or mixed_content(n) for n in (profile, build, plugins))
    ):
        return False
    allowed = {"maven-gpg-plugin", "maven-source-plugin", "maven-javadoc-plugin"}
    fields = {"groupId", "artifactId", "version", "configuration", "executions"}
    for plugin in plugins:
        tags = {c.tag for c in plugin}
        if (
            plugin.tag != "plugin"
            or plugin.attrib
            or mixed_content(plugin)
            or len(tags) != len(plugin)
            or not tags <= fields
            or field(plugin, "groupId", "org.apache.maven.plugins")
            != "org.apache.maven.plugins"
            or field(plugin, "artifactId") not in allowed
        ):
            return False
    return True


@dataclass(frozen=True)
class Profiles:
    selected: tuple[int, Element] | None
    unresolved: list[tuple[int, Element]]

    def layers(self, xml: Element) -> Iterator[tuple[int | None, Element]]:
        yield None, xml
        if self.selected:
            yield self.selected


def profiles(xml: Element, selected: str | None) -> Profiles:
    """Only an explicit ID in a well-formed profile list activates model fields."""
    groups = xml.findall("profiles")
    rows = list(enumerate(xml.findall("profiles/profile"), 1))
    if not groups:
        return Profiles(None, [])
    if (
        len(groups) != 1
        or groups[0].attrib
        or mixed_content(groups[0])
        or len(rows) != len(groups[0])
    ):
        return Profiles(None, rows or [(1, groups[0])])
    active, unknown, ids = None, [], set()
    for index, profile in rows:
        try:
            name = field(profile, "id")
            if not identifier(name) or name in ids:
                return Profiles(None, rows)
            ids.add(name)
            release = release_plugins_only(profile)
            if name == selected:
                if not release:
                    if (
                        profile.attrib
                        or mixed_content(profile)
                        or any(
                            child.tag
                            not in {
                                "id",
                                "properties",
                                "dependencies",
                                "dependencyManagement",
                                "activation",
                            }
                            and not (
                                child.tag == "build"
                                and len(profile.findall("build")) == 1
                                and lifecycle_build(child)
                            )
                            for child in profile
                        )
                        or len(profile.findall("activation")) > 1
                    ):
                        raise ValueError("unsupported profile")
                    validate_sections(profile)
                active = index, profile
            elif not release:
                unknown.append((index, profile))
        except ValueError:
            unknown.append((index, profile))
    return Profiles(active, unknown)


def parse_project(text: str) -> Element:
    xml = parse_xml(text)
    if xml.tag not in {"project", NS + "project"}:
        raise ValueError("invalid root")
    normalize_namespaces(xml)
    if field(xml, "modelVersion") != "4.0.0":
        raise ValueError("unsupported model")
    validate_sections(xml)
    return xml


def validate_sections(xml: Element) -> None:
    for key in (
        "parent",
        "modules",
        "properties",
        "dependencies",
        "dependencyManagement",
    ):
        if len(xml.findall(key)) > 1:
            raise ValueError("duplicate section")
    management = xml.find("dependencyManagement")
    if management is not None and (
        mixed_content(management)
        or len(management) > 1
        or any(n.tag != "dependencies" for n in management)
    ):
        raise ValueError("invalid management section")
    fields = {
        "groupId",
        "artifactId",
        "version",
        "scope",
        "type",
        "classifier",
        "optional",
        "exclusions",
        "systemPath",
    }
    for deps in xml.findall("dependencies") + xml.findall(
        "dependencyManagement/dependencies"
    ):
        if mixed_content(deps):
            raise ValueError("invalid dependencies")
        for dep in deps:
            if (
                dep.tag != "dependency"
                or mixed_content(dep)
                or any(n.tag not in fields for n in dep)
            ):
                raise ValueError("invalid managed dependency")


def local_only(node: Element) -> bool:
    # Only an explicit false may remove a test exclusion in a descendant.
    flags = node.findall("inherited")
    return (
        len(flags) == 1
        and not len(flags[0])
        and (flags[0].text or "").strip().lower() == "false"
    )


def build_helper(plugin: Element) -> bool:
    return (
        field(plugin, "groupId") == "org.codehaus.mojo"
        and field(plugin, "artifactId") == "build-helper-maven-plugin"
    )


def additional_tests(xml: Element, *, inherited: bool) -> Iterator[Element | None]:
    """None indicates a missing or malformed build-helper source list."""
    for plugin in xml.findall("build/plugins/plugin"):
        if (inherited and local_only(plugin)) or not build_helper(plugin):
            continue
        shared_read = False
        for execution in plugin.findall("executions/execution"):
            if inherited and local_only(execution):
                continue
            if not any(
                (goal.text or "").strip() == "add-test-source"
                for goal in execution.findall("goals/goal")
            ):
                continue
            groups = execution.findall("configuration/sources")
            if not groups:
                if shared_read:
                    continue
                shared_read = True
                groups = plugin.findall("configuration/sources")
            if len(groups) != 1:
                yield None
            for group in groups:
                if not len(group) or (group.text or "").strip():
                    yield None
                for child in group:
                    yield child if child.tag == "source" else None
                    if (child.tail or "").strip():
                        yield None


def source_path(value: str) -> PurePosixPath:
    """Normalize a literal relative to the consuming module, never the host."""
    value = re.sub(r"^\$\{(?:project\.)?basedir\}/", "", value)
    if not safe(value) or not re.fullmatch(r"[\w.-]+(?:/[\w.-]+)*/?", value):
        raise ValueError("invalid source directory")
    path = PurePosixPath(value)
    if not path.parts or ".." in path.parts:
        raise ValueError("invalid source directory")
    return path


def test_source_roots(
    file: str, nodes: Iterable[Element | None], issues: list[Issue]
) -> set[PurePosixPath]:
    """Keep local exclusions even when a parent cannot be resolved."""
    roots = set()
    try:
        for node in nodes:
            value = (
                (node.text or "").strip() if node is not None and not len(node) else ""
            )
            try:
                roots.add(source_path(value))
            except ValueError:
                issues.append(Issue(file=file, reason="unresolved_test_source"))
    except ValueError:
        issues.append(Issue(file=file, reason="unresolved_test_source"))
    return roots


@dataclass(frozen=True)
class SourceLayout:
    origin: SourceFile
    directory: PurePosixPath


type Exclusions = tuple[set[PurePosixPath], ...]


def source_layouts(
    snapshot: Snapshot,
) -> tuple[dict[str, Exclusions], dict[str, SourceLayout]]:
    poms = list(project_files(snapshot))
    # Only verified parent edges confer production scope. Maven extraction
    # reports coordinate failures separately, even for POMs without sources.
    models = resolve_projects(snapshot, poms, [])
    tests, layouts = {}, {}
    standard, extras = {}, {}
    for src, xml in poms:
        if xml is None or src.file in snapshot.parent_contents:
            continue
        module = src.module
        project = models.get(module)
        parent = project.parent.source.module if project and project.parent else None

        # testSourceDirectory is a single override. Extra test sources add to it.
        # Share sets across descendants instead of copying every ancestor path.
        nodes = xml.findall("build/testSourceDirectory")
        standard[module] = (
            test_source_roots(src.file, nodes, snapshot.issues)
            if nodes
            else standard.get(parent, set())
        )
        local = test_source_roots(
            src.file, additional_tests(xml, inherited=False), snapshot.issues
        )
        inherited = extras.get(parent, ())
        tests[module] = (standard[module], local, *inherited)
        # Inherited plugin sources are a subset of the local paths already checked.
        inheritable = (
            test_source_roots(src.file, additional_tests(xml, inherited=True), [])
            if local
            else set()
        )
        extras[module] = (inheritable, *inherited) if inheritable else inherited

        # Keep local exclusions even for unresolved models, but don't add production files.
        if not project or src.usage != "build":
            continue
        if xml.find("build/sourceDirectory") is not None:
            try:
                if len(xml.findall("build")) != 1:
                    raise ValueError("ambiguous build")
                path = source_path(field(xml, "build/sourceDirectory"))
            except ValueError:
                snapshot.issues.append(
                    Issue(file=src.file, reason="unresolved_source_directory")
                )
                continue  # An invalid override masks the inherited directory.
            layouts[module] = SourceLayout(src, path)
        elif parent in layouts:
            layouts[module] = layouts[parent]
    return tests, layouts


def possible_import(node: Element, project: Project) -> bool:
    # If neither the type nor the scope rules out an import, require a
    # literal pair in import_gav before inferring defaults for direct jars.
    kind = field(node, "type", "jar")
    scope = resolve(field(node, "scope", "compile"), project.properties)
    return scope == "import" or (
        (kind == "pom" or not identifier(kind))
        and scope not in {"compile", "test", "provided", "runtime", "system"}
    )


def import_gav(entry: Entry, project: Project) -> str:
    node = entry.node
    version = resolve(field(node, "version"), project.properties, library=True)
    if (
        field(node, "type") != "pom"
        or field(node, "scope") != "import"
        or not identifier(version)
        or version.upper() in {"LATEST", "RELEASE"}
        or any(n.tag not in {*COORDINATES, "type", "scope"} for n in node)
    ):
        raise ValueError("unsupported BOM import")
    return f"{dependency_key(node, project)}:{version}"


def import_entries(project: Project) -> Iterator[Entry]:
    """Merge raw keys before interpolation. The nearest import list comes first."""
    overridden = set()
    for owner in project.lineage():
        local = set()
        for entry in owner.entries("management"):
            node = entry.node
            try:
                candidate = possible_import(node, project)
            except ValueError:
                continue  # Native management validation handles malformed type/scope.
            try:
                # Scope and version are not part of Maven's management key.
                # Even a non-import in the child can replace an inherited BOM.
                raw = (
                    field(node, "groupId"),
                    field(node, "artifactId"),
                    field(node, "type", "jar"),
                    field(node, "classifier"),
                )
            except ValueError:
                if candidate:
                    yield entry  # A malformed import must still block missing defaults.
                continue
            local.add(raw)
            if candidate and raw not in overridden:
                yield entry
        overridden.update(local)


def external_imports(snapshot: Snapshot) -> Iterator[str]:
    """Only discover imports reachable from local models and already bound BOMs."""
    projects = resolve_projects(
        snapshot, project_files(snapshot), [], include_external=True
    )
    local = {
        p.gav
        for p in projects.values()
        if p.source.file not in snapshot.parent_contents and p.source.usage == "build"
    }
    for project in projects.values():
        if (
            project.source.file in snapshot.parent_contents
            and project.gav not in snapshot.external_boms
        ):
            continue
        for entry in import_entries(project):
            try:
                gav = import_gav(entry, project)
            except ValueError:
                continue
            if entry.location.file in snapshot.parent_contents or gav not in local:
                yield gav


def resolve_management(project: Project) -> None:
    # Inheritance precedes interpolation. Resolve inherited keys and values
    # again in each child's context. A nearer declaration replaces the row.
    invalid = set()
    raw_keys: dict[str, tuple[str, str] | None] = {}
    for owner in reversed(list(project.lineage())):
        external = owner.source.file.startswith("maven:")
        seen = set()
        for entry in owner.entries("management"):
            node, location = entry.node, entry.location
            key = "*"
            try:
                if possible_import(node, project):
                    continue
                kind = field(node, "type", "jar")
                if (kind != "jar" and identifier(kind)) or identifier(
                    field(node, "classifier")
                ):
                    # Distinct keys cannot manage a plain jar.
                    project.issue("unresolved_management", location)
                    continue
                if external and any(
                    re.fullmatch(r"[\w][\w.-]*", literal := field(node, part))
                    and not safe(literal)
                    for part in ("groupId", "artifactId")
                ):
                    # A rejected literal cannot equal any eligible dependency key.
                    project.issue("unresolved_management", location)
                    continue
                key = dependency_key(node, project)
                project.origins.setdefault(key, []).append(location)
                raw = field(node, "groupId"), field(node, "artifactId")
                if raw_keys.setdefault(key, raw) != raw:
                    raw_keys[key] = None
                    raise ValueError("ambiguous interpolated management")
                if key in seen:
                    raise ValueError("ambiguous management")
                seen.add(key)
                project.managed[key] = jar_values(node, project)
                project.winners[key] = Winner(entry, project)
                invalid.discard(key)
            except ValueError:
                project.managed[key] = None
                project.winners.pop(key, None)
                if key == "*":
                    project.issue("unresolved_management", location)
                else:
                    invalid.add(key)
    # An inherited failure can affect many consumers. Keep each module's
    # diagnostic even if the same declaration also failed in its parent.
    for key in project.origins:
        project.origins[key].reverse()
        if key in invalid:
            project.issue("unresolved_management", *project.origins[key])
    project.imports = list(import_entries(project))
    # Unproved profile management may alter an omitted version or scope.
    if any(
        profile.find("dependencyManagement/dependencies/dependency") is not None
        for owner in project.lineage()
        for _, profile in owner.profiles.unresolved
    ):
        project.managed["*"] = None


def metadata_only_profile(profile: Element) -> bool:
    """A pinned BOM contributes management, never its build or repositories."""
    if (
        profile.tag != "profile"
        or len(profile.findall("id")) != 1
        or not identifier(profile.findtext("id") or "")
    ):
        return False
    return all(
        node.tag
        in {
            "id",
            "activation",
            "build",
            "repositories",
            "pluginRepositories",
            "distributionManagement",
        }
        or (node.tag == "properties" and all(child.tag == "argLine" for child in node))
        for node in profile
    )


def resolve_imports(
    projects: dict[str, Project], snapshot: Snapshot, out: Collector
) -> None:
    """Apply ordinary management before imports, then the first BOM for each key."""
    local = defaultdict(list)
    for model in projects.values():
        if (
            model.source.file not in snapshot.parent_contents
            and model.source.usage == "build"
        ):
            local[model.gav].append(model)
    pending = {}
    for project in projects.values():
        if not project.imports:
            continue
        links = []
        seen = set()
        for entry in project.imports:
            try:
                gav = import_gav(entry, project)
                key = gav.rsplit(":", 1)[0]
                if key in seen:
                    raise ValueError("duplicate BOM")
                seen.add(key)
                if entry.location.file not in snapshot.parent_contents and gav in local:
                    (target,) = local[gav]
                elif gav in snapshot.external_boms:
                    target = projects["maven:" + gav]
                else:
                    raise ValueError("unknown BOM")
                if field(target.xml, "packaging") != "pom" or target.gav != gav:
                    raise ValueError("not a BOM")
                # Even an unused local BOM links the importing project to its
                # build inputs. Keep that fact distinct from library usage.
                if (
                    project.source.usage == "build"
                    and project.source.file not in snapshot.parent_contents
                    and target.source.file not in snapshot.parent_contents
                    and safe(project.gav)
                    and safe(target.gav)
                ):
                    out.add(
                        snapshot.files[entry.location.file],
                        "maven",
                        "import",
                        "bom_import",
                        project.source.module,
                        "imports_bom",
                        target.source.module,
                        module=project.source.module,
                        usage="build",
                    )
                links.append((entry, target))
            except (ValueError, KeyError):
                project.issue("unresolved_bom_import", entry.location)
                project.incomplete_management = True
        if links:
            pending[project.source.module] = links

    # Resolve one level per pass, so deep chains cannot exhaust the call stack
    # or invalidate shallower sibling imports based on directory order.
    remaining = MAX_EXTERNAL_ELEMENTS
    costs = {}
    for _ in range(MAX_EXTERNAL_DEPTH):
        ready = [
            name
            for name, links in pending.items()
            if all(target.source.module not in pending for _, target in links)
        ]
        if not ready:
            break
        for name in ready:
            project = projects[name]
            links = pending.pop(name)
            for entry, target in links:
                file = target.source.file
                if file not in costs:
                    costs[file] = (
                        1
                        + sum(map(len, target.origins.values()))
                        + sum(max(1, len(places)) for _, places in target.issues)
                    )
                if costs[file] <= remaining:
                    remaining -= costs[file]
                    project.issues.extend(target.issues)
                    if (
                        not target.incomplete_management
                        and "*" not in target.managed
                        and not any(
                            target.source.file not in snapshot.parent_contents
                            or not metadata_only_profile(profile)
                            for owner in target.lineage()
                            for _, profile in owner.profiles.unresolved
                        )
                    ):
                        continue
                project.issue("unresolved_bom_import", entry.location)
                project.incomplete_management = True
            # A missing earlier BOM might also manage any key in a later BOM.
            if project.incomplete_management:
                continue
            for entry, target in links:
                for key, values in target.managed.items():
                    project.origins.setdefault(key, []).extend(target.origins[key])
                    if key not in project.managed:
                        project.managed[key] = values
                        if winner := target.winners.get(key):
                            project.winners[key] = Winner(
                                winner.entry,
                                winner.model,
                                ((entry, project), *winner.imports),
                            )
    for name, links in pending.items():
        project = projects[name]
        project.incomplete_management = True
        for entry, _ in links:
            project.issue("unresolved_bom_import", entry.location)


def property_locations(
    value: str, project: Project, *, library: bool = False
) -> list[MavenLocation]:
    """Winning definition first, followed by the declarations it masks."""
    result = []
    for _ in range(MAX_INTERPOLATION):
        key = property_key(value, library=library)
        if not key or key not in project.properties:
            break
        if key in PROJECT_FIELDS:
            field_name = key.removeprefix("project.")
            for model in project.lineage():
                if model.xml.find(field_name) is not None:
                    result.append(
                        MavenLocation(
                            file=model.source.file,
                            section="project",
                            index=COORDINATES.index(field_name) + 1,
                        )
                    )
                    value = field(model.xml, field_name)
                    project = model
                    break
            continue
        for model in project.lineage():
            result.extend(model.property_positions.get(key, ()))
        value = project.properties[key][0]
    return result


def dependency_origin(project: Project, ga: str, entry: Entry) -> DependencyOrigin:
    winner = project.winners.get(ga)

    def source(name: str) -> tuple[str, list[MavenLocation]]:
        if entry.node.find(name) is not None:
            return "direct", property_locations(
                field(entry.node, name), project, library=name == "version"
            )
        if winner and winner.entry.node.find(name) is not None:
            return "management", property_locations(
                field(winner.entry.node, name), winner.model, library=name == "version"
            )
        return "default", []

    version, version_props = source("version")
    scope, scope_props = source("scope")
    imports = winner.imports if winner else ()
    return DependencyOrigin(
        direct=entry.location,
        version_source=version,
        scope_source=scope,
        management=project.origins.get(ga, []),
        imports=[e.location for e, _ in imports],
        import_properties=[
            property_locations(field(e.node, "version"), owner, library=True)
            for e, owner in imports
        ],
        version_properties=version_props,
        scope_properties=scope_props,
    )


def project_files(snapshot: Snapshot) -> Iterator[tuple[SourceFile, Element | None]]:
    """Visit each POM once, parents before children. Cycles have no resolved parent."""
    for key, text in snapshot.parent_contents.items():
        yield SourceFile(file=key, module=key, usage="build"), parse_project(text)
    pending = {}
    for file, text in snapshot.contents.items():
        source = snapshot.files[file]
        if source.build_tool != "Maven":
            continue
        try:
            pending[source.module] = (source, parse_project(text))
        except ValueError:
            yield source, None

    for module in sorted(pending):
        chain = []
        while module in pending:
            source, xml = pending.pop(module)
            chain.append((source, xml))
            header = xml.find("parent")
            if header is None:
                break
            try:
                module = parent_module(module, header)
            except ValueError:
                break
        yield from reversed(chain)


def resolve_projects(
    snapshot: Snapshot,
    poms: Iterable[tuple[SourceFile, Element | None]],
    issues: list[Issue],
    *,
    include_external: bool = False,
) -> dict[str, Project]:
    resolved: dict[str, Project] = {}
    budget = ParentBudget(snapshot)
    for source, xml in poms:
        if xml is None:
            issues.append(Issue(file=source.file, reason="invalid_pom"))
            continue
        module = source.module
        parent = None
        header = xml.find("parent")
        if header is not None:
            try:
                parent = resolved.get(parent_key(snapshot, source, header))
                if (
                    not parent
                    or parent.depth >= MAX_PARENT_DEPTH
                    or (source.usage == "build" and parent.source.usage != "build")
                    or ":".join(field(header, k) for k in COORDINATES) != parent.gav
                    or field(parent.xml, "packaging") != "pom"
                ):
                    raise ValueError("missing or mismatched parent")
            except ValueError:
                issues.append(Issue(file=source.file, reason="unresolved_parent"))
                continue
        try:
            budget.check(source, xml, parent.source if parent else None)
        except ValueError:
            issues.append(Issue(file=source.file, reason="unresolved_parent"))
            continue
        state = profiles(xml, snapshot.maven_profile)
        props = parent.properties.copy() if parent else {}
        for _, layer in state.layers(xml):
            seen = set()
            for node in layer.findall("properties/*"):
                # Duplicates within one layer never restore inherited defaults.
                raw = "" if node.tag in seen or len(node) else (node.text or "").strip()
                props[node.tag] = (raw, source)
                seen.add(node.tag)
        for _, unknown in state.unresolved:
            for node in unknown.findall("properties/*"):
                if node.tag in props:
                    props[node.tag] = ("", source)
        try:
            gav = coordinate(xml, source, props, parent)
        except ValueError:
            issues.append(Issue(file=source.file, reason="invalid_pom"))
            continue
        if repeats_gav(gav, parent):
            issues.append(Issue(file=source.file, reason="unresolved_parent"))
            continue
        depth = parent.depth + 1 if parent else 0
        project = Project(source, xml, gav, props, {}, parent, depth, state)
        resolved[module] = project
    if include_external:
        return resolved
    return {k: v for k, v in resolved.items() if k not in snapshot.parent_contents}


def compiler_inherited(node: Element) -> bool:
    flag = field(node, "inherited", "true").lower()
    if flag not in {"true", "false"}:
        raise ValueError("unsupported inheritance")
    return flag == "true"


def compiler_plugin(origin: Project, path: str, project: Project) -> Element | None:
    group = "org.apache.maven.plugins"
    found = None
    for plugin in origin.xml.findall(path):
        aid = resolve(field(plugin, "artifactId"), project.properties)
        gid = resolve(field(plugin, "groupId", group), project.properties)
        if (identifier(aid) and aid != "maven-compiler-plugin") or (
            identifier(gid) and gid != group
        ):
            continue
        if aid != "maven-compiler-plugin" or gid != group:
            # Even without a level, a merge or inheritance flag can mask defaults.
            if plugin.find("inherited") is None and not any(
                any(k.startswith("combine.") for k in config.attrib)
                or any(local_name(c) in COMPILER_FIELDS for c in config)
                for config in plugin_configurations(plugin)
            ):
                continue
            raise ValueError("unknown compiler plugin")
        if found is not None:
            raise ValueError("duplicate compiler plugin")
        found = plugin
    return found


def compiler_override(config: Element) -> bool:
    mode = config.get("combine.self", "merge")
    if (
        mode not in {"merge", "override"}
        or config.get("combine.children", "merge") != "merge"
        or any(
            k.startswith("combine.") and k not in {"combine.self", "combine.children"}
            for k in config.attrib
        )
    ):
        raise ValueError("unsupported configuration merge")
    return mode == "override"


def compiler_owners(
    project: Project, path: str
) -> Iterator[tuple[Element, SourceFile]]:
    """Apply inheritance boundaries before comparing compiler settings."""
    lineage = []
    current = project
    while current:
        plugin = compiler_plugin(current, path, project)
        if plugin is not None:
            lineage.append((plugin, current))
        current = current.parent

    defaults = []
    executions: dict[str, list[tuple[Element, SourceFile]]] = {}
    opted_in = set()
    for plugin, origin in reversed(lineage):
        defaults.append((plugin, origin.source))
        seen = set()
        for execution in plugin.findall("executions/execution"):
            key = field(execution, "id", "default")
            if not identifier(key) or key in seen:
                raise ValueError("ambiguous compiler execution")
            seen.add(key)
            # An execution's explicit flag takes priority over its plugin's
            # flag and survives later merges of the same id.
            if origin is not project and execution.find("inherited") is not None:
                if not compiler_inherited(execution):
                    opted_in.discard(key)
                    executions.pop(key, None)
                    continue
                opted_in.add(key)
            executions.setdefault(key, []).append((execution, origin.source))
        if origin is not project and not compiler_inherited(plugin):
            defaults.clear()
            executions = {k: v for k, v in executions.items() if k in opted_in}

    yield from reversed(defaults)
    for entries in executions.values():
        yield from reversed(entries)


def compiler_settings(
    project: Project,
) -> Iterator[tuple[str, str, SourceFile, Element | None]]:
    """Prefer nearer plugin defaults. Keep distinct executions for conflict checks."""
    # Plugin management supplies defaults after normal plugin inheritance.
    # An override in the active plugin also stops that second source of defaults.
    replaced = False
    for path in ("build/plugins/plugin", "build/pluginManagement/plugins/plugin"):
        overridden = set()
        for owner, source in compiler_owners(project, path):
            execution = owner.tag == "execution"
            configs = owner.findall("configuration")
            if not configs or (not execution and replaced):
                continue
            if len(configs) != 1:
                raise ValueError("duplicate compiler configuration")
            config = configs[0]
            if compiler_override(config):
                if execution:
                    raise ValueError("unsupported execution override")
                replaced = True
            if any(
                local_name(c) in COMPILER_FIELDS and c.tag not in COMPILER_FIELDS
                for c in config
            ):
                raise ValueError("foreign compiler field")
            for key in COMPILER_FIELDS:
                child = config.find(key)
                if child is None or (not execution and key in overridden):
                    continue
                compiler_override(child)  # Validate directives on the scalar too.
                yield key, field(config, key), source, None if execution else child
                if not execution:
                    overridden.add(key)


def java_version(project: Project, out: Collector, sites: PomSites) -> None:
    # Only report one unambiguous compiler level, including explicit plugin
    # settings. Do not pretend to compute Maven's complete effective model.
    props = project.properties
    settings = []
    for key, relation in (
        ("maven.compiler.release", "java_release"),
        ("maven.compiler.source", "java_source"),
        ("maven.compiler.target", "java_target"),
        ("java.version", "java_version"),
    ):
        if key in props:
            raw, origin = props[key]
            settings.append((key, relation, resolve(raw, props), origin, None))
    try:
        for key, raw, origin, node in compiler_settings(project):
            settings.append((key, "java_" + key, resolve(raw, props), origin, node))
    except ValueError:
        out.issue(project.source.file, "unresolved_java_version")
        return
    if not settings:
        return
    key, relation, value, origin, _ = settings[0]
    if len({s[2] for s in settings}) != 1 or not re.fullmatch(
        r"(?:1\.)?[1-9]\d?", value
    ):
        out.issue(project.source.file, "unresolved_java_version")
        return
    out.settings.extend(sites.compiler(project, settings))
    out.add(
        origin,
        "maven",
        key,
        "java_version",
        project.source.module,
        relation,
        value,
        module=project.source.module,
        usage=project.source.usage,
        technology="Java",
    )


@dataclass(frozen=True)
class LocalDependency:
    target: str
    ga: str
    scope: str
    optional: bool
    exclusions: frozenset[str]


type LocalDependencies = dict[str, list[LocalDependency]]


def local_dependencies(
    project: Project, by_ga: dict[str, list[Project]], out: Collector
) -> list[LocalDependency]:
    """Find possible Java name conflicts without publishing inherited edges."""
    result = []
    seen = set()
    origin = project
    while origin and not origin.source.file.startswith("maven:"):
        declared = {}
        for entry in origin.entries("dependency"):
            node = entry.node
            try:
                # Re-evaluate inherited declarations in the child's property
                # and management context. A nearer declaration overrides the GA.
                ga = dependency_key(node, project)
                if ga in seen or ga not in by_ga:
                    continue
                previous = declared.setdefault(ga, None)
                version, scope = dependency_values(node, ga, project)
            except ValueError:
                if origin is not project:
                    out.maven_issue(
                        project.source, "unresolved_dependency", entry.location
                    )
                continue
            # Only explicit, unambiguous constraints can hide a possible type.
            try:
                optional = field(node, "optional").lower() == "true"
                exclusions = frozenset(
                    dependency_key(item, project)
                    for item in node.findall("exclusions/exclusion")
                )
            except ValueError:
                optional, exclusions = False, frozenset()
            declared[ga] = (version, scope, optional, exclusions)
            if (
                origin is not project
                and previous is not None
                and previous != declared[ga]
            ):
                # A sibling declaration is not an override. Keep both possible
                # paths. Direct duplicates were already reported by direct_jars.
                out.maven_issue(project.source, "unresolved_dependency", entry.location)
            for target in by_ga[ga]:
                if target.gav == f"{ga}:{version}" and target is not project:
                    result.append(
                        LocalDependency(
                            target.source.module, ga, scope, optional, exclusions
                        )
                    )
        seen.update(declared)
        origin = origin.parent
    return result


def direct_jars(project: Project, out: Collector) -> Iterator[tuple[str, Entry]]:
    """Do not publish either side of a conflicting direct declaration."""
    jars = defaultdict(list)
    uncertain = set()
    for _, profile in project.profiles.unresolved:
        for node in profile.findall("dependencies/dependency"):
            try:
                uncertain.add(dependency_key(node, project))
            except ValueError:
                uncertain.add("*")
    for entry in project.entries("dependency"):
        node = entry.node
        try:
            ga = dependency_key(node, project)
            if (
                field(node, "type", "jar") != "jar"
                or node.find("classifier") is not None
                or ga in uncertain
                or "*" in uncertain
            ):
                raise ValueError("unsupported dependency")
            jars[ga].append(entry)
        except ValueError:
            out.maven_issue(project.source, "unresolved_dependency", entry.location)
    for ga, entries in jars.items():
        if len(entries) > 1:
            out.maven_issue(
                project.source, "unresolved_dependency", *(e.location for e in entries)
            )
        else:
            yield ga, entries[0]


def _pending_modules(
    poms: list[tuple[SourceFile, Element | None]],
    projects: dict[str, Project],
    out: Collector,
) -> None:
    """Keep potential local membership out of the active reactor graph."""
    unresolved = {
        i.file
        for i in out.issues
        if i.reason
        in {"profiles_not_evaluated", "unresolved_module", "unresolved_parent"}
    }
    active = {
        (f.module, f.object) for f in out.facts.values() if f.relation == "aggregates"
    }
    for src, xml in poms:
        if src.file not in unresolved or src.usage != "build" or xml is None:
            continue
        for node in xml.findall("modules/module") + xml.findall(
            "profiles/profile/modules/module"
        ):
            name = (node.text or "").strip()
            try:
                child = local(src.module, name.rstrip("/"))
            except ValueError:
                # No literal scope is available for an interpolated path.
                # Do not store the expression or guess which sibling it names.
                if "${" in name:
                    out.issue(src.file, "unknown_module_target")
                continue
            if posixpath.basename(child) == "pom.xml":
                child = posixpath.dirname(child) or "."
            if (
                child != src.module
                and child in projects
                and projects[child].source.usage == "build"
                and (src.module, child) not in active
            ):
                out.add(
                    src,
                    "maven",
                    name,
                    "module_reference",
                    src.module,
                    "mentions_module",
                    child,
                )


def extract_maven(
    snapshot: Snapshot, out: Collector
) -> tuple[dict[str, str], LocalDependencies]:
    poms = list(project_files(snapshot))
    models = resolve_projects(snapshot, poms, out.issues, include_external=True)
    by_path = {
        name: p for name, p in models.items() if name not in snapshot.parent_contents
    }
    builds = {path: p for path, p in by_path.items() if p.source.usage == "build"}
    by_ga = defaultdict(list)
    for name, item in models.items():
        if name in builds:
            by_ga[item.gav.rsplit(":", 1)[0]].append(item)
        if name in by_path or item.gav in snapshot.external_boms:
            resolve_management(item)
            for owner in item.lineage():
                if owner is item or owner.source.file in snapshot.parent_contents:
                    item.profile_issues(owner)
                if name in by_path and owner.source.file in snapshot.parent_contents:
                    direct = list(owner.entries("dependency"))
                    if direct:
                        item.issue(
                            "unsupported_parent_dependencies",
                            *(d.location for d in direct),
                        )
    if snapshot.maven_profile and not any(p.profiles.selected for p in models.values()):
        out.issue(
            next((p.source.file for p in by_path.values()), "."),
            "unknown_maven_profile",
        )
    resolve_imports(models, snapshot, out)
    sites = PomSites(snapshot)
    # Two projects may share a group and artifact but have different versions.
    local_candidates = by_ga.keys() if len(builds) > 1 else ()
    for module, project in by_path.items():
        src = project.source
        for reason, places in project.issues:
            out.maven_issue(src, reason, *places)
        if layout := snapshot.source_layouts.get(module):
            out.add(
                layout.origin,
                "maven",
                "sourceDirectory",
                "source_directory",
                module,
                "java_sources",
                str(layout.directory),
                module=module,
            )
        out.add(
            src,
            "maven",
            project.gav.split(":")[1],
            "project",
            module,
            "maven_project",
            project.gav,
            technology="Maven",
        )
        if project.parent:
            external = project.parent.source.file in snapshot.parent_contents
            out.add(
                src,
                "maven",
                project.parent.gav.split(":")[1],
                "parent",
                module,
                "inherits_external" if external else "inherits",
                project.parent.gav if external else project.parent.source.module,
            )
        if src.usage == "build" and project.profiles.selected and safe(project.gav):
            out.profile_modules.add(module)
        if plan := lifecycle(project, snapshot, local_candidates):
            out.lifecycles.append(plan)
        out.settings.extend(sites.packaging(project))
        java_version(project, out, sites)
        for node in project.xml.findall("modules/module"):
            name = (node.text or "").strip()
            try:
                child = local(module, name)
                if (
                    child not in by_path
                    or (src.usage == "build" and by_path[child].source.usage != "build")
                    or child == module
                    or field(project.xml, "packaging") != "pom"
                ):
                    raise ValueError("missing module")
            except ValueError:
                out.issue(src.file, "unresolved_module")
                continue
            out.add(src, "maven", name, "module", module, "aggregates", child)
        for ga, entry in direct_jars(project, out):
            node = entry.node
            try:
                version, scope = dependency_values(node, ga, project)
            except ValueError:
                out.maven_issue(src, "unresolved_dependency", entry.location)
                continue
            dep = f"{ga}:{version}"
            usage = "test" if scope == "test" else "production"
            if src.usage != "build":
                usage = src.usage
            symbol = field(node, "artifactId")
            if not safe(symbol):
                out.issue(src.file, "unsafe_value")
                continue
            out.add(
                src,
                "maven",
                symbol,
                "dependency",
                module,
                "declares_dependency",
                dep,
                usage=usage,
                scope=scope,
                technology=TECH.get(ga),
                origin=dependency_origin(project, ga, entry),
            )
            if ga in by_ga:
                targets = [p for p in by_ga[ga] if p.gav == dep]
                if len(targets) != 1 or targets[0] is project:
                    out.maven_issue(src, "unresolved_module_dependency", entry.location)
                    continue
                out.add(
                    src,
                    "maven",
                    symbol,
                    "module_dependency",
                    module,
                    "depends_on",
                    targets[0].source.module,
                    usage=usage,
                    scope=scope,
                )
    _pending_modules(poms, by_path, out)
    out.settings.extend(sites.declarations(poms, out.issues))
    artifacts = {path: p.gav.split(":")[1] for path, p in builds.items()}
    dependencies = {
        path: local_dependencies(p, by_ga, out) for path, p in builds.items()
    }
    return artifacts, dependencies
