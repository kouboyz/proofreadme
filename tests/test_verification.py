import hashlib
import json
import shutil
from pathlib import Path

import pytest

from proofreadme.analysis import analyze
from proofreadme.generation import generate, save
from proofreadme.publication_report import publication
from proofreadme.verification import Context, run_verification

SOURCE = Path("fixtures/analysis/reactor/source")
SECTIONS = ("badges", "overview", "features", "tree", "architecture", "build", "test")


def context(source=SOURCE):
    identity = {
        "repository": "reactor",
        "commit": "1" * 40,
        "profile": "default",
        "environment": "synthetic",
        "snapshot": analyze(source, "reactor").snapshot,
        "modules": [".", "api", "batch", "common"],
    }
    return Context.model_validate(
        {
            "target": identity,
            "source": identity,
            "execution": {
                "target": identity,
                "module": "api",
                "run_id": "web-verify-12",
                "ci_sha256": hashlib.sha256(
                    (source / "ci.json").read_bytes()
                ).hexdigest(),
            },
        }
    )


@pytest.fixture
def syntax(monkeypatch):
    calls = []

    def check(markdown, diagram):
        calls.append((markdown, diagram))
        return {
            "markdownlint": "passed",
            "mermaid": "passed" if diagram else "not_applicable",
        }

    monkeypatch.setattr("proofreadme.verification.checks.check_syntax", check)
    return calls


@pytest.fixture
def bundle(tmp_path):
    store = analyze(SOURCE, "reactor")
    folder = tmp_path / "sample"
    save(folder, *generate(store), store)
    return folder


def test_trace_all_seven_and_preserve_output(syntax, bundle):
    a = run_verification(SOURCE, context())
    b = run_verification(SOURCE, context(), from_dir=bundle)
    assert a.report == b.report
    assert a.report["final"] == "verified"
    assert a.report["sections"] == dict.fromkeys(SECTIONS, "verified")
    assert a.report["snapshot_matches"] and a.report["safety_passed"]
    assert a.report["executed_tests"] and a.report["excluded"]
    assert len(syntax) == 2 and syntax[0][1].startswith("flowchart LR")
    assert (bundle / "README.md").read_text() == a.files["README.md"]


@pytest.mark.parametrize(
    "field, value",
    [
        ("commit", "2" * 40),
        ("snapshot", "2" * 64),
        ("modules", ["api"]),
        ("repository", "other"),
        ("profile", "prod"),
        ("environment", "other"),
    ],
)
@pytest.mark.parametrize("origin", ["source", "execution"])
def test_freshness_requires_both_bindings(syntax, field, value, origin):
    ctx = context()
    bound = ctx.source if origin == "source" else ctx.execution.target
    setattr(bound, field, value)
    result = run_verification(SOURCE, ctx)
    assert not result.report["snapshot_matches"]
    assert result.report["final"] == "blocked"
    assert not result.files and not syntax


@pytest.mark.parametrize(
    "field, value",
    [("module", "common"), ("run_id", "another-run"), ("ci_sha256", "0" * 64)],
)
def test_run_binding(syntax, field, value):
    ctx = context()
    setattr(ctx.execution, field, value)
    assert not run_verification(SOURCE, ctx).report["snapshot_matches"]


@pytest.mark.parametrize(
    "section, original, replacement",
    [
        ("badges", "![Java]", "![Kafka]"),
        ("overview", "があります。", "を毎晩実行します。"),
        ("features", "公開レコード", "非公開型"),
        ("tree", "`api/`", "`../other/`"),
        ("architecture", "-->", "<--"),
        ("architecture", "`api` から `common`", "`common` から `api`"),
        ("build", "mvn -B verify", "mvn install"),
        ("test", "3件", "30件"),
    ],
)
def test_changed_claim_rejected_before_external_tools(
    syntax, bundle, section, original, replacement
):
    path = bundle / "README.md"
    path.write_text(path.read_text().replace(original, replacement))
    result = run_verification(SOURCE, context(), from_dir=bundle)
    assert result.report["final"] == "blocked"
    assert result.report["sections"][section] == "contradiction"
    assert not result.files and not syntax
    assert len(result.report["attempts"]) == 1


@pytest.mark.parametrize(
    "filename", ["other.md", "badges/new.svg", "badges/java.svg", "README.md"]
)
def test_secret_and_changed_scope_do_not_leak(syntax, bundle, filename):
    path = bundle / filename
    path.write_text("password=privateValue")
    result = run_verification(SOURCE, context(), from_dir=bundle)
    assert result.report["final"] == "blocked" and not result.report["safety_passed"]
    assert (
        not result.files
        and not syntax
        and "privateValue" not in json.dumps(result.report)
    )


