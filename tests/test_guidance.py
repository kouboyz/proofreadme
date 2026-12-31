"""Separate displayed source clues from the seven publication decisions."""

import json
import shutil
from pathlib import Path

import pytest
from reactor import SOURCE, context

from proofreadme.analysis import analyze
from proofreadme.generation import generate
from proofreadme.publication_report import publication
from proofreadme.single import run
from proofreadme.verification import Context, run_verification
from proofreadme.verification.checks import sections
from proofreadme.verification.claims import read_claims

SINGLE = Path("fixtures/guidance/single/source")


def acquisition(repo):
    target = {
        "repository": "imports",
        "commit": "1" * 40,
        "environment": "synthetic",
        "profile": "default",
        "modules": ["."],
        "snapshot": analyze(repo).snapshot,
    }
    return Context.model_validate(
        {"source": target, "target": target, "execution": None}
    )


def proposal(root, tmp_path, ctx):
    key = tmp_path / "record.json"
    key.write_text(ctx.model_dump_json())
    folder = tmp_path / "out"
    summary = run(root, folder, context=key)
    return folder, summary, sections((folder / "README.md").read_text())


def test_documented_example_keeps_source_links(tmp_path):
    output = tmp_path / "out"
    run(SINGLE, output, context=SINGLE.parent / "context.json")
    example = Path("docs/examples/single/README.md")
    text = (output / "README.md").read_text()
    expected = text.replace("](./", "](../../../fixtures/guidance/single/source/")
    expected = expected.replace("](badges/", "](../reactor/badges/")
    assert example.read_text() == expected
    for badge in (output / "badges").iterdir():
        shared = example.parent.parent / "reactor/badges" / badge.name
        assert badge.read_bytes() == shared.read_bytes()


def test_single_source_clues_do_not_pass_policy(tmp_path, syntax):
    ctx = acquisition(SINGLE)
    folder, summary, body = proposal(SINGLE, tmp_path, ctx)
    assert summary["missing"] == ["architecture", "build", "test"]
    assert summary["unresolved"] == 0
    assert "mvn package" in body["build"] and "mvn test" in body["test"]
    assert "JDK" not in body["build"] and "件" not in body["test"]
    assert "実行未確認" in body["build"] and "実行未確認" in body["test"]
    # Keep detailed source sites in the audit, outside the copyable instructions.
    audit = json.loads((folder / "audit.json").read_bytes())
    assert {
        (s["kind"], s["value"], s["file"]) for s in audit["guidance"]["settings"]
    } == {
        ("packaging", "jar", "pom.xml"),
        ("compiler_release", "17", "pom.xml"),
        ("junit_jupiter", "trimsInput", "src/test/java/demo/ImportTest.java"),
    }
    arch = body["architecture"]
    for term in [
        "ImportMain.main",
        "CsvReader.read",
        "Converter.convert",
        "渡し",
        "](./src/main/java/demo/ImportMain.java#L4)",
    ]:
        assert term in arch
    assert all(term not in arch for term in ["unused", "ImportTest", "println"])
    result = run_verification(SINGLE, ctx, from_dir=folder)
    verdict = publication(result)
    assert verdict["decision"] == "PARTIAL"
    assert not verdict["input"]["hasExecutedTests"]
    assert all(
        verdict["input"]["sections"][name] == "MISSING" for name in summary["missing"]
    )
    assert "Maven packaging" in arch and "JAR" in arch
    assert result.report["syntax"]["mermaid"] == "passed"
    assert result.audit.guidance.settings and result.audit.guidance.entries
    assert not result.audit.guidance.executions
    assert not read_claims(body, result.store, result.audit, result.files)


def test_unattested_run_never_becomes_a_procedure_or_success(tmp_path):
    out = tmp_path / "preview"
    info = run(SOURCE, out)
    assert info["missing"] == ["build", "test"]
    body = (out / "README.md").read_text()
    assert (
        "mvn -B verify" not in body
        and "3件" not in body
        and "ledger-web-1.2.0.jar" not in body
    )
    assert "mvn -pl api -am test" in body
    audit = json.loads((out / "audit.json").read_text())["guidance"]
    assert audit["test_sources"] == ["api/src/test/java"]
    assert audit["test_dependencies"] and not audit["executions"]


@pytest.mark.parametrize("attested", [False, True])
def test_existing_graph_and_module_scope(tmp_path, syntax, attested):
    ctx = context()
    if not attested:
        ctx.execution = None
    folder, _, body = proposal(SOURCE, tmp_path, ctx)
    assert body["architecture"].count("-->") == 2
    assert (
        'm0["api"] -->|"Maven 依存 (compile) / Java import"| m2["common"]'
        in body["architecture"]
    )
    result = run_verification(SOURCE, ctx, from_dir=folder)
    assert publication(result)["decision"] == ("COMPLETE" if attested else "PARTIAL")
    assert bool(result.audit.guidance.executions) == attested
    assert ("mvn -B verify" in body["build"]) == attested
    assert ("ビルド時に実行（`api`、3件）" in body["test"]) == attested
    assert "`batch`、3件" not in body["test"]


