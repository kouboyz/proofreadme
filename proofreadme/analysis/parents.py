"""Bind local parent declarations to complete, bounded, offline POM chains."""

from __future__ import annotations

from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING
from xml.etree.ElementTree import Element

from .. import parent_poms
from .evidence import MAX_EXTERNAL_DEPTH, ExternalBom, ExternalParent, SourceFile
from .maven import COORDINATES, additional_tests, external_imports, field, parse_project
from .records import identifier

if TYPE_CHECKING:
    from .scanner import Snapshot


# Treat deployed relativePath declarations as metadata only. Bind the exact
# parent and spelling, including omission, to each pinned Helidon release POM.
HELIDON_301 = {
    "io.helidon.applications:helidon-mp:3.0.1": (
        "io.helidon.applications:helidon-applications-project:3.0.1",
        None,
    ),
    "io.helidon.applications:helidon-applications-project:3.0.1": (
        "io.helidon:helidon-dependencies:3.0.1",
        "../dependencies/pom.xml",
    ),
    "io.helidon:helidon-dependencies:3.0.1": (
        "io.helidon:helidon-bom:3.0.1",
        "../bom/pom.xml",
    ),
    "io.helidon:helidon-bom:3.0.1": (
        "io.helidon:helidon-parent:3.0.1",
        "../parent/pom.xml",
    ),
    "io.helidon:helidon-parent:3.0.1": (None, None),
}


def parent_gav(header: Element) -> str:
    values = [field(header, key) for key in COORDINATES]
    if not all(identifier(v) for v in values):
        raise ValueError("non-literal parent")
    return ":".join(values)


def request(snapshot: Snapshot, source: SourceFile, header: Element) -> str | None:
    # Empty disables local lookup. An explicit nonempty path is local-only.
    # With an omitted path, a present but invalid local POM must not be bypassed.
    if header.find("relativePath") is not None:
        if field(header, "relativePath"):
            return None
    elif source.module != ".":
        path = str(PurePosixPath(source.module).parent / "pom.xml")
        if path in snapshot.files or any(i.file == path for i in snapshot.issues):
            return None
    return parent_gav(header)


def check_model(text: str, gav: str) -> str | None:
    """A deployed parent cannot redirect us into the target's filesystem."""
    xml = parse_project(text)
    header = xml.find("parent")
    ancestor = parent_gav(header) if header is not None else None
    relative = None
    if header is not None and header.find("relativePath") is not None:
        relative = field(header, "relativePath")
    if gav in HELIDON_301:
        if (ancestor, relative) != HELIDON_301[gav]:
            raise ValueError("unexpected Helidon parent declaration")
    elif relative:
        raise ValueError("unsupported external path")
    defaults = ancestor.split(":") if ancestor else ["", "", ""]
    defaults[1] = ""
    actual = ":".join(
        field(xml, key, default)
        for key, default in zip(COORDINATES, defaults, strict=True)
    )
    if actual != gav or field(xml, "packaging") != "pom":
        raise ValueError("wrong parent")
    # The bounded external model does not confer source roots on local code.
    if (
        xml.find("build/sourceDirectory") is not None
        or xml.find("build/testSourceDirectory") is not None
        or any(True for _ in additional_tests(xml, inherited=True))
    ):
        raise ValueError("unsupported source layout")
    return ancestor


def load_parents(snapshot: Snapshot, cache: Path) -> None:
    """Only complete chains affect the snapshot. Memoize failed reads as well."""
    try:
        approved = parent_poms.pins()
    except (OSError, ValueError, RecursionError):
        return
    models: dict[str, tuple[str, str | None] | None] = {}

    def load_chain(gav: str) -> list[parent_poms.ParentPin]:
        chain = []
        contents = {}
        while gav:
            name = "maven:" + gav
            if name in contents or len(chain) >= MAX_EXTERNAL_DEPTH:
                raise ValueError("invalid chain")
            pin = approved.get(gav)
            if pin is None:
                raise ValueError("unapproved POM")
            if gav not in models:
                models[gav] = None
                raw = parent_poms.read_pom(cache, pin)
                models[gav] = raw, check_model(raw, gav)
            model = models[gav]
            if model is None:
                raise ValueError("invalid POM")
            chain.append(pin)
            contents[name], gav = model
        # Supply each verified ancestor once, oldest first.
        for name in reversed(contents):
            snapshot.parent_contents[name] = contents[name]
        return chain

    for path, text in snapshot.contents.items():
        source = snapshot.files[path]
        if source.build_tool != "Maven":
            continue
        try:
            header = parse_project(text).find("parent")
            if header is None or not (gav := request(snapshot, source, header)):
                continue
            snapshot.external_parents[path] = ExternalParent(
                file=path, chain=load_chain(gav)
            )
        except (OSError, ValueError):
            # Normal local resolution will report unresolved_parent at the child.
            continue

    # Resolve each new import in its own model, after its parents are available.
    # Never expand to the rest of the cache or consult the target's repositories.
    for _ in range(MAX_EXTERNAL_DEPTH):
        before = len(snapshot.external_boms)
        for gav in external_imports(snapshot):
            if gav not in approved or gav in snapshot.external_boms:
                continue
            try:
                snapshot.external_boms[gav] = ExternalBom(chain=load_chain(gav))
            except (OSError, ValueError):
                continue
        if len(snapshot.external_boms) == before:
            break
