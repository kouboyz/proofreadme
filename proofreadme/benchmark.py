"""Compare fixed-rule README results with independent, budgeted priorities."""

from collections import defaultdict
from pathlib import Path
from typing import Self

from pydantic import Field, RootModel, ValidationError, model_validator

from .analysis.evidence import EXTRACTOR_VERSIONS, EvidenceStore, digest
from .analysis.scanner import scan
from .analysis_report import AnalysisManifest, Gold
from .generation.contract import FEATURE_LIMIT, OVERVIEW_LIMIT
from .generation.selection import prepare
from .generation_report import (
    METRICS,
    Allowed,
    GenerationManifest,
    Generator,
    VerifiedSample,
    evaluate_sample,
    summarize,
    unscored,
)
from .models import Identifier, Record, Text, require_unique
from .report import InputError, load
from .scoring import metric

CHARACTER_LIMIT = 120
EXTRA_METRICS = ("primary_recall", "overview_recall", "overview_format")


class Priority(Record):
    primary: list[Identifier] = Field(max_length=FEATURE_LIMIT)
    overview: list[Identifier] = Field(max_length=OVERVIEW_LIMIT)
    rationale: Text

    @model_validator(mode="after")
    def consistent(self) -> Self:
        require_unique(self.primary)
        require_unique(self.overview)
        if not set(self.overview) <= set(self.primary):
            raise ValueError("overview outside primary")
        return self


class Priorities(RootModel[dict[Identifier, object]]):
    """Validate each value separately to preserve other cases on input errors."""

    def for_case(self, name: str, gold: Gold) -> Priority:
        if name not in self.root:
            raise InputError("missing_priority")
        try:
            priority = Priority.model_validate(self.root[name])
        except ValidationError as exc:
            raise InputError("invalid_priority") from exc
        if not set(priority.primary) <= set(gold.required_features):
            raise InputError("invalid_priority")
        return priority


def score_priorities(
    priority: Priority, covered: set[str], overview_groups: set[str]
) -> dict:
    """Use only groups credited by source-aware, section-specific scoring."""
    primary, overview = set(priority.primary), set(priority.overview)
    return {
        "primary_recall": metric(len(primary & covered), len(primary)),
        "primary_covered": sorted(primary & covered),
        "primary_missing": sorted(primary - covered),
        "overview_recall": metric(len(overview & overview_groups), len(overview)),
        "overview_covered": sorted(overview & overview_groups),
        "overview_missing": sorted(overview - overview_groups),
    }


def overview_checks(
    markdown: str,
    citations: list[str],
    *,
    available: bool = True,
    targets: tuple[str, ...] = (),
) -> dict:
    if markdown.count("## 概要\n") != 1:
        raise InputError("render_mismatch")
    body, heading, _ = markdown.split("## 概要\n")[1].partition("\n## 主要機能\n")
    text = body.strip()
    unknown = text == "提供機能は未確認です。"
    if not heading or not text or unknown != (not citations):
        raise InputError("render_mismatch")
    if any(f"`{target}`" not in text for target in targets):
        raise InputError("render_mismatch")
    if unknown:
        return {
            "unknown": True,
            "characters": None,
            "sentences": None,
            "duplicate_fact": None,
            "duplicate_sentence": None,
            "passes": False if available else None,
        }
    text = text.replace("`", "")
    *sentences, remainder = [part.strip() for part in text.split("。")]
    duplicate_fact = len(citations) != len(set(citations))
    duplicate_sentence = len(sentences) != len(set(sentences))
    return {
        "unknown": False,
        "characters": len(text),
        "sentences": len(sentences),
        "duplicate_fact": duplicate_fact,
        "duplicate_sentence": duplicate_sentence,
        "passes": (
            1 <= len(sentences) <= 2
            and all(sentences)
            and not remainder
            and len(text) <= CHARACTER_LIMIT
            and not duplicate_fact
            and not duplicate_sentence
        ),
    }


def benchmark_evidence_digest(store: EvidenceStore) -> str:
    """Hash the evidence fields used by the frozen v1 ranking experiments.

    The additive Maven audit details never enter ranking. Publication and
    source replay check all fields, including origins and diagnostic locations.
    """
    return digest(
        store.model_dump(
            exclude={
                "dependency_origins",
                "batch_links",
                "documented_commands",
                "signature_records",
                "java_titles",
                "public_members",
                "io_calls",
                "method_sites",
                "maven_diagnostics",
                "entries",
                "settings",
                "lifecycles",
                "wrappers",
                "maven_overrides",
                "profile_modules",
            }
        )
    )


