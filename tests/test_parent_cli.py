"""Offline entry points use the same parent inventory on every pass."""

import hashlib
import json

import pytest

from proofreadme.__main__ import main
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


@pytest.mark.parametrize("shared", ["output", "input"])
def test_pilot_requires_disjoint_cache_before_starting_workers(tmp_path, shared):
    cache = tmp_path / "cache"
    cache.mkdir()
    archives = cache / "archives" if shared == "input" else tmp_path / "archives"
    output = cache / "results" if shared == "output" else tmp_path / "results"
    with pytest.raises(ValueError):
        oss_pilot.pilot(archives, output, parent_cache=cache)
    assert not output.exists()