def test_link_is_not_read(syntax, bundle):
    path = bundle / "README.md"
    path.unlink()
    path.symlink_to(SOURCE.absolute() / "ci.json")
    assert not run_verification(SOURCE, context(), from_dir=bundle).report[
        "safety_passed"
    ]


def test_unattested_run_is_omitted_and_rechecked(syntax):
    ctx = context()
    ctx.execution = None
    result = run_verification(SOURCE, ctx)
    assert result.report["final"] == "incomplete"
    assert len(syntax) == 2
    assert "mvn" in syntax[0][0] and "mvn" not in syntax[1][0]
    assert (
        result.report["sections"]["test"]
        == result.report["sections"]["build"]
        == "missing"
    )
    assert not result.report["executed_tests"]
    assert result.report["attempts"][0]["issues"] == ["unattested_run"]
    assert "unverified_run" in {e["reason"] for e in result.report["excluded"]}


def test_cannot_repair_external_bundle_by_overwriting_it(syntax, bundle):
    ctx = context()
    ctx.execution = None
    result = run_verification(SOURCE, ctx, from_dir=bundle)
    assert result.report["final"] == "blocked"
    assert "mvn" in (bundle / "README.md").read_text()


def test_unresolved_input_reanalyzed_once(syntax, tmp_path):
    source = shutil.copytree(SOURCE, tmp_path / "input")
    (source / "Bad.java").write_text("public class Invalid {")
    ctx = context(source)
    result = run_verification(source, ctx)
    assert result.report["final"] != "verified"
    assert [a["issues"] for a in result.report["attempts"]] == [["extraction_gap"]] * 2
    assert len(syntax) == 2


def test_attested_failed_tests_are_not_missing(syntax, tmp_path):
    source = shutil.copytree(SOURCE, tmp_path / "input")
    path = source / "ci.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "exit_code": 1}))
    result = run_verification(source, context(source))
    assert result.report["final"] == "blocked" and result.report["executed_tests"]
    assert result.report["sections"]["test"] == "contradiction"


@pytest.mark.parametrize("state", ["unavailable", "failed"])
def test_external_validation_fails_closed(monkeypatch, state):
    monkeypatch.setattr(
        "proofreadme.verification.checks.check_syntax",
        lambda *_: {"markdownlint": "passed", "mermaid": state},
    )
    result = run_verification(SOURCE, context())
    assert result.report["final"] == "blocked" and not result.files


def test_regeneration_is_not_exempt(monkeypatch):
    ctx = context()
    ctx.execution = None

    def check(markdown, diagram):
        return {
            "markdownlint": "passed" if "mvn" in markdown else "failed",
            "mermaid": "passed",
        }

    monkeypatch.setattr("proofreadme.verification.checks.check_syntax", check)
    result = run_verification(SOURCE, ctx)
    assert result.report["final"] == "blocked" and not result.files


def test_maximum_two_retries_total_and_fallback(syntax):
    class Invalid:
        def __init__(self):
            self.calls = []

        def complete(self, **request):
            self.calls.append(json.loads(request["prompt"]))
            return (
                "privateValue"
                if len(self.calls) == 1
                else '{"features":[999],"overview":[]}'
            )

    ctx = context()
    ctx.execution = None
    model = Invalid()
    result = run_verification(SOURCE, ctx, model=model)
    assert len(model.calls) == 3
    assert model.calls[-1]["previous_error"] == "unknown_id"
    assert result.report["ai"] == {
        "failures": ["invalid_format", "unknown_id", "unknown_id"],
        "retries": 2,
        "fallback": True,
    }
    assert "privateValue" not in json.dumps(result.report)
    assert result.report["final"] == "incomplete"
    assert "GET /accounts" in result.files["README.md"]


