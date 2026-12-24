"""Independent scoring and paired comparisons for feature-only experiments."""

from collections import Counter
from difflib import unified_diff

from proofreadme.analysis.evidence import digest
from proofreadme.analysis.scanner import scan
from proofreadme.analysis_report import AnalysisManifest, Gold, match_facts
from proofreadme.comparison import compare_methods
from proofreadme.experiment import SEEDS
from proofreadme.generation_report import GenerationManifest
from proofreadme.report import load

from .oss_pilot import evaluate_preview
from .oss_sources import DATA, PINS


def synthetic_groups(dataset, row, store):
    """Credit only independently matched facts permitted in the features section."""
    root = dataset if row["cohort"] == "original" else dataset / "benchmark"
    key = row["case_id"]
    manifest = load(root / "analysis/manifest.json", AnalysisManifest)
    case = next(case for case in manifest.cases if case.case_id == key)
    gold = load(root / f"analysis/{key}.json", Gold)
    allowed = load(root / "generation/manifest.json", GenerationManifest).cases[key]
    snapshot = scan(root / case.dataset / key / "source")
    answers, _ = match_facts(gold, store, snapshot)
    return {
        fid: answer.feature
        for fid, answer in answers.items()
        if answer.feature in gold.required_features and answer.id in allowed.features
    }


def stages(catalog, plan, groups, extracted, covered):
    """Count each group once per complete level, against all extracted groups."""

    def level(ids, label):
        retained = sorted(
            {
                groups[fid]
                for i in ids
                if (fid := catalog.candidates[i - 1].fact_id) in groups
            }
        )
        return {
            "stage": label,
            "count": len(ids),
            "groups": retained,
            "retained": [len(retained), extracted],
        }

    levels = [level(range(1, len(catalog.candidates) + 1), "input")]
    changed = any(c.added is not None for c in getattr(plan, "changes", ()))
    for i, ids in enumerate(plan.levels, 1):
        label = "supplement" if changed and i == len(plan.levels) else f"round_{i}"
        levels.append(level(ids, label))
    if plan.fallback:
        levels.append(level(plan.selected, "fallback"))
    if levels[-1]["groups"] != covered:
        raise ValueError("stage credit mismatch")
    return levels


def protection(catalog, plan, groups):
    """Bind protected IDs to independent matches only after selection."""
    slots = []
    for slot in plan.protected:
        if not 1 <= slot.id <= len(catalog.candidates):
            raise ValueError("invalid protected ID")
        if not plan.fallback and slot.id not in plan.selected:
            # A blocked request is an attempted supplement, not a protected slot.
            if any(
                c.target == slot.id and c.reason == "baseline" and c.basis == "blocked"
                for c in getattr(plan, "changes", ())
            ):
                continue
            raise ValueError("invalid protected ID")
        fact = catalog.candidates[slot.id - 1]
        slots.append(
            {"id": slot.id, "reason": slot.reason, "group": groups.get(fact.fact_id)}
        )
    return {"slots": slots, "fallback": plan.fallback}


def supplement(catalog, plan, groups):
    """Independently check the exchange log and score the net group changes."""
    if not plan.changes:
        return {"changes": [], "gained": [], "lost": []}

    def group(index):
        if not 1 <= index <= len(catalog.candidates):
            raise ValueError("invalid supplement ID")
        return groups.get(catalog.candidates[index - 1].fact_id)

    changed = any(c.added is not None for c in plan.changes)
    if plan.fallback or len(plan.levels) < (2 if changed else 1):
        raise ValueError("missing pre-supplement selection")
    active = set(plan.levels[-2 if changed else -1])
    before = {group(i) for i in active} - {None}
    changes = []
    for c in plan.changes:
        if c.target in active:
            raise ValueError("supplement already selected")
        if c.basis == "blocked":
            if c.added is not None or c.removed is not None:
                raise ValueError("blocked exchange")
        else:
            if c.added != c.target or c.removed not in active:
                raise ValueError("invalid exchange")
            active.remove(c.removed)
            active.add(c.added)
        changes.append(
            {
                "target": c.target,
                "added": c.added,
                "removed": c.removed,
                "reason": c.reason,
                "basis": c.basis,
                "target_group": group(c.target),
                "removed_group": group(c.removed) if c.removed is not None else None,
            }
        )
    if sorted(active) != plan.selected or plan.levels[-1] != plan.selected:
        raise ValueError("inconsistent supplement outcome")
    after = {group(i) for i in active} - {None}
    return {
        "changes": changes,
        "gained": sorted(after - before),
        "lost": sorted(before - after),
    }


