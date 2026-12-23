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
    module = reference.owner(name)
    kind = reference.imports.source_kind(path, module)
    if kind != "unchecked":
        return kind
    # The pilot includes conventional layouts with an external parent. Check
    # the local test roots even when the full Maven layout cannot be resolved.
    relative = path.relative_to(module)
    if len(relative.parts) != 1 and not relative.is_relative_to("src/main/java"):
        return "unchecked"
    pom = str(PurePosixPath(module) / "pom.xml")
    if pom in reference.files:
        project = reference.poms.get(pom)
        if project is None:
            return "unchecked"
        tests = project.findall("build/testSourceDirectory")
        for node in [*tests, *additional_tests(project, False)]:
            if literal(node) in relative.parents:
                return "test_source"
    return "production"


def shadowed(reference, path, targets, signature):
    """Withhold credit for framework impostors or competing method labels."""
    for name, file in reference.files.items():
        if name == path or not name.endswith(".java") or reference.test_source(name):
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
        item["technology"] != "Spring Batch"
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
        usage = source_kind(reference, path)
        if usage != "production":
            return "test_source" if usage == "test_source" else "unchecked"
        lines = code(raw)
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
        if re.findall(IDENTIFIER, parameters).count(argument) != 1:
            return WRONG
        if not re.search(
            rf"(?:^|,)\s*JobRepository\s+{re.escape(argument)}\s*(?:,|$)", parameters
        ):
            return WRONG
    return "supported"
