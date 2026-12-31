"""Supplementary source citations, separate from diagram and execution coverage."""

import re
from pathlib import PurePosixPath

from ..analysis.evidence import EvidenceStore, Execution, Fact, safe
from .architecture_choice import order
from .commands import (
    Omission,
    commands,
    documented_example,
    local_instruction,
    omissions,
    reason_counts,
    test_directories,
)
from .contract import Audit, Citation, Exclusion, Guidance
from .flow import component_caption, components


def collect(store: EvidenceStore, *, executed: bool) -> Guidance:
    refs = {e.id: e for e in store.evidence}
    projects, dependencies, definitions, executions = [], [], [], []
    for f in sorted(store.facts, key=lambda f: (f.module, f.object, f.id)):
        ref = refs[f.evidence_id]
        if f.fact_type == "project" and f.usage == "build":
            target = projects
        elif (
            f.fact_type == "dependency"
            and f.usage == f.scope == "test"
            and f.relation == "declares_dependency"
            and ref.extractor == "maven"
            and ref.file == str(PurePosixPath(f.module) / "pom.xml")
            and safe(f.object)
            and re.fullmatch(r"[\w.-]+:[\w.-]+:[\w.+-]+", f.object)
        ):
            target = dependencies
        elif f.fact_type == "command_definition":
            target = definitions
        elif executed and isinstance(f.command, Execution):
            target = executions
        else:
            continue
        target.append(Citation(fact_id=f.id, evidence_id=f.evidence_id))

    roots = {
        root for locations in test_directories(store).values() for root in locations
    }
    return Guidance(
        commands=commands(store, executed=executed),
        projects=projects,
        settings=store.settings,
        test_dependencies=dependencies,
        test_sources=sorted(roots),
        definitions=definitions,
        executions=executions,
        entries=store.entries,
    )


def preview_audit(store: EvidenceStore, audit: Audit) -> Audit:
    """A source tree or a saved Evidence Store alone cannot attest to its CI."""
    audit = audit.model_copy(deep=True)
    runs = {f.id for f in store.facts if isinstance(f.command, Execution)}
    if runs:
        for key, rows in audit.sections:
            setattr(audit.sections, key, [c for c in rows if c.fact_id not in runs])
        audit.excluded = [e for e in audit.excluded if e.fact_id not in runs]
        audit.excluded.extend(
            Exclusion(fact_id=f.id, evidence_id=f.evidence_id, reason="unverified_run")
            for f in sorted(store.facts, key=lambda f: f.id)
            if f.id in runs
        )
        audit.missing = [k for k, rows in audit.sections if not rows]
    audit.guidance = collect(store, executed=False)
    return audit


def link(path: str, line: int | None = None) -> str:
    anchor = f"#L{line}" if line else ""
    return f"[`{path}`](./{path}{anchor})"


def bullet(*parts: str) -> str:
    lines = ["-"]
    # Split outside code spans so fully qualified names and links remain intact.
    for part in re.findall(r"(?:`[^`]*`|[^ `]+)+", " ".join(parts)):
        if len(lines[-1]) > 1 and len(lines[-1]) + 1 + len(part) > 80:
            lines.append("  " + part)
        else:
            lines[-1] += " " + part
    return "\n".join(lines)


def architecture_rows(audit: Audit) -> list[str]:
    entries = audit.guidance.entries
    result = []
    for pos, kind, idx, pattern in order(entries, audit.architecture_choice):
        entry = entries[pos]
        compact = pattern == "compact"
        main = f"`{entry.owner}.main`"
        if kind == "entry":
            title = f"入口は {main}。" if compact else f"処理の入口は {main} です。"
            result.append(bullet(title, link(entry.file, entry.line)))
        elif kind == "call":
            call = entry.calls[idx]
            target = f"`{call.owner}.{call.method}`"
            result.append(
                bullet(
                    f"{main} が",
                    target,
                    "を呼び出す。" if compact else "を呼び出します。",
                )
            )
        else:
            edge = entry.transfers[idx]
            first, last = entry.calls[edge.source], entry.calls[edge.target]
            result.append(
                bullet(
                    f"`{first.owner}.{first.method}` の戻り値を",
                    f"`{last.owner}.{last.method}`",
                    f"の第 {edge.argument + 1} 引数に"
                    + ("渡す。" if compact else "渡します。"),
                )
            )
    return result


def outcome(section: str, audit: Audit, facts: dict[str, Fact], default: str) -> str:
    # Only the checked execution, never the presence of a build or a test source.
    if getattr(audit.sections, section) or not audit.guidance.executions:
        return default
    f = facts[audit.guidance.executions[0].fact_id]
    run = f.command
    if section == "test" and run.tests_run == 0 and not run.exit_code:
        return f"CI で `{f.module}` のテスト実行数は 0 件です。成功は未確認です。"
    if run.exit_code and (
        section == f.usage or (section == "test" and run.tests_run is not None)
    ):
        suffix = ""
        if section == "test" and run.tests_run is not None:
            suffix = f"テスト実行数は {run.tests_run} 件です。個別の結果は未確認です。"
        return (
            f"`{f.module}` の CI は失敗しました（終了コード {run.exit_code}）。"
            + suffix
        )
    return default