def synthetic_result(row):
    def pair(metric):
        return [row[metric]["numerator"], row[metric]["denominator"]]

    traced, cited = pair("traceability")
    return {
        "extraction": [pair("inclusion")[1], pair("coverage")[1]],
        "coverage": pair("coverage"),
        "covered": row["covered"],
        "primary": pair("primary_recall"),
        "overview": pair("overview_recall"),
        "errors": pair("errors"),
        "untraced": cited - traced,
        "unchecked": 0,
        "missing_analysis": row["missing_analysis"],
        "missing_generation": row["missing_generation"],
        "findings": row["findings"],
        "unresolved": row["unresolved"],
    }


def oss_result(source, key, store, audit, files, verdict):
    groups = {}
    result = evaluate_preview(source, key, store, audit, files, confirmed_groups=groups)
    claims = result["claims"]
    cited = {item.fact_id for _, items in audit.sections for item in items}
    # The fresh source trace covers the full store. Check citation binding
    # separately from the independent reference's supported/unchecked verdict.
    sources = {f.id: f.evidence_id for f in store.facts}
    untraced = {
        i.fact_id
        for _, items in audit.sections
        for i in items
        if sources.get(i.fact_id) != i.evidence_id
    }
    untraced |= cited - {c["fact_id"] for c in claims if c["check"] != "missing_path"}

    def names(status):
        return sorted(
            name for name, reason in result["features"].items() if reason == status
        )

    return {
        **{
            k: result[k]
            for k in ("extraction", "coverage", "errors", "unchecked", "features")
        },
        "covered": names("covered"),
        "untraced": len(untraced),
        "claims": claims,
        "unresolved": len(store.unresolved),
        "publication": verdict,
        "expectation_digest": digest((DATA / "features.json").read_text()),
    }, groups


def summary(results, oss, controls=None):
    scored = [r for r in results.values() if not r.get("failure")]
    metrics = (
        ("errors", "extraction", "coverage")
        if oss
        else ("errors", "extraction", "coverage", "primary", "overview")
    )
    if controls:
        metrics = ("errors", "extraction", "coverage")
        if controls == "holdout":
            metrics += ("primary",)
    return {
        "planned": len(results),
        "scored": len(scored),
        "unscored": len(results) - len(scored),
        **{k: [sum(r[k][i] for r in scored) for i in range(2)] for k in metrics},
        **{
            k: sum(r[k] for r in scored)
            for k in ("untraced", "unchecked", "unresolved")
        },
        **(
            {"decisions": dict(Counter(r["publication"]["decision"] for r in scored))}
            if oss and not controls
            else {}
        ),
    }


def differences(base, results, samples):
    for name, row in results.items():
        before = base[name]
        if before.get("failure") or row.get("failure"):
            continue
        left, right = before["readme"], row["readme"]
        row["diff"] = list(
            unified_diff(
                samples[left].splitlines(),
                samples[right].splitlines(),
                fromfile=left,
                tofile=right,
                lineterm="",
            )
        )


def compare_oss(runs, logs, replayed, controls=None):
    """Shared case pairing for fixed OSS and separate control diagnostics."""
    keys = runs["rules"][0].keys() if controls else PINS
    methods = {}
    for method in runs:
        trials = []
        for seed, results, base in zip(SEEDS, runs[method], runs["rules"], strict=True):
            pairs = {}
            for name, row in results.items():
                before = base[name]
                if (
                    row.get("failure")
                    or before.get("failure")
                    or any(
                        not (
                            row[field]
                            == before[field]
                            == runs["rules"][0][name].get(field)
                        )
                        for field in ("expectation_digest", "extraction")
                    )
                ):
                    pairs[name] = None
                    continue
                old, new = set(before["covered"]), set(row["covered"])
                pairs[name] = {"lost": sorted(old - new), "gained": sorted(new - old)}
            trials.append(
                {
                    "seed": seed,
                    "summary": summary(results, True, controls),
                    "results": results,
                    "cases": pairs,
                }
            )
        changed = {}
        for name in keys:
            choices = [r[name].get("selected") for r in runs[method]]
            if None in choices or any(c != choices[0] for c in choices):
                changed[name] = choices
        stable = len(keys) - len(changed)
        totals = {
            k: sum(t["summary"][k] for t in trials)
            for k in ("planned", "scored", "unscored")
        }
        elapsed = [m["elapsed_ns"] for batch in logs[method] for m in batch]
        totals["elapsed_seconds"] = (
            sum(elapsed) / 1e9 if len(elapsed) == totals["planned"] else None
        )
        totals["cost_yen"] = None
        checks = {
            "comparable": all(all(t["cases"].values()) for t in trials),
            "non_regression": all(
                p and not p["lost"] for t in trials for p in t["cases"].values()
            ),
            "coverage_goal": all(
                not t["summary"]["unscored"] and t["summary"]["coverage"][0] >= 8
                for t in trials
            ),
            "accuracy": all(
                not any((s["unscored"], s["errors"][0], s["unchecked"], s["untraced"]))
                for s in (t["summary"] for t in trials)
            ),
            "reproducibility": all(replayed[method]) and stable == len(keys),
        }
        if controls:
            del checks["coverage_goal"]
        methods[method] = {
            "trials": trials,
            "stable_cases": stable,
            "changed": changed,
            "totals": totals,
            "replayed": replayed[method],
            "checks": checks,
            "eligible": False,
        }
    return methods


