"""Resolve Maven declarations in a verified snapshot. Never invoke Maven."""

from __future__ import annotations

import posixpath
import re
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import TYPE_CHECKING
from xml.etree.ElementTree import Element

from .evidence import MAX_PARENT_DEPTH, Collector, Issue, SourceFile, safe
from .records import identifier, parse_xml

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
    incomplete_management: bool = False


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
    if node.find("scope") is None and (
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
    version = resolve(field(node, "version", ver), props)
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


def needs_profile_evaluation(xml: Element) -> bool:
    if xml.find("profiles/profile") is None:
        return False
    groups = xml.findall("profiles")
    if len(groups) != 1 or groups[0].attrib or mixed_content(groups[0]):
        return True
    ids = set()
    try:
        for profile in groups[0]:
            name = field(profile, "id")
            if profile.tag != "profile" or not identifier(name) or name in ids:
                return True
            if not release_plugins_only(profile):
                return True
            ids.add(name)
    except ValueError:
        return True
    return False


def parse_project(text: str) -> Element:
    xml = parse_xml(text)
    if xml.tag not in {"project", NS + "project"}:
        raise ValueError("invalid root")
    normalize_namespaces(xml)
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
    return xml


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


def resolve_management(project: Project, out: Collector) -> None:
    # Maven interpolates after inheritance. Replay the original declarations
    # from the oldest parent so even the management keys use this module's properties.
    lineage = []
    current = project
    while current:
        lineage.append(current)
        current = current.parent

    invalid = {}
    raw_keys: dict[str, tuple[str, str] | None] = {}
    for origin in reversed(lineage):
        external = origin.source.file.startswith("maven:")
        seen = set()
        for node in origin.xml.findall("dependencyManagement/dependencies/dependency"):
            key = "*"
            try:
                kind = field(node, "type", "jar")
                if kind == "pom" and field(node, "scope") == "import":
                    project.incomplete_management = True
                    if external:
                        out.issue(project.source.file, "unresolved_bom_import")
                        continue
                if (kind != "jar" and identifier(kind)) or identifier(
                    field(node, "classifier")
                ):
                    # Distinct Maven type/classifier keys cannot manage a plain jar.
                    out.issue(project.source.file, "unresolved_management")
                    continue
                if external and any(
                    re.fullmatch(r"[\w][\w.-]*", literal := field(node, part))
                    and not safe(literal)
                    for part in ("groupId", "artifactId")
                ):
                    # A rejected literal cannot equal any eligible dependency key.
                    # Do not store the literal or let it mask unrelated declarations.
                    out.issue(project.source.file, "unresolved_management")
                    continue
                key = dependency_key(node, project)
                # Maven performs inheritance before interpolation. Distinct raw
                # keys that only coincide afterwards are not whole-row overrides.
                raw = field(node, "groupId"), field(node, "artifactId")
                if raw_keys.setdefault(key, raw) != raw:
                    raw_keys[key] = None
                    raise ValueError("ambiguous interpolated management")
                if key in seen:
                    raise ValueError("ambiguous management")
                seen.add(key)
                # Inheritance replaces a whole management entry. Only direct
                # dependencies receive defaults from another declaration.
                project.managed[key] = jar_values(node, project)
                invalid.pop(key, None)
            except ValueError:
                # An unresolved managed scope must never fall back to compile.
                project.managed[key] = None
                if key == "*":
                    out.issue(project.source.file, "unresolved_management")
                else:
                    invalid[key] = origin
    # A nearer complete declaration can replace a broken inherited entry.
    for key, origin in invalid.items():
        parent = project.parent
        if origin is project or not (parent and parent.managed.get(key, ()) is None):
            out.issue(project.source.file, "unresolved_management")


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
        if repeats_gav(gav, parent):
            issues.append(Issue(file=source.file, reason="unresolved_parent"))
            continue
        depth = parent.depth + 1 if parent else 0
        project = Project(source, xml, gav, props, {}, parent, depth)
        resolved[module] = project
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


def compiler_settings(project: Project) -> Iterator[tuple[str, str, SourceFile]]:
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
                yield key, field(config, key), source
                if not execution:
                    overridden.add(key)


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
    try:
        for key, raw, origin in compiler_settings(project):
            settings.append((key, "java_" + key, resolve(raw, props), origin))
    except ValueError:
        out.issue(project.source.file, "unresolved_java_version")
        return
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
    while origin and not origin.source.file.startswith("maven:"):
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
            if (
                origin is not project
                and previous is not None
                and previous != declared[ga]
            ):
                # A sibling declaration is not an override. Keep both possible
                # paths. Direct duplicates were already reported by direct_jars.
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


def direct_jars(project: Project, out: Collector) -> Iterator[tuple[str, Element]]:
    """Do not publish either side of a conflicting direct declaration."""
    jars = {}
    for node in project.xml.findall("dependencies/dependency"):
        try:
            ga = dependency_key(node, project)
            if (
                field(node, "type", "jar") != "jar"
                or node.find("classifier") is not None
            ):
                raise ValueError("unsupported dependency")
            jars[ga] = None if ga in jars else node
        except ValueError:
            out.issue(project.source.file, "unresolved_dependency")
    for ga, node in jars.items():
        if node is None:
            out.issue(project.source.file, "unresolved_dependency")
        else:
            yield ga, node


def extract_maven(
    snapshot: Snapshot, out: Collector
) -> tuple[dict[str, str], LocalDependencies]:
    by_path = resolve_projects(snapshot, project_files(snapshot), out.issues)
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
        java_version(project, out)
        if needs_profile_evaluation(project.xml):
            out.issue(src.file, "profiles_not_evaluated")
        origin = project.parent
        while origin:
            if origin.source.file in snapshot.parent_contents:
                if needs_profile_evaluation(origin.xml):
                    out.issue(src.file, "profiles_not_evaluated")
                if origin.xml.find("dependencies/dependency") is not None:
                    out.issue(src.file, "unsupported_parent_dependencies")
            origin = origin.parent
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
        for ga, node in direct_jars(project, out):
            try:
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
