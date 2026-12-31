"""Read back the displayed values, independently of the template functions."""

import re
from collections import Counter
from pathlib import PurePosixPath

from ..analysis.evidence import Evidence, EvidenceStore, Fact, MainFlow
from ..analysis.records import parse_xml
from ..generation.contract import Audit, in_scope
from ..generation.draft import (
    entry_feature,
    entry_summary,
    export_phrases,
    io_feature,
    io_overview,
    java_tree,
    technology_summary,
    technology_text,
)
from ..generation.flow import batch_feature, batch_summary, linked_batch
from ..generation.render import UNKNOWN
from ..generation.roles import role_phrases, role_summary
from .guidance import read_supplement

EDGE = re.compile(r'    (m\d+)\["([^"]+)"\] -->\|"([^"]+)"\| (m\d+)\["([^"]+)"\]')
NODE = re.compile(r'    (m\d+)\["([^"]+)"\]')
REFERENCE_EDGE = re.compile(r'    (m\d+) -->\|"([^"]+)"\| (m\d+)')
SUMMARY = re.compile(r"`([^`\n]+)` から( |\n  )`([^`\n]+)` への\2(.+)")


def relationships(body: str, facts: list[Fact]) -> bool:
    expected = Counter(
        (
            f.subject,
            f.object,
            f"Maven 依存 ({f.scope})" if f.relation == "depends_on" else "Java import",
        )
        for f in facts
    )
    prefix = "```mermaid\nflowchart LR\n"
    separator = "\n```\n\n矢印は宣言元から参照先に向きます。実行時の呼び出しは未確認です。\n\n- "
    graph, found, summaries = body.removeprefix(prefix).partition(separator)
    if not body.startswith(prefix) or not found:
        return False
    diagram, prose = Counter(), Counter()
    nodes = {}
    declared = False
    for line in graph.splitlines():
        if match := NODE.fullmatch(line):
            key, name = match.groups()
            if diagram or key in nodes:
                return False
            declared = True
            nodes[key] = name
            continue
        if declared:
            match = REFERENCE_EDGE.fullmatch(line)
            if not match or match[1] not in nodes or match[3] not in nodes:
                return False
            source, kinds, target = nodes[match[1]], match[2], nodes[match[3]]
        elif match := EDGE.fullmatch(line):
            a, source, kinds, b, target = match.groups()
            if (
                nodes.setdefault(a, source) != source
                or nodes.setdefault(b, target) != target
            ):
                return False
        else:
            return False
        diagram.update((source, target, k) for k in kinds.split(" / "))
    modules = {name for edge in expected for name in edge[:2]}
    if len(nodes) != len(modules) or set(nodes.values()) != modules:
        return False
    for summary in summaries.split("\n- "):
        match = SUMMARY.fullmatch(summary)
        if not match:
            return False
        source, _, target, kinds = match.groups()
        prose.update((source, target, k) for k in kinds.split("、"))
    return expected == diagram == prose


# Match complete phrases. Finding an object name alone cannot verify its
# module, parent, type, or the absence of additional assertions.
PHRASE = re.compile(
    r"(?:`([^`]+)` ([にの]) ?)?(?:Job `([^`]+)` ([にの]) )?"
    r"([^`]+) `([^`]+)`( を定義)?"
)
KINDS = {
    "declares": "HTTP マッピング",
    "defines_job": "Job",
    "defines_step": "Step",
    "declares_job_bean": "Job の Bean 宣言メソッド",
    "declares_step_bean": "Step の Bean 宣言メソッド",
    "has_step": "Step",
    "declares_class": "公開クラス",
    "declares_record": "公開レコード",
    "declares_interface": "公開インターフェース",
}


def phrase(text: str, f: Fact, module: str | None, parent: str | None) -> bool:
    match = PHRASE.fullmatch(text)
    return bool(
        match
        and match.groups()
        == (
            f.module if module else None,
            module,
            f.subject if parent else None,
            parent,
            KINDS[f.relation],
            f.object,
            " を定義" if parent == "に" else None,
        )
    )


