"""Acquire only the five approved public archives. Offline readers verify the pins."""

import argparse
import hashlib
import io
import json
import re
import subprocess
import tarfile
from dataclasses import dataclass
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "fixtures/oss"
LIMIT = 64 * 1024 * 1024


@dataclass(frozen=True)
class Pin:
    repo: str
    commit: str
    scope: str
    archive_sha256: str

    @property
    def prefix(self):
        folder = self.repo.split("/")[1] + "-" + self.commit + "/"
        return folder if self.scope == "." else folder + self.scope + "/"


PINS = {
    key: Pin(**data)
    for key, data in json.loads((DATA / "pins.json").read_bytes()).items()
}


def checked(archives, key):
    path = archives / f"{key}.tar.gz"
    if path.is_symlink() or not path.is_file() or path.stat().st_size > LIMIT:
        raise ValueError("invalid archive")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != PINS[key].archive_sha256:
        raise ValueError("archive mismatch")
    return data


def unpack(data, prefix, root):
    """Materialize ordinary files in a private, empty directory without metadata."""
    count = size = 0
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        for index, member in enumerate(tar):
            if index >= 50_000:
                raise ValueError("entry limit")
            if not member.name.startswith(prefix):
                continue
            relative = member.name[len(prefix) :]
            if "\\" in relative or any(
                part in ("", ".", "..") for part in relative.split("/")
            ):
                raise ValueError("unsafe path")
            if member.isdir():
                continue
            size += member.size
            if not member.isfile() or member.size < 0 or size > LIMIT:
                raise ValueError("unsupported entry")
            path = root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            with tar.extractfile(member) as source, path.open("xb") as dest:
                if dest.write(source.read()) != member.size:
                    raise ValueError("short read")
            count += 1
    if not count:
        raise ValueError("empty scope")
    return count, size


def fetch(archives):
    archives.mkdir(parents=True)
    failed = []
    for key, pin in PINS.items():
        if (
            not re.fullmatch(r"[a-z]+", key)
            or not re.fullmatch(r"[\w-]+/[\w-]+", pin.repo)
            or not re.fullmatch(r"[a-f0-9]{40}", pin.commit)
        ):
            raise ValueError("invalid pin")
        path = archives / f"{key}.tar.gz"
        try:
            subprocess.run(
                [
                    "curl",
                    "-q",
                    "--proto",
                    "=https",
                    "--max-time",
                    "180",
                    "--max-filesize",
                    str(LIMIT),
                    "--fail",
                    "--silent",
                    "--output",
                    str(path),
                    f"https://codeload.github.com/{pin.repo}/tar.gz/{pin.commit}",
                ],
                check=True,
            )
            checked(archives, key)
        except (OSError, ValueError, subprocess.CalledProcessError):
            failed.append(key)
    if failed:
        raise SystemExit("取得またはハッシュ照合に失敗 " + ", ".join(failed))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archives", type=Path)
    fetch(parser.parse_args().archives)
