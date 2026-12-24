"""Preselect baseline declarations using only the validated production pool."""

import re
from collections import Counter, defaultdict
from typing import Literal

from pydantic import Field

from ..models import Record
from .contract import FEATURE_LIMIT
from .selection import Pool

CAPS = {"protect_one": 1, "protect_two": 2}


class Protection(Record):
    id: int = Field(ge=1, le=FEATURE_LIMIT)
    reason: Literal["job", "parameterized_route", "package_type", "type_family"]


def protect(pool: Pool, capacity: int) -> list[Protection]:
    """Rank only A's entries, using the full candidate list for context."""
    verbs = Counter(
        (f.module, f.object.partition(" ")[0])
        for f in pool.candidates
        if f.fact_type == "endpoint"
    )
    types = defaultdict(set)
    for fact in pool.candidates:
        if fact.fact_type == "java_type":
            package, _, name = fact.object.rpartition(".")
            types[fact.module, package].add(name)
    ranked = {}
    for index, fact in enumerate(pool.candidates[:FEATURE_LIMIT], 1):
        if fact.fact_type == "job":
            ranked[index] = ((0,), "job")
        elif fact.fact_type == "endpoint":
            verb, _, path = fact.object.partition(" ")
            parts = [part for part in path.split("/") if part]
            if any(re.fullmatch(r"\{[\w.-]+\}", part) for part in parts):
                fixed_tail = not ("{" in parts[-1] or "}" in parts[-1])
                rank = (1, verbs[fact.module, verb], not fixed_tail, len(parts))
                ranked[index] = (rank, "parameterized_route")
        elif fact.fact_type == "java_type":
            package, _, name = fact.object.rpartition(".")
            if package and package.rpartition(".")[2].casefold() == name.casefold():
                ranked[index] = ((2,), "package_type")
            elif (
                sum(
                    other.startswith(name)
                    and other[len(name) : len(name) + 1].isupper()
                    for other in types[fact.module, package]
                )
                >= 2
            ):
                ranked[index] = ((3,), "type_family")

    chosen = []
    modules = set()
    while ranked and len(chosen) < capacity:
        index = min(
            ranked,
            key=lambda i: (pool.candidates[i - 1].module in modules, ranked[i][0], i),
        )
        modules.add(pool.candidates[index - 1].module)
        chosen.append(Protection(id=index, reason=ranked.pop(index)[1]))
    return chosen
