"""A trusted plan, independently fixed expectations and live synthetic rechecks."""

import hashlib
import json
import shutil
from pathlib import Path

import pytest
from reactor import SOURCE

from proofreadme.__main__ import main
from proofreadme.single import run

FIXTURES = Path("fixtures").absolute()
REFERENCE = {"dataset": str(FIXTURES), "case_id": "reactor"}


def manifest(tmp_path, cases):
    path = tmp_path / "plan.json"
    path.write_text(json.dumps({"cases": cases}))
    return path


@pytest.fixture
def summary(monkeypatch, capsys):
    def invoke(path, code=0):
        monkeypatch.setattr(
            "sys.argv",
            ["proofreadme", "summarize-publication", "--manifest", str(path)],
        )
        assert main() == code
        raw = capsys.readouterr().out
        assert "privateValue" not in raw and str(path.parent) not in raw
        return json.loads(raw), raw

    return invoke


@pytest.fixture
def complete(tmp_path):
    data = json.loads((FIXTURES / "verification/reactor.json").read_bytes())
    data["execution"] = {
        "target": data["target"],
        "module": "api",
        "run_id": "web-verify-12",
        "ci_sha256": "280a2222c8ff69be6a408eff16966aae502683e91d6a837cf0b54dd8d64e4049",
    }
    ctx = tmp_path / "context.json"
    ctx.write_text(json.dumps(data))
    run(SOURCE, tmp_path / "valid", context=ctx)
    return {
        "repo": str(SOURCE.absolute()),
        "context": ctx.name,
        "from_dir": "valid",
        "reference": REFERENCE,
    }


def test_live_decisions_and_known_required_groups(tmp_path, complete, summary, syntax):
    repo = FIXTURES / "evaluation/mixed/source"
    ctx = FIXTURES / "verification/mixed.json"
    run(repo, tmp_path / "mixed", context=ctx)
    partial = {
        "repo": str(repo),
        "context": str(ctx),
        "from_dir": "mixed",
        "reference": {"dataset": str(FIXTURES), "case_id": "mixed"},
    }
    forged = shutil.copytree(tmp_path / "valid", tmp_path / "forged")
    readme = forged / "README.md"
    readme.write_text(readme.read_text().replace("GET /accounts/{id}", "privateValue"))
    stale = json.loads((tmp_path / "context.json").read_bytes())
    stale["target"]["commit"] = "f" * 40
    (tmp_path / "stale.json").write_text(json.dumps(stale))
    cases = {
        "ok": complete,
        "partial": partial,
        "forged": dict(complete, from_dir="forged"),
        "stale": dict(complete, context="stale.json"),
        "missing": dict(complete, from_dir="missing"),
        "failed": dict(complete, from_dir=None),
        "invalid": {"decision": "COMPLETE"},
    }
    report, raw = summary(manifest(tmp_path, cases), 1)
    assert report["totals"] == {
        "planned": 7,
        "generated": 4,
        "COMPLETE": 1,
        "PARTIAL": 1,
        "REJECT": 2,
        "not_evaluated": 3,
        "warnings": {},
        "markdown_checked": 2,
        "issues": {
            "claim_mismatch": 1,
            "snapshot_mismatch": 1,
            "missing_output": 1,
            "generation_failed": 1,
            "invalid_case": 1,
        },
        "scored": 2,
        "unscored": 5,
        "errors": 0,
        "coverage": {
            "numerator": 5,
            "denominator": 22,
            "unscored": 16,
            "rate": 5 / 22,
        },
        "handwritten_changes": None,
        "handwritten_checked": 0,
    }
    rows = {r["case_id"]: r for r in report["cases"]}
    assert list(rows) == sorted(cases)
    assert rows["ok"]["decision"] == "COMPLETE"
    assert rows["ok"]["coverage"] == {"numerator": 4, "denominator": 4, "rate": 1}
    assert rows["partial"]["decision"] == "PARTIAL"
    assert rows["partial"]["coverage"] == {
        "numerator": 1,
        "denominator": 2,
        "rate": 0.5,
    }
    assert rows["partial"]["module_coverage"]["rate"] == 1
    for name in ("forged", "stale", "failed", "missing", "invalid"):
        assert rows[name]["decision"] == (
            "REJECT" if name in ("forged", "stale") else None
        )
        assert rows[name]["errors"] is rows[name]["coverage"] is None
    assert summary(manifest(tmp_path, dict(reversed(cases.items()))), 1)[1] == raw
    assert "privateValue" in readme.read_text()  # rechecks never overwrite a proposal


