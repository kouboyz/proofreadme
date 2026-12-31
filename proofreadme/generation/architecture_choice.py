"""Select sentence patterns on a source-free menu of verified relations."""

import json
from dataclasses import dataclass
from typing import Literal

from pydantic import Field, ValidationError, model_validator

from ..models import Record

SYSTEM = """構成の説明順と表現の型だけを選びます。全 items から各 id と elements を
向きも含めてそのまま 1 回ずつ rows に転記し、各行に pattern を 1 つ選びます。
standard は通常の説明、compact は短い説明です。入口ごとに entry を先頭にして
その call（直接呼び出し）と transfer（値の受け渡し）をまとめてください。
説明文、名前、図、追加の関係は出力しません。"""

LIMIT = 256
Pattern = Literal["standard", "compact"]
Reason = Literal[
    "unknown_relation",
    "unknown_element",
    "wrong_direction",
    "invalid_order",
    "incomplete_selection",
    "invalid_format",
    "budget_exhausted",
    "blocked_input",
    "timeout",
    "connection_error",
    "selection_failed",
]


class Row(Record):
    id: int
    elements: list[int] = Field(min_length=1, max_length=2)
    pattern: Pattern


class Ranking(Record):
    rows: list[Row] = Field(max_length=LIMIT)


class Choice(Ranking):
    """Save accepted IDs or one closed diagnostic code, never a rejected response."""

    fallback: Reason | None = Field(default=None, exclude_if=lambda v: v is None)

    @model_validator(mode="after")
    def check_fallback(self):
        if bool(self.rows) == bool(self.fallback):
            raise ValueError("inconsistent architecture choice")
        return self


@dataclass(frozen=True)
class Item:
    entry: int
    kind: Literal["entry", "call", "transfer"]
    index: int
    elements: tuple[int, ...]

    def position(self, pattern: Pattern = "standard"):
        return self.entry, self.kind, self.index, pattern


def catalog(entries) -> list[Item]:
    """A call site is an element, so two invocations of one method stay distinct."""
    items = []
    for i, entry in enumerate(entries):
        first = len(items) + 1
        items.append(Item(i, "entry", 0, (first,)))
        for j, _ in enumerate(entry.calls):
            items.append(Item(i, "call", j, (first, first + 1 + j)))
        for j, edge in enumerate(entry.transfers):
            items.append(
                Item(
                    i, "transfer", j, (first + 1 + edge.source, first + 1 + edge.target)
                )
            )
    return items


def invalid(items: list[Item], ranking: Ranking) -> Reason | None:
    if len(ranking.rows) != len(items):
        return "incomplete_selection"
    current = None
    seen = set()
    for row in ranking.rows:
        if not 1 <= row.id <= len(items):
            return "unknown_relation"
        if row.id in seen:
            return "incomplete_selection"
        seen.add(row.id)
        item = items[row.id - 1]
        if tuple(row.elements) != item.elements:
            return (
                "wrong_direction"
                if tuple(reversed(row.elements)) == item.elements
                else "unknown_element"
            )
        if item.kind == "entry":
            current = item.entry
        elif current != item.entry:
            return "invalid_order"
    return None


def order(entries, choice: Choice | None = None):
    """Rebuild the positions from current evidence on every render and replay."""
    items = catalog(entries)
    if choice is None or choice.fallback:
        return [item.position() for item in items]
    if invalid(items, choice):
        raise ValueError("invalid architecture selection")
    return [items[row.id - 1].position(row.pattern) for row in choice.rows]


def choose(entries, client, info) -> Choice | None:
    if not entries:
        return None

    from ..connection import ConnectionFailure
    from ..direct import stage

    items = catalog(entries)
    before = client.calls
    reason = None
    if info["selection"]["status"] in {
        "timeout",
        "connection_error",
        "budget_exhausted",
    }:
        reason = "selection_failed"
    elif len(items) > LIMIT:
        reason = "blocked_input"
    else:
        request = {
            "patterns": ["standard", "compact"],
            "items": [
                {"id": i, "kind": item.kind, "elements": item.elements}
                for i, item in enumerate(items, 1)
            ],
        }
        payload = json.dumps(request, separators=(",", ":"))
        if client.key != "local" and client.key in payload:
            reason = "blocked_input"
        else:
            try:
                answer = client.request(SYSTEM, payload, Ranking)
                reason = invalid(items, answer)
            except ValidationError:
                reason = "invalid_format"
            except ConnectionFailure as exc:
                reason = str(exc)
    calls = client.calls - before
    if reason:
        info["architecture"] = stage(
            "fallback", calls, 0, [reason], bool(calls and client.retryable)
        )
        return Choice(rows=[], fallback=reason)
    info["architecture"] = stage("accepted", calls, len(items))
    return Choice(rows=answer.rows)