@pytest.mark.parametrize(
    "path, old, new, section",
    [
        ("README.md", "mvn -B verify", "mvn install", "build"),
        ("README.md", "3件", "10件", "test"),
        ("README.md", "GET /accounts/{id}", "GET /unknown", "overview"),
        ("README.md", "Accounts.java", "Missing.java", "tree"),
        ("README.md", "-->", "<--", "architecture"),
        ("README.md", "Java import", "Maven 依存", "architecture"),
        ("README.md", "![Java]", "![Kafka]", "badges"),
        ("README.md", "# `reactor`", "# `unrelated`", None),
        (
            "README.md",
            "`api/` 配下の `Accounts.java`",
            "`api/`\n- `Accounts.java`",
            "tree",
        ),
        ("badges/java.svg", "#116457", "url(https://example.invalid/paint)", "badges"),
        ("README.md", "`api` に HTTP", "`batch` に HTTP", "overview"),
        ("README.md", "があります。", "を毎晩実行します。", "overview"),
        ("README.md", "公開レコード", "非公開型", "features"),
        ("README.md", "`common` の公開", "`api` の公開", "features"),
        (
            "README.md",
            "## ディレクトリ",
            "- `POST /extra`\n\n## ディレクトリ",
            "features",
        ),
        ("README.md", "配下の", "配下の秘密の", "tree"),
        ("README.md", "CI は", "mvn install を実行します。CI は", "build"),
        ("README.md", "上記のビルド", "別のビルド", "test"),
        ("README.md", "![Java]", "Kafka と ![Java]", "badges"),
        ("badges/java.svg", ">Java</text>", ">Kafka</text>", "badges"),
        ("badges/java.svg", "</svg>", "<script>test()</script></svg>", "badges"),
    ],
)
def test_claims_independent_of_rendering(syntax, monkeypatch, path, old, new, section):
    from proofreadme.generation import render

    def broken(*args):
        files = render(*args)
        assert old in files[path]
        files[path] = files[path].replace(old, new)
        return files

    monkeypatch.setattr("proofreadme.verification.render", broken)
    monkeypatch.setattr("proofreadme.verification.checks.render", broken)
    result = run_verification(SOURCE, context())
    assert result.report["final"] == "blocked"
    if section:
        assert result.report["sections"][section] == "contradiction"
    else:
        assert result.report["issues"] == ["invalid_document"]
    assert not syntax


def test_cli_roundtrip_and_protected_inputs(tmp_path, monkeypatch, syntax, capsys):
    from proofreadme.__main__ import main

    path = tmp_path / "context.json"
    ctx = context()
    ctx.execution = None
    path.write_text(ctx.model_dump_json())
    args = [
        "proofreadme",
        "verify-readme",
        "--repo",
        str(SOURCE),
        "--context",
        str(path),
    ]
    folder = tmp_path / "new"
    monkeypatch.setattr("sys.argv", [*args, "--save-dir", str(folder)])
    assert main() == 0
    report = json.loads(capsys.readouterr().out)
    assert report["final"] == "incomplete"
    assert "mvn" not in (folder / "README.md").read_text()
    monkeypatch.setattr("sys.argv", [*args, "--from-dir", str(folder)])
    assert main() == 0
    assert json.loads(capsys.readouterr().out)["sections"] == report["sections"]
    for output in [path, folder / "audit.json", SOURCE / "ci.json"]:
        monkeypatch.setattr(
            "sys.argv", [*args, "--from-dir", str(folder), "--output", str(output)]
        )
        with pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code == 2


def test_small_pool_omission_blocks_candidate(syntax):
    class Short:
        def complete(self, **request):
            return '{"overview":[1],"features":[1]}'

    result = run_verification(SOURCE, context(), model=Short())
    assert result.report["final"] == "blocked"
    assert result.report["issues"] == ["incomplete_features"]


def test_untrusted_commands_not_safe_even_on_intermediate_attempt(syntax):
    ctx = context()
    ctx.execution = None
    result = run_verification(SOURCE, ctx)
    first, last = result.report["attempts"]
    assert not first["safety_passed"] and last["safety_passed"]


def test_saved_mismatch_is_not_fixed_by_matching_forged_audit(syntax, bundle):
    original = (bundle / "audit.json").read_bytes()
    for name in ("audit.json", "evidence.json"):
        path = bundle / name
        data = json.loads(path.read_bytes())
        data["snapshot"] = "0" * 64
        path.write_text(json.dumps(data))
        result = run_verification(SOURCE, context(), from_dir=bundle)
        assert result.report["final"] == "blocked" and not result.files and not syntax
        (bundle / "audit.json").write_bytes(original)


