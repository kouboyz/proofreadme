"""Phase 6n diagnostics kept separate from benchmark and publication decisions."""

from proofreadme.experiment import SEEDS

from .feature_scores import (
    d1_recoveries,
    paired_changes,
    protection_summary,
    retained_everywhere,
)

REFERENCES = ("rules", "staged", "protect_one", "library_roles")


def _available(item, index, seed):
    trial = item["trials"][index]
    return (
        item.get("provider_check", "ok") == "ok"
        and item["replayed"][index]
        and trial.get("comparable", True)
        and trial["seed"] == seed
    )


def _pairs(report, item, suite):
    for index, (seed, trial) in enumerate(zip(SEEDS, item["trials"], strict=True)):
        current = _available(item, index, seed)
        for name in REFERENCES:
            ref = report[name]
            trial[f"vs_{name}"] = paired_changes(
                ref["trials"][index], trial, current and _available(ref, index, seed)
            )
        trial["protection"] = protection_summary(trial["results"], trial["vs_staged"])
        if suite == "synthetic":
            trial["d1_recoveries"] = d1_recoveries(
                trial,
                report["staged"]["trials"][index],
                report["protect_one"]["trials"][index],
            )

        pairs = trial["vs_library_roles"]
        trial["improved_over_e3"] = (
            None
            if None in pairs.values()
            else sorted(
                key
                for key, pair in pairs.items()
                if len(pair["gained"]) > len(pair["lost"])
            )
        )


def _goals(item, suite):
    trials = item["trials"]
    stable = item["stable_without_failure"]

    def reaches(metric, minimum, denominator):
        return all(
            not s["unscored"]
            and s[metric][1] == denominator
            and s[metric][0] >= minimum
            for s in (trial["summary"] for trial in trials)
        )

    goals = {
        "accuracy": item["checks"]["accuracy"],
        "retain_e3": retained_everywhere(trials, "vs_library_roles"),
    }
    if suite != "holdout":
        goals["no_losses"] = retained_everywhere(trials, "vs_rules")
    if suite in {"synthetic", "holdout"}:
        goals["retain_e3_primary"] = retained_everywhere(
            trials, "vs_library_roles", "lost_primary"
        )
    if suite in {"synthetic", "known"}:
        goals["retain_d1"] = retained_everywhere(trials, "vs_protect_one")

    if suite == "synthetic":
        goals.update(
            coverage=reaches("coverage", 27, 30),
            primary=reaches("primary", 19, 20),
            stable=stable == 10,
            retain_recovered=retained_everywhere(trials, "d1_recoveries"),
            retain_staged_primary=retained_everywhere(
                trials, "vs_staged", "lost_primary"
            ),
        )
    elif suite == "oss":
        goals.update(
            coverage=reaches("coverage", 10, 13),
            stable=stable == 5,
            batch=(
                None
                if any(t["vs_rules"]["batch"] is None for t in trials)
                else all(t["results"]["batch"]["coverage"] == [2, 2] for t in trials)
            ),
        )
    elif suite == "known":
        # Confirm these specific groups even if a fourth gain offsets a loss.
        goals.update(
            coverage=reaches("coverage", 18, 19),
            targets=(
                None
                if any(
                    t["vs_rules"][k] is None
                    for t in trials
                    for k in ("tickets", "buoys")
                )
                else all(
                    "calibration" in t["results"]["buoys"]["covered"]
                    and {"notification", "severity"}
                    <= set(t["results"]["tickets"]["covered"])
                    for t in trials
                )
            ),
        )
        item["stretch"] = reaches("coverage", 19, 19)
    elif suite == "holdout":
        goals.update(
            stable=stable >= 15,
            improvement=(
                None
                if any(
                    not t.get("opportunities") or t["improved_over_e3"] is None
                    for t in trials
                )
                else all(len(t["improved_over_e3"]) >= 2 for t in trials)
            ),
        )
    else:
        raise ValueError("unrecognized comparison suite")
    return goals


def balance_comparison(report: dict, suite: str) -> None:
    """Attach paired changes and experimental goals without modifying adoption gates."""
    for name, item in report.items():
        _pairs(report, item, suite)
        goals = _goals(item, suite)
        totals = item["totals"]
        elapsed = totals["elapsed_seconds"]
        baseline = report["rules"]["totals"]["elapsed_seconds"]
        totals["extra_seconds_per_case"] = (
            None
            if elapsed is None or baseline is None
            else (elapsed - baseline) / totals["planned"]
        )
        totals["extra_yen_per_case"] = None
        comparable = item["checks"]["comparable"]
        calls = totals["model_calls"]
        ref = report["library_roles"]["totals"]["model_calls"]
        extra = (
            None
            if not comparable
            or goals["retain_e3"] is None
            or calls is None
            or ref is None
            else calls - ref
        )
        totals["extra_calls_vs_e3"] = extra
        if name not in REFERENCES:
            goals["no_extra_calls"] = None if extra is None else extra <= 0

        if not comparable:
            goals = dict.fromkeys(goals)
            if suite == "known":
                item["stretch"] = None
        goals["replay"] = all(item["replayed"])
        item["goals"] = goals
