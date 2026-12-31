"""Generate a new, private bundle for a single local source tree."""

import json
import tempfile
from pathlib import Path

from .analysis import analyze, extract
from .analysis.batch_store import analyze_flow
from .analysis.scanner import scan
from .generation import generate, json_text, render, save
from .generation.descriptions import (
    ALIASES,
    SYSTEM,
    Reply,
    build_request,
    fields,
    review,
)
from .generation.flow import passages
from .generation.selection import prepare
from .generation.staged import Plan, choose_features
from .generation.templates import Preview, custom, plan
from .managed import propose
from .models import unique_keys
from .paths import check_parent_cache, overlaps
from .verification.binding import load_context, matches
from .verification.checks import selection as verified_selection


def destination(repo: Path, output: Path | None) -> Path:
    if output is None:
        # Do not probe a possibly in-tree TMPDIR for writability.
        parent = Path("/tmp").resolve(strict=True)
        if overlaps(parent, repo):
            raise ValueError("choose an external output")
        return Path(tempfile.mkdtemp(prefix="proofreadme-", dir=parent))
    # Resolve ".." one component at a time. A nonexistent prefix can hide a
    # later symlink from lstat, while resolve() would still follow it.
    absolute = output.absolute()
    output = Path(absolute.anchor)
    for part in absolute.parts[1:]:
        output = output.parent if part == ".." else output / part
        if output.is_symlink():
            raise ValueError("unsafe output")
    if overlaps(output, repo) or overlaps(repo, output):
        raise ValueError("unsafe output")
    output.mkdir(mode=0o700, parents=True)
    return output


def request_descriptions(client, request, selection):
    from .connection import ConnectionFailure

    blank = Reply(
        version="proposal-1",
        request_id=request["request_id"],
        features=selection.selected,
        descriptions=[],
    )
    if selection.fallback or not request["fields"]:
        return blank, 0, []
    payload = json.dumps(request, ensure_ascii=False, separators=(",", ":"))
    if len(payload.encode()) > 64 * 1024 or (
        client.key != "local" and client.key in payload
    ):
        return blank, 0, [{"reason": "blocked_input"}]
    before = client.calls
    try:
        response = client.request(SYSTEM, payload, Reply)
    except ConnectionFailure as exc:
        return blank, client.calls - before, [{"reason": str(exc)}]
    if response.request_id != blank.request_id:
        return blank, client.calls - before, [{"reason": "stale_request"}]
    if response.features != blank.features:
        return blank, client.calls - before, [{"reason": "wrong_selection"}]
    return response, client.calls - before, []


def read_record(path: Path):
    if (
        path.is_symlink()
        or not path.is_file()
        or path.stat().st_size > 16 * 1024 * 1024
    ):
        raise ValueError("invalid replay")
    try:
        saved = json.loads(path.read_bytes(), object_pairs_hook=unique_keys)
        return (
            Plan.model_validate(saved["plan"]),
            Reply.model_validate(saved["proposal"]),
            saved,
        )
    except (TypeError, KeyError, RecursionError) as exc:
        raise ValueError("invalid replay") from exc


def describe(store, flow, layout, audit, request, reply):
    overrides, approved, rejected = review(request, reply)
    if layout:
        preview, files = custom(
            store,
            audit,
            layout,
            passages(store, flow),
            overrides=overrides,
            aliases=ALIASES,
        )
    else:
        files = render(
            store, audit, replacements={k: p.text for k, p in overrides.items()}
        )
        preview = Preview(
            template_version="ai-preview-1",
            template_id="ja-1",
            slots=[],
            selection=audit,
        )
    preview.proposal = approved.model_dump()
    preview.rejected = rejected
    return preview, files


def persist(directory, store, flow, audit, files, **extra):
    if isinstance(audit, Preview):
        files["batch.json"] = json_text(flow.model_dump())
        extra.update(
            batch_unresolved=len(flow.unresolved),
            preview=True,
            slots=[s.model_dump() for s in audit.slots],
            rejected=audit.rejected,
        )
    save(directory, audit, files, store)
    return {
        **extra,
        "readme": str(directory / "README.md"),
        "missing": audit.missing,
        "unresolved": len(store.unresolved) + extra.get("batch_unresolved", 0),
    }


