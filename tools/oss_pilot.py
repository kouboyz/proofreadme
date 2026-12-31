"""Offline, read-only OSS pilot. A diagnostic preview never becomes a verified result."""

import argparse
import json
import multiprocessing
import resource
import sys
from collections import Counter, defaultdict
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from proofreadme.analysis import analyze
from proofreadme.generation import generate_baseline, json_text
from proofreadme.generation.render import sensitive_output
from proofreadme.paths import check_parent_cache, overlaps
from proofreadme.publication_report import publication
from proofreadme.verification import Context, run_verification
from proofreadme.verification.checks import sections
from proofreadme.verification.claims import read_claims

from .oss_reference import Reference
from .oss_sources import PINS, checked, unpack


def failure(key, reason):
    return dict(
        key=key,
        **asdict(PINS[key]),
        failure=reason,
        publication={"decision": "REJECT", "input": None},
        sections=None,
        evaluation=None,
        analysis=None,
    )


def summarize(rows):
    totals = Counter(row["publication"]["decision"] for row in rows)
    scored = [row["evaluation"] for row in rows if row["evaluation"]]

    def pair(name):
        return [sum(row[name][i] for row in scored) for i in range(2)]

    summary = {
        "planned": len(rows),
        "scored": len(scored),
        "unscored": len(rows) - len(scored),
        **{k: totals[k] for k in ("COMPLETE", "PARTIAL", "REJECT")},
        "errors": pair("errors"),
        "coverage": pair("coverage"),
        "unchecked": sum(row["unchecked"] for row in scored),
    }
    # Older pilot reports did not independently check unselected declarations.
    if scored and all("extraction" in row for row in scored):
        summary["extraction"] = pair("extraction")
    return summary


def fact_details(fact, ref):
    return {
        "fact_id": fact.id,
        "evidence_id": ref.id,
        "file": ref.file,
        "line": ref.line,
        "module": fact.module,
        "subject": fact.subject,
        "relation": fact.relation,
        "value": fact.object,
        "scope": fact.scope,
        "technology": ref.technology,
    }


def evaluate_preview(source, key, store, audit, files, *, confirmed_groups=None):
    reference = Reference(source)
    groups = reference.required(key)
    cited = defaultdict(list)
    for section, items in audit.sections:
        for item in items:
            cited[item.fact_id].append(section)
    refs = {e.id: e for e in store.evidence}

    def inspect(f):
        e = refs[f.evidence_id]
        row = {**fact_details(f, e), "sections": cited.get(f.id, [])}
        if f.relation == "imports" or e.technology == "Spring Batch":
            row["symbol"] = e.symbol
        row["check"] = reference.check(row, groups)
        if row["check"] == "supported" and f.relation == "imports":
            row["target"] = reference.imports.confirmed[e.symbol]
        return row

    claims = [inspect(f) for f in store.facts if f.id in cited]
    checks = {row["fact_id"]: row["check"] for row in claims}
    statuses = Counter(row["check"] for row in claims)
    features = {}
    extracted = 0
    for name, kind, value, path, line in groups:
        matches = [
            f
            for f in store.facts
            if f.fact_type == kind
            and f.object == value
            and refs[f.evidence_id].file == path
            and (
                kind not in {"job", "step"}
                or (
                    f.relation == f"declares_{kind}_bean"
                    and refs[f.evidence_id].line == line
                )
            )
        ]
        production = [f for f in matches if f.usage == "production"]
        # An extracted fact need not have been cited anywhere in the preview.
        for f in production:
            if f.id not in checks:
                checks[f.id] = inspect(f)["check"]
        confirmed = [f for f in production if checks[f.id] == "supported"]
        if confirmed_groups is not None:
            for fact in confirmed:
                confirmed_groups[fact.id] = name
        extracted += bool(confirmed)
        if not matches:
            reason = "missing_analysis"
        elif not production:
            reason = "wrong_usage"
        elif not confirmed:
            reason = "unsupported"
        elif not any("features" in cited.get(f.id, ()) for f in confirmed):
            reason = "missing_selection"
        else:
            reason = "covered"
        features[name] = reason
    checked_count = len(claims) - statuses["unchecked"]
    body = files["README.md"]
    overview = sections(body)["overview"].partition("\n")[2].strip()
    return {
        "claims": claims,
        "java_name_signals": reference.java_name_signals({s.file for s in store.files}),
        "unchecked": statuses["unchecked"],
        "errors": [checked_count - statuses["supported"], checked_count],
        "features": features,
        "extraction": [extracted, len(features)],
        "coverage": [list(features.values()).count("covered"), len(features)],
        "readability": {
            "headings": body.count("\n## "),
            "long_lines": sum(len(line) > 80 for line in body.splitlines()),
            "overview_characters": len(overview.replace("`", "").replace("\n", " ")),
            "naturalness": None,
        },
    }


def parent_evidence(store):
    """Keep all Maven declarations, including those inherited through local parents."""
    refs = {ref.id: ref for ref in store.evidence}
    return [
        {
            **fact_details(fact, ref),
            "usage": fact.usage,
            "symbol": ref.symbol,
            "version": ref.version,
        }
        for fact in store.facts
        if (ref := refs[fact.evidence_id]).extractor == "maven"
    ]


