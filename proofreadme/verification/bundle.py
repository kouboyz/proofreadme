"""Read a dedicated output directory without traversing arbitrary subtrees."""

import json
import re
from pathlib import Path

from ..analysis.evidence import EvidenceStore
from ..generation.ai import SelectionAudit
from ..generation.contract import Audit
from ..models import unique_keys
from .binding import BoundAudit

LIMIT = 16 * 1024 * 1024


def read_bundle(root: Path, store: EvidenceStore) -> tuple[Audit, dict[str, str]]:
    if any(p.is_symlink() for p in (root, *root.absolute().parents)):
        raise ValueError("unsafe directory")
    files = {}
    remaining = LIMIT

    def read(directory: Path) -> None:
        nonlocal remaining
        for path in directory.iterdir():
            name = path.relative_to(root).as_posix()
            if path.is_symlink():
                raise ValueError("unsafe link")
            if name == "badges" and path.is_dir():
                read(path)
                continue
            if name not in {
                "README.md",
                "audit.json",
                "evidence.json",
            } and not re.fullmatch(r"badges/[a-z0-9-]+\.svg", name):
                raise ValueError("unexpected file")
            info = path.stat()
            remaining -= info.st_size
            if (
                not path.is_file()
                or info.st_nlink != 1
                or remaining < 0
                or len(files) >= 64
            ):
                raise ValueError("unsafe file")
            files[name] = path.read_bytes().decode()

    read(root)
    if "evidence.json" in files:
        evidence = json.loads(files.pop("evidence.json"), object_pairs_hook=unique_keys)
        if EvidenceStore.model_validate(evidence) != store:
            raise ValueError("stale evidence")
    raw = json.loads(files.pop("audit.json", ""), object_pairs_hook=unique_keys)
    # Decode the supplied shape only. The caller sets the required contract.
    kind = Audit
    if isinstance(raw, dict):
        if "context_digest" in raw:
            kind = BoundAudit
        elif raw.get("policy_version") == "ai-1":
            kind = SelectionAudit
    return kind.model_validate(raw), files
