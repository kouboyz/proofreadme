"""Offline checks for explicit updates from GitHub Releases."""

import hashlib
import json
import subprocess
import sys
from importlib.metadata import version
from pathlib import Path
from types import SimpleNamespace

import pytest

from proofreadme import updates
from proofreadme.__main__ import main

WHEEL = "proofreadme-0.10.0-py3-none-any.whl"
DATA = {WHEEL: b"wheel", "constraints.txt": b"example==1.2.3\n"}


def latest():
    return {
        "tag_name": "v0.10.0",
        "draft": False,
        "prerelease": False,
        "assets": [
            {
                "name": name,
                "digest": "sha256:" + hashlib.sha256(content).hexdigest(),
                "size": len(content),
                "state": "uploaded",
            }
            for name, content in {**DATA, "install.sh": b"installer"}.items()
        ],
    }


@pytest.fixture
def release(monkeypatch, tmp_path):
    data = SimpleNamespace(info=latest(), files=DATA.copy(), calls=[], failure=None)
    tools = tmp_path / "tools"
    monkeypatch.setattr(sys, "prefix", str(tools / "proofreadme"))
    monkeypatch.setattr(updates, "installed_version", lambda: "0.9.0")
    monkeypatch.setenv("GH_TOKEN", "test-only")
    monkeypatch.setenv("GH_REPO", "not-the/target")
    monkeypatch.setenv("GH_HOST", "other.invalid")
    monkeypatch.setenv("GH_FORCE_TTY", "100%")

    def run(args, **kw):
        assert args[0] in ("gh", "uv")
        assert all("install.sh" not in arg for arg in args)
        directory = kw["cwd"]
        assert directory.is_absolute() and directory != Path.cwd()
        assert kw["stdin"] == subprocess.DEVNULL and kw["timeout"] > 0
        assert kw["capture_output"] and kw["check"]
        if args[0] == "gh":
            assert kw["env"]["GH_TOKEN"] == "test-only"
            assert kw["env"]["GH_PROMPT_DISABLED"] == "1"
            assert kw["env"].get("GH_FORCE_TTY") is None
            assert kw["env"].get("GH_REPO") is None
            assert kw["env"]["GH_HOST"] == "github.com"
        else:
            assert "GH_TOKEN" not in kw["env"]
        step = args[1] if args[0] == "gh" else args[2]
        data.calls.append(step)
        if step == data.failure:
            raise subprocess.CalledProcessError(1, args, stderr=b"do-not-print")
        stdout = b""
        if step == "api":
            assert args == [
                "gh",
                "api",
                "--hostname",
                "github.com",
                "repos/kouboyz/proofreadme/releases/latest",
            ]
            stdout = json.dumps(data.info).encode()
        elif step == "release":
            assert args[:4] == ["gh", "release", "download", "v0.10.0"]
            assert args[args.index("--repo") + 1] == "github.com/kouboyz/proofreadme"
            assert sorted(
                args[i + 1] for i, a in enumerate(args) if a == "--pattern"
            ) == sorted(DATA)
            for name, content in data.files.items():
                (directory / name).write_bytes(content)
        elif step == "dir":
            assert args == ["uv", "tool", "dir", "--no-config"]
            stdout = (str(tools) + "\n").encode()
        elif step == "install":
            assert args[:3] == ["uv", "tool", "install"]
            assert (
                "--no-config" in args and "--no-build" in args and "--force" not in args
            )
            assert args[args.index("--python") + 1] == "3.13"
            assert Path(args[-1]).read_bytes() == DATA[WHEEL]
            assert (
                Path(args[args.index("--constraints") + 1]).read_bytes()
                == DATA["constraints.txt"]
            )
            data.download_dir = directory
        else:
            pytest.fail("Unexpected external operation")
        return subprocess.CompletedProcess(args, 0, stdout, b"")

    monkeypatch.setattr(subprocess, "run", run)
    return data


def invoke(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["proofreadme", "update", *args])
    return main()


def test_version_without_network(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["proofreadme", "--version"])
    monkeypatch.setattr(
        subprocess, "run", lambda *a, **kw: pytest.fail("unexpected call")
    )
    with pytest.raises(SystemExit) as result:
        main()
    assert result.value.code == 0
    assert capsys.readouterr().out.strip() == f"proofreadme {version('proofreadme')}"


def test_check_only(release, monkeypatch, capsys):
    assert invoke(monkeypatch, "--check") == 0
    out = capsys.readouterr().out
    assert "0.9.0" in out and "0.10.0" in out
    assert release.calls == ["api"]