def main_details(body: str, flow: MainFlow) -> bool:
    # Read back the full continuation, including both ends of the transformation.
    operation = {
        "toUpperCase": "大文字に変換します。",
        "toLowerCase": "小文字に変換します。",
        "trim": "`String.trim` に渡して前後の空白を取り除きます。",
        "strip": "`String.strip` に渡して前後の空白を取り除きます。",
    }[flow.transform.operation]
    source = (
        f"`{flow.input.path}` から文字列を読み取ります。"
        if flow.input.path
        else "入力ファイルは未確認です。"
    )
    destination = (
        f"変換結果を `{flow.output.path}` に書き込みます。"
        if flow.output.path
        else "出力ファイルは未確認です。"
    )
    return body.replace("\n  ", " ") == (
        f"入口は `main` です。{source} "
        f"`{flow.transform.method}` で読み取った文字列を{operation} {destination}"
    )


def feature_list(
    body: str,
    chosen: list[Fact],
    refs: dict[str, Evidence],
    store: EvidenceStore | None,
    *,
    ai: bool = False,
) -> bool:
    items = body.removeprefix("- ").split("\n- ")
    if not body.startswith("- ") or len(items) != len(chosen):
        return False
    for item, fact in zip(items, chosen, strict=True):
        flow = refs[fact.evidence_id].main_flow
        if store is not None and not flow:
            # A root class's description may be a suffix of a child module's item.
            # Match the complete item against its own source, including the link.
            if io := io_feature(fact, store):
                if item != io and not (ai and item in export_phrases(fact, store)):
                    return False
                continue
            if phrases := role_phrases(fact, refs[fact.evidence_id], store):
                if item not in (phrases if ai else phrases[:1]):
                    return False
                continue
            if item == (entry_feature(fact, store) or batch_feature(fact, store)):
                continue
        label, sep, details = item.partition("\n  ")
        if not phrase(
            label,
            fact,
            "の" if fact.module != "." else None,
            "に" if fact.relation == "has_step" else None,
        ):
            return False
        if flow:
            if not main_details(details, flow):
                return False
        elif sep:
            return False
    return True


def overview(body: str, chosen: list[Fact], store: EvidenceStore) -> bool:
    text = body.replace("\n", " ")
    first, last = chosen[0], chosen[-1]
    mixed = first.module != last.module
    if not mixed:
        labels = {(KINDS[f.relation], f.object) for f in chosen}
        ambiguous = any(
            f.module != first.module
            and in_scope(f)
            and (KINDS.get(f.relation), f.object) in labels
            for f in store.facts
        )
        if ambiguous:
            prefix, sep, text = text.partition(" で")
            if not sep or prefix != f"`{first.module}`":
                return False
            text = text.removeprefix(" ")
        if len(chosen) == 2 and first.relation == last.relation == "declares":
            endpoints = re.fullmatch(
                r"`([^`]+)` と `([^`]+)` の HTTP マッピングを宣言しています。", text
            )
            return bool(endpoints and endpoints.groups() == (first.object, last.object))
    suffix = " があります。" if mixed else " を定義しています。"
    parts = text.removesuffix(suffix).split("、" if mixed else " と ")
    paired = (
        not mixed
        and first.relation == last.relation == "has_step"
        and first.object == last.object
        and first.subject != last.subject
    )
    return (
        text.endswith(suffix)
        and len(parts) == len(chosen)
        and all(
            phrase(part, f, "に" if mixed else None, "の" if paired else None)
            for part, f in zip(parts, chosen, strict=True)
        )
    )


def badges(body: str, technologies: list[str], files: dict[str, str]) -> bool:
    lines = body.splitlines()
    if len(lines) != len(technologies) or len(files) != len(lines) + 1:
        return False
    ns = "{http://www.w3.org/2000/svg}"
    for line, tech in zip(lines, technologies, strict=True):
        path = f"badges/{tech.lower().replace(' ', '-')}.svg"
        if line != f"![{tech}]({path})" or path not in files:
            return False
        try:
            svg = parse_xml(files[path])
        except ValueError:
            return False
        if (
            svg.get("aria-label") != tech
            or [e.tag for e in svg.iter()]
            != [ns + k for k in ("svg", "rect", "path", "g", "text", "text")]
            or [e.text for e in svg.iter(ns + "text")] != ["tech", tech]
            or any(
                k.lower().startswith("on")
                or k.endswith("href")
                or k == "style"
                or (k == "fill" and not re.fullmatch(r"#[a-fA-F0-9]{6}|white", v))
                for e in svg.iter()
                for k, v in e.attrib.items()
            )
        ):
            return False
    return True


