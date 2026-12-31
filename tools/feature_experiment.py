"""Phase 6k–6n. Run the benchmark, controls or pinned read-only OSS pilot."""

import argparse
import platform
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from typing import Literal

from pydantic import Field, model_validator

from proofreadme import parent_poms
from proofreadme.analysis import extract
from proofreadme.analysis.evidence import digest
from proofreadme.analysis.scanner import scan
from proofreadme.analysis_report import AnalysisManifest
from proofreadme.benchmark import (
    benchmark_evidence_digest,
    evaluate_benchmark,
    summarize_benchmark,
)
from proofreadme.experiment import (
    SEEDS,
    Environment,
    ExtendedProvider,
    Hash,
    describe,
    sha,
)
from proofreadme.generation import generate_baseline, json_text, render, save
from proofreadme.generation.ai import Model
from proofreadme.generation.balance import BALANCE_METHODS
from proofreadme.generation.contract import FEATURE_LIMIT, Citation
from proofreadme.generation.render import sensitive_output
from proofreadme.generation.selection import prepare
from proofreadme.generation.staged import (
    HYBRID_METHODS,
    INPUT_BYTES,
    METHODS,
    SCHEMA,
    SUPPLEMENT_METHODS,
    SYSTEM,
    Plan,
    choose_features,
    contract,
)
from proofreadme.generation.supplement import LIBRARY_SYSTEM
from proofreadme.generation_report import check_accounting, check_files, unscored
from proofreadme.models import Identifier, Record
from proofreadme.ollama import Ollama
from proofreadme.paths import check_parent_cache, overlaps
from proofreadme.publication_report import publication
from proofreadme.report import InputError, load
from proofreadme.verification import CONFLICT, UNSAFE, Context, run_verification
from proofreadme.verification.binding import trace
from proofreadme.verification.checks import sections
from proofreadme.verification.claims import read_claims

from .balance_controls import control_result, control_sources
from .balance_effects import aggregate_effects, earlier_plan, measure_balance
from .balance_scores import balance_comparison
from .feature_scores import (
    compare,
    differences,
    oss_result,
    protection,
    stages,
    supplement,
    synthetic_groups,
    synthetic_result,
)
from .oss_sources import DATA, PINS, checked, unpack

DATASET = DATA.parent
# Replaying Phase 6 requires only its four original Spring Boot pins.
PHASE6_PARENTS = tuple(
    f"org.springframework.boot:{artifact}:{version}"
    for version in ("4.0.10", "4.2.0")
    for artifact in ("spring-boot-starter-parent", "spring-boot-dependencies")
)
METHODS_BY_VERSION = {
    "features-1": METHODS,
    "features-2": HYBRID_METHODS,
    "features-3": SUPPLEMENT_METHODS,
    "features-4": BALANCE_METHODS,
}
PROMPTS = {
    "features-1": digest([SYSTEM, SCHEMA, INPUT_BYTES]),
    "features-2": digest([contract(5), contract(4), contract(3), INPUT_BYTES]),
    "features-3": digest([contract(5), contract(4), LIBRARY_SYSTEM, INPUT_BYTES]),
    "features-4": digest([contract(5), contract(4), LIBRARY_SYSTEM, INPUT_BYTES]),
}


class Catalog(Record):
    snapshot: Hash
    evidence_digest: Hash
    candidates_digest: Hash
    candidates: list[Citation]


class Observation(Record):
    started_at: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}T\d\d:\d\d:\d\d(\.\d{6})?\+00:00$"
    )
    elapsed_ns: int = Field(ge=0, le=2**63 - 1)
    plan: Plan
    output_digest: Hash | None = None

    def measurement(self, key, count):
        calls = self.plan.calls
        errors = [c.error for c in calls if c.error]

        def total(field):
            values = [getattr(c, field) for c in calls]
            return None if None in values else sum(values)

        return {
            "case_id": key,
            "elapsed_ns": self.elapsed_ns,
            "cost_yen": None,
            "model_calls": len(calls),
            "failures": errors,
            "initial_failures": sum(
                bool(c.error) and (i == 0 or calls[i - 1].error is None)
                for i, c in enumerate(calls)
            ),
            "retries": self.plan.retries,
            "skipped": count <= FEATURE_LIMIT,
            "fallback": bool(self.plan.fallback),
            "fallbacks": int(bool(self.plan.fallback)),
            "final_failure": bool(self.plan.fallback or not self.output_digest),
            "final_failures": int(bool(self.plan.fallback or not self.output_digest)),
            "prompt_tokens": total("prompt_tokens"),
            "output_tokens": total("output_tokens"),
        }


