"""Read supplemental statements back without consulting the Markdown renderer."""

import re
from collections import Counter, defaultdict

from ..analysis.evidence import EvidenceStore, Execution, Fact
from ..generation.commands import (
    Omission,
    blocked_projects,
    documented_example,
    local_instruction,
    omissions,
    reason_counts,
)
from ..generation.contract import Audit, Guidance, Instruction
from ..generation.flow import component_caption, components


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


def command_line(text: str, cwd: str, argv: list[str]) -> bool:
    """Read one literal command. Never invoke a shell or expand a token."""
    if cwd != ".":
        scoped = re.fullmatch(r"\(cd ([\w./-]+) && (.+)\)", text)
        if not scoped or scoped[1] != cwd:
            return False
        text = scoped[2]
    parts = text.split(" ")
    return parts == argv and all(re.fullmatch(r"[\w./,-]+", arg) for arg in parts)


def pom_commands(store: EvidenceStore, rows: list[Instruction]) -> bool:
    """Read the flags back against a top-down traversal of the aggregation edges."""
    children = defaultdict(set)
    nested = set()
    for f in store.facts:
        if f.relation == "aggregates" and f.usage == "build":
            children[f.module].add(f.object)
            nested.add(f.object)
    plans = {plan.module: plan for plan in store.lifecycles}
    test_modules = set()
    for src in store.files:
        if src.language == "Java" and src.usage == "test":
            base = "" if src.module == "." else src.module + "/"
            if src.module not in plans or (
                not src.test_root and plans[src.module].replaced_tests
            ):
                continue
            if src.file.startswith((src.test_root or base + "src/test/java") + "/"):
                test_modules.add(src.module)
    selected = set(store.profile_modules) | {m for m, p in plans.items() if p.profile}
    wrappers = set(store.wrappers)
    blocked = blocked_projects(store)
    covered = set()
    for row in rows:
        if (
            row.cwd in nested
            or not row.targets
            or len(set(row.targets)) != len(row.targets)
            or not covered.isdisjoint(row.targets)
            or len(row.argv) < 2
        ):
            return False
        members = set()
        pending = [row.cwd]
        while pending:
            module = pending.pop()
            if module in members:
                return False
            members.add(module)
            pending.extend(children.get(module, ()))

        if not members.isdisjoint(blocked):
            return False
        launcher, *flags, goal = row.argv
        if launcher != ("./mvnw" if row.cwd in wrappers else "mvn"):
            return False
        if members & selected and (
            not flags
            or not store.maven_profile
            or flags.pop() != "-P" + store.maven_profile
        ):
            return False

        leaves = {m for m in members if m not in children}
        if flags:
            if len(flags) != 3 or flags[0] != "-pl" or flags[2] != "-am":
                return False
            base = "" if row.cwd == "." else row.cwd + "/"
            if [base + name for name in flags[1].split(",")] != row.targets:
                return False
        elif set(row.targets) != leaves:
            return False
        for name in row.targets:
            plan = plans.get(name)
            if name not in leaves or plan is None or getattr(plan, row.section) != goal:
                return False
            if row.section == "test" and not (
                plan.explicit_test or name in test_modules
            ):
                return False
        covered.update(row.targets)
    return True


def read_declarations(title: str, body: str, item: Omission) -> bool:
    """Read literal values, paths and line anchors independently of rendering."""
    match = re.fullmatch(
        r"(?:`([^`]+)` は)?(.+)ため、コマンドは未掲載です（実行未確認）。",
        title,
    )
    causes = {
        "実行プロファイルを確定できない": "unresolved_profile",
        "POM に未解決の項目がある": "unresolved_pom",
        "Maven の追加設定がある": "extra_settings",
        "関連プロジェクトの設定を確定できない": "linked_project",
        "依存先と未解決の POM の関係を確定できない": "unknown_link",
        "ビルド設定を確定できない": "unsupported_build",
        "テスト設定を確定できない": "unresolved_tests",
        "有効なテスト実行を確認できない": "skipped",
        "入力の安全性を確認できない": "unsafe",
    }
    if (
        not match
        or (match[1] or ".") != item.module
        or causes.get(match[2]) != item.reason
    ):
        return False

    if not item.settings and not item.roots:
        return not body
    labels = {
        "パッケージ形式の宣言": "packaging",
        "Java コンパイル対象の宣言（`target`）": "compiler_target",
        "Java コンパイル対象の宣言（`release`）": "compiler_release",
        "Java ソースレベルの宣言（`source`）": "compiler_source",
    }
    expected = [
        (
            s.kind,
            s.value,
            s.file,
            str(s.line),
            s.property_file,
            str(s.property_line) if s.property_line else None,
        )
        for s in item.settings
    ]
    found = []
    roots = []
    for line in lines(body):
        directory = re.fullmatch(r"テスト用ソースの配置 \[`([^`]+)`\]\(\./\1/\)", line)
        if directory:
            roots.append(directory[1])
            continue
        setting = re.fullmatch(
            r"(.+?) `([^`]+)` \[`([^`]+)`\]\(\./\3#L(\d+)\)"
            r"(?: 参照先 \[`([^`]+)`\]\(\./\5#L(\d+)\))?",
            line,
        )
        if not setting:
            return False
        found.append((labels.get(setting[1]), *setting.groups()[1:]))
    return roots == item.roots and expected == found


