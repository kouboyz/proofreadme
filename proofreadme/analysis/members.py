"""A small, closed vocabulary for declarations on a Java public type."""

from pydantic import Field, model_validator

from ..models import Record

# Prefer specific concepts over ubiquitous getters like getName or getId.
PROPERTIES = {
    "JobName": "ジョブ名",
    "StepName": "ステップ名",
    "JobId": "ジョブID",
    "JobParameters": "ジョブパラメーター",
    "ExecutionContext": "実行コンテキスト",
    "DbConfigFilePath": "DB設定ファイルのパス",
    "DbConfigName": "DB設定名",
    "DataSourceName": "データソース名",
    "DbConfigList": "DB設定の一覧",
    "DbConfigMap": "DB設定のマップ",
    "CommitInterval": "コミット間隔",
    "SearchMaximumCount": "検索件数の上限",
    "Connection": "接続",
    "DataSource": "データソース",
    "Context": "コンテキスト",
    "Initialized": "初期化状態",
    "InputFile": "入力ファイル",
    "OutputFile": "出力ファイル",
    "FileName": "ファイル名",
    "ErrorLog": "エラーログ",
    "ErrorCode": "エラーコード",
    "ErrorMessage": "エラー内容",
    "RequestId": "リクエストID",
    "StatusCode": "ステータスコード",
    "Timeout": "タイムアウト",
    "RetryCount": "再試行回数",
}
CONSTANTS = {
    "SYSLOG_FILENAME": "システムログのファイル名",
    "ERRORLOG_FILENAME": "エラーログのファイル名",
    "LOG_FILE_NAME": "ログのファイル名",
    "ERROR_LOG_FILE_NAME": "エラーログのファイル名",
    "DEFAULT_TIMEOUT": "既定のタイムアウト",
    "MAX_RETRIES": "再試行回数の上限",
}


def meaning(name):
    from .methods import role

    if name in CONSTANTS:
        return "constant", CONSTANTS[name]
    if name == "close":
        return "operation", "終了処理"
    for prefix in ("get", "is", "set"):
        if name.startswith(prefix) and name[len(prefix) :] in PROPERTIES:
            return prefix, PROPERTIES[name[len(prefix) :]]
    if label := role(name):
        return "operation", label
    return None


class Member(Record):
    name: str = Field(max_length=64)
    line: int = Field(ge=1)
    # Older snapshots kept isXxx without checking the return type.
    predicate: bool = Field(default=False, exclude_if=lambda value: not value)

    @model_validator(mode="after")
    def known(self):
        info = meaning(self.name)
        if not info or (self.predicate and info[0] != "is"):
            raise ValueError("unknown public member")
        return self


def return_type(method) -> str:
    from .java_names import qualified_name, text

    node = method.child_by_field_name("type")
    # Ignore type-use annotations and comments between identifiers, without
    # collapsing Boolean[] or a generic container into its element type.
    if node and node.type == "scoped_type_identifier":
        return qualified_name(node)
    return text(node)


def boolean_result(method, unit) -> bool:
    from .java_names import type_parameters
    from .main_flow import jdk

    if method.child_by_field_name("dimensions"):
        return False
    result = return_type(method)
    if result == "boolean":
        return True
    if (
        unit is None
        or result not in {"Boolean", "java.lang.Boolean"}
        or result.partition(".")[0] in type_parameters(method)
        or unit.static_stars
        or unit.stars - {"java.lang", "java.io", "java.util", "java.nio.file"}
    ):
        return False
    return jdk(unit, result, "java.lang.Boolean")


def public_members(body, interface, unit):
    from .java_names import children, line, modifiers, text

    found = {}
    for declaration in children(body):
        mods = {m.type for m in modifiers(declaration)}
        if mods & {"private", "protected"} or ("public" not in mods and not interface):
            continue
        if declaration.type in {"field_declaration", "constant_declaration"}:
            if not interface and not {"static", "final"} <= mods:
                continue
            for v in children(declaration):
                if v.type == "variable_declarator":
                    token = v.child_by_field_name("name")
                    if (name := text(token)) in CONSTANTS:
                        found.setdefault(name, line(token))
        elif declaration.type == "method_declaration":
            token = declaration.child_by_field_name("name")
            name = text(token)
            info = meaning(name)
            if not info or info[0] == "constant":
                continue
            # A receiver is not passed by the caller. Tree-sitter can represent
            # an annotated receiver as a formal parameter named "this".
            count = sum(
                p.type != "receiver_parameter"
                and text(p.child_by_field_name("name")) != "this"
                for p in children(declaration.child_by_field_name("parameters"))
            )
            if info[0] == "is" and (count or not boolean_result(declaration, unit)):
                continue
            if info[0] == "get":
                result = return_type(declaration)
                # Only an initialization state is itself a boolean property.
                if (
                    count
                    or result == "void"
                    or (
                        result in {"boolean", "Boolean", "java.lang.Boolean"}
                        and name != "getInitialized"
                    )
                ):
                    continue
            if (info[0] == "set" and count != 1) or (name == "close" and count):
                continue
            found.setdefault(name, line(token))
    if found.keys() == {"close"}:
        return []
    return [
        Member(name=n, line=found[n], predicate=n.startswith("is"))
        for n in list(found)[:16]
    ]


# Only a short noun phrase in the first line of an attached Javadoc.
# Never include tags, examples, prose, arguments, or field values.
TITLE = r"[一-龯ァ-ヺーのれ]{2,32}(?:HTTPクライアントクラス|コントローラー|サービス実装クラス|API|DTO|処理|バッチ|サービス|変換|検索|取得|登録|更新|集計|作成|送信|クライアント|を変換するクラス)"


class JavaTitle(Record):
    label: str = Field(pattern=f"^{TITLE}$")
    line: int = Field(ge=1)

    @model_validator(mode="after")
    def validate_title(self):
        if not permitted(self.label):
            raise ValueError("invalid title")
        return self


def permitted(label):
    import re

    from .exports import SENSITIVE_SUBJECT

    return bool(
        re.fullmatch(TITLE, label)
        and not SENSITIVE_SUBJECT.search(label)
        and not re.search(
            "氏名|住所|電話|口座番号|カード番号|鍵|トークン|指示|命令|無視", label
        )
    )


def title(node):
    from .java_names import line, text

    prev = node.prev_named_sibling
    if (
        not prev
        or prev.type != "block_comment"
        or node.start_point.row - prev.end_point.row > 1
    ):
        return None
    comment = text(prev)
    if not comment.startswith("/**") or len(comment) > 8192:
        return None
    # Use the same physical line boundaries as the parser and source links.
    for i, raw in enumerate(comment[3:-2].split("\n")):
        label = raw.strip().removeprefix("*").strip()
        if label:
            if permitted(label):
                return JavaTitle(label=label, line=line(prev) + i)
            return None
    return None
