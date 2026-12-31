"""Read supplemental statements back without consulting the Markdown renderer."""

import re
from collections import Counter

from ..analysis.evidence import EvidenceStore, Fact
from ..generation.contract import Audit, Guidance


def lines(text: str) -> list[str]:
    if not text:
        return []
    if not text.startswith("- "):
        raise ValueError("missing source list")
    return text[2:].replace("\n  ", " ").split("\n- ")


def internal(text: str, guidance: Guidance) -> bool:
    expected = Counter()
    for entry in guidance.entries:
        main = entry.owner + ".main"
        expected[("entry", main, entry.file, str(entry.line))] += 1
        methods = [c.owner + "." + c.method for c in entry.calls]
        for target in methods:
            expected[("call", main, target)] += 1
        for edge in entry.transfers:
            expected[
                (
                    "transfer",
                    methods[edge.source],
                    methods[edge.target],
                    str(edge.argument + 1),
                )
            ] += 1
    found = Counter()
    for line in lines(text):
        entry = re.fullmatch(
            r"(?:処理の)?入口は `([^`]+)`(?: です)?。 \[`([^`]+)`\]\(\./\2#L(\d+)\)",
            line,
        )
        call = re.fullmatch(r"`([^`]+)` が `([^`]+)` を呼び出(?:します|す)。", line)
        edge = re.fullmatch(
            r"`([^`]+)` の戻り値を `([^`]+)` の第 (\d+) 引数に渡(?:します|す)。", line
        )
        if entry:
            found[("entry", *entry.groups())] += 1
        elif call:
            found[("call", *call.groups())] += 1
        elif edge:
            found[("transfer", *edge.groups())] += 1
        else:
            return False
    return expected == found


def configuration(section: str, store: EvidenceStore, guidance: Guidance) -> Counter:
    refs = {ref.id: ref for ref in store.evidence}
    expected = Counter()

    def source(path, line=None):
        target = path if not line else f"{path}#L{line}"
        return f"[`{path}`](./{target})"

    multi = (
        sum(f.fact_type == "project" and f.usage == "build" for f in store.facts) > 1
    )
    roots = set()
    named = set()
    for s in store.settings:
        link = source(s.file, s.line)
        if s.kind == "junit_jupiter":
            if section == "test":
                named.add(s.file)
                expected[
                    f"{link} に JUnit Jupiter のテスト `{s.value}` があります。"
                ] += 1
        elif section == "build":
            if s.property_file:
                link += "、" + source(s.property_file, s.property_line)
            scope = (
                f"`{s.module}` では、"
                if s.module != "."
                else ("ルートでは、" if multi else "")
            )
            if s.kind == "packaging":
                detail = f"パッケージ形式は `{s.value.upper()}` です。"
            elif s.kind == "compiler_source":
                detail = f"Java のソースレベルは `{s.value}` です。"
            else:
                detail = f"Java のコンパイル対象は `{s.value}` です。"
            expected[scope + detail + " " + link] += 1
    for f in store.facts:
        ref = refs[f.evidence_id]
        if section == "build" and f.fact_type == "project" and f.usage == "build":
            expected[f"Maven の設定は {source(ref.file)} にあります。"] += 1
        if (
            section == "test"
            and f.fact_type == "dependency"
            and f.usage == f.scope == "test"
        ):
            expected[
                f"{source(ref.file)} のテスト用依存に `{f.object}` が宣言されています。"
            ] += 1
        if (
            section == "test"
            and any(c.fact_id == f.id for c in guidance.executions)
            and f.command.tests_skipped
        ):
            expected[
                f"`{f.module}` の CI はテスト {f.command.tests_skipped} 件をスキップしました。"
            ] += 1
        if f.fact_type == "command_definition" and f.usage == section:
            expected[
                f"設定上の手順（`ci.json`） 対象は `{f.subject}`、 作業ディレクトリは `{f.command.cwd}`、 コマンドは `{' '.join(f.command.argv)}` です。"
            ] += 1
    if section == "test":
        for src in store.files:
            module = "" if src.module == "." else src.module + "/"
            root = (src.test_root or module + "src/test/java") + "/"
            if (
                src.language == "Java"
                and src.usage == "test"
                and src.file.startswith(root)
            ):
                roots.add(root)
        for root in roots:
            if not any(path.startswith(root) for path in named):
                expected[f"{source(root)} に Java のテスト用ソースがあります。"] += 1
    return expected


def check_status(body: str, section: str, f: Fact) -> bool | None:
    run = f.command
    if section == "test" and run.tests_run == 0 and run.exit_code == 0:
        return (
            body == f"CI で `{f.module}` のテスト実行数は 0 件です。成功は未確認です。"
        )
    if run.exit_code != 0 and (
        section == f.usage or (section == "test" and run.tests_run is not None)
    ):
        expected = f"`{f.module}` の CI は失敗しました（終了コード {run.exit_code}）。"
        if section == "test" and run.tests_run is not None:
            expected += (
                f"テスト実行数は {run.tests_run} 件です。個別の結果は未確認です。"
            )
        return body == expected
    return None


def read_supplement(
    body: str, section: str, store: EvidenceStore, audit: Audit, facts: dict[str, Fact]
) -> tuple[str, bool | None]:
    """Return the original graph/run block, or an independently checked clue-only section."""
    guidance = audit.guidance
    if section == "architecture" and guidance.entries:
        graph, _, detail = body.rpartition("\n\n")
        if not internal(detail, guidance):
            return "", False
        if not audit.sections.architecture:
            return "", not graph
        return graph, None
    if section in {"build", "test"}:
        detail, _, status = body.rpartition("\n\n")
        if Counter(lines(detail)) != configuration(section, store, guidance):
            return "", False
        if not getattr(audit.sections, section) and guidance.executions:
            return status, check_status(
                status, section, facts[guidance.executions[0].fact_id]
            )
        return status, None
    return body, None
