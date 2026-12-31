"""Evaluate generated selections against independent fact and section expectations."""

from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .analysis import extract
from .analysis.evidence import EvidenceStore, digest
from .analysis.scanner import Snapshot, scan
from .analysis_report import AnalysisManifest, Gold, match_facts
from .generation import Audit, generate_baseline, render, save
from .generation.contract import FEATURE_LIMIT, OVERVIEW_LIMIT, Sections, in_scope
from .generation.selection import fixed, prepare
from .models import Identifier, Record, Text
from .report import InputError, load
from .scoring import metric


class Allowed(Record):
    badges: list[Identifier]
    features: list[Identifier]
    tree: list[Identifier]
    architecture: list[Identifier]
    build: list[Identifier]
    test: list[Identifier]


class GenerationManifest(Record):
    version: Text
    cases: dict[Identifier, Allowed]


METRICS = ("errors", "traceability", "inclusion", "coverage", "sections")
Generator = Callable[[EvidenceStore], tuple[Audit, dict[str, str]]]


def score_generation(
    gold: Gold, allowed: Allowed, snapshot: Snapshot, store: EvidenceStore, audit: Audit
) -> dict:
    result, _ = score_sections(gold, allowed, snapshot, store, audit)
    return result


def ambiguous_overview_steps(store: EvidenceStore) -> set[str]:
    """Withhold credit for namesake steps even when a pair displays both Jobs."""
    steps = [f for f in store.facts if f.relation == "has_step" and in_scope(f)]
    parents = defaultdict(set)
    for step in steps:
        parents[step.module, step.object].add(step.subject)
    return {f.id for f in steps if len(parents[f.module, f.object]) > 1}


def score_sections(
    gold: Gold, allowed: Allowed, snapshot: Snapshot, store: EvidenceStore, audit: Audit
) -> tuple[dict, set[str]]:
    """Return the Phase 3 metrics and groups credited specifically in the overview."""
    if (store.repository, store.snapshot) != (
        audit.repository,
        audit.snapshot,
    ) or store.snapshot != snapshot.id:
        raise InputError("snapshot_mismatch")
    if (
        len(audit.sections.features) > FEATURE_LIMIT
        or len(audit.sections.overview) > OVERVIEW_LIMIT
    ):
        raise InputError("budget_exceeded")
    if not {key for _, ids in allowed for key in ids} <= {a.id for a in gold.facts}:
        raise InputError("invalid_expectation")

    answers, located = match_facts(gold, store, snapshot)
    sources = {f.id: f.evidence_id for f in store.facts}
    required = set(gold.required_features)
    extracted = {a.feature for a in answers.values()} & required
    selected, traced, bad_refs, findings = set(), set(), set(), set()
    available = {answer.id for answer in answers.values()}
    unavailable, omitted, credited = [], [], {}
    for section, items in audit.sections:
        permitted = set(
            allowed.features if section == "overview" else getattr(allowed, section)
        )
        valid_ids = set()
        for item in items:
            fid = item.fact_id
            selected.add(fid)
            if fid not in sources:
                findings.add((fid, section, "unknown_fact"))
            elif fid not in located or sources[fid] != item.evidence_id:
                bad_refs.add(fid)
                findings.add((fid, section, "evidence_mismatch"))
            else:
                traced.add(fid)
                if fid not in answers:
                    findings.add((fid, section, "fact_mismatch"))
                elif answers[fid].id not in permitted:
                    findings.add((fid, section, "wrong_section"))
                else:
                    valid_ids.add(fid)
        # A correct feature is still present if only its overview citation is wrong.
        if section in {"features", "overview"}:
            # Ambiguous steps are still true and traceable facts. Withhold only
            # their parent-specific overview credit, before grouping citations.
            excluded = (
                ambiguous_overview_steps(store) if section == "overview" else set()
            )
            credited[section] = {
                answers[fid].feature for fid in valid_ids - excluded
            } & required
        if not (permitted & available):
            unavailable.append(section)
        elif not valid_ids:
            omitted.append(section)

    eligible = len(Sections.model_fields) - len(unavailable)
    errors = {fid for fid, _, _ in findings}
    covered = credited["features"]
    result = {
        "sections": metric(eligible - len(omitted), eligible),
        "omitted_sections": omitted,
        "unavailable_sections": unavailable,
        "errors": metric(len(errors), len(selected)),
        "traceability": metric(len(traced - bad_refs), len(selected)),
        "inclusion": metric(len(covered), len(extracted)),
        "coverage": metric(len(covered), len(required)),
        "covered": sorted(covered),
        "missing_analysis": sorted(required - extracted),
        "missing_generation": sorted(extracted - covered),
        "findings": [
            {"id": fid, "section": section, "reason": reason}
            for fid, section, reason in sorted(findings)
        ],
        "unresolved": len(store.unresolved),
    }
    return result, credited["overview"]


