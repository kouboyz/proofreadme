"""Operational hints use live checks and independent scores, never saved decisions."""

import json
import shutil
from pathlib import Path

from reactor import SOURCE, context

from proofreadme.__main__ import main
from proofreadme.analysis.scanner import scan
from proofreadme.publication_summary import summarize_publication
from proofreadme.single import run

FIXTURES = Path("fixtures").absolute()


def plan(root, cases):
    path = root / "plan.json"
    path.write_text(json.dumps({"cases": cases}))
    return path


def proposal(root, name, repo, record, reference):
    ctx, bundle = root / f"{name}.json", root / f"{name}-bundle"
    ctx.write_text(record)
    run(repo, bundle, context=ctx)
    return {
        "repo": str(repo.absolute()),
        "context": ctx.name,
        "from_dir": bundle.name,
        "reference": {"dataset": str(FIXTURES), "case_id": reference},
    }


def test_diagnostics_keep_all_500_inputs_and_repeat_in_reverse_order(
    tmp_path, syntax, monkeypatch, capsys
):
    # Different source trees, identities and snapshots, same one-record library
    # expectation. Only syntax is simulated. The extra comment has no bearing
    # on the answer and must never reach the report.
    library = FIXTURES / "evaluation/library/source"
    target = json.loads((FIXTURES / "verification/library.json").read_bytes())["target"]
    cases = {}
    for i in range(497):
        name = f"lib-{i}"
        repo = shutil.copytree(library, tmp_path / name)
        with (repo / "money/Money.java").open("a") as code:
            code.write(f"// privateValue {i}\n")
        target.update(repository=name, snapshot=scan(repo).id)
        record = json.dumps({"source": target, "target": target, "execution": None})
        cases[name] = proposal(tmp_path, name, repo, record, "library")
    cases["lib-495"].pop("reference")
    readme = tmp_path / "lib-496-bundle/README.md"
    readme.write_text(readme.read_text().replace("money.Money", "privateValue"))
    cases["failed"] = dict(cases["lib-0"], from_dir=None)
    cases["invalid"] = dict(cases["lib-0"], from_dir=None, decision="COMPLETE")
    cases["ok"] = proposal(
        tmp_path, "ok", SOURCE, context().model_dump_json(), "reactor"
    )

    def invoke(rows):
        monkeypatch.setattr(
            "sys.argv",
            [
                "proofreadme",
                "summarize-publication",
                "--manifest",
                str(plan(tmp_path, rows)),
                "--diagnostics",
            ],
        )
        assert main() == 1
        raw = capsys.readouterr().out
        assert "privateValue" not in raw and str(tmp_path) not in raw
        return raw

    raw = invoke(cases)
    assert raw == invoke(dict(reversed(cases.items())))
    report = json.loads(raw)
    totals = report["totals"]
    assert totals["planned"] == len(report["cases"]) == 500
    assert totals["generated"] == 498
    assert totals["COMPLETE"] == totals["REJECT"] == 1
    assert totals["PARTIAL"] == 496 and totals["not_evaluated"] == 2
    assert totals["scored"] == 496 and totals["unscored"] == 4
    assert totals["coverage"] == {
        "numerator": 499,
        "denominator": 502,
        "rate": 499 / 502,
        "unscored": 3,
    }
    # 495 scored library records and 14 unique facts in the attested reactor.
    assert totals["diagnostics"] == {
        "next_actions": {
            "check_sections": 496,
            "inspect_rejection": 1,
            "regenerate": 1,
            "check_inputs": 1,
            "continue_validation": 1,
        },
        "missing_sections": {"architecture": 496, "build": 496, "test": 496},
        "unconfirmed_tests": 496,
        "unresolved": {},
        "score_failures": {
            "no_reference": 1,
            "unverified_output": 2,
            "invalid_case": 1,
        },
        "unknown_required": 1,
        "missing_analysis": 0,
        "missing_generation": 0,
        "fact_errors": {"numerator": 0, "denominator": 509, "rate": 0},
        "modules_checked": 497,
        "module_coverage": {"numerator": 499, "denominator": 499, "rate": 1},
        "complete_with_errors": 0,
        "complete_unscored": 0,
    }
    rows = {row["case_id"]: row["diagnostics"] for row in report["cases"]}
    assert rows["ok"]["has_executed_tests"] is True
    assert rows["lib-0"]["has_executed_tests"] is False
    assert rows["lib-495"]["fact_errors"] is None
    assert rows["failed"]["unresolved"] is None
    for name in ("lib-496", "invalid", "failed"):
        assert rows[name]["missing_sections"] is None
        assert rows[name]["has_executed_tests"] is None
        assert rows[name]["missing_analysis"] is None
        assert rows[name]["missing_generation"] is None


