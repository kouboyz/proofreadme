"""Summarize the last source analysis without copying any names or file contents."""

from collections import defaultdict

from ..analysis.evidence import EvidenceStore, Issue, SourceFile


def target_kind(issue: Issue, source: SourceFile | None) -> str:
    if issue.target:
        return issue.target
    if issue.reason in {"ambiguous_import", "unresolved_import_source"}:
        return "java_import"
    if issue.reason == "depth_limit":
        return "directory"
    if source is None:
        return "unknown"
    if source.language == "Java":
        return "java"
    if source.build_tool == "Maven":
        return "maven"
    if source.file.endswith(".xml"):
        return "batch_xml"
    if source.file.endswith("ci.json"):
        return "ci"
    return "file"


def input_diagnostics(store: EvidenceStore) -> list[dict]:
    """Reference the one-based row within the corresponding analyze array."""
    files = {s.file: s for s in store.files}
    groups = defaultdict(list)
    for field, impact, entries in (
        ("unresolved", "unresolved", store.unresolved),
        ("excluded_inputs", "excluded", store.excluded_inputs),
    ):
        for index, issue in enumerate(entries, start=1):
            source = files.get(issue.file)
            usage = issue.usage or (source.usage if source else "unknown")
            key = (issue.reason, target_kind(issue, source), usage, impact)
            groups[key].append(f"{field}-{index}")
    return [
        {
            "reason": reason,
            "target": target,
            "usage": usage,
            "impact": impact,
            "count": len(references),
            "references": references,
        }
        for (reason, target, usage, impact), references in sorted(groups.items())
    ]
