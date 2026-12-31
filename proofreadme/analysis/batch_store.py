"""Versioned companion to Evidence Store v1. Never changes its candidate set."""

import re
from pathlib import Path
from typing import Literal

from pydantic import Field

from ..models import Record, require_unique
from . import extract
from .evidence import EvidenceStore, Issue, digest, safe
from .scanner import scan

COMPONENTS = {"input": "reader", "uppercase": "processor", "insert": "writer"}


class BatchFact(Record):
    id: str
    kind: Literal[
        "start",
        "reader",
        "processor",
        "writer",
        "chunk",
        "input",
        "uppercase",
        "insert",
    ]
    module: str
    file: str
    line: int = Field(ge=1)
    bean: str
    values: list[str] = Field(min_length=1)
    step_id: str | None
    job_id: str | None


class BatchStore(Record):
    schema_version: Literal["batch-1"] = "batch-1"
    snapshot: str
    facts: list[BatchFact]
    unresolved: list[Issue]

    def check(self, store: EvidenceStore):
        require_unique([f.id for f in self.facts])
        sources = {s.file: s.module for s in store.files if s.usage == "production"}
        facts = {f.id: f for f in store.facts if f.usage == "production"}
        if self.snapshot != store.snapshot or any(
            i.file not in sources for i in self.unresolved
        ):
            raise ValueError("wrong source")
        for row in self.facts:
            fields = row.model_dump(exclude={"id"})
            if (
                row.id != identity(self.snapshot, fields)
                or sources.get(row.file) != row.module
                or any(
                    not safe(v) or not re.fullmatch(r"[\w.-]+", v)
                    for v in [row.bean, *row.values]
                )
            ):
                raise ValueError("invalid batch evidence")
            for kind, ref, required in (
                ("step", row.step_id, row.kind not in COMPONENTS),
                ("job", row.job_id, row.kind == "start"),
            ):
                target = facts.get(ref)
                if (
                    required != (ref is not None)
                    or required
                    and (
                        not target
                        or target.module != row.module
                        or target.fact_type != kind
                    )
                ):
                    raise ValueError("invalid batch link")


def identity(snapshot, fields):
    return "b_" + digest(["batch-1", snapshot, fields])


def analyze_flow(
    repo: Path, *, parent_cache: Path | None = None, maven_profile: str | None = None
) -> tuple[EvidenceStore, BatchStore]:
    from .batch_flow import collect

    snapshot = scan(repo, parent_cache=parent_cache, maven_profile=maven_profile)
    store = extract(snapshot)
    rows = {}
    issues = []

    def emit(kind, module, file, line, bean, values, step_id=None, job_id=None):
        fields = {
            "kind": kind,
            "module": module,
            "file": file,
            "line": line,
            "bean": bean,
            "values": values,
            "step_id": step_id,
            "job_id": job_id,
        }
        key = identity(store.snapshot, fields)
        rows[key] = BatchFact(id=key, **fields)

    def issue(file, line, reason):
        issues.append(Issue(file=file, line=line, reason=reason))

    collect(snapshot, store, emit, issue)
    data = BatchStore(
        snapshot=store.snapshot,
        facts=[rows[k] for k in sorted(rows)],
        unresolved=sorted(issues, key=lambda i: (i.file, i.line or 0, i.reason)),
    )
    data.check(store)
    return store, data


def verify_flow(
    repo: Path,
    store: EvidenceStore,
    data: BatchStore,
    *,
    parent_cache: Path | None = None,
    maven_profile: str | None = None,
) -> None:
    # A valid digest does not prove the physical declaration or its wiring.
    data.check(store)
    if analyze_flow(repo, parent_cache=parent_cache, maven_profile=maven_profile) != (
        store,
        data,
    ):
        raise ValueError("batch evidence no longer matches the source")