def check_tree(body, sources):
    """Read branch depth and leaf paths independently of the formatter."""
    lines = body.splitlines()
    if lines[:2] != ["```text", "./"] or lines[-1:] != ["```"]:
        return False
    parents = []
    leaves = []
    following = [True]
    for line in lines[2:-1]:
        match = re.fullmatch(r"((?:│   |    )*)(├── |└── )([^/]+(?:/[^/]+)*/?)", line)
        if not match:
            return False
        indent, branch, label = match.groups()
        depth = len(indent) // 4
        if (
            depth >= len(following)
            or any(following[depth + 1 :])
            or not following[depth]
        ):
            return False
        if indent != "".join("│   " if more else "    " for more in following[:depth]):
            return False
        del parents[depth:]
        following[depth:] = [branch == "├── "]
        if label.endswith("/"):
            parents.append(label)
            following.append(True)
        elif "/" in label:
            return False
        else:
            leaves.append("".join(parents) + label)
    return not any(following) and leaves == sorted(
        {ref.file for ref in sources}, key=lambda p: PurePosixPath(p).parts
    )


def tree(body: str, sources: list[Evidence]) -> bool:
    lines = body.splitlines()
    if len(lines) != len(sources):
        return False
    for line, ref in zip(lines, sources, strict=True):
        path = PurePosixPath(ref.file)
        depth = 2 if ref.extractor == "batch_xml" and len(path.parts) > 2 else 1
        directory = "/".join(path.parts[:depth]) + "/" if len(path.parts) > 1 else None
        match = re.fullmatch(r"- (?:`([^`]+/)` 配下の )?`([^`]+)`", line)
        if not match or match.groups() != (directory, path.name):
            return False
    return True


def command(body: str, section: str, f: Fact, audit: Audit) -> bool:
    run = f.command
    if section == "test" and f.id in {c.fact_id for c in audit.sections.build}:
        match = re.fullmatch(
            r"上記のビルドで `([^`]+)` のテストを(\d+)件実行しました。", body
        )
        return bool(match and match.groups() == (f.module, str(run.tests_run)))
    match = re.fullmatch(
        r"CI は `([^`]+)` で `([^`]+)` を実行しました（終了コード(\d+)）。\n"
        r"(?:成果物は `([^`]+)` |テスト実行数は(\d+)件)です。実行環境は未確認です。",
        body,
    )
    expected = (
        run.cwd,
        " ".join(run.argv),
        str(run.exit_code),
        run.artifact if section == "build" else None,
        str(run.tests_run) if section == "test" else None,
    )
    return bool(match and match.groups() == expected)


def checked_phrasing(body, chosen):
    """Strip only approved sentence endings before reading the full feature list."""
    lines = body.split("\n- ")
    if len(lines) != len(chosen):
        return body
    for index, fact in enumerate(chosen):
        if fact.relation in {"declares_job_bean", "declares_step_bean"}:
            suffixes = (" があります。",)
        elif fact.relation == "has_step":
            suffixes = ("しています。",)
        else:
            suffixes = (" を宣言しています。", " を定義しています。")
        for suffix in suffixes:
            if lines[index].endswith(suffix):
                lines[index] = lines[index][: -len(suffix)]
                break
    return "\n- ".join(lines)


