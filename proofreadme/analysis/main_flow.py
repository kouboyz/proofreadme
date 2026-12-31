"""Prove a direct Files.readString → static String helper → Files.writeString chain."""

import re
from unicodedata import category

from tree_sitter import Node

from .evidence import FileAccess, MainFlow, StringTransform, main_path, safe
from .java_names import (
    Unit,
    children,
    line,
    modifiers,
    supertypes,
    text,
    type_parameters,
)

NIO = "java.nio.file."
STRING = "java.lang.String"


def ambiguous_lexing(source: str) -> bool:
    """Detect differences between raw Tree-sitter input and Java lexical rules."""
    # Java translates Unicode escapes before processing comments, recognizes
    # lone CR as a line terminator and ignores certain characters in names.
    # Inspect the whole source, including comments, without rewriting offsets.
    return bool(
        re.search(r"\\u+[0-9a-fA-F]{4}|\r(?!\n)|[\x00-\x08\x0e-\x1b\x7f-\x9f]", source)
        or not source.isascii()
        and any(category(c) == "Cf" for c in source)
    )


def name(node: Node) -> str:
    return text(node.child_by_field_name("name"))


def args(call: Node) -> list[Node]:
    return children(call.child_by_field_name("arguments"))


def jdk(unit: Unit, raw: str, target: str) -> bool:
    if unit.declared(target) or unit.shadowed(raw.partition(".")[0]):
        return False
    if raw == target:
        return "java" not in unit.imports and not unit.declared(unit.package + "java")
    package, _, simple = target.rpartition(".")
    if raw != simple:
        return False
    if raw in unit.imports:
        return unit.imports[raw] == target
    return not unit.declared(unit.package + raw) and (
        package == "java.lang" or package in unit.stars
    )


def receiver(call: Node) -> str:
    return text(call.child_by_field_name("object"))


def unique_method(methods: list[Node], label: str) -> Node | None:
    found = [m for m in methods if name(m) == label]
    if (
        len(found) != 1
        or type_parameters(found[0])
        or found[0].child_by_field_name("dimensions")
    ):
        return None
    if "static" not in {m.type for m in modifiers(found[0])}:
        return None
    return found[0]


def parameter(method: Node) -> Node | None:
    params = children(method.child_by_field_name("parameters"))
    if (
        len(params) == 1
        and params[0].type == "formal_parameter"
        and not params[0].child_by_field_name("dimensions")
    ):
        return params[0]
    return None


def _main_argument(unit: Unit, main: Node) -> Node | None:
    params = children(main.child_by_field_name("parameters"))
    if len(params) != 1:
        return None
    arg = params[0]
    if arg.type == "spread_parameter":
        # Tree-sitter represents String... xs as an element type and a
        # variable_declarator, without type/name fields on the parameter.
        parts = [child for child in children(arg) if child.type != "modifiers"]
        if len(parts) != 2 or parts[1].type != "variable_declarator":
            return None
        element, arg = parts
        if arg.child_by_field_name("value"):
            return None
    elif arg.type == "formal_parameter":
        array = arg.child_by_field_name("type")
        if (
            not array
            or array.type != "array_type"
            or text(array.child_by_field_name("dimensions")) != "[]"
        ):
            return None
        element = array.child_by_field_name("element")
    else:
        return None
    if arg.child_by_field_name("dimensions") or not jdk(unit, text(element), STRING):
        return None
    return arg


def declared_main(unit: Unit, methods: list[Node]) -> tuple[Node, str] | None:
    """Match the exact entry signature without resolving calls by overload."""
    candidates = [
        (method, arg)
        for method in methods
        if name(method) == "main" and (arg := _main_argument(unit, method))
    ]
    if len(candidates) != 1:
        return None
    main, arg = candidates[0]
    if (
        not {"public", "static"} <= {m.type for m in modifiers(main)}
        or type_parameters(main)
        or main.child_by_field_name("dimensions")
        or text(main.child_by_field_name("type")) != "void"
        or not main.child_by_field_name("body")
    ):
        return None
    return main, name(arg)


