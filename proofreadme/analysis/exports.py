"""Recognize a direct query -> enhanced for -> file writer in one Java block."""

import re
from typing import Literal

from pydantic import Field, field_validator

from ..models import Record
from .java_control import linear_statements

SUBJECT = r"[一-龯ァ-ヺー]{1,32}(?:情報|明細|データ|一覧|履歴|マスタ|契約|注文|商品|顧客|会員|売上|在庫)"
SENSITIVE_SUBJECT = re.compile("秘密|機密|社外秘|認証|暗証|個人情報|パスワード")


class ExportFlow(Record):
    subject: str = Field(pattern=f"^{SUBJECT}$")
    output: Literal["差分ファイル", "ファイル", "出力ファイル", "CSVファイル"]
    query_line: int = Field(ge=1)
    dated: bool
    partitions: int | None = Field(default=None, ge=1, le=99999)

    @field_validator("subject")
    @classmethod
    def safe_subject(cls, value):
        if SENSITIVE_SUBJECT.search(value):
            raise ValueError("sensitive export subject")
        return value


def note(statement):
    from .java_names import line, text

    prev = statement.prev_named_sibling
    if prev and prev.type == "line_comment" and line(prev) + 1 == line(statement):
        return text(prev)[2:].strip()
    return ""


def _started_loop(outer, owner):
    """Check the initial test independently of any partition interpretation."""
    from .java_names import children, text

    if outer.type != "for_statement":
        return None
    init = text(outer.child_by_field_name("init"))
    match = re.fullmatch(r"int\s+([a-zA-Z]\w*)\s*=\s*1\s*;", init)
    if not match:
        return None
    index = match[1]
    cond = text(outer.child_by_field_name("condition"))
    limit = re.fullmatch(rf"{index}\s*<=\s*([A-Z][A-Z0-9_]*|[1-9]\d{{0,4}})", cond)
    if not limit:
        return None
    value = limit[1]
    if value.isdigit():
        return index, value, int(value)
    constants = [
        m[1]
        for node in children(owner)
        if node.type == "field_declaration"
        and (
            m := re.fullmatch(
                rf"(?:private\s+)?static\s+final\s+int\s+{value}\s*=\s*([1-9][0-9]{{0,4}})\s*;",
                text(node),
            )
        )
    ]
    if len(constants) == 1 and len(re.findall(rf"\b{value}\b", text(owner))) == 2:
        return index, value, int(constants[0])
    return None


def partitions(outer, args, bounds):
    from .java_names import text

    if not bounds or not args:
        return None
    index, value, count = bounds
    body = text(outer.child_by_field_name("body"))
    updates = outer.children_by_field_name("update")
    if (
        text(args[-1]) != index
        or re.search(r"\b(break|continue|return|throw)\b", body)
        or len(re.findall(rf"\b{index}\b", body)) != 1
        or len(updates) != 1
        or text(updates[0]) not in {index + "++", "++" + index}
    ):
        return None
    # A loop index can also be a retry number, day or page number.
    hint = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", f"{index} {value} {note(outer)}")
    if re.search(
        r"(?<![a-z])(?:part|partition|range|subrange|shard|bucket)s?(?![a-z])|区分|分割|サブレンジ",
        hint,
        re.IGNORECASE,
    ):
        return count
    return None


def export_flow(write, owner, declared):
    from .java_names import children, line, text
    from .main_flow import name

    stmt = write.parent
    if stmt.type != "expression_statement" or stmt.parent.type != "block":
        return None
    loop = stmt.parent.parent
    if (
        loop.type != "enhanced_for_statement"
        or loop.parent.type != "block"
        or children(stmt.parent)[0] != stmt
    ):
        return None
    args = children(write.child_by_field_name("arguments"))
    if not args or text(args[-1]) != text(loop.child_by_field_name("name")):
        return None
    # Java evaluates the receiver and earlier arguments before the final one.
    pending = children(write)
    while pending:
        node = pending.pop()
        if node.type in {"assignment_expression", "update_expression"}:
            return None
        pending.extend(children(node))
    block = loop.parent
    # Only a direct sequence in the method or one bounded, initially
    # nonempty loop. Do not promote a call under an unknown guard.
    bounds = None
    if block.parent.type != "method_declaration":
        outer = block.parent
        if (
            outer.parent.type != "block"
            or outer.parent.parent.type != "method_declaration"
        ):
            return None
        bounds = _started_loop(outer, owner)
        if not bounds or outer not in linear_statements(outer.parent):
            return None
    preceding = []
    for stmt_before in linear_statements(block):
        if stmt_before == loop:
            break
        preceding.append(stmt_before)
    else:
        return None
    # Allow intervening counters, never a reassignment or mutation of the list.
    var = text(loop.child_by_field_name("value"))
    if not re.fullmatch(r"[A-Za-z_]\w*", var):
        return None
    while (
        preceding
        and preceding[-1].type == "expression_statement"
        and not text(preceding[-1]).startswith(var + ".")
        and re.fullmatch(rf"\w+\.\w+\(\s*{var}\.size\(\)\s*\);", text(preceding[-1]))
    ):
        preceding.pop()
    if not preceding or preceding[-1].type != "local_variable_declaration":
        return None
    declaration = preceding[-1]
    variables = [v for v in children(declaration) if v.type == "variable_declarator"]
    if len(variables) != 1 or text(variables[0].child_by_field_name("name")) != var:
        return None
    query = variables[0].child_by_field_name("value")
    if (
        not query
        or query.type != "method_invocation"
        # A matching local method may ignore a partition or do no I/O.
        # Do not guess the receiver type from its spelling.
        or name(query) in declared
        or name(write) in declared
        or not re.fullmatch(
            r"(?:get|find|select|fetch|load|read|list)[A-Z]\w*",
            text(query.child_by_field_name("name")),
        )
    ):
        return None
    label = re.fullmatch(
        rf"({SUBJECT})(?:レコード|一覧)?(?:を)?(?:取得|検索)", note(declaration)
    )
    if not label or SENSITIVE_SUBJECT.search(label[1]):
        return None
    output = re.fullmatch(
        rf"{label[1]}(?:の)?(差分ファイル|出力ファイル|CSVファイル|ファイル)(?:に|へ)?(?:書き込み|出力)",
        note(stmt),
    )
    if not output:
        return None
    args = children(query.child_by_field_name("arguments"))
    dates = [
        re.fullmatch(
            r"(\w+)\.get(Start|End)(Ymd|Date|Time)\(\)(?:\s*\+\s*\"[0-9]+\")?", text(a)
        )
        for a in args[:2]
    ]
    dated = bool(
        len(dates) == 2
        and all(dates)
        and dates[0][2] == "Start"
        and dates[1][2] == "End"
        and dates[0].group(1, 3) == dates[1].group(1, 3)
    )
    return ExportFlow(
        subject=label[1],
        output=output[1],
        query_line=line(query),
        dated=dated,
        partitions=partitions(block.parent, args, bounds),
    )
