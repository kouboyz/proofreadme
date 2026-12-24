import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REACTOR = Path("fixtures/analysis/reactor/source").resolve()


def cli(repo, *args):
    return subprocess.run(
        [Path(sys.executable).parent / "proofreadme", "generate", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )


def test_one_shot_matches_legacy(tmp_path):
    repo = shutil.copytree(REACTOR, tmp_path / "repo")
    handwritten = repo / "README.md"
    handwritten.write_text("手書き")
    before = list(repo.iterdir())
    result = cli(repo)
    assert result.returncode == 0, result.stderr
    info = json.loads(result.stdout)
    out = Path(info["readme"]).parent
    assert out.is_absolute() and not out.is_relative_to(repo)
    assert info["unresolved"] == 0
    assert "missing" in info
    assert cli(repo, "--output-dir", "../sibling").returncode == 0
    legacy = tmp_path / "legacy"
    evidence = tmp_path / "analyzed.json"
    subprocess.run(
        [
            Path(sys.executable).parent / "proofreadme",
            "analyze",
            "--repo",
            repo,
            "--output",
            evidence,
        ],
        check=True,
    )
    assert cli(repo, "--evidence", evidence, "--output-dir", legacy).returncode == 0
    assert evidence.read_bytes() == (out / "evidence.json").read_bytes()
    expected = {
        p.relative_to(legacy): p.read_bytes() for p in legacy.rglob("*") if p.is_file()
    }
    assert "audit.json" in map(str, expected) and any(
        p.suffix == ".svg" for p in expected
    )
    assert {
        p.relative_to(out): p.read_bytes()
        for p in out.rglob("*")
        if p.is_file() and p.name != "evidence.json"
    } == expected
    assert handwritten.read_text() == "手書き" and list(repo.iterdir()) == before
    assert out.parent == Path("/tmp").resolve() and out.name.startswith("proofreadme-")
    shutil.rmtree(out)


def test_unresolved_and_conflict(tmp_path):
    repo = tmp_path / "input"
    repo.mkdir()
    (repo / "pom.xml").write_text("<project>")
    out = tmp_path / "out"
    args = ["--repo", repo, "--output-dir", out]
    result = cli(tmp_path, *args)
    assert result.returncode == 1
    assert json.loads(result.stdout)["unresolved"] > 0
    assert json.loads(result.stdout)["missing"]
    assert cli(tmp_path, *args).returncode == 2
    assert cli(tmp_path, *args, "--evidence", out / "evidence.json").returncode == 2


@pytest.mark.parametrize(
    "dest",
    ["inside", "existing", "link/new", "missing/../link/new", "link", "../repo/new"],
)
def test_reject_overlap_and_links(tmp_path, dest):
    repo = tmp_path / "repo"
    repo.mkdir()
    (tmp_path / "existing").mkdir()
    (tmp_path / "link").symlink_to(tmp_path / "existing")
    path = repo / dest if dest in ("inside", "../repo/new") else tmp_path / dest
    assert cli(repo, "--output-dir", path).returncode == 2
    assert not list(repo.iterdir()) and not list((tmp_path / "existing").iterdir())