def summarize(rows: list[dict], metrics: tuple[str, ...] = METRICS) -> dict:
    scored = [row for row in rows if row["status"] == "scored"]
    by_section = {}
    for section in Sections.model_fields:
        eligible = [r for r in scored if section not in r["unavailable_sections"]]
        by_section[section] = metric(
            sum(section not in r["omitted_sections"] for r in eligible), len(eligible)
        )
    return {
        "by_section": by_section,
        "planned": len(rows),
        "scored": len(scored),
        "unscored": len(rows) - len(scored),
        "failures": dict(Counter(r["failure"] for r in rows if r["failure"])),
        "unresolved": sum(r["unresolved"] for r in scored),
        **{
            key: metric(
                sum(r[key]["numerator"] for r in scored),
                sum(r[key]["denominator"] for r in scored),
            )
            for key in metrics
        },
    }


def check_files(directory: Path, files: dict[str, str]) -> None:
    for name, content in files.items():
        path = directory / name
        if path.is_symlink() or not path.is_file():
            raise InputError("missing_output")
        expected = content.encode()
        if path.stat().st_size != len(expected) or path.read_bytes() != expected:
            raise InputError("render_mismatch")


def check_accounting(store: EvidenceStore, audit: Audit) -> None:
    sources = {f.id: f.evidence_id for f in store.facts}
    missing = [k for k, items in audit.sections if not items]
    if audit.missing != missing or audit.unresolved_count != len(store.unresolved):
        raise InputError("invalid_audit")
    used = {(i.fact_id, k) for k, items in audit.sections for i in items}
    selected = {fid for fid, _ in used}
    omitted = set()
    for item in audit.excluded:
        key = (item.fact_id, item.section)
        if (
            sources.get(item.fact_id) != item.evidence_id
            or key in used
            or key in omitted
            or (item.section is None and item.fact_id in selected)
        ):
            raise InputError("invalid_audit")
        omitted.add(key)
    if sources.keys() - selected - {fid for fid, _ in omitted}:
        raise InputError("invalid_audit")


def generate_fixture(store: EvidenceStore) -> tuple[Audit, dict[str, str]]:
    """Reproduce the Phase 3 synthetic run fixtures, without real-world trust."""
    audit = fixed(store, prepare(store))
    return audit, render(store, audit)


def read_audit(root: Path, store: EvidenceStore, *, baseline: bool = False) -> Audit:
    for path in (root, root / "badges", root / "audit.json", root / "evidence.json"):
        if path.is_symlink():
            raise InputError("unsafe_output")
    source = root / "evidence.json"
    if source.exists() and (
        not source.is_file() or load(source, EvidenceStore) != store
    ):
        raise InputError("store_mismatch")
    if not (root / "audit.json").is_file():
        raise InputError("missing_output")
    audit = load(root / "audit.json", Audit)
    expected = fixed(store, prepare(store), baseline=baseline)
    if (
        audit.policy_version != expected.policy_version
        or audit.excluded != expected.excluded
        or audit.module_status != expected.module_status
        or (not baseline and audit.sections.features != expected.sections.features)
    ):
        raise InputError("invalid_audit")
    return audit


