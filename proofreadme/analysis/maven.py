"""Resolve only local Maven declarations. Never invoke Maven or read relativePath."""

from __future__ import annotations

import posixpath
import re
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import TYPE_CHECKING
from xml.etree.ElementTree import Element

from .evidence import Collector, Issue, SourceFile, safe
from .records import identifier, parse_xml

if TYPE_CHECKING:
    from .scanner import Snapshot

NS = "{http://maven.apache.org/POM/4.0.0}"
COORDINATES = ("groupId", "artifactId", "version")
PROJECT_FIELDS = {"project." + name for name in COORDINATES}
MAX_INTERPOLATION = 12
MAX_PARENT_DEPTH = 48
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


def field(node: Element, key: str, default: str = "") -> str:
    children = node.findall(key)
    if not children:
        return default
    if len(children) > 1 or len(children[0]):
        raise ValueError("invalid field")
    return (children[0].text or "").strip()


def property_key(value: str) -> str | None:
    """Return a permitted whole reference, None for literals, or "" for blocked keys."""
    match = re.fullmatch(r"\$\{([\w.-]+)\}", value)
    if not match:
        return None
    # Unsupported model expressions cannot be proven by a same-named property.
    if match[1].startswith(("project.", "pom.")):
        return match[1] if match[1] in PROJECT_FIELDS else ""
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


def resolve(value: str, properties: dict[str, tuple[str, SourceFile]]) -> str:
    seen = set()
    for _ in range(MAX_INTERPOLATION):
        key = property_key(value)
        if key is None:
            return value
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
    props = project.properties
    managed = project.managed.get(ga, ("", "compile"))
    if managed is None or ("*" in project.managed and node.find("scope") is None):
        raise ValueError("unknown management")
    ver, scope = managed
    version = resolve(field(node, "version", ver), props)
    scope = resolve(field(node, "scope", scope), props)
    if (
        not identifier(version)
        or version in {"LATEST", "RELEASE"}
        or scope not in {"test", "compile", "runtime", "provided"}
        or field(node, "type", "jar") != "jar"
        or node.find("classifier") is not None
    ):
        raise ValueError("unresolved dependency")
    return version, scope


def parse_project(text: str) -> Element:
    xml = parse_xml(text)
    if xml.tag not in {"project", NS + "project"}:
        raise ValueError("invalid root")
    if xml.tag.startswith(NS):
        for item in xml.iter():
            item.tag = (
                item.tag.removeprefix(NS) if item.tag.startswith(NS) else "_foreign"
            )
    if field(xml, "modelVersion") != "4.0.0":
        raise ValueError("unsupported model")
    for key in (
        "parent",
        "modules",
        "properties",
        "dependencies",
        "dependencyManagement",
    ):
        if len(xml.findall(key)) > 1:
            raise ValueError("duplicate section")
    return xml


def local_only(node: Element) -> bool:
    # Only an explicit false may remove a test exclusion in a descendant.
    flags = node.findall("inherited")
    return (
        len(flags) == 1
        and not len(flags[0])
        and (flags[0].text or "").strip().lower() == "false"
    )


def additional_tests(xml: Element, *, inherited: bool) -> Iterator[Element | None]:
    """None indicates a missing or malformed build-helper source list."""
    for plugin in xml.findall("build/plugins/plugin"):
        if (
            (inherited and local_only(plugin))
            or field(plugin, "groupId") != "org.codehaus.mojo"
            or field(plugin, "artifactId") != "build-helper-maven-plugin"
        ):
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
    models = resolve_projects(poms, [])
    tests, layouts = {}, {}
    standard, extras = {}, {}
    for src, xml in poms:
        if xml is None:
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


def resolve_management(project: Project, out: Collector) -> None:
    # Maven interpolates after inheritance. Replay the original declarations
    # from the oldest parent so even the management keys use this module's properties.
    lineage = []
    current = project
    while current:
        lineage.append(current)
        current = current.parent

    for origin in reversed(lineage):
        for node in origin.xml.findall("dependencyManagement/dependencies/dependency"):
            key = "*"
            try:
                key = dependency_key(node, project)
                project.managed[key] = dependency_values(node, key, project)
            except ValueError:
                # An unresolved managed scope must never fall back to compile.
                project.managed[key] = None
                # Report a newly invalid override at the child without repeating
                # an unchanged diagnostic for every descendant.
                parent = project.parent
                already_invalid = (
                    parent and key in parent.managed and parent.managed[key] is None
                )
                if origin is project or not already_invalid:
                    out.issue(project.source.file, "unresolved_management")


