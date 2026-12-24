"""Additional, deterministic exchanges on the five validated E3 references."""

import re
from collections import Counter
from typing import Literal

from pydantic import Field

from ..models import Record
from .contract import FEATURE_LIMIT
from .protection import Protection
from .selection import Pool, feature_key

VARIANTS = ("job_balance", "read_balance", "update_balance")
BALANCE_METHODS = ("rules", "staged", "protect_one", "library_roles", *VARIANTS)


class Exchange(Record):
    rule: Literal["job", "read", "update"]
    status: Literal["applied", "no_match", "ambiguous", "protected", "skipped"]
    removed: int | None = None
    added: int | None = None
    witnesses: list[int] = Field(default_factory=list)


class Balance(Record):
    before: list[int]
    steps: list[Exchange] = Field(max_length=3)


def xml_options(pool, selected):
    """Require an explicit local edge and a different, unrepresented XML job."""

    def key(f):
        return f.module, f.object

    def parent(f):
        return f.module, f.subject

    def source(f):
        return pool.evidence[f.evidence_id].file

    jobs = Counter(key(f) for f in pool.active if f.fact_type == "job")
    xml = {
        i: f
        for i, f in enumerate(pool.candidates, 1)
        if f.relation == "defines_job"
        and pool.evidence[f.evidence_id].extractor == "batch_xml"
    }
    shown = {i: f for i, f in xml.items() if i in selected}
    steps = {
        i: pool.candidates[i - 1]
        for i in selected
        if pool.candidates[i - 1].relation == "has_step"
        and pool.evidence[pool.candidates[i - 1].evidence_id].extractor == "batch_xml"
    }
    represented = {parent(f) for f in steps.values()}
    for old, step in steps.items():
        for witness, job in shown.items():
            if key(job) != parent(step) or source(job) != source(step):
                continue
            for new, target in xml.items():
                if (
                    new not in selected
                    and target.module == step.module
                    and key(target) not in represented
                ):
                    yield (
                        old,
                        new,
                        [witness],
                        jobs[key(job)] != 1 or jobs[key(target)] != 1,
                    )


def http_options(pool, selected, *, last):
    """Compare complete path segments in the same module. Do not guess aliases."""
    shown = {
        i: pool.candidates[i - 1]
        for i in selected
        if pool.candidates[i - 1].fact_type == "endpoint"
    }
    for old, fact in shown.items():
        verb, _, path = fact.object.partition(" ")
        base, separator, parameter = path.rpartition("/")
        base = base or "/"
        if (
            verb != "GET"
            or not separator
            or not re.fullmatch(r"\{[\w.-]+\}", parameter)
        ):
            continue
        routes = {f.object: i for i, f in shown.items() if f.module == fact.module}
        create = routes.get("POST " + base)
        if not create:
            continue
        witnesses = [create]
        if last:
            if sum(op.startswith("GET ") for op in routes) != 1:
                continue
            if any(
                op in (v + path for v in ("PUT ", "PATCH "))
                or op.startswith(("PUT " + path + "/", "PATCH " + path + "/"))
                for op in routes
            ):
                continue
        else:
            listing = routes.get("GET " + base)
            if not listing:
                continue
            witnesses.append(listing)
        prefix = ("PATCH " if last else "POST ") + path + "/"
        for new, candidate in enumerate(pool.candidates, 1):
            if (
                new in selected
                or candidate.module != fact.module
                or candidate.fact_type != "endpoint"
            ):
                continue
            if candidate.object.startswith(prefix) and re.fullmatch(
                r"[^/{}]+", candidate.object[len(prefix) :]
            ):
                yield old, new, witnesses, False


def balance(
    pool: Pool, selected: list[int], protected: list[Protection], method: str
) -> tuple[list[int], Balance]:
    """Apply at most one XML and one HTTP exchange, never break ties by name."""
    ids = set(selected)
    reserved = {p.id for p in protected}
    if (
        method not in VARIANTS
        or len(pool.candidates) <= FEATURE_LIMIT
        or len(ids) != FEATURE_LIMIT
        or sorted(ids) != selected
        or any(type(i) is not int or not 1 <= i <= len(pool.candidates) for i in ids)
    ):
        raise ValueError("invalid balance input")
    counts = Counter(feature_key(f) for f in pool.active)

    def exchange(rule, options):
        first = next(options, None)
        if first is None:
            return Exchange(rule=rule, status="no_match")
        old, new, witnesses, ambiguous = first
        if (
            ambiguous
            or next(options, None) is not None
            or any(
                counts[feature_key(pool.candidates[i - 1])] != 1
                for i in (old, new, *witnesses)
            )
        ):
            return Exchange(rule=rule, status="ambiguous")
        if old in reserved:
            return Exchange(rule=rule, status="protected")
        ids.remove(old)
        ids.add(new)
        return Exchange(
            rule=rule, status="applied", removed=old, added=new, witnesses=witnesses
        )

    steps = [exchange("job", xml_options(pool, ids))]
    if method != VARIANTS[0]:
        steps.append(exchange("read", http_options(pool, ids, last=False)))
    if method == VARIANTS[2]:
        steps.append(
            exchange("update", http_options(pool, ids, last=True))
            if steps[-1].status == "no_match"
            else Exchange(rule="update", status="skipped")
        )
    return sorted(ids), Balance(before=selected, steps=steps)
