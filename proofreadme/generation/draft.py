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
    sites = _called_sites(store, entry)
    if sites and not entry.transfers:
        summary += (
            "メソッド名から、"
            + "、".join(role(s.name) for s in sites)
            + "に関わると推定できます。"
        )
    return summary


def _called_sites(store, entry):
    direct = {
        (call.method, call.line) for call in entry.calls if call.owner == entry.owner
    }
    return [
        s
        for s in store.method_sites
        if s.entry_id == entry.id and (s.name, s.line) in direct
    ]


def entry_feature(fact, store):
    if fact.fact_type == "java_type" and any(
        entry.fact_id == fact.id for entry in store.entries
    ):
        entry = next(e for e in store.entries if e.fact_id == fact.id)
        scope = f"`{fact.module}` の " if len(store.modules) > 1 else ""
        owner = f"{scope}`{fact.object}`"
        sites = _called_sites(store, entry)
        if sites:
            return f"{owner} のメソッド名から推定した役割" + "".join(
                f"\n  {role(site.name)}（`{site.name}`）。" for site in sites
            )
        names = [f"`{s.name}`" for s in store.method_sites if s.entry_id == entry.id]
        if names:
            return (
                f"{owner} の `main` が処理の入口です。宣言されたメソッド名は"
                + "、".join(names)
                + "です。"
            )
        return f"{owner} の `main` が処理の入口です。"
    return None


def io_feature(fact, store):
    calls = store.io_calls.get(fact.id)
    if not calls:
        return None
    scope = "" if fact.module == "." else f"`{fact.module}` の "
    path = next(ref.file for ref in store.evidence if ref.id == fact.evidence_id)
    if len(calls) == 1 and (flow := calls[0].flow) and relative(path):
        label = f"[`{fact.module if fact.module != '.' else fact.object.rsplit('.', 1)[-1]}`](./{path}#L{flow.query_line})"
        split = f"{flow.partitions}区分に分けて" if flow.partitions else ""
        return f"{label} で{flow.subject}を{split}取得し、{flow.output}に書き込みます。"
    simple = fact.object.rsplit(".", 1)[-1]
    if relative(path) and safe(simple) and len(path) <= 400:
        names = "、".join(f"[`{c.name}`](./{path}#L{c.line})" for c in calls)
        return f"{scope}`{simple}` に {names} の呼び出しがあります。"
    names = "、".join(f"`{call.name}`" for call in calls)
    return f"{scope}`{fact.object}` に {names} の呼び出しがあります。"


def io_overview(facts, store):
    if not facts or not all(f.id in store.io_calls for f in facts):
        return None
    flows = [call.flow for f in facts for call in store.io_calls[f.id]]
    if all(flows) and len({f.output for f in flows}) == 1:
        time = "指定期間の" if all(f.dated for f in flows) else ""
        subjects = {f.subject for f in flows}
        target = (
            flows[0].subject
            if len(subjects) == 1
            else "契約情報"
            if all(s.endswith("契約情報") for s in subjects)
            else "データ"
        )
        return f"{time}{target}を取得し、{flows[0].output}に出力します。"
    groups = {}
    for fact in facts:
        for call in store.io_calls[fact.id]:
            groups[call.name] = (
                "ファイル出力" if call.name.startswith("write") else "ファイル入力"
            )
    labels = "、".join(f"{purpose}（`{name}`）" for name, purpose in groups.items())
    return f"呼び出し先のメソッド名から、{labels}に関わる処理と推定できます。"


PACKAGE_ROLES = {
    "controller": "リクエストや処理の入口",
    "logic": "業務ロジック",
    "file": "ファイル処理",
    "service": "サービス",
    "repository": "データアクセス",
    "dao": "データアクセス",
    "entity": "エンティティ",
    "model": "データモデル",
    "batch": "バッチ処理",
    "adapter": "外部との接続",
    "config": "構成設定",
    "dto": "データ転送用の型",
    "mapper": "マッピング",
    "api": "API",
    "util": "共通処理",
}


def java_tree(store, chosen):
    """Show one real, fully identified layout, never a union of unrelated modules."""
    modules = {f.module for f in chosen}
    directories = set(store.directories)
    roles = {}
    for src in store.files:
        if (
            src.module not in modules
            or src.language != "Java"
            or src.usage != "production"
        ):
            continue
        start = ("" if src.module == "." else src.module + "/") + "src/main/java/"
        if not src.file.startswith(start):
            continue
        package = PurePosixPath(src.file).parent
        if package.name in PACKAGE_ROLES and str(package) in directories:
            roles.setdefault(src.module, set()).add(package)
    if not roles:
        return None
    mod = min(roles, key=lambda m: (-len(roles[m]), m))
    prefix = "" if mod == "." else mod + "/"
    if not relative(mod) or prefix + "src/main/java" not in directories:
        return None
    paths = {}
    if any(f.file == prefix + "pom.xml" for f in store.files):
        paths["pom.xml"] = "Maven 設定"
    for package in roles[mod]:
        parent = "…/" if str(package.parent) != prefix + "src/main/java" else ""
        paths["src/main/java/" + parent + package.name] = PACKAGE_ROLES[package.name]
    for path, label in [
        ("src/main/resources", "本番コード用リソース"),
        ("src/test/java", "テストコード"),
        ("src/test/resources", "テスト用リソース"),
        ("src/test/resources/features", "テストシナリオ"),
        ("src/test/resources/ddl", "DDL"),
    ]:
        if prefix + path in directories:
            paths[path] = label
    branches = {}
    for path in sorted(paths):
        node = branches
        for name in path.split("/"):
            node = node.setdefault(name, {})
    lines = [
        "主要ディレクトリ（パッケージ名は一部省略）",
        "",
        "```text",
        prefix or "./",
    ]

    def visit(node, indent, path):
        for i, (name, sub) in enumerate(node.items()):
            last = i == len(node) - 1
            key = path + name
            label = "  " + paths[key] if key in paths else ""
            lines.append(
                indent
                + ("└── " if last else "├── ")
                + name
                + ("" if key == "pom.xml" else "/")
                + label
            )
            visit(sub, indent + ("    " if last else "│   "), key + "/")

    visit(branches, "", "")
    return "\n".join([*lines, "```"])


def export_phrases(fact, store):
    """Ground every allowed paraphrase in a single proven export."""
    calls = store.io_calls.get(fact.id, [])
    if len(calls) != 1 or not (flow := calls[0].flow):
        return []
    label, sep, _ = io_feature(fact, store).partition(" で")
    if not sep:
        return []
    count = flow.partitions
    split = [f"{count}区分に分けて", f"{count}分割で"] if count else [""]
    return [
        f"{label} で{flow.subject}を{part}{query}し、{flow.output}に{action}ます。"
        for part in split
        for query in ("検索", "取得")
        for action in ("出力し", "書き込み")
    ]
