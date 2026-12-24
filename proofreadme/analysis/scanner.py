"""Read a bounded input set using directory descriptors, without following links."""

import hashlib
import os
import re
import stat
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from tree_sitter import Parser

from .evidence import FileUsage, Issue, SourceFile, digest, safe
from .java_names import JAVA, package_name
from .maven import SourceLayout, source_layouts

MAX_FILE = 2 * 1024 * 1024
MAX_TOTAL = 64 * 1024 * 1024
MAX_ENTRIES = 50000
DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
LANGUAGES = {
    ".java": "Java",
    ".kt": "Kotlin",
    ".py": "Python",
    ".js": "JavaScript",
    ".ts": "TypeScript",
    ".go": "Go",
    ".rs": "Rust",
    ".scala": "Scala",
}
TOOLS = {"pom.xml": "Maven", "build.gradle": "Gradle", "build.gradle.kts": "Gradle"}
SKIP = {"node_modules", "vendor", "candidates", "reference.json", "expected.json"}
NAME = re.compile(r"[\w][\w.-]*")


@dataclass
class Snapshot:
    id: str
    directories: list[str]
    files: dict[str, SourceFile]
    contents: dict[str, str]
    issues: list[Issue]
    source_layouts: dict[str, SourceLayout] = field(default_factory=dict)
    excluded_java_modules: set[str] = field(default_factory=set)
    uncertain_java_names: set[str] = field(default_factory=set)
    package_dependent: set[str] = field(default_factory=set)


GENERATED = {
    "target",
    "build",
    "generated",
    "generated-sources",
    "generated-test-sources",
}


def classify(path: PurePosixPath, *, module: str | None = None) -> FileUsage:
    # Keep Android Java in the snapshot and safety checks, outside the type index.
    if path.suffix == ".java" and path.is_relative_to("android"):
        return "excluded"
    # With an explicit sourceDirectory, inspect the entire path. Only the
    # conventional test tree relative to the module is unconditionally test.
    if module is not None and path.relative_to(module).is_relative_to("src/test/java"):
        return "test"
    folders = [piece.lower() for piece in path.parent.parts]
    if module is None and "src" in folders:
        start = folders.index("src")
        folders = folders[: start + 3]
    parts = set(folders)
    if module is not None and parts & GENERATED:
        return "generated"
    if parts & {
        "test",
        "tests",
        "it",
        "integrationtest",
        "testfixtures",
        "test-fixtures",
        "integration-test",
    }:
        return "test"
    if parts & {"example", "examples", "sample", "samples", "demo-app"}:
        return "sample"
    if parts & GENERATED:
        return "generated"
    if path.name in TOOLS or path.name == "ci.json":
        return "build"
    if (
        module is None
        and "src" in path.parts
        and "main" not in parts
        and path.parent.name != "src"
    ):
        return "unknown"
    return "production"


def declared_usage(
    path: PurePosixPath, module: str, root: PurePosixPath, package: str
) -> FileUsage:
    """Only an exact Java package may override source-set hints below the root."""
    if (
        package
        and tuple(package.split(".")) == path.parent.relative_to(root).parts
        and not path.relative_to(module).is_relative_to("src/test/java")
    ):
        return classify(root / path.name, module=module)
    return classify(path, module=module)


def module_for(path: PurePosixPath, roots: set[PurePosixPath]) -> str:
    for parent in path.parents:
        if parent in roots:
            return str(parent)
    return "."


def open_directory(path: Path) -> int:
    # O_NOFOLLOW applies only to the final component of an open call.
    absolute = path.absolute()
    fd = os.open(absolute.anchor, DIRECTORY)
    for name in absolute.parts[1:]:
        try:
            child = os.open(name, DIRECTORY, dir_fd=fd)
        finally:
            os.close(fd)
        fd = child
    return fd