def paired_changes(reference, trial, provider_ok):
    """Compare only cases that matched the frozen inputs in both trials."""
    pairs = {}
    for key, row in trial["results"].items():
        if (
            not provider_ok
            or trial["cases"].get(key) is None
            or reference["cases"].get(key) is None
            or row["protection"]["fallback"]
            or reference["results"][key]["protection"]["fallback"]
        ):
            pairs[key] = None
            continue
        before = reference["results"][key]
        old, new = set(before["covered"]), set(row["covered"])
        left, right = set(before["selected"]), set(row["selected"])
        pairs[key] = {
            "lost": sorted(old - new),
            "gained": sorted(new - old),
            "lost_ids": sorted(left - right),
            "gained_ids": sorted(right - left),
        }
        if "primary_covered" in row:
            old, new = set(before["primary_covered"]), set(row["primary_covered"])
            pairs[key].update(
                lost_primary=sorted(old - new), gained_primary=sorted(new - old)
            )
    return pairs


def protection_summary(rows, vs_staged):
    """Count scored applications, excluding abandoned plans and duplicate credit."""
    applied = slots = credited = unmatched = fallbacks = gained = 0
    for key, row in rows.items():
        if row.get("failure") or not (items := row["protection"]["slots"]):
            continue
        if row["protection"]["fallback"]:
            fallbacks += 1
            continue
        applied += 1
        slots += len(items)
        groups = {s["group"] for s in items if s["group"] is not None}
        credited += len(groups)
        unmatched += sum(s["group"] is None for s in items)
        pair = vs_staged[key]
        if pair is None:
            gained = None
        elif gained is not None:
            gained += len(groups.intersection(pair["gained"]))
    return {
        "applied_cases": applied,
        "slots": slots,
        "credited_groups": credited,
        "gained_over_staged": gained,
        "uncredited_slots": unmatched,
        "fallback_cases": fallbacks,
    }


def supplement_summary(rows, oss):
    """Summarize actual exchanges separately from independent C/D1 comparisons."""
    scored = [
        r
        for r in rows.values()
        if not r.get("failure") and not r["protection"]["fallback"]
    ]
    effects = [r["supplement"] for r in scored]
    counts = [sum(c["added"] is not None for c in e["changes"]) for e in effects]
    result = {
        "changed_cases": sum(n > 0 for n in counts),
        "exchanges": sum(counts),
        "blocked": sum(len(e["changes"]) for e in effects) - sum(counts),
        "gained_groups": sum(len(e["gained"]) for e in effects),
        "lost_groups": sum(len(e["lost"]) for e in effects),
    }
    if not oss:
        for key, field in (("gained", "primary_covered"), ("lost", "primary_missing")):
            result[f"{key}_primary"] = sum(
                len(set(r["supplement"][key]).intersection(r[field])) for r in scored
            )
    return result


def d1_recoveries(trial, staged, d1):
    """Did we keep D1's protected groups that C missed on this same seed?"""
    recoveries = {}
    for key, pair in trial["vs_protect_one"].items():
        if pair is None or trial["vs_staged"][key] is None:
            recoveries[key] = None
            continue
        protected = d1["results"][key]["protection"]["slots"]
        groups = {p["group"] for p in protected if p["group"] is not None}
        recovered = groups.difference(staged["results"][key]["covered"])
        recoveries[key] = {
            "groups": sorted(recovered),
            "lost": sorted(recovered.intersection(pair["lost"])),
        }
    return recoveries


def retained_everywhere(trials, reference, field="lost"):
    pairs = [pair for t in trials for pair in t[reference].values()]
    if None in pairs:
        return None
    return all(not pair[field] for pair in pairs)


