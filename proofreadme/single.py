"""Generate a new, private bundle for a single local source tree."""

import json
import tempfile
from functools import partial
from pathlib import Path

from .analysis import extract
from .analysis.batch_store import extract_flow
from .analysis.scanner import scan
from .generation import generate, json_text, render, save
from .generation.architecture_choice import choose as choose_architecture
from .generation.descriptions import (
    ALIASES,
    SYSTEM,
    Reply,
    SavedReply,
    build_request,
    fields,
    review,
)
from .generation.flow import passages
from .generation.guidance import preview_audit
from .generation.selection import prepare
from .generation.staged import Plan, choose_features
from .generation.templates import Preview, custom, plan
from .managed import propose, with_examples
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


def request_proposal(client, request, selection, entries, info):
    prior = len(client.errors)
    reply, calls, issues = request_descriptions(client, request, selection)
    errors = client.errors[prior:]
    retryable = client.retryable
    choice = choose_architecture(entries, client, info)
    proposal = SavedReply(**reply.model_dump(), architecture=choice)
    return proposal, calls, issues, errors, retryable


def description_status(errors, retryable, calls, issues, rejected, accepted):
    from .direct import stage

    reasons = errors + [r["reason"] for r in rejected]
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
        if not rejected:
            reasons.append("empty_proposal")
    else:
        status = "partial" if rejected else "accepted"
    return stage(status, calls, accepted, reasons, bool(calls and retryable))


def record_fallback(info, plan, fallback):
    if fallback and not plan.fallback:
        info["selection"].update(status="fallback", accepted=0)
        info["selection"]["reasons"].append("protected_features")
        info["fallback"] = "protected_features"


def preview_order(store, layout, audit, plan, info=None):
    """Replay the same protection as a bound proposal for standard previews."""
    from .verification.ai import protected_order

    if layout:
        return audit, plan
    ids, fallback = protected_order(store, prepare(store), plan)
    if info is not None:
        record_fallback(info, plan, fallback)
    audit = verified_selection(store, None, omit_run=True, order=ids)
    audit.policy_version = "preview-ai-2"
    return audit, plan.model_copy(update={"selected": ids})


def bound_preview(store, ctx):
    from .direct import configure, select
    from .verification.ai import pin, proposal_request, reconstruct

    client = configure()
    _, plan, info = select(store, client)
    _, request, fallback = proposal_request(store, ctx, plan)
    # The fallback order can differ from the old staged prefix.
    selection = plan.model_copy(update={"selected": request["selected"]})
    reply, calls, issues, errors, retryable = request_proposal(
        client, request, selection, store.entries, info
    )
    audit, overrides, rejected = reconstruct(
        store, ctx, plan, reply, filter_rejected=True
    )
    info["descriptions"] = description_status(
        errors, retryable, calls, issues, rejected, len(audit.proposal.descriptions)
    )
    record_fallback(info, plan, fallback)
    files = render(store, audit, replacements=overrides)
    return (
        audit,
        files,
        {
            "preview": True,
            "generation": "generated",
            "publication": "not_evaluated",
            "ai": info,
            "description_calls": calls,
            "ai_digest": pin(audit),
            "rejected": [*rejected, *issues],
        },
    )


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
            SavedReply.model_validate(saved["proposal"]),
            saved,
        )
    except (TypeError, KeyError, RecursionError) as exc:
        raise ValueError("invalid replay") from exc


def describe(store, flow, layout, audit, request, reply):
    overrides, approved, rejected = review(request, reply)
    if isinstance(approved, SavedReply):
        audit = approved.apply_choice([] if layout else store.entries, audit)
    audit = preview_audit(store, audit)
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
            template_version="ai-preview-2"
            if audit.template_version == "ja-2"
            else "ai-preview-1",
            template_id=audit.template_version,
            slots=[],
            selection=audit,
        )
    preview.proposal = approved.model_dump()
    preview.rejected = rejected
    return preview, files


