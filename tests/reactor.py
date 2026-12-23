"""Synthetic reactor inputs only. Never issue attestations for real sources."""

import hashlib
from pathlib import Path

from proofreadme.analysis import analyze
from proofreadme.verification import Context

SOURCE = Path("fixtures/analysis/reactor/source")
SECTIONS = ("badges", "overview", "features", "tree", "architecture", "build", "test")


def context(source=SOURCE):
    identity = {
        "repository": "reactor",
        "commit": "1" * 40,
        "profile": "default",
        "environment": "synthetic",
        "snapshot": analyze(source, "reactor").snapshot,
        "modules": [".", "api", "batch", "common"],
    }
    return Context.model_validate(
        {
            "target": identity,
            "source": identity,
            "execution": {
                "target": identity,
                "module": "api",
                "run_id": "web-verify-12",
                "ci_sha256": hashlib.sha256(
                    (source / "ci.json").read_bytes()
                ).hexdigest(),
            },
        }
    )
