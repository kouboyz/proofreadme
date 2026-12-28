import hashlib
import os
import shutil
import subprocess
import tomllib
from pathlib import Path
from zipfile import ZipFile

import pytest

from tools.release_build import build

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def project(tmp_path, monkeypatch):
    for name in ("pyproject.toml", "uv.lock"):
        shutil.copyfile(name, tmp_path / name)
    shutil.copytree("proofreadme", tmp_path / "proofreadme")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("UV_OFFLINE", "1")
    monkeypatch.setenv("UV_PYTHON_DOWNLOADS", "never")
    return tomllib.loads(Path("pyproject.toml").read_text())["project"]["version"]


def test_release_contains_installer_wheel_and_locked_runtime_dependencies(project):
    out = Path("reports/release")
    build(f"v{project}", out)
    wheel = out / f"proofreadme-{project}-py3-none-any.whl"
    constraints = out / "constraints.txt"
    installer = out / "install.sh"
    assert set(out.iterdir()) == {installer, wheel, constraints}
    subprocess.run(["sh", "-n", installer], check=True)
    for asset in (wheel, constraints):
        assert hashlib.sha256(asset.read_bytes()).hexdigest() in installer.read_text()
    with ZipFile(wheel) as archive:
        assert "proofreadme/__main__.py" in archive.namelist()
        scripts = archive.read(f"proofreadme-{project}.dist-info/entry_points.txt")
        assert b"proofreadme.__main__:main" in scripts
    pins = constraints.read_text()
    assert "pydantic==" in pins and "--hash=sha256:" in pins
    assert all(f"{name}==" not in pins for name in ("proofreadme", "pytest", "ruff"))
    with pytest.raises(FileExistsError):
        build(f"v{project}", out)
    assert constraints.read_text() == pins


@pytest.mark.parametrize(
    "fault", ["", "auth", "download", "wheel", "constraints.txt", "install", "version"]
)
def test_readme_installer(project, tmp_path, monkeypatch, fault):
    out = tmp_path / "dist"
    build(f"v{project}", out)
    binaries = tmp_path / "mock bin"
    binaries.mkdir()
    gh = binaries / "gh"
    shutil.copyfile(ROOT / "tests/gh-release-stub.sh", gh)
    uv = binaries / "uv"
    uv.write_text(
        """#!/bin/sh
set -eu
test -z "${GH_TOKEN:-}${GITHUB_TOKEN:-}"
case "$1 $2" in
  "tool install")
    echo "$PWD" > "$MOCK_DIST/attempt"
    test "$*" = "tool install --no-config --no-build --python 3.13 --constraints constraints.txt ./proofreadme-${MOCK_TAG#v}-py3-none-any.whl"
    test "$FAULT" != install ;;
  "tool dir") echo "$MOCK_DIST" ;;
  *) exit 2 ;;
esac
"""
    )
    cli = out / "proofreadme"
    cli.write_text(
        """#!/bin/sh
set -eu
test "$1" = --version
test "$FAULT" != version || { echo 'proofreadme 0.0.0'; exit; }
echo "proofreadme ${MOCK_TAG#v}"
"""
    )
    for path in (gh, uv, cli):
        path.chmod(0o700)
    monkeypatch.setenv("PATH", f"{binaries}:{os.environ['PATH']}")
    monkeypatch.setenv("MOCK_DIST", str(out))
    monkeypatch.setenv("MOCK_TAG", f"v{project}")
    monkeypatch.setenv("FAULT", fault)
    monkeypatch.setenv("GH_TOKEN", "test-only")
    monkeypatch.setenv("GITHUB_TOKEN", "test-only")
    if fault in ("wheel", "constraints.txt"):
        path = next(out.glob("*.whl")) if fault == "wheel" else out / fault
        path.write_bytes(b"corrupt")
    command = (
        "gh release download -R github.com/kouboyz/proofreadme -p install.sh -O - | sh"
    )
    assert command in (ROOT / "README.md").read_text()
    result = subprocess.run(
        ["sh", "-c", command], check=False, capture_output=True, text=True, timeout=15
    )
    assert (result.returncode == 0) == (not fault), result.stderr
    attempt = out / "attempt"
    assert attempt.exists() == (fault in ("", "install", "version"))
    if attempt.exists():
        assert not Path(attempt.read_text().strip()).exists()
    if not fault:
        assert f"proofreadme {project}" in result.stdout
    elif fault in ("wheel", "constraints.txt"):
        assert "SHA-256" in result.stderr
    assert "test-only" not in result.stdout + result.stderr


@pytest.mark.parametrize(
    ("tag", "version"),
    [
        ("0.1.0", "0.1.0"),
        ("v01.2.3", "01.2.3"),
        ("v0.1.0rc1", "0.1.0rc1"),
        ("v1000000000.1.0", "1000000000.1.0"),
        ("v1.2.3", "0.1.0"),
    ],
)
def test_invalid_or_mismatched_tag_stops_before_build(
    tmp_path, monkeypatch, tag, version
):
    monkeypatch.chdir(tmp_path)
    Path("pyproject.toml").write_text(
        f'[project]\nname="proofreadme"\nversion="{version}"'
    )
    out = Path("dist")
    with pytest.raises(ValueError):
        build(tag, out)
    assert not out.exists()


def test_stale_lockfile_cannot_produce_release(project):
    config = Path("pyproject.toml")
    config.write_text(
        config.read_text().replace(f'version = "{project}"', 'version = "99.98.97"')
    )
    out = Path("dist")
    with pytest.raises(subprocess.CalledProcessError):
        build("v99.98.97", out)
    assert not out.exists()
