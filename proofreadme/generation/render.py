"""Japanese template. Resolve the ordered citations without choosing new facts."""

import re
from collections import Counter, defaultdict
from pathlib import PurePosixPath

from ..analysis.evidence import Evidence, EvidenceStore, Execution, Fact
from ..analysis.safety import SENSITIVE, safe_type
from .contract import FEATURES, Audit, in_scope, tree_path
from .draft import (
    directory_tree,
    entry_feature,
    io_feature,
    io_overview,
    java_tree,
    technology_text,
)
from .flow import main_text
from .guidance import supplement
from .roles import role_phrases, role_summary
from .validation import validate_selection

MERMAID_MAX_TEXT_SIZE = 50_000
HEADINGS = {
    "badges": "主要技術",
    "overview": "概要",
    "features": "主要機能",
    "tree": "ディレクトリ",
    "architecture": "アーキテクチャ",
    "build": "ビルド",
    "test": "テスト",
}
UNKNOWN = {
    "badges": "主要技術は未確認です。",
    "overview": "提供機能は未確認です。",
    "features": "掲載できる機能の宣言は未確認です。",
    "tree": "主要なパスは未確認です。",
    "architecture": "モジュール間の依存・参照は未確認です。",
    "build": "成果物を伴うビルド手順は未確認です。",
    "test": "テストの実行実績は未確認です。",
}
LABELS = {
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


def badge(tech: str) -> str:
    width = len(tech) * 8 + 16
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{width + 40}" height="20" role="img" aria-label="{tech}">
  <rect width="{width + 40}" height="20" rx="3" fill="#116457"/>
  <path fill="#394452" d="M3 0h37v20H3q-3 0-3-3V3q0-3 3-3"/>
  <g fill="white" font-family="Verdana,DejaVu Sans,sans-serif" font-size="11" text-anchor="middle">
    <text x="20" y="14">tech</text>
    <text x="{40 + width // 2}" y="14">{tech}</text>
  </g>
</svg>
'''


def description(f: Fact) -> str:
    return f"{LABELS[f.relation]} `{f.object}`"


def module_prefix(f: Fact, particle: str) -> str:
    space = "" if f.fact_type == "java_type" else " "
    return f"`{f.module}` {particle}{space}"


def overview(facts: list[Fact], store: EvidenceStore) -> str:
    first = facts[0]
    if len(facts) == 2 and first.module != facts[1].module:
        return (
            "、".join(module_prefix(f, "に") + description(f) for f in facts)
            + " があります。"
        )

    # A single-module selection may still have a namesake outside the overview.
    labels = [description(f) for f in facts]
    ambiguous = any(
        f.module != first.module
        and f.fact_type in FEATURES
        and in_scope(f)
        and description(f) in labels
        for f in store.facts
    )
    if (
        len(facts) == 2
        and labels[0] == labels[1]
        and first.relation == facts[1].relation == "has_step"
        and first.subject != facts[1].subject
    ):
        labels = [f"Job `{f.subject}` の {description(f)}" for f in facts]
    prefix = module_prefix(first, "で") if ambiguous else ""
    if len(facts) == 2 and first.fact_type == facts[1].fact_type == "endpoint":
        return (
            prefix
            + f"`{first.object}` と `{facts[1].object}` の HTTP マッピングを宣言しています。"
        )
    return prefix + " と ".join(labels) + " を定義しています。"


def wrap_overview(text: str) -> str:
    """Replace spaces between words with soft breaks, keeping code spans intact."""
    if len(text) <= 80:
        return text
    spaces = [
        i for i, char in enumerate(text) if char == " " and text[:i].count("`") % 2 == 0
    ]
    if not spaces:
        return text
    cut = min(spaces, key=lambda i: abs(i - len(text) // 2))
    return wrap_overview(text[:cut]) + "\n" + wrap_overview(text[cut + 1 :])


def feature(f: Fact, ref: Evidence | None = None) -> str:
    module = "" if f.module == "." else module_prefix(f, "の")
    if f.relation == "has_step":
        return f"{module}Job `{f.subject}` に Step `{f.object}` を定義"
    label = f"{module}{description(f)}"
    if ref and ref.main_flow:
        sentences = main_text(ref.main_flow)
        parts = [
            sentences["entry"] + sentences.get("input", "入力ファイルは未確認です。"),
            sentences["transform"],
            sentences.get("output", "出力ファイルは未確認です。"),
        ]
        for part in parts:
            label += "\n  " + wrap_overview(part).replace("\n", "\n  ")
    return label


def path_label(ref: Evidence) -> str:
    path = tree_path(ref)
    if path.endswith("/"):
        return f"`{path}` 配下の `{PurePosixPath(ref.file).name}`"
    return f"`{path}`"


def architecture(facts: list[Fact]) -> str:
    pairs = defaultdict(list)
    for f in facts:
        label = (
            f"Maven 依存 ({f.scope})" if f.relation == "depends_on" else "Java import"
        )
        pairs[f.subject, f.object].append(label)
    modules = sorted({m for pair in pairs for m in pair})
    ids = {name: f"m{i}" for i, name in enumerate(modules)}
    nodes = {name: f'{key}["{name}"]' for name, key in ids.items()}
    ordered = sorted(pairs.items())

    def edges(names: dict[str, str]) -> list[str]:
        return [
            f'    {names[src]} -->|"{" / ".join(labels)}"| {names[dst]}'
            for (src, dst), labels in ordered
        ]

    header = "flowchart LR"
    graph = edges(nodes)
    if any(len(line) > 80 for line in graph):
        expanded = [f"    {node}" for node in nodes.values()] + edges(ids)
        # Mermaid counts UTF-16 code units, including the newline before the fence.
        diagram = "\n".join([header, *expanded, ""])
        if len(diagram.encode("utf-16-le")) // 2 <= MERMAID_MAX_TEXT_SIZE:
            graph = expanded
    lines = []
    for (src, dst), labels in ordered:
        parts = (f"- `{src}` から", f"`{dst}` への", "、".join(labels))
        summary = " ".join(parts)
        lines.append(summary if len(summary) <= 80 else "\n  ".join(parts))
    return "\n".join(
        [
            "```mermaid",
            header,
            *graph,
            "```",
            "",
            "矢印は宣言元から参照先に向きます。実行時の呼び出しは未確認です。",
            "",
            *lines,
        ]
    )


def command(f: Fact, *, tests: bool) -> str:
    run = f.command
    if not isinstance(run, Execution):
        raise TypeError("missing CI execution")
    detail = (
        f"テスト実行数は{run.tests_run}件" if tests else f"成果物は `{run.artifact}` "
    )
    return (
        f"CI は `{run.cwd}` で `{' '.join(run.argv)}` を実行しました（終了コード{run.exit_code}）。\n"
        f"{detail}です。実行環境は未確認です。"
    )


def sensitive_output(store: EvidenceStore, audit: Audit, files: dict[str, str]) -> bool:
    """Only cited Java spans or tree leaves, with exact spelling and multiplicity."""
    if any(
        SENSITIVE.search(text) for name, text in files.items() if name != "README.md"
    ):
        return True
    markdown = files["README.md"]
    if not SENSITIVE.search(markdown):
        return False

    facts = {f.id: f for f in store.facts}
    refs = {e.id: e for e in store.evidence}
    allowed = Counter()
    for section in ("overview", "features", "tree"):
        for citation in getattr(audit.sections, section):
            fact, ref = facts[citation.fact_id], refs[citation.evidence_id]
            if ref.extractor != "java":
                continue
            if section == "tree":
                value = PurePosixPath(ref.file).name
                owner = fact.object if fact.fact_type == "java_type" else fact.subject
                if value != owner.rpartition(".")[2] + ".java":
                    continue
            elif fact.fact_type == "java_type":
                owner = value = fact.object
            else:
                continue
            if safe_type(owner, ref.file):
                allowed[value] += 1

    def protect(match: re.Match) -> str:
        if allowed[match[1]]:
            allowed[match[1]] -= 1
            return "``"
        return match[0]

    if audit.guidance:
        markdown = re.sub(
            r"(?m)^(?:│   |    )*[├└]── ([^/\n]+\.java)$", protect, markdown
        )
    return bool(SENSITIVE.search(re.sub(r"`([^`\n]+)`", protect, markdown)))


def bodies(
    store: EvidenceStore, audit: Audit, *, standalone: bool = False
) -> tuple[dict[str, str], dict[str, str]]:
    facts = validate_selection(store, audit)
    refs = {e.id: e for e in store.evidence}
    files = {}
    sections = {}
    for section, citations in audit.sections:
        selected = [facts[item.fact_id] for item in citations]
        if not selected:
            body = UNKNOWN[section]
        elif section == "badges":
            images = []
            for fact in selected:
                tech = refs[fact.evidence_id].technology
                path = f"badges/{tech.lower().replace(' ', '-')}.svg"
                files[path] = badge(tech)
                images.append(f"![{tech}]({path})")
            body = "\n".join(images)
            if audit.guidance:
                body += "\n\n" + technology_text(
                    [refs[f.evidence_id].technology for f in selected]
                )
        elif section == "overview":
            hint = io_overview(selected, store) if audit.guidance else None
            if audit.guidance and not hint:
                hint = role_summary(selected, store, refs)
            body = wrap_overview(hint or overview(selected, store))
        elif section == "features":
            labels = []
            for f in selected:
                ref = refs[f.evidence_id]
                hint = None
                if audit.guidance and not ref.main_flow:
                    hint = io_feature(f, store)
                    if not hint and (phrases := role_phrases(f, ref, store)):
                        hint = phrases[0]
                    if not hint and store.method_sites:
                        hint = entry_feature(f, store)
                labels.append("- " + (hint or feature(f, ref)))
            body = "\n".join(labels)
        elif section == "tree":
            body = (
                java_tree(store, selected)
                or directory_tree([refs[f.evidence_id].file for f in selected])
                if audit.guidance
                else "\n".join(f"- {path_label(refs[f.evidence_id])}" for f in selected)
            )
        elif section == "architecture":
            body = architecture(selected)
        elif section == "test":
            built = {c.fact_id for c in audit.sections.build}
            body = "\n\n".join(
                f"上記のビルドで `{f.module}` のテストを{f.command.tests_run}件実行しました。"
                if f.id in built and not standalone
                else command(f, tests=True)
                for f in selected
            )
        else:
            body = "\n\n".join(command(f, tests=False) for f in selected)
        if (
            section == "tree"
            and audit.template_version == "ja-2"
            and len(store.modules) > 1
        ):
            links = [
                f"- [`{name}`](./{name}/)" if name != "." else "- [`.`](./)"
                for name in sorted(store.modules)
            ]
            body += "\n\nモジュール索引\n\n" + "\n".join(links)
        if audit.guidance:
            body = supplement(store, section, body, audit, facts, standalone=standalone)
        sections[section] = body
    return sections, files


def render(
    store: EvidenceStore, audit: Audit, *, replacements: dict[str, str] | None = None
) -> dict[str, str]:
    sections, files = bodies(store, audit)
    if replacements:
        if not replacements.keys() <= {"overview", "features", "badges"}:
            raise ValueError("immutable section")
        if "badges" in replacements:
            images = sections["badges"].split("\n\n")[0]
            replacements = {
                **replacements,
                "badges": images + "\n\n" + replacements["badges"],
            }
        sections.update(replacements)
        if "overview" in replacements:
            sections["overview"] = wrap_overview(sections["overview"])
    blocks = [f"# `{store.repository}`"]
    for section, body in sections.items():
        blocks.extend([f"## {HEADINGS[section]}", body])
    files["README.md"] = "\n\n".join(blocks) + "\n"
    if sensitive_output(store, audit, files):
        raise ValueError("sensitive output")
    return files
