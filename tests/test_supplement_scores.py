"""Check independent group-level effects of the post-selection exchanges."""

from types import SimpleNamespace

import pytest

from tools.feature_scores import (
    hybrid_comparison,
    protection,
    stages,
    supplement,
    supplement_summary,
)


def exchange(target, removed=None):
    return SimpleNamespace(
        target=target,
        added=target if removed else None,
        removed=removed,
        reason="baseline",
        basis="route_variant" if removed else "blocked",
    )


CATALOG = SimpleNamespace(candidates=[SimpleNamespace(fact_id=i) for i in range(1, 9)])
GROUPS = {1: "add", 2: "old", 3: "shared", 4: "shared", 5: "new", 6: "add"}


def selection(changes, initial, final):
    return SimpleNamespace(
        protected=[SimpleNamespace(id=1, reason="job")],
        changes=changes,
        fallback=None,
        selected=final,
        levels=[initial, final] if initial != final else [initial],
    )


def test_supplement_uses_the_before_and_after_group_sets():
    plan = selection([exchange(1, 3), exchange(5, 2)], [2, 3, 4, 6, 7], [1, 4, 5, 6, 7])
    result = supplement(CATALOG, plan, GROUPS)
    assert result["gained"] == ["new"] and result["lost"] == ["old"]
    assert result["changes"][0]["target_group"] == "add"
    assert result["changes"][0]["removed_group"] == "shared"
    assert result["changes"][0]["basis"] == "route_variant"
    levels = stages(CATALOG, plan, GROUPS, 4, ["add", "new", "shared"])
    assert [r["stage"] for r in levels] == ["input", "round_1", "supplement"]
    assert levels[-1]["retained"] == [3, 4]


def test_blocked_target_only_counted_as_an_attempt():
    ids = [2, 3, 4, 5, 7]
    plan = selection([exchange(1)], ids, ids)
    assert protection(CATALOG, plan, GROUPS)["slots"] == []
    result = supplement(CATALOG, plan, GROUPS)
    assert result["changes"][0]["basis"] == "blocked"
    assert result["gained"] == result["lost"] == []
    assert len(stages(CATALOG, plan, GROUPS, 4, ["new", "old", "shared"])) == 2
    plan.changes[0].reason = "unique_job"
    with pytest.raises(ValueError):
        protection(CATALOG, plan, GROUPS)
    plan.changes.clear()
    with pytest.raises(ValueError):
        protection(CATALOG, plan, GROUPS)


@pytest.mark.parametrize("target, removed", [(0, 2), (1, 7), (5, 2), (6, 2), (1, None)])
def test_unexplained_exchange_cannot_be_credited(target, removed):
    plan = selection([exchange(target, removed)], [2, 3, 4, 5, 6], [1, 3, 4, 5, 6])
    with pytest.raises(ValueError):
        supplement(CATALOG, plan, GROUPS)


def comparison(*, oss=False):
    # D1 protects an extra feature but loses the primary one selected by C.
    def item(primary, extra):
        def trial():
            row = {
                "selected": [1, 2, 3, 4, 5],
                "covered": primary + extra,
                "protection": {
                    "slots": [{"group": x} for x in extra],
                    "fallback": None,
                },
                "supplement": {"changes": [], "gained": [], "lost": []},
            }
            if not oss:
                row["primary_covered"] = primary
                row["primary_missing"] = []
            return {
                "results": {"batch": row},
                "cases": {"batch": {}},
                "summary": {
                    "unscored": 0,
                    "errors": [0, 40],
                    "unchecked": 0,
                    "untraced": 0,
                    "coverage": [10, 13] if oss else [25, 30],
                    "primary": [18, 20],
                },
            }

        return {
            "trials": [trial() for _ in range(3)],
            "provider_check": "ok",
            "totals": {"planned": 3, "elapsed_seconds": 3},
            "stable_without_failure": 5 if oss else 10,
            "checks": {"comparable": True},
            "replayed": [True] * 3,
        }

    return {
        "rules": item([], ["saved"]),
        "staged": item(["core"], []),
        "protect_one": item([], ["saved"]),
        "supplement": item(["core"], ["saved"]),
    }


def test_pairwise_losses_use_same_seed_and_case_even_when_total_is_high():
    report = comparison()
    item = report["supplement"]
    row = item["trials"][1]["results"]["batch"]
    row.update(covered=["other"], primary_covered=["other"])
    hybrid_comparison(item, report, oss=False)
    trial = item["trials"][1]
    assert trial["vs_staged"]["batch"]["lost_primary"] == ["core"]
    assert trial["vs_staged"]["batch"]["gained_primary"] == ["other"]
    assert trial["vs_protect_one"]["batch"]["lost"] == ["saved"]
    assert item["goals"]["coverage"] and item["goals"]["primary"]
    assert not item["goals"]["retain_recovered"]
    assert not item["goals"]["retain_d1"]
    assert not item["goals"]["retain_staged_primary"]


