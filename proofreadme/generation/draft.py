"""Readable, deterministic projections of authorized README facts."""

from pathlib import PurePosixPath

from ..analysis.methods import role
from ..analysis.records import relative
from ..analysis.safety import safe

ROLES = {
    "Java": "実装言語",
    "Maven": "ビルドと依存管理",
    "Spring Batch": "バッチ処理",
    "Jakarta Batch": "バッチ処理",
    "Jakarta REST": "REST API",
    "Spring MVC": "HTTP リクエスト処理",
    "Spring Web": "Web 開発",
    "Kafka": "メッセージング",
}


def technology_text(names):
    return "、".join(f"{name}（{ROLES[name]}）" for name in names) + "。"


def directory_tree(paths):
    root = {}
    for path in paths:
        children = root
        for part in PurePosixPath(path).parts:
            children = children.setdefault(part, {})
    lines = ["```text", "./"]

    def visit(items, prefix):
        for i, (name, children) in enumerate(sorted(items.items())):
            last = i == len(items) - 1
            while len(children) == 1:
                child, nested = next(iter(children.items()))
                if not nested:
                    break
                name += "/" + child
                children = nested
            lines.append(
                prefix + ("└── " if last else "├── ") + name + ("/" if children else "")
            )
            if children:
                visit(children, prefix + ("    " if last else "│   "))

    visit(root, "")
    return "\n".join([*lines, "```"])


def technology_summary(names):
    return "、".join(f"{ROLES[name]}は {name}" for name in names) + " です。"


def entry_summary(store):
    if len(store.entries) != 1:
        return None
    entry = store.entries[0]
    name = entry.owner.rsplit(".", 1)[-1]
    if (
        sum(
            f.fact_type == "java_type" and f.object.rsplit(".", 1)[-1] == name
            for f in store.facts
        )
        != 1
    ):
        return None
    summary = f"Java の実行入口は `{name}.main` です。"
    if entry.transfers:
        edge = entry.transfers[0]
        first, last = (entry.calls[i] for i in (edge.source, edge.target))
        summary += f"`{first.owner}.{first.method}` の戻り値を `{last.owner}.{last.method}` に渡します。"
    sites = [s for s in store.method_sites if s.entry_id == entry.id]
    if sites and not entry.transfers:
        summary += (
            "メソッド名から、"
            + "、".join(role(s.name) for s in sites)
            + "に関わると推定できます。"
        )
    return summary


def entry_feature(fact, store):
    if fact.fact_type == "java_type" and any(
        entry.fact_id == fact.id for entry in store.entries
    ):
        entry = next(e for e in store.entries if e.fact_id == fact.id)
        scope = f"`{fact.module}` の " if len(store.modules) > 1 else ""
        owner = f"{scope}`{fact.object}`"
        sites = [s for s in store.method_sites if s.entry_id == entry.id]
        if sites:
            return f"{owner} のメソッド名から推定した役割" + "".join(
                f"\n  {role(site.name)}（`{site.name}`）。" for site in sites
            )
        return f"{owner} の `main` が処理の入口です。"
    return None


def io_feature(fact, store):
    calls = store.io_calls.get(fact.id)
    if not calls:
        return None
    scope = "" if fact.module == "." else f"`{fact.module}` の "
    path = next(ref.file for ref in store.evidence if ref.id == fact.evidence_id)
    simple = fact.object.rsplit(".", 1)[-1]
    if relative(path) and safe(simple) and len(path) <= 400:
        names = "、".join(f"[`{c.name}`](./{path}#L{c.line})" for c in calls)
        return f"{scope}`{simple}` に {names} の呼び出しがあります。"
    names = "、".join(f"`{call.name}`" for call in calls)
    return f"{scope}`{fact.object}` に {names} の呼び出しがあります。"


def io_overview(facts, store):
    if not facts or not all(f.id in store.io_calls for f in facts):
        return None
    groups = {}
    for fact in facts:
        for call in store.io_calls[fact.id]:
            groups[call.name] = (
                "ファイル出力" if call.name.startswith("write") else "ファイル入力"
            )
    labels = "、".join(f"{purpose}（`{name}`）" for name, purpose in groups.items())
    return f"呼び出し先のメソッド名から、{labels}に関わる処理と推定できます。"
