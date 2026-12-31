"""A managed acquisition and an independently attested synthetic API run."""

import hashlib
import json
import shutil
from pathlib import Path

import pytest
from reactor import SOURCE, context

from proofreadme.__main__ import main
from proofreadme.analysis.evidence import digest
from proofreadme.generation import save
from proofreadme.publication_report import publication
from proofreadme.verification import Context, run_verification


@pytest.fixture
def record():
    data = json.loads(Path("fixtures/verification/reactor.json").read_bytes())
    for target in (data["target"], data["source"]):
        target["repository"] = "demo-reactor"
    data["execution"] = {
        "target": data["target"].copy(),
        "module": "api",
        "run_id": "web-verify-12",
        "ci_sha256": "280a2222c8ff69be6a408eff16966aae502683e91d6a837cf0b54dd8d64e4049",
    }
    return data


@pytest.fixture
def cli(monkeypatch, capsys):
    def invoke(*args, code=0):
        monkeypatch.setattr("sys.argv", ["proofreadme", *map(str, args)])
        if code == 2:
            with pytest.raises(SystemExit) as error:
                main()
            assert error.value.code == 2
            assert "privateValue" not in capsys.readouterr().err
            return
        assert main() == code
        return json.loads(capsys.readouterr().out)

    return invoke


def contents(directory):
    return {
        p.relative_to(directory): p.read_bytes()
        for p in directory.rglob("*")
        if p.is_file()
    }


@pytest.mark.parametrize("attested", [False, True])
def test_acquired_reactor_round_trip(cli, tmp_path, record, attested, pipeline_syntax):
    if not attested:
        record["execution"] = None
    path = tmp_path / "context.json"
    path.write_text(json.dumps(record))
    args = ("--repo", SOURCE, "--context", path)
    out = tmp_path / "generated"
    summary = cli("generate", *args, "--output-dir", out)
    assert summary["unresolved"] == 0
    assert summary["missing"] == ([] if attested else ["build", "test"])
    original = contents(out)
    audit = json.loads((out / "audit.json").read_bytes())
    store = json.loads((out / "evidence.json").read_bytes())
    markdown = (out / "README.md").read_text()
    assert markdown.startswith("# `demo-reactor`\n")
    assert audit["repository"] == store["repository"] == "demo-reactor"
    assert audit["snapshot"] == store["snapshot"] == record["target"]["snapshot"]
    canonical = json.dumps(record, sort_keys=True, separators=(",", ":")).encode()
    assert audit["context_digest"] == hashlib.sha256(canonical).hexdigest()
    if attested:
        test_body = markdown.split("## テスト\n\n")[1].strip()
        assert audit["guidance"]["test_sources"] == ["api/src/test/java"]
        assert test_body.endswith("ビルド時に実行（`api`、3件）。")
        assert test_body.count("3件") == 1
    else:
        assert "mvn -B verify" not in markdown and "mvn -pl api -am test" in markdown
        assert markdown.count("設定上の手順（実行未確認）") == 2
        assert "unverified_run" in {item["reason"] for item in audit["excluded"]}
    path.write_text(json.dumps(record, indent=2, sort_keys=True))
    report = cli("verify-readme", *args, "--from-dir", out)
    assert report["version"] == "2"
    assert report["context_digest"] == audit["context_digest"]
    assert report["publication"]["decision"] == ("COMPLETE" if attested else "PARTIAL")
    assert report["publication"]["input"]["hasExecutedTests"] is attested
    assert contents(out) == original
    second = tmp_path / "verified"
    saved = cli("verify-readme", *args, "--save-dir", second)
    assert contents(second) == original
    assert saved["output_digest"] == report["output_digest"]
    assert cli("verify-readme", *args, "--from-dir", second) == report


@pytest.mark.parametrize(
    "key, value",
    [
        ("commit", "1" * 40),
        ("snapshot", "0" * 64),
        ("modules", ["api"]),
        ("profile", "privateValue"),
        ("environment", "production"),
        ("module", "batch"),
        ("run_id", "another"),
        ("ci_sha256", "0" * 64),
    ],
)
def test_conflicting_acquisition_never_generates_or_passes(
    cli, record, tmp_path, syntax, key, value
):
    path = tmp_path / "context.json"
    path.write_text(json.dumps(record))
    args = ("--repo", SOURCE, "--context", path)
    out = tmp_path / "bundle"
    cli("generate", *args, "--output-dir", out)
    run = record["execution"]
    (run if key in run else run["target"])[key] = value
    path.write_text(json.dumps(record))
    rejected = tmp_path / "rejected"
    cli("generate", *args, "--output-dir", rejected, code=2)
    assert not rejected.exists()
    report = cli("verify-readme", *args, "--from-dir", out, code=1)
    assert report["publication"]["decision"] == "REJECT"
    assert report["issues"] == ["snapshot_mismatch"] and not syntax


@pytest.mark.parametrize("key", ["commit", "profile", "environment", "digest", "omit"])
def test_consistent_substitution_or_removed_binding_cannot_pass(
    cli, record, tmp_path, syntax, key
):
    path = tmp_path / "context.json"
    path.write_text(json.dumps(record))
    args = ("--repo", SOURCE, "--context", path)
    out = tmp_path / "bundle"
    cli("generate", *args, "--output-dir", out)
    if key in ("digest", "omit"):
        audit = out / "audit.json"
        data = json.loads(audit.read_bytes())
        del data["context_digest"]
        if key == "digest":
            data["context_digest"] = "f" * 64
        audit.write_text(json.dumps(data))
    else:
        for target in (
            record["target"],
            record["source"],
            record["execution"]["target"],
        ):
            target[key] = "a" * 40 if key == "commit" else "another"
        path.write_text(json.dumps(record))
    before = contents(out)
    report = cli("verify-readme", *args, "--from-dir", out, code=1)
    assert report["publication"]["decision"] == "REJECT"
    assert report["issues"] == [
        "missing_context_binding" if key == "omit" else "context_mismatch"
    ]
    assert contents(out) == before and not syntax


