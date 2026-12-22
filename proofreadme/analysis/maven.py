"""Resolve only local Maven declarations. Never invoke Maven or read relativePath."""

import posixpath
import re
from collections import defaultdict
from dataclasses import dataclass
from xml.etree.ElementTree import Element

from .evidence import Collector, SourceFile, safe
from .records import identifier, parse_xml
from .scanner import Snapshot

NS = "{http://maven.apache.org/POM/4.0.0}"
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
    parent: "Project | None"


def field(node: Element, key: str, default: str = "") -> str:
    children = node.findall(key)
    if not children:
        return default
    if len(children) > 1 or len(children[0]):
        raise ValueError("invalid field")
    return (children[0].text or "").strip()


def resolve(value: str, properties: dict[str, tuple[str, SourceFile]]) -> str:
    # Substitute whole references only. Never evaluate environment or system properties.
    for _ in range(12):
        match = re.fullmatch(r"\$\{([\w.-]+)\}", value)
        if not match:
            return value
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
        value = properties.get(match[1], ("", None))[0]
    return ""


def local(module: str, path: str) -> str:
    if not re.fullmatch(r"[\w.-]+(?:/[\w.-]+)*", path):
        raise ValueError("invalid path")
    target = posixpath.normpath(posixpath.join(module, path))
    if target == ".." or target.startswith("../"):
        raise ValueError("outside root")
    return target


def coordinate(node: Element, props: dict, parent: Project | None = None) -> str:
    defaults = parent.gav.split(":") if parent else ["", "", ""]
    values = [
        resolve(field(node, k, d), props)
        for k, d in zip(("groupId", "artifactId", "version"), defaults, strict=True)
    ]
    if not all(identifier(s) for s in values) or not field(node, "artifactId"):
        raise ValueError("invalid coordinate")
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


def projects(snapshot: Snapshot, out: Collector) -> dict[str, Project]:
    roots = {}
    resolved: dict[str, Project] = {}
    failed = set()
    for file, text in snapshot.contents.items():
        source = snapshot.files[file]
        if source.build_tool != "Maven":
            continue
        try:
            roots[source.module] = (source, parse_project(text))
        except ValueError:
            out.issue(file, "invalid_pom")

    def visit(module: str, chain: set[str]) -> Project | None:
        if module in resolved:
            return resolved[module]
        if (
            module in failed
            or module not in roots
            or module in chain
            or len(chain) > 48
        ):
            return None
        source, xml = roots[module]
        parent = None
        header = xml.find("parent")
        if header is not None:
            try:
                path = local(module, field(header, "relativePath", "../pom.xml"))
                folder = (
                    posixpath.dirname(path) or "."
                    if posixpath.basename(path) == "pom.xml"
                    else path
                )
                parent = visit(folder, chain | {module})
                if (
                    not parent
                    or (source.usage == "build" and parent.source.usage != "build")
                    or coordinate(header, {}) != parent.gav
                    or field(parent.xml, "packaging") != "pom"
                ):
                    raise ValueError("missing or mismatched parent")
            except ValueError:
                out.issue(source.file, "unresolved_parent")
                failed.add(module)
                return None
        props = parent.properties.copy() if parent else {}
        for node in xml.findall("properties/*"):
            props[node.tag] = ((node.text or "").strip(), source)
        try:
            gav = coordinate(xml, props, parent)
        except ValueError:
            out.issue(source.file, "invalid_pom")
            failed.add(module)
            return None
        for name, value in zip(
            ("groupId", "artifactId", "version"), gav.split(":"), strict=True
        ):
            props["project." + name] = (value, source)
        project = Project(source, xml, gav, props, {}, parent)
        resolve_management(project, out)
        resolved[module] = project
        return project

    for module in sorted(roots):
        visit(module, set())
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


def extract_maven(snapshot: Snapshot, out: Collector) -> dict[str, str]:
    by_path = projects(snapshot, out)
    by_ga = defaultdict(list)
    for item in by_path.values():
        if item.source.usage == "build":
            by_ga[item.gav.rsplit(":", 1)[0]].append(item)
    for module, project in by_path.items():
        src = project.source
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
    return {
        path: p.gav.split(":")[1]
        for path, p in by_path.items()
        if p.source.usage == "build"
    }
