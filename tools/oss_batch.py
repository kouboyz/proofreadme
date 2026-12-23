"""A bounded lexical witness for the pilot's hand-anchored Bean methods."""

import re
from pathlib import PurePosixPath

from .oss_imports import (
    IDENTIFIER,
    IMPORT,
    additional_tests,
    code,
    declaration,
    literal,
)

CORE = "org.springframework.batch.core"
BEAN = "org.springframework.context.annotation.Bean"
REPOSITORY = f"{CORE}.repository.JobRepository"
WRONG = "wrong_batch_declaration"
TYPE = re.compile(rf"\b(?:class|interface|record|enum)\s+({IDENTIFIER})")
# Only a direct return with simple, unnested calls ending in build().
CALL = rf"\.\s*(?:<[\w, ]+>)?(?!(?:name|build)\(){IDENTIFIER}\([^(){{}};]*\)"
CHAIN = rf"(?:\s*{CALL})*\s*\.build\(\);"


def source_kind(reference, name):
    path = PurePosixPath(name)
    if path.is_relative_to("android"):
        return "excluded"
    module = reference.owner(name)
    boundary = next(
        (p for p in path.parents if p in reference.imports.boundaries), None
    )
    relative = path.relative_to(module)
    if boundary is None:
        # Single-unit synthetic inputs have no build file.
        if relative.is_relative_to("src/test"):
            return "test_source"
        if len(relative.parts) == 1 or relative.is_relative_to("src/main/java"):
            return "production"
        return "unchecked"

    project = reference.poms.get(str(boundary / "pom.xml"))
    if boundary != PurePosixPath(module) or project is None or project.tag != "project":
        return "unchecked"
    if len(project.findall("build")) > 1 or len(project.findall("parent")) > 1:
        return "unchecked"
    if reference.imports.layouts.get(module) is not None:
        return reference.imports.source_kind(path, module)

    # The pinned Batch project has an external parent. Allow the conventional
    # local tree only when the parent is explicitly external and the local
    # layout is unambiguous. Never fall back across a nested build.
    tests = project.findall("build/testSourceDirectory")
    roots = project.findall("build/sourceDirectory")
    if len(tests) > 1 or len(roots) > 1:
        return "unchecked"
    for node in [*tests, *additional_tests(project, False)]:
        if literal(node) in relative.parents:
            return "test_source"
    if relative.is_relative_to("src/test"):
        return "test_source"
    parent = project.find("parent")
    if (
        parent is None
        or parent.findtext("relativePath", "../pom.xml").strip()
        or not all(v and "$" not in v for v in reference.coordinates(parent))
        or (roots and literal(roots[0]) != PurePosixPath("src/main/java"))
        or not relative.is_relative_to("src/main/java")
    ):
        return "unchecked"
    return "production"


def shadowed(reference, path, targets, signature):
    """Withhold credit for framework impostors or competing method labels."""
    for name, file in reference.files.items():
        if name == path or not name.endswith(".java"):
            continue
        # An unconventional path alone cannot rule out a source-defined
        # framework type. Skip only known tests and out-of-scope Android code.
        if (
            PurePosixPath(name).is_relative_to("android")
            or source_kind(reference, name) == "test_source"
        ):
            continue
        body = "\n".join(code(file.read_text()))
        package = re.search(r"\bpackage\s+([^;]+);", body)
        prefix = "".join(package[1].split()) + "." if package else ""
        if any(prefix + t in targets for t in TYPE.findall(body)):
            return True
        if reference.owner(path) == reference.owner(name) and signature.search(body):
            return True
    return False


def supported_layout(reference, path, lines, owner, kind, value, literal):
    """Only simple public classes with ordinary, single-type imports."""
    body = "\n".join(lines)
    name = kind.title()
    builder = name + "Builder"
    imports = set()
    for header in lines[: owner[1] - 1]:
        if re.search(r"\bimport\b", header):
            match = IMPORT.fullmatch(header.strip())
            if not match:
                return False
            imports.add(match[1])
    expected = {BEAN, f"{CORE}.{kind}.{name}"}
    # Legacy literal anchors also allow a Builder without an explicit import.
    peers = set()
    if not literal or any(i.endswith("." + builder) for i in imports):
        expected.add(f"{CORE}.{kind}.builder.{builder}")
    else:
        peers.add(owner[0].rpartition(".")[0] + "." + builder)
    if not literal:
        expected.add(REPOSITORY)
    short = {t.split(".")[-1] for t in expected}
    signature = re.compile(rf"\b{name}\s+{re.escape(value)}\s*\(")
    return (
        {i for i in imports if i.split(".")[-1] in short} == expected
        and re.fullmatch(rf"public class {IDENTIFIER}\s*{{", lines[owner[1] - 1])
        and len(TYPE.findall(body)) == 1
        and owner[0].split(".")[-1] not in short | {builder}
        and len(signature.findall(body)) == 1
        and not shadowed(reference, path, expected | peers, signature)
    )


