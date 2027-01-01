"""Conservative Java control-flow checks for file call sites and export descriptions."""


def _boolean(node):
    from .java_names import children

    while node and node.type == "parenthesized_expression":
        (node,) = children(node)
    return node.type if node else None


def live_children(node):
    """Skip literal dead branches, short-circuit operands and block exits."""
    from .java_names import children, text

    parts = children(node)
    if node.type == "block":
        for i, part in enumerate(parts):
            if part.type in {
                "return_statement",
                "throw_statement",
                "break_statement",
                "continue_statement",
            }:
                return parts[: i + 1]
    if node.type == "binary_expression":
        op = text(node.child_by_field_name("operator"))
        if op in {"&&", "||"}:
            left = node.child_by_field_name("left")
            if _boolean(left) == ("false" if op == "&&" else "true"):
                return [left]
    if node.type in {
        "if_statement",
        "ternary_expression",
        "while_statement",
        "for_statement",
    }:
        value = _boolean(node.child_by_field_name("condition"))
        if value in {"true", "false"}:
            if node.type in {"if_statement", "ternary_expression"}:
                dead = node.child_by_field_name(
                    "consequence" if value == "false" else "alternative"
                )
                return [part for part in parts if part != dead]
            if value == "false":
                return node.children_by_field_name("init")
    return parts


def linear_statements(block):
    """Stop at the first branch, loop or exit whose continuation is unknown."""
    from .java_names import children

    for stmt in children(block):
        if (
            stmt.type == "if_statement"
            and _boolean(stmt.child_by_field_name("condition")) == "false"
            and not stmt.child_by_field_name("alternative")
        ):
            continue
        yield stmt
        if stmt.type not in {"expression_statement", "local_variable_declaration"}:
            return
