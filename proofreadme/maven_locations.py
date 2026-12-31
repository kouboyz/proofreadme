"""Read project coordinates back from XML without trusting extracted values."""

from dataclasses import dataclass
from xml.etree.ElementTree import Element

from .analysis.evidence import SourceFile
from .analysis.maven import (
    COORDINATES,
    MAX_INTERPOLATION,
    MAX_PARENT_DEPTH,
    ParentBudget,
    Profiles,
    field,
    parent_key,
    profiles,
    project_files,
    property_key,
    repeats_gav,
    source_path,
)
from .analysis.records import identifier
from .analysis.scanner import Snapshot


@dataclass
class Declaration:
    source: SourceFile
    xml: Element
    parent: "Declaration | None"
    gav: str
    depth: int
    profiles: Profiles


def expand(value: str, project: Declaration, fields: dict[str, str]) -> str:
    # Unlike the extractor's flat effective map, start each lookup at the
    # referencing project and follow only verified local parent declarations.
    visited = set()
    for _ in range(MAX_INTERPOLATION):
        if identifier(value):
            return value
        key = property_key(value)
        if not key:
            break
        origin = project
        if key in fields:
            value = fields[key]
        else:
            path = "properties/" + key
            while origin:
                if any(p.find(path) is not None for _, p in origin.profiles.unresolved):
                    raise ValueError("uncertain property")
                layers = list(origin.profiles.layers(origin.xml))
                match = next(
                    (p for _, p in reversed(layers) if p.find(path) is not None), None
                )
                if match is not None:
                    value = field(match, path)
                    break
                origin = origin.parent
            else:
                raise ValueError("missing property")
        step = (origin.source.file, key)
        if step in visited:
            break
        visited.add(step)
    raise ValueError("unresolved coordinate")


def project_locations(snapshot: Snapshot) -> dict[str, Declaration]:
    declarations: dict[str, Declaration] = {}
    budget = ParentBudget(snapshot)
    for source, xml in project_files(snapshot):
        if xml is None:
            continue
        header = xml.find("parent")
        parent = None
        defaults = {}
        try:
            if header is not None:
                parent = declarations.get(parent_key(snapshot, source, header))
                defaults = {name: field(header, name) for name in COORDINATES}
                if (
                    not parent
                    or parent.depth >= MAX_PARENT_DEPTH
                    or ":".join(defaults.values()) != parent.gav
                    or field(parent.xml, "packaging") != "pom"
                    or (source.usage == "build" and parent.source.usage != "build")
                ):
                    continue
                del defaults["artifactId"]
            budget.check(source, xml, parent.source if parent else None)
            fields = {
                "project." + name: field(xml, name, defaults.get(name, ""))
                for name in COORDINATES
            }
            depth = parent.depth + 1 if parent else 0
            declaration = Declaration(
                source, xml, parent, "", depth, profiles(xml, snapshot.maven_profile)
            )
            declaration.gav = ":".join(
                expand(v, declaration, fields) for v in fields.values()
            )
            if repeats_gav(declaration.gav, parent):
                continue
            declarations[source.module] = declaration
        except ValueError:
            # Invalid POMs cannot support a claim. Other modules remain traceable.
            continue
    return {
        key: value
        for key, value in declarations.items()
        if key not in snapshot.parent_contents
    }


def source_location(project: Declaration) -> tuple[str, str] | None:
    """Walk the verified declarations back to the nearest literal override."""
    if project.source.usage != "build":
        return None
    current = project
    while current is not None:
        nodes = current.xml.findall("build/sourceDirectory")
        if nodes:
            if (
                len(current.xml.findall("build")) != 1
                or len(nodes) != 1
                or len(nodes[0])
            ):
                return None
            try:
                path = source_path((nodes[0].text or "").strip())
            except ValueError:
                return None
            return current.source.file, str(path)
        current = current.parent
    return None
