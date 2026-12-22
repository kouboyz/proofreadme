import hashlib
import json
import shutil
from pathlib import Path

import pytest

from proofreadme.analysis import analyze
from proofreadme.generation import generate, save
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
    "old, new, section",
    [
        ("mvn -B verify", "mvn install", "build"),
        ("3件", "10件", "test"),
        ("GET /accounts/{id}", "GET /unknown", "overview"),
        ("Accounts.java", "Missing.java", "tree"),
        ("-->", "<--", "architecture"),
        ("Java import", "Maven 依存", "architecture"),
        ("![Java]", "![Kafka]", "badges"),
    ],
)
def test_claims_independent_of_rendering(syntax, monkeypatch, old, new, section):
    from proofreadme.generation import render

    def broken(*args):
        files = render(*args)
        files["README.md"] = files["README.md"].replace(old, new)
        return files

    monkeypatch.setattr("proofreadme.verification.render", broken)
    monkeypatch.setattr("proofreadme.verification.checks.render", broken)
    result = run_verification(SOURCE, context())
    assert result.report["final"] == "blocked"
    assert result.report["sections"][section] == "contradiction"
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