def commands(
    body: str, section: str, store: EvidenceStore, audit: Audit, facts: dict[str, Fact]
) -> bool:
    """Check the scope, evidence class and every ordered argument of a fenced block."""
    guidance = audit.guidance
    rows = [row for row in guidance.commands if row.section == section]
    selected = getattr(audit.sections, section)
    if selected and selected != guidance.executions:
        return False
    if guidance.executions:
        if len(guidance.executions) != 1:
            return False
        citation = guidance.executions[0]
        f = facts[citation.fact_id]
        run = f.command
        if f.evidence_id != citation.evidence_id or not isinstance(run, Execution):
            return False
        if section == "test" and run.tests_skipped:
            skipped, _, body = body.partition("\n\n")
            if (
                skipped
                != f"- `{f.module}` の CI はテスト {run.tests_skipped} 件をスキップしました。"
            ):
                return False
        status = check_status(body, section, f)
        if status is not None:
            return status and not selected and not rows
    if example := documented_example(store, section, rows, guidance.executions):
        return not selected and body.splitlines() == [
            "既存 README の記載例（プロファイル未確定・実行未確認）",
            "",
            "```sh",
            example,
            "```",
        ]
    if local := local_instruction(store, section, rows, guidance.executions):
        return not selected and body == local
    fallback = [] if guidance.executions else omissions(store, section, rows)
    if counts := reason_counts(rows, fallback):
        lines = body.splitlines()
        if selected or len(lines) != len(counts):
            return False
        for line, (reason, n) in zip(lines, counts.items(), strict=True):
            prefix = f"- {n} モジュールで"
            if not line.startswith(prefix) or not read_declarations(
                line[len(prefix) :], "", Omission(".", reason, [], [])
            ):
                return False
        return True
    if fallback:
        blocks = body.split("\n\n")
        for item in reversed(fallback):
            if len(blocks) < 2 or not read_declarations(blocks[-2], blocks[-1], item):
                return False
            del blocks[-2:]
        if not rows:
            return not selected and not blocks
        body = "\n\n".join(blocks)
    if not rows:
        return not selected and body == "未確認です。"

    origin = rows[0].origin
    if any(row.origin != origin for row in rows) or (origin == "execution") != bool(
        selected
    ):
        return False
    if origin == "pom":
        if not pom_commands(store, rows):
            return False
    else:
        citations = selected or guidance.definitions
        if len(citations) != 1 or len(rows) != 1:
            return False
        row = rows[0]
        f = facts[citations[0].fact_id]
        if (
            f.evidence_id != citations[0].evidence_id
            or not f.command
            or row.targets != [f.module]
            or row.cwd != f.command.cwd
            or row.argv != f.command.argv
        ):
            return False
        if origin == "definition" and (
            f.fact_type != "command_definition" or f.usage != section
        ):
            return False
        if selected and section == "test" and selected == audit.sections.build:
            match = re.fullmatch(r"ビルド時に実行（`([^`]+)`、(\d+)件）。", body)
            return bool(
                match and match.groups() == (f.module, str(f.command.tests_run))
            )

    if not selected:
        label, _, body = body.partition("\n\n")
        if label != "設定上の手順（実行未確認）":
            return False
    # A POSIX line continuation removes the backslash and newline only.
    block = body.replace("\\\n", "").split("\n")
    return (
        len(block) == len(rows) + 2
        and block[0] == "```sh"
        and block[-1] == "```"
        and all(
            command_line(line, row.cwd, row.argv)
            for line, row in zip(block[1:-1], rows, strict=True)
        )
    )


def read_supplement(
    body: str, section: str, store: EvidenceStore, audit: Audit, facts: dict[str, Fact]
) -> tuple[str, bool | None]:
    """Return the graph for further checks, or a complete section verdict."""
    guidance = audit.guidance
    if section == "architecture" and (info := components(store, audit)):
        if guidance.entries:
            body, _, detail = body.rpartition("\n\n")
            if not internal(detail, guidance):
                return "", False
        graph, _, caption = body.partition("\n\n")
        if caption != component_caption(info):
            return "", False
        rows = graph.splitlines()
        if rows[:2] != ["```mermaid", "flowchart LR"] or rows[-1:] != ["```"]:
            return "", False
        edges = rows[2:-1]
        if info["jar"] and (
            not edges
            or edges.pop(0) != f'    m["{info["label"]}"] -->|Maven packaging| j["JAR"]'
        ):
            return "", False
        if "step" in info:
            if info["jar"] and (not edges or edges.pop() != "    m -->|Step| s"):
                return "", False
            match = re.fullmatch(
                r'    f\["([^"]+)"\] -->\|Reader\| s\["([^"]+)"\]\n    s -->\|JDBC INSERT\| d\[\("DB: ([^"]+)"\)\]',
                "\n".join(edges),
            )
            return "", bool(
                match
                and match.groups() == (info["source"], info["step"], info["table"])
            )
        return "", not edges
    if section == "architecture" and guidance.entries:
        graph, _, detail = body.rpartition("\n\n")
        if not internal(detail, guidance):
            return "", False
        if not audit.sections.architecture:
            return "", not graph
        return graph, None
    if section in {"build", "test"}:
        return "", commands(body, section, store, audit, facts)
    return body, None
