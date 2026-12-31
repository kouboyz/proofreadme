"""Production Java import targets supported by the stored Maven declarations."""

from collections import defaultdict
from collections.abc import Iterable

from .evidence import Fact


class ImportTargets:
    def __init__(self, facts: Iterable[Fact]):
        self.direct = defaultdict(set)
        self.compile = defaultdict(set)
        self.reachable = {}
        for fact in facts:
            if fact.fact_type != "module_dependency" or fact.usage != "production":
                continue
            if fact.scope in {"compile", "provided"}:
                self.direct[fact.module].add(fact.object)
            if fact.scope == "compile":
                self.compile[fact.module].add(fact.object)

    def possible_owners(self, module: str) -> set[str]:
        # The stored edges do not carry optional/exclusion flags. Conservatively
        # include all possible local compile paths, even when reloading a Store.
        if module not in self.reachable:
            seen = {module}
            pending = list(self.direct[module])
            while pending:
                item = pending.pop()
                if item not in seen:
                    seen.add(item)
                    pending.extend(self.compile[item])
            self.reachable[module] = seen
        return self.reachable[module]

    def resolve(self, module: str, owners: list[str | None]) -> str | None:
        if len(owners) == 1:
            return owners[0]
        # Unsupported declarations and duplicate declarations in one module
        # cannot be resolved by choosing a module. Require a direct declaration.
        if not owners or None in owners or not self.direct[module]:
            return None
        possible = self.possible_owners(module)
        candidates = [owner for owner in owners if owner in possible]
        if len(candidates) == 1 and candidates[0] in self.direct[module]:
            return candidates[0]
        return None