@pytest.mark.parametrize("installed", ["0.10.0", "0.11.0", "1.0.0"])
def test_no_downgrade_or_reinstall(release, monkeypatch, installed):
    monkeypatch.setattr(updates, "installed_version", lambda: installed)
    assert invoke(monkeypatch) == 0
    assert release.calls == ["api"]


@pytest.mark.parametrize("legacy", [False, True])
def test_update(release, monkeypatch, capsys, legacy):
    if legacy:
        release.info["assets"] = [
            a for a in release.info["assets"] if a["name"] != "install.sh"
        ]
    assert invoke(monkeypatch) == 0
    assert release.calls == ["api", "dir", "release", "install"]
    assert not release.download_dir.exists()
    assert "0.10.0" in capsys.readouterr().out


@pytest.mark.parametrize(
    "key,val",
    [
        ("draft", True),
        ("prerelease", True),
        ("draft", 0),
        ("tag_name", "v0.10.0rc1"),
        ("tag_name", "v0.10.0/bad"),
        ("tag_name", "v0.10.1"),
        ("tag_name", "v0.10.00"),
        ("assets", []),
    ],
)
def test_invalid_release(release, monkeypatch, key, val):
    release.info[key] = val
    assert invoke(monkeypatch) == 1
    assert release.calls == ["api"]


@pytest.mark.parametrize("name", [WHEEL, "install.sh"])
@pytest.mark.parametrize(
    "key,val",
    [
        ("name", "../" + WHEEL),
        ("name", "constraints.txt"),
        ("digest", None),
        ("digest", "sha256:1234"),
        ("state", "open"),
        ("size", True),
        ("size", 0),
        ("size", 2**40),
    ],
)
def test_invalid_asset(release, monkeypatch, name, key, val):
    asset = next(a for a in release.info["assets"] if a["name"] == name)
    asset[key] = val
    assert invoke(monkeypatch) == 1
    assert release.calls == ["api"]


@pytest.mark.parametrize("name", ["install.sh", "unexpected.txt"])
def test_extra_asset(release, monkeypatch, name):
    assets = release.info["assets"]
    assets.append({**assets[0], "name": name})
    assert invoke(monkeypatch) == 1
    assert release.calls == ["api"]


@pytest.mark.parametrize("name", list(DATA))
def test_installer_cannot_replace_required_asset(release, monkeypatch, name):
    assets = release.info["assets"]
    release.info["assets"] = [a for a in assets if a["name"] != name]
    assert invoke(monkeypatch) == 1
    assert release.calls == ["api"]


@pytest.mark.parametrize("name", list(DATA))
@pytest.mark.parametrize("change", ["missing", "size", "digest", "duplicate"])
def test_check_both_assets(release, monkeypatch, name, change):
    if change == "missing":
        del release.files[name]
    elif change == "size":
        release.files[name] += b"x"
    elif change == "digest":
        release.files[name] = b"x" * len(release.files[name])
    else:
        release.info["assets"].append(
            next(a for a in release.info["assets"] if a["name"] == name)
        )
    assert invoke(monkeypatch) == 1
    assert "install" not in release.calls


def test_not_uv_tool(release, monkeypatch):
    monkeypatch.setattr(sys, "prefix", "/other/.venv")
    assert invoke(monkeypatch) == 1
    assert release.calls == ["api", "dir"]


@pytest.mark.parametrize("step", ["api", "dir", "release", "install"])
def test_subprocess_error_is_not_success(release, monkeypatch, capsys, step):
    release.failure = step
    assert invoke(monkeypatch) == 1
    assert release.calls[-1] == step
    captured = capsys.readouterr()
    assert captured.err and not captured.out
    assert "do-not-print" not in captured.err


@pytest.mark.parametrize("program", ["gh", "uv"])
@pytest.mark.parametrize("timeout", [False, True])
def test_unavailable_program(release, monkeypatch, capsys, program, timeout):
    def fail(directory, *args):
        if args[0] != program:
            assert args[:2] == ("gh", "api")
            return json.dumps(release.info).encode()
        if timeout:
            raise subprocess.TimeoutExpired(args, 300, stderr=b"do-not-print")
        raise FileNotFoundError(2, "do-not-print", program)

    monkeypatch.setattr(updates, "_run", fail)
    assert invoke(monkeypatch) == 1
    captured = capsys.readouterr()
    assert program in captured.err and not captured.out
    assert "do-not-print" not in captured.err
