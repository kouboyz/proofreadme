"""Explain selected declarations without inferring runtime effects."""

import re

from ..analysis.members import meaning
from ..analysis.records import relative
from ..analysis.safety import safe

ACTIONS = {
    "GET": {
        "get": "取得",
        "list": "一覧取得",
        "browse": "一覧表示",
        "find": "検索",
        "search": "検索",
        "fetch": "取得",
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


def action(fact, ref):
    if fact.fact_type != "endpoint" or ref.extractor != "java":
        return None
    verb = fact.object.partition(" ")[0]
    return next(
        (
            v
            for k, v in ACTIONS.get(verb, {}).items()
            if re.match(rf"{k}(?:[A-Z]|$)", ref.symbol)
        ),
        None,
    )


def concepts(members):
    groups = {"get": {}, "set": {}, "is": {}, "constant": {}, "operation": {}}
    for member in members:
        kind, label = meaning(member.name)
        if kind != "is" or member.predicate:
            groups[kind].setdefault(label, member.line)
    return groups


def role_summary(facts, store, refs):
    if not facts or len({f.module for f in facts}) != 1:
        return None
    prefix = f"`{facts[0].module}` では、" if facts[0].module != "." else ""
    if all(
        f.id in store.java_titles
        and f.id not in store.io_calls
        and not refs[f.evidence_id].main_flow
        for f in facts
    ):
        titles = list(dict.fromkeys(store.java_titles[f.id].label for f in facts))
        if all(f.fact_type == "endpoint" for f in facts):
            return (
                prefix + "、".join(titles) + "などのHTTPルートを定義しています。"
                if len(titles) > 1
                else prefix + titles[0] + "のHTTPルートを定義しています。"
            )
        if all(f.fact_type == "java_type" for f in facts):
            return (
                prefix
                + "公開型の説明には「"
                + "」「".join(titles)
                + "」と記載されています。"
            )
    if len(store.modules) == 1 and all(action(f, refs[f.evidence_id]) for f in facts):
        pairs = [f"{action(f, refs[f.evidence_id])}（`{f.object}`）" for f in facts]
        return (
            prefix
            + "ハンドラー名から、"
            + "と".join(pairs)
            + "に対応するAPIと読み取れます。"
        )
    if not all(
        f.id in store.public_members
        and f.id not in store.io_calls
        and not refs[f.evidence_id].main_flow
        for f in facts
    ):
        return None
    labels = []
    for fact in facts:
        names = concepts(store.public_members[fact.id])["get"]
        if not names:
            return None
        labels.extend(list(names)[:3])
    return (
        prefix
        + "、".join(list(dict.fromkeys(labels))[:5])
        + "の取得に使う公開メソッドがあります。"
    )


def accessor_example(owner, file, members):
    """Link the entire short list only if each accessor has a known role."""
    if len(members) > 3:
        return None
    endings = {"get": "取得", "set": "設定", "is": "判定"}
    links = []
    for member in members:
        kind, label = meaning(member.name)
        if kind not in endings or (kind == "is" and not member.predicate):
            return None
        link = f"[`{member.name}`](./{file}#L{member.line})"
        links.append(f"{label}の{endings[kind]}（{link}）")
    sentence = f"{owner} の公開メソッド例は、" + "、".join(links) + "です。"
    return sentence if len(sentence) < 4096 else None


def role_phrases(fact, ref, store):
    if (
        not ref.line
        or not relative(ref.file)
        or ref.main_flow
        or fact.id in store.io_calls
    ):
        return []
    scope = "" if fact.module == "." else f"`{fact.module}` の "
    if fact.fact_type == "endpoint" and ref.extractor == "java":
        handler = fact.subject.rsplit(".", 1)[-1] + "." + ref.symbol
        if not safe(handler) or not re.fullmatch(r"[\w$]+\.[\w$]+", handler):
            return []
        label = f"{scope}`{fact.object}` → [`{handler}`](./{ref.file}#L{ref.line})"
        if heading := store.java_titles.get(fact.id):
            return [f"{heading.label}（{label}）", f"{heading.label} {label}"]
        hint = action(fact, ref)
        if not hint:
            return [label]
        return [
            label + f"（メソッド名から{hint}と推定）",
            label + f"（{hint}用と推定）",
        ]
    if heading := store.java_titles.get(fact.id):
        name = fact.object.rsplit(".", 1)[-1]
        if safe(name):
            link = f"[`{name}`](./{ref.file}#L{heading.line})"
            return [
                scope + link + " " + heading.label,
                scope + heading.label + "（" + link + "）",
            ]
    members = store.public_members.get(fact.id)
    if not members or any(e.fact_id == fact.id for e in store.entries):
        return []
    simple = fact.object.rsplit(".", 1)[-1]
    if not safe(simple):
        return []
    groups = concepts(members)
    clauses = []
    shared = [x for x in groups["get"] if x in groups["set"]]

    def join(names):
        return "・".join(names[:3])

    # Link by role as well as label: isInputFile may precede getInputFile.
    site = None
    if shared:
        clauses.append(join(shared) + "の取得と設定")
        site = min(groups[k][shared[0]] for k in ("get", "set"))
    for key, ending in (
        ("get", "の取得"),
        ("set", "の設定"),
        ("is", "の判定"),
        ("operation", ""),
    ):
        names = [x for x in groups[key] if key not in {"get", "set"} or x not in shared]
        if names:
            clauses.append(join(names) + ending)
            site = site or groups[key][names[0]]
    if not site:
        site = next(iter(groups["constant"].values()), None)
        if not site:
            return []
    label = f"{scope}[`{simple}`](./{ref.file}#L{site})"
    if not clauses:
        names = join(list(groups["constant"]))
        return [
            f"{label} は{names}を定数として公開しています。",
            f"{label} には{names}の定数があります。",
        ]
    detail = "、".join(clauses)
    variants = [
        f"{label} は{detail}に使うメソッドを公開しています。",
        f"{label} には{detail}のためのメソッドがあります。",
    ]
    if example := accessor_example(f"{scope}`{simple}`", ref.file, members):
        variants.append(example)
    return variants
