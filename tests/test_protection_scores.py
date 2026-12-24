"""Hand-scored pairs and missing controls for the hybrid experiments."""

from types import SimpleNamespace

import pytest

from tools.feature_scores import compare, hybrid_comparison, protection


def protected(ids, *, fallback=None):
    catalog = SimpleNamespace(
        candidates=[SimpleNamespace(fact_id=f"fact-{i}") for i in range(1, 8)]
    )
    plan = SimpleNamespace(
        protected=[SimpleNamespace(id=i, reason="example") for i in ids],
        fallback=fallback,
        selected=[1, 2, 3, 4, 5],
    )
    groups = {"fact-1": "shared", "fact-2": "shared", "fact-4": "base"}
    return protection(catalog, plan, groups)


def test_binding_uses_one_based_catalog_and_disallows_vanished_protections():
    assert protected([4, 3]) == {
        "slots": [
            {"id": 4, "reason": "example", "group": "base"},
            {"id": 3, "reason": "example", "group": None},
        ],
        "fallback": None,
    }
    with pytest.raises(ValueError):
        protected([6])
    assert protected([6], fallback="model_error")["fallback"] == "model_error"


def comparison(*, failure=False, fallback=False, provider="ok"):
    def sample(total):
        return {
            "coverage": [min(total, 2), total],
            "extraction": [total, total],
            "covered": ["base", "shared"][:total],
            "errors": [0, 5],
            "untraced": 0,
            "unchecked": 0,
            "unresolved": 1,
            "publication": {"decision": "REJECT"},
            "expectation_digest": "frozen",
            "selected": [1, 2, 3, 4, 5],
            "protection": protected([]),
        }

    methods = ["rules", "diverse", "staged", "protect_one", "protect_two"]
    counts = {"rest": 1, "batch": 2, "json": 3, "jsoup": 3, "guava": 4}
    results = {
        method: [{key: sample(n) for key, n in counts.items()} for _ in range(3)]
        for method in methods
    }
    for index, rows in enumerate(results["protect_two"]):
        rows["json"]["protection"] = protected([1, 2])
        rows["jsoup"]["protection"] = protected([4, 3])
        rows["guava"].update(
            coverage=[3, 4],
            covered=["base", "extra", "shared"],
            selected=[1, 2, 3, 4, 6],
        )
        if index != 1:
            results["staged"][index]["json"].update(
                selected=[3, 4, 5, 6, 7], covered=["base", "new"]
            )
    if failure:
        results["staged"][0]["json"] = {"failure": "input_error"}
        results["staged"][1]["jsoup"]["expectation_digest"] = "changed"
    if fallback:
        results["protect_two"][0]["json"]["protection"] = protected(
            [1, 2], fallback="retry_limit"
        )

    def measurement(key, row):
        failed = bool(row.get("protection", {}).get("fallback"))
        return {
            "case_id": key,
            "elapsed_ns": 1,
            "model_calls": 0,
            "retries": 0,
            "initial_failures": 0,
            "final_failures": int(failed),
            "fallbacks": int(failed),
            "final_failure": failed,
            "prompt_tokens": 0,
            "output_tokens": 0,
        }

    logs = {
        method: [[measurement(k, r) for k, r in rows.items()] for rows in batches]
        for method, batches in results.items()
    }
    replayed = {method: [True] * 3 for method in methods}
    return compare({}, results, logs, replayed, provider, True)


def test_pair_each_seed_and_count_groups_once_without_weakening_old_threshold():
    report = comparison()
    item = report["protect_two"]
    first, second, _ = item["trials"]
    assert first["vs_rules"]["guava"]["gained"] == ["extra"]
    assert first["vs_staged"]["json"] == {
        "lost": ["new"],
        "gained": ["shared"],
        "lost_ids": [6, 7],
        "gained_ids": [1, 2],
    }
    assert first["protection"] == {
        "applied_cases": 2,
        "slots": 4,
        "credited_groups": 2,
        "gained_over_staged": 1,
        "uncredited_slots": 1,
        "fallback_cases": 0,
    }
    assert second["protection"]["gained_over_staged"] == 0
    assert report["staged"]["checks"]["coverage_goal"]
    assert not report["staged"]["goals"]["coverage"]
    assert not report["staged"]["goals"]["stable"]
    assert all(item["goals"].values())
    assert item["totals"]["cost_yen"] is None
    assert not item["eligible"]


def test_missing_or_changed_reference_never_counts_as_an_improvement():
    report = comparison(failure=True)
    first, second, _ = report["protect_two"]["trials"]
    assert first["vs_staged"]["json"] is None
    assert second["vs_staged"]["jsoup"] is None
    assert first["protection"]["gained_over_staged"] is None
    assert report["staged"]["totals"]["unscored"] == 1
    assert not report["staged"]["checks"]["comparable"]


def test_abandoned_protections_get_no_credit():
    report = comparison(fallback=True)
    stats = report["protect_two"]["trials"][0]["protection"]
    assert stats["applied_cases"] == stats["fallback_cases"] == 1
    assert stats["credited_groups"] == 1 and stats["gained_over_staged"] == 0
    assert not report["protect_two"]["checks"]["accuracy"]
    assert report["protect_two"]["stable_cases"] == 5
    assert not report["protect_two"]["goals"]["stable"]
    assert report["protect_two"]["trials"][0]["vs_staged"]["json"] is None


def test_changed_provider_prevents_credit_for_gains_and_goals():
    report = comparison(provider="changed")
    for method in ("staged", "protect_one", "protect_two"):
        assert report[method]["goals"]["coverage"] is None
        assert not report[method]["checks"]["comparable"]
        assert report[method]["provider_check"] == "changed"
    assert report["rules"]["trials"][0]["vs_staged"]["json"] is None
    first = report["protect_two"]["trials"][0]
    assert first["vs_rules"]["json"] is None
    assert first["protection"]["gained_over_staged"] is None


@pytest.mark.parametrize(
    ("required", "primary", "coverage_met", "primary_met"),
    [(23, 18, True, True), (22, 18, False, True), (23, 17, True, False)],
)
def test_synthetic_goals_require_every_seed(
    required, primary, coverage_met, primary_met
):
    report = comparison()
    item = report["protect_two"]
    for trial in item["trials"]:
        trial["summary"].update(coverage=[25, 30], primary=[20, 20])
    item["trials"][1]["summary"].update(coverage=[required, 30], primary=[primary, 20])
    hybrid_comparison(item, report, oss=False)
    assert item["goals"]["coverage"] is coverage_met
    assert item["goals"]["primary"] is primary_met
