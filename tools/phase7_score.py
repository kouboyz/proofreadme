"""Independent checks for the five synthetic inputs, scoped to the declared atoms."""

import json
import re
from pathlib import Path

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def read(path):
    return json.loads(path.read_bytes())


def features(gold, store, audit, sections):
    """Score the feature list, not a matching string in the overview or tree."""
    refs = {r["id"]: r for r in store["evidence"]}
    proposed = (audit.get("proposal") or {}).get("descriptions", [])
    slot = next((s for s in audit.get("slots", []) if s["target"] == "features"), None)
    field = str(slot["line"]) if slot else "features"
    prose = {row["text"]: row["evidence"] for row in proposed if row["field"] == field}
    selected = audit.get("selection", audit)["sections"]["features"]
    kinds = {
        "declares": "HTTP マッピング",
        "declares_record": "公開レコード",
        "declares_class": "公開クラス",
        "declares_interface": "公開インターフェース",
    }
    available, shown, errors, lost = set(), set(), set(), set()
    allowed = {}
    for fact in read(FIXTURES / gold["reference"])["facts"]:
        if fact["usage"] != "production":
            continue
        key = fact.get("feature", fact["id"])
        matches = [
            row
            for row in store["facts"]
            if all(
                row[k] == fact[k]
                for k in (
                    "usage",
                    "module",
                    "fact_type",
                    "subject",
                    "relation",
                    "object",
                )
            )
        ]
        if matches:
            available.add(key)
        if fact["relation"] not in kinds:
            continue
        module = fact["module"]
        prefix = "" if module == "." else f"`{module}` の"
        if prefix and fact["fact_type"] == "endpoint":
            prefix += " "
        label = f"{prefix}{kinds[fact['relation']]} `{fact['object']}`"
        allowed[label] = (
            key,
            {
                (row["id"], row["evidence_id"])
                for row in matches
                if all(
                    refs.get(row["evidence_id"], {}).get(k) == fact[k]
                    for k in ("file", "symbol")
                )
            },
        )
    lines = sections.get("主要機能", "").splitlines()
    for i, line in enumerate(lines):
        if line == "掲載できる機能の宣言は未確認です。":
            continue
        label = re.sub(r" を(?:宣言|定義)しています。$", "", line.removeprefix("- "))
        if label not in allowed:
            errors.add("feature")
            continue
        key, citations = allowed[label]
        shown.add(key)
        row = selected[i] if i < len(selected) else {}
        fact_id = row.get("fact_id")
        if (fact_id, row.get("evidence_id")) not in citations:
            lost.add(key)
        if prose and prose.get(line.removeprefix("- ")) != [fact_id]:
            lost.add(key)
        if slot and prose and fact_id not in slot.get("evidence", []):
            lost.add(key)
    return available, shown, errors, lost


def paths(gold, store, batch):
    """Require the hand-located declaration, connection and detail for each claim."""
    refs = {e["id"]: e for e in store["evidence"]}
    anchors = {}
    for fact in store["facts"]:
        ref = refs.get(fact["evidence_id"], {})
        for role, name, line in (("job", "load", 20), ("step", "importNames", 25)):
            if (
                fact["usage"] == "production"
                and fact["module"] == "."
                and fact["relation"] == f"declares_{role}_bean"
                and fact["object"] == name
                and ref.get("file") == "ImportConfig.java"
                and ref.get("line") == line
            ):
                anchors[role] = fact["id"]
    if len(anchors) != 2 or batch["snapshot"] != store["snapshot"]:
        return {}
    found = {}
    for f in batch["facts"]:
        kind = f["kind"]
        step = (
            anchors["step"]
            if kind in {"start", "chunk", "reader", "processor", "writer"}
            else None
        )
        job = anchors["job"] if kind == "start" else None
        if (
            f["module"] == "."
            and f["step_id"] == step
            and f["job_id"] == job
            and [f["file"], f["line"], f["bean"], f["values"]]
            == gold["witnesses"].get(kind)
        ):
            found[kind] = f["id"]
    return {
        key: {*anchors.values(), *(found[k] for k in kinds)}
        for key, kinds in gold["paths"].items()
        if found.keys() >= set(kinds)
    }


def details(gold, store, batch, audit, sections):
    required = paths(gold, store, batch)
    patterns = {
        "input": r"`sample-data\.csv` から `firstName, lastName` を読み取(?:る設定です|ります|るよう設定されています)。",
        "transform": r"`firstName(?:`, `|, )lastName` を大文字に(?:変換)?します。",
        "output": r"JDBC (?:で `people\(first_name, last_name\)` に INSERT する設定です。|の INSERT で `people\(first_name, last_name\)` に(?:登録し|書き込み)ます。)",
        "chunk": r"チャンクサイズは3です。",
    }
    headings = {
        "概要": "overview",
        "入力": "input",
        "変換": "transform",
        "出力": "output",
        "登録先テーブル": "output",
    }
    rows = (audit.get("proposal") or {}).get("descriptions", [])
    shown, errors, lost = set(), set(), set()
    slots = iter(s for s in audit.get("slots", []) if s["target"] in headings.values())
    for heading, text in sections.items():
        if heading not in headings:
            continue
        text = " ".join(text.splitlines())
        target = headings[heading]
        slot = next(slots, None) if audit.get("slots") else None
        if not text or text == "未確認":
            continue
        field = str(slot["line"]) if slot else target
        proposal = next((p for p in rows if p["field"] == field), None)
        if target == "overview" and not proposal and "読み取" not in text:
            continue
        claims = list(patterns) if target == "overview" else [target]
        if target == "input":
            claims.append("chunk")
        wrong_step = any(
            name != "importNames"
            for name in re.findall(r"Bean 宣言メソッド `([^`]+)`", text)
        )
        for key in claims:
            if wrong_step or not re.search(patterns[key], text):
                errors.add(key)
                continue
            shown.add(key)
            citations = [r.get("evidence", []) for r in (slot, proposal) if r]
            if slot and slot["target"] != target:
                lost.add(key)
            if (
                key not in required
                or not citations
                or any(not required[key].issubset(ids) for ids in citations)
            ):
                lost.add(key)
    return set(required), shown, errors, lost


def score(case: str, directory: Path) -> dict:
    gold = read(FIXTURES / "phase7/expected.json")[case]
    store = read(directory / "evidence.json")
    audit = read(directory / "audit.json")
    text = (directory / "README.md").read_text(encoding="utf-8")
    parts = re.split(r"^## (.+)$", text, flags=re.MULTILINE)
    sections = {k: v.strip() for k, v in zip(parts[1::2], parts[2::2], strict=True)}
    if case == "batch":
        available, shown, errors, lost = details(
            gold, store, read(directory / "batch.json"), audit, sections
        )
    else:
        available, shown, errors, lost = features(gold, store, audit, sections)
    if re.search(r"毎日|毎晩|午[前後]|\d+時", text):
        errors.add("schedule")
    required = gold["required"]
    return {
        "expected": required,
        "included": [k for k in required if k in shown - lost - errors],
        "analysis_misses": [k for k in required if k not in available],
        "selection_misses": [k for k in required if k in available - shown],
        "errors": sorted(errors),
        "untraceable": [k for k in required if k in lost]
        + sorted(lost - set(required)),
    }
