"""Analyze only a read-only source tree, independently of evaluation data."""

from pathlib import Path

from .evidence import Collector, EvidenceStore, safe
from .java import extract_java
from .maven import extract_maven
from .records import batch_xml, ci, identifier
from .scanner import Snapshot, scan


def extract(snapshot: Snapshot, repository: str = "local") -> EvidenceStore:
    if not identifier(repository) or not safe(repository):
        raise ValueError("invalid repository label")
    if not snapshot.parents_match():
        raise ValueError("invalid external inputs")
    out = Collector(repository, snapshot.id, snapshot.issues)
    modules = {src.module for src in snapshot.files.values()}
    projects, dependencies = extract_maven(snapshot, out)
    extract_java(snapshot, out, dependencies)
    active = {
        f.module for f in snapshot.files.values() if f.usage in {"build", "production"}
    }
    root_artifact = projects.get(".", "" if "pom.xml" in snapshot.files else None)
    for path, content in snapshot.contents.items():
        src = snapshot.files[path]
        if Path(path).name == "ci.json":
            ci(src, content, out, active, root_artifact)
        elif path.endswith(".xml") and src.build_tool is None:
            batch_xml(src, content, out)
    facts = sorted(out.facts.values(), key=lambda f: f.id)
    evidence = sorted(out.evidence.values(), key=lambda e: e.id)
    store = EvidenceStore(
        repository=repository,
        snapshot=snapshot.id,
        source_snapshot=snapshot.source_snapshot,
        directories=snapshot.directories,
        modules=sorted(modules),
        files=[src.model_copy() for src in snapshot.files.values()],
        external_parents=[
            link.model_copy(deep=True) for link in snapshot.external_parents.values()
        ],
        external_boms=[
            b.model_copy(deep=True) for b in snapshot.external_boms.values()
        ],
        maven_profile=snapshot.maven_profile,
        dependency_origins=out.dependency_origins,
        maven_diagnostics=out.diagnostics(snapshot.files),
        facts=facts,
        evidence=evidence,
        settings=out.sorted_settings(),
        entries=out.sorted_entries(),
        signature_records=out.signature_records,
        java_jobs=out.java_jobs,
        java_titles=out.java_titles,
        public_members=out.public_members,
        io_calls=out.io_calls,
        method_sites=out.method_sites,
        lifecycles=sorted(out.lifecycles, key=lambda plan: plan.module),
        profile_modules=sorted(out.profile_modules),
        wrappers=sorted(snapshot.wrappers),
        maven_overrides=sorted(snapshot.maven_overrides),
        excluded_inputs=snapshot.excluded_inputs,
        unresolved=sorted(out.issues, key=lambda i: (i.file, i.line or 0, i.reason)),
    )
    if any(f.relation == "declares_job_bean" for f in facts):
        from .batch_store import collect_flow

        batch = collect_flow(snapshot, store)
        if not batch.unresolved:
            store = store.model_copy(update={"batch_links": batch.facts})
    return store


def analyze(
    repo: Path,
    repository: str = "local",
    *,
    parent_cache: Path | None = None,
    maven_profile: str | None = None,
) -> EvidenceStore:
    return extract(
        scan(repo, parent_cache=parent_cache, maven_profile=maven_profile), repository
    )