def read_claims(
    bodies: dict[str, str], store: EvidenceStore, audit: Audit, files: dict[str, str]
) -> set[str]:
    facts = {f.id: f for f in store.facts}
    refs = {e.id: e for e in store.evidence}
    invalid = set()
    for section, items in audit.sections:
        body = bodies[section].partition("\n")[2].strip()
        if (
            section == "tree"
            and audit.template_version == "ja-2"
            and len(store.modules) > 1
        ):
            body, _, index = body.partition("\n\nモジュール索引\n\n")
            lines = index.splitlines()
            if len(lines) != len(store.modules) or any(
                (match := re.fullmatch(r"- \[`([^`]+)`\]\(([^)]+)\)", line)) is None
                or match[1] != name
                or match[2] != ("./" if name == "." else f"./{name}/")
                for name, line in zip(sorted(store.modules), lines, strict=True)
            ):
                invalid.add(section)
        if audit.guidance is not None:
            try:
                body, checked = read_supplement(body, section, store, audit, facts)
            except (ValueError, KeyError):
                checked = False
            if checked is not None:
                if not checked:
                    invalid.add(section)
                continue
        chosen = [facts[i.fact_id] for i in items]
        if not chosen:
            valid = body == UNKNOWN[section] and (
                section != "badges" or len(files) == 1
            )
        elif section == "architecture":
            valid = relationships(body, chosen)
        elif section == "features":
            if audit.policy_version == "verified-ai-1":
                body = checked_phrasing(body, chosen)
            hints = audit.guidance and (
                audit.policy_version == "verified-ai-1"
                or store.method_sites
                or store.io_calls
                or store.java_titles
                or store.public_members
                or any(f.fact_type == "endpoint" for f in chosen)
            )
            valid = feature_list(
                body,
                chosen,
                refs,
                store if hints else None,
                ai=audit.policy_version == "verified-ai-1",
            )
        elif section == "overview":
            if audit.policy_version == "verified-ai-1" and body.endswith(
                "の HTTP マッピングを定義しています。"
            ):
                body = body.removesuffix("定義しています。") + "宣言しています。"
            valid = overview(body, chosen, store)
            if audit.guidance and body.replace("\n", " ") == role_summary(
                chosen, store, refs
            ):
                valid = True
            if audit.guidance and body.replace("\n", " ") == io_overview(chosen, store):
                valid = True
            if audit.policy_version == "verified-ai-1":
                sentence = body.replace("\n", " ")
                summary = io_overview(chosen, store)
                if (
                    summary
                    and summary.endswith("に出力します。")
                    and sentence
                    == summary.removesuffix("に出力します。") + "に書き出します。"
                ):
                    valid = True
                if (summary := entry_summary(store)) and sentence in {
                    summary,
                    summary.replace("Java の実行入口は", "処理の入口は"),
                }:
                    valid = True
                if linked_batch(store):
                    from ..analysis.batch_store import BatchStore
                    from ..generation.descriptions import batch_text
                    from ..generation.flow import passages

                    data = BatchStore(
                        snapshot=store.snapshot, facts=store.batch_links, unresolved=[]
                    )
                    summary = batch_text(data, passages(store, data))["overview"].text
                    valid |= sentence in {
                        summary,
                        batch_summary(store),
                        summary.replace(
                            "を読み取ります。", "を読み取るよう設定されています。"
                        ),
                        summary.replace("を大文字に変換します。", "を大文字にします。"),
                        summary.replace("に登録します。", "に書き込みます。"),
                    }
        elif section == "badges":
            if audit.guidance:
                body, _, explanation = body.partition("\n\n")
                names = [refs[f.evidence_id].technology for f in chosen]
                expected = {technology_text(names)}
                if audit.policy_version == "verified-ai-1":
                    expected.add(technology_summary(names))
                if explanation not in expected:
                    invalid.add(section)
            valid = badges(
                body, [refs[f.evidence_id].technology for f in chosen], files
            )
        elif section == "tree":
            if audit.guidance and (layout := java_tree(store, chosen)):
                if body != layout:
                    invalid.add(section)
                continue
            valid = (check_tree if audit.guidance else tree)(
                body, [refs[f.evidence_id] for f in chosen]
            )
        else:
            # The supported CI record describes a single execution.
            valid = len(chosen) == 1 and command(body, section, chosen[0], audit)
        if not valid:
            invalid.add(section)
    return invalid
