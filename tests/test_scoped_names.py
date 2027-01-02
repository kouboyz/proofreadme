"""Synthetic controls for business types and excluded test fixtures."""

import json
import shutil

import pytest
from maven_sources import write
from reactor import SOURCE, context

from proofreadme.analysis import analyze
from proofreadme.analysis.safety import safe
from proofreadme.publication_report import publication
from proofreadme.verification import run_verification

FIXTURE = "annual_invoice_reconciliation_expected_summary_for_region"
LOCK = "~$Annual_Summary_01.xlsx"
LONG = "AnnualInvoiceReconciliationSummaryForAccountingDto"


@pytest.mark.parametrize(
    "name",
    [
        LONG,
        "AnnualInvoiceReconciliationSummaryForAccountingDao",
        "AnnualInvoiceReconciliationSummaryForAccountingApi",
        "CustomerRefundPaymentScheduleAutomaticAllocationUpdate",
        "AnnualInvoiceReconciliationEditorMonthlySummaryTest",
        "DetokenStatusType",
    ],
)
def test_business_name_requires_matching_type(tmp_path, name):
    assert not safe(name)
    path = f"src/main/java/{name}.java"
    write(tmp_path, path, "public class Other {}")
    assert analyze(tmp_path).unresolved[0].reason == "unsafe_name"
    write(tmp_path, path, f"public class {name} {{}}")
    store = analyze(tmp_path)
    assert not store.unresolved
    assert [f.object for f in store.facts] == [name]


def test_fixture_exclusions_do_not_reach_generation(tmp_path, syntax):
    repo = shutil.copytree(SOURCE, tmp_path / "source")
    original = run_verification(repo, context(repo))
    write(
        repo, f"api/src/test/ita/data/{FIXTURE}/Hidden.java", "public class Hidden {}"
    )
    write(repo, f"api/src/test/ita/input/case/{LOCK}", "privateValue")
    write(repo, f"api/src/test/resources/definition/{FIXTURE.upper()}", "privateValue")
    ctx = context(repo)
    result = run_verification(repo, ctx)
    assert publication(result)["decision"] == "COMPLETE"
    assert result.files == original.files
    assert len(result.store.excluded_inputs) == 3
    output = result.store.model_dump_json() + json.dumps(result.report)
    assert all(
        x not in output
        for x in (FIXTURE, FIXTURE.upper(), LOCK, "Hidden", "privateValue")
    )
    (repo / f"api/src/test/ita/input/case/{LOCK}").unlink()
    assert run_verification(repo, ctx).report["issues"] == ["snapshot_mismatch"]


@pytest.mark.parametrize(
    "path",
    [
        f"src/main/java/src/test/ita/data/{FIXTURE}/A.java",
        f"src/test/ita/data/{FIXTURE}Secret/A.java",
        f"src/test/ita/data/{FIXTURE}Token/A.java",
        f"src/test/ita/data/{FIXTURE}.java",
        f"src/test/ita/input/{LOCK}.java",
        f"src/main/resources/{LOCK}",
        "src/test/ita/data/" + "A" * 50 + "/A.java",
        "src/test/java/DetokenAccessType.java",
        "src/main/java/DetokenValueType.java",
        "src/main/java/TokenManagementService.java",
    ],
)
def test_other_inputs_remain_blocking(tmp_path, path):
    write(tmp_path, path, "public class " + path.split("/")[-1].split(".")[0] + " {}")
    assert any(i.reason == "unsafe_name" for i in analyze(tmp_path).unresolved)


def test_link_is_never_a_fixture(tmp_path):
    root = tmp_path / "src/test/ita/input"
    root.mkdir(parents=True)
    (root / LOCK).symlink_to(tmp_path)
    assert analyze(tmp_path).unresolved[0].reason == "unsafe_name"


def test_production_source_directory_is_not_excluded(tmp_path):
    from maven_sources import pom

    pom(tmp_path, "app", "<sourceDirectory>src/test/ita/data</sourceDirectory>")
    write(tmp_path, f"app/src/test/ita/data/{FIXTURE}/Example.java", "class Example {}")
    store = analyze(tmp_path)
    assert not store.excluded_inputs
    assert any(i.reason == "unsafe_name" for i in store.unresolved)


def test_excluded_fixtures_are_omitted_from_unsafe_names(tmp_path):
    from proofreadme.single import run

    repo = tmp_path / "valid"
    write(repo, "src/main/java/App.java", "public class App {}")
    write(
        repo,
        f"src/test/ita/data/{FIXTURE}/Hidden.java",
        "public class Hidden {}",
    )
    write(
        repo,
        f"src/test/ita/expected/{FIXTURE}/Out.txt",
        "privateValue",
    )
    write(repo, f"src/test/ita/input/case/{LOCK}", "privateValue")
    write(
        repo,
        f"src/test/resources/definition/{FIXTURE.upper()}",
        "privateValue",
    )
    out = tmp_path / "out"
    result = run(repo, out)
    assert "unsafe_names" not in result
    assert result["unresolved"] == 0
    evidence = json.loads((out / "evidence.json").read_text(encoding="utf-8"))
    assert len(evidence["excluded_inputs"]) == 4
    assert not evidence["unresolved"]
    combined = json.dumps(result) + json.dumps(evidence)
    assert all(
        raw not in combined
        for raw in (FIXTURE, FIXTURE.upper(), LOCK, "Hidden", "privateValue")
    )


