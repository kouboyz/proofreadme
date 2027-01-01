"""Replay five explicitly enumerated synthetic fixtures, with no model or network."""

import argparse
import hashlib
import json
import os
import shutil
import tempfile
import time
from itertools import product
from pathlib import Path
from unittest.mock import patch

from proofreadme.agent import decode, exchange
from proofreadme.analysis.batch_store import analyze_flow
from proofreadme.direct import Choices
from proofreadme.generation import generate_baseline, json_text
from proofreadme.generation.descriptions import Reply
from proofreadme.single import destination, run

ROOT = Path(__file__).resolve().parents[1] / "fixtures"
DATA = ROOT / "phase7"
SOURCES = {
    "api": ROOT / "benchmark/analysis/api-many/source",
    "batch": DATA / "batch/source",
    "library": ROOT / "evaluation/library/source",
    "mixed": ROOT / "evaluation/mixed/source",
    "sparse": ROOT / "benchmark/analysis/sparse/source",
}
METHODS = ("fixed", "direct", "agent")
FORMATS = ("standard", "custom")
COLUMNS = (
    "expected",
    "included",
    "errors",
    "untraceable",
    "analysis_misses",
    "selection_misses",
)
EXPECTED_CONTROLS = {
    "crossed_io": "wrong_evidence",
    "schedule": "unsupported_text",
    "altered_template": "rejected",
    "stale": "rejected",
    "invalid_model": "retry_limit",
    "execution_failure": "failed",
}
ENV = {
    "PROOFREADME_MODEL": "ollama:simulation",
    "PROOFREADME_OLLAMA_URL": "http://127.0.0.1:11434/v1",
}


def recorded(request, record):
    # A portable synthetic recording fixes all semantic fields. Only the
    # directory-specific request ID is bound anew, after checking both hashes.
    if any(record[k] != request[k] for k in ("version", "snapshot", "template_id")):
        raise ValueError("wrong recording")
    return {
        "version": record["version"],
        "request_id": request["request_id"],
        "features": record["features"],
        "descriptions": record["descriptions"],
    }


def execute(source, method, layout, record, first, again):
    def mock(provider, model, url, key, system, prompt, output):
        if output is Choices:
            return Choices(features=record["features"])
        return Reply.model_validate(recorded(json.loads(prompt), record))

    with (
        # Keep the measured fixed version alongside the original AI selections.
        patch("proofreadme.single.generate", generate_baseline),
        # Replay the recorded model ranking before rules-3 introduced protection.
        patch(
            "proofreadme.single.preview_order",
            lambda store, layout, audit, plan, info=None: (audit, plan),
        ),
        # Reproduce the same synthetic CI fixture across all three old methods.
        # Production previews require a separate attestation for these claims.
        patch("proofreadme.single.preview_audit", lambda store, audit: audit),
        patch.dict(os.environ, ENV if method == "direct" else {}, clear=True),
        patch("proofreadme.connection.ask", side_effect=mock) as calls,
    ):
        if method == "agent":
            request = exchange(source, layout)
            reply = decode(json.dumps(recorded(request, record)))
            info = exchange(source, layout, reply=reply, output=first)
        else:
            info = run(source, first, template=layout, ai=method == "direct")
        count = calls.call_count
        audit = json.loads((first / "audit.json").read_bytes())
        if method == "agent":
            exchange(
                source,
                layout,
                reply=decode(json.dumps(audit["proposal"])),
                output=again,
            )
        else:
            run(
                source,
                again,
                template=layout,
                replay=first / "audit.json" if method == "direct" else None,
            )
        if calls.call_count != count or (method != "direct" and count):
            raise ValueError("unexpected inference")
    if info.get("rejected") or info.get("ai", {}).get("fallback"):
        raise ValueError("invalid positive control")
    return info, count


def displayed(directory):
    return {
        p.relative_to(directory): p.read_bytes()
        for p in directory.rglob("*")
        if p.name == "README.md" or p.suffix == ".svg"
    }


def trial(case, method, fmt, root):
    from .phase7_score import score

    source = SOURCES[case]
    layout = DATA / "outline.md" if fmt == "custom" else None
    store, batch = analyze_flow(source)
    record = None
    if method != "fixed":
        record = json.loads((DATA / "responses.json").read_bytes())[case][fmt]
        # Even an empty source can skip all requests. Validate the recording
        # against the independent trial input before any mock would be called.
        expected = {
            "version": "proposal-1",
            "snapshot": store.snapshot,
            "template_id": hashlib.sha256(layout.read_bytes()).hexdigest()
            if layout
            else "ja-1",
        }
        if any(record[key] != value for key, value in expected.items()):
            raise ValueError("wrong trial recording")
    with tempfile.TemporaryDirectory() as tmp:
        first = Path(tmp).resolve() / "first"
        again = first.with_name("second")
        info, calls = execute(source, method, layout, record, first, again)
        if json.loads((first / "evidence.json").read_bytes()) != store.model_dump():
            raise ValueError("different static inputs")
        if info.get("preview"):
            if json.loads((first / "batch.json").read_bytes()) != batch.model_dump():
                raise ValueError("different wiring")
        elif case == "batch":
            # Only the scoring copy gets the same available facts. The fixed
            # generator still emits the untouched standard bundle.
            (first / "batch.json").write_text(json_text(batch.model_dump()))
        metrics = score(case, first)
        if case == "batch":
            target = root / "batch" / method / fmt
            target.mkdir(parents=True)
            shutil.copyfile(first / "README.md", target / "README.md")
            if (first / "badges").exists():
                shutil.copytree(first / "badges", target / "badges")
        return {
            **metrics,
            "unknown": info["missing"],
            "snapshot": store.snapshot,
            "rerender": displayed(first) == displayed(again),
            "mock_calls": calls,
            "inferences": 0,
            "preview": info.get("preview", False),
        }


