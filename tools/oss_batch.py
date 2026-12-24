"""A bounded lexical witness for the pilot's hand-anchored Bean methods."""

import re
from pathlib import PurePosixPath

from .oss_imports import (
    IDENTIFIER,
    IMPORT,
    code,
    declaration,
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
    scope = reference.declaration_scope(name)
    if scope != "production":
        return scope
    if any(p in reference.imports.boundaries for p in path.parents):
        return scope
    # A standalone synthetic witness must be a single unit or use the
    # conventional main tree. An arbitrary directory does not prove ownership.
    if len(path.parts) == 1 or path.is_relative_to("src/main/java"):
        return scope
    return "unchecked"


def competing_method(body, signature):
    """Only disregard a peer when its own declaration rules out a collision."""
    bean = r"@\s*(?:[\w$]+\s*\.\s*)*Bean\b"
    matches = list(signature.finditer(body))
    if not matches or not re.search(bean, body):
        return False
    if len(matches) != 1:
        return True
    match = matches[0]
    # Inspect direct members of a single class. Annotation arguments may
    # contain array initializers, so ignore braces inside parentheses.
    start = depth = parentheses = classes = 0
    member = None
    local = set()
    for mark in re.finditer(r"[(){};]", body):
        token = mark[0]
        if token == "(":
            parentheses += 1
        elif token == ")":
            parentheses -= 1
        elif not parentheses:
            header = body[start : mark.start()]
            if token == "{" and not depth:
                classes += 1
            if depth == 1 and token != "}":
                if start <= match.start() < mark.start():
                    member = body[start : match.start()]
                if token == "{":
                    local.update(TYPE.findall(header))
            depth += (token == "{") - (token == "}")
            start = mark.end()
    if classes != 1 or member is None or parentheses or depth:
        return True
    if not re.search(bean, member):
        return False
    result = match[1]
    if member.rstrip().endswith("."):
        return True
    # A nested type or method type parameter hides an unused Spring import.
    return result not in local and not re.search(rf"<\s*{result}\s*>\s*$", member)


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
        if reference.owner(path) == reference.owner(name) and competing_method(
            body, signature
        ):
            return True
    return False


def supported_layout(reference, path, lines, owner, kind, value, literal, qualified):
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
    if qualified:
        # A type named org can hide the first component of the apparent FQN.
        if any(i.endswith(".org") for i in imports) or owner[0].endswith(".org"):
            return False
        peers.update({owner[0].rpartition(".")[0] + ".org", REPOSITORY})
    elif not literal:
        expected.add(REPOSITORY)
    short = {t.split(".")[-1] for t in expected}
    signature = re.compile(rf"\b({name})\s+{re.escape(value)}\s*\(")
    return (
        {i for i in imports if i.split(".")[-1] in short} == expected
        and re.fullmatch(rf"public class {IDENTIFIER}\s*{{", lines[owner[1] - 1])
        and len(TYPE.findall(body)) == 1
        and owner[0].split(".")[-1] not in short | {builder}
        and len(signature.findall(body)) == 1
        and not shadowed(reference, path, expected | peers, signature)
    )


def parameter_types(parameters):
    """Read names only at the ends of complete formal declarations."""
    if not parameters.strip():
        return {}
    formals = {}
    start = depth = 0
    for index, token in enumerate(parameters + ","):
        if token == "<":
            depth += 1
        elif token == ">":
            depth -= 1
            if depth < 0:
                raise ValueError("unmatched generic")
        elif token == "," and not depth:
            formal = re.fullmatch(
                rf"(?:final\s+)?({IDENTIFIER}(?:\.{IDENTIFIER})*(?:\s*<.+>)?)\s+({IDENTIFIER})",
                parameters[start:index].strip(),
                re.DOTALL,
            )
            if not formal or formal[2] in formals:
                raise ValueError("unsupported or duplicate parameter")
            formals[formal[2]] = formal[1]
            start = index + 1
    if depth:
        raise ValueError("unclosed generic")
    return formals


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
        or (literal and line < start)
        or (
            not literal
            and (item["relation"] != f"declares_{kind}_bean" or line != start)
        )
    ):
        return WRONG

    try:
        raw = reference.files[path].read_text()
        # Keep only the exact expected literal, never matches inside comments,
        # text blocks or another string. Other literals remain non-identifiers.
        lines = code(
            raw, literal_marker='""', expected_literal=f'"{value}"' if literal else None
        )
        owner = declaration(lines)
        if not owner or not 2 <= start <= len(lines) or owner[1] >= start:
            return "unchecked"
        if owner[0] != item["subject"]:
            return WRONG
        prefix = "\n".join(lines[: start - 2])
        if prefix.count("{") - prefix.count("}") != 1:
            return "unchecked"
    except ValueError:
        return "unchecked"

    name = kind.title()
    builder = name + "Builder"
    if not re.fullmatch(r"@\s*Bean", lines[start - 2].strip()):
        return WRONG
    signature = rf"public\s+{name}\s+{re.escape(value)}\s*\("
    if not re.match(signature, lines[start - 1].strip()):
        return WRONG
    method = "\n".join(lines[start - 1 :]).split("}", 1)[0].strip()
    match = re.fullmatch(
        signature
        + rf"([\w\s.,<>$]*)\)\s*{{\s*return\s+new\s+{builder}\s*\(\s*([^(){{}};]*)\)"
        + CHAIN,
        method,
    )
    if not match:
        return "unchecked"
    parameters, argument = match.groups()
    argument = argument.strip()
    qualified = False
    if literal:
        if line != start + method.count("\n", 0, match.start(2)):
            return WRONG
        # An unsupported expression cannot prove that a name is wrong.
        token = re.fullmatch(rf'("[^"]*")(?:\s*,\s*{IDENTIFIER})?', argument)
        if not token:
            return WRONG if re.fullmatch(IDENTIFIER, argument) else "unchecked"
        if token[1] != f'"{value}"':
            return WRONG
    else:
        if not re.fullmatch(IDENTIFIER, argument):
            return "unchecked"
        try:
            formals = parameter_types(parameters)
        except ValueError:
            return "unchecked"
        if argument not in formals:
            return WRONG
        repository = formals[argument]
        if "<" in repository:
            return "unchecked"
        if repository not in {"JobRepository", REPOSITORY}:
            return WRONG
        qualified = repository == REPOSITORY
    try:
        if not supported_layout(
            reference, path, lines, owner, kind, value, literal, qualified
        ):
            return "unchecked"
    except ValueError:
        return "unchecked"
    return "supported"
