"""Separate declaration-level diagnostics, outside the benchmark and adoption gates."""

import json
from pathlib import Path

from proofreadme.analysis import extract
from proofreadme.analysis.evidence import digest
from proofreadme.analysis.scanner import scan
from proofreadme.analysis_report import Gold, match_facts
from proofreadme.experiment import SEEDS, ExtendedProvider, describe
from proofreadme.generation import generate_baseline, render
from proofreadme.generation.selection import prepare
from proofreadme.generation.staged import SUPPLEMENT_METHODS, Plan, choose_features
from proofreadme.models import unique_keys
from proofreadme.report import load
from proofreadme.verification.binding import trace

from .feature_experiment import DATASET, check_preview

ROOT = DATASET / "phase6m"
CASES = ("buoys", "survey", "spectrum", "tickets")


def _case(key, method, seed, model, replay):
    snapshot = scan(ROOT / key / "source")
    store = extract(snapshot, key)
    if store.unresolved or not trace(snapshot, store):
        raise ValueError("invalid input")
    pool = prepare(store)
    audit, plan = choose_features(store, pool, method, seed, model=model, replay=replay)
    files = render(store, audit)
    check_preview(store, audit, files, generate_baseline(store))

    # Freeze every candidate, including declarations that earn no group credit.
    gold = load(ROOT / f"{key}.json", Gold)
    answers, _ = match_facts(gold, store, snapshot)
    if set(answers) != {f.id for f in pool.candidates} or len(answers) != len(
        gold.facts
    ):
        raise ValueError("control declarations changed")
    cited = [c.fact_id for c in audit.sections.features]
    if cited != [pool.candidates[i - 1].id for i in plan.selected]:
        raise ValueError("citation mismatch")
    covered = {answers[f].feature for f in cited} & set(gold.required_features)
    return {
        "snapshot": store.snapshot,
        "candidates_digest": pool.candidates_digest,
        "expectation_digest": digest(gold.model_dump()),
        "output_digest": digest([audit.model_dump(), files]),
        "plan": plan.model_dump(),
        "covered": sorted(covered),
        "missing": sorted(set(gold.required_features) - covered),
        "coverage": [len(covered), len(gold.required_features)],
    }


def _read(recording):
    try:
        if (
            not recording.is_file()
            or recording.is_symlink()
            or recording.stat().st_size > 1 << 20
        ):
            raise ValueError
        saved = json.loads(recording.read_bytes(), object_pairs_hook=unique_keys)
        checksum = saved.pop("integrity")
        if checksum != digest(saved) or any(t["unscored"] for t in saved["trials"]):
            raise ValueError
        provider = ExtendedProvider.model_validate(saved["provider"])
        status = saved["provider_check"]
        if status not in ("ok", "changed", "unavailable"):
            raise ValueError
        return provider, status, saved["trials"], checksum
    except (AttributeError, KeyError, OSError, RecursionError, TypeError, ValueError):
        raise ValueError("invalid control recording") from None


def controls(*, model=None, recording: Path | None = None) -> dict:
    """Run all four inputs or validate and rebuild a saved run, without file writes."""
    if (model is None) == (recording is None):
        raise ValueError("expected one provider")
    if recording is not None:
        provider, status, saved, checksum = _read(recording)
    else:
        provider = describe(model, True)
    trials = []
    inputs = {}
    for seed in SEEDS:
        for method in SUPPLEMENT_METHODS:
            rows = {}
            for key in CASES:
                try:
                    replay = None
                    if recording is not None:
                        previous = saved[len(trials)]["cases"][key]
                        replay = Plan.model_validate(previous["plan"])
                    row = _case(key, method, seed, model, replay)
                    identity = (
                        row["snapshot"],
                        row["candidates_digest"],
                        row["expectation_digest"],
                    )
                    if inputs.setdefault(key, identity) != identity:
                        raise ValueError("control inputs changed")
                    rows[key] = row
                except Exception:  # noqa: BLE001 - never echo raw source or model errors
                    if recording is not None:
                        raise ValueError("control replay failed") from None
                    rows[key] = {"failure": "unscored"}
            scored = [row for row in rows.values() if "coverage" in row]
            trials.append(
                {
                    "method": method,
                    "seed": seed,
                    "cases": rows,
                    "unscored": len(rows) - len(scored),
                    "coverage": [
                        sum(row["coverage"][i] for row in scored) for i in range(2)
                    ],
                }
            )
    if model is not None:
        try:
            status = "ok" if describe(model, True) == provider else "changed"
        except Exception:  # noqa: BLE001
            status = "unavailable"
    data = {
        "provider": provider.model_dump(),
        "provider_check": status,
        "trials": trials,
    }
    data["integrity"] = digest(data)
    if recording is not None and data["integrity"] != checksum:
        raise ValueError("control recording mismatch")
    return data
