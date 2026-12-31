"""Offline entry points use the same parent inventory on every pass."""

import hashlib
import json
import shutil

import pytest
from reactor import SOURCE

from proofreadme.__main__ import main
from proofreadme.paths import overlaps
from tools import oss_pilot, oss_reference


@pytest.fixture
def project(tmp_path, monkeypatch):
    from proofreadme import parent_poms

    source = tmp_path / "source"
    source.mkdir()
    cache = tmp_path / "cache"
    cache.mkdir()
    header = "<project><modelVersion>4.0.0</modelVersion>"
    coords = "<groupId>demo</groupId><artifactId>base</artifactId><version>1</version>"
    pom = f"{header}{coords}<packaging>pom</packaging></project>".encode()
    pin = parent_poms.ParentPin(
        gav="demo:base:1",
        url="https://repo.maven.apache.org/maven2/demo/base/1/base-1.pom",
        sha256=hashlib.sha256(pom).hexdigest(),
    )
    # uv can hard-link the installed package to its wheel cache.
    original = tmp_path / "wheel-cache.json"
    original.write_text(json.dumps({pin.gav: pin.sha256}))
    installed = tmp_path / "parent_pins.json"
    installed.hardlink_to(original)
    monkeypatch.setattr(parent_poms, "MANIFEST", installed)
    (cache / f"{pin.sha256}.pom").write_bytes(pom)
    (source / "pom.xml").write_text(
        f"{header}<parent>{coords}<relativePath/></parent>"
        "<artifactId>service</artifactId></project>"
    )
    return source, cache, pin


def test_cli_uses_cache_for_analysis_and_verification(
    project, tmp_path, monkeypatch, capsys, pipeline_syntax
):
    source, cache, pin = project
    args = ["--repo", str(source), "--parent-cache", str(cache)]
    monkeypatch.setattr("sys.argv", ["proofreadme", "analyze", *args])
    assert main() == 0
    store = json.loads(capsys.readouterr().out)
    assert store["external_parents"][0]["chain"] == [pin.model_dump()]
    generated = tmp_path / "generated"
    command = ["proofreadme", "generate", *args, "--output-dir", str(generated)]
    monkeypatch.setattr("sys.argv", command)
    assert main() == 0
    assert json.loads(capsys.readouterr().out)["unresolved"] == 0
    assert json.loads((generated / "evidence.json").read_bytes()) == store
    target = {
        "repository": "local",
        "commit": "1" * 40,
        "snapshot": store["snapshot"],
        "modules": ["."],
        "profile": "default",
        "environment": "synthetic",
    }
    context = tmp_path / "context.json"
    context.write_text(
        json.dumps({"target": target, "source": target, "execution": None})
    )
    verify = ["proofreadme", "verify-readme", *args, "--context", str(context)]
    bundle = tmp_path / "bundle"
    monkeypatch.setattr("sys.argv", [*verify, "--save-dir", str(bundle)])
    assert main() == 0
    assert json.loads(capsys.readouterr().out)["final"] == "incomplete"
    monkeypatch.setattr("sys.argv", [*verify, "--from-dir", str(bundle)])
    assert main() == 0
    assert json.loads(capsys.readouterr().out)["final"] == "incomplete"
    monkeypatch.setattr("sys.argv", [*verify, "--from-dir", str(generated)])
    assert main() == 1
    assert json.loads(capsys.readouterr().out)["issues"] == ["missing_context_binding"]
    monkeypatch.setattr("sys.argv", [*verify, "--from-dir", str(bundle)])
    (cache / f"{pin.sha256}.pom").write_bytes(b"invalid")
    assert main() == 1
    assert json.loads(capsys.readouterr().out)["issues"] == ["snapshot_mismatch"]


def test_pilot_keeps_uncited_maven_evidence_separate_from_scoring(
    tmp_path, project, monkeypatch, pipeline_syntax
):
    source, cache, pin = project
    (tmp_path / "features.json").write_text('{"json":[]}')
    monkeypatch.setattr(oss_reference, "DATA", tmp_path)
    row, _ = oss_pilot.measure(
        source, "json", (1, 0), tmp_path / "output", parent_cache=cache
    )
    analysis = row["analysis"]
    assert analysis["external_parents"][0]["chain"] == [pin.model_dump()]
    maven = {f["relation"]: f for f in analysis["maven_facts"]}
    assert set(maven) == {"maven_project", "inherits_external"}
    assert maven["inherits_external"]["value"] == "demo:base:1"
    declaration = maven["maven_project"]
    assert declaration["file"] == "pom.xml" and declaration["symbol"] == "service"
    assert declaration["value"] == "demo:service:1" and declaration["usage"] == "build"
    assert row["publication"]["decision"] == "PARTIAL"
    assert row["evaluation"]["errors"] == [0, 1]
    (claim,) = row["evaluation"]["claims"]
    assert claim["evidence_id"] == declaration["evidence_id"]


