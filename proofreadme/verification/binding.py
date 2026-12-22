"""Check the trusted acquisition and CI records against a fresh source scan."""

import hashlib
from pathlib import Path
from typing import Annotated

from pydantic import Field

from ..analysis.evidence import EvidenceStore, Execution
from ..analysis.scanner import Snapshot
from ..locations import locations
from ..models import Record
from ..report import InputError, load

Digest = Annotated[str, Field(pattern="^[0-9a-f]{64}$")]
Name = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$")]


class Target(Record):
    repository: Name
    commit: str = Field(pattern="^[0-9a-f]{40}([0-9a-f]{24})?$")
    snapshot: Digest
    modules: list[str]
    profile: Name
    environment: Name


class Run(Record):
    target: Target
    module: str
    run_id: Name
    ci_sha256: Digest


class Context(Record):
    """Supplied outside the source tree. No implicit default for an absent run."""

    target: Target
    source: Target
    execution: Run | None


def load_context(path: Path) -> Context:
    """Read an acquisition record only from a managed regular file."""
    try:
        if (
            any(p.is_symlink() for p in (path, *path.absolute().parents))
            or not path.is_file()
            or path.stat().st_nlink != 1
            or path.stat().st_size > 1 << 20
        ):
            raise InputError("invalid_context")
        return load(path, Context)
    except OSError as exc:
        raise InputError("invalid_context") from exc


def matches(ctx: Context, snapshot: Snapshot, store: EvidenceStore) -> bool:
    target, run = ctx.target, ctx.execution
    if (
        target != ctx.source
        or target.repository != store.repository
        or target.snapshot != snapshot.id
        or store.snapshot != snapshot.id
        or target.modules != store.modules
    ):
        return False
    if run is None:
        return True
    executions = [
        (f.module, f.object) for f in store.facts if isinstance(f.command, Execution)
    ]
    return (
        target == run.target
        and executions == [(run.module, run.run_id)]
        and "ci.json" in snapshot.contents
        and run.ci_sha256
        == hashlib.sha256(snapshot.contents["ci.json"].encode()).hexdigest()
    )


def trace(snapshot: Snapshot, store: EvidenceStore) -> bool:
    positions = {}
    for ref in store.evidence:
        if ref.file not in snapshot.contents:
            return False
        if ref.file not in positions:
            positions[ref.file] = locations(ref.file, snapshot.contents[ref.file])
        if (ref.line, ref.symbol) not in positions[ref.file]:
            return False
    return True
