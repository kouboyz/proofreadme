"""Sequential trials, portable selection records and model-free replay."""

import hashlib
import math
import platform
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter_ns
from typing import Annotated, Literal, Self

from pydantic import Field, FiniteFloat, model_validator

from .analysis.evidence import EvidenceStore, digest, safe
from .benchmark import evaluate_benchmark
from .comparison import TRIALS, compare
from .generation import json_text, render
from .generation.ai import SYSTEM, Model, choose, reconstruct
from .generation.selection import fixed, prepare
from .generation_report import check_accounting, check_files
from .models import Identifier, Record
from .report import InputError, load
from .selection_design import ADAPTIVE, FIXED_ORDER, methods, selection_mode

SEEDS = [11, 23, 47]
Hash = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Failure = Literal[
    "invalid_format", "unknown_id", "over_budget", "duplicate_id", "model_error"
]


class Provider(Record):
    """Only persist reproducibility metadata, never credentials or arbitrary text."""

    model: str = Field(pattern=r"^[a-zA-Z0-9_.:-]+$")
    digest: Hash | None = None
    version: str | None = Field(default=None, pattern=r"^[0-9.]{1,32}$")
    options: dict[Identifier, int | FiniteFloat] = Field(default_factory=dict)
    think: bool | None = None
    stream: bool | None = None

    @model_validator(mode="after")
    def check(self) -> Self:
        if not safe(self.model) or not all(safe(k) for k in self.options):
            raise ValueError("unsafe model information")
        return self


class ExtendedProvider(Provider):
    adapter: Identifier

    @model_validator(mode="after")
    def check_adapter(self) -> Self:
        if not safe(self.adapter):
            raise ValueError("unsafe adapter information")
        return self


def describe(model: Model, extended: bool) -> Provider:
    details = Provider.model_validate(model.describe())
    if not extended:
        return details
    return ExtendedProvider(
        adapter=getattr(model, "adapter", None), **details.model_dump()
    )


PlatformValue = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_.+-]{1,64}$")]


class Environment(Record):
    system: PlatformValue
    release: PlatformValue
    machine: PlatformValue
    python: PlatformValue

    @model_validator(mode="after")
    def safe_metadata(self) -> Self:
        if not all(safe(value) for value in self.model_dump().values()):
            raise ValueError("unsafe platform information")
        return self


class Observation(Record):
    started_at: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{6})?\+00:00$"
    )
    elapsed_ns: int = Field(ge=0, le=2**63 - 1)
    candidates_digest: Hash
    selected: dict[str, list[int]] | None
    failures: list[Failure] = Field(max_length=3)
    fallback: bool
    generation_failed: bool = False

    def measurement(self, name, price):
        calls = len(self.failures) + int(self.selected is not None)
        return {
            "case_id": name,
            "elapsed_ns": self.elapsed_ns,
            "cost_yen": None if price is None else self.elapsed_ns / 3.6e12 * price,
            "failures": self.failures,
            "model_calls": calls,
            "retries": max(0, calls - 1),
            "fallback": self.fallback,
            "final_failure": self.fallback or self.generation_failed,
        }


class Trial(Record):
    cases: dict[Identifier, Observation]
    score_sha256: Hash


