import shutil
import subprocess
import tomllib
from pathlib import Path
from zipfile import ZipFile

import pytest

from tools.release_build import build


@pytest.fixture
def project(tmp_path, monkeypatch):
    for name in ("pyproject.toml", "uv.lock"):
        shutil.copyfile(name, tmp_path / name)
    shutil.copytree("proofreadme", tmp_path / "proofreadme")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("UV_OFFLINE", "1")
    monkeypatch.setenv("UV_PYTHON_DOWNLOADS", "never")
    return tomllib.loads(Path("pyproject.toml").read_text())["project"]["version"]


def test_release_contains_only_wheel_and_locked_runtime_dependencies(project):
    out = Path("reports/release")
    build(f"v{project}", out)
    wheel = out / f"proofreadme-{project}-py3-none-any.whl"
    constraints = out / "constraints.txt"
    assert set(out.iterdir()) == {wheel, constraints}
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