def test_snapshot_changes_during_second_pass_are_detected(
    syntax, tmp_path, monkeypatch
):
    source = shutil.copytree(SOURCE, tmp_path / "source")
    ctx = context(source)
    ctx.execution = None

    def change_source(*args):
        (source / "ci.json").write_text("{}")
        return {"markdownlint": "passed", "mermaid": "passed"}

    monkeypatch.setattr("proofreadme.verification.checks.check_syntax", change_source)
    result = run_verification(source, ctx)
    assert result.report["final"] == "blocked"
    assert result.report["issues"] == ["snapshot_mismatch"]
    assert not result.files


def test_read_back_xml_step_parents_and_all_benchmark_sections():
    from proofreadme.generation import render
    from proofreadme.generation.ai import reconstruct
    from proofreadme.generation.selection import prepare
    from proofreadme.verification.checks import sections
    from proofreadme.verification.claims import read_claims

    for root in [Path("fixtures"), Path("fixtures/benchmark")]:
        cases = json.loads((root / "analysis/manifest.json").read_text())["cases"]
        assert len(cases) == 5
        for case in cases:
            name = case["case_id"]
            store = analyze(root / case["dataset"] / name / "source", name)
            audit, files = generate(store)
            assert (
                read_claims(sections(files["README.md"]), store, audit, files) == set()
            )
            if name == "sparse":
                bad = files["README.md"].replace(
                    "提供機能は未確認", "毎晩実行します。提供機能は未確認"
                )
                assert read_claims(sections(bad), store, audit, files) == {"overview"}
            if name == "batch-many":
                pool = prepare(store)
                ids = [
                    i
                    for i, f in enumerate(pool.candidates, 1)
                    if f.object == "readInvoices"
                ]
                assert len(ids) == 2
                audit = reconstruct(
                    store, pool, "both", {"features": ids, "overview": ids}
                )
                files = render(store, audit)
                assert not read_claims(
                    sections(files["README.md"]), store, audit, files
                )
                bad = files["README.md"].replace(
                    "Job `exportInvoices`", "Job `validateInvoices`"
                )
                assert read_claims(sections(bad), store, audit, files) == {
                    "overview",
                    "features",
                }


@pytest.mark.parametrize("kind", ["source", "symlink", "directory"])
def test_cli_bad_report_path_fails_before_writing_bundle(
    tmp_path, monkeypatch, syntax, kind
):
    from proofreadme.__main__ import main

    source = shutil.copytree(SOURCE, tmp_path / "repo")
    path = tmp_path / "context.json"
    path.write_text(context(source).model_dump_json())
    folder = tmp_path / "new"
    output = source / "ci.json"
    if kind == "symlink":
        output = tmp_path / "linked.json"
        output.symlink_to(tmp_path / "missing.json")
    if kind == "directory":
        output = tmp_path / "taken.json"
        output.mkdir()
    monkeypatch.setattr(
        "sys.argv",
        [
            "proofreadme",
            "verify-readme",
            "--repo",
            str(source),
            "--context",
            str(path),
            "--save-dir",
            str(folder),
            "--output",
            str(output),
        ],
    )
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 2
    assert not folder.exists() and not syntax


def test_reactor_local_mapping_never_reaches_verified_readme(syntax, tmp_path):
    source = shutil.copytree(SOURCE, tmp_path / "input")
    web = source / "api/src/main/java/demo/web"
    path = web / "Accounts.java"
    original = path.read_text()
    path.write_text(original.replace("annotation.GetMapping;", "annotation.*;"))
    (web / "Local.java").write_text(
        "package demo.web; @interface GetMapping { String path(); }"
    )

    result = run_verification(source, context(source))
    assert result.report["final"] == "blocked"
    assert [a["issues"] for a in result.report["attempts"]] == [["extraction_gap"]] * 2
    assert not result.files
    assert len(syntax) == 2
    assert all("/accounts/{id}" not in markdown for markdown, _ in syntax)

    path.write_text(original)
    result = run_verification(source, context(source))
    assert result.report["final"] == "verified"
    assert "GET /accounts/{id}" in result.files["README.md"]


def assert_batch_gap(source, syntax, name):
    result = run_verification(source, context(source))
    verdict = publication(result)
    assert verdict["input"]["snapshotMatches"] and verdict["input"]["hasExecutedTests"]
    assert verdict["decision"] == "REJECT"
    assert result.report["final"] == "blocked" and not result.files
    assert [a["issues"] for a in result.report["attempts"]] == [["extraction_gap"]] * 2
    assert len(syntax) == 2 and all(name not in markdown for markdown, _ in syntax)
    store = analyze(source, "reactor")
    assert [i.reason for i in store.unresolved] == ["unresolved_batch_builder"]
    assert {f.object for f in store.facts if f.fact_type in {"job", "step"}} == {
        "reconcileAccounts",
        "checkAccount",
    } - {name}