def hybrid_comparison(item, report, oss):
    """Keep hybrid diagnostics separate from the original adoption checks."""
    trials = item["trials"]
    post_selection = "supplement" in report

    def available(method, index):
        if method.get("provider_check", "ok") != "ok":
            return False
        if not post_selection:
            return True
        return method["replayed"][index] and method["trials"][index].get(
            "comparable", True
        )

    controls = (
        ("rules", "staged", "protect_one") if post_selection else ("rules", "staged")
    )
    for index, trial in enumerate(trials):
        current = available(item, index)
        for name in controls:
            control = report[name]
            trial[f"vs_{name}"] = paired_changes(
                control["trials"][index], trial, current and available(control, index)
            )
        trial["protection"] = protection_summary(trial["results"], trial["vs_staged"])
        if post_selection:
            trial["supplement"] = supplement_summary(trial["results"], oss)
            if not oss:
                trial["d1_recoveries"] = d1_recoveries(
                    trial,
                    report["staged"]["trials"][index],
                    report["protect_one"]["trials"][index],
                )

    summaries = [t["summary"] for t in trials]

    def reaches(metric, minimum, denominator):
        return all(
            not s["unscored"]
            and s[metric][1] == denominator
            and s[metric][0] >= minimum
            for s in summaries
        )

    retained = retained_everywhere(trials, "vs_rules")
    goals = {
        "no_losses": retained if post_selection else bool(retained),
        "accuracy": all(
            not any((s["unscored"], s["errors"][0], s["unchecked"], s["untraced"]))
            for s in summaries
        ),
        "replay": all(item["replayed"]),
    }
    if oss:
        goals["coverage"] = reaches("coverage", 10, 13)
        goals["stable"] = item["stable_without_failure"] == len(PINS)
        if post_selection:
            goals["batch"] = (
                None
                if any(t["vs_rules"]["batch"] is None for t in trials)
                else all(t["results"]["batch"]["coverage"] == [2, 2] for t in trials)
            )
        totals = item["totals"]
        elapsed = totals["elapsed_seconds"]
        baseline = report["rules"]["totals"]["elapsed_seconds"]
        totals["extra_seconds_per_case"] = (
            None
            if baseline is None or elapsed is None
            else (elapsed - baseline) / totals["planned"]
        )
        totals["extra_yen_per_case"] = None
    else:
        goals["coverage"] = reaches("coverage", 25 if post_selection else 23, 30)
        goals["primary"] = reaches("primary", 18, 20)
        if post_selection:
            goals["stable"] = item["stable_without_failure"] >= 9
            goals["retain_d1"] = retained_everywhere(trials, "vs_protect_one")
            goals["retain_recovered"] = retained_everywhere(trials, "d1_recoveries")
            goals["retain_staged_primary"] = retained_everywhere(
                trials, "vs_staged", "lost_primary"
            )
    # Preserve observed scores and the replay verdict even if conditions drift.
    if not item["checks"]["comparable"]:
        goals = {k: value if k == "replay" else None for k, value in goals.items()}
    item["goals"] = goals


def compare(runs, results, logs, replayed, provider_check, oss, *, controls=None):
    if oss or controls:
        report = compare_oss(results, logs, replayed, controls)
    else:
        design = {"rules": "rules"}
        design.update({k: "features" for k in results if k != "rules"})
        report = compare_methods(runs, logs, replayed, design)
        for method, item in report.items():
            for seed, trial, rows in zip(
                SEEDS, item["trials"], results[method], strict=True
            ):
                trial.update(seed=seed, summary=summary(rows, False), results=rows)
    for method, item in report.items():
        totals = item["totals"]
        entries = [entry for batch in logs[method] for entry in batch]
        for key in (
            "model_calls",
            "retries",
            "initial_failures",
            "final_failures",
            "fallbacks",
        ):
            totals[key] = sum(entry[key] for entry in entries)
        for key in ("prompt_tokens", "output_tokens"):
            values = [entry[key] for entry in entries]
            totals[key] = None if None in values else sum(values)
        failed = {e["case_id"] for e in entries if e["final_failure"]}
        item["stable_without_failure"] = item["stable_cases"] - len(
            failed - item["changed"].keys()
        )
        if not all(replayed[method]):
            item["checks"]["comparable"] = item["eligible"] = False
        if (oss or controls) and failed:
            item["checks"]["accuracy"] = item["checks"]["reproducibility"] = False
        if method not in ("rules", "diverse"):
            item["provider_check"] = provider_check
            if provider_check != "ok":
                item["checks"]["comparable"] = item["eligible"] = False
    if "protect_one" in results and "job_balance" not in results:
        for item in report.values():
            hybrid_comparison(item, report, oss)
    return report
