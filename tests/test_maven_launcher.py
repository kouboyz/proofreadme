"""Observe Maven launchers as data. Test targets and hidden settings stay inert."""

import os
from pathlib import Path

import pytest

from proofreadme.analysis.scanner import MAX_FILE, scan


def launcher(folder, mode=0o755):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "pom.xml").write_text("<project/>")
    path = folder / "mvnw"
    path.write_bytes(b"#!/bin/sh\n# privateValue\nexit 1\n")
    path.chmod(mode)
    return path


def test_launcher_fingerprint_binds_bytes_and_mode_without_loading_a_script(tmp_path):
    path = launcher(tmp_path)
    launcher(tmp_path / "core")
    # A similarly named regular file in the test data is not a project launcher.
    data = tmp_path / "src/test/data"
    data.mkdir(parents=True)
    (data / "mvnw").write_bytes(path.read_bytes())
    (data / "mvnw").chmod(0o755)
    before = scan(tmp_path)
    assert before.wrappers == {".", "core"}
    assert before.maven_overrides == set()
    assert "privateValue" not in repr(before)
    assert before.contents.keys() == {"pom.xml", "core/pom.xml"}
    assert before.id == scan(tmp_path).id

    path.write_bytes(b"#!/bin/sh\n# changedValue\nexit 1\n")
    changed = scan(tmp_path)
    assert changed.id != before.id and changed.wrappers == before.wrappers
    path.chmod(0o744)
    other_mode = scan(tmp_path)
    assert other_mode.id != changed.id and other_mode.wrappers == before.wrappers
    path.chmod(0o644)
    disabled = scan(tmp_path)
    assert disabled.id != changed.id and disabled.wrappers == {"core"}


def test_unrelated_hidden_data_preserves_the_existing_snapshot(tmp_path):
    old = scan(Path("fixtures/analysis/reactor/source"))
    assert old.id == "b821c19261035e9904f4857f1bccc7849a561ebcb7ab8007dc6a34fb4bd257f7"
    before = scan(tmp_path)
    for name in (".git", ".mvn/wrapper"):
        hidden = tmp_path / name
        hidden.mkdir(parents=True)
        (hidden / "maven-wrapper.properties").write_text("privateValue")
    assert before.id == scan(tmp_path).id


@pytest.mark.parametrize("kind", ["symlink", "hardlink", "pipe", "oversized"])
def test_wrapper_must_be_an_independent_bounded_regular_file(tmp_path, kind):
    root = tmp_path / "repo"
    path = launcher(root)
    other = tmp_path / "external"
    path.rename(other)
    if kind == "symlink":
        path.symlink_to(other)
    elif kind == "hardlink":
        path.hardlink_to(other)
    elif kind == "pipe":
        os.mkfifo(path)
    else:
        path.write_bytes(b"a" * (MAX_FILE + 1))
        path.chmod(0o755)
    snapshot = scan(root)
    assert not snapshot.wrappers
    assert len(snapshot.issues) == 1
    assert (
        snapshot.issues[0].reason
        == {
            "symlink": "symlink",
            "hardlink": "unsafe_file",
            "pipe": "unsafe_file",
            "oversized": "size_limit",
        }[kind]
    )
    assert "privateValue" not in repr(snapshot)


@pytest.mark.parametrize("name", ["maven.config", "jvm.config", "extensions.xml"])
def test_override_markers_are_scoped_but_never_read(tmp_path, monkeypatch, name):
    launcher(tmp_path)
    launcher(tmp_path / "app")
    hidden = tmp_path / "app/.mvn"
    hidden.mkdir()
    original = os.open

    def guard(path, *args, **kwargs):
        assert Path(path).name != name
        return original(path, *args, **kwargs)

    monkeypatch.setattr(os, "open", guard)
    before = scan(tmp_path)
    assert before.maven_overrides == set()
    (hidden / name).write_text("privateValue")
    after = scan(tmp_path)
    assert after.maven_overrides == {"app"}
    assert after.id != before.id
    assert not after.issues and "privateValue" not in repr(after)
    assert ".mvn" not in repr(after.contents)


@pytest.mark.parametrize("name", [".mvn", ".mvn/maven.config"])
def test_hidden_launcher_settings_never_follow_links(tmp_path, name):
    root = tmp_path / "repo"
    launcher(root)
    path = root / name
    path.parent.mkdir(exist_ok=True)
    path.symlink_to(tmp_path)
    snapshot = scan(root)
    assert snapshot.maven_overrides == {"."}
    assert [i.reason for i in snapshot.issues] == ["symlink"]


def test_different_override_files_change_identity_but_never_export_contents(tmp_path):
    folder = tmp_path / ".mvn"
    folder.mkdir()
    settings = folder / "maven.config"
    settings.write_bytes(b"-DskipTests=true\xff")
    before = scan(tmp_path)
    settings.rename(folder / "extensions.xml")
    after = scan(tmp_path)
    assert before.maven_overrides == after.maven_overrides == {"."}
    assert not before.issues and not after.issues
    assert "skipTests" not in repr(before)
    assert before.id != after.id
