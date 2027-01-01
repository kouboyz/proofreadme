"""Check the closed Java claim language against the reanalysed evidence.

Only the extractor's vocabulary is shared. Never consult the generator's draft,
its grouping of declarations or the list of sentences offered to the model.
"""

import re
from collections import defaultdict

from ..analysis.members import CONSTANTS, PROPERTIES
from ..analysis.methods import role
from ..analysis.records import relative
from ..analysis.safety import safe

# Only accept a hint matching BOTH the verb of the mapping and the handler.
HANDLERS = {
    "GET": {
        "get": "取得",
        "fetch": "取得",
        "list": "一覧取得",
        "browse": "一覧表示",
        "find": "検索",
        "search": "検索",
        "read": "読み取り",
        "download": "ダウンロード",
    },
    "POST": {
        "create": "作成",
        "register": "登録",
        "add": "追加",
        "search": "検索",
        "upload": "アップロード",
        "submit": "送信",
    },
    "PUT": {"update": "更新", "replace": "置換", "save": "保存"},
    "PATCH": {"update": "更新", "patch": "部分更新", "modify": "変更"},
    "DELETE": {"delete": "削除", "remove": "削除"},
}


def handler_hint(fact, ref):
    if fact.fact_type != "endpoint" or ref.extractor != "java":
        return None
    prefix = re.match(r"[a-z]+(?=[A-Z]|$)", ref.symbol)
    return (
        HANDLERS.get(fact.object.partition(" ")[0], {}).get(prefix[0])
        if prefix
        else None
    )


def link(label, file, line):
    return f"[`{label}`](./{file}#L{line})"


def scope(fact):
    return "" if fact.module == "." else f"`{fact.module}` の "


def matches(proposals, text, ids):
    """Check accepted wording and ordered citations together, independent of the menu."""
    return not proposals or any(p.text == text and p.evidence == ids for p in proposals)


def cited(proposals, text, facts, table=None):
    ids = []
    for fact in facts:
        ids.extend([fact.id, fact.evidence_id])
        if table:
            ids.append(f"#/{table}/{fact.id}")
    return matches(proposals, text, ids)


def file_claim(text, fact, ref, calls, ai):
    simple = fact.object.rsplit(".", 1)[-1]
    if len(calls) == 1 and (flow := calls[0].flow) and relative(ref.file):
        source = link(
            simple if fact.module == "." else fact.module, ref.file, flow.query_line
        )
        actual, sep, claim = text.partition(" で")
        if not sep or source != actual:
            return False
        export = re.fullmatch(
            r"([^を]+)を(?:([0-9]+)(区分に分けて|分割で))?(取得|検索)し、"
            r"([^に]+)に(書き込み|出力し)ます。",
            claim,
        )
        return bool(
            export
            and export[1] == flow.subject
            and export[2] == (str(flow.partitions) if flow.partitions else None)
            and export[5] == flow.output
            and (
                ai
                or (
                    export[3] != "分割で"
                    and export[4] == "取得"
                    and export[6] == "書き込み"
                )
            )
        )
    # A call alone authorizes only its name and, if linkable, its exact site.
    linked = relative(ref.file) and safe(simple) and len(ref.file) <= 400
    prefix = scope(fact) + f"`{simple if linked else fact.object}` に "
    suffix = " の呼び出しがあります。"
    return (
        text.startswith(prefix)
        and text.endswith(suffix)
        and text[len(prefix) : -len(suffix)].split("、")
        == [link(c.name, ref.file, c.line) if linked else f"`{c.name}`" for c in calls]
    )


def member_role(member):
    """Check the prefix and type proof independently of accessor grouping."""
    name = member.name
    if match := re.fullmatch(r"(get|set|is)([A-Z][A-Za-z]*)", name):
        kind, key = match.groups()
        if key in PROPERTIES and member.predicate == (kind == "is"):
            return kind, PROPERTIES[key]
        return None, None
    if name in CONSTANTS:
        return "constant", CONSTANTS[name]
    return "operation", "終了処理" if name == "close" else role(name)


def declarations(members):
    by_kind = defaultdict(dict)
    for member in members:
        kind, name = member_role(member)
        if name:
            by_kind[kind].setdefault(name, member.line)
    return by_kind


def examples(text, owner, file, members):
    """Each accessor example must identify the declaration it describes."""
    prefix = owner + " の公開メソッド例は、"
    if not (text.startswith(prefix) and text.endswith("です。") and len(text) < 4096):
        return False
    rows = text[len(prefix) : -3].split("、")
    if not 1 <= len(members) == len(rows) <= 3:
        return False
    for row, member in zip(rows, members, strict=True):
        kind, label = member_role(member)
        action = {"get": "取得", "set": "設定", "is": "判定"}.get(kind)
        if not action:
            return False
        if row != f"{label}の{action}（{link(member.name, file, member.line)}）":
            return False
    return True


