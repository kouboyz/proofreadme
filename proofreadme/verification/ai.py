"""Reconstruct a bound standard proposal without invoking a provider."""

import hashlib
from collections import Counter
from typing import Literal

from ..generation import json_text
from ..generation.contract import parameterized_route
from ..generation.descriptions import SavedReply, build_request, review
from ..generation.representative import breadth, dedicated_actions, routes_in
from ..generation.roles import role_phrases
from ..generation.selection import prepare, spread
from ..generation.staged import Plan, choose_features
from .binding import BoundAudit, Digest


class ProposedAudit(BoundAudit):
    policy_version: Literal["verified-ai-2"]
    candidates_digest: Digest
    plan: Plan
    proposal: SavedReply
    selection_fallback: bool


def pin(audit):
    return hashlib.sha256(json_text(audit.model_dump()).encode()).hexdigest()


def loses_detail(store, pool, fixed, selected):
    """Keep at least as many features with source-backed descriptions."""

    def count(features):
        total = 0
        for fact in features:
            ref = pool.evidence[fact.evidence_id]
            if (
                ref.main_flow
                or fact.id in store.io_calls
                or role_phrases(fact, ref, store)
            ):
                total += 1
        return total

    return count(selected) < count(fixed)


def protected_order(store, pool, checked):
    """Evaluate the replayed model choices, retaining the original call log."""
    candidates = pool.candidates
    selected = [candidates[i - 1] for i in checked.selected]
    fixed = spread(candidates, store)
    actions = dedicated_actions(routes_in(candidates))
    fallback = bool(
        checked.fallback
        or loses_detail(store, pool, fixed, selected)
        or Counter(f.fact_type for f in selected) != Counter(f.fact_type for f in fixed)
        or any(
            actual < minimum
            for actual, minimum in zip(
                breadth(store, selected, actions),
                breadth(store, fixed, actions),
                strict=True,
            )
        )
        or (
            any(map(parameterized_route, fixed))
            and not any(map(parameterized_route, selected))
        )
    )
    # Staged selection sorts IDs. Preserve the representative overview when
    # the model chose exactly the same set; IDs are not an editorial ranking.
    if fallback or {f.id for f in selected} == {f.id for f in fixed}:
        selected = fixed
    index = {f.id: i for i, f in enumerate(candidates, 1)}
    ids = [index[f.id] for f in selected]
    return ids, fallback


def proposal_request(store, context, plan):
    """Preserve the protected kinds and at least the static module coverage."""
    from .checks import selection

    pool = prepare(store)
    _, checked = choose_features(store, pool, "staged", 0, replay=plan)
    ids, fallback = protected_order(store, pool, checked)
    audit = context.bind(selection(store, None, context.execution is None, order=ids))
    request = build_request(None, store, None, None, audit, ids)
    return audit, request, fallback


def reconstruct(store, context, plan, reply, *, filter_rejected=False):
    audit, request, fallback = proposal_request(store, context, plan)
    proposal = SavedReply.model_validate(reply.model_dump())
    replacements, approved, rejected = review(request, proposal)
    audit = approved.apply_choice(store.entries, audit)
    if rejected and not filter_rejected:
        raise ValueError("unverified claim")
    result = ProposedAudit(
        **audit.model_dump(exclude={"policy_version"}),
        policy_version="verified-ai-2",
        plan=plan,
        proposal=approved,
        candidates_digest=prepare(store).candidates_digest,
        selection_fallback=fallback,
    )
    return result, {k: v.text for k, v in replacements.items()}, rejected
