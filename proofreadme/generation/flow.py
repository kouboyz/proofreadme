"""Project one uniquely wired Step into independently cited sections."""

from dataclasses import dataclass

from ..analysis.batch_store import COMPONENTS, BatchStore
from ..analysis.evidence import EvidenceStore

LABELS = {"input": "入力", "transform": "変換", "output": "出力"}


@dataclass(frozen=True)
class Passage:
    text: str
    ids: list[str]


def passages(store: EvidenceStore, data: BatchStore) -> dict[str, Passage]:
    data.check(store)
    starts = [row for row in data.facts if row.kind == "start"]
    if len(starts) != 1:
        return {}
    start = starts[0]
    edges = [row for row in data.facts if row.step_id == start.step_id]
    by_kind = {row.kind: row for row in edges}
    if len(edges) != len(by_kind) or not all(k in by_kind for k in COMPONENTS.values()):
        return {}
    result = {}
    prefix = f"Step の Bean 宣言メソッド `{start.values[0]}`"
    for kind, role in COMPONENTS.items():
        edge = by_kind[role]
        details = [
            row
            for row in data.facts
            if row.module == start.module and row.kind == kind and row.bean == edge.bean
        ]
        if len(details) != 1 or edge.values != start.values:
            continue
        detail = details[0]
        ids = [start.job_id, start.step_id, start.id, edge.id, detail.id]
        names = ", ".join(f"`{v}`" for v in detail.values)
        if kind == "input":
            name, *fields = detail.values
            text = f"{prefix} の Reader は `{name}` から `{', '.join(fields)}` を読み取る設定です。"
            if chunk := by_kind.get("chunk"):
                text += f"チャンクサイズは{chunk.values[0]}です。"
                ids.append(chunk.id)
            result["input"] = Passage(text, ids)
        elif kind == "uppercase":
            result["transform"] = Passage(
                f"{prefix} の Processor は {names} を大文字に変換します。", ids
            )
        else:
            table, *columns = detail.values
            result["output"] = Passage(
                f"{prefix} の Writer は JDBC で `{table}({', '.join(columns)})` に INSERT する設定です。",
                ids,
            )
    return result


def verify_slots(store: EvidenceStore, data: BatchStore, slots: list[dict]) -> None:
    """Check stored citations against the independently reconstructed wiring."""
    expected = passages(store, data)
    for slot in slots:
        target = slot["target"]
        if (
            target in LABELS
            and slot["status"] == "filled"
            and (target not in expected or slot.get("evidence") != expected[target].ids)
        ):
            raise ValueError("mismatched batch citations")