def test_independent_fact_mismatch_does_not_drive_policy(
    tmp_path, complete, summary, syntax
):
    # Remove permission for one fact cited in both overview and features.
    root = tmp_path / "reference"
    (root / "analysis").mkdir(parents=True)
    (root / "generation").mkdir()
    shutil.copy(FIXTURES / "analysis/reactor.json", root / "analysis")
    rules = json.loads((FIXTURES / "generation/manifest.json").read_bytes())
    rules["cases"]["reactor"]["features"].remove("account-get")
    (root / "generation/manifest.json").write_text(json.dumps(rules))
    complete["reference"] = {"dataset": "reference", "case_id": "reactor"}
    report, _ = summary(manifest(tmp_path, {"case": complete}))
    row = report["cases"][0]
    assert row["decision"] == "COMPLETE"
    assert row["errors"] == report["totals"]["errors"] == 1
    assert row["coverage"] == {"numerator": 3, "denominator": 4, "rate": 0.75}
    assert row["module_coverage"]["rate"] == 1


def test_missing_or_bad_reference_is_not_zero(tmp_path, complete, summary, syntax):
    no_reference = {k: v for k, v in complete.items() if k != "reference"}
    bad = dict(complete, reference={"dataset": "absent", "case_id": "reactor"})
    report, _ = summary(manifest(tmp_path, {"free": no_reference, "bad": bad}), 1)
    totals = report["totals"]
    assert totals["COMPLETE"] == 2 and totals["not_evaluated"] == 0
    assert totals["errors"] is totals["coverage"] is None
    assert totals["scored"] == 0 and totals["unscored"] == 2
    assert [r["score_failure"] for r in report["cases"]] == [
        "invalid_reference",
        "no_reference",
    ]
    assert (
        summary(manifest(tmp_path, {"free": no_reference}))[0]["totals"]["errors"]
        is None
    )


def test_count_only_changed_handwritten_bytes(tmp_path, complete, summary, syntax):
    repo = shutil.copytree(SOURCE, tmp_path / "project")
    original = b"privateValue\r\n"
    (repo / "README.md").write_bytes(original)
    record = json.loads((tmp_path / "context.json").read_bytes())
    record["managed"] = {
        "initialize": True,
        "readme_sha256": hashlib.sha256(original).hexdigest(),
        "managed_sha256": None,
        "images": {},
    }
    ctx = tmp_path / "managed.json"
    ctx.write_text(json.dumps(record))
    run(repo, tmp_path / "unchanged", context=ctx)
    cases = {}
    for name in ("unchanged", "outside", "inside", "ambiguous"):
        cases[name] = dict(complete, repo="project", context=ctx.name, from_dir=name)
        if name == "unchanged":
            continue
        copy = shutil.copytree(tmp_path / "unchanged", tmp_path / name)
        path = copy / "README.md"
        old, new = {
            "outside": (original, b"privateValue\n"),
            "inside": (b"GET /accounts/{id}", b"GET /fake"),
            "ambiguous": (b"proofreadme:end", b"missing"),
        }[name]
        path.write_bytes(path.read_bytes().replace(old, new))
    report, _ = summary(manifest(tmp_path, cases), 1)
    assert report["totals"]["handwritten_changes"] == 1
    assert report["totals"]["handwritten_checked"] == 3
    assert report["totals"]["COMPLETE"] == 1 and report["totals"]["REJECT"] == 3
    assert {r["case_id"]: r["handwritten_changes"] for r in report["cases"]} == {
        "unchanged": 0,
        "inside": 0,
        "outside": 1,
        "ambiguous": None,
    }
    assert (repo / "README.md").read_bytes() == original


def test_500_cases_keep_invalid_inputs_and_redact_failures(tmp_path, complete, syntax):
    from proofreadme.publication_summary import summarize_publication

    (tmp_path / "bad.json").write_text("privateValue")
    cases = {f"case-{i}": None for i in range(496)}
    cases["bad"] = dict(complete, context="bad.json")
    cases["untrusted"] = dict(complete, context=str(SOURCE.absolute() / "ci.json"))
    cases["missing"] = dict(complete, from_dir=None)
    cases["good"] = complete
    report = summarize_publication(manifest(tmp_path, cases))
    totals = report["totals"]
    assert totals["planned"] == len(report["cases"]) == 500
    assert totals["COMPLETE"] == 1 and totals["not_evaluated"] == 499
    assert totals["issues"] == {
        "invalid_case": 496,
        "invalid_context": 1,
        "unsafe_inputs": 1,
        "generation_failed": 1,
    }
    assert "privateValue" not in json.dumps(report)


