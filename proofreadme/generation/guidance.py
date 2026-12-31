"""Supplementary source citations, separate from diagram and execution coverage."""

import re
from pathlib import PurePosixPath

from ..analysis.evidence import EvidenceStore, Execution, Fact, safe
from ..analysis.records import relative
from .architecture_choice import order
from .contract import Audit, Citation, Exclusion, Guidance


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

    # A directory proves only the presence of source files. Never estimate test
    # counts or infer a framework from its filename, import or dependency.
    roots = set()
    for source in store.files:
        if source.language == "Java" and source.usage == "test":
            root = (
                PurePosixPath(source.test_root)
                if source.test_root
                else PurePosixPath(source.module) / "src/test/java"
            )
            if root in PurePosixPath(source.file).parents and relative(str(root)):
                roots.add(str(root))
    return Guidance(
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


def configured_rows(
    section: str, guidance: Guidance, facts: dict[str, Fact], refs: dict
) -> list[str]:
    rows = []
    if section == "build":
        for c in guidance.projects:
            rows.append(
                bullet("Maven の設定は", link(refs[c.evidence_id].file), "にあります。")
            )
    for setting in guidance.settings:
        origin = link(setting.file, setting.line)
        if setting.kind == "junit_jupiter":
            if section == "test":
                rows.append(
                    bullet(
                        origin,
                        "に JUnit Jupiter のテスト",
                        f"`{setting.value}` があります。",
                    )
                )
            continue
        if section != "build":
            continue
        name = {
            "compiler_release": "Java のコンパイル対象",
            "compiler_target": "Java のコンパイル対象",
            "compiler_source": "Java のソースレベル",
            "packaging": "パッケージ形式",
        }[setting.kind]
        value = setting.value.upper() if setting.kind == "packaging" else setting.value
        scope = (
            ("ルートでは、" if len(guidance.projects) > 1 else "")
            if setting.module == "."
            else f"`{setting.module}` では、"
        )
        if setting.property_file:
            origin += "、" + link(setting.property_file, setting.property_line)
        rows.append(bullet(f"{scope}{name}は `{value}` です。", origin))
    if section == "test":
        for root in guidance.test_sources:
            if not any(
                s.kind == "junit_jupiter" and s.file.startswith(root + "/")
                for s in guidance.settings
            ):
                rows.append(
                    bullet(link(root + "/"), "に Java のテスト用ソースがあります。")
                )
        for c in guidance.test_dependencies:
            dep = facts[c.fact_id]
            rows.append(
                bullet(
                    link(refs[c.evidence_id].file),
                    "のテスト用依存に",
                    f"`{dep.object}` が宣言されています。",
                )
            )
        for c in guidance.executions:
            f = facts[c.fact_id]
            if skipped := f.command.tests_skipped:
                rows.append(
                    bullet(
                        f"`{f.module}` の CI はテスト {skipped} 件をスキップしました。"
                    )
                )
    for c in guidance.definitions:
        f = facts[c.fact_id]
        if section == f.usage:
            rows.append(
                bullet(
                    "設定上の手順（`ci.json`）",
                    f"対象は `{f.subject}`、",
                    f"作業ディレクトリは `{f.command.cwd}`、",
                    f"コマンドは `{' '.join(f.command.argv)}` です。",
                )
            )
    return rows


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


def supplement(
    section: str, body: str, audit: Audit, facts: dict[str, Fact], refs: dict
) -> str:
    if section == "architecture":
        if not audit.guidance.entries:
            return body
        rows = "\n".join(architecture_rows(audit))
        return body + "\n\n" + rows if audit.sections.architecture else rows
    if section in {"build", "test"}:
        rows = configured_rows(section, audit.guidance, facts, refs)
        status = outcome(section, audit, facts, body)
        return "\n\n".join(filter(None, ["\n".join(rows), status]))
    return body
