"""Choose references only. No access to source files, prose or expected answers."""

from collections.abc import Iterable
from dataclasses import dataclass

from ..analysis.evidence import Evidence, EvidenceStore, Fact, digest
from .contract import (
    BADGES,
    EDGES,
    FEATURE_LIMIT,
    FEATURES,
    OVERVIEW_LIMIT,
    TREE,
    Audit,
    Citation,
    Exclusion,
    Section,
    Sections,
    command_exclusion,
    in_scope,
    tree_path,
)


def feature_key(fact: Fact) -> tuple:
    parent = fact.subject if fact.relation == "has_step" else None
    return (fact.module, fact.fact_type, fact.relation, parent, fact.object)


def edge_key(fact: Fact) -> tuple:
    return (fact.subject, fact.object, fact.relation, fact.scope)


def ranked(kinds: tuple[str, ...], candidates: list[Fact]) -> Iterable[Fact]:
    for kind in kinds:
        yield from (f for f in candidates if f.fact_type == kind)


def exclude(f: Fact, reason: str, section: Section | None = None) -> Exclusion:
    return Exclusion(
        fact_id=f.id, evidence_id=f.evidence_id, section=section, reason=reason
    )


def select_commands(
    ordered: list[Fact], excluded: list[Exclusion]
) -> tuple[list[Fact], list[Fact]]:
    build, test = [], []
    for f in ordered:
        if not f.command:
            continue
        for section, chosen in (("build", build), ("test", test)):
            reason = command_exclusion(f, section)
            if reason in {"definition_only", "failed_run"}:
                excluded.append(exclude(f, reason))
                break
            if reason:
                excluded.append(exclude(f, reason, section))
            else:
                chosen.append(f)
    return build, test


def feature_candidates(
    active: list[Fact], evidence: dict[str, Evidence], excluded: list[Exclusion]
) -> list[Fact]:
    owners = {
        (f.module, f.subject)
        for f in active
        if f.fact_type in ("endpoint", "job", "step")
        and evidence[f.evidence_id].extractor == "java"
    }
    features = {}
    for f in ranked(FEATURES, active):
        if f.fact_type == "java_type" and (f.module, f.object) in owners:
            excluded.append(exclude(f, "container_type", "features"))
        elif feature_key(f) in features:
            excluded.append(exclude(f, "duplicate", "features"))
        else:
            features[feature_key(f)] = f

    return list(features.values())


@dataclass
class Pool:
    """Common input to ranking, before either section's limit is applied."""

    evidence: dict[str, Evidence]
    active: list[Fact]
    build: list[Fact]
    test: list[Fact]
    excluded: list[Exclusion]
    candidates: list[Fact]

    @property
    def candidates_digest(self) -> str:
        return digest([[f.id, f.evidence_id] for f in self.candidates])


def prepare(store: EvidenceStore) -> Pool:
    store.references()
    evidence = {e.id: e for e in store.evidence}
    ordered = sorted(store.facts, key=lambda f: (f.module, f.object, f.subject, f.id))
    excluded = []
    active = []
    for f in ordered:
        if f.command is not None:
            continue
        if in_scope(f):
            active.append(f)
        else:
            excluded.append(exclude(f, "out_of_scope"))
    build, test = select_commands(ordered, excluded)
    candidates = feature_candidates(active, evidence, excluded)
    return Pool(evidence, active, build, test, excluded, candidates)


def select(store: EvidenceStore) -> Audit:
    return fixed(store, prepare(store))


def fixed(store: EvidenceStore, pool: Pool) -> Audit:
    active, evidence, candidates = pool.active, pool.evidence, pool.candidates
    build, test = pool.build, pool.test
    excluded = pool.excluded.copy()
    features = candidates[:FEATURE_LIMIT]
    excluded.extend(
        exclude(f, "feature_limit", "features") for f in candidates[FEATURE_LIMIT:]
    )
    badges = {}
    for f in ranked(BADGES, active + build):
        tech = evidence[f.evidence_id].technology
        if tech:
            badges.setdefault(tech, f)
    tree = {}
    for f in ranked(TREE, active):
        tree.setdefault(tree_path(evidence[f.evidence_id]), f)
    edges = {}
    for f in ranked(EDGES, active):
        edges.setdefault(edge_key(f), f)

    def cite(facts: Iterable[Fact]) -> list[Citation]:
        return [Citation(fact_id=f.id, evidence_id=f.evidence_id) for f in facts]

    sections = Sections(
        badges=cite(badges.values()),
        overview=cite(features[:OVERVIEW_LIMIT]),
        features=cite(features),
        tree=cite(tree[path] for path in sorted(tree)),
        architecture=cite(edges.values()),
        build=cite(build),
        test=cite(test),
    )
    accounted = {c.fact_id for _, items in sections for c in items} | {
        e.fact_id for e in excluded
    }
    for f in active:
        if f.id in accounted:
            continue
        if f.fact_type in {
            "parent",
            "module",
            "java_version",
            "dependency",
            "source_directory",
        }:
            reason = "build_metadata"
        elif f.fact_type in (*EDGES, *BADGES):
            reason = "already_represented"
        else:
            reason = "unsupported_fact"
        excluded.append(exclude(f, reason))
    return Audit(
        policy_version="rules-1",
        template_version="ja-1",
        repository=store.repository,
        snapshot=store.snapshot,
        sections=sections,
        excluded=excluded,
        missing=[k for k, items in sections if not items],
        unresolved_count=len(store.unresolved),
    )
