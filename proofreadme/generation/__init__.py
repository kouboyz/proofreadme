"""Offline README generation from one validated Evidence Store."""

import json
from pathlib import Path

from ..analysis.evidence import EvidenceStore
from .contract import Audit
from .render import render
from .selection import fixed, prepare, select
from .templates import Preview


def generate(store: EvidenceStore) -> tuple[Audit, dict[str, str]]:
    audit = select(store)
    return audit, render(store, audit)


def generate_baseline(store: EvidenceStore) -> tuple[Audit, dict[str, str]]:
    """Replay the frozen rules-1 / ja-1 experiments."""
    audit = fixed(store, prepare(store), baseline=True)
    return audit, render(store, audit)


def json_text(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2) + "\n"


def save(
    directory: Path,
    audit: Audit | Preview,
    files: dict[str, str],
    store: EvidenceStore | None = None,
) -> None:
    """Write a standalone bundle, never replacing an existing file."""
    output = {**files, "audit.json": json_text(audit.model_dump())}
    if store is not None:
        output["evidence.json"] = json_text(store.model_dump())
    if any(
        p.is_symlink()
        for p in [directory, *directory.absolute().parents, directory / "badges"]
    ):
        raise ValueError("unsafe destination")
    pending = {}
    for name, content in output.items():
        path = directory / name
        if path.is_symlink() or (
            path.exists()
            and (not path.is_file() or path.read_bytes() != content.encode())
        ):
            raise ValueError("output conflict")
        if not path.exists():
            pending[path] = content
    for path, content in pending.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(content.encode())
