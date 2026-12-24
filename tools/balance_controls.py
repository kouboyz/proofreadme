"""Post-selection scoring for the known and held-out Phase 6n controls."""

from pathlib import Path

from pydantic import RootModel

from proofreadme.analysis.evidence import EvidenceStore, digest
from proofreadme.analysis.scanner import scan
from proofreadme.analysis_report import Gold, match_facts
from proofreadme.generation.contract import FEATURE_LIMIT, Audit
from proofreadme.generation.selection import prepare
from proofreadme.models import Identifier, require_unique
from proofreadme.report import InputError, load

KNOWN = ("buoys", "survey", "spectrum", "tickets")
HOLDOUT = tuple(
    f"{kind}-{i:02d}"
    for kind in ("api", "batch", "library", "mixed")
    for i in range(1, 5)
)


class Primary(RootModel[dict[Identifier, list[Identifier]]]):
    """Independently supplied subset of the required groups for each new case."""


def control_sources(dataset: Path, suite: str) -> dict[str, Path]:
    """Return the complete schedule even if an input is missing."""
    if suite not in ("known", "holdout"):
        raise ValueError("unknown controls")
    phase, keys = ("phase6m", KNOWN) if suite == "known" else ("phase6n", HOLDOUT)
    return {key: dataset / phase / key / "source" for key in keys}


def control_result(source: Path, store: EvidenceStore, audit: Audit, *, holdout: bool):
    """Bind all declarations to the reference before granting any group credit."""
    key = source.parent.name
    root = source.parents[1]
    if (
        key not in (HOLDOUT if holdout else KNOWN)
        or key != store.repository
        or key != audit.repository
        or audit.snapshot != store.snapshot
        or store.unresolved
    ):
        raise ValueError("invalid control")
    try:
        gold = load(root / f"{key}.json", Gold)
        required = set(gold.required_features)
        contract = gold.model_dump()
        if holdout:
            priorities = load(root / "primary.json", Primary).root
            if priorities.keys() != set(HOLDOUT):
                raise ValueError("invalid primary cases")
            require_unique(priorities[key])
            primary = set(priorities[key])
            if not primary or not primary < required:
                raise ValueError("invalid primary groups")
            contract["primary"] = priorities[key]
        snapshot = scan(source)
    except (InputError, OSError):
        raise ValueError("invalid control reference") from None

    answers, traced = match_facts(gold, store, snapshot)
    candidates = {f.id: f.evidence_id for f in prepare(store).candidates}
    if (
        not required
        or len(answers) != len(gold.facts)
        or answers.keys() != candidates.keys()
        or not candidates.keys() <= traced
    ):
        raise ValueError("control declarations changed")
    cited = audit.sections.features
    ids = {c.fact_id for c in cited}
    if (
        len(cited) != min(FEATURE_LIMIT, len(candidates))
        or len(ids) != len(cited)
        or any(candidates.get(c.fact_id) != c.evidence_id for c in cited)
    ):
        raise ValueError("invalid control citation")
    groups = {
        fid: answer.feature
        for fid, answer in answers.items()
        if answer.feature in required
    }
    covered = {groups[fid] for fid in ids if fid in groups}
    result = {
        "extraction": [len(set(groups.values())), len(required)],
        "coverage": [len(covered), len(required)],
        "covered": sorted(covered),
        "missing": sorted(required - covered),
        "expectation_digest": digest(contract),
        # Each cited declaration matched, including ones without group credit.
        "errors": [0, len(cited)],
        "unresolved": 0,
        "untraced": 0,
        "unchecked": 0,
    }
    if holdout:
        result.update(
            primary=[len(covered & primary), len(primary)],
            primary_covered=sorted(covered & primary),
            primary_missing=sorted(primary - covered),
        )
    return result, groups