@dataclass
class VerifiedSample:
    store: EvidenceStore
    audit: Audit
    files: dict[str, str]
    overview_groups: set[str]


def evaluate_sample(
    gold: Gold,
    allowed: Allowed,
    snapshot: Snapshot,
    name: str,
    samples_dir: Path | None,
    from_dir: Path | None,
    *,
    producer: Generator | None = None,
    baseline: bool = False,
) -> tuple[dict, VerifiedSample | None]:
    store = extract(snapshot, name)
    if from_dir is None:
        generator = producer or (generate_baseline if baseline else generate_fixture)
        audit, files = generator(store)
    else:
        audit = read_audit(from_dir / name, store, baseline=baseline)
    result, overview_groups = score_sections(gold, allowed, snapshot, store, audit)
    check_accounting(store, audit)
    try:
        expected = render(store, audit)
    except ValueError:
        return {**unscored("invalid_selection"), "findings": result["findings"]}, None
    if from_dir is not None:
        check_files(from_dir / name, expected)
    elif files != expected:
        raise InputError("render_mismatch")
    elif samples_dir is not None:
        try:
            save(samples_dir / name, audit, files, store)
            check_files(samples_dir / name, expected)
        except (OSError, ValueError) as exc:
            raise InputError("output_error") from exc
    row = {
        **result,
        "status": "scored",
        "failure": None,
        "selection_digest": digest(audit.sections.model_dump()),
        "snapshot": snapshot.id,
        "missing_sections": audit.missing,
        "policy_version": audit.policy_version,
        "template_version": audit.template_version,
    }
    return row, VerifiedSample(store, audit, expected, overview_groups)


def evaluate_case(
    gold: Gold,
    allowed: Allowed,
    snapshot: Snapshot,
    name: str,
    samples_dir: Path | None,
    from_dir: Path | None,
) -> dict:
    result, sample = evaluate_sample(
        gold, allowed, snapshot, name, samples_dir, from_dir
    )
    if sample is not None:
        result["module_coverage"] = sample.audit.module_coverage.model_dump()
    return result


def unscored(reason: str) -> dict:
    return {
        "status": "unscored",
        "failure": reason,
        **dict.fromkeys(
            (
                *METRICS,
                "covered",
                "missing_generation",
                "missing_analysis",
                "findings",
                "unresolved",
                "missing_sections",
                "omitted_sections",
                "unavailable_sections",
            )
        ),
    }


def evaluate_generation(
    dataset: Path, *, samples_dir: Path | None = None, from_dir: Path | None = None
) -> dict:
    directory = dataset / "analysis"
    manifest = load(directory / "manifest.json", AnalysisManifest)
    expectations = load(dataset / "generation/manifest.json", GenerationManifest)
    rows = []
    groups = defaultdict(list)
    for case in sorted(manifest.cases, key=lambda c: c.case_id):
        name = case.case_id
        row = {"case_id": name, "kind": case.kind, "module_coverage": None}
        try:
            gold = load(directory / f"{name}.json", Gold)
            if name not in expectations.cases:
                raise InputError("missing_expectation")
            snapshot = scan(dataset / case.dataset / name / "source")
            result = evaluate_case(
                gold, expectations.cases[name], snapshot, name, samples_dir, from_dir
            )
            row.update(result)
        except InputError as exc:
            row.update(unscored(str(exc)))
        except OSError:
            row.update(unscored("unreadable_source"))
        except Exception:  # noqa: BLE001 - one broken case must not erase the others
            row.update(unscored("processing_error"))
        rows.append(row)
        groups[case.kind].append(row)
    return {
        "dataset_version": manifest.version,
        "generation_version": expectations.version,
        "limits": {"overview": OVERVIEW_LIMIT, "features": FEATURE_LIMIT},
        "not_evaluated": [
            "real_repository_accuracy",
            "runtime_environment",
            "readability",
            "publication",
        ],
        "cases": rows,
        "overall": summarize(rows, (*METRICS, "module_coverage")),
        "by_kind": {
            kind: summarize(group, (*METRICS, "module_coverage"))
            for kind, group in groups.items()
        },
    }