def run(
    repo: Path,
    output: Path | None,
    *,
    context: Path | None = None,
    template: Path | None = None,
    ai: bool = False,
    replay: Path | None = None,
    reuse_selection: Path | None = None,
    parent_cache: Path | None = None,
    maven_profile: str | None = None,
) -> dict:
    from .direct import configure, select, stage

    check_parent_cache(
        parent_cache, repo, output, context, template, replay, reuse_selection
    )
    if reuse_selection is not None and (not ai or overlaps(reuse_selection, repo)):
        raise ValueError("selection reuse requires an external audit and AI")
    if (
        parent_cache is not None
        and output is None
        and overlaps(Path("/tmp"), parent_cache)
    ):
        raise ValueError("temporary output inside parent cache")
    if context is not None:
        if ai or replay or template or overlaps(context, repo):
            raise ValueError("context requires an external record and static source")
        if output and (overlaps(output, context) or overlaps(context, output)):
            raise ValueError("unsafe output")
        ctx = load_context(context)
        snapshot = scan(repo, parent_cache=parent_cache, maven_profile=maven_profile)
        store = extract(snapshot, ctx.target.repository)
        if not matches(ctx, snapshot, store):
            raise ValueError("acquisition mismatch")
        audit = ctx.bind(
            verified_selection(store, None, omit_run=ctx.execution is None)
        )
        files = render(store, audit)
        extra = {}
        if ctx.managed is not None:
            files, extra["changes"] = propose(repo, ctx.managed, files)
        return persist(destination(repo, output), store, None, audit, files, **extra)

    if ai and replay:
        raise ValueError("replay is offline")
    client = configure() if ai else None
    layout = plan(template) if template else None
    flow = None
    if layout or client or replay:
        store, flow = analyze_flow(
            repo, parent_cache=parent_cache, maven_profile=maven_profile
        )
    else:
        store = analyze(repo, parent_cache=parent_cache, maven_profile=maven_profile)
    audit, files = generate(store)
    features = any(key == "features" for _, key, _ in fields(layout))
    if replay or reuse_selection:
        plan_data, reply, expected = read_record(replay or reuse_selection)
        audit, selection = choose_features(
            store,
            prepare(store),
            "staged" if features else "rules",
            0,
            replay=plan_data,
        )
        if audit.model_dump() != expected.get("selection"):
            raise ValueError("wrong replay selection")
        request = build_request(repo, store, flow, layout, audit, selection.selected)
        preview, files = describe(store, flow, layout, audit, request, reply)
        if preview.rejected or any(
            expected.get(key) != preview.model_dump()[key]
            for key in ("template_id", "template_version", "slots", "proposal")
        ):
            raise ValueError("invalid saved proposal")
    if replay:
        preview.method = "replay"
        preview.plan = selection.model_dump()
        return persist(
            destination(repo, output), store, flow, preview, files, description_calls=0
        )
    directory = destination(repo, output)
    if client:
        audit, selection, info = select(
            store,
            client,
            features=features,
            replay=plan_data if reuse_selection else None,
        )
        request = build_request(repo, store, flow, layout, audit, selection.selected)
        prior = len(client.errors)
        reply, calls, issues = request_descriptions(client, request, selection)
        preview, files = describe(store, flow, layout, audit, request, reply)
        accepted = len(preview.proposal["descriptions"])
        reasons = client.errors[prior:] + [r["reason"] for r in preview.rejected]
        if issues:
            failure = issues[0]["reason"]
            status = (
                failure
                if failure in {"timeout", "connection_error", "budget_exhausted"}
                else "rejected"
            )
            if failure not in reasons:
                reasons.append(failure)
        elif not calls:
            status = "skipped"
        elif not accepted:
            status = "rejected"
            if not preview.rejected:
                reasons.append("empty_proposal")
        else:
            status = "partial" if preview.rejected else "accepted"
        info["descriptions"] = stage(
            status, calls, accepted, reasons, bool(calls and client.retryable)
        )
        preview.method = "direct"
        preview.ai = {**info, "description_calls": calls}
        preview.plan = selection.model_dump()
        preview.rejected.extend(issues)
        return persist(
            directory,
            store,
            flow,
            preview,
            files,
            ai=info,
            description_calls=calls,
            generation="generated",
            publication="not_evaluated",
        )
    if layout:
        audit, files = custom(store, audit, layout, passages(store, flow))
    return persist(directory, store, flow, audit, files)
