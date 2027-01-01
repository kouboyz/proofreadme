"""A small vocabulary for interpreting names. Never assume methods are invoked."""

import re
from typing import Literal, get_args

from pydantic import Field, model_validator

from ..models import Record
from .exports import ExportFlow, export_flow
from .java_control import linear_statements, live_children

VERBS = {
    "read": "読み込み",
    "write": "出力",
    "load": "読み込み",
    "parse": "解析",
    "validate": "検証",
    "create": "作成",
    "manage": "管理",
    "begin": "開始",
    "commit": "コミット",
    "rollback": "ロールバック",
    "process": "処理",
    "import": "取り込み",
    "export": "出力",
    "send": "送信",
    "receive": "受信",
    "update": "更新",
    "delete": "削除",
    "calculate": "計算",
    "check": "確認",
}
OBJECTS = {
    "File": "ファイル",
    "InputFile": "入力ファイル",
    "OutputFile": "出力ファイル",
    "ErrorFile": "エラーファイル",
    "WarningFile": "警告ファイル",
    "LogFile": "ログファイル",
    "Report": "レポート",
    "Csv": "CSV",
    "CsvFile": "CSV ファイル",
    "Data": "データ",
    "Input": "入力",
    "Output": "出力",
    "Transaction": "トランザクション",
    "Message": "メッセージ",
    "Request": "リクエスト",
    "Response": "レスポンス",
    "Record": "レコード",
    "Total": "合計",
    "Amount": "金額",
    "Batch": "バッチ",
    "Job": "ジョブ",
    "Order": "注文",
    "Payment": "支払い",
    "Balance": "残高",
    "Invoice": "請求書",
}


def role(name):
    match = re.fullmatch(r"([a-z]+)([A-Z][A-Za-z]*)", name)
    if match and match[1] in VERBS and match[2] in OBJECTS:
        return OBJECTS[match[2]] + "の" + VERBS[match[1]]
    return None


class MethodSite(Record):
    entry_id: str = Field(pattern=r"^a_[0-9a-f]{64}$")
    name: str
    line: int = Field(ge=1)

    @model_validator(mode="after")
    def known(self):
        if not role(self.name):
            raise ValueError("unknown method vocabulary")
        return self


FileMethod = Literal["readFile", "writeFile", "readInputFile", "writeOutputFile"]
FILE_METHODS = frozenset(get_args(FileMethod))


class FileCall(Record):
    """A syntactic call site. Neither the receiver type nor any argument is retained."""

    name: FileMethod
    flow: ExportFlow | None = Field(default=None, exclude_if=lambda v: v is None)
    line: int = Field(ge=1)

    @model_validator(mode="after")
    def check_flow(self):
        if self.flow and (
            not self.name.startswith("write") or self.flow.query_line > self.line
        ):
            raise ValueError("inconsistent export flow")
        return self


def _direct_methods(methods, entry):
    """Use bound main calls, or public operations and simple library helpers."""
    from collections import Counter

    from .java_names import children, line, modifiers
    from .main_flow import args, name, receiver

    if entry:
        targets = {("main", entry.line)}
        targets.update(
            (c.method, c.line)
            for c in entry.calls
            if (c.owner, c.file) == (entry.owner, entry.file)
        )
        # Overloads can have the same declaration line.
        sites = {m: (name(m), line(m.child_by_field_name("name"))) for m in methods}
        counts = Counter(sites.values())
        return {m for m, key in sites.items() if key in targets and counts[key] == 1}

    counts = Counter(map(name, methods))
    if "main" in counts:
        return set()
    public = {m for m in methods if any(t.type == "public" for t in modifiers(m))}
    helpers = {
        name(m): m
        for m in methods
        if counts[name(m)] == 1
        and any(t.type == "private" for t in modifiers(m))
        and not children(m.child_by_field_name("parameters"))
    }
    if not helpers:
        return public
    direct = set(public)
    for method in public:
        for stmt in linear_statements(method.child_by_field_name("body")):
            if stmt.type == "expression_statement":
                call = children(stmt)[0]
                if (
                    call.type == "method_invocation"
                    and name(call) in helpers
                    and receiver(call) in {"", "this"}
                    and not args(call)
                ):
                    direct.add(helpers[name(call)])
    return direct


def file_calls(body, entry=None):
    """A call site alone never establishes a path from main to a writer."""
    from .java_names import TYPE_DECLARATIONS, children, line, modifiers, text
    from .main_flow import name

    methods = [m for m in children(body) if m.type == "method_declaration"]
    declared = {name(m) for m in methods}
    direct = _direct_methods(methods, entry)
    found = {}
    # Give established paths priority over isolated calls in sibling methods.
    for method in sorted(methods, key=lambda m: m not in direct):
        eligible = method in direct
        if not eligible and any(t.type == "private" for t in modifiers(method)):
            continue
        block = method.child_by_field_name("body")
        if not block:
            continue
        stack = live_children(block)[::-1]
        while stack:
            node = stack.pop()
            if node.type in TYPE_DECLARATIONS or node.type in {
                "lambda_expression",
                "class_body",
            }:
                continue
            if node.type == "method_invocation":
                token = node.child_by_field_name("name")
                label = text(token)
                if label in FILE_METHODS and label not in found:
                    found[label] = FileCall(
                        name=label,
                        line=line(token),
                        flow=export_flow(node, body, declared)
                        if eligible and label.startswith("write")
                        else None,
                    )
            stack.extend(reversed(live_children(node)))
    return list(found.values())
