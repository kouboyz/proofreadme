"""Local, opt-in feedback for one generation. Never an input to verification."""

import re
from collections import Counter
from dataclasses import asdict, dataclass

from .analysis.evidence import EvidenceStore
from .feedback_analysis import analysis_feedback
from .feedback_commands import command_feedback
from .feedback_stages import ai_feedback
from .generation import Audit, Preview
from .generation.contract import FEATURE_LIMIT, FEATURES
from .generation.selection import prepare
from .updates import VERSION, installed_version


@dataclass(frozen=True)
class Options:
    context: bool
    parent_cache: bool
    maven_profile: bool
    template: bool
    reuse_selection: bool


def _rendered(audit: Audit | Preview, section: str) -> bool:
    if not isinstance(audit, Preview) or audit.template_version != "markdown-1":
        return True
    # A missing execution can still leave guidance in the inserted section.
    # An AI-only alias such as 機能一覧 can instead contain just 未確認.
    statuses = {"filled"} if section == "features" else {"filled", "missing"}
    return any(s.target == section and s.status in statuses for s in audit.slots)


def _features(store: EvidenceStore, audit: Audit, rendered: bool) -> dict:
    pool = prepare(store)
    candidates = {f.id for f in pool.candidates}
    selected = {c.fact_id: i for i, c in enumerate(audit.sections.features, 1)}
    reasons = {e.fact_id: e.reason for e in (*pool.excluded, *audit.excluded)}
    filtered, omissions = Counter(), Counter()
    items = []
    shown_modules = set()
    # Refer to the local evidence array by ordinal, never by hashes of source data.
    for i, fact in enumerate(store.facts, 1):
        if fact.fact_type not in FEATURES:
            continue
        item = {"ref": f"F{i}", "kind": fact.fact_type}
        if fact.id in selected:
            item["position"] = selected[fact.id]
            if rendered:
                shown_modules.add(fact.module)
            else:
                item["reason"] = "template"
                omissions["template"] += 1
        elif fact.id in candidates:
            reason = reasons.get(fact.id, "not_selected")
            item["reason"] = reason if reason == "feature_limit" else "not_selected"
            omissions[item["reason"]] += 1
        else:
            item["reason"] = reasons[fact.id]
            filtered[item["reason"]] += 1
        items.append(item)
    return {
        "limit": FEATURE_LIMIT,
        "detected": len(items),
        "filtered": dict(filtered),
        "eligible": len(candidates),
        "selected": len(selected),
        "shown": len(selected) if rendered else 0,
        "omissions": dict(omissions),
        "modules": {
            "eligible": len({f.module for f in pool.candidates}),
            "shown": len(shown_modules),
        },
        "items": items,
    }


def report(store, flow, audit, options: Options, unsafe_names, info: dict) -> dict:
    selection = audit.selection if isinstance(audit, Preview) else audit
    version = installed_version()
    commands = command_feedback(store, selection)
    for key, section in commands.items():
        section["rendered"] = _rendered(audit, key)
    return {
        "schema": "feedback-1",
        "version": version if re.fullmatch(VERSION, version) else "development",
        "options": {**asdict(options), "managed": "changes" in info},
        "policy": selection.policy_version,
        "analysis": analysis_feedback(store, flow, unsafe_names),
        "features": _features(store, selection, _rendered(audit, "features")),
        "architecture": {
            "entries": len(store.entries),
            "calls": sum(len(e.calls) for e in store.entries),
            "transfers": sum(len(e.transfers) for e in store.entries),
            "module_citations": len(selection.sections.architecture),
            "rendered": _rendered(audit, "architecture"),
        },
        "commands": commands,
        "ai": ai_feedback(audit, {**info, "reuse_selection": options.reuse_selection}),
        "missing": selection.missing,
        "publication": "not_evaluated",
        "incorrect_claims": None,
        "feature_recall": None,
    }