def test_no_context_or_executable_from_a_different_target(tmp_path, complete, syntax):
    from proofreadme.publication_summary import summarize_publication

    other = tmp_path / "other"
    other.mkdir()
    shutil.copy(tmp_path / "context.json", other)
    cases = {
        "first": dict(complete, context="other/context.json"),
        "other": dict(complete, repo="other", from_dir=None),
    }
    report = summarize_publication(manifest(tmp_path, cases))
    assert report["totals"]["not_evaluated"] == 2 and not syntax
    assert report["cases"][0]["issues"] == ["unsafe_inputs"]

    cases["first"] = complete
    node = other / "node"
    node.touch()
    report = summarize_publication(manifest(tmp_path, cases), node=node)
    assert report["totals"]["not_evaluated"] == 2 and not syntax
    assert report["cases"][0]["issues"] == ["unsafe_tool_path"]


def test_no_scored_outputs_keep_required_group_count(tmp_path, complete, summary):
    report, _ = summary(
        manifest(tmp_path, {"failed": dict(complete, from_dir=None)}), 1
    )
    totals = report["totals"]
    assert totals["errors"] is None and totals["coverage"] == {
        "numerator": None,
        "denominator": 4,
        "unscored": 4,
        "rate": None,
    }


def test_verification_error_keeps_later_criteria(
    tmp_path, complete, summary, syntax, monkeypatch
):
    from proofreadme import publication_summary

    live = publication_summary.run_verification

    def fail_one(*args, **kwargs):
        if kwargs["from_dir"].name == "broken":
            raise RuntimeError("privateValue")
        return live(*args, **kwargs)

    monkeypatch.setattr(publication_summary, "run_verification", fail_one)
    shutil.copytree(tmp_path / "valid", tmp_path / "broken")
    cases = {"broken": dict(complete, from_dir="broken"), "good": complete}
    report, _ = summary(manifest(tmp_path, cases), 1)
    assert report["totals"]["COMPLETE"] == report["totals"]["not_evaluated"] == 1
    assert report["totals"]["issues"] == {"verification_error": 1}
    assert report["totals"]["coverage"]["denominator"] == 8


def test_invalid_case_retains_only_safe_independent_expectations(
    tmp_path, summary, syntax
):
    incomplete = {
        "repo": str(SOURCE.absolute()),
        "context": str(FIXTURES / "verification/reactor.json"),
        "reference": REFERENCE,
    }
    cases = {"failed": dict(incomplete, from_dir=None), "invalid": incomplete}
    report, _ = summary(manifest(tmp_path, cases), 1)
    totals = report["totals"]
    assert totals["planned"] == totals["not_evaluated"] == totals["unscored"] == 2
    assert totals["issues"] == {"generation_failed": 1, "invalid_case": 1}
    assert totals["coverage"] == {
        "numerator": None,
        "denominator": 8,
        "unscored": 8,
        "rate": None,
    }
    invalid = report["cases"][1]
    assert invalid["score_failure"] == "invalid_case"
    assert invalid["required_features"] == 4
    assert invalid["errors"] is invalid["coverage"] is invalid["decision"] is None
    assert not syntax


@pytest.mark.parametrize("source", ["in_tree", "linked", "malformed"])
def test_invalid_case_cannot_supply_untrusted_gold(tmp_path, summary, source):
    root = tmp_path / "untrusted"
    (root / "analysis").mkdir(parents=True)
    path = root / "analysis/reactor.json"
    if source == "linked":
        path.symlink_to(FIXTURES / "analysis/reactor.json")
    else:
        shutil.copy(FIXTURES / "analysis/reactor.json", path)
    invalid = {
        "repo": "untrusted" if source == "in_tree" else str(SOURCE.absolute()),
        "reference": {"dataset": "untrusted", "case_id": "reactor"}
        if source != "malformed"
        else {"dataset": "privateValue"},
    }
    report, _ = summary(manifest(tmp_path, {"invalid": invalid}), 1)
    assert report["totals"]["coverage"] is None
    assert report["cases"][0]["required_features"] is None
    assert report["cases"][0]["score_failure"] == "invalid_case"