def member_claim(text, owner, file, members, ai):
    if ai and examples(text, f"`{owner}`", file, members):
        return True
    found = declarations(members)
    paired = found["get"].keys() & found["set"].keys()
    # A label shared by a predicate and a getter still has two different sites.
    groups = [
        (
            "の取得と設定",
            {
                k: min(v, found["set"][k])
                for k, v in found["get"].items()
                if k in paired
            },
        ),
        ("の取得", {k: v for k, v in found["get"].items() if k not in paired}),
        ("の設定", {k: v for k, v in found["set"].items() if k not in paired}),
        ("の判定", found["is"]),
        ("", found["operation"]),
    ]
    expected = [(suffix, group) for suffix, group in groups if group]
    if expected:
        endings = ("に使うメソッドを公開しています。", "のためのメソッドがあります。")
    elif found["constant"]:
        expected = [("", found["constant"])]
        endings = ("を定数として公開しています。", "の定数があります。")
    else:
        return None
    origin = link(owner, file, next(iter(expected[0][1].values())))
    for prefix, ending in zip((" は", " には"), endings, strict=True):
        if text.startswith(origin + prefix) and text.endswith(ending):
            clauses = text[len(origin + prefix) : -len(ending)].split("、")
            return len(clauses) == len(expected) and all(
                clause.endswith(suffix)
                and clause.removesuffix(suffix).split("・") == list(group)[:3]
                for clause, (suffix, group) in zip(clauses, expected, strict=True)
            )
        if not ai:
            break
    return False


def methods(store, entry):
    sites = [s for s in store.method_sites if s.entry_id == entry.id]
    calls = {
        (c.method, c.line)
        for c in entry.calls
        if c.owner == entry.owner and c.file == entry.file
    }
    return sites, [s for s in sites if (s.name, s.line) in calls]


def feature(text, fact, ref, store, proposals):
    """Return None for a plain declaration, handled by the general claim reader."""
    ai = bool(proposals)
    if calls := store.io_calls.get(fact.id):
        return cited(proposals, text, [fact], "io_calls") and file_claim(
            text, fact, ref, calls, ai
        )
    title = store.java_titles.get(fact.id)
    usable = ref.line and relative(ref.file)
    if fact.fact_type == "endpoint":
        handler = fact.subject.rsplit(".", 1)[-1] + "." + ref.symbol
        if not (
            usable
            and ref.extractor == "java"
            and safe(handler)
            and re.fullmatch(r"[\w$]+\.[\w$]+", handler)
        ):
            return None if matches(proposals, text, [fact.id]) else False
        if not cited(proposals, text, [fact], "java_titles" if title else None):
            return False
        route = scope(fact) + f"`{fact.object}` → " + link(handler, ref.file, ref.line)
        if title:
            return text == f"{title.label}（{route}）" or (
                ai and text == f"{title.label} {route}"
            )
        hint = handler_hint(fact, ref)
        if not hint:
            return text == route
        return text == route + f"（メソッド名から{hint}と推定）" or (
            ai and text == route + f"（{hint}用と推定）"
        )
    if fact.fact_type != "java_type":
        return None
    simple = fact.object.rsplit(".", 1)[-1]
    entry = next((e for e in store.entries if e.fact_id == fact.id), None)
    if usable and safe(simple):
        if title:
            if not cited(proposals, text, [fact], "java_titles"):
                return False
            source = link(simple, ref.file, title.line)
            return text == scope(fact) + f"{source} {title.label}" or (
                ai and text == scope(fact) + f"{title.label}（{source}）"
            )
        if not entry and (members := store.public_members.get(fact.id)):
            if not cited(proposals, text, [fact], "public_members"):
                return False
            return text.startswith(scope(fact)) and member_claim(
                text.removeprefix(scope(fact)), simple, ref.file, members, ai
            )
    # An entry and its alternative declaration share the same source pair.
    ids = [fact.id, entry.id] if entry else [fact.id]
    if not matches(proposals, text, ids):
        return False
    if entry:
        prefix = f"`{fact.module}` の " if len(store.modules) > 1 else ""
        owner = prefix + f"`{fact.object}` の"
        if not text.startswith(owner):
            return None
        sites, direct = methods(store, entry)
        if direct:
            return text.split("\n  ") == [
                owner + "メソッド名から推定した役割",
                *(f"{role(s.name)}（`{s.name}`）。" for s in direct),
            ]
        head = owner + " `main` が処理の入口です。"
        if sites:
            head += (
                "宣言されたメソッド名は"
                + "、".join(f"`{s.name}`" for s in sites)
                + "です。"
            )
        return text == head
    return None