@pytest.mark.parametrize("field", ["README.md", "audit.json", "evidence.json"])
def test_tampering_is_rejected(tmp_path, syntax, field):
    ctx = acquisition(SINGLE)
    folder, _, _ = proposal(SINGLE, tmp_path, ctx)
    path = folder / field
    if field == "README.md":
        text = path.read_text()
        path.write_text(text.replace("CsvReader.read", "CsvReader.write"))
    else:
        data = json.loads(path.read_bytes())
        clues = data.get("guidance", data)
        clues["entries"][0]["transfers"][0].update(source=1, target=0)
        path.write_text(json.dumps(data))
    result = run_verification(SINGLE, ctx, from_dir=folder)
    assert publication(result)["decision"] == "REJECT"


def test_command_definition_is_not_an_execution(tmp_path, syntax):
    source = shutil.copytree(SINGLE, tmp_path / "project")
    (source / "ci.json").write_text(
        json.dumps({"cwd": ".", "module": "imports", "argv": ["mvn", "-B", "verify"]})
    )
    ctx = acquisition(source)
    folder, summary, body = proposal(source, tmp_path, ctx)
    assert "設定上の手順" in body["build"] and "\nmvn -B verify\n" in body["build"]
    row = json.loads((folder / "audit.json").read_bytes())["guidance"]["commands"][0]
    assert (
        row["cwd"] == "." and row["targets"] == ["."] and row["origin"] == "definition"
    )
    assert "実行しました" not in body["build"]
    assert "test" in summary["missing"] and "build" in summary["missing"]
    assert (
        publication(run_verification(source, ctx, from_dir=folder))["decision"]
        == "PARTIAL"
    )


def test_dependency_alone_and_entry_only(tmp_path):
    source = shutil.copytree(SINGLE, tmp_path / "repo")
    shutil.rmtree(source / "src/test")
    (source / "src/main/java/demo/ImportMain.java").write_text(
        "package demo; public class ImportMain { public static void main(String[] args) {} }"
    )
    audit, files = generate(analyze(source))
    body = sections(files["README.md"])
    assert audit.guidance.test_dependencies
    assert "mvn" not in body["test"]
    assert "JUnit Jupiter のテスト" not in body["test"]
    assert (
        "ImportMain.main" in body["architecture"]
        and "ImportMain.java#L1" in body["architecture"]
    )
    assert (
        "CsvReader" not in body["architecture"]
        and "呼び出し" not in body["architecture"]
    )


@pytest.mark.parametrize(
    ("exit_code", "ran", "skipped", "expected"),
    [(0, 0, 3, "PARTIAL"), (1, 0, 3, "REJECT"), (0, 3, 1, "COMPLETE")],
)
def test_explicit_skips_require_an_attestation(
    tmp_path, syntax, exit_code, ran, skipped, expected
):
    source = shutil.copytree(SOURCE, tmp_path / "repo")
    ci = source / "ci.json"
    data = json.loads(ci.read_bytes())
    data.update(exit_code=exit_code, tests_run=ran, tests_skipped=skipped)
    ci.write_text(json.dumps(data))
    ctx = context(source)
    folder, _, body = proposal(source, tmp_path, ctx)
    assert f"{skipped} 件をスキップ" in body["test"]
    assert ("失敗しました" in body["build"]) == bool(exit_code)
    assert ("`api`、3件" in body["test"]) == bool(ran)
    if ran == 0:
        assert "0 件" in body["test"]
    result = run_verification(source, ctx, from_dir=folder)
    assert publication(result)["decision"] == expected
    assert result.report["executed_tests"] is bool(ran)
    ctx.execution = None
    info = run_verification(source, ctx)
    assert publication(info)["decision"] == "PARTIAL"
    assert "スキップ" not in info.files["README.md"]


@pytest.mark.parametrize(
    ("key", "before", "after"),
    [
        ("build", "mvn package", "mvn install"),
        ("build", "実行未確認", "実行済み"),
        ("test", "mvn test", "mvn verify"),
        ("test", "mvn test", "mvn test -DskipTests"),
        ("architecture", "demo.CsvReader.read", "demo.ImportTest.trimsInput"),
        ("architecture", "第 1 引数", "第 2 引数"),
        ("architecture", "ImportMain.java#L4", "ImportMain.java#L9"),
    ],
)
def test_supplement_has_an_independent_reader(
    tmp_path, syntax, monkeypatch, key, before, after
):
    from proofreadme.generation import render

    def broken(store, audit):
        files = render(store, audit)
        md = files["README.md"]
        assert before in sections(md)[key]
        files["README.md"] = md.replace(
            sections(md)[key], sections(md)[key].replace(before, after)
        )
        return files

    monkeypatch.setattr("proofreadme.verification.render", broken)
    monkeypatch.setattr("proofreadme.verification.checks.render", broken)
    result = run_verification(SINGLE, acquisition(SINGLE))
    assert publication(result)["decision"] == "REJECT"
    assert result.report["issues"] == ["unsupported_claim"]
    assert result.report["sections"][key] == "contradiction"
    assert not syntax


