"""Independent, hand-computed comparisons of the Phase 6n selection methods."""

import pytest

from tools.balance_scores import balance_comparison


def example(suite):
    # Trial totals and case-level pairs are separate inputs to the decision.
    def trial(method, seed):
        def case(groups):
            row = {
                "covered": groups,
                "selected": [1, 2, 3, 4, 5],
                "protection": {"slots": [], "fallback": None},
            }
            if suite in {"holdout", "synthetic"}:
                row["primary_covered"] = ["base"]
            return row

        if suite == "known":
            rows = {
                "tickets": case(["notification", "severity"]),
                "buoys": case(["calibration"]),
            }
            coverage = [18, 19]
        elif suite == "oss":
            rows = {"batch": case(["import-job", "import-step"])}
            rows["batch"]["coverage"] = [2, 2]
            coverage = [10, 13]
        else:
            groups = ["base", "extra"] if method == "update_balance" else ["base"]
            rows = {"first": case(groups.copy()), "second": case(groups.copy())}
            if method == "protect_one":
                rows["first"]["covered"].append("extra")
                rows["first"]["protection"]["slots"].append({"group": "extra"})
            coverage = [27, 30]
        return {
            "seed": seed,
            "results": rows,
            "cases": {key: {} for key in rows},
            "summary": {
                "coverage": coverage,
                "primary": [19, 20],
                "unscored": 0,
                "untraced": 0,
                "unchecked": 0,
                "errors": [0, 20],
            },
            "opportunities": 2 if method == "update_balance" else None,
        }

    def method(key):
        return {
            "checks": {"comparable": True, "accuracy": True},
            "eligible": False,
            "totals": {
                "planned": 3,
                "model_calls": 0 if key == "rules" else 3,
                "elapsed_seconds": 0 if key == "rules" else 6,
            },
            "trials": [trial(key, seed) for seed in (11, 23, 47)],
            "stable_without_failure": {
                "oss": 5,
                "known": 4,
                "synthetic": 10,
                "holdout": 15,
            }[suite],
            "replayed": [True] * 3,
        }

    return {
        k: method(k)
        for k in ("rules", "staged", "protect_one", "library_roles", "update_balance")
    }


@pytest.mark.parametrize("suite", ["known", "synthetic", "oss", "holdout"])
def test_reached_all_goals_without_enabling_adoption(suite):
    report = example(suite)
    balance_comparison(report, suite)
    item = report["update_balance"]
    assert all(item["goals"].values()) and not item["eligible"]
    assert item["totals"]["extra_seconds_per_case"] == 2
    assert item["totals"]["extra_yen_per_case"] is None
    assert item["totals"]["extra_calls_vs_e3"] == 0
    if suite == "known":
        assert item["stretch"] is False
    if suite == "synthetic":
        assert item["trials"][2]["d1_recoveries"]["first"] == {
            "groups": ["extra"],
            "lost": [],
        }
    if suite == "holdout":
        assert item["trials"][1]["improved_over_e3"] == ["first", "second"]


def test_holdout_requires_net_improvement_and_no_loss_on_each_seed():
    report = example("holdout")
    item = report["update_balance"]
    item["trials"][1]["results"]["first"].update(covered=["extra"], primary_covered=[])
    item["stable_without_failure"] = 14
    item["totals"]["model_calls"] += 1
    balance_comparison(report, "holdout")
    assert item["trials"][1]["improved_over_e3"] == ["second"]
    assert item["trials"][1]["vs_library_roles"]["first"]["lost_primary"] == ["base"]
    for key in (
        "stable",
        "no_extra_calls",
        "retain_e3",
        "retain_e3_primary",
        "improvement",
    ):
        assert item["goals"][key] is False


@pytest.mark.parametrize("opportunities", [0, None])
def test_no_opportunity_is_not_an_observed_failure(opportunities):
    report = example("holdout")
    item = report["update_balance"]
    item["trials"][2]["opportunities"] = opportunities
    balance_comparison(report, "holdout")
    assert item["goals"]["improvement"] is None
    assert item["goals"]["retain_e3"]


@pytest.mark.parametrize(
    "reason", ["replay", "contract", "fallback", "unscored", "seed"]
)
def test_unavailable_e3_holds_dependent_metrics_for_matching_seed(reason):
    report = example("holdout")
    e3, item = report["library_roles"], report["update_balance"]
    t = e3["trials"][1]
    if reason == "replay":
        e3["replayed"][1] = False
    elif reason == "contract":
        t["comparable"] = False
    elif reason == "seed":
        t["seed"] = 11
    elif reason == "fallback":
        t["results"]["first"]["protection"]["fallback"] = "model_error"
    else:
        t["results"]["first"] = {"failure": "unscored"}
        t["cases"]["first"] = None
    balance_comparison(report, "holdout")
    assert item["trials"][1]["vs_library_roles"]["first"] is None
    assert item["trials"][1]["improved_over_e3"] is None
    assert item["trials"][0]["vs_library_roles"]["first"] is not None
    assert item["trials"][1]["vs_rules"]["first"] is not None
    for key in ("retain_e3", "retain_e3_primary", "improvement", "no_extra_calls"):
        assert item["goals"][key] is None


def test_known_coverage_does_not_stand_in_for_the_three_specific_targets():
    report = example("known")
    item = report["update_balance"]
    item["trials"][0]["results"]["tickets"]["covered"] = ["notification", "extra"]
    balance_comparison(report, "known")
    goals = item["goals"]
    assert goals["coverage"] and goals["targets"] is False
    assert all(goals[key] is False for key in ("retain_d1", "retain_e3", "no_losses"))


def test_synthetic_thresholds_and_reference_validity_are_independent():
    report = example("synthetic")
    item = report["update_balance"]
    item["trials"][0]["summary"].update(coverage=[26, 30], primary=[18, 20])
    report["staged"]["provider_check"] = "changed"
    item["stable_without_failure"] = 9
    balance_comparison(report, "synthetic")
    goals = item["goals"]
    assert goals["coverage"] is goals["primary"] is goals["stable"] is False
    assert goals["retain_e3"] and goals["retain_d1"]
    assert goals["retain_staged_primary"] is goals["retain_recovered"] is None


def test_oss_missing_step_or_failed_baseline_is_not_a_success():
    report = example("oss")
    item = report["update_balance"]
    item["trials"][2]["results"]["batch"]["coverage"] = [1, 2]
    balance_comparison(report, "oss")
    assert item["goals"]["batch"] is False
    report["rules"]["replayed"][2] = False
    balance_comparison(report, "oss")
    assert item["goals"]["batch"] is item["goals"]["no_losses"] is None


def test_unverified_run_keeps_the_replay_verdict_and_scored_rows():
    report = example("known")
    item = report["update_balance"]
    item["checks"]["comparable"] = False
    item["replayed"][1] = False
    balance_comparison(report, "known")
    assert item["goals"]["replay"] is False
    assert item["goals"]["coverage"] is item["stretch"] is None
    assert item["trials"][0]["results"]["buoys"]["covered"] == ["calibration"]
