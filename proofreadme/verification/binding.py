"""Check the trusted acquisition and CI records against a fresh source scan."""

import hashlib
from collections import Counter
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field

from ..analysis.evidence import (
    EXTRACTOR_VERSIONS,
    Collector,
    EvidenceStore,
    Execution,
    digest,
)
from ..analysis.java import extract_java
from ..analysis.maven import extract_maven
from ..analysis.scanner import Snapshot
from ..generation.contract import Audit
from ..locations import Locations
from ..managed import Managed
from ..maven_locations import source_location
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


class BoundAudit(Audit):
    policy_version: Literal["rules-3"]
    context_digest: Digest


class Context(Record):
    """Supplied outside the source tree. No implicit default for an absent run."""

    target: Target
    source: Target
    execution: Run | None
    managed: Managed | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    def bind(self, audit: Audit) -> BoundAudit:
        return BoundAudit(
            **audit.model_dump(), context_digest=digest(self.model_dump())
        )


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
        or store.maven_profile != snapshot.maven_profile
        or (store.maven_profile is not None and target.profile != store.maven_profile)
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
    refs = {e.id: e for e in store.evidence}
    if (
        store.snapshot != snapshot.id
        or store.directories != snapshot.directories
        or store.files != list(snapshot.files.values())
        or store.wrappers != sorted(snapshot.wrappers)
        or store.maven_overrides != sorted(snapshot.maven_overrides)
        or store.source_snapshot != snapshot.source_snapshot
        or not snapshot.parents_match()
        or store.maven_profile != snapshot.maven_profile
        or store.external_boms != list(snapshot.external_boms.values())
        or store.external_parents != list(snapshot.external_parents.values())
        or {f.evidence_id for f in store.facts} != refs.keys()
    ):
        return False
    # Physical symbols alone cannot prove inherited values, scopes or omissions.
    replay = Collector(store.repository, snapshot.id, snapshot.issues)
    _, dependencies = extract_maven(snapshot, replay)
    if (
        sorted(replay.lifecycles, key=lambda plan: plan.module) != store.lifecycles
        or sorted(replay.profile_modules) != store.profile_modules
        or replay.dependency_origins != store.dependency_origins
        or replay.diagnostics(snapshot.files) != store.maven_diagnostics
    ):
        return False
    required = Counter((i.file, i.line, i.reason) for i in replay.issues)
    if not required <= Counter((i.file, i.line, i.reason) for i in store.unresolved):
        return False
    maven = {key: ref for key, ref in refs.items() if ref.extractor == "maven"}
    if replay.evidence != maven or replay.facts != {
        f.id: f for f in store.facts if f.evidence_id in maven
    }:
        return False
    # Replay even absent clues. A matching line number cannot prove a call,
    # a value transfer or an annotation, and omissions must also be detected.
    extract_java(snapshot, replay, dependencies)

    # A symbol can occur on multiple overloads. Only the annotated declaration
    # is the source for a particular HTTP mapping.
    def endpoints(facts, evidence):
        return {
            f.id: (f, evidence[f.evidence_id])
            for f in facts
            if f.fact_type == "endpoint"
        }

    if (
        replay.sorted_settings() != store.settings
        or endpoints(replay.facts.values(), replay.evidence)
        != endpoints(store.facts, refs)
        or replay.sorted_entries() != store.entries
        or replay.method_sites != store.method_sites
        or replay.signature_records != store.signature_records
        or replay.java_jobs != store.java_jobs
        or replay.java_titles != store.java_titles
        or replay.public_members != store.public_members
        or replay.io_calls != store.io_calls
        or {e.id: e for e in store.evidence if e.main_flow}
        != {e.id: e for e in replay.evidence.values() if e.main_flow}
    ):
        return False
    if store.batch_links or any(f.relation == "declares_job_bean" for f in store.facts):
        from ..analysis.batch_store import collect_flow

        data = collect_flow(snapshot, store)
        if store.batch_links != ([] if data.unresolved else data.facts):
            return False
    positions = Locations(snapshot)
    expected = {}
    sources = {}
    for module, project in positions.projects.items():
        if origin := source_location(project):
            sources[module] = origin
        expected[module, "project"] = ("maven_project", project.gav, "Maven")
        if project.parent:
            external = project.parent.source.file in snapshot.parent_contents
            expected[module, "parent"] = (
                "inherits_external" if external else "inherits",
                project.parent.gav if external else project.parent.source.module,
                None,
            )
    for fact in store.facts:
        ref = refs[fact.evidence_id]
        if not positions.contains(fact, ref):
            return False
        if ref.extractor == "java" and fact.usage != snapshot.files[ref.file].usage:
            return False
        if fact.fact_type == "source_directory" and (
            ref.extractor != "maven"
            or ref.version != EXTRACTOR_VERSIONS["maven"]
            or ref.symbol != "sourceDirectory"
            or ref.line is not None
            or ref.technology is not None
            or fact.usage != "build"
            or fact.scope is not None
            or fact.subject != fact.module
            or fact.relation != "java_sources"
            or (ref.file, fact.object) != sources.pop(fact.module, None)
        ):
            return False
        if fact.fact_type in {"project", "parent"} and (
            ref.extractor != "maven"
            or ref.version != EXTRACTOR_VERSIONS["maven"]
            or fact.subject != fact.module
            or fact.usage != positions.projects[fact.module].source.usage
            or fact.scope is not None
            or (fact.relation, fact.object, ref.technology)
            != expected.pop((fact.module, fact.fact_type), None)
        ):
            return False
    return not expected and not sources