class Recording(Record):
    version: Literal["1", "2"] = "1"
    seeds: list[int]
    provider: ExtendedProvider | Provider
    provider_check: Literal["ok", "changed", "unavailable"]
    environment: Environment
    prompt_digest: Hash
    yen_per_hour: float | None = Field(ge=0, allow_inf_nan=False)
    trials: dict[str, list[Trial]]
    integrity: Hash

    @model_validator(mode="after")
    def validate_trials(self) -> Self:
        if self.integrity != digest(self.model_dump(exclude={"integrity"})):
            raise ValueError("recording changed")
        extended = self.version == "2"
        if extended != isinstance(self.provider, ExtendedProvider):
            raise ValueError("wrong provider metadata")
        if extended and self.prompt_digest != digest(SYSTEM):
            raise ValueError("wrong prompt")
        if self.seeds != SEEDS or set(self.trials) != set(methods(extended)):
            raise ValueError("wrong design")
        for mode, trials in self.trials.items():
            if len(trials) != TRIALS:
                raise ValueError("wrong trial count")
            for trial in trials:
                for item in trial.cases.values():
                    errors = item.failures
                    failed = len(errors) == 3 or "model_error" in errors
                    if (
                        "model_error" in errors[:-1]
                        or (mode == "rules" and errors)
                        or (item.fallback and not failed)
                        or (failed and not (item.fallback or item.generation_failed))
                        or (item.selected is not None and (mode == "rules" or failed))
                        or (
                            item.selected is None
                            and mode != "rules"
                            # For adaptive methods, replay verifies the skip
                            # against the independently reconstructed pool.
                            and not (mode in ADAPTIVE and not errors)
                            and not (failed or item.generation_failed)
                        )
                    ):
                        raise ValueError("inconsistent model history")
        return self


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def measure(mode, seed, model, observations):
    def produce(store: EvidenceStore):
        pool = prepare(store)
        failures = []
        selected = {}
        started = datetime.now(UTC).isoformat()
        start = perf_counter_ns()
        target = selection_mode(mode, len(pool.candidates))
        audit = None
        completed = False
        try:
            audit = (
                fixed(store, pool, baseline=True)
                if target == "rules"
                else choose(
                    store,
                    pool,
                    target,
                    model,
                    seed,
                    failures,
                    fixed_order=mode in FIXED_ORDER,
                    on_validated=selected.update,
                )
            )
            check_accounting(store, audit)
            files = render(store, audit)
            completed = True
            return audit, files
        finally:
            elapsed = perf_counter_ns() - start
            observations[store.repository] = Observation(
                started_at=started,
                elapsed_ns=elapsed,
                failures=failures,
                fallback=target != "rules"
                and audit is not None
                and audit.policy_version == "rules-1",
                generation_failed=not completed,
                candidates_digest=pool.candidates_digest,
                selected=selected or None,
            )

    return produce


def replay(mode: str, trial: Trial, verify: Path | None = None):
    def produce(store: EvidenceStore):
        item = trial.cases.get(store.repository)
        pool = prepare(store)
        if not item:
            raise InputError("missing_selection")
        if item.generation_failed:
            raise InputError("processing_error")
        if item.candidates_digest != pool.candidates_digest:
            raise InputError("candidates_mismatch")
        target = selection_mode(mode, len(pool.candidates))
        if target == "rules" and (item.selected is not None or item.failures):
            raise InputError("invalid_selection")
        if (
            mode in FIXED_ORDER
            and item.selected is not None
            and any(ids != sorted(ids) for ids in item.selected.values())
        ):
            raise InputError("invalid_selection")
        try:
            audit = (
                fixed(store, pool, baseline=True)
                if target == "rules" or item.fallback
                else reconstruct(store, pool, target, item.selected)
            )
            files = render(store, audit)
        except ValueError as exc:
            raise InputError("invalid_selection") from exc
        if verify is not None:
            folder = verify / store.repository
            if any(
                p.is_symlink()
                for p in (verify.parent, verify, folder, folder / "badges")
            ):
                raise InputError("unsafe_output")
            check_files(
                folder,
                {
                    **files,
                    "audit.json": json_text(audit.model_dump()),
                    "evidence.json": json_text(store.model_dump()),
                },
            )
        return audit, files

    return produce