def test_managed_lone_cr_rejected_with_unknown_handwriting(
    tmp_path, complete, summary, syntax, monkeypatch, capsys
):
    repo = shutil.copytree(SOURCE, tmp_path / "project")
    record = json.loads((tmp_path / "context.json").read_bytes())
    record["managed"] = {
        "initialize": True,
        "readme_sha256": None,
        "managed_sha256": None,
        "images": {},
    }
    ctx = tmp_path / "managed.json"
    ctx.write_text(json.dumps(record))
    bundle = tmp_path / "managed"
    run(repo, bundle, context=ctx)
    (bundle / "README.md").write_bytes(
        b"intro\r\r<!-- proofreadme:start -->\rtext\r<!-- proofreadme:end -->"
    )
    case = dict(complete, repo="project", context=ctx.name, from_dir="managed")
    report, _ = summary(manifest(tmp_path, {"tampered": case}), 1)
    row = report["cases"][0]
    assert row["decision"] == "REJECT"
    assert row["issues"] == ["managed_change_scope"]
    assert row["handwritten_changes"] is None
    monkeypatch.setattr(
        "sys.argv",
        [
            "proofreadme",
            "verify-readme",
            "--repo",
            str(repo),
            "--context",
            str(ctx),
            "--from-dir",
            str(bundle),
        ],
    )
    assert main() == 1
    checked = json.loads(capsys.readouterr().out)
    assert checked["publication"]["decision"] == "REJECT"
    assert checked["issues"] == ["managed_change_scope"]
    assert checked["handwritten_changes"] is None and not syntax


def test_generated_count_is_independent_of_context_and_cache(
    tmp_path, complete, summary, syntax
):
    cases = {
        "absent": dict(complete, context="missing.json"),
        "no_key": {k: v for k, v in complete.items() if k != "context"},
        "bad_type": dict(complete, parent_cache=1),
        "inside": dict(complete, context=str(SOURCE.absolute() / "ci.json")),
        "bad_cache": dict(complete, parent_cache=str(SOURCE.absolute())),
        "alias": dict(complete, from_dir="alias", context="missing.json"),
    }
    (tmp_path / "alias").symlink_to(tmp_path / "valid")
    report, _ = summary(manifest(tmp_path, cases), 1)
    assert report["totals"]["generated"] == 5
    assert {r["case_id"]: r["generated"] for r in report["cases"]} == {
        "absent": True,
        "no_key": True,
        "bad_type": True,
        "inside": True,
        "bad_cache": True,
        "alias": False,
    }
    assert report["totals"]["not_evaluated"] == 6 and not syntax


def test_ai_digest_and_maven_profile_are_independent_per_row(
    tmp_path, monkeypatch, summary, syntax
):
    from reactor import context

    from proofreadme.analysis.scanner import scan

    repo = shutil.copytree(SOURCE, tmp_path / "source")
    pom = repo / "api/pom.xml"
    pom.write_text(
        pom.read_text().replace(
            "</project>",
            """<profiles><profile>
        <id>audit</id><dependencies><dependency><groupId>org.demo</groupId>
        <artifactId>extra</artifactId><version>7</version><scope>test</scope></dependency>
        </dependencies></profile></profiles></project>""",
        )
    )
    record = context(repo)
    snapshot = scan(repo, maven_profile="audit")
    for target in (record.source, record.target, record.execution.target):
        target.profile = "audit"
        target.snapshot = snapshot.id
    key = tmp_path / "trusted.json"
    key.write_text(record.model_dump_json())
    for name in ("URL", "TIMEOUT", "MAX_CALLS", "RETRIES"):
        monkeypatch.delenv(f"PROOFREADME_OLLAMA_{name}", raising=False)
    monkeypatch.setenv("PROOFREADME_MODEL", "ollama:example")

    def model(provider, name, url, secret, system, prompt, output):
        request = json.loads(prompt)
        return output(
            version="proposal-1",
            request_id=request["request_id"],
            features=request["selected"],
            descriptions=[],
        )

    monkeypatch.setattr("proofreadme.connection.ask", model)
    info = run(repo, tmp_path / "proposal", context=key, ai=True, maven_profile="audit")
    monkeypatch.setattr(
        "proofreadme.connection.ask", lambda *a: pytest.fail("unexpected inference")
    )
    ok = {
        "repo": "source",
        "context": key.name,
        "from_dir": "proposal",
        "ai_digest": info["ai_digest"],
        "maven_profile": "audit",
        "reference": REFERENCE,
    }
    args = manifest(
        tmp_path,
        {
            "ok": ok,
            "wrong": dict(ok, ai_digest="1" * 64),
            "omitted": dict(ok, maven_profile=None),
        },
    )
    result, raw = summary(args, 1)
    assert result["totals"]["COMPLETE"] == 1
    assert result["totals"]["REJECT"] == 2
    assert result["totals"]["not_evaluated"] == 0
    assert result["totals"]["scored"] == 1
    assert result["totals"]["coverage"]["denominator"] == 12
    assert info["ai_digest"] not in raw
    assert summary(args, 1)[1] == raw
