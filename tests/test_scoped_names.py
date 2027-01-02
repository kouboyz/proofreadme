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