def wrap_command(command: str) -> str:
    """Prefer a module boundary. Never insert a space into a continued argument."""
    lines = []
    start = 0
    while len(command) - start > 80:
        chunk = command[start : start + 79]
        count = max(chunk.rfind(","), chunk.rfind(" ")) + 1 or len(chunk)
        lines.append(chunk[:count] + "\\")
        start += count
    return "\n".join([*lines, command[start:]])


def notice(item: Omission) -> str:
    """A literal declaration is not necessarily the effective Maven setting."""
    cause = {
        "unresolved_profile": "実行プロファイルを確定できない",
        "unresolved_pom": "POM に未解決の項目がある",
        "extra_settings": "Maven の追加設定がある",
        "linked_project": "関連プロジェクトの設定を確定できない",
        "unknown_link": "依存先と未解決の POM の関係を確定できない",
        "unsupported_build": "ビルド設定を確定できない",
        "unresolved_tests": "テスト設定を確定できない",
        "skipped": "有効なテスト実行を確認できない",
        "unsafe": "入力の安全性を確認できない",
    }[item.reason]
    scope = f"`{item.module}` は" if item.module != "." else ""
    notice = f"{scope}{cause}ため、コマンドは未掲載です（実行未確認）。"
    return notice


def declarations(item):
    labels = {
        "packaging": "パッケージ形式の宣言",
        "compiler_target": "Java コンパイル対象の宣言（`target`）",
        "compiler_release": "Java コンパイル対象の宣言（`release`）",
        "compiler_source": "Java ソースレベルの宣言（`source`）",
    }
    citations = [
        bullet("テスト用ソースの配置", f"[`{root}`](./{root}/)") for root in item.roots
    ]
    for site in item.settings:
        parts = [labels[site.kind], f"`{site.value}`", link(site.file, site.line)]
        if site.property_file:
            parts.extend(["参照先", link(site.property_file, site.property_line)])
        citations.append(bullet(*parts))
    return notice(item) + "\n\n" + "\n".join(citations)


def instructions(
    store: EvidenceStore,
    section: str,
    audit: Audit,
    facts: dict[str, Fact],
    standalone: bool,
) -> str:
    info = audit.guidance
    rows = [r for r in info.commands if r.section == section]
    run = facts[info.executions[0].fact_id] if info.executions else None
    parts = []
    if section == "test" and run and run.command.tests_skipped:
        parts.append(
            f"- `{run.module}` の CI はテスト {run.command.tests_skipped} 件をスキップしました。"
        )
    if example := documented_example(store, section, rows, info.executions):
        return f"既存 README の記載例（プロファイル未確定・実行未確認）\n\n```sh\n{example}\n```"
    if local := local_instruction(store, section, rows, info.executions):
        return local
    fallback = [] if run else omissions(store, section, rows)
    if counts := reason_counts(rows, fallback):
        return "\n".join(
            f"- {n} モジュールで" + notice(Omission(".", reason, [], []))
            for reason, n in counts.items()
        )
    if not rows:
        if not fallback:
            parts.append(outcome(section, audit, facts, "未確認です。"))
    elif (
        section == "test"
        and not standalone
        and audit.sections.build
        and audit.sections.test
    ):
        parts.append(f"ビルド時に実行（`{run.module}`、{run.command.tests_run}件）。")
    else:
        if rows[0].origin != "execution":
            parts.append("設定上の手順（実行未確認）")
        lines = []
        for row in rows:
            command = " ".join(row.argv)
            if row.cwd != ".":
                command = f"(cd {row.cwd} && {command})"
            lines.append(wrap_command(command))
        parts.append("\n".join(["```sh", *lines, "```"]))
    parts.extend(declarations(item) for item in fallback)
    return "\n\n".join(parts)


def supplement(
    store: EvidenceStore,
    section: str,
    body: str,
    audit: Audit,
    facts: dict[str, Fact],
    *,
    standalone: bool,
) -> str:
    if section == "architecture":
        info = components(store, audit)
        if info:
            graph = ["```mermaid", "flowchart LR"]
            if info["jar"]:
                graph.append(f'    m["{info["label"]}"] -->|Maven packaging| j["JAR"]')
            if "step" in info:
                graph.append(
                    f'    f["{info["source"]}"] -->|Reader| s["{info["step"]}"]'
                )
                graph.append(f'    s -->|JDBC INSERT| d[("DB: {info["table"]}")]')
                if info["jar"]:
                    graph.append("    m -->|Step| s")
            body = "\n".join(
                [
                    *graph,
                    "```",
                    "",
                    component_caption(info),
                ]
            )
        if not audit.guidance.entries:
            return body
        rows = "\n".join(architecture_rows(audit))
        return body + "\n\n" + rows if audit.sections.architecture or info else rows
    if section in {"build", "test"}:
        return instructions(store, section, audit, facts, standalone)
    return body