def test_legacy_audit_never_proves_a_bound_context(cli, record, tmp_path, syntax):
    record["execution"] = None
    path = tmp_path / "context.json"
    path.write_text(json.dumps(record))
    ctx = Context.model_validate(record)
    legacy = run_verification(SOURCE, ctx, bind_context=False)
    assert legacy.report["version"] == "1"
    folder = tmp_path / "legacy"
    save(folder, legacy.audit, legacy.files, legacy.store)
    default = run_verification(SOURCE, ctx, from_dir=folder)
    assert default.report["issues"] == ["missing_context_binding"]
    assert publication(default)["decision"] == "REJECT"
    replay = run_verification(SOURCE, ctx, from_dir=folder, bind_context=False)
    assert replay.report["version"] == "1"
    assert publication(replay)["decision"] == "PARTIAL"
    report = cli(
        "verify-readme",
        "--repo",
        SOURCE,
        "--context",
        path,
        "--from-dir",
        folder,
        code=1,
    )
    assert report["publication"]["decision"] == "REJECT"
    assert report["issues"] == ["missing_context_binding"]
    legacy.report["version"] = "2"
    assert publication(legacy)["decision"] == "REJECT"


def test_live_publication_rechecks_bound_digest(record, tmp_path, syntax):
    ctx = Context.model_validate(record)
    result = run_verification(SOURCE, ctx, bind_context=True)
    assert publication(result)["decision"] == "COMPLETE"
    folder = tmp_path / "bundle"
    save(folder, result.audit, result.files, result.store)
    result.audit.context_digest = "f" * 64
    result.report["output_digest"] = digest([result.files, result.audit.model_dump()])
    assert publication(result)["decision"] == "REJECT"
    for target in (ctx.target, ctx.source, ctx.execution.target):
        target.commit = "a" * 40
    stale = run_verification(SOURCE, ctx, from_dir=folder)
    assert publication(stale)["decision"] == "REJECT"
    assert stale.report["issues"] == ["context_mismatch"]


def test_saved_audit_cannot_downgrade_verification_by_removing_digest(
    record, tmp_path, syntax
):
    ctx = Context.model_validate(record)
    generated = run_verification(SOURCE, ctx)
    assert generated.report["version"] == "2"
    folder = tmp_path / "bundle"
    save(folder, generated.audit, generated.files, generated.store)
    checked = run_verification(SOURCE, ctx, from_dir=folder)
    assert checked == generated
    assert publication(checked)["decision"] == "COMPLETE"
    legacy = run_verification(SOURCE, ctx, from_dir=folder, bind_context=False)
    assert publication(legacy)["decision"] == "REJECT"
    syntax.clear()
    for target in (ctx.target, ctx.source, ctx.execution.target):
        target.commit = "a" * 40
    stale = run_verification(SOURCE, ctx, from_dir=folder)
    assert stale.report["issues"] == ["context_mismatch"]
    assert publication(stale)["decision"] == "REJECT"
    path = folder / "audit.json"
    audit = json.loads(path.read_bytes())
    del audit["context_digest"]
    path.write_text(json.dumps(audit))
    stripped = run_verification(SOURCE, ctx, from_dir=folder)
    assert publication(stripped)["decision"] == "REJECT"
    assert stripped.report["version"] == "2"
    assert stripped.report["issues"] == ["missing_context_binding"]
    assert not stripped.files and not syntax


@pytest.mark.parametrize(
    "field,value,decision", [("tests_run", 0, "PARTIAL"), ("exit_code", 1, "REJECT")]
)
def test_zero_or_failed_tests_are_not_success(
    cli, tmp_path, syntax, field, value, decision
):
    source = shutil.copytree(SOURCE, tmp_path / "repo")
    ci = source / "ci.json"
    data = json.loads(ci.read_bytes())
    data[field] = value
    ci.write_text(json.dumps(data))
    path = tmp_path / "context.json"
    path.write_text(context(source).model_dump_json())
    args = ("--repo", source, "--context", path)
    out = tmp_path / "bundle"
    cli("generate", *args, "--output-dir", out)
    test_body = (out / "README.md").read_text().split("## テスト")[1]
    assert "実行しました" not in test_body
    if field == "tests_run":
        assert "`api` のテスト実行数は 0 件です。成功は未確認です。" in test_body
    else:
        assert "`api` の CI は失敗しました（終了コード 1）。" in test_body
        assert "テスト実行数は 3 件" in test_body
    report = cli(
        "verify-readme", *args, "--from-dir", out, code=int(decision == "REJECT")
    )
    assert report["publication"]["decision"] == decision


def test_context_is_managed_and_only_for_standard_sources(cli, tmp_path, record):
    source = shutil.copytree(SOURCE, tmp_path / "repo")
    path = tmp_path / "context.json"
    path.write_text(json.dumps(record))
    inside = source / ".context.json"
    shutil.copyfile(path, inside)
    alias = tmp_path / "alias"
    alias.symlink_to(inside)
    out = tmp_path / "bundle"
    for candidate in (inside, alias, tmp_path / "absent"):
        cli(
            "generate",
            "--repo",
            source,
            "--context",
            candidate,
            "--output-dir",
            out,
            code=2,
        )
        assert not out.exists()
    for option in (
        ("--template", path),
        ("--ai",),
        ("--replay", path),
        ("--evidence", path),
    ):
        cli("generate", "--context", path, "--output-dir", out, *option, code=2)
        assert not out.exists()