def benchmark_details(
    gold: Gold, allowed: Allowed, priority: Priority, row: dict, sample: VerifiedSample
) -> dict:
    store, audit = sample.store, sample.audit
    # Reconstruct the full input to ranking before the five-slot cut, without gold.
    pool = prepare(store)
    available = "overview" not in row["unavailable_sections"]
    cited = [c.fact_id for c in audit.sections.overview]
    checks = overview_checks(
        sample.files["README.md"],
        cited,
        available=available,
        targets=tuple(f.object for f in store.facts if f.id in cited),
    )
    return {
        **score_priorities(priority, set(row["covered"]), sample.overview_groups),
        "overview_checks": checks,
        "overview_format": metric(int(available and checks["passes"]), int(available)),
        "candidate_count": len(pool.candidates),
        "evidence_digest": benchmark_evidence_digest(store),
        "candidates_digest": pool.candidates_digest,
        "expectation_digest": digest(
            {
                "gold": gold.model_dump(),
                "allowed": allowed.model_dump(),
                "priority": priority.model_dump(),
            }
        ),
        "output_digest": digest({"files": sample.files, "audit": audit.model_dump()}),
    }


def summarize_benchmark(rows: list[dict]) -> dict:
    return {
        **summarize(rows, (*METRICS, *EXTRA_METRICS)),
        "candidate_count": sum(
            row["candidate_count"] for row in rows if row["status"] == "scored"
        ),
    }


def evaluate_benchmark(
    dataset: Path,
    *,
    samples_dir: Path | None = None,
    from_dir: Path | None = None,
    producer: Generator | None = None,
) -> dict:
    extra = dataset / "benchmark"
    priorities = load(extra / "priorities.json", Priorities)
    versions, planned = {}, {}
    for cohort, root in (("original", dataset), ("added", extra)):
        manifest = load(root / "analysis/manifest.json", AnalysisManifest)
        allowed = load(root / "generation/manifest.json", GenerationManifest)
        versions[cohort] = {"analysis": manifest.version, "generation": allowed.version}
        for case in manifest.cases:
            if case.case_id in planned:
                raise InputError("duplicate_case")
            planned[case.case_id] = (
                cohort,
                root,
                case,
                allowed.cases.get(case.case_id),
            )
    if priorities.root.keys() - planned.keys():
        raise InputError("unknown_case")

    rows = []
    kinds, cohorts = defaultdict(list), defaultdict(list)
    for name, (cohort, root, case, allowed) in sorted(planned.items()):
        row = {"case_id": name, "kind": case.kind, "cohort": cohort}
        try:
            gold = load(root / f"analysis/{name}.json", Gold)
            if allowed is None:
                raise InputError("missing_expectation")
            priority = priorities.for_case(name, gold)
            snapshot = scan(root / case.dataset / name / "source")
            result, sample = evaluate_sample(
                gold,
                allowed,
                snapshot,
                name,
                samples_dir,
                from_dir,
                producer=producer,
                baseline=True,
            )
            if sample is not None:
                result.update(
                    benchmark_details(gold, allowed, priority, result, sample)
                )
                if producer is not None:
                    result["choices"] = {
                        k: [c.fact_id for c in items]
                        for k, items in sample.audit.sections
                        if k in {"features", "overview"}
                    }
                    result["overview_text"] = (
                        sample.files["README.md"]
                        .split("## 概要\n")[1]
                        .split("\n## 主要機能\n")[0]
                        .strip()
                    )
            row.update(result)
        except InputError as exc:
            row.update(unscored(str(exc)))
        except OSError:
            row.update(unscored("unreadable_source"))
        except Exception:  # noqa: BLE001 - retain the other planned cases without logging inputs
            row.update(unscored("processing_error"))
        if row["status"] == "unscored":
            row.update(
                dict.fromkeys(
                    (
                        *EXTRA_METRICS,
                        "candidate_count",
                        "overview_checks",
                        "primary_covered",
                        "primary_missing",
                        "overview_covered",
                        "overview_missing",
                    )
                )
            )
        rows.append(row)
        kinds[case.kind].append(row)
        cohorts[cohort].append(row)
    return {
        "benchmark_version": "1",
        "extractor_versions": EXTRACTOR_VERSIONS.copy(),
        "dataset_versions": versions,
        "limits": {
            "features": FEATURE_LIMIT,
            "overview": OVERVIEW_LIMIT,
            "overview_characters": CHARACTER_LIMIT,
        },
        "not_evaluated": [
            "real_repository_accuracy",
            "runtime_environment",
            "naturalness",
            "reader_comprehension",
            "model_variability",
            "cost",
            "latency",
            "publication",
        ],
        "cases": rows,
        "overall": summarize_benchmark(rows),
        "by_kind": {k: summarize_benchmark(group) for k, group in kinds.items()},
        "by_cohort": {k: summarize_benchmark(group) for k, group in cohorts.items()},
    }
