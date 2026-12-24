"""Offline access to a fixed set of Maven Central parent POMs."""

import hashlib
import json
import os
import re
import stat
from pathlib import Path
from typing import Self

from pydantic import ConfigDict, Field, TypeAdapter, model_validator

from .models import Record, unique_keys

MANIFEST = Path(__file__).with_name("parent_pins.json")
HOST = "repo.maven.apache.org"
LIMIT = 2 * 1024 * 1024
PIN_MAP = TypeAdapter(dict[str, str])
COMPONENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*(?:\.[A-Za-z0-9][A-Za-z0-9_-]*)*")


def central_url(gav: str) -> str:
    group, artifact, version = gav.split(":", 2)
    if (
        len(gav) > 512
        or not all(COMPONENT.fullmatch(s) for s in (group, artifact, version))
        or version.upper() in {"LATEST", "RELEASE", "SNAPSHOT"}
        or version.upper().endswith("-SNAPSHOT")
    ):
        raise ValueError("unsupported parent coordinates")
    path = f"{group.replace('.', '/')}/{artifact}/{version}/{artifact}-{version}.pom"
    return f"https://{HOST}/maven2/{path}"


class ParentPin(Record):
    model_config = ConfigDict(frozen=True, revalidate_instances="always")
    gav: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    url: str

    @model_validator(mode="after")
    def check_url(self) -> Self:
        if self.url != central_url(self.gav):
            raise ValueError("unexpected parent origin")
        return self


def _regular_bytes(
    directory: Path, name: str, *, installed_manifest: bool = False
) -> bytes:
    # Import here because scanning Maven projects also uses the pin schema.
    from .analysis.scanner import open_directory

    fd = open_directory(directory)
    try:
        entry = os.stat(name, dir_fd=fd, follow_symlinks=False)
        if not stat.S_ISREG(entry.st_mode):
            raise ValueError("invalid parent file type")
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(name, flags, dir_fd=fd), "rb") as stream:
            info = os.fstat(stream.fileno())
            if (
                not os.path.samestat(entry, info)
                or not stat.S_ISREG(info.st_mode)
                or info.st_nlink < 1
                or (not installed_manifest and info.st_nlink != 1)
                or info.st_size > LIMIT
            ):
                raise ValueError("invalid parent input")
            data = stream.read(info.st_size + 1)
            if len(data) != info.st_size:
                raise ValueError("changed parent input")
            return data
    finally:
        os.close(fd)


def pins() -> dict[str, ParentPin]:
    """Trust only the installed allowlist, never metadata in a target or cache."""
    # uv may hard-link wheel contents to its cache. This exception is only
    # for our packaged allowlist, never for user-supplied parent POMs.
    raw = _regular_bytes(MANIFEST.parent, MANIFEST.name, installed_manifest=True)
    try:
        records = json.loads(raw, object_pairs_hook=unique_keys)
    except RecursionError:
        raise ValueError("invalid parent manifest") from None
    return {
        gav: ParentPin(gav=gav, sha256=sha256, url=central_url(gav))
        for gav, sha256 in PIN_MAP.validate_python(records, strict=True).items()
    }


def checked_text(data: bytes, pin: ParentPin) -> str:
    if len(data) > LIMIT or hashlib.sha256(data).hexdigest() != pin.sha256:
        raise ValueError("parent checksum mismatch")
    return data.decode("utf-8")


def read_pom(cache: Path, pin: ParentPin) -> str:
    pin = ParentPin.model_validate(pin)
    data = _regular_bytes(cache, f"{pin.sha256}.pom")
    return checked_text(data, pin)