def io_overview(text, facts, store, ai):
    calls = [c for f in facts for c in store.io_calls[f.id]]
    flows = [c.flow for c in calls if c.flow]
    if len(flows) == len(calls) and len({f.output for f in flows}) == 1:
        subjects = {f.subject for f in flows}
        target = (
            "契約情報" if all(s.endswith("契約情報") for s in subjects) else "データ"
        )
        if len(subjects) == 1:
            target = flows[0].subject
        interval = "指定期間の" if all(f.dated for f in flows) else ""
        detail = f"{interval}{target}を取得し、{flows[0].output}に"
        return text == detail + "出力します。" or (
            ai and text == detail + "書き出します。"
        )
    prefix = "呼び出し先のメソッド名から、"
    ending = "に関わる処理と推定できます。"
    return (
        text.startswith(prefix)
        and text.endswith(ending)
        and text[len(prefix) : -len(ending)].split("、")
        == [
            ("ファイル出力" if name.startswith("write") else "ファイル入力")
            + f"（`{name}`）"
            for name in dict.fromkeys(c.name for c in calls)
        ]
    )


def entry_overview(text, store):
    if len(store.entries) != 1:
        return False
    entry = store.entries[0]
    name = entry.owner.rsplit(".", 1)[-1]
    if (
        sum(
            f.fact_type == "java_type" and f.object.rsplit(".", 1)[-1] == name
            for f in store.facts
        )
        != 1
    ):
        return False
    label, sep, detail = text.partition(f" `{name}.main` です。")
    if not sep or label not in {"Java の実行入口は", "処理の入口は"}:
        return False
    if entry.transfers:
        edge = entry.transfers[0]
        src, dst = entry.calls[edge.source], entry.calls[edge.target]
        return (
            detail
            == f"`{src.owner}.{src.method}` の戻り値を `{dst.owner}.{dst.method}` に渡します。"
        )
    _, direct = methods(store, entry)
    if not direct:
        return not detail
    return (
        detail
        == "メソッド名から、"
        + "、".join(role(s.name) for s in direct)
        + "に関わると推定できます。"
    )


def overview(text, facts, refs, store, proposals):
    if all(f.id in store.io_calls for f in facts):
        return cited(proposals, text, facts, "io_calls") and io_overview(
            text, facts, store, bool(proposals)
        )
    if proposals and entry_overview(text, store):
        ids = [f.id for f in facts] + [store.entries[0].id]
        return matches(proposals, text, ids)
    if len({f.module for f in facts}) != 1 or any(
        f.id in store.io_calls or refs[f.evidence_id].main_flow for f in facts
    ):
        return False
    module = facts[0].module
    prefix = "" if module == "." else f"`{module}` では、"
    if not text.startswith(prefix):
        return False
    body = text.removeprefix(prefix)
    if all(f.id in store.java_titles for f in facts):
        if not cited(proposals, text, facts, "java_titles"):
            return False
        titles = list(dict.fromkeys(store.java_titles[f.id].label for f in facts))
        if all(f.fact_type == "endpoint" for f in facts):
            tail = (
                "などのHTTPルートを定義しています。"
                if len(titles) > 1
                else "のHTTPルートを定義しています。"
            )
            return body == "、".join(titles) + tail
        if all(f.fact_type == "java_type" for f in facts):
            return (
                body
                == "公開型の説明には「" + "」「".join(titles) + "」と記載されています。"
            )
    hints = [handler_hint(f, refs[f.evidence_id]) for f in facts]
    if len(store.modules) == 1 and all(hints):
        if not cited(proposals, text, facts):
            return False
        pairs = [
            f"{hint}（`{f.object}`）" for f, hint in zip(facts, hints, strict=True)
        ]
        return (
            body
            == "ハンドラー名から、" + "と".join(pairs) + "に対応するAPIと読み取れます。"
        )
    if not cited(proposals, text, facts, "public_members"):
        return False
    names = []
    for f in facts:
        getters = declarations(store.public_members.get(f.id, []))["get"]
        if not getters:
            return False
        names.extend(list(getters)[:3])
    return (
        body
        == "、".join(list(dict.fromkeys(names))[:5])
        + "の取得に使う公開メソッドがあります。"
    )
