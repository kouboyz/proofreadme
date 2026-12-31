"""Choose references only. No access to source files, prose or expected answers."""

from collections import Counter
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
    ModuleCoverage,
    ModuleStatus,
    Section,
    Sections,
    command_exclusion,
    in_scope,
    parameterized_route,
    tree_path,
)
from .guidance import preview_audit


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


def spread(candidates: list[Fact]) -> list[Fact]:
    """Reserve an individual route and a Job. Spread ties within each priority."""
    if len(candidates) <= FEATURE_LIMIT:
        return candidates
    chosen = []
    counts = Counter()
    # Count the protected operations before breaking any ties. A module
    # represented by its Job need not consume a tied HTTP slot as well.
    jobs = [f for f in candidates if f.fact_type == "job"]
    http_modules = {f.module for f in candidates if f.fact_type == "endpoint"}
    # If possible, represent a module reachable only through its Job.
    # Otherwise allow the reserved route to break ties between Jobs.
    job_modules = {f.module for f in jobs}
    preferred = (job_modules - http_modules) or job_modules
    route = min(
        (f for f in candidates if parameterized_route(f)),
        key=lambda f: preferred == {f.module},
        default=None,
    )
    if route:
        chosen.append(route)
        counts[route.module] += 1
    if jobs:
        job = min(jobs, key=lambda f: (f.module not in preferred, counts[f.module]))
        chosen.append(job)
        counts[job.module] += 1

    reserved = {f.id for f in chosen}
    for kind in FEATURES:
        group = [f for f in candidates if f.fact_type == kind and f.id not in reserved]
        while group and len(chosen) < FEATURE_LIMIT:
            # min preserves the original candidate order for equal counts.
            fact = min(group, key=lambda f: counts[f.module])
            chosen.append(fact)
            counts[fact.module] += 1
            group.remove(fact)
        if len(chosen) == FEATURE_LIMIT:
            break
    return list(ranked(FEATURES, chosen))


def module_status(
    store: EvidenceStore, candidates: list[Fact], features: list[Fact]
) -> dict[str, ModuleStatus]:
    eligible = {f.module for f in candidates}
    selected = {f.module for f in features}
    active = {s.module for s in store.files if s.usage in {"production", "build"}}
    result = {}
    for module in sorted(store.modules):
        if module in selected:
            result[module] = "selected"
        elif module in eligible:
            result[module] = "feature_limit"
        elif module in active:
            result[module] = "no_candidate"
        else:
            result[module] = "out_of_scope"
    return result


def select(store: EvidenceStore) -> Audit:
    return preview_audit(store, fixed(store, prepare(store)))


def fixed(
    store: EvidenceStore,
    pool: Pool,
    *,
    baseline: bool = False,
    order: list[int] | None = None,
) -> Audit:
    active, evidence, candidates = pool.active, pool.evidence, pool.candidates
    build, test = pool.build, pool.test
    excluded = pool.excluded.copy()
    features = candidates[:FEATURE_LIMIT] if baseline else spread(candidates)
    if order is not None:
        if (
            baseline
            or len(set(order)) != len(features)
            or len(order) != len(features)
            or any(type(i) is not int or not 1 <= i <= len(candidates) for i in order)
        ):
            raise ValueError("invalid feature order")
        features = [candidates[i - 1] for i in order]
    selected_ids = {f.id for f in features}
    status = None if baseline else module_status(store, candidates, features)
    excluded.extend(
        exclude(f, "feature_limit", "features")
        for f in candidates
        if f.id not in selected_ids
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
        policy_version="rules-1" if baseline else "rules-2",
        template_version="ja-1" if baseline else "ja-2",
        module_status=status,
        module_coverage=ModuleCoverage.from_status(status)
        if status is not None
        else None,
        repository=store.repository,
        snapshot=store.snapshot,
        sections=sections,
        excluded=excluded,
        missing=[k for k, items in sections if not items],
        unresolved_count=len(store.unresolved),
    )
