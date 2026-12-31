"""Construct an optional README patch from trusted before-images and canonical files."""

import hashlib
import os
import re
import stat
from pathlib import Path
from typing import Annotated
from urllib.parse import unquote, urlsplit

from markdown_it import MarkdownIt
from pydantic import Field

from .analysis.scanner import DIRECTORY, open_directory
from .models import Record

START = "<!-- proofreadme:start -->"
END = "<!-- proofreadme:end -->"
IMAGE = r"^badges/[a-z0-9-]+\.svg$"
Digest = Annotated[str, Field(pattern="^[0-9a-f]{64}$")]
Image = Annotated[str, Field(pattern=IMAGE)]
MAX_SIZE = 2 * 1024 * 1024


class Managed(Record):
    initialize: bool
    readme_sha256: Digest | None
    managed_sha256: Digest | None
    images: dict[Image, Digest] = Field(max_length=60)


class ChangeError(ValueError):
    """Fixed reason codes. Do not include names or document fragments."""


def sha(raw: bytes | None) -> str | None:
    return hashlib.sha256(raw).hexdigest() if raw is not None else None


def original(repo: Path, name: str) -> bytes | None:
    if name != "README.md" and not re.fullmatch(IMAGE, name):
        raise ChangeError("managed_scope")
    directory = open_directory(repo)
    try:
        for part in Path(name).parts[:-1]:
            child = os.open(part, DIRECTORY, dir_fd=directory)
            os.close(directory)
            directory = child
        fd = os.open(
            Path(name).name,
            os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
            dir_fd=directory,
        )
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(fd)
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_nlink != 1
                or info.st_size > MAX_SIZE
            ):
                raise ChangeError("managed_unsafe_file")
            raw = stream.read(MAX_SIZE + 1)
            if len(raw) != info.st_size:
                raise ChangeError("managed_changed_file")
            return raw
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise ChangeError("managed_unsafe_file") from exc
    finally:
        os.close(directory)


def boundaries(raw: str) -> tuple[str, str, str]:
    # Match physical lines and CommonMark top-level comments. A marker inside
    # a fence, list, quote or raw HTML block must never become a boundary.
    markers = re.findall(r"(?i)<!--\s*proofreadme\s*:", raw)
    if len(markers) != 2:
        raise ChangeError("managed_boundary")
    lines = re.split(r"(?<=\n)", raw)
    points = []
    for token in MarkdownIt("commonmark").disable("inline").parse(raw):
        if token.type == "html_block" and token.level == 0 and token.map:
            start, stop = token.map
            if stop == start + 1 and lines[start].removesuffix("\n").removesuffix(
                "\r"
            ) in (START, END):
                points.append(start)
    if (
        len(points) != 2
        or not lines[points[0]].startswith(START)
        or not lines[points[1]].startswith(END)
    ):
        raise ChangeError("managed_boundary")
    left, right = points[0] + 1, points[1]
    return "".join(lines[:left]), "".join(lines[left:right]), "".join(lines[right:])


def merge(raw: bytes | None, generated: str, spec: Managed) -> tuple[str, str]:
    if sha(raw) != spec.readme_sha256:
        raise ChangeError("managed_source_mismatch")
    try:
        source = (raw or b"").decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ChangeError("managed_encoding") from exc
    if "\r" in source.replace("\r\n", "") or "\x00" in source:
        raise ChangeError("managed_encoding")
    if spec.initialize:
        if spec.managed_sha256 is not None or spec.images:
            raise ChangeError("managed_initial_state")
        newline = "\r\n" if "\r\n" in source else "\n"
        suffix = newline if not source or source.endswith("\n") else ""
        joiner = "" if not source else newline if suffix else newline * 2
        head, tail = source + joiner + START + newline, END + suffix
    else:
        head, inside, tail = boundaries(source)
        if sha(inside.encode()) != spec.managed_sha256:
            raise ChangeError("managed_region_mismatch")
        newline = "\r\n" if head.endswith("\r\n") else "\n"
    inside = generated.replace("\n", newline)
    proposed = head + inside + tail
    if len(proposed.encode()) > MAX_SIZE or boundaries(proposed) != (
        head,
        inside,
        tail,
    ):
        raise ChangeError("managed_boundary")
    return proposed, sha(inside.encode())


def check_links(repo: Path, text: str, files: dict[str, str]) -> None:
    # Resolve local Markdown destinations only. Never fetch links or parse HTML.
    for token in MarkdownIt("commonmark").parse(text):
        for item in token.children or ():
            if item.type not in ("image", "link_open"):
                continue
            url = urlsplit(
                item.attrGet("src" if item.type == "image" else "href") or ""
            )
            if url.scheme or url.netloc or not url.path:
                continue
            path = Path(unquote(url.path))
            if path.is_absolute() or ".." in path.parts or "\\" in str(path):
                raise ChangeError("managed_link")
            if str(path) in files:
                continue
            target = repo
            for part in path.parts:
                target /= part
                if target.is_symlink() or not target.exists():
                    raise ChangeError("managed_link")


def propose(
    repo: Path, spec: Managed, generated: dict[str, str]
) -> tuple[dict[str, str], dict]:
    source = original(repo, "README.md")
    text, area = merge(source, generated["README.md"], spec)
    files = {**generated, "README.md": text}
    check_links(repo, text, files)
    hashes = {k: sha(v.encode()) for k, v in sorted(files.items())}
    images = {k: v for k, v in hashes.items() if k != "README.md"}
    before = {"README.md": sha(source)}
    for name in sorted(images.keys() | spec.images.keys()):
        before[name] = sha(original(repo, name))
        if before[name] != spec.images.get(name):
            raise ChangeError("managed_image_conflict")
    return files, {
        "files": hashes,
        "changed": [k for k in hashes if hashes[k] != before[k]],
        "handwritten_changes": 0,
        "next": Managed(
            initialize=False,
            readme_sha256=hashes["README.md"],
            managed_sha256=area,
            images=images,
        ).model_dump(),
    }
