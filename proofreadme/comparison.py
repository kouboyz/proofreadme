"""Paired comparisons. Never use historical scores as a baseline."""

from collections import Counter
from math import fsum, isfinite

from .benchmark import EXTRA_METRICS
from .generation_report import METRICS
from .selection_design import methods, selection_mode

SCORES = (*METRICS, *EXTRA_METRICS)
CONTRACT = ("benchmark_version", "dataset_versions", "extractor_versions", "limits")
INPUTS = (
    "snapshot",
    "evidence_digest",
    "candidate_count",
    "candidates_digest",
    "expectation_digest",
    "template_version",
    "kind",
    "cohort",
)
TRIALS = 3
CASES = 10
PLANNED = CASES * TRIALS


def difference(before: dict, after: dict) -> dict:
    """Groups credited in the first output but absent from the second."""

    def deficient(row):
        # Unsupported sections must stay explicitly unknown.
        missing = set(row["missing_sections"])
        unavailable = set(row["unavailable_sections"])
        return (missing ^ unavailable) | set(row["omitted_sections"])

    return {
        **{
            k: sorted(set(before[k]) - set(after[k]))
            for k in ("covered", "primary_covered", "overview_covered")
        },
        "sections": sorted(deficient(after) - deficient(before)),
        "overview_format": (
            before["overview_checks"]["passes"] is True
            and after["overview_checks"]["passes"] is not True
        ),
    }


def deltas(before: dict, after: dict) -> dict:
    def change(old, new):
        return {k: new[k]["numerator"] - old[k]["numerator"] for k in SCORES}

    return {
        "overall": change(before["overall"], after["overall"]),
        **{
            key: {k: change(v, after[key][k]) for k, v in before[key].items()}
            for key in ("by_kind", "by_cohort")
        },
    }


def matches(mode: str, base: dict, row: dict, fallback: bool) -> bool:
    if (
        base["status"] != "scored"
        or row["status"] != "scored"
        or any(base[k] != row[k] for k in INPUTS)
    ):
        return False
    mode = selection_mode(mode, base["candidate_count"])
    if mode == "rules" or fallback:
        return (
            row["policy_version"] == "rules-1"
            and row["output_digest"] == base["output_digest"]
        )
    if row["policy_version"] != "ai-1":
        return False
    if mode == "features":
        return (
            base["choices"]["overview"] == row["choices"]["overview"]
            and base["overview_text"] == row["overview_text"]
        )
    return mode == "both" or base["choices"]["features"] == row["choices"]["features"]


def trial(mode: str, base: dict, run: dict, measurements: list[dict]) -> dict:
    rows = {row["case_id"]: row for row in run["cases"]}
    logs = {row["case_id"]: row for row in measurements}
    comparable = (
        all(run[key] == base[key] for key in CONTRACT)
        and len(run["cases"]) == len(rows) == CASES
        and len(measurements) == len(logs) == CASES
        and rows.keys() == logs.keys()
    )
    target = selection_mode(mode)
    metrics = []
    if target in ("features", "both"):
        metrics.append("primary_recall")
    if target in ("overview", "both"):
        metrics.append("overview_recall")

    cases, improved = {}, []
    for old in base["cases"]:
        name = old["case_id"]
        row = rows.get(name)
        if row is None or not matches(
            mode,
            old,
            row,
            logs.get(name, {}).get("fallback", False)
            or logs.get(name, {}).get("skipped", False),
        ):
            cases[name] = None
            comparable = False
            continue
        cases[name] = {"lost": difference(old, row), "gained": difference(row, old)}
        if old["cohort"] == "added" and any(
            row[k]["numerator"] > old[k]["numerator"] for k in metrics
        ):
            improved.append(name)

    delta = deltas(base, run) if comparable else None
    totals = run["overall"]
    trace = totals["traceability"]
    return {
        "comparable": comparable,
        "accuracy": (
            totals["scored"] == totals["planned"] == CASES
            and not totals["errors"]["numerator"]
            and trace["numerator"] == trace["denominator"]
            and not totals["unresolved"]
            and all(
                not log["final_failure"] and not log["fallback"] and log["retries"] <= 2
                for log in measurements
            )
        ),
        "cases": cases,
        "failures": {
            name: row["failure"]
            for name, row in rows.items()
            if row["status"] == "unscored"
        },
        "improved_cases": sorted(improved) if comparable else [],
        "improvement": comparable
        and len(improved) >= 2
        and (
            target != "both" or all(delta["by_cohort"]["added"][k] > 0 for k in metrics)
        ),
        "delta": delta,
    }


