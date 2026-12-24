"""Measure post-E3 exchanges on both independent and fixed model responses."""

from proofreadme.generation.balance import VARIANTS, balance
from proofreadme.generation.contract import FEATURE_LIMIT
from proofreadme.generation.selection import prepare


def earlier_plan(plan):
    """Evaluate the original E3 supplement at its own boundary."""
    if plan.balance is None:
        return plan
    before = plan.balance.before
    levels = plan.levels if before == plan.selected else plan.levels[:-1]
    if not levels or levels[-1] != before:
        raise ValueError("missing E3 boundary")
    return plan.model_copy(
        update={"selected": before, "levels": levels, "balance": None}
    )


def measure_balance(row, store, catalog, plan, method, groups):
    def credit(ids):
        return {groups.get(catalog.candidates[i - 1].fact_id) for i in ids} - {None}

    def effect(log, selected):
        initial = log.before if log else selected
        before, after = credit(initial), credit(selected)
        change = {
            "before": initial,
            "selected": selected,
            "steps": [s.model_dump() for s in log.steps] if log else [],
            "covered": sorted(after),
            "gained": sorted(after - before),
            "lost": sorted(before - after),
        }
        if "primary_covered" in row:
            primary = set(row["primary_covered"] + row["primary_missing"])
            change.update(
                gained_primary=sorted((after - before) & primary),
                lost_primary=sorted((before - after) & primary),
            )
        return change

    if sorted(credit(plan.selected)) != row["covered"]:
        raise ValueError("balance score mismatch")
    if plan.fallback:
        return
    if method in VARIANTS:
        change = effect(plan.balance, plan.selected)
        row["balance"] = change
        if change["before"] != plan.selected:
            row["stages"].append(
                {
                    "stage": "balance",
                    "count": len(plan.selected),
                    "groups": row["covered"],
                    "retained": [len(row["covered"]), row["extraction"][0]],
                }
            )
    elif method == "library_roles":
        # Use exactly this trial's completed E3 plan. No provider or selection retry.
        pool = prepare(store)
        fixed = {}
        for variant in VARIANTS:
            if len(pool.candidates) <= FEATURE_LIMIT:
                selected, log = plan.selected, None
            else:
                selected, log = balance(pool, plan.selected, plan.protected, variant)
            fixed[variant] = effect(log, selected)
        row["fixed_e3"] = fixed


def aggregate_effects(report):
    """Keep diagnostic group deltas distinct from independent measurements."""

    def summary(effects):
        if None in effects:
            return None
        return {
            "changed": sum(e["before"] != e["selected"] for e in effects),
            "exchanges": sum(
                s["status"] == "applied" for e in effects for s in e["steps"]
            ),
            **{
                metric: sum(len(e[metric]) for e in effects)
                for metric in ("gained", "lost", "gained_primary", "lost_primary")
                if all(metric in e for e in effects)
            },
        }

    def valid(item, index):
        trial = item["trials"][index]
        return (
            item["replayed"][index]
            and item.get("provider_check") == "ok"
            and trial.get("comparable", True)
            and None not in trial["cases"].values()
        )

    ref = report["library_roles"]
    for method in VARIANTS:
        item = report[method]
        for index, (trial, e3) in enumerate(
            zip(item["trials"], ref["trials"], strict=True)
        ):
            independent = [r.get("balance") for r in trial["results"].values()]
            fixed = [r.get("fixed_e3", {}).get(method) for r in e3["results"].values()]
            trial["balance"] = summary(independent) if valid(item, index) else None
            trial["fixed_e3"] = summary(fixed) if valid(ref, index) else None
            trial["opportunities"] = (
                trial["fixed_e3"]["changed"] if trial["fixed_e3"] else None
            )