@pytest.mark.parametrize(
    "case",
    [
        "hardlink_definition",
        "directory_lock",
        "nested_definition",
        "other_ita_folder",
        "secret_lock",
        "long_lock",
        "nested_src",
        "too_few_segments",
        "segment_over_40",
        "over_96_chars",
    ],
)
def test_fixture_lookalikes_stay_unresolved_and_counted(tmp_path, case):
    from proofreadme.single import run

    repo = tmp_path / "repo"
    write(repo, "src/main/java/App.java", "public class App {}")
    secret = "privateLookalike"
    long_lock = "~$" + "a" * 48 + ".xlsx"
    two_seg = "a" * 25 + "_" + "b" * 25
    wide_seg = "a" * 41 + "_b_c_d_e"
    over_96 = "_".join(["segment1"] * 11)
    assert len(over_96) > 96
    if case == "hardlink_definition":
        target = tmp_path / "outside"
        target.write_text(secret)
        dest = repo / f"src/test/resources/definition/{FIXTURE.upper()}"
        dest.parent.mkdir(parents=True)
        dest.hardlink_to(target)
        blocked = (FIXTURE.upper(), secret)
    elif case == "directory_lock":
        (repo / f"src/test/ita/input/{LOCK}").mkdir(parents=True)
        blocked = (LOCK,)
    elif case == "nested_definition":
        write(repo, f"src/test/resources/definition/sub/{FIXTURE.upper()}", secret)
        blocked = (FIXTURE.upper(), secret)
    elif case == "other_ita_folder":
        write(repo, f"src/test/ita/other/{FIXTURE}/A.txt", secret)
        blocked = (FIXTURE, secret)
    elif case == "secret_lock":
        write(repo, "src/test/ita/input/~$Secret_01.xlsx", secret)
        blocked = ("~$Secret_01.xlsx", secret)
    elif case == "long_lock":
        write(repo, f"src/test/ita/input/{long_lock}", secret)
        blocked = (long_lock, secret)
    elif case == "nested_src":
        write(repo, f"src/test/ita/data/src/{FIXTURE}/A.txt", secret)
        blocked = (FIXTURE, secret)
    elif case == "too_few_segments":
        write(repo, f"src/test/ita/data/{two_seg}/A.txt", secret)
        blocked = (two_seg, secret)
    elif case == "segment_over_40":
        write(repo, f"src/test/ita/data/{wide_seg}/A.txt", secret)
        blocked = (wide_seg, secret)
    else:
        write(repo, f"src/test/ita/data/{over_96}/A.txt", secret)
        blocked = (over_96, secret)
    out = tmp_path / "out"
    result = run(repo, out)
    assert result["unresolved"] == 1
    assert sum(sum(v.values()) for v in result["unsafe_names"].values()) == 1
    evidence = json.loads((out / "evidence.json").read_text(encoding="utf-8"))
    assert "excluded_inputs" not in evidence
    assert [i["reason"] for i in evidence["unresolved"]] == ["unsafe_name"]
    combined = json.dumps(result) + json.dumps(evidence)
    assert all(raw not in combined for raw in blocked)


@pytest.mark.parametrize("name", [LONG, "DetokenStatusType"])
def test_business_type_end_to_end_verification(tmp_path, syntax, name):
    from proofreadme.analysis.scanner import scan
    from proofreadme.verification import Context

    write(tmp_path, f"src/main/java/{name}.java", f"public class {name} {{}}")
    snapshot = scan(tmp_path)
    target = {
        "repository": "local",
        "commit": "0" * 40,
        "snapshot": snapshot.id,
        "modules": ["."],
        "profile": "default",
        "environment": "test",
    }
    ctx = Context(target=target, source=target, execution=None)
    result = run_verification(tmp_path, ctx, bind_context=True)
    assert publication(result)["decision"] == "PARTIAL"
    assert result.report["issues"] == []
    assert name in result.files["README.md"]


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("AnnualInvoiceReconciliationSummaryForAccountingTokenDto", False),
        ("CustomerRefundPaymentScheduleAutomaticTokenAllocationUpdate", False),
        ("CustomerOrderMonthlyScheduleAutomaticAllocationUpdate", False),
        ("MyDetokenStatusType", False),
        ("DetokenStatus", False),
        ("DetokenStatusTypeExtra", False),
        ("DetokenOrderType", False),
        ("DetokenStatusName", False),
        ("DetokenTest", False),
        ("DetokenBrandCategory", True),
        ("DetokenResultCode", True),
        ("DetokenResponseDivision", True),
        ("DetokenRequestType", True),
        ("DetokenStatusTypeTest", True),
    ],
)
def test_safety_boundaries_for_long_roles_operations_and_detoken(name, expected):
    from proofreadme.analysis.safety import type_candidate

    assert type_candidate(name) is expected
