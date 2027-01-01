"""Single-repository diagnostics must neither attest to a run nor change the bundle."""

import json
import re
import shutil
from pathlib import Path

import pytest
from reactor import SOURCE, context
from test_single import cli

from proofreadme.publication_report import publication
from proofreadme.single import run
from proofreadme.verification import run_verification


def read_report(summary):
    path = Path(summary["feedback"])
    assert path.name == "feedback.json"
    assert path.parent.parent == Path("/tmp").resolve()
    assert path.parent.stat().st_mode & 0o077 == 0
    assert path.parent != Path(summary["readme"]).parent
    raw = path.read_text()
    shutil.rmtree(path.parent)
    assert not re.search(r"(?i)private|reactor|[a-f0-9]{40}|\.java|\.xml|/|\\", raw)
    return json.loads(raw)


def test_feedback_only_by_request_and_deterministic(tmp_path):
    repo = tmp_path / "PrivateRepo"
    src = repo / "src/main/java/privatepkg"
    src.mkdir(parents=True)
    for n in reversed(range(7)):
        (src / f"Private{n}.java").write_text(
            f"package privatepkg; public class Private{n} {{}}"
        )
    test = repo / "src/test/java/privatepkg"
    test.mkdir(parents=True)
    (test / "PrivateTest.java").write_text(
        "package privatepkg; public class PrivateTest {}"
    )
    before = {p: p.read_bytes() for p in repo.rglob("*") if p.is_file()}
    baseline = tmp_path / "baseline"
    normal = cli(tmp_path, "--repo", repo, "--output-dir", baseline)
    assert normal.returncode == 0
    assert set(json.loads(normal.stdout)) == {"readme", "missing", "unresolved"}
    reports = []
    for name in ("first", "second"):
        output = tmp_path / name
        result = cli(repo, "--feedback", "--no-ai", "--output-dir", output)
        assert result.returncode == 0, result.stderr
        reports.append(read_report(json.loads(result.stdout)))

        def contents(folder):
            return {
                p.relative_to(folder): p.read_bytes()
                for p in folder.rglob("*")
                if p.is_file()
            }

        assert contents(baseline) == contents(output)
    assert reports[0] == reports[1]
    data = reports[0]
    assert data["schema"] == "feedback-1"
    assert data["publication"] == "not_evaluated"
    assert data["ai"]["mode"] == "disabled"
    assert data["analysis"]["unresolved"]["count"] == 0
    features = data["features"]
    assert features["eligible"] == 7
    assert features["shown"] == features["selected"] == 5
    assert features["modules"] == {"eligible": 1, "shown": 1}
    assert features["omissions"] == {"feature_limit": 2}
    evidence = json.loads((baseline / "evidence.json").read_text())
    audit = json.loads((baseline / "audit.json").read_text())
    rows = features["items"]
    assert len(rows) == features["detected"]
    assert len({r["ref"] for r in rows}) == len(rows)
    for row in rows:
        fact = evidence["facts"][int(row["ref"][1:]) - 1]
        assert row["kind"] == fact["fact_type"] == "java_type"
        if row.get("position"):
            assert (
                audit["sections"]["features"][row["position"] - 1]["fact_id"]
                == fact["id"]
            )
            assert fact["usage"] == "production"
        else:
            assert row["reason"] == (
                "feature_limit" if fact["usage"] == "production" else "out_of_scope"
            )
    assert {p: p.read_bytes() for p in repo.rglob("*") if p.is_file()} == before


def test_exit_one_still_gets_diagnostics(tmp_path):
    repo = tmp_path / "src"
    repo.mkdir()
    (repo / "pom.xml").write_text("<project>private-value")
    (repo / "Private Name.java").write_text("private")
    result = cli(
        repo,
        "--feedback",
        "--maven-profile",
        "private",
        "--output-dir",
        tmp_path / "out",
    )
    assert result.returncode == 1
    summary = json.loads(result.stdout)
    data = read_report(summary)
    assert data["options"]["maven_profile"]
    assert data["analysis"]["unresolved"]["count"] == summary["unresolved"] > 0
    assert data["features"]["modules"] == {"eligible": 0, "shown": 0}
    assert (
        cli(
            repo,
            "--feedback",
            "--evidence",
            tmp_path / "out/evidence.json",
            "--output-dir",
            tmp_path / "bad",
        ).returncode
        == 2
    )
    assert not (tmp_path / "bad").exists()