def test_source_only_never_guesses_command_or_treats_import_as_call(tmp_path):
    repo = shutil.copytree(SINGLE, tmp_path / "repo")
    (repo / "pom.xml").unlink()
    main = repo / "src/main/java/demo/ImportMain.java"
    main.write_text(
        "package demo; import demo.CsvReader; public class ImportMain { public static void main(String[] args){} }"
    )
    (repo / "src/main/java/demo/ImportMainHelper.java").write_text(
        "package demo; public class ImportMainHelper {static void copy(){ CsvReader.read(); } }"
    )
    (repo / "src/test/java/demo/Fake.java").write_text(
        "package demo; public class Fake { public static void main(String[] args) { Converter.convert(CsvReader.read()); } }"
    )
    body = sections(generate(analyze(repo))[1]["README.md"])
    assert "ImportMain.main" in body["architecture"]
    for term in ("CsvReader", "Helper", "Fake", "Converter", "渡し", "呼び出し"):
        assert term not in body["architecture"]
    assert "mvn" not in body["build"] + body["test"]


@pytest.mark.parametrize("field", ["guidance", "markdown", "section", "architecture"])
def test_live_result_does_not_trust_rehashed_guidance(syntax, field):
    from proofreadme.verification import output_digest

    result = run_verification(SOURCE, context())
    assert publication(result)["decision"] == "COMPLETE"
    if field == "guidance":
        result.audit.guidance.settings = []
    elif field == "markdown":
        result.files["README.md"] = result.files["README.md"].replace(
            "mvn -B verify", "mvn -B install"
        )
    elif field == "section":
        result.audit.sections.test = result.audit.guidance.test_dependencies[:]
    else:
        result.audit.sections.architecture = result.audit.sections.features[:1]
    result.report["output_digest"] = output_digest(result.files, result.audit, None)
    assert publication(result)["decision"] == "REJECT"


@pytest.mark.parametrize("failed", [True, False])
def test_zero_test_command_distinguishes_ci_failure(tmp_path, syntax, failed):
    source = shutil.copytree(SOURCE, tmp_path / "repo")
    ci = source / "ci.json"
    data = json.loads(ci.read_bytes())
    data.update(exit_code=int(failed), argv=["mvn", "-B", "test"], tests_run=0)
    del data["artifact"]
    ci.write_text(json.dumps(data))
    ctx = context(source)
    folder, _, body = proposal(source, tmp_path, ctx)
    assert ("失敗しました" in body["test"]) == failed
    assert "0 件" in body["test"] and "スキップ" not in body["test"]
    result = run_verification(source, ctx, from_dir=folder)
    assert publication(result)["decision"] == ("REJECT" if failed else "PARTIAL")


def test_long_package_keeps_each_call_and_transfer_readable(tmp_path):
    source = shutil.copytree(SINGLE, tmp_path / "source")
    package = "com.example.reporting.transactions.imports.batch.entries"
    for path in (source / "src/main").rglob("*.java"):
        path.write_text(
            path.read_text().replace("package demo;", f"package {package};")
        )
    store = analyze(source)
    audit, files = generate(store)
    body = sections(files["README.md"])
    assert "戻り値" in body["architecture"]
    assert all(
        len(row) <= 80 or not row.strip().removeprefix("- ").count(" ")
        for row in body["architecture"].splitlines()
    )
    assert not read_claims(body, store, audit, files)


@pytest.mark.parametrize("registered", ["specs", "integration/src/test/java"])
def test_configured_test_source_without_a_known_annotation(
    tmp_path, syntax, registered
):
    source = shutil.copytree(SINGLE, tmp_path / "repo")
    pom = source / "pom.xml"
    pom.write_text(
        pom.read_text().replace(
            "</project>",
            f"<build><testSourceDirectory>{registered}</testSourceDirectory></build></project>",
        )
    )
    shutil.rmtree(source / "src/test")
    folder = source / registered / "demo"
    folder.mkdir(parents=True)
    for name in ("Helper", "FakeTest"):
        (folder / f"{name}.java").write_text(f"package demo; class {name} {{}}")
    ctx = acquisition(source)
    output, summary, body = proposal(source, tmp_path, ctx)
    assert "mvn test" in body["test"]
    assert all(
        term not in body["test"]
        for term in ["JUnit Jupiter のテスト", "件", "Helper", "FakeTest"]
    )
    assert "test" in summary["missing"]
    result = run_verification(source, ctx, from_dir=output)
    assert publication(result)["decision"] == "PARTIAL"
    assert not result.report["executed_tests"]
    assert result.audit.guidance.test_sources == [registered]
    assert result.store.modules == ["."]
    shutil.rmtree(folder)
    assert f"{registered}/" not in generate(analyze(source))[1]["README.md"]