def test_every_trial_must_reach_25_and_18_in_the_new_experiment():
    report = comparison()
    item = report["supplement"]
    hybrid_comparison(item, report, oss=False)
    assert all(item["goals"].values())
    item["trials"][2]["summary"].update(coverage=[24, 30], primary=[17, 20])
    hybrid_comparison(item, report, oss=False)
    assert not item["goals"]["coverage"]
    assert not item["goals"]["primary"]


@pytest.mark.parametrize("reference", ["staged", "protect_one"])
def test_missing_control_holds_dependent_goal(reference):
    report = comparison()
    report[reference]["trials"][2]["results"]["batch"]["protection"]["fallback"] = (
        "model_error"
    )
    item = report["supplement"]
    hybrid_comparison(item, report, oss=False)
    assert item["trials"][2]["vs_" + reference]["batch"] is None
    assert item["goals"]["retain_recovered"] is None
    assert (item["goals"]["retain_staged_primary"] is None) == (reference == "staged")
    assert (item["goals"]["retain_d1"] is None) == (reference == "protect_one")


def test_oss_batch_credit_requires_both_representatives():
    report = comparison(oss=True)
    item = report["supplement"]
    for trial in item["trials"]:
        trial["results"]["batch"]["coverage"] = [2, 2]
    hybrid_comparison(item, report, oss=True)
    assert item["goals"]["batch"]
    item["trials"][0]["results"]["batch"]["coverage"] = [1, 2]
    hybrid_comparison(item, report, oss=True)
    assert not item["goals"]["batch"]


def test_missing_or_changed_control_invalidates_dependent_statistics_only():
    report = comparison()
    item = report["supplement"]
    report["protect_one"]["provider_check"] = "changed"
    hybrid_comparison(item, report, oss=False)
    assert item["goals"]["retain_d1"] is None
    assert item["goals"]["retain_staged_primary"]
    assert item["goals"]["retain_recovered"] is None
    report["protect_one"]["provider_check"] = "ok"
    report["staged"]["trials"][0]["cases"]["batch"] = None
    hybrid_comparison(item, report, oss=False)
    assert item["goals"]["retain_d1"]
    assert item["goals"]["retain_staged_primary"] is None
    assert item["goals"]["retain_recovered"] is None
    assert item["trials"][0]["d1_recoveries"]["batch"] is None
    assert item["trials"][1]["d1_recoveries"]["batch"] == {
        "groups": ["saved"],
        "lost": [],
    }


def test_control_replay_mismatch_holds_the_affected_seed():
    report = comparison()
    item = report["supplement"]
    report["staged"]["replayed"][1] = False
    hybrid_comparison(item, report, oss=False)
    assert item["trials"][1]["vs_staged"]["batch"] is None
    assert item["trials"][0]["vs_staged"]["batch"] is not None
    assert item["goals"]["retain_staged_primary"] is None


def test_net_primary_changes_exclude_fallbacks_and_failures():
    def row(fallback):
        return {
            "protection": {"fallback": fallback},
            "primary_covered": ["new"],
            "primary_missing": ["old", "other"],
            "supplement": {
                "changes": [{"added": 1}, {"added": None}],
                "gained": ["new"],
                "lost": ["old", "secondary"],
            },
        }

    rows = {
        "valid": row(None),
        "fallback": row("model_error"),
        "bad": {"failure": "error"},
    }
    assert supplement_summary(rows, oss=False) == {
        "changed_cases": 1,
        "exchanges": 1,
        "blocked": 1,
        "gained_groups": 1,
        "lost_groups": 2,
        "gained_primary": 1,
        "lost_primary": 1,
    }


def test_incomparable_synthetic_contract_only_blocks_the_affected_seed():
    report = comparison()
    item = report["supplement"]
    report["staged"]["trials"][1]["comparable"] = False
    report["staged"]["checks"]["comparable"] = False
    hybrid_comparison(item, report, oss=False)
    assert item["trials"][1]["vs_staged"]["batch"] is None
    assert item["trials"][0]["vs_staged"]["batch"] is not None
    assert item["goals"]["retain_staged_primary"] is None
    assert item["goals"]["retain_recovered"] is None
    assert item["goals"]["retain_d1"]


def test_oss_missing_baseline_is_not_measured_as_a_loss():
    report = comparison(oss=True)
    report["rules"]["replayed"][1] = False
    item = report["supplement"]
    for trial in item["trials"]:
        trial["results"]["batch"]["coverage"] = [2, 2]
    hybrid_comparison(item, report, oss=True)
    assert item["trials"][1]["vs_rules"]["batch"] is None
    assert item["goals"]["no_losses"] is None
    assert item["goals"]["batch"] is None
