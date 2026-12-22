"""Independent, source-aware evaluation of Phase 2 facts."""

import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Literal, Self

from pydantic import Field, model_validator
from tree_sitter import Parser

from .analysis import extract
from .analysis.evidence import Claim, EvidenceStore
from .analysis.java import JAVA
from .analysis.records import parse_xml
from .analysis.scanner import Snapshot, scan
from .models import Identifier, Record, Text, require_unique
from .report import InputError, load
from .scoring import metric


class Case(Record):
    case_id: Identifier
    kind: Literal["api", "batch", "library", "mixed"]
    dataset: Literal["analysis", "evaluation"]


class AnalysisManifest(Record):
    version: Text
    cases: list[Case] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_cases(self) -> Self:
        require_unique([c.case_id for c in self.cases])
        return self


class Expected(Claim):
    id: Identifier
    feature: Identifier | None = None
    file: Text
    symbol: Text
    technology: Text | None = None


def key(fact: Claim, file: str, symbol: str) -> tuple:
    return (fact.model_dump_json(include=set(Claim.model_fields)), file, symbol)


class Gold(Record):
    required_features: list[Identifier]
    facts: list[Expected]

    @model_validator(mode="after")
    def coherent(self) -> Self:
        require_unique(self.required_features)
        require_unique([f.id for f in self.facts])
        if set(self.required_features) - {f.feature for f in self.facts}:
            raise ValueError("unsupported feature")
        if len({key(f, f.file, f.symbol) for f in self.facts}) != len(self.facts):
            raise ValueError("duplicate expectation")
        return self


def measures(
    tp: int, fp: int, fn: int, unresolved: int, traced: int, covered: int, required: int
) -> dict:
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "unresolved": unresolved,
        "precision": metric(tp, tp + fp),
        "recall": metric(tp, tp + fn),
        "f1": metric(2 * tp, 2 * tp + fp + fn),
        "traceability": metric(traced, tp + fp),
        "coverage": metric(covered, required),
    }


def locations(file: str, content: str) -> set[tuple[int | None, str]]:
    """Check physical locators independently of fact extraction and human IDs."""
    if file.endswith(".java"):
        result = set()
        nodes = [Parser(JAVA).parse(content.encode()).root_node]
        while nodes:
            node = nodes.pop()
            if node.type in {
                "class_declaration",
                "interface_declaration",
                "record_declaration",
                "method_declaration",
            }:
                name = node.child_by_field_name("name")
                if name:
                    result.add((name.start_point.row + 1, name.text.decode()))
            elif node.type == "string_literal":
                result.add((node.start_point.row + 1, node.text.decode()[1:-1]))
            elif node.type == "import_declaration":
                parts = []
                stack = list(reversed(node.named_children))
                while stack:
                    piece = stack.pop()
                    if piece.type == "identifier":
                        parts.append(piece)
                    elif not piece.is_extra:
                        stack.extend(reversed(piece.named_children))
                if parts:
                    result.add(
                        (
                            parts[0].start_point.row + 1,
                            ".".join(p.text.decode() for p in parts),
                        )
                    )
                continue
            nodes.extend(node.named_children)
        return result
    if file.endswith(".xml"):
        xml = parse_xml(content)
        return {
            (None, symbol)
            for n in xml.iter()
            for symbol in (
                n.tag.rsplit("}", 1)[-1],
                (n.text or "").strip(),
                n.get("id", ""),
            )
            if symbol
        }
    if file == "ci.json":
        data = json.loads(content)
        return {(None, data.get("run_id", "argv"))}
    return set()


def match_facts(
    gold: Gold, store: EvidenceStore, snapshot: Snapshot
) -> tuple[dict[str, Expected], set[str]]:
    """Return the independently matched facts and the physically traced IDs."""
    expected = {key(f, f.file, f.symbol): f for f in gold.facts}
    evidence = {e.id: e for e in store.evidence}
    positions = {}
    matched = set()
    answers = {}
    traced = set()
    for fact in sorted(store.facts, key=lambda f: f.id):
        ref = evidence.get(fact.evidence_id)
        if (
            not ref
            or store.snapshot != snapshot.id
            or ref.file not in snapshot.contents
        ):
            continue
        if ref.file not in positions:
            positions[ref.file] = locations(ref.file, snapshot.contents[ref.file])
        if (ref.line, ref.symbol) not in positions[ref.file]:
            continue
        traced.add(fact.id)
        answer = expected.get(key(fact, ref.file, ref.symbol))
        if (
            answer is None
            or answer.id in matched
            or answer.technology != ref.technology
        ):
            continue
        matched.add(answer.id)
        answers[fact.id] = answer
    return answers, traced


def score_analysis(gold: Gold, store: EvidenceStore, snapshot: Snapshot) -> dict:
    answers, traced = match_facts(gold, store, snapshot)
    matched = {a.id for a in answers.values()}
    covered = {a.feature for a in answers.values()} & set(gold.required_features)
    extras = sorted(f.id for f in store.facts if f.id not in answers)
    missing = sorted(f.id for f in gold.facts if f.id not in matched)
    return {
        **measures(
            len(matched),
            len(extras),
            len(missing),
            len(store.unresolved),
            len(traced),
            len(covered),
            len(gold.required_features),
        ),
        "false_positives": extras,
        "false_negatives": missing,
        "covered": sorted(covered),
        "missing": sorted(set(gold.required_features) - covered),
        "diagnostics": [i.model_dump() for i in store.unresolved],
    }


def summarize(rows: list[dict]) -> dict:
    scored = [row for row in rows if row["status"] == "scored"]
    totals = [sum(row[k] for row in scored) for k in ("tp", "fp", "fn", "unresolved")]
    scores = measures(
        *totals,
        sum(r["traceability"]["numerator"] for r in scored),
        sum(r["coverage"]["numerator"] for r in scored),
        sum(r["coverage"]["denominator"] for r in scored),
    )
    return {
        "planned": len(rows),
        "scored": len(scored),
        "unscored": len(rows) - len(scored),
        "failures": dict(Counter(row["failure"] for row in rows if row["failure"])),
        **scores,
    }


def evaluate_analysis(dataset: Path) -> dict:
    directory = dataset / "analysis"
    manifest = load(directory / "manifest.json", AnalysisManifest)
    groups = defaultdict(list)
    rows = []
    for case in sorted(manifest.cases, key=lambda c: c.case_id):
        row = {"case_id": case.case_id, "kind": case.kind}
        try:
            gold = load(directory / f"{case.case_id}.json", Gold)
            snapshot = scan(dataset / case.dataset / case.case_id / "source")
            store = extract(snapshot)
            row.update(
                score_analysis(gold, store, snapshot),
                status="scored",
                failure=None,
                snapshot=store.snapshot,
            )
        except InputError as exc:
            row["failure"] = str(exc)
        except OSError:
            row["failure"] = "unreadable_source"
        except Exception:  # noqa: BLE001 - isolate a broken extractor without logging its input.
            row["failure"] = "processing_error"
        if row["failure"]:
            row.update(dict.fromkeys(measures(0, 0, 0, 0, 0, 0, 0)), status="unscored")
        rows.append(row)
        groups[case.kind].append(row)
    return {
        "dataset_version": manifest.version,
        "cases": rows,
        "overall": summarize(rows),
        "by_kind": {k: summarize(v) for k, v in groups.items()},
    }