def scan(repo: Path) -> Snapshot:
    contents: dict[str, str] = {}
    issues: list[Issue] = []
    directories = []
    paths = []
    size = count = 0

    def read(fd: int, path: PurePosixPath) -> None:
        nonlocal size
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(path.name, flags, dir_fd=fd), "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                issues.append(Issue(file=str(path), reason="unsafe_file"))
                return
            if info.st_size > min(MAX_FILE, MAX_TOTAL - size):
                issues.append(Issue(file=str(path), reason="size_limit"))
                return
            data = stream.read(info.st_size)
            size += len(data)
            if (
                len(data) != info.st_size
                or os.fstat(stream.fileno()).st_size != info.st_size
            ):
                issues.append(Issue(file=str(path), reason="changed_file"))
                return
            contents[str(path)] = data.decode("utf-8")

    def walk(fd: int, directory: PurePosixPath) -> None:
        nonlocal count
        with os.scandir(fd) as entries:
            names = []
            for entry in entries:
                count += 1
                if count > MAX_ENTRIES:
                    raise OSError("entry limit")
                names.append(entry.name)
        for name in sorted(names):
            if name.startswith(".") or name.lower() in SKIP:
                continue
            path = directory / name
            if not NAME.fullmatch(name) or not safe(str(path)):
                issues.append(Issue(file=str(directory), reason="unsafe_name"))
                continue
            try:
                mode = os.stat(name, dir_fd=fd, follow_symlinks=False).st_mode
                if stat.S_ISLNK(mode):
                    issues.append(Issue(file=str(path), reason="symlink"))
                elif stat.S_ISDIR(mode):
                    if len(path.parts) > 48:
                        issues.append(Issue(file=str(path), reason="depth_limit"))
                        continue
                    child = os.open(name, DIRECTORY, dir_fd=fd)
                    try:
                        directories.append(str(path))
                        walk(child, path)
                    finally:
                        os.close(child)
                elif stat.S_ISREG(mode):
                    batch = path.suffix == ".xml" and path.parts[-3:-1] == (
                        "META-INF",
                        "batch-jobs",
                    )
                    parse = (
                        name in {"pom.xml", "ci.json"}
                        or batch
                        or path.suffix == ".java"
                    )
                    if parse or path.suffix in LANGUAGES or name in TOOLS:
                        paths.append(path)
                    if parse:
                        read(fd, path)
            except UnicodeDecodeError:
                issues.append(Issue(file=str(path), reason="invalid_encoding"))
            except OSError:
                if count > MAX_ENTRIES:
                    raise
                issues.append(Issue(file=str(path), reason="unreadable"))

    root = open_directory(repo)
    try:
        walk(root, PurePosixPath("."))
    finally:
        os.close(root)
    build_roots = {p.parent for p in paths if p.name in TOOLS}
    roots = build_roots.copy()
    for path in paths:
        if "src" in path.parts:
            roots.add(PurePosixPath(*path.parts[: path.parts.index("src")]))
    files = {
        str(p): SourceFile(
            file=str(p),
            module=module_for(p, roots),
            usage=classify(p),
            language=LANGUAGES.get(p.suffix),
            build_tool=TOOLS.get(p.name),
        )
        for p in sorted(paths)
    }
    hashes = {
        name: hashlib.sha256(text.encode()).hexdigest()
        for name, text in contents.items()
    }
    snapshot = Snapshot("", directories, files, contents, issues)
    tests, snapshot.source_layouts = source_layouts(snapshot)
    parser = Parser(JAVA)
    for path in paths:
        src = files[str(path)]
        if path.name in TOOLS or path.name == "ci.json":
            continue
        # A nested build owns its sources. An inferred src/ boundary does
        # not override a test directory registered by the enclosing build.
        owner = module_for(path, build_roots)
        relative = path.relative_to(owner)
        layout = snapshot.source_layouts.get(owner)
        declared = (
            src.language == "Java"
            and layout is not None
            and layout.directory in relative.parents
        )
        if src.usage == "excluded":
            # A dedicated build or a matching sourceDirectory owns the file.
            # A loose android/ file alone does not exclude the repository root.
            if owner != "." or declared:
                src.module = owner
                snapshot.excluded_java_modules.add(owner)
            continue
        # Package peers must share an owner even when their path-based usages
        # differ. Assign ownership before applying any test exclusions.
        if declared:
            src.module = owner
        if any(
            p in group
            for group in tests.get(owner, ())
            if group
            for p in relative.parents
        ):
            src.usage = "test"
            continue
        if not declared:
            continue
        root = PurePosixPath(owner) / layout.directory
        src.usage = classify(path, module=owner)
        if src.usage == "production" or relative.is_relative_to("src/test/java"):
            continue
        folders = path.parent.relative_to(root).parts
        if (
            not folders
            or any("-" in part or "." in part for part in folders)
            or classify(root / path.name, module=owner) != "production"
        ):
            continue
        if src.file not in contents:
            snapshot.uncertain_java_names.add(path.stem)
            continue
        tree = parser.parse(contents[src.file].encode())
        package = package_name(tree.root_node)
        src.usage = declared_usage(path, owner, root, package)
        if src.usage == "production":
            snapshot.package_dependent.add(src.file)
        elif tree.root_node.has_error and not any(
            node.type == "package_declaration" and not node.has_error
            for node in tree.root_node.named_children
        ):
            snapshot.uncertain_java_names.add(path.stem)
    snapshot.id = digest(
        [directories, list(files), hashes, [i.model_dump() for i in issues]]
    )
    return snapshot