def test_recheck_reads_the_cache_again_on_retry(project, tmp_path, monkeypatch):
    source, cache, pin = project
    pom = source / "pom.xml"
    pom.write_text(
        pom.read_text().replace(
            "</project>", "<profiles><profile/></profiles></project>"
        )
    )
    (tmp_path / "features.json").write_text('{"json":[]}')
    monkeypatch.setattr(oss_reference, "DATA", tmp_path)

    def remove_parent(*args):
        (cache / f"{pin.sha256}.pom").unlink()
        return {"markdownlint": "passed", "mermaid": "not_applicable"}

    monkeypatch.setattr("proofreadme.verification.checks.check_syntax", remove_parent)
    row, _ = oss_pilot.measure(
        source, "json", (1, 0), tmp_path / "output", parent_cache=cache
    )
    assert [a["issues"] for a in row["verification"]["attempts"]] == [
        ["extraction_gap"],
        ["snapshot_mismatch"],
    ]
    assert row["publication"]["decision"] == "REJECT"


@pytest.mark.parametrize(
    ("command", "option", "name"),
    [
        ("analyze", "--output", "report.json"),
        ("generate", "--output-dir", "out"),
        ("generate", "--context", "context.json"),
        ("generate", "--template", "template.md"),
        ("generate", "--replay", "audit.json"),
        ("verify-readme", "--output", "report.json"),
        ("verify-readme", "--save-dir", "new"),
        ("verify-readme", "--from-dir", "saved"),
        ("verify-readme", "--context", "context.json"),
    ],
)
def test_cli_protects_cache_even_through_aliases(
    tmp_path, monkeypatch, command, option, name, capsys
):
    cache = tmp_path / "cache"
    cache.mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(cache, target_is_directory=True)
    args = [
        "proofreadme",
        command,
        "--repo",
        str(tmp_path / "source"),
        "--parent-cache",
        str(cache),
        option,
        str(alias / name),
    ]
    if command == "verify-readme" and option != "--context":
        args.extend(["--context", str(tmp_path / "acquisition.json")])
    monkeypatch.setattr("sys.argv", args)
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 2
    assert "親POM" in capsys.readouterr().err.splitlines()[-1]
    assert not list(cache.iterdir())


def test_cache_alias_after_missing_component_is_not_a_destination(
    tmp_path, monkeypatch, capsys
):
    source, cache = tmp_path / "source", tmp_path / "cache"
    source.mkdir()
    cache.mkdir()
    alias = tmp_path / "CACHE"
    if not alias.exists():
        # Exercise the CLI on case-sensitive filesystems too.
        alias.symlink_to(cache, target_is_directory=True)
    assert alias.samefile(cache)
    args = [
        "proofreadme",
        "generate",
        "--repo",
        str(source),
        "--parent-cache",
        str(cache),
    ]
    output = tmp_path / "missing/../CACHE/out"
    monkeypatch.setattr("sys.argv", [*args, "--output-dir", str(output)])
    with pytest.raises(SystemExit, match="2"):
        main()
    assert "親POM" in capsys.readouterr().err.splitlines()[-1]
    assert not list(cache.iterdir())
    assert not (tmp_path / "missing").exists()


def test_normalized_output_identity_is_checked_on_case_sensitive_filesystems(tmp_path):
    protected = tmp_path / "context.json"
    protected.touch()
    (tmp_path / "alias.json").hardlink_to(protected)
    assert overlaps(tmp_path / "missing/../alias.json", protected)
    assert not overlaps(tmp_path / "missing/../new.json", protected)


@pytest.mark.parametrize("shared", ["output", "input"])
def test_pilot_requires_disjoint_cache_before_starting_workers(tmp_path, shared):
    cache = tmp_path / "cache"
    cache.mkdir()
    archives = cache / "archives" if shared == "input" else tmp_path / "archives"
    output = cache / "results" if shared == "output" else tmp_path / "results"
    with pytest.raises(ValueError):
        oss_pilot.pilot(archives, output, parent_cache=cache)
    assert not output.exists()