def variation(runs: list[dict]) -> dict:
    by_id = [{r["case_id"]: r for r in run["cases"]} for run in runs]
    changed = {}
    names = set().union(*by_id)
    for name in sorted(names):
        rows = [t.get(name, {}) for t in by_id]
        if any(
            row.get("status") != "scored"
            or row["choices"] != rows[0].get("choices")
            or row["overview_text"] != rows[0].get("overview_text")
            for row in rows
        ):
            changed[name] = [
                row.get("choices") if row.get("status") == "scored" else None
                for row in rows
            ]
    ranges = {}
    for key in SCORES:
        ranges[key] = {}
        for field in ("numerator", "denominator", "rate"):
            values = [r["overall"][key][field] for r in runs]
            ranges[key][field] = None if None in values else [min(values), max(values)]
    return {
        "stable_cases": len(names) - len(changed),
        "changed": changed,
        "ranges": ranges,
    }


def totals(runs: list[dict], measurements: list[list[dict]]) -> dict:
    logs = [log for batch in measurements for log in batch]
    complete = all(
        len(batch) == CASES
        and {m["case_id"] for m in batch} == {r["case_id"] for r in run["cases"]}
        for run, batch in zip(runs, measurements, strict=True)
    )

    def total(key, scale=1):
        values = [log[key] for log in logs]
        if complete and all(v is not None and isfinite(v) and v >= 0 for v in values):
            try:
                return fsum(values) / scale
            except OverflowError:
                return None
        return None

    return {
        **{
            k: sum(r["overall"][k] for r in runs)
            for k in ("planned", "scored", "unscored")
        },
        "initial_failures": sum(bool(m["failures"]) for m in logs),
        "retries": sum(m["retries"] for m in logs),
        "final_failures": sum(m["final_failure"] for m in logs),
        "fallbacks": sum(m["fallback"] for m in logs),
        "elapsed_seconds": total("elapsed_ns", 10**9),
        "cost_yen": total("cost_yen"),
    }


def compare(
    runs: dict[str, list[dict]],
    measurements: dict[str, list[list[dict]]],
    replayed: dict[str, list[bool]],
    *,
    extended: bool = False,
) -> dict:
    """Compare verified samples, retaining unknown measurements and all trials."""
    design = {key: key for key in methods(extended)}
    return compare_methods(runs, measurements, replayed, design, extended=extended)


def compare_methods(runs, measurements, replayed, design, *, extended=True):
    """Apply the same adoption gates to each method's declared target sections."""
    if any(
        set(table) != set(design) or any(len(v) != TRIALS for v in table.values())
        for table in (runs, measurements, replayed)
    ):
        raise ValueError("expected all methods and three trials")

    base = runs["rules"][0]
    if len({r["case_id"] for r in base["cases"]}) != CASES or Counter(
        r["cohort"] for r in base["cases"]
    ) != {"added": 5, "original": 5}:
        raise ValueError("expected ten benchmark cases")
    results = {}
    for mode in design:
        trials = [
            trial(design[mode], base, run, batch)
            for run, batch in zip(runs[mode], measurements[mode], strict=True)
        ]
        summary = totals(runs[mode], measurements[mode])
        if extended:
            summary["model_calls"] = sum(
                item["model_calls"] for batch in measurements[mode] for item in batch
            )
        changes = variation(runs[mode])
        checks = {
            key: all(t[key] for t in trials)
            for key in ("comparable", "accuracy", "improvement")
        }
        checks["non_regression"] = all(
            pair is not None and not any(pair["lost"].values())
            for t in trials
            for pair in t["cases"].values()
        )
        checks["reproducibility"] = all(replayed[mode]) and changes["stable_cases"] >= 9
        for key, unit, condition, limit in (
            ("elapsed_seconds", "seconds", "time", 30),
            ("cost_yen", "yen", "cost", 10),
        ):
            reference = (
                results["rules"]["totals"][key] if mode != "rules" else summary[key]
            )
            extra = (
                None
                if reference is None or summary[key] is None
                else (summary[key] - reference) / PLANNED
            )
            summary[f"extra_{unit}_per_case"] = extra
            checks[condition] = None if extra is None else extra <= limit
        checks["readability"] = (
            None if selection_mode(design[mode]) in ("overview", "both") else True
        )
        if mode != "rules":
            baseline = results["rules"]["checks"]
            checks["comparable"] &= all(
                baseline[k] for k in ("comparable", "accuracy", "reproducibility")
            )
        results[mode] = {
            "trials": trials,
            "totals": summary,
            **changes,
            "replayed": replayed[mode],
            "checks": checks,
            "eligible": mode != "rules" and all(checks.values()),
        }
    return results