def measure(case, method, fmt, root):
    row = {
        "case": case,
        "method": method,
        "format": fmt,
        "reinference_change": None,
        "inference_seconds": None,
        "tokens": None,
        "cost": None,
        "publication": None,
    }
    try:
        return {**row, **trial(case, method, fmt, root), "completed": True}
    except (OSError, KeyError, ValueError, TypeError) as exc:
        return {
            **row,
            "completed": False,
            "failure": type(exc).__name__,
            **dict.fromkeys(
                (*COLUMNS, "unknown", "rerender", "mock_calls", "inferences")
            ),
        }


def controls():
    source = SOURCES["batch"]
    layout = DATA / "outline.md"
    raw = json.loads((DATA / "responses.json").read_bytes())["batch"]["custom"]
    req = exchange(source, layout)
    result = {}
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        for tag in ("crossed_io", "schedule", "altered_template", "stale"):
            reply = decode(json.dumps(recorded(req, raw)))
            fields = {
                s["target"]: s["id"] for s in req["fields"] if s["target"] != "output"
            }
            drafts = {d.field: d for d in reply.descriptions}
            target = layout
            if tag == "crossed_io":
                output = next(
                    (s["id"] for s in req["fields"] if s["target"] == "output"), None
                )
                if output is None:
                    raise ValueError("missing output field")
                drafts[output].evidence = drafts[fields["input"]].evidence
            if tag == "schedule":
                drafts[fields["overview"]].text += "毎日午前2時に実行します。"
            if tag == "altered_template":
                target = root / "altered.md"
                target.write_text(layout.read_text() + "異なる原稿\n")
            if tag == "stale":
                reply.request_id = "old"
            try:
                info = exchange(source, target, reply=reply, output=root / tag)
            except ValueError:
                result[tag] = "rejected"
            else:
                result[tag] = next((r["reason"] for r in info["rejected"]), "accepted")
        with (
            patch.dict(os.environ, ENV, clear=True),
            patch("proofreadme.connection.ask", return_value=Choices(features=[0])),
        ):
            result["invalid_model"] = run(SOURCES["api"], root / "invalid", ai=True)[
                "ai"
            ]["fallback"]
        with patch.dict(SOURCES, batch=root / "absent"):
            failure = measure("batch", "fixed", "standard", root)
            result["execution_failure"] = (
                "failed" if not failure["completed"] else "accepted"
            )
    return result


def evaluate(output: Path, timings=None):
    root = destination(ROOT, output)
    rows = []
    for case, method, fmt in product(SOURCES, METHODS, FORMATS):
        start = time.perf_counter_ns()
        rows.append(measure(case, method, fmt, root))
        if timings is not None:
            timings[f"{case}/{method}/{fmt}"] = time.perf_counter_ns() - start
    expectations = json.loads((DATA / "expected.json").read_bytes())
    totals = []
    for method, fmt in product(METHODS, FORMATS):
        group = [r for r in rows if (r["method"], r["format"]) == (method, fmt)]
        done = [r for r in group if r["completed"]]
        totals.append(
            {
                "method": method,
                "format": fmt,
                "planned": len(group),
                "completed": len(done),
                "rerender": sum(r["rerender"] for r in done),
                "mock_calls": sum(r["mock_calls"] for r in done),
                **{
                    k: sum(len(r[k]) for r in done)
                    for k in (*COLUMNS, "unknown")
                    if k != "expected"
                },
                "expected": sum(
                    len(expectations[r["case"]]["required"]) for r in group
                ),
                "unscored": sum(
                    len(expectations[r["case"]]["required"])
                    for r in group
                    if not r["completed"]
                ),
            }
        )
    completed = sum(r["completed"] for r in rows)
    try:
        checks = controls()
    except (OSError, KeyError, TypeError, ValueError):
        checks = {"status": "unavailable"}
    report = {
        "source": "synthetic_mock_replay",
        "planned": len(rows),
        "completed": completed,
        "failed": len(rows) - completed,
        "totals": totals,
        "cases": rows,
        "controls": checks,
    }
    (root / "comparison.json").write_text(json_text(report))
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()
    timings = {}
    result = evaluate(args.output_dir, timings)
    print(json_text({"totals": result["totals"], "trial_elapsed_ns": timings}))
    return int(
        bool(result["failed"])
        or result["controls"] != EXPECTED_CONTROLS
        or any(
            not r["rerender"] or r["errors"] or r["untraceable"]
            for r in result["cases"]
        )
    )


if __name__ == "__main__":
    raise SystemExit(main())
