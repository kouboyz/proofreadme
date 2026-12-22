import json
from collections import Counter, defaultdict
from pathlib import Path

from pydantic import ValidationError

from .models import Candidate, Case, Manifest, Record, Reference
from .scoring import metric, score


class InputError(Exception):
    """A stable failure code, without raw input or machine-specific paths."""


def unique_keys(pairs: list[tuple[str, object]]) -> dict:
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("duplicate JSON key")
    return data


def load[T: Record](path: Path, model: type[T]) -> T:
    name = model.__name__.lower()
    try:
        data = json.loads(
            path.read_text(encoding="utf-8"), object_pairs_hook=unique_keys
        )
        return model.model_validate(data)
    except FileNotFoundError as exc:
        raise InputError(f"missing_{name}") from exc
    except OSError as exc:
        raise InputError(f"unreadable_{name}") from exc
    except ValidationError as exc:
        raise InputError(f"invalid_{name}") from exc
    except (ValueError, RecursionError) as exc:
        reason = "invalid_json" if model is Candidate else f"invalid_{name}"
        raise InputError(reason) from exc


def unscored(reason: str) -> dict:
    return {
        "status": "unscored",
        "failure": reason,
        "errors": None,
        "coverage": None,
        "covered": None,
        "missing": None,
        "findings": None,
    }


def evaluate_candidate(path: Path, reference: Reference, candidate_id: str) -> dict:
    try:
        candidate = load(path, Candidate)
    except InputError as exc:
        return unscored(str(exc))
    if candidate.case_id != reference.case_id or candidate.candidate_id != candidate_id:
        return unscored("invalid_candidate")
    try:
        result = score(reference, candidate)
    except Exception:  # noqa: BLE001 - keep other cases and report a nonzero CLI exit
        return unscored("processing_error")
    return {"status": "scored", "failure": None, **result}


def evaluate_case(directory: Path, case: Case) -> list[dict]:
    try:
        reference = load(directory / "reference.json", Reference)
        if reference.case_id != case.case_id:
            raise InputError("invalid_reference")
    except InputError as exc:
        failure = str(exc)
        reference = None

    rows = []
    for name in sorted(case.candidates):
        path = directory / "candidates" / f"{name}.json"
        result = (
            evaluate_candidate(path, reference, name)
            if reference is not None
            else unscored(failure)
        )
        rows.append(
            {"case_id": case.case_id, "kind": case.kind, "candidate_id": name, **result}
        )
    return rows


def summarize(rows: list[dict]) -> dict:
    scored = [row for row in rows if row["status"] == "scored"]
    failures = Counter(row["failure"] for row in rows if row["failure"] is not None)

    def combined(key: str) -> dict:
        return metric(
            sum(row[key]["numerator"] for row in scored),
            sum(row[key]["denominator"] for row in scored),
        )

    return {
        "planned": len(rows),
        "scored": len(scored),
        "unscored": len(rows) - len(scored),
        "failures": dict(failures),
        "errors": combined("errors"),
        "coverage": combined("coverage"),
    }


def evaluate(dataset: Path) -> dict:
    manifest = load(dataset / "manifest.json", Manifest)
    rows = []
    groups = defaultdict(list)
    for case in sorted(manifest.cases, key=lambda c: c.case_id):
        results = evaluate_case(dataset / case.case_id, case)
        rows.extend(results)
        groups[case.kind].extend(results)
    return {
        "dataset_version": manifest.version,
        "cases": rows,
        "by_kind": {kind: summarize(group) for kind, group in groups.items()},
        "overall": summarize(rows),
    }
