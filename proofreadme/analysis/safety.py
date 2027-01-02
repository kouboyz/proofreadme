"""Only a declared Java type can disambiguate a weak name signal."""

import re
from pathlib import PurePosixPath
from string import ascii_lowercase

MAX_VALUE = 512

# Always block credential markers, also inside a longer Java identifier.
CREDENTIAL = re.compile(
    r"password|passwd|pwd|secret|api[_-]?key|access[_-]?key|private[_-]?key|"
    r"credential|bearer|gh[pousr]_|github_pat_|AKIA[A-Z0-9]{16}|"
    r"sk[-_](?:live|test|proj)[_-]|sk-[a-z0-9_-]{12}|xox[baprs]-|AIza[\w-]{20}",
    re.IGNORECASE,
)
SENSITIVE = re.compile(CREDENTIAL.pattern + r"|token|[a-z0-9_+-]{48}", re.IGNORECASE)


def safe(value: str) -> bool:
    return 0 < len(value) <= MAX_VALUE and not SENSITIVE.search(value)


# Identifiers are not free text. Require conventional word boundaries and
# positive type vocabulary. Never use this for a literal, package or directory.
WORD = re.compile(r"[A-Z]{2,5}(?=[A-Z][a-z])|[A-Z][a-z]{1,15}")
PARSER_WORDS = {"Tokener", "Tokenizer", "Tokeniser", "Tokenization", "Tokenisation"}
TYPE_ROLES = {
    "Adapter",
    "Array",
    "Builder",
    "Buffer",
    "Collection",
    "Controller",
    "Data",
    "Deque",
    "Exception",
    "Factory",
    "Filter",
    "Handler",
    "Interface",
    "Iterator",
    "Kind",
    "Lexer",
    "List",
    "Listener",
    "Manager",
    "Map",
    "Node",
    "Parser",
    "Processor",
    "Provider",
    "Queue",
    "Reader",
    "Repository",
    "Scanner",
    "Service",
    "Set",
    "Source",
    "Stack",
    "State",
    "Stream",
    "Table",
    "Tree",
    "Type",
    "Visitor",
    "Writer",
}
AUTH_CONTEXT = re.compile(
    r"access|auth|bearer|client|cookie|jwt|login|oauth|refresh|session|signing|"
    r"private|sensitive|hidden|encoded|encrypt|key|passphrase|payload|random",
    re.IGNORECASE,
)


# Additional vocabulary only for long, structured names. Do not use it
# to expand the set of permitted suffixes after an ambiguous Token.
LONG_ROLES = {"Api", "Dao", "Dto", "Editor", "Mapper", "Validator", "Facade"}
OPERATIONS = {
    "Create",
    "Update",
    "Delete",
    "Transfer",
    "Payment",
    "Refund",
    "Import",
    "Export",
}


def type_candidate(name: str) -> bool:
    """A bounded candidate still needs a matching declaration, even under tests."""
    if (
        len(name) > 96
        or CREDENTIAL.search(name)
        or AUTH_CONTEXT.search(name)
        or re.search(r"[A-Fa-f0-9]{24}", name)
        or re.search(r"(.{1,24})\1{2}", name)
    ):
        return False
    words = WORD.findall(name)
    if "".join(words) != name or not words:
        return False
    if any(len(w) >= 6 and w.lower() in ascii_lowercase for w in words):
        return False
    if any(
        len(w) > 3
        and not w.isupper()
        and len(re.findall("[aeiouy]", w, re.IGNORECASE)) < (len(w) + 5) // 6
        for w in words
    ):
        return False
    test = words[-1] in {"Test", "Tests"}
    if len(name) >= 48:
        roles = TYPE_ROLES if "token" in name.lower() else TYPE_ROLES | LONG_ROLES
        operation = (
            "token" not in name.lower()
            and len(set(words)) >= 6
            and len(OPERATIONS.intersection(words)) >= 2
        )
        if len(set(words)) < 5 or not (
            (roles.intersection(words) and (test or words[-1] in roles)) or operation
        ):
            return False
    if "token" not in name.lower():
        return True

    # A suffix denoting a test cannot by itself make a value safe. Permit
    # parser terminology, an isolated Token type, or a structural type role.
    matches = [w for w in words if "token" in w.lower()]
    if len(matches) != 1 or re.search(r"value|api|user|pin|raw", name, re.IGNORECASE):
        return False
    word = matches[0]
    index = words.index(word)
    suffix = words[index + 1 : -1 if test else None]
    prefix = words[:index]
    if word == "Detoken":
        return (
            not prefix
            and len(suffix) == 2
            and suffix[0] in {"Brand", "Result", "Status", "Response", "Request"}
            and suffix[1] in {"Category", "Division", "Type", "Code"}
        )
    if word not in PARSER_WORDS and word != "Token":
        return False
    if not TYPE_ROLES.issuperset(suffix):
        return test and len(suffix) == 1 and bool(TYPE_ROLES.intersection(prefix))
    return (
        word in PARSER_WORDS
        or not prefix
        or bool(suffix)
        or prefix[-1] in TYPE_ROLES
        or (test and len(prefix) == 1)
    )


def java_file(path: str) -> bool:
    file = PurePosixPath(path)
    return (
        len(path) <= MAX_VALUE
        and file.suffix == ".java"
        and safe(str(file.parent))
        and type_candidate(file.stem)
    )


def safe_type(value: str, file: str | None = None) -> bool:
    if safe(value):
        return True
    package, _, name = value.rpartition(".")
    return (
        len(value) <= MAX_VALUE
        and (not package or safe(package))
        and type_candidate(name)
        and (file is None or PurePosixPath(file).name == name + ".java")
    )


def safe_fields(
    file: str, extractor: str, relation: str, symbol: str, subject: str, target: str
) -> bool:
    """Check the same typed fields during collection and before generation."""
    if extractor == "java":
        if relation in {"declares_class", "declares_interface", "declares_record"}:
            return (
                safe(subject)
                and safe_type(target, file)
                and target.rpartition(".")[2] == symbol
            )
        if relation == "imports":
            # The import target must also resolve to a unique public type.
            return safe_type(symbol) and safe(subject) and safe(target)
        # Owner only. Method names, endpoint paths and builder names stay strict.
        return safe_type(subject, file) and safe(symbol) and safe(target)
    return all(safe(s) for s in (symbol, subject, target))
