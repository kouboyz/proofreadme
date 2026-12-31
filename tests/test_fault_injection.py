"""Faults in saved artifacts, including consistent lies about the same snapshot."""

import json
import shutil
from unittest.mock import patch

import pytest
from reactor import SOURCE, context

from proofreadme.analysis import extract
from proofreadme.analysis.scanner import scan
from proofreadme.generation import render, save
from proofreadme.publication_report import publication
from proofreadme.verification import run_verification
from proofreadme.verification.bundle import read_bundle
from proofreadme.verification.checks import sections, selection
from proofreadme.verification.claims import read_claims

pytestmark = pytest.mark.usefixtures("pipeline_syntax")

# Also specify the exact footprint when the canonical renderer itself is wrong.
FAULTS = [
    ("api", "GET /ghost/{id}", {"overview", "features"}),
    ("job", "Job `ghostJob`", {"overview", "features"}),
    ("badge", "![Jakarta REST]", {"badges"}),
    ("reverse", "`common` から `api` への Maven 依存", {"architecture"}),
    ("build", "mvn -B install", {"build"}),
    ("test", "mvn -B integration-test", {"test"}),
    ("zero", "テストを3件実行しました", {"test"}),
    ("directory", "`ghost/`", {"features", "tree", "architecture", "build"}),
]


def check_saved(source, folder, original):
    result = run_verification(source, original.context, from_dir=folder)
    assert result == original
    assert publication(result)["decision"] in {"COMPLETE", "PARTIAL"}


def rejected(source, folder, original, issues, contradictions=()):
    before = {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}
    with patch(
        "proofreadme.verification.checks.check_syntax",
        side_effect=AssertionError("unexpected syntax call"),
    ) as external:
        result = run_verification(source, original.context, from_dir=folder)
        external.assert_not_called()
    assert result.report["issues"] == issues
    assert result.report["final"] == "blocked" and len(result.report["attempts"]) == 1
    assert result.report["snapshot_matches"]
    assert result.report["syntax"] == {
        "mermaid": "unchecked",
        "markdownlint": "unchecked",
    }
    assert {
        k for k, v in result.report["sections"].items() if v == "contradiction"
    } == set(contradictions)
    assert publication(result)["decision"] == "REJECT"
    assert not result.files and result.audit is result.store is None
    assert before == {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}


@pytest.mark.parametrize(("fault", "marker", "affected"), FAULTS)
def test_coordinated_fault_and_independent_readback(
    tmp_path, monkeypatch, fault, marker, affected
):
    source = shutil.copytree(SOURCE, tmp_path / "actual")
    if fault == "zero":
        replace(source / "ci.json", '"tests_run": 3', '"tests_run": 0')
    elif fault == "test":
        replace(source / "ci.json", '"verify"', '"test"')
    original = run_verification(source, context(source))
    expected = "PARTIAL" if fault in {"zero", "test"} else "COMPLETE"
    assert publication(original)["decision"] == expected
    assert marker not in original.files["README.md"]
    if fault == "zero":
        assert (
            not original.report["executed_tests"] and not original.audit.sections.test
        )
    clean = tmp_path / "clean"
    save(clean, original.audit, original.files, original.store)
    check_saved(source, clean, original)

    altered = forged_store(source, tmp_path / "fiction", fault, original.store.snapshot)
    # Forge even the execution citations, which an unbound preview omits.
    audit = original.context.bind(selection(altered, None, omit_run=False))
    files = render(altered, audit)
    assert marker in files["README.md"] and audit != original.audit
    assert original.audit.snapshot == audit.snapshot
    if fault == "test":
        assert files["README.md"] == original.files["README.md"].replace(
            "mvn -B test", marker
        )
    if fault == "reverse":
        assert (
            'm2["common"] -->|"Maven 依存 (compile)"| m0["api"]' in files["README.md"]
        )
    assert read_claims(sections(files["README.md"]), altered, audit, files) == set()

    # All citations, IDs, SVGs and text agree. Re-extraction is authoritative.
    bundle = tmp_path / "forged"
    save(bundle, audit, files, altered)
    assert read_bundle(bundle, altered) == (audit, files)
    rejected(source, bundle, original, ["invalid_input_or_bundle"])
    (bundle / "evidence.json").unlink()
    rejected(source, bundle, original, ["invalid_audit"])

    # Preserve the real citations but let re-rendering repeat the same error.
    display = tmp_path / "display"
    save(display, original.audit, files)
    with monkeypatch.context() as patch:
        patch.setattr("proofreadme.verification.checks.render", lambda *_: files)
        rejected(
            source, display, original, ["unsupported_claim"] * len(affected), affected
        )
    check_saved(source, clean, original)


