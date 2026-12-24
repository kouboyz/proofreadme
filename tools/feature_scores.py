"""Independent scoring and paired comparisons for feature-only experiments."""

from collections import Counter
from difflib import unified_diff

from proofreadme.analysis.evidence import digest
from proofreadme.analysis.scanner import scan
from proofreadme.analysis_report import AnalysisManifest, Gold, match_facts
from proofreadme.comparison import compare_methods
from proofreadme.experiment import SEEDS
from proofreadme.generation.staged import METHODS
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
    for i, ids in enumerate(plan.levels, 1):
        levels.append(level(ids, f"round_{i}"))
    if plan.fallback:
        levels.append(level(plan.selected, "fallback"))
    if levels[-1]["groups"] != covered:
        raise ValueError("stage credit mismatch")
    return levels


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


def summary(results, oss):
    scored = [r for r in results.values() if not r.get("failure")]
    metrics = (
        ("errors", "extraction", "coverage")
        if oss
        else ("errors", "extraction", "coverage", "primary", "overview")
    )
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
            if oss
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


def compare_oss(runs, logs, replayed):
    methods = {}
    for method in METHODS:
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
                    "summary": summary(results, True),
                    "results": results,
                    "cases": pairs,
                }
            )
        changed = {}
        for name in PINS:
            choices = [r[name].get("selected") for r in runs[method]]
            if None in choices or any(c != choices[0] for c in choices):
                changed[name] = choices
        stable = len(PINS) - len(changed)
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
            "reproducibility": all(replayed[method]) and stable == len(PINS),
        }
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


def compare(runs, results, logs, replayed, provider_check, oss):
    if oss:
        report = compare_oss(results, logs, replayed)
    else:
        design = {"rules": "rules", "diverse": "features", "staged": "features"}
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
        if oss and failed:
            item["checks"]["accuracy"] = item["checks"]["reproducibility"] = False
        if method == "staged":
            item["provider_check"] = provider_check
            if provider_check != "ok":
                item["checks"]["comparable"] = item["eligible"] = False
    return report
