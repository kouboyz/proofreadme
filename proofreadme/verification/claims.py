"""Read back the displayed values, independently of the template functions."""

import re
from collections import Counter
from pathlib import PurePosixPath

from ..analysis.evidence import EvidenceStore, Fact
from ..generation.contract import Audit

EDGE = re.compile(r'    (m\d+)\["([^"]+)"\] -->\|"([^"]+)"\| (m\d+)\["([^"]+)"\]')
SUMMARY = re.compile(r"- `([^`]+)` から `([^`]+)` への (.+)")


def relationships(body: str, facts: list[Fact]) -> bool:
    expected = Counter(
        (
            f.subject,
            f.object,
            f"Maven 依存 ({f.scope})" if f.relation == "depends_on" else "Java import",
        )
        for f in facts
    )
    diagram, prose = Counter(), Counter()
    nodes = {}
    for line in body.splitlines():
        if match := EDGE.fullmatch(line):
            a, source, kinds, b, target = match.groups()
            if (
                nodes.setdefault(a, source) != source
                or nodes.setdefault(b, target) != target
            ):
                return False
            diagram.update((source, target, k) for k in kinds.split(" / "))
        elif match := SUMMARY.fullmatch(line):
            source, target, kinds = match.groups()
            prose.update((source, target, k) for k in kinds.split("、"))
        elif line.strip() and line not in {
            "```mermaid",
            "flowchart LR",
            "```",
            "矢印は宣言元から参照先に向きます。実行時の呼び出しは未確認です。",
        }:
            return False
    return expected == diagram == prose


def read_claims(
    bodies: dict[str, str], store: EvidenceStore, audit: Audit, files: dict[str, str]
) -> set[str]:
    facts = {f.id: f for f in store.facts}
    refs = {e.id: e for e in store.evidence}
    invalid = set()
    for section, items in audit.sections:
        body = bodies[section].partition("\n")[2].strip()
        chosen = [facts[i.fact_id] for i in items]
        codes = re.findall(r"`([^`\n]+)`", body)
        if not chosen:
            if "未確認" not in body or codes or "![" in body:
                invalid.add(section)
        elif section == "architecture":
            if not relationships(body, chosen):
                invalid.add(section)
        elif section in {"features", "overview"}:
            if not Counter(f.object for f in chosen) <= Counter(codes):
                invalid.add(section)
        elif section == "badges":
            images = re.findall(r"!\[([^\]]+)\]\(([^)]+)\)", body)
            if [tech for tech, _ in images] != [
                refs[f.evidence_id].technology for f in chosen
            ]:
                invalid.add(section)
            for tech, path in images:
                if (
                    path != f"badges/{tech.lower().replace(' ', '-')}.svg"
                    or f'aria-label="{tech}"' not in files.get(path, "")
                ):
                    invalid.add(section)
        elif section == "tree":
            paths = []
            for fact in chosen:
                ref = refs[fact.evidence_id]
                path = PurePosixPath(ref.file)
                if path.parent != PurePosixPath("."):
                    depth = (
                        2 if ref.extractor == "batch_xml" and len(path.parts) > 2 else 1
                    )
                    paths.append("/".join(path.parts[:depth]) + "/")
                paths.append(path.name)
            if paths != codes:
                invalid.add(section)
        else:
            commands = []
            for f in chosen:
                run = f.command
                if section == "test" and f.id in {
                    c.fact_id for c in audit.sections.build
                }:
                    commands.append(f.module)
                else:
                    commands.extend([run.cwd, " ".join(run.argv)])
                    if f"終了コード{run.exit_code}" not in body:
                        invalid.add(section)
                if section == "build":
                    commands.append(run.artifact)
                elif re.findall(r"([0-9]+)件", body) != [str(run.tests_run)]:
                    invalid.add(section)
            if codes != commands:
                invalid.add(section)
    return invalid