def transform(unit: Unit, methods: list[Node], call: Node) -> StringTransform | None:
    label = name(call)
    method = unique_method(methods, label)
    if (
        not method
        or not safe(label)
        or not re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]*", label)
    ):
        return None
    param = parameter(method)
    if not param or not all(
        jdk(unit, text(n.child_by_field_name("type")), STRING) for n in (param, method)
    ):
        return None
    body = children(method.child_by_field_name("body"))
    if len(body) != 1 or body[0].type != "return_statement" or not children(body[0]):
        return None
    result = children(body[0])[0]
    if (
        result.type != "method_invocation"
        or receiver(result) != name(param)
        or args(result)
        or name(result) not in {"toUpperCase", "toLowerCase", "trim", "strip"}
    ):
        return None
    return StringTransform(
        call_line=line(call.child_by_field_name("name")),
        method=label,
        declaration_line=line(method.child_by_field_name("name")),
        operation_line=line(result.child_by_field_name("name")),
        operation=name(result),
    )


def extract_main(unit: Unit, node: Node, *, reliable_lexing: bool) -> MainFlow | None:
    if (
        node.type != "class_declaration"
        or unit.source.usage != "production"
        or unit.incomplete_scope
        or unit.static_stars
        or unit.static_imports
        or unit.stars - {"java.nio.file", "java.lang"}
        or supertypes(node)
    ):
        return None
    body = children(node.child_by_field_name("body"))
    methods = [m for m in body if m.type == "method_declaration"]
    signature = declared_main(unit, methods)
    if not signature:
        return None
    main, arg = signature

    statements = children(main.child_by_field_name("body"))
    if not statements or statements[-1].type != "expression_statement":
        return None
    write = children(statements[-1])[0]
    if (
        write.type != "method_invocation"
        or name(write) != "writeString"
        or len(args(write)) != 2
    ):
        return None

    # An expression name, including a field or parameter, can shadow a type.
    hidden = {arg} | {
        name(d)
        for f in body
        if f.type == "field_declaration"
        for d in f.children_by_field_name("declarator")
    }
    aliases = {}
    for stmt in statements[:-1]:
        if (
            stmt.type != "local_variable_declaration"
            or len(stmt.children_by_field_name("declarator")) != 1
        ):
            return None
        decl = stmt.child_by_field_name("declarator")
        value = decl.child_by_field_name("value")
        if not value or name(decl) in aliases or decl.child_by_field_name("dimensions"):
            return None
        hidden.add(name(decl))
        aliases[name(decl)] = text(stmt.child_by_field_name("type")), value
    if hidden & {"java", "Files", "Path", "Paths", name(node)}:
        return None

    # Follow only earlier, typed local initializers. Do not treat an assignment
    # buried inside a path expression as a second definition of a local.
    pending = list(statements)
    while pending:
        cur = pending.pop()
        if cur.type in {"assignment_expression", "update_expression"}:
            return None
        pending.extend(children(cur))

    def follow(expr, typ):
        while expr.type == "identifier" and text(expr) in aliases:
            declared, value = aliases[text(expr)]
            if value.end_byte >= expr.start_byte or not (
                declared == "var" or jdk(unit, declared, typ)
            ):
                return None
            expr = value
        return expr

    conversion = follow(args(write)[1], STRING)
    if (
        not conversion
        or conversion.type != "method_invocation"
        or receiver(conversion) not in {"", name(node)}
        or len(args(conversion)) != 1
    ):
        return None
    read = follow(args(conversion)[0], STRING)
    if (
        not read
        or read.type != "method_invocation"
        or name(read) != "readString"
        or len(args(read)) != 1
        or not all(jdk(unit, receiver(call), NIO + "Files") for call in [read, write])
        or not (checked := transform(unit, methods, conversion))
    ):
        return None

    def access(call: Node) -> FileAccess | None:
        expr = follow(args(call)[0], NIO + "Path")
        if not expr:
            return None
        path = None
        factories = {"of": "Path", "get": "Paths"}
        if (
            expr.type == "method_invocation"
            and (factory := factories.get(name(expr)))
            and receiver(expr).rpartition(".")[2] == factory
        ):
            if not jdk(unit, receiver(expr), NIO + factory):
                return None
            if len(args(expr)) == 1:
                expr = args(expr)[0]
                if expr.type == "string_literal" and main_path(text(expr)[1:-1]):
                    path = text(expr)[1:-1]
        return FileAccess(
            call_line=line(call.child_by_field_name("name")),
            path_line=line(expr),
            path=path,
        )

    source, dest = access(read), access(write)
    if not source or not dest:
        return None
    if not reliable_lexing:
        unit.out.issue(unit.source.file, "unresolved_main_source")
        return None
    for key, site in (("input", source), ("output", dest)):
        if site.path is None:
            unit.out.issue(unit.source.file, "unresolved_main_" + key, site.path_line)
    return MainFlow(
        entry_line=line(main.child_by_field_name("name")),
        input=source,
        transform=checked,
        output=dest,
    )