def _recompute(dataset: Path, root: Path) -> dict:
    """Never trust saved selections, facts, prose or scores as scoring inputs."""
    if root.is_symlink() or (root / "recording.json").is_symlink():
        raise InputError("unsafe_output")
    recording = load(root / "recording.json", Recording)
    runs, logs, checks = {}, {}, {}
    extended = recording.version == "2"
    for mode in methods(extended):
        runs[mode], logs[mode], checks[mode] = [], [], []
        for i, trial in enumerate(recording.trials[mode], 1):
            folder = root / mode / str(i)
            report = evaluate_benchmark(dataset, producer=replay(mode, trial, folder))
            runs[mode].append(report)
            logs[mode].append(
                [
                    v.measurement(k, recording.yen_per_hour)
                    for k, v in trial.cases.items()
                ]
            )
            text = json_text(report)
            try:
                if folder.is_symlink() or folder.parent.is_symlink():
                    raise InputError("unsafe_output")
                check_files(folder, {"scores.json": text})
                passed = (
                    not report["overall"]["unscored"]
                    and sha(text) == trial.score_sha256
                )
            except (OSError, InputError):
                passed = False
            checks[mode].append(passed)
    results = compare(runs, logs, checks, extended=extended)
    for mode, row in results.items():
        if mode != "rules":
            row["provider_check"] = recording.provider_check
            if recording.provider_check != "ok":
                row["checks"]["comparable"] = False
                row["eligible"] = False
    return results


def recheck(dataset: Path, root: Path) -> dict:
    """Compare the saved summary only after replaying every individual trial."""
    results = _recompute(dataset, root)
    try:
        check_files(root, {"comparison.json": json_text(results)})
    except (InputError, OSError) as exc:
        reason = str(exc) if isinstance(exc, InputError) else "unreadable_output"
        for row in results.values():
            row["comparison_error"] = reason
            row["eligible"] = False
    return results


def experiment(
    dataset: Path,
    output: Path,
    *,
    model: Model | None = None,
    recording: Path | None = None,
    yen_per_hour: float | None = None,
    extended: bool = False,
) -> dict:
    if (recording is None) == (model is None) or (
        recording and (yen_per_hour is not None or extended)
    ):
        raise ValueError("choose exactly one source")
    if yen_per_hour is not None and (
        not math.isfinite(yen_per_hour) or yen_per_hour < 0
    ):
        raise ValueError("invalid price")
    if output.exists() or any(
        p.is_symlink() for p in (output, *output.absolute().parents)
    ):
        raise ValueError("unsafe destination")
    if recording is not None:
        record = load(recording, Recording)
        extended = record.version == "2"
    else:
        provider = describe(model, extended)
        environment = Environment(
            system=platform.system(),
            release=platform.release(),
            machine=platform.machine(),
            python=platform.python_version(),
        )
        trials = {m: [] for m in methods(extended)}
    output.mkdir(parents=True, exist_ok=False)
    for i, seed in enumerate(SEEDS):
        for mode in methods(extended):
            folder = output / mode / str(i + 1)
            observations = {}
            producer = (
                measure(mode, seed, model, observations)
                if model is not None
                else replay(mode, record.trials[mode][i])
            )
            score = evaluate_benchmark(dataset, samples_dir=folder, producer=producer)
            text = json_text(score)
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "scores.json").write_bytes(text.encode())
            if model is not None:
                trials[mode].append(Trial(cases=observations, score_sha256=sha(text)))
    if model is not None:
        try:
            status = "ok" if describe(model, extended) == provider else "changed"
        except Exception:  # noqa: BLE001 - preserve trials even on provider disconnect
            status = "unavailable"
        data = {
            "version": "2" if extended else "1",
            "seeds": SEEDS,
            "provider": provider.model_dump(),
            "provider_check": status,
            "environment": environment.model_dump(),
            "prompt_digest": digest(SYSTEM),
            "yen_per_hour": float(yen_per_hour) if yen_per_hour is not None else None,
            "trials": {k: [t.model_dump() for t in v] for k, v in trials.items()},
        }
        record = Recording(**data, integrity=digest(data))
    (output / "recording.json").write_text(
        json_text(record.model_dump()), encoding="utf-8"
    )
    results = _recompute(dataset, output)
    (output / "comparison.json").write_text(json_text(results), encoding="utf-8")
    return results