@pytest.mark.parametrize(
    "kind, name, members",
    [
        (
            "Job",
            "reconcileAccounts",
            """static class Job {}
            static class JobBuilder {
                JobBuilder(String name, JobRepository repository) {}
                JobBuilder start(Step step) { return this; }
                Job build() { return new Job(); }
            }""",
        ),
        (
            "Step",
            "checkAccount",
            """static class Step {}
            static class StepBuilder {
                StepBuilder(String name, JobRepository repository) {}
                StepBuilder tasklet(org.springframework.batch.core.step.tasklet.Tasklet t,
                                    PlatformTransactionManager tx) { return this; }
                Step build() { return new Step(); }
            }""",
        ),
    ],
)
def test_reactor_batch_shadowing_blocks_publication(
    syntax, tmp_path, kind, name, members
):
    source = shutil.copytree(SOURCE, tmp_path / "input")
    path = source / "batch/src/main/java/demo/jobs/Reconcile.java"
    batch = "org.springframework.batch.core"
    java = path.read_text().replace(", Step check)", f", {batch}.Step check)")
    java = java.rstrip()[:-1] + members + "\n}"
    path.write_text(java)

    assert_batch_gap(source, syntax, name)

    # Keep the nested types. Qualify both references in the affected method.
    path.write_text(
        java.replace(f"public {kind} ", f"public {batch}.{kind} ").replace(
            f"new {kind}Builder(", f"new {batch}.{kind.lower()}.builder.{kind}Builder("
        )
    )
    verified = run_verification(source, context(source))
    assert verified.report["final"] == "verified"
    assert publication(verified)["decision"] == "COMPLETE"
    assert name in verified.files["README.md"]


def test_reactor_batch_package_peer_and_static_import(syntax, tmp_path):
    source = shutil.copytree(SOURCE, tmp_path / "input")
    path = source / "batch/src/main/java/demo/jobs/Reconcile.java"
    java = (
        path.read_text()
        .replace("core.Job;", "core.*;")
        .replace(
            "import org.springframework.batch.core.Step;",
            "import static org.springframework.batch.repeat.RepeatStatus.*;",
        )
        .replace("return RepeatStatus.FINISHED;", "return FINISHED;")
    )
    path.write_text(java)
    peer = source / "common/src/main/java/demo/jobs/Job.java"
    peer.parent.mkdir()
    peer.write_text("package demo.jobs; public class Job {}")
    assert_batch_gap(source, syntax, "reconcileAccounts")

    # Single-type imports win over a package peer in another compilation unit.
    path.write_text(
        java.replace("core.*;", "core.*; import org.springframework.batch.core.Job;")
    )
    verified = run_verification(source, context(source))
    assert publication(verified)["decision"] == "COMPLETE"
    assert "reconcileAccounts" in verified.files["README.md"]
    assert "checkAccount" in verified.files["README.md"]


@pytest.mark.parametrize("shadow", ["base", "org"])
def test_reactor_batch_inherited_wildcard(syntax, tmp_path, shadow):
    source = shutil.copytree(SOURCE, tmp_path / "input")
    path = source / "batch/src/main/java/demo/jobs/Reconcile.java"
    java = path.read_text().replace(
        "package demo.jobs;", "package demo.jobs; import static demo.jobs.Alias.*;"
    )
    job = "public static class Job {}"
    builder = """public static class JobBuilder {
        JobBuilder(String name, JobRepository repository) {}
        JobBuilder start(Step step) { return this; }
        Job build() { return new Job(); }
    }"""
    if shadow == "base":
        java = java.replace("class Reconcile", "class Reconcile extends Base")
        members = "public static class Base {" + job + builder + "}"
    else:
        java = java.replace(
            "public Job ", "public org.springframework.batch.core.Job "
        ).replace(
            "new JobBuilder(",
            "new org.springframework.batch.core.job.builder.JobBuilder(",
        )
        members = f"""public static class org {{
            public static class springframework {{ public static class batch {{
                public static class core {{ {job}
                    public static class job {{ public static class builder {{ {builder} }} }}
                }}
            }} }}
        }}"""
    path.write_text(
        java + "class Alias extends Parent {} class Parent {" + members + "}"
    )
    assert_batch_gap(source, syntax, "reconcileAccounts")