def test_decisions_stay_independent_of_incomplete_or_disagreeing_gold(tmp_path, syntax):
    attested = proposal(tmp_path, "ok", SOURCE, context().model_dump_json(), "reactor")
    # Disallow one fact in both overview and features. Count it only once.
    root = tmp_path / "privateValue"
    (root / "analysis").mkdir(parents=True)
    (root / "generation").mkdir()
    shutil.copy(FIXTURES / "analysis/reactor.json", root / "analysis")
    rules = json.loads((FIXTURES / "generation/manifest.json").read_bytes())
    rules["cases"]["reactor"]["features"].remove("account-get")
    (root / "generation/manifest.json").write_text(json.dumps(rules))
    wrong = {"dataset": root.name, "case_id": "reactor"}
    cases = {
        "disagreement": dict(attested, reference=wrong),
        "unknown": dict(attested, reference=None),
        "no-ci": proposal(
            tmp_path,
            "no-ci",
            SOURCE,
            (FIXTURES / "verification/reactor.json").read_text(),
            "reactor",
        ),
        "mixed": proposal(
            tmp_path,
            "mixed",
            FIXTURES / "evaluation/mixed/source",
            (FIXTURES / "verification/mixed.json").read_text(),
            "mixed",
        ),
    }
    path = plan(tmp_path, cases)
    ordinary = summarize_publication(path)
    report = summarize_publication(path, diagnostics=True)
    assert "privateValue" not in json.dumps(report)
    assert report["totals"]["COMPLETE"] == 2
    diag = report["totals"].pop("diagnostics")
    assert diag["complete_with_errors"] == diag["complete_unscored"] == 1
    assert diag["missing_generation"] == diag["missing_analysis"] == 1
    rows = {row["case_id"]: row.pop("diagnostics") for row in report["cases"]}
    assert rows["disagreement"]["next_action"] == "check_claims"
    assert rows["disagreement"]["fact_errors"] == {
        "numerator": 1,
        "denominator": 14,
        "rate": 1 / 14,
    }
    assert rows["mixed"]["missing_analysis"] == 1
    assert rows["mixed"]["next_action"] == "check_extraction"
    assert rows["no-ci"]["missing_sections"] == ["build", "test"]
    assert rows["no-ci"]["next_action"] == "collect_ci_evidence"
    assert report == ordinary


def test_blocked_case_counts_unresolved_only_and_retains_unknowns(tmp_path, syntax):
    repo = shutil.copytree(SOURCE, tmp_path / "source")
    data = repo / "api/src/test/data"
    data.mkdir(parents=True)
    (data / "sample 10.csv").write_text("privateValue")  # excluded
    (data / "privateValue 10.java").write_text("privateValue")  # unsafe
    for filename in ("One.java", "Two.java"):
        (data / filename).write_bytes(b"privateValue\xff")
    case = proposal(tmp_path, "bad", repo, context(repo).model_dump_json(), "reactor")
    report = summarize_publication(plan(tmp_path, {"bad": case}), diagnostics=True)
    assert "privateValue" not in json.dumps(report)
    assert report["totals"]["REJECT"] == 1
    diag = report["totals"]["diagnostics"]
    assert diag["unresolved"] == {"unsafe_name": 1, "invalid_encoding": 2}
    assert diag["next_actions"] == {"check_source": 1}
    assert diag["modules_checked"] == diag["unconfirmed_tests"] == 0
    assert diag["module_coverage"] is diag["fact_errors"] is None
    assert diag["missing_analysis"] is diag["missing_generation"] is None
    assert diag["complete_with_errors"] is None


def test_unselected_requirement_and_bad_records_route_separately(tmp_path, syntax):
    case = proposal(tmp_path, "ok", SOURCE, context().model_dump_json(), "reactor")
    # The controller class is extracted as a fact. Features only show its route.
    root = tmp_path / "gold"
    (root / "analysis").mkdir(parents=True)
    (root / "generation").mkdir()
    gold = json.loads((FIXTURES / "analysis/reactor.json").read_bytes())
    gold["required_features"].append("declaring-type")
    next(f for f in gold["facts"] if f["id"] == "controller")["feature"] = (
        "declaring-type"
    )
    (root / "analysis/reactor.json").write_text(json.dumps(gold))
    rules = json.loads((FIXTURES / "generation/manifest.json").read_bytes())
    rules["cases"]["reactor"]["features"].append("controller")
    (root / "generation/manifest.json").write_text(json.dumps(rules))
    cases = {
        "omitted": dict(case, reference={"dataset": "gold", "case_id": "reactor"}),
        "bad-score": dict(case, reference={"dataset": "missing", "case_id": "reactor"}),
        "bad-context": dict(case, context="missing"),
    }
    report = summarize_publication(plan(tmp_path, cases), diagnostics=True)
    diag = report["totals"]["diagnostics"]
    assert diag["next_actions"] == {
        "check_selection": 1,
        "check_scoring": 1,
        "check_context": 1,
    }
    assert diag["missing_generation"] == diag["complete_unscored"] == 1
    assert diag["missing_analysis"] == diag["complete_with_errors"] == 0
    assert report["totals"]["COMPLETE"] == 2
    assert report["totals"]["not_evaluated"] == 1
