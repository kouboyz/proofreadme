"""Generate a new, private bundle for a single local source tree."""

import tempfile
from pathlib import Path

from .analysis import analyze
from .analysis.batch_store import analyze_flow
from .generation import generate, json_text, render, save
from .generation.flow import passages
from .generation.templates import Preview, custom, plan
from .paths import overlaps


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


def run(
    repo: Path, output: Path | None, *, template: Path | None = None, ai: bool = False
) -> dict:
    from .direct import configure, select

    client = configure() if ai else None
    layout = plan(template) if template else None
    flow = None
    if layout or client:
        store, flow = analyze_flow(repo)
    else:
        store = analyze(repo)
    audit, files = generate(store)
    directory = destination(repo, output)
    extra = {}
    if client:
        features = not layout or any(
            s.status == "ready" and s.target == "features" for s in layout.slots
        )
        audit, selection, info = select(store, client, features=features)
        files = render(store, audit)
        extra["ai"] = info
    if layout:
        audit, files = custom(store, audit, layout, passages(store, flow))
    elif client:
        audit = Preview(
            template_version="ai-preview-1",
            template_id="ja-1",
            slots=[],
            selection=audit,
        )
    if isinstance(audit, Preview):
        files["batch.json"] = json_text(flow.model_dump())
        extra["batch_unresolved"] = len(flow.unresolved)
        if client:
            audit.ai = info
            audit.plan = selection.model_dump()
        extra.update(preview=True, slots=[s.model_dump() for s in audit.slots])
    save(directory, audit, files, store)
    return {
        **extra,
        "readme": str(directory / "README.md"),
        "missing": audit.missing,
        "unresolved": len(store.unresolved) + extra.get("batch_unresolved", 0),
    }