def measure(source, key, counts, output, *, parent_cache=None):
    check_parent_cache(parent_cache, source, output)
    row = failure(key, None)
    start = perf_counter_ns()
    store = analyze(source, key, parent_cache=parent_cache)
    elapsed = perf_counter_ns() - start
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    metrics = {
        "analysis_ns": elapsed,
        "peak_rss_bytes": rss
        if sys.platform == "darwin"
        else rss * 1024
        if sys.platform == "linux"
        else None,
    }
    row["analysis"] = {
        "files": counts[0],
        "bytes": counts[1],
        "indexed": len(store.files),
        "modules": store.modules,
        "snapshot": store.snapshot,
        "facts": len(store.facts),
        "unresolved": len(store.unresolved),
        "reasons": dict(Counter(item.reason for item in store.unresolved)),
    }
    if store.external_parents:
        row["analysis"]["source_snapshot"] = store.source_snapshot
        row["analysis"]["external_parents"] = [
            parent.model_dump() for parent in store.external_parents
        ]
        row["analysis"]["maven_facts"] = parent_evidence(store)
    target = {
        "repository": key,
        "commit": PINS[key].commit,
        "snapshot": store.snapshot,
        "modules": store.modules,
        "profile": "unspecified",
        "environment": "unverified",
    }
    ctx = Context(target=target, source=target, execution=None)
    result = run_verification(
        source, ctx, parent_cache=parent_cache, bind_context=False, baseline=True
    )
    row["publication"] = publication(result)
    row["verification"] = {
        k: result.report[k] for k in ("final", "issues", "attempts", "context_digest")
    }
    try:
        audit, files = generate_baseline(store)
        if (
            audit.sections.build
            or audit.sections.test
            or sensitive_output(store, audit, files)
        ):
            raise ValueError("unsafe preview")
        if read_claims(sections(files["README.md"]), store, audit, files):
            raise ValueError("preview mismatch")
        row["sections"] = {
            k: {
                "generated": len(items),
                "verification": result.report["sections"][k],
                "policy": row["publication"]["input"]["sections"][k],
            }
            for k, items in audit.sections
        }
        for name, text in files.items():
            dest = output / key / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(text, encoding="utf-8")
        row["failure"] = "reference_error"
        row["evaluation"] = evaluate_preview(source, key, store, audit, files)
        row["failure"] = None
    except (OSError, ValueError, KeyError, IndexError, RecursionError):
        row["failure"] = row["failure"] or "preview_error"
    return row, metrics


def worker(key, archives, output, record, *, parent_cache=None):
    reason = "archive_error"
    try:
        with TemporaryDirectory() as temp:
            source = Path(temp).resolve()
            counts = unpack(checked(archives, key), PINS[key].prefix, source)
            reason = "processing_error"
            row, metrics = measure(
                source, key, counts, output, parent_cache=parent_cache
            )
    except Exception:  # noqa: BLE001 - no raw paths, source or exception text in reports
        row, metrics = failure(key, reason), None
    record.write_text(json_text({"row": row, "metrics": metrics}))


def pilot(archives, output, *, parent_cache=None):
    check_parent_cache(parent_cache, archives, output)
    if overlaps(archives, output) or overlaps(output, archives):
        raise ValueError("separate inputs from outputs")
    output.mkdir(parents=True)
    rows, metrics = [], {}
    # Fresh process per case keeps the memory high-water marks independent.
    with TemporaryDirectory() as tmp:
        for key in PINS:
            record = Path(tmp) / key
            task = multiprocessing.get_context("spawn").Process(
                target=worker,
                args=(key, archives, output, record),
                kwargs={"parent_cache": parent_cache},
            )
            try:
                task.start()
            except OSError:
                rows.append(failure(key, "worker_error"))
                metrics[key] = None
                continue
            task.join(240)
            if task.is_alive():
                task.kill()
                task.join()
            if task.exitcode or not record.is_file():
                rows.append(failure(key, "worker_error"))
                metrics[key] = None
                continue
            data = json.loads(record.read_bytes())
            rows.append(data["row"])
            metrics[key] = data["metrics"]
    totals = summarize(rows)
    summary = {
        "version": "oss-1",
        "selection": "rules-1",
        "policy": "v0",
        "execution": None,
        "cases": rows,
        "totals": totals,
    }
    (output / "comparison.json").write_text(json_text(summary))
    (output / "metrics.json").write_text(json_text(metrics))
    return totals


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archives", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument(
        "--parent-cache", type=Path, help="照合用の固定済み外部親POMディレクトリ"
    )
    args = parser.parse_args()
    try:
        totals = pilot(args.archives, args.output_dir, parent_cache=args.parent_cache)
    except (OSError, ValueError):
        parser.error("入力と新規の出力先を別々のディレクトリに指定してください")
    print(json_text(totals), end="")
    raise SystemExit(int(bool(totals["REJECT"] or totals["unscored"])))