class Trial(Record):
    cases: dict[Identifier, Observation]
    score_sha256: Hash


class Recording(Record):
    version: Literal["features-1", "features-2", "features-3", "features-4"]
    suite: Literal["synthetic", "oss", "known", "holdout"]
    provider: ExtendedProvider
    provider_check: Literal["ok", "changed", "unavailable"]
    environment: Environment
    seeds: list[int]
    prompt_digest: Hash
    catalog: dict[Identifier, Catalog]
    trials: dict[Identifier, list[Trial]]
    integrity: Hash

    @model_validator(mode="after")
    def check(self):
        if (
            self.integrity != digest(self.model_dump(exclude={"integrity"}))
            or self.prompt_digest != PROMPTS[self.version]
            or self.seeds != SEEDS
            or (self.suite in ("known", "holdout") and self.version != "features-4")
            or set(self.trials) != set(METHODS_BY_VERSION[self.version])
            or any(len(v) != len(SEEDS) for v in self.trials.values())
        ):
            raise ValueError("invalid experiment")
        return self


def sources(directory, archives, cache):
    """One shared, freshly traced store per pin. No target manifests drive evaluation."""
    stores = {}
    for key, pin in PINS.items():
        try:
            root = directory / key
            root.mkdir()
            unpack(checked(archives, key), pin.prefix, root)
            approved = parent_poms.pins()
            for gav in PHASE6_PARENTS:
                parent_poms.read_pom(cache, approved[gav])
            snapshot = scan(root, parent_cache=cache)
            store = extract(snapshot, key)
            if trace(snapshot, store):
                stores[key] = store
        except Exception:  # noqa: BLE001 - keep the pin in every denominator
            stores[key] = None
    return stores


def decision(source, cache, store, audit, files):
    """Run unchanged v0 on the actual preview, including an independent rescan."""
    target = {
        "repository": store.repository,
        "commit": PINS[store.repository].commit,
        "snapshot": store.snapshot,
        "modules": store.modules,
        "profile": "unspecified",
        "environment": "unverified",
    }
    context = Context(target=target, source=target, execution=None)
    with TemporaryDirectory() as temp:
        bundle = Path(temp).resolve()
        save(bundle, audit, files)
        verified = run_verification(
            source,
            context,
            from_dir=bundle,
            parent_cache=cache,
            bind_context=False,
            baseline=True,
        )
    return {
        **publication(verified),
        "issues": verified.report["issues"],
        "syntax": verified.report["syntax"],
    }


def check_preview(store, audit, files, baseline):
    check_accounting(store, audit)
    fixed, original_files = baseline
    if audit.sections.model_dump(exclude={"features"}) != fixed.sections.model_dump(
        exclude={"features"}
    ):
        raise ValueError("fixed citations changed")
    body = sections(files["README.md"])
    original = sections(original_files["README.md"])
    if (
        sensitive_output(store, audit, files)
        or files["README.md"].partition("\n## ")[0]
        != original_files["README.md"].partition("\n## ")[0]
        or not body
        or read_claims(body, store, audit, files)
        or any(body[k] != original[k] for k in original if k != "features")
        or {k: v for k, v in files.items() if k != "README.md"}
        != {k: v for k, v in original_files.items() if k != "README.md"}
    ):
        raise ValueError("preview mismatch")


def benchmark_sources():
    return {
        case.case_id: root / case.dataset / case.case_id / "source"
        for root in (DATASET, DATASET / "benchmark")
        for case in load(root / "analysis/manifest.json", AnalysisManifest).cases
    }


