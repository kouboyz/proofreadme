"""Project one uniquely identified flow into independently cited sections."""

from dataclasses import dataclass

from ..analysis.batch_store import COMPONENTS, BatchStore
from ..analysis.evidence import EvidenceStore, MainFlow

SPRING_LABELS = {"input": "入力", "transform": "変換", "output": "出力"}

LABELS = {"entry": "入口", **SPRING_LABELS}
OPERATIONS = {
    "toUpperCase": "大文字に変換します。",
    "toLowerCase": "小文字に変換します。",
    "trim": "`String.trim` に渡して前後の空白を取り除きます。",
    "strip": "`String.strip` に渡して前後の空白を取り除きます。",
}


@dataclass(frozen=True)
class Passage:
    text: str
    ids: list[str]


def main_text(flow: MainFlow) -> dict[str, str]:
    step = flow.transform
    result = {
        "entry": "入口は `main` です。",
        "transform": f"`{step.method}` で読み取った文字列を{OPERATIONS[step.operation]}",
    }
    if flow.input.path:
        result["input"] = f"`{flow.input.path}` から文字列を読み取ります。"
    if flow.output.path:
        result["output"] = f"変換結果を `{flow.output.path}` に書き込みます。"
    return result


def main_passages(store: EvidenceStore, data: BatchStore) -> dict[str, Passage]:
    owners = [e for e in store.evidence if e.main_flow]
    if len(owners) != 1 or data.facts or data.unresolved:
        return {}
    ref = owners[0]
    owner = next(f for f in store.facts if f.evidence_id == ref.id)
    texts = main_text(ref.main_flow)
    texts["entry"] = f"入口は `{owner.object}` の `main` です。"
    # Each citation points into a single hashed source record. Later
    # statements also cite the preceding data dependencies, even for a
    # dynamic (unpublished) path.
    ids = [owner.id]
    result = {}
    for key in LABELS:
        field = "entry_line" if key == "entry" else key
        ids.append(f"{ref.id}#/main_flow/{field}")
        if key in texts:
            result[key] = Passage(texts[key], ids.copy())
    return result


def passages(store: EvidenceStore, data: BatchStore) -> dict[str, Passage]:
    data.check(store)
    if any(e.main_flow for e in store.evidence):
        return main_passages(store, data)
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


def linked_batch(store):
    if not store.batch_links:
        return {}
    data = BatchStore(snapshot=store.snapshot, facts=store.batch_links, unresolved=[])
    links = passages(store, data)
    if links.keys() != SPRING_LABELS.keys():
        return {}
    by_id = {r.id: r for r in data.facts}
    start = by_id[links["output"].ids[2]]
    return {
        "module": start.module,
        "step": start.values[0],
        "source": by_id[links["input"].ids[4]].values[0],
        "table": by_id[links["output"].ids[4]].values[0],
    }


def batch_summary(store):
    info = linked_batch(store)
    if not info:
        return None
    return (
        f"Step `{info['step']}` は `{info['source']}` の対象項目を大文字に変換し、"
        f"JDBC で `{info['table']}` に登録する設定です。"
    )


def batch_feature(fact, store):
    if fact.fact_type not in {"job", "step"} or not store.batch_links:
        return None
    info = linked_batch(store)
    if not info:
        return None
    start = next(row for row in store.batch_links if row.kind == "start")
    if fact.id == start.job_id:
        return f"Job `{fact.object}` の開始 Step は `{info['step']}` です（Bean 宣言メソッド名）。"
    if fact.id == start.step_id:
        return f"Step `{fact.object}` は `{info['source']}` を読み、`{info['table']}` に登録する設定です。"
    return None


def component_caption(info):
    parts = []
    if info["jar"]:
        parts.append("Maven のパッケージ形式は JAR です。")
    if "step" in info:
        parts.append("Reader がファイルを読み、Writer が DB に登録する設定です。")
    return "".join(parts) + "実行は未確認です。"


def components(store, audit):
    """Supplementary diagram only. A declared JAR does not prove an execution."""
    if audit.sections.architecture or not audit.guidance:
        return {}
    batch = linked_batch(store)
    jars = {
        s.module for s in store.settings if s.kind == "packaging" and s.value == "jar"
    }
    jars.update(
        plan.module
        for plan in store.lifecycles
        if plan.packaging == "jar" and (batch or store.entries)
    )
    if batch:
        return {
            **batch,
            "jar": batch["module"] in jars,
            "label": "pom.xml" if batch["module"] == "." else batch["module"],
        }
    if len(jars) == 1 and len(store.modules) == 1:
        module = next(iter(jars))
        return {
            "module": module,
            "label": "pom.xml" if module == "." else module,
            "jar": True,
        }
    return {}
