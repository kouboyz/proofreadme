"""Explicit updates from this project's GitHub Releases, outside the scanned tree."""

import hashlib
import json
import os
import re
import subprocess
import sys
from importlib import metadata
from pathlib import Path
from tempfile import TemporaryDirectory

from pydantic import BaseModel, Field

from .models import unique_keys

REPO = "kouboyz/proofreadme"
VERSION = r"(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}"


class NotToolInstallError(Exception):
    """The current executable does not belong to uv's tool directory."""


class Asset(BaseModel):
    name: str
    state: str
    size: int = Field(gt=0, le=16 * 1024 * 1024)
    digest: str = Field(pattern=r"^sha256:[a-f0-9]{64}$")

    def verify(self, directory: Path) -> Path:
        path = directory / self.name
        if (
            path.is_symlink()
            or not path.is_file()
            or path.stat().st_size != self.size
            or "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest() != self.digest
        ):
            raise ValueError("download mismatch")
        return path


class Release(BaseModel):
    tag_name: str
    draft: bool
    prerelease: bool
    assets: list[Asset]

    def distribution(self) -> tuple[str, Asset, Asset]:
        if (
            self.draft
            or self.prerelease
            or not re.fullmatch("v" + VERSION, self.tag_name)
        ):
            raise ValueError("not a stable version")
        version = self.tag_name[1:]
        wheel = f"proofreadme-{version}-py3-none-any.whl"
        files = {a.name: a for a in self.assets if a.state == "uploaded"}
        required = {wheel, "constraints.txt"}
        # The installer is optional for older releases and never used for updates.
        if len(files) != len(self.assets) or set(files) not in (
            required,
            required | {"install.sh"},
        ):
            raise ValueError("invalid release assets")
        return version, files[wheel], files["constraints.txt"]


def installed_version() -> str:
    try:
        return metadata.version("proofreadme")
    except metadata.PackageNotFoundError:
        return "development"


def _run(directory: Path, *args: str) -> bytes:
    env = os.environ.copy()
    if args[0] == "gh":
        env.pop("GH_DEBUG", None)
        env.pop("GH_FORCE_TTY", None)
        env.pop("GH_REPO", None)
        env.update(
            GH_HOST="github.com", GH_PROMPT_DISABLED="1", GH_NO_UPDATE_NOTIFIER="1"
        )
    else:
        for key in (
            "GH_TOKEN",
            "GITHUB_TOKEN",
            "GH_ENTERPRISE_TOKEN",
            "GITHUB_ENTERPRISE_TOKEN",
        ):
            env.pop(key, None)
    return subprocess.run(
        list(args),
        cwd=directory,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=True,
        timeout=300,
    ).stdout


def update(directory: Path, check: bool) -> str:
    current = installed_version()
    if not re.fullmatch(VERSION, current):
        raise ValueError("unknown installed version")
    raw = _run(
        directory,
        "gh",
        "api",
        "--hostname",
        "github.com",
        f"repos/{REPO}/releases/latest",
    )
    release = Release.model_validate(
        json.loads(raw, object_pairs_hook=unique_keys), strict=True
    )
    version, wheel, constraints = release.distribution()
    if tuple(map(int, version.split("."))) <= tuple(map(int, current.split("."))):
        return f"proofreadme {current} は更新不要です（配布版 {version}）。"
    if check:
        return f"proofreadme {current} → {version} に更新できます。"

    root = Path(_run(directory, "uv", "tool", "dir", "--no-config").decode().strip())
    if (
        not root.is_absolute()
        or (root / "proofreadme").resolve() != Path(sys.prefix).resolve()
    ):
        raise NotToolInstallError

    # Pin the resolved tag even if another release is published mid-update.
    _run(
        directory,
        "gh",
        "release",
        "download",
        release.tag_name,
        "--repo",
        f"github.com/{REPO}",
        "--pattern",
        wheel.name,
        "--pattern",
        constraints.name,
    )
    _run(
        directory,
        "uv",
        "tool",
        "install",
        "--no-config",
        "--no-build",
        "--python",
        "3.13",
        "--constraints",
        str(constraints.verify(directory)),
        str(wheel.verify(directory)),
    )
    return f"proofreadme {current} → {version} に更新しました。"


def command(check: bool) -> int:
    try:
        with TemporaryDirectory(
            prefix="proofreadme-update-", dir=Path("/tmp").resolve()
        ) as tmp:
            print(update(Path(tmp), check))
        return 0
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        if exc.cmd[0] == "gh":
            message = "GitHub Releases を取得できません。gh の認証、閲覧権限、公開済みの安定版を確認してください。"
        else:
            message = "uv で更新できません。uv tool list と Python 3.13 用の依存パッケージを確認してください。"
    except FileNotFoundError as exc:
        message = (
            f"{exc.filename} をインストールしてください。"
            if exc.filename in ("gh", "uv")
            else "配布ファイルを確認できません。"
        )
    except (OSError, ValueError, RecursionError):
        message = "バージョンまたは配布ファイルの検証に失敗しました。"
    except NotToolInstallError:
        message = "uv tool で導入した proofreadme から更新してください。"
    print(message, file=sys.stderr)
    return 1