def mark_unscored(score, row, reason):
    """Keep post-generation failures in the same benchmark denominators."""
    row.update(unscored(reason))
    rows = score["cases"]
    score["overall"] = summarize_benchmark(rows)
    for group in ("kind", "cohort"):
        score[f"by_{group}"][row[group]] = summarize_benchmark(
            [r for r in rows if r[group] == row[group]]
        )


class Session:
    """A sequential measurement or a model-free rebuild of the same trials."""

    def __init__(
        self,
        output,
        cache,
        *,
        model=None,
        record=None,
        version="features-1",
        controls=None,
    ):
        self.version = record.version if record else version
        self.output, self.cache = output, cache
        self.controls = controls
        self.synthetic = (
            control_sources(DATASET, controls)
            if controls
            else (benchmark_sources() if cache is None else {})
        )
        self.model, self.record = model, record
        self.write_samples = model is not None
        self.catalog = {}
        self.trials = defaultdict(list)
        self.samples = {}
        self.verdicts = {}
        self.runs = defaultdict(list)
        self.results = defaultdict(list)
        self.logs = defaultdict(list)
        self.replayed = defaultdict(list)

    def generate_case(self, store, method, seed, previous, observations):
        key = store.repository
        if {u.reason for u in store.unresolved} & (UNSAFE | CONFLICT):
            raise ValueError("unsafe input")
        if self.cache is None and not trace(scan(self.synthetic[key]), store):
            raise ValueError("source mismatch")
        pool = prepare(store)
        catalog = Catalog(
            snapshot=store.snapshot,
            evidence_digest=benchmark_evidence_digest(store),
            candidates_digest=pool.candidates_digest,
            candidates=[
                Citation(fact_id=f.id, evidence_id=f.evidence_id)
                for f in pool.candidates
            ],
        )
        if catalog != self.catalog.setdefault(key, catalog) or (
            self.record and catalog != self.record.catalog.get(key)
        ):
            raise ValueError("changed candidates")
        baseline = generate_baseline(store)
        saved = previous.cases[key] if previous else None
        started = datetime.now(UTC).isoformat()
        start = perf_counter_ns()
        plan = Plan()
        try:
            audit, plan = choose_features(
                store,
                pool,
                method,
                seed,
                model=self.model,
                replay=saved.plan if saved else None,
                log=plan,
            )
            if audit.sections.features != [
                catalog.candidates[i - 1] for i in plan.selected
            ]:
                raise ValueError("selected citations changed")
            files = render(store, audit)
            check_preview(store, audit, files, baseline)
        finally:
            observations[key] = Observation(
                started_at=saved.started_at if saved else started,
                elapsed_ns=saved.elapsed_ns if saved else perf_counter_ns() - start,
                plan=plan,
            )
        observations[key].output_digest = digest(
            {"files": files, "audit": audit.model_dump()}
        )
        return audit, files

    def sample(self, method, key, seed, files):
        folder = Path(method) / key
        if (
            self.samples.get(str(folder / "README.md"), files["README.md"])
            != files["README.md"]
        ):
            folder = Path(method) / f"{key}-{seed}"
        path = str(folder / "README.md")
        if self.write_samples and path not in self.samples:
            for name, text in files.items():
                dest = self.output / folder / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                with dest.open("xb") as stream:
                    stream.write(text.encode())
        check_files(self.output / folder, files)
        self.samples[path] = files["README.md"]
        return path

    def run(self, directory, stores):
        for index, seed in enumerate(SEEDS):
            for method in METHODS_BY_VERSION[self.version]:
                self.trial(directory, stores, method, index, seed)

    def trial(self, directory, stores, method, index, seed):
        previous = self.record.trials[method][index] if self.record else None
        observations, generated, results = {}, {}, {}

        def produce(store):
            audit, files = self.generate_case(
                store, method, seed, previous, observations
            )
            generated[store.repository] = store, audit, files
            return audit, files

        score = None
        if self.controls:
            rows = {key: {} for key in self.synthetic}
        elif self.cache is None:
            score = evaluate_benchmark(DATASET, producer=produce)
            self.runs[method].append(score)
            rows = {r["case_id"]: r for r in score["cases"]}
        else:
            rows = {key: {} for key in PINS}
        for key, row in rows.items():
            if row.get("failure"):
                results[key] = {"failure": row["failure"]}
                continue
            reason = "input_error"
            try:
                if self.controls:
                    source = self.synthetic[key]
                    store = extract(scan(source), key)
                    if store.unresolved:
                        raise ValueError("unresolved control input")
                    reason = "preview_error"
                    audit, files = produce(store)
                    reason = "reference_error"
                    result, groups = control_result(
                        source, store, audit, holdout=self.controls == "holdout"
                    )
                elif self.cache is not None:
                    store = stores[key]
                    if store is None:
                        raise ValueError("missing input")
                    reason = "preview_error"
                    audit, files = produce(store)
                    if audit.sections.build or audit.sections.test:
                        raise ValueError("unsafe OSS preview")
                    fingerprint = observations[key].output_digest
                    if fingerprint not in self.verdicts:
                        self.verdicts[fingerprint] = decision(
                            directory / key, self.cache, store, audit, files
                        )
                    reason = "reference_error"
                    result, groups = oss_result(
                        directory / key,
                        key,
                        store,
                        audit,
                        files,
                        self.verdicts[fingerprint],
                    )
                else:
                    store, audit, files = generated[key]
                    reason = "reference_error"
                    result = synthetic_result(row)
                    groups = synthetic_groups(DATASET, row, store)
                plan = observations[key].plan
                boundary = earlier_plan(plan)
                result["stages"] = stages(
                    self.catalog[key],
                    boundary,
                    groups,
                    result["extraction"][0],
                    result["covered"]
                    if boundary is plan
                    else sorted(
                        {
                            groups[fid]
                            for i in boundary.selected
                            if (fid := self.catalog[key].candidates[i - 1].fact_id)
                            in groups
                        }
                    ),
                )
                if self.version != "features-1":
                    result["protection"] = protection(self.catalog[key], plan, groups)
                if self.version in ("features-3", "features-4"):
                    result["supplement"] = supplement(
                        self.catalog[key], boundary, groups
                    )
                    if self.cache is None and not self.controls:
                        result["primary_covered"] = row["primary_covered"]
                        result["primary_missing"] = row["primary_missing"]
                if self.version == "features-4":
                    measure_balance(
                        result, store, self.catalog[key], plan, method, groups
                    )
                result["selected"] = plan.selected
                reason = "output_error"
                result["readme"] = self.sample(method, key, seed, files)
                results[key] = result
            except Exception:  # noqa: BLE001 - keep the case without copying data or exception messages
                results[key] = {"failure": reason}
                if score is not None:
                    mark_unscored(score, row, reason)
        self.results[method].append(results)
        differences(self.results["rules"][index], results, self.samples)
        trial = Trial(
            cases=observations,
            score_sha256=sha(json_text({"score": score, "results": results})),
        )
        self.trials[method].append(trial)
        self.logs[method].append(
            [
                o.measurement(k, len(self.catalog[k].candidates))
                for k, o in observations.items()
            ]
        )
        self.replayed[method].append(
            trial == previous and not any(r.get("failure") for r in results.values())
        )