def project_files(snapshot: Snapshot) -> Iterator[tuple[SourceFile, Element | None]]:
    """Visit each POM once, parents before children. Cycles have no resolved parent."""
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
    poms: Iterable[tuple[SourceFile, Element | None]], issues: list[Issue]
) -> dict[str, Project]:
    resolved: dict[str, Project] = {}
    for source, xml in poms:
        if xml is None:
            issues.append(Issue(file=source.file, reason="invalid_pom"))
            continue
        module = source.module
        parent = None
        header = xml.find("parent")
        if header is not None:
            try:
                parent = resolved.get(parent_module(module, header))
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
        props = parent.properties.copy() if parent else {}
        for node in xml.findall("properties/*"):
            # A malformed local declaration must still mask any inherited value.
            duplicate = node.tag in props and props[node.tag][1] == source
            raw = "" if duplicate or len(node) else (node.text or "").strip()
            props[node.tag] = (raw, source)
        try:
            gav = coordinate(xml, source, props, parent)
        except ValueError:
            issues.append(Issue(file=source.file, reason="invalid_pom"))
            continue
        depth = parent.depth + 1 if parent else 0
        project = Project(source, xml, gav, props, {}, parent, depth)
        resolved[module] = project
    return resolved


def java_version(project: Project, out: Collector) -> None:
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
            settings.append((key, relation, resolve(raw, props), origin))
    current = project
    while current:
        for plugin in current.xml.findall("build//plugin"):
            if plugin.findtext("artifactId", "").strip() != "maven-compiler-plugin":
                continue
            for key in ("release", "source", "target"):
                for node in plugin.findall(".//configuration/" + key):
                    raw = (node.text or "").strip()
                    settings.append(
                        (key, "java_" + key, resolve(raw, props), current.source)
                    )
        current = current.parent
    if not settings:
        return
    key, relation, value, origin = settings[0]
    if len({s[2] for s in settings}) != 1 or not re.fullmatch(
        r"(?:1\.)?[1-9]\d?", value
    ):
        out.issue(project.source.file, "unresolved_java_version")
        return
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
    while origin:
        declared = {}
        for node in origin.xml.findall("dependencies/dependency"):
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
                    out.issue(project.source.file, "unresolved_dependency")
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
            if previous is not None and previous != declared[ga]:
                # A sibling declaration is not an override. Keep both possible
                # paths for Java conflict detection, regardless of XML order.
                out.issue(project.source.file, "unresolved_dependency")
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


def extract_maven(
    snapshot: Snapshot, out: Collector
) -> tuple[dict[str, str], LocalDependencies]:
    by_path = resolve_projects(project_files(snapshot), out.issues)
    by_ga = defaultdict(list)
    for item in by_path.values():
        if item.source.usage == "build":
            by_ga[item.gav.rsplit(":", 1)[0]].append(item)
    for module, project in by_path.items():
        resolve_management(project, out)
        src = project.source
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
            out.add(
                src,
                "maven",
                project.parent.gav.split(":")[1],
                "parent",
                module,
                "inherits",
                project.parent.source.module,
            )
        java_version(project, out)
        if project.xml.find("profiles/profile") is not None:
            out.issue(src.file, "profiles_not_evaluated")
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
        for node in project.xml.findall("dependencies/dependency"):
            try:
                ga = dependency_key(node, project)
                version, scope = dependency_values(node, ga, project)
            except ValueError:
                out.issue(src.file, "unresolved_dependency")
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
            )
            if ga in by_ga:
                targets = [p for p in by_ga[ga] if p.gav == dep]
                if len(targets) != 1 or targets[0] is project:
                    out.issue(src.file, "unresolved_module_dependency")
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
    builds = {path: p for path, p in by_path.items() if p.source.usage == "build"}
    artifacts = {path: p.gav.split(":")[1] for path, p in builds.items()}
    dependencies = {
        path: local_dependencies(p, by_ga, out) for path, p in builds.items()
    }
    return artifacts, dependencies