def persist(
    directory, store, flow, audit, files, *, unsafe_names=None, feedback=None, **extra
):
    if unsafe_names:
        extra["unsafe_names"] = unsafe_names
    if isinstance(audit, Preview):
        files["batch.json"] = json_text(flow.model_dump())
        extra.update(
            batch_unresolved=len(flow.unresolved),
            preview=True,
            slots=[s.model_dump() for s in audit.slots],
            rejected=audit.rejected,
        )
    save(directory, audit, files, store)
    if feedback is not None:
        from .feedback import report

        repo, options = feedback
        data = report(store, flow, audit, options, unsafe_names, extra)
        path = destination(repo, None) / "feedback.json"
        with path.open("xb") as stream:
            stream.write(json_text(data).encode())
        extra["feedback"] = str(path)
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
    feedback: bool = False,
) -> dict:
    from .direct import configure, select

    check_parent_cache(
        parent_cache, repo, output, context, template, replay, reuse_selection
    )
    if reuse_selection is not None and (not ai or overlaps(reuse_selection, repo)):
        raise ValueError("selection reuse requires an external audit and AI")
    if (
        parent_cache is not None
        and (output is None or feedback)
        and overlaps(Path("/tmp"), parent_cache)
    ):
        raise ValueError("temporary output inside parent cache")
    finish = persist
    if feedback:
        from .feedback import Options

        options = Options(
            context=context is not None,
            parent_cache=parent_cache is not None,
            maven_profile=maven_profile is not None,
            template=template is not None,
            reuse_selection=reuse_selection is not None,
        )
        finish = partial(persist, feedback=(repo, options))
    if context is not None:
        if reuse_selection or replay or template or overlaps(context, repo):
            raise ValueError(
                "context requires an external record and standard template"
            )
        if output and (overlaps(output, context) or overlaps(context, output)):
            raise ValueError("unsafe output")
        ctx = load_context(context)
        snapshot = scan(repo, parent_cache=parent_cache, maven_profile=maven_profile)
        store = with_examples(
            repo, ctx.managed, extract(snapshot, ctx.target.repository)
        )
        if not matches(ctx, snapshot, store):
            raise ValueError("acquisition mismatch")
        if ai:
            if output is not None and (
                overlaps(output, repo) or overlaps(repo, output) or output.exists()
            ):
                raise ValueError("invalid output")
            audit, files, extra = bound_preview(store, ctx)
        else:
            audit = ctx.bind(
                verified_selection(store, None, omit_run=ctx.execution is None)
            )
            files = render(store, audit)
            extra = {}
        if ctx.managed is not None:
            files, extra["changes"] = propose(repo, ctx.managed, files)
        return finish(
            destination(repo, output),
            store,
            None,
            audit,
            files,
            unsafe_names=snapshot.unsafe_names,
            **extra,
        )

    if ai and replay:
        raise ValueError("replay is offline")
    client = configure() if ai else None
    layout = plan(template) if template else None
    snapshot = scan(repo, parent_cache=parent_cache, maven_profile=maven_profile)
    diagnostics = snapshot.unsafe_names
    if layout or client or replay:
        store, flow = extract_flow(snapshot)
    else:
        store, flow = extract(snapshot), None
    del snapshot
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
        audit, applied = preview_order(store, layout, audit, selection)
        request = build_request(repo, store, flow, layout, audit, applied.selected)
        preview, files = describe(store, flow, layout, audit, request, reply)
        reconstructed = preview.model_dump()
        if preview.rejected or any(
            expected.get(key) != reconstructed[key]
            for key in (
                "template_id",
                "template_version",
                "slots",
                "proposal",
                "selection",
            )
        ):
            raise ValueError("invalid saved proposal")
    if replay:
        preview.method = "replay"
        preview.plan = selection.model_dump()
        return finish(
            destination(repo, output),
            store,
            flow,
            preview,
            files,
            unsafe_names=diagnostics,
            description_calls=0,
        )
    directory = destination(repo, output)
    if client:
        audit, selection, info = select(
            store,
            client,
            features=features,
            replay=plan_data if reuse_selection else None,
        )
        audit, applied = preview_order(store, layout, audit, selection, info)
        request = build_request(repo, store, flow, layout, audit, applied.selected)
        reply, calls, issues, errors, retryable = request_proposal(
            client, request, applied, [] if layout else store.entries, info
        )
        preview, files = describe(store, flow, layout, audit, request, reply)
        info["descriptions"] = description_status(
            errors,
            retryable,
            calls,
            issues,
            preview.rejected,
            len(preview.proposal["descriptions"]),
        )
        preview.method = "direct"
        preview.ai = {**info, "description_calls": calls}
        preview.plan = selection.model_dump()
        preview.rejected.extend(issues)
        return finish(
            directory,
            store,
            flow,
            preview,
            files,
            unsafe_names=diagnostics,
            ai=info,
            description_calls=calls,
            generation="generated",
            publication="not_evaluated",
        )
    if layout:
        audit, files = custom(store, audit, layout, passages(store, flow))
    return finish(directory, store, flow, audit, files, unsafe_names=diagnostics)