def experiment(
    output: Path,
    *,
    model: Model | None = None,
    recording: Path | None = None,
    archives: Path | None = None,
    parent_cache: Path | None = None,
    hybrid: bool = False,
    post_select: bool = False,
    balanced: bool = False,
    controls: str | None = None,
):
    if (model is None) == (recording is None) or (archives is None) != (
        parent_cache is None
    ):
        raise ValueError("invalid input")
    if controls is not None and (
        controls not in {"known", "holdout"}
        or archives is not None
        or (model is not None and not balanced)
    ):
        raise ValueError("invalid controls")
    if sum((hybrid, post_select, balanced)) > 1:
        raise ValueError("conflicting designs")
    version = "features-1"
    if balanced:
        version = "features-4"
    elif post_select:
        version = "features-3"
    elif hybrid:
        version = "features-2"
    suite = controls or ("oss" if archives else "synthetic")
    check_parent_cache(parent_cache, archives, output, DATASET)
    if (
        output.exists()
        or any(p.is_symlink() for p in (output, *output.absolute().parents))
        or overlaps(output, DATASET)
        or (archives and (overlaps(output, archives) or overlaps(archives, output)))
    ):
        raise ValueError("unsafe destination")
    if recording:
        if (
            not recording.is_file()
            or recording.is_symlink()
            or recording.stat().st_size > 16 << 20
        ):
            raise ValueError("unsafe recording")
        record = load(recording, Recording)
        if record.suite != suite or (
            (balanced or post_select or hybrid) and record.version != version
        ):
            raise ValueError("wrong suite")
    else:
        provider = describe(model, True)
        environment = Environment(
            system=platform.system(),
            release=platform.release(),
            machine=platform.machine(),
            python=platform.python_version(),
        )
        record = None
    output.mkdir(parents=True)
    with TemporaryDirectory() as temp:
        source = Path(temp).resolve()
        stores = sources(source, archives, parent_cache) if archives else {}
        if model is not None:
            live = Session(
                output, parent_cache, model=model, version=version, controls=controls
            )
            live.run(source, stores)
            try:
                status = "ok" if provider == describe(model, True) else "changed"
            except Exception:  # noqa: BLE001
                status = "unavailable"
            data = {
                "version": version,
                "suite": suite,
                "seeds": SEEDS,
                "provider": provider.model_dump(),
                "environment": environment.model_dump(),
                "prompt_digest": PROMPTS[version],
                "provider_check": status,
                "catalog": {k: v.model_dump() for k, v in live.catalog.items()},
                "trials": {
                    k: [v.model_dump() for v in t] for k, t in live.trials.items()
                },
            }
            record = Recording(**data, integrity=digest(data))
        dest = output / "recording.json"
        if model is not None:
            dest.write_text(json_text(record.model_dump()), encoding="utf-8")
            record = load(dest, Recording)
        replay = Session(output, parent_cache, record=record, controls=controls)
        if model is None:
            replay.write_samples = True
        else:
            replay.verdicts = live.verdicts
        replay.run(source, stores)
        if model is None:
            if replay.catalog != record.catalog or replay.trials != record.trials:
                raise ValueError("recording mismatch")
            dest.write_text(json_text(record.model_dump()), encoding="utf-8")
            measured = replay
        else:
            measured = live
        report = compare(
            measured.runs,
            measured.results,
            measured.logs,
            replay.replayed,
            record.provider_check,
            bool(archives),
            controls=controls,
        )
        if record.version == "features-4":
            aggregate_effects(report)
            balance_comparison(report, suite)
        (output / "comparison.json").write_text(json_text(report), encoding="utf-8")
        return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    provider = parser.add_mutually_exclusive_group(required=True)
    provider.add_argument("--model")
    provider.add_argument("--recording", type=Path)
    design = parser.add_mutually_exclusive_group()
    design.add_argument(
        "--post-select",
        action="store_true",
        help="Phase 6mの6方式を測定（再生時は記録の版を使用）",
    )
    design.add_argument(
        "--hybrid",
        action="store_true",
        help="Phase 6lの5方式を測定（再生時は記録の版を使用）",
    )
    design.add_argument("--balanced", action="store_true", help="Phase 6nの7方式を測定")
    parser.add_argument(
        "--controls",
        choices=("known", "holdout"),
        help="Phase 6nの既知4件または未使用16件を別集計",
    )
    parser.add_argument("--archives", type=Path)
    parser.add_argument("--parent-cache", type=Path)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = experiment(
            args.output_dir,
            model=Ollama(args.model) if args.model else None,
            recording=args.recording,
            hybrid=args.hybrid,
            post_select=args.post_select,
            balanced=args.balanced,
            controls=args.controls,
            archives=args.archives,
            parent_cache=args.parent_cache,
        )
    except (InputError, OSError, ValueError):
        parser.error("入力・保存先・モデル・再生記録の照合に失敗しました")
    print(json_text({k: v["totals"] for k, v in result.items()}), end="")
    return int(
        any(
            not all(v["replayed"])
            or v["totals"]["final_failures"]
            or not v["checks"]["comparable"]
            for v in result.values()
        )
    )


if __name__ == "__main__":
    raise SystemExit(main())
