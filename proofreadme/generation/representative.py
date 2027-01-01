"""Rank production declarations without inferring behavior or consulting a gold set."""

import re
from collections import Counter
from dataclasses import dataclass

from ..analysis.evidence import EvidenceStore, Fact
from .contract import FEATURE_LIMIT, FEATURES, parameterized_route

# One slot for updating a resource before both partial and full updates.
VERBS = {"GET": 0, "POST": 1, "PUT": 2, "PATCH": 2, "DELETE": 3}
MAINTENANCE = re.compile(r"(?:archive|purge|cleanup|prune|vacuum|rotate)(?=[A-Z_\-]|$)")


@dataclass(frozen=True)
class Route:
    module: str
    method: str
    path: tuple[str, ...]
    root: tuple[str, ...]

    @classmethod
    def read(cls, fact: Fact):
        method, _, raw = fact.object.partition(" ")
        path = tuple(
            "{}" if re.fullmatch(r"\{[\w.-]+\}", part) else part
            for part in raw.split("/")
            if part
        )
        root = path[: path.index("{}")] if "{}" in path else path
        return cls(fact.module, method, path, root)

    @property
    def operation(self):
        return self.module, self.root, VERBS.get(self.method, self.method)

    @property
    def child(self):
        return len(self.path) > len(self.root) + 1


def routes_in(facts):
    return {f.id: Route.read(f) for f in facts if f.fact_type == "endpoint"}


def dedicated_actions(routes):
    """Suffixes bound to one verb, unlike a nested collection or item."""
    bindings = Counter((r.module, r.path) for r in routes.values())
    return {
        key
        for key, r in routes.items()
        if r.child and bindings[r.module, r.path] == 1 and r.path[-1] != "{}"
    }


def maintenance(job):
    return bool(MAINTENANCE.match(job.object))


def spread(candidates: list[Fact], store: EvidenceStore | None = None) -> list[Fact]:
    """Keep a parameterized endpoint and a Job, then spend up to five slots."""
    if len(candidates) <= FEATURE_LIMIT:
        return candidates
    chosen = []
    counts = Counter()
    routes = routes_in(candidates)
    actions = dedicated_actions(routes)
    operations = set()

    def http_rank(f):
        r = routes[f.id]
        # Cover the collection and item operations before variants. An isolated
        # suffix is more informative than a repeated list/detail or child CRUD.
        duplicate = r.operation in operations
        if not r.child and not duplicate:
            tier = 0
        elif f.id in actions:
            tier = 1
        else:
            tier = 2
        return (
            tier,
            len(r.path),
            tier == 1 and r.method != "POST",
            VERBS.get(r.method, 4),
        )

    def take(f):
        chosen.append(f)
        counts[f.module] += 1
        if f.id in routes:
            operations.add(routes[f.id].operation)

    jobs = [f for f in candidates if f.fact_type == "job"]
    http_modules = {r.module for r in routes.values()}
    job_modules = {f.module for f in jobs}
    preferred = (job_modules - http_modules) or job_modules
    route = min(
        (f for f in candidates if f.id in routes),
        key=lambda f: (
            not parameterized_route(f),
            preferred == {f.module},
            http_rank(f),
        ),
        default=None,
    )
    if route:
        take(route)
    if jobs:
        take(
            min(
                jobs,
                key=lambda f: (
                    f.module not in preferred,
                    counts[f.module],
                    maintenance(f),
                ),
            )
        )

    # Retain an imported public model in mixed projects when this still leaves
    # space for every as-yet unrepresented HTTP and Job module.
    types = [f for f in candidates if f.fact_type == "java_type"]
    sources = http_modules | job_modules
    imported = set()
    if (
        store
        and len(chosen) + len((http_modules | job_modules) - counts.keys())
        < FEATURE_LIMIT
    ):
        imported = {
            (f.object, f.evidence_id)
            for f in store.facts
            if f.fact_type == "static_import"
            and f.usage == "production"
            and f.module in sources
            and f.object not in sources
        }
    if imported:
        refs = {e.id: e for e in store.evidence}
        targets = {(module, refs[ref].symbol) for module, ref in imported}
        model = next(
            (
                f
                for f in types
                if f.relation in {"declares_record", "declares_interface"}
                and (f.module, f.object) in targets
            ),
            None,
        )
        if model:
            take(model)

    # Alternate API surfaces with the data records shared by those signatures.
    # A reverse/overloaded interface should not displace an unrelated contract.
    links = store.signature_records if store else {}
    freq = Counter(r for f in types for r in links.get(f.id, {}))
    entries = {e.fact_id for e in store.entries} if store else set()

    contracts = {f.module for f in types if f.relation == "declares_interface"}
    entry_names = Counter(f.object for f in types if f.id in entries)

    def type_rank(f):
        if store and f.id in store.java_jobs:
            return (0,)

        if f.id in links:
            peers = links[f.id].keys()
            used = [s for s in chosen if s.module == f.module and s.id in links]
            known = {r for s in used for r in links[s.id]}
            return (
                1,
                len(used),
                -min(2, len(peers - known)),
                -sum(freq[r] for r in peers),
            )
        if freq[f.id]:
            used_records = sum(s.module == f.module and s.id in freq for s in chosen)
            return (1, used_records, 0, -freq[f.id])
        if f.relation == "declares_interface":
            return (2,)
        if f.id in entries:
            # A bare main is weak evidence in a library or a shared helper.
            if f.module in contracts or entry_names[f.object] > 1:
                return (6,)
            return (3,)
        if store and f.id in store.public_members:
            return (4, any(s.object == f.object for s in chosen))
        return (5,)

    ranks = {"endpoint": http_rank, "job": maintenance, "java_type": type_rank}
    reserved = {f.id for f in chosen}
    for kind in FEATURES:
        group = [f for f in candidates if f.fact_type == kind and f.id not in reserved]
        rank = ranks.get(kind, lambda _: 0)
        while group and len(chosen) < FEATURE_LIMIT:
            best = min(group, key=lambda f: (counts[f.module], rank(f)))
            take(best)
            group.remove(best)
        if len(chosen) == FEATURE_LIMIT:
            break
    return chosen


def breadth(
    store: EvidenceStore, features: list[Fact], actions: set[str]
) -> tuple[int, ...]:
    """Independent minimums for accepting a model's alternative selection."""
    routes = routes_in(features).values()
    signatures = [
        store.signature_records[f.id]
        for f in features
        if f.id in store.signature_records
    ]
    return (
        len({f.module for f in features}),
        len({r.operation for r in routes if not r.child}),
        len({r.method for r in routes}),
        sum(f.id in actions for f in features),
        sum(f.id in actions and f.object.startswith("POST ") for f in features),
        len({(r.operation, r.path if r.child else ()) for r in routes}),
        sum(f.fact_type == "job" and not maintenance(f) for f in features),
        sum(any(e.fact_id == f.id for e in store.entries) for f in features),
        len(signatures),
        len({r for peers in signatures for r in peers}),
        sum(f.relation == "declares_record" for f in features),
    )