def test_cache_is_not_used_with_saved_evidence(project, monkeypatch, tmp_path, capsys):
    repo, cache, _ = project
    evidence = tmp_path / "store.json"
    out = tmp_path / "out"
    monkeypatch.setattr(
        "sys.argv",
        [
            "proofreadme",
            "analyze",
            "--repo",
            str(repo),
            "--output",
            str(evidence),
            "--parent-cache",
            str(cache),
        ],
    )
    assert main() == 0
    monkeypatch.setattr(
        "sys.argv",
        [
            "proofreadme",
            "generate",
            "--evidence",
            str(evidence),
            "--output-dir",
            str(out),
            "--parent-cache",
            str(cache),
        ],
    )
    with pytest.raises(SystemExit, match="2"):
        main()
    assert "--parent-cache" in capsys.readouterr().err.splitlines()[-1]
    assert not out.exists()


def test_template_and_replay_share_parent_snapshot(project, tmp_path, monkeypatch):
    from proofreadme.analysis import analyze
    from proofreadme.single import run

    repo, cache, pin = project
    template = tmp_path / "draft.md"
    template.write_text("## 主要技術")
    monkeypatch.setenv("PROOFREADME_MODEL", "ollama:demo")
    monkeypatch.delenv("PROOFREADME_OLLAMA_URL", raising=False)
    monkeypatch.setattr("proofreadme.connection.ask", lambda *_: pytest.fail("network"))
    expected = analyze(repo, parent_cache=cache)
    first = tmp_path / "ai"
    record = first / "audit.json"
    for name, mode in [
        ("custom", {}),
        ("ai", {"ai": True}),
        ("replay", {"replay": record}),
    ]:
        folder = tmp_path / name
        run(repo, folder, template=template, parent_cache=cache, **mode)
        assert (
            json.loads((folder / "evidence.json").read_bytes()) == expected.model_dump()
        )
        assert (
            json.loads((folder / "batch.json").read_bytes())["snapshot"]
            == expected.snapshot
        )
    (cache / f"{pin.sha256}.pom").unlink()
    with pytest.raises(ValueError):
        run(
            repo, tmp_path / "bad", template=template, parent_cache=cache, replay=record
        )
    assert not (tmp_path / "bad").exists()


@pytest.mark.parametrize("attested", [False, True])
def test_reactor_context_and_external_parent(
    project, tmp_path, monkeypatch, capsys, pipeline_syntax, attested
):
    """The CI run is attested only for api, not for the reactor or its siblings."""
    _, cache, pin = project
    source = shutil.copytree(SOURCE, tmp_path / "reactor")
    pom = source / "pom.xml"
    parent = (
        "<groupId>demo</groupId><artifactId>base</artifactId>"
        "<version>1</version><relativePath/>"
    )
    pom.write_text(
        pom.read_text().replace(
            "</modelVersion>", f"</modelVersion><parent>{parent}</parent>"
        )
    )

    def invoke(command, *args, status=0):
        monkeypatch.setattr("sys.argv", ["proofreadme", command, *map(str, args)])
        assert main() == status
        return json.loads(capsys.readouterr().out)

    repo = ("--repo", source, "--parent-cache", cache)
    data = invoke("analyze", *repo, "--repository", "demo-reactor")
    assert data["external_parents"] == [
        {"file": "pom.xml", "chain": [pin.model_dump()]}
    ]
    target = {
        "repository": "demo-reactor",
        "commit": "a" * 40,
        "snapshot": data["snapshot"],
        "modules": [".", "api", "batch", "common"],
        "profile": "default",
        "environment": "synthetic",
    }
    run = {
        "target": target,
        "module": "api",
        "run_id": "web-verify-12",
        "ci_sha256": "280a2222c8ff69be6a408eff16966aae502683e91d6a837cf0b54dd8d64e4049",
    }
    ctx = tmp_path / "context.json"
    ctx.write_text(
        json.dumps(
            {"target": target, "source": target, "execution": run if attested else None}
        )
    )
    out = tmp_path / "generated"
    args = (*repo, "--context", ctx)
    invoke("generate", *args, "--output-dir", out)
    assert json.loads((out / "evidence.json").read_bytes()) == data
    assert (out / "README.md").read_text().startswith("# `demo-reactor`\n")
    verify = ("verify-readme", *args, "--from-dir", out)
    report = invoke(*verify)
    assert report["publication"]["decision"] == ("COMPLETE" if attested else "PARTIAL")
    assert (
        report["context_digest"]
        == json.loads((out / "audit.json").read_bytes())["context_digest"]
    )
    (cache / f"{pin.sha256}.pom").unlink()
    rejected = invoke(*verify, status=1)
    assert rejected["issues"] == ["snapshot_mismatch"]
    assert rejected["publication"]["decision"] == "REJECT"