def check_bean(reference, item, groups):
    path, line = item["file"], item["line"]
    value = item["value"]
    try:
        usage = source_kind(reference, path)
    except ValueError:
        return "unchecked"
    if usage != "production":
        return "test_source" if usage == "test_source" else "unchecked"
    if reference.owner(path) != item["module"]:
        return "wrong_module"
    matches = [
        (kind, start)
        for _, kind, name, file, start in groups
        if kind in {"job", "step"} and path == file and name == value
    ]
    if not matches:
        # A different value on a known signature is a contradiction. Other
        # declarations are outside the bounded set of reference locations.
        if any((path, line) == (p, n) for _, _, _, p, n in groups):
            return WRONG
        return "unchecked"
    if len(matches) != 1:
        return "unchecked"
    ((kind, start),) = matches
    literal = item["relation"] == f"defines_{kind}"
    if (
        item.get("technology") != "Spring Batch"
        or type(line) is not int
        or item.get("symbol", value if literal else None) != value
        or (literal and line <= start)
        or (
            not literal
            and (item["relation"] != f"declares_{kind}_bean" or line != start)
        )
    ):
        return WRONG

    raw = reference.files[path].read_text()
    try:
        # A literal next to an identifier is not whitespace. Preserve a
        # non-identifier token without retaining any of the literal's value.
        lines = code(raw, literal_marker='""')
        owner = declaration(lines)
        if not owner or not 2 <= start <= len(lines) or owner[1] >= start:
            return "unchecked"
        if owner[0] != item["subject"]:
            return WRONG
        prefix = "\n".join(lines[: start - 2])
        if prefix.count("{") - prefix.count("}") != 1:
            return "unchecked"
        if not supported_layout(reference, path, lines, owner, kind, value, literal):
            return "unchecked"
    except ValueError:
        return "unchecked"

    name = kind.title()
    builder = name + "Builder"
    if lines[start - 2].strip() != "@Bean":
        return WRONG
    # Match the actual text (including a possible literal) only for a real,
    # unmasked signature. Never accept another return or a nested block.
    signature = rf"public\s+{name}\s+{re.escape(value)}\("
    if not re.match(signature, lines[start - 1].strip()):
        return WRONG
    source = raw.split("\n") if literal else lines
    method = "\n".join(source[start - 1 :]).split("}", 1)[0].strip()
    match = re.fullmatch(
        signature
        + rf"([\w\s.,<>$]*)\)\s*{{\s*return\s+new\s+{builder}\(([^(){{}};]*)\)"
        + CHAIN,
        method,
    )
    if not match:
        return "unchecked"
    parameters, argument = match.groups()
    if literal:
        if line != start + method.count("\n", 0, match.start(2)):
            return WRONG
        if not re.fullmatch(rf'"{re.escape(value)}"(?:,\s*{IDENTIFIER})?', argument):
            return WRONG
    else:
        # code() masks comments with whitespace. Trim only the edges so that
        # separate tokens (including a split identifier) cannot become one.
        argument = argument.strip()
        if not re.fullmatch(IDENTIFIER, argument):
            return "unchecked"
        occurrences = re.findall(IDENTIFIER, parameters).count(argument)
        if not occurrences:
            return WRONG
        formal = re.search(
            rf"(?:^|,)\s*(?:final\s+)?({IDENTIFIER}(?:\.{IDENTIFIER})*)"
            rf"\s+{re.escape(argument)}\s*(?:,|$)",
            parameters,
        )
        if occurrences != 1 or not formal:
            return "unchecked"
        if formal[1] not in {"JobRepository", REPOSITORY}:
            return WRONG
    return "supported"
