"""Aggregate analysis findings without exporting source identities."""

from collections import Counter, defaultdict
from typing import get_args

from .analysis.batch_store import BatchStore
from .analysis.evidence import EvidenceStore, InputTarget, Issue, SourceFile, Usage
from .verification.diagnostics import target_kind

# Issue.reason is free text. Keep the vocabulary closed even for future extractors.
_REASONS = {
    "ambiguous_batch_method",
    "ambiguous_import",
    "changed_file",
    "ci_goal_mismatch",
    "ci_module_mismatch",
    "command_without_run",
    "depth_limit",
    "excluded_java_dependency",
    "invalid_batch_xml",
    "invalid_ci",
    "invalid_encoding",
    "invalid_java",
    "invalid_job",
    "invalid_pom",
    "invalid_step",
    "profiles_not_evaluated",
    "size_limit",
    "symlink",
    "unknown_maven_profile",
    "unknown_module_target",
    "unreadable",
    "unresolved_annotation",
    "unresolved_batch_builder",
    "unresolved_batch_chunk",
    "unresolved_batch_input",
    "unresolved_batch_insert",
    "unresolved_batch_processor",
    "unresolved_batch_reader",
    "unresolved_batch_start",
    "unresolved_batch_uppercase",
    "unresolved_batch_writer",
    "unresolved_bom_import",
    "unresolved_dependency",
    "unresolved_endpoint",
    "unresolved_import_source",
    "unresolved_java_version",
    "unresolved_main_input",
    "unresolved_main_output",
    "unresolved_main_source",
    "unresolved_management",
    "unresolved_module",
    "unresolved_module_dependency",
    "unresolved_parent",
    "unresolved_source_directory",
    "unresolved_test_source",
    "unsafe_ci",
    "unsafe_file",
    "unsafe_name",
    "unsafe_value",
    "unsupported_ci_location",
    "unsupported_parent_dependencies",
}
_LIFECYCLE_REASONS = {
    "unresolved_profile",
    "unsupported_build",
    "unresolved_tests",
    "skipped",
}
_INPUT_TARGETS = frozenset(get_args(InputTarget))
_TARGETS = _INPUT_TARGETS | {"java_import", "maven", "batch_xml", "ci"}
_USAGES = {*get_args(Usage), "excluded"}
_NAME_REASONS = {
    "characters",
    "credential_marker",
    "long_sequence",
    "path_limit",
    "token_marker",
}


def _issues(issues: list[Issue], files: dict[str, SourceFile]) -> dict:
    counts = Counter()
    modules = defaultdict(set)
    for issue in issues:
        source = files.get(issue.file)
        target = target_kind(issue, source)
        usage = issue.usage or (source.usage if source else "unknown")
        key = (
            issue.reason if issue.reason in _REASONS else "other",
            target if target in _TARGETS else "other",
            usage if usage in _USAGES else "other",
        )
        counts[key] += 1
        # A blocked name can point to a parent directory only. Do not infer its owner.
        modules[key].add(source.module if source else None)

    return {
        "count": len(issues),
        "groups": [
            {
                "reason": key[0],
                "target": key[1],
                "usage": key[2],
                "count": count,
                "affected_modules": None if None in modules[key] else len(modules[key]),
            }
            for key, count in sorted(counts.items())
        ],
    }


def _names(unsafe_names: dict[str, dict[str, int]] | None) -> dict | None:
    if not isinstance(unsafe_names, dict):
        return None
    groups = defaultdict(Counter)
    for target, reasons in unsafe_names.items():
        if not isinstance(reasons, dict):
            return None
        group = groups[target if target in _INPUT_TARGETS else "other"]
        for reason, count in reasons.items():
            if type(count) is not int or count < 0:
                return None
            group[reason if reason in _NAME_REASONS else "other"] += count
    return {
        target: dict(sorted(counts.items()))
        for target, counts in sorted(groups.items())
    }


def analysis_feedback(
    store: EvidenceStore,
    flow: BatchStore | None,
    unsafe_names: dict[str, dict[str, int]] | None,
) -> dict:
    """Use null for unavailable diagnostics and zero counts for measured absence."""
    files = {source.file: source for source in store.files}
    return {
        "modules": len(store.modules),
        "lifecycle_reasons": dict(
            Counter(
                row.reason if row.reason in _LIFECYCLE_REASONS else "other"
                for row in store.lifecycles
                if row.reason
            )
        ),
        "unresolved": _issues(store.unresolved, files),
        "excluded_inputs": _issues(store.excluded_inputs, files),
        "unsafe_names": _names(unsafe_names),
        "batch_unresolved": _issues(flow.unresolved, files) if flow else None,
    }
