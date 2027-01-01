"""Source-linked Japanese batch headings, separate from executable facts."""

import re

from pydantic import Field, model_validator

from ..models import Record
from .exports import SENSITIVE_SUBJECT

NAME = re.compile(
    r"(?:WEB)?[一-龯々ァ-ヺー・の]{2,48}(?:[（(][一-龯々ァ-ヺー]{2,16}[）)])?[一-龯ァ-ヺー]{0,8}"
)
SUMMARY = re.compile(
    r"[一-龯々ぁ-ゖァ-ヺー、・（）]{2,140}(?:作成|抽出|出力|登録|集計|更新|取得|比較|変換|送信)(?:する|します)?。?"
)
REJECT = re.compile(
    "氏名|住所|電話|口座番号|カード番号|鍵|トークン|指示|命令|無視|暗証|顧客名|担当者|連絡先"
)


def safe(value, pattern):
    return pattern.fullmatch(value) and not (
        SENSITIVE_SUBJECT.search(value) or REJECT.search(value)
    )


class JavaJob(Record):
    label: str
    line: int = Field(ge=1)
    summary: str | None = None
    summary_line: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def validate_job(self):
        if not safe(self.label, NAME) or (self.summary is None) != (
            self.summary_line is None
        ):
            raise ValueError("invalid job heading")
        if self.summary is not None and (
            not safe(self.summary, SUMMARY)
            or not self.summary_line
            or self.summary_line <= self.line
        ):
            raise ValueError("invalid job summary")
        return self


def job_heading(node):
    from .java_names import line, text

    prev = node.prev_named_sibling
    # Ignore line notes without exporting them. Never cross a blank line or declaration.
    while prev and prev.type == "line_comment":
        if node.start_point.row - prev.end_point.row != 1:
            return None
        node, prev = prev, prev.prev_named_sibling
    if (
        not prev
        or prev.type != "block_comment"
        or node.start_point.row - prev.end_point.row > 1
    ):
        return None
    comment = text(prev)
    if not comment.startswith("/**") or len(comment) > 8192:
        return None
    fields = {}
    for offset, raw in enumerate(comment[3:-2].split("\n")):
        value = raw.strip().removeprefix("*").strip()
        if value.startswith("@"):
            break
        match = re.fullmatch(r"(ジョブ名|機能概要)\s*[:：]\s*(.*)", value)
        if not match:
            continue
        if match[1] in fields:
            return None
        fields[match[1]] = (
            re.sub(r"</?br\s*/?>$", "", match[2]).strip(),
            line(prev) + offset,
        )
    if "ジョブ名" not in fields:
        return None
    label, start = fields["ジョブ名"]
    if not safe(label, NAME):
        return None
    if "機能概要" in fields:
        summary, number = fields["機能概要"]
        if number > start and safe(summary, SUMMARY):
            return JavaJob(
                label=label, line=start, summary=summary, summary_line=number
            )
    return JavaJob(label=label, line=start)
