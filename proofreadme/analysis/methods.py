"""A small vocabulary for interpreting names. Never assume methods are invoked."""

import re

from pydantic import Field, model_validator

from ..models import Record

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
