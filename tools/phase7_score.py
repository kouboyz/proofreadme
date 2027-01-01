"""Independent checks for the five synthetic inputs, scoped to the declared atoms."""

import json
import re
from collections import defaultdict, deque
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
        if fact["fact_type"] == "endpoint":
            # These fixtures have fixed, independently reviewed handler locations.
            handlers = {
                "create": (8, "作成"),
                "update": (11, "更新"),
                "confirm": (13, ""),
                "cancel": (14, ""),
                "removeGuest": (23, "削除"),
                "removeNote": (32, "削除"),
                "list": (9, "一覧取得"),
                "find": (10, "検索"),
                "lookup": (12, ""),
            }
            name = fact["symbol"]
            if name not in handlers:
                continue
            location, hint = handlers[name]
            owner = fact["subject"].rsplit(".", 1)[-1]
            linked = f"{prefix}`{fact['object']}` → [`{owner}.{name}`](./{fact['file']}#L{location})"
            if hint:
                linked += f"（メソッド名から{hint}と推定）"
            allowed[linked] = (
                key,
                {
                    pair
                    for pair in allowed[label][1]
                    if refs[pair[1]].get("line") == location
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
    # Detect the asserted detail before checking its value. The fixed overview
    # can name a Job and Step without claiming anything about the four details.
    signals = {
        "input": r"Reader|\.csv|読み取|読み込",
        "transform": r"Processor|大文字|小文字|変換",
        "output": r"Writer|JDBC|INSERT|UPDATE|DELETE|書き込|登録",
        "chunk": r"チャンク",
    }
    prefix = "Step の Bean 宣言メソッド `importNames`"
    roles = {"input": "Reader", "transform": "Processor", "output": "Writer"}
    rows = (audit.get("proposal") or {}).get("descriptions", [])
    shown, errors, lost = set(), set(), set()
    slots = defaultdict(deque)
    for entry in audit.get("slots", []):
        slots[entry["target"]].append(entry)
    for heading, text in sections:
        if heading not in headings:
            continue
        target = headings[heading]
        slot = slots[target].popleft() if slots[target] else None
        field = str(slot["line"]) if slot else target
        proposal = next((p for p in rows if p["field"] == field), None)
        scope = set(patterns) if target == "overview" else {target}
        if target == "input":
            scope.add("chunk")
        citations = [r.get("evidence", []) for r in (slot, proposal) if r]
        allowed = set().union(*(required.get(k, set()) for k in scope))
        valid_slot = not audit.get("slots") or (
            slot and slot["target"] == target and slot["status"] == "filled"
        )
        # Inspect every sentence, including later contradictions and repeated
        # headings. A citation for the whole slot can cover several details.
        for sentence in re.findall(r"[^。]+。?", " ".join(text.splitlines())):
            sentence = sentence.strip().removeprefix(prefix + " では、")
            for key, signal in signals.items():
                if not re.search(signal, sentence, re.IGNORECASE):
                    continue
                shown.add(key)
                claim = sentence
                if key in roles:
                    claim = claim.removeprefix(f"{prefix} の {roles[key]} は ")
                if key not in scope or not re.fullmatch(patterns[key], claim):
                    errors.add(key)
                    continue
                if (
                    not valid_slot
                    or key not in required
                    or not citations
                    or any(
                        not required[key].issubset(ids)
                        or len(ids) != len(set(ids))
                        or (scope <= required.keys() and not set(ids) <= allowed)
                        for ids in citations
                    )
                ):
                    lost.add(key)
    return set(required), shown, errors, lost


def score(case: str, directory: Path) -> dict:
    gold = read(FIXTURES / "phase7/expected.json")[case]
    store = read(directory / "evidence.json")
    audit = read(directory / "audit.json")
    text = (directory / "README.md").read_text(encoding="utf-8")
    parts = re.split(r"^## (.+)$", text, flags=re.MULTILINE)
    sections = [(k, v.strip()) for k, v in zip(parts[1::2], parts[2::2], strict=True)]
    if case == "batch":
        available, shown, errors, lost = details(
            gold, store, read(directory / "batch.json"), audit, sections
        )
    else:
        available, shown, errors, lost = features(gold, store, audit, dict(sections))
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
