"""Generate a new, private bundle for a single local source tree."""

import tempfile
from pathlib import Path

from .analysis import analyze
from .generation import generate, save
from .generation.templates import custom, plan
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


def run(repo: Path, output: Path | None, *, template: Path | None = None) -> dict:
    store = analyze(repo)
    audit, files = generate(store)
    extra = {}
    if template is not None:
        audit, files = custom(store, audit, plan(template))
        extra = {"preview": True, "slots": [s.model_dump() for s in audit.slots]}
    directory = destination(repo, output)
    save(directory, audit, files, store)
    return {
        **extra,
        "readme": str(directory / "README.md"),
        "missing": audit.missing,
        "unresolved": len(store.unresolved),
    }