@pytest.mark.parametrize("fault", ["citation", "exclusion", "locator", "svg"])
def test_one_corrupt_record(tmp_path, fault):
    original = run_verification(SOURCE, context())
    assert publication(original)["decision"] == "COMPLETE"
    folder = tmp_path / "bundle"
    save(folder, original.audit, original.files, original.store)
    check_saved(SOURCE, folder, original)
    if fault == "svg":
        replace(folder / "badges/java.svg", ">Java</text>", ">Ghost</text>")
        rejected(SOURCE, folder, original, ["invalid_badge"], {"badges"})
        return
    path = folder / ("evidence.json" if fault == "locator" else "audit.json")
    data = json.loads(path.read_bytes())
    if fault == "locator":
        next(e for e in data["evidence"] if e["symbol"] == "find")["line"] = 999
    elif fault == "citation":
        one, two = data["sections"]["overview"]
        one["evidence_id"] = two["evidence_id"]
    else:
        data["excluded"].pop()
    path.write_text(json.dumps(data))
    rejected(
        SOURCE,
        folder,
        original,
        ["invalid_input_or_bundle" if fault == "locator" else "invalid_audit"],
    )


def replace(path, old, new):
    text = path.read_text()
    assert text.count(old) == 1
    path.write_text(text.replace(old, new))


def forged_store(source, folder, fault, snapshot_id):
    """Invent a coherent alternate history only for this synthetic reactor."""
    shutil.copytree(source, folder)
    pom = folder / "api/pom.xml"
    ci = folder / "ci.json"
    match fault:
        case "api":
            replace(
                folder / "api/src/main/java/demo/web/Accounts.java",
                "/accounts",
                "/ghost",
            )
        case "job":
            replace(
                folder / "batch/src/main/java/demo/jobs/Reconcile.java",
                "reconcileAccounts",
                "ghostJob",
            )
        case "badge":
            replace(
                pom,
                "</dependencies>",
                """
              <dependency>
                <groupId>jakarta.ws.rs</groupId><artifactId>jakarta.ws.rs-api</artifactId>
                <version>3.1.0</version>
              </dependency>
            </dependencies>""",
            )
        case "reverse":
            replace(
                pom,
                """    <dependency>
      <groupId>org.example</groupId>
      <artifactId>ledger-core</artifactId>
    </dependency>""",
                "",
            )
            replace(
                folder / "common/pom.xml",
                "</project>",
                """
              <dependencies><dependency>
                <groupId>org.example</groupId><artifactId>ledger-web</artifactId>
                <version>1.2.0</version>
              </dependency></dependencies>
            </project>""",
            )
        case "build":
            replace(ci, '"verify"', '"install"')
        case "test":
            replace(ci, '"test"', '"integration-test"')
        case "zero":
            replace(ci, '"tests_run": 0', '"tests_run": 3')
        case "directory":
            (folder / "common").rename(folder / "ghost")
            replace(
                folder / "pom.xml", "<module>common</module>", "<module>ghost</module>"
            )
        case _:
            raise AssertionError(fault)
    snapshot = scan(folder)
    assert snapshot.id != snapshot_id
    snapshot.id = snapshot_id
    store = extract(snapshot, "reactor")
    assert not store.unresolved
    return store


def test_zero_test_success_with_real_build_citation(tmp_path):
    source = shutil.copytree(SOURCE, tmp_path / "actual")
    replace(source / "ci.json", '"tests_run": 3', '"tests_run": 0')
    original = run_verification(source, context(source))
    assert publication(original)["decision"] == "PARTIAL"
    assert original.report["executed_tests"] is False
    folder = tmp_path / "bundle"
    save(folder, original.audit, original.files, original.store)
    check_saved(source, folder, original)
    replace(
        folder / "README.md",
        "テスト実行数は 0 件です。成功は未確認です。",
        "テストは成功しました。",
    )
    rejected(source, folder, original, ["claim_mismatch"], {"test"})

    # A genuine successful build and its genuine evidence cannot prove tests ran.
    audit = original.audit.model_copy(deep=True)
    assert audit.sections.build and not audit.sections.test
    audit.sections.test = audit.sections.build.copy()
    audit.missing.remove("test")
    audit.excluded = [e for e in audit.excluded if e.section != "test"]
    (folder / "audit.json").write_text(audit.model_dump_json())
    rejected(source, folder, original, ["invalid_audit"])
