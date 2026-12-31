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
            if part not in os.listdir(directory):
                # A differently cased alias must not be silently adopted.
                os.stat(part, dir_fd=directory, follow_symlinks=False)
                raise ChangeError("managed_unsafe_file")
            child = os.open(part, DIRECTORY, dir_fd=directory)
            os.close(directory)
            directory = child
        if Path(name).name not in os.listdir(directory):
            os.stat(Path(name).name, dir_fd=directory, follow_symlinks=False)
            raise ChangeError("managed_unsafe_file")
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


def _check_text(raw: str) -> None:
    # CommonMark normalizes bare CR to LF. Physical lines must match its line map.
    if "\r" in raw.replace("\r\n", "") or "\x00" in raw:
        raise ChangeError("managed_encoding")


def boundaries(raw: str) -> tuple[str, str, str]:
    _check_text(raw)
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
    _check_text(source)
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


def local_target(repo: Path, path: Path, entries: dict[Path, set[str]]) -> int:
    directory = open_directory(repo)
    parent = Path(".")
    try:
        mode = os.fstat(directory).st_mode
        for i, part in enumerate(path.parts):
            if parent not in entries:
                entries[parent] = set(os.listdir(directory))
            if part not in entries[parent]:
                raise ChangeError("managed_link")
            mode = os.stat(part, dir_fd=directory, follow_symlinks=False).st_mode
            if i + 1 < len(path.parts):
                child = os.open(part, DIRECTORY, dir_fd=directory)
                os.close(directory)
                directory = child
                parent /= part
        if not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)):
            raise ChangeError("managed_link")
        return mode
    except OSError as exc:
        raise ChangeError("managed_link") from exc
    finally:
        os.close(directory)


def check_links(repo: Path, text: str, files: dict[str, str]) -> None:
    # Resolve local Markdown destinations only. Never fetch links or parse HTML.
    entries = {}
    for token in MarkdownIt("commonmark").parse(text):
        for item in token.children or ():
            if item.type not in ("image", "link_open"):
                continue
            image = item.type == "image"
            url = urlsplit(item.attrGet("src" if image else "href") or "")
            if url.scheme or url.netloc:
                continue
            if not url.path and not image:
                continue
            raw = unquote(url.path)
            path = Path(raw)
            if path.is_absolute() or ".." in path.parts or "\\" in raw or "\x00" in raw:
                raise ChangeError("managed_link")
            folder = (
                False
                if str(path) in files
                else stat.S_ISDIR(local_target(repo, path, entries))
            )
            if (image and folder) or (not folder and raw.endswith(("/", "/."))):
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
            images=spec.images | images,
        ).model_dump(),
    }


def with_examples(repo, spec, store):
    """Quote only fixed commands from the pinned handwritten part, never generated text."""
    if (
        not spec
        or store.modules != ["."]
        or len(store.lifecycles) != 1
        or store.lifecycles[0].reason != "unresolved_profile"
    ):
        return store
    raw = original(repo, "README.md")
    if not raw or sha(raw) != spec.readme_sha256:
        return store
    source = raw.decode("utf-8")
    if not spec.initialize:
        before, _, after = boundaries(source)
        source = before + "\n" + after
    lines = set()
    for token in MarkdownIt("commonmark").disable("inline").parse(source):
        if (
            token.type == "fence"
            and token.level == 0
            and token.info.strip().lower() in {"", "bash", "sh", "shell", "local"}
        ):
            lines.update(line.strip(" \t") for line in token.content.splitlines())
    examples = []
    for cmd in ("mvn clean package -P local", "mvn clean package", "mvn clean install"):
        if cmd in lines:
            examples.append(cmd)
            break
    if "mvn test" in lines:
        examples.append("mvn test")
    return store.model_copy(update={"documented_commands": examples})