@pytest.mark.parametrize(
    "execution, expected", [(True, "COMPLETE"), (False, "PARTIAL")]
)
def test_feedback_never_authorizes_publication(tmp_path, syntax, execution, expected):
    ctx = context()
    if not execution:
        ctx.execution = None
    record = tmp_path / "private.json"
    record.write_text(ctx.model_dump_json())
    out = tmp_path / "out"
    data = read_report(run(SOURCE, out, context=record, feedback=True))
    assert data["options"]["context"]
    assert data["commands"]["test"]["execution"] == (
        "confirmed" if execution else "none"
    )
    assert data["publication"] == "not_evaluated"
    assert (
        publication(run_verification(SOURCE, ctx, from_dir=out))["decision"] == expected
    )
    (out / "feedback.json").write_text('{"decision":"COMPLETE"}')
    assert (
        publication(run_verification(SOURCE, ctx, from_dir=out))["decision"] == "REJECT"
    )


def test_template_distinguishes_selection_from_rendering(tmp_path):
    template = tmp_path / "Private.md"
    template.write_text("# Private\n\n## ビルド\n")
    info = run(SOURCE, tmp_path / "out", template=template, feedback=True)
    data = read_report(info)
    assert data["options"]["template"]
    assert data["features"]["shown"] == 0 < data["features"]["selected"]
    assert data["commands"]["build"]["rendered"]
    assert not data["commands"]["test"]["rendered"]


def test_unfilled_feature_alias_is_unpublished_on_direct_and_replay(
    tmp_path, monkeypatch
):
    def reply(provider, model, url, key, system, prompt, output):
        request = json.loads(prompt)
        return output(
            version="proposal-1",
            features=request["selected"],
            request_id=request["request_id"],
            descriptions=[],
        )

    monkeypatch.setenv("PROOFREADME_MODEL", "ollama:private-model")
    monkeypatch.setattr("proofreadme.connection.ask", reply)
    template = tmp_path / "private.md"
    template.write_text("# Demo\n\n## 機能一覧\n")
    out = tmp_path / "out"
    direct = read_report(run(SOURCE, out, ai=True, template=template, feedback=True))
    assert (out / "README.md").read_text().strip().endswith("未確認")
    assert direct["ai"]["mode"] == "direct"
    assert direct["ai"]["calls"] == 1
    assert direct["features"]["selected"] == 4
    assert direct["features"]["shown"] == 0
    assert direct["features"]["omissions"] == {"template": 4}
    monkeypatch.setattr("proofreadme.connection.ask", lambda *_: pytest.fail("offline"))
    replay = read_report(
        run(
            SOURCE,
            tmp_path / "replay",
            replay=out / "audit.json",
            template=template,
            feedback=True,
        )
    )
    assert replay["ai"]["mode"] == "replay"
    assert replay["ai"]["calls"] == 0
    assert replay["features"] == direct["features"]


def test_withheld_profile_without_readme_notice_is_diagnosed(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pom.xml").write_text(
        "<project><modelVersion>4.0.0</modelVersion>"
        "<groupId>demo</groupId><artifactId>app</artifactId><version>1</version>"
        "<profiles><profile><id>private</id></profile></profiles></project>"
    )
    data = read_report(run(repo, tmp_path / "out", feedback=True))
    assert data["commands"]["build"]["source"] == "none"
    assert data["commands"]["build"]["omissions"] == {}
    assert data["analysis"]["lifecycle_reasons"] == {"unresolved_profile": 1}
