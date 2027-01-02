"""Read a bounded input set using directory descriptors, without following links."""

import hashlib
import os
import re
import stat
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from tree_sitter import Parser

from ..paths import check_parent_cache
from .evidence import (
    ExternalBom,
    ExternalParent,
    FileUsage,
    InputTarget,
    Issue,
    SourceFile,
    check_profile,
    digest,
    parent_snapshot,
    safe,
)
from .java_names import JAVA, TYPE_DECLARATIONS, modifiers, package_name, text
from .maven import SourceLayout, source_layouts
from .parents import load_parents
from .safety import CREDENTIAL, MAX_VALUE, java_file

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
    withheld_public_types: set[str] = field(default_factory=set)
    package_dependent: set[str] = field(default_factory=set)
    external_parents: dict[str, ExternalParent] = field(default_factory=dict)
    parent_contents: dict[str, str] = field(default_factory=dict)
    external_boms: dict[str, ExternalBom] = field(default_factory=dict)
    maven_profile: str | None = None
    source_snapshot: str | None = None
    excluded_inputs: list[Issue] = field(default_factory=list)
    wrappers: set[str] = field(default_factory=set)
    maven_overrides: set[str] = field(default_factory=set)

    # Diagnostic counts only. Never part of the snapshot identity.
    unsafe_names: dict[str, dict[str, int]] = field(default_factory=dict)

    def parents_match(self) -> bool:
        links = list(self.external_parents.values())
        boms = list(self.external_boms.values())
        if not links and not boms and not self.maven_profile:
            return not self.parent_contents and self.source_snapshot is None
        if any(not link.chain for link in [*links, *boms]):
            return False
        expected = {
            "maven:" + p.gav: p.sha256
            for link in [*links, *boms]
            for p in reversed(link.chain)
        }
        return (
            self.source_snapshot is not None
            and list(self.external_parents) == [link.file for link in links]
            and list(self.external_boms) == [b.chain[0].gav for b in boms]
            and list(self.parent_contents) == list(expected)
            and self.id
            == parent_snapshot(self.source_snapshot, links, boms, self.maven_profile)
            and expected
            == {
                name: hashlib.sha256(raw.encode()).hexdigest()
                for name, raw in self.parent_contents.items()
            }
        )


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


class ReadError(Exception):
    """A fixed reason code, without the path or OS error text."""


def entry_target(path: PurePosixPath, info: os.stat_result) -> InputTarget:
    if stat.S_ISDIR(info.st_mode):
        return "directory"
    if stat.S_ISLNK(info.st_mode) or info.st_nlink != 1:
        return "link"
    if not stat.S_ISREG(info.st_mode):
        return "special"
    if path.suffix == ".java":
        return "java"
    if path.suffix == ".csv":
        return "csv"
    return "file"


def compact_test_csv(path: PurePosixPath, target: InputTarget) -> PurePosixPath | None:
    # A space between ordinary name components is the only exception. Never
    # open, traverse or export this single-link regular file.
    if (
        target == "csv"
        and path.parts[-4:-1] == ("src", "test", "data")
        and classify(path) == "test"
        and re.fullmatch(r"\w[\w.-]*(?: \w[\w.-]*)+\.csv", path.name) is not None
    ):
        return path.with_name(path.name.replace(" ", ""))
    return None


def fixture_candidate(path: PurePosixPath, target: InputTarget, owner: str) -> bool:
    """Recognize only opaque non-source fixtures. Never open or export them."""
    relative = path.relative_to(owner)
    if (
        len(str(path)) > MAX_VALUE
        or CREDENTIAL.search(path.name)
        or "token" in path.name.lower()
        or not relative.is_relative_to("src/test")
        or "src" in relative.parts[2:]
        or "src" in PurePosixPath(owner).parts
    ):
        return False
    if target == "file" and relative.is_relative_to("src/test/ita/input"):
        return safe(str(path)) and bool(
            re.fullmatch(r"~\$[A-Za-z0-9_]+\.xlsx", path.name)
        )
    if not 48 <= len(path.name) <= 96 or not re.fullmatch(
        r"[a-zA-Z0-9]{1,40}(?:_[a-zA-Z0-9]{1,40}){4,20}", path.name
    ):
        return False
    if target == "directory":
        return any(
            relative.is_relative_to("src/test/ita/" + folder)
            for folder in ("data", "input", "expected")
        )
    return target == "file" and relative.parent == PurePosixPath(
        "src/test/resources/definition"
    )


def name_reason(path: PurePosixPath, compact: PurePosixPath | None = None) -> str:
    # Ignore permitted spacing for the marker checks, but measure the original path.
    name = (compact or path).name
    if CREDENTIAL.search(name):
        return "credential_marker"
    if "token" in name.lower():
        return "token_marker"
    if not NAME.fullmatch(name):
        return "characters"
    if len(str(path)) > MAX_VALUE:
        return "path_limit"
    return "long_sequence"


def scan(
    repo: Path, *, parent_cache: Path | None = None, maven_profile: str | None = None
) -> Snapshot:
    check_profile(maven_profile)
    check_parent_cache(parent_cache, repo)
    contents: dict[str, str] = {}
    issues: list[Issue] = []
    excluded_inputs: list[Issue] = []
    unsafe_names = {}
    # Keep an entry's actual path only until the Maven roots are known.
    pending: dict[PurePosixPath, Issue] = {}
    blocked_names: dict[int, PurePosixPath] = {}
    directories = []
    paths = []
    withheld: dict[PurePosixPath, tuple[str | None, set[str] | None]] = {}
    parser = Parser(JAVA)
    size = count = 0

    launchers: dict[str, tuple[int, str]] = {}
    overrides: set[tuple[str, str]] = set()

    def read_bytes(fd: int, path: PurePosixPath) -> tuple[bytes, os.stat_result]:
        nonlocal size
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(path.name, flags, dir_fd=fd), "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ReadError("unsafe_file")
            if info.st_size > min(MAX_FILE, MAX_TOTAL - size):
                raise ReadError("size_limit")
            data = stream.read(info.st_size)
            size += len(data)
            after = os.fstat(stream.fileno())
            if (
                len(data) != info.st_size
                or after.st_size != info.st_size
                or after.st_ctime_ns != info.st_ctime_ns
                or after.st_mode != info.st_mode
            ):
                raise ReadError("changed_file")
            return data, info

    def read(fd: int, path: PurePosixPath) -> str:
        data, _ = read_bytes(fd, path)
        return data.decode("utf-8")

    def confirmed(fd: int, path: PurePosixPath) -> bool:
        # No tentative name may enter the inventory or an error message.
        try:
            content = read(fd, path)
        except (OSError, ReadError, UnicodeDecodeError):
            withheld[path] = None, None
            return False
        root = parser.parse(content.encode()).root_node
        if root.has_error:
            withheld[path] = content, None
            return False
        matches = 0
        public = set()
        for node in root.named_children:
            if node.type in TYPE_DECLARATIONS:
                name = text(node.child_by_field_name("name"))
                matches += name == path.stem
                if any(m.type == "public" for m in modifiers(node)):
                    public.add(name)
        if matches != 1 or public - {path.stem}:
            if public:
                package = package_name(root)
                # Bound before joining a potentially large package to each name.
                prefix = package + "." if package else ""
                rivals = {
                    prefix + name
                    for name in public
                    if len(prefix) + len(name) <= MAX_VALUE
                }
                if rivals:
                    withheld[path] = content, rivals
            return False
        paths.append(path)
        contents[str(path)] = content
        return True

    def entry_issue(path: PurePosixPath, reason: str, target: InputTarget) -> None:
        unsafe = reason == "unsafe_name"
        issue = Issue(
            file=str(path.parent if unsafe else path), reason=reason, target=target
        )
        pending[path] = issue
        compact = compact_test_csv(path, target) if unsafe else None
        if compact is not None and safe(str(path)) and safe(str(compact)):
            excluded_inputs.append(issue)
        else:
            if unsafe:
                blocked_names[len(issues)] = path
            issues.append(issue)

    def maven_settings(fd: int, directory: PurePosixPath, hidden: str) -> None:
        # Probe only fixed names by descriptor. Their presence can change the
        # lifecycle. Do not read settings, discover extensions, or follow links.
        folder = directory / hidden
        try:
            info = os.stat(hidden, dir_fd=fd, follow_symlinks=False)
            if not stat.S_ISDIR(info.st_mode):
                overrides.add((str(directory), ".mvn"))
                reason = "symlink" if stat.S_ISLNK(info.st_mode) else "unsafe_file"
                entry_issue(folder, reason, entry_target(folder, info))
                return
            child = os.open(hidden, DIRECTORY, dir_fd=fd)
        except OSError:
            overrides.add((str(directory), ".mvn"))
            entry_issue(folder, "unreadable", "unknown")
            return
        try:
            for name in ("maven.config", "jvm.config", "extensions.xml"):
                path = folder / name
                try:
                    info = os.stat(name, dir_fd=child, follow_symlinks=False)
                except FileNotFoundError:
                    continue
                except OSError:
                    overrides.add((str(directory), name))
                    entry_issue(path, "unreadable", "unknown")
                    continue
                overrides.add((str(directory), name))
                target = entry_target(path, info)
                if target != "file":
                    reason = "symlink" if stat.S_ISLNK(info.st_mode) else "unsafe_file"
                    entry_issue(path, reason, target)
        finally:
            os.close(child)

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
            if name.lower() == ".mvn":
                # Also check case variants on case-insensitive filesystems.
                maven_settings(fd, directory, name)
            if name.startswith(".") or name.lower() in SKIP:
                continue
            path = directory / name
            valid_name = NAME.fullmatch(name)
            unsafe = not valid_name or not safe(str(path))
            try:
                info = os.stat(name, dir_fd=fd, follow_symlinks=False)
            except OSError:
                if valid_name and path.suffix == ".java":
                    withheld[path] = None, None
                entry_issue(path, "unsafe_name" if unsafe else "unreadable", "unknown")
                continue
            target = entry_target(path, info)
            if valid_name and target in {"link", "special"} and path.suffix == ".java":
                withheld[path] = None, None
            if unsafe:
                if (
                    target == "java"
                    and valid_name
                    and java_file(str(path))
                    and confirmed(fd, path)
                ):
                    continue
                entry_issue(path, "unsafe_name", target)
                continue
            try:
                if target in {"link", "special"}:
                    entry_issue(
                        path,
                        "symlink" if stat.S_ISLNK(info.st_mode) else "unsafe_file",
                        target,
                    )
                elif target == "directory":
                    if len(path.parts) > 48:
                        entry_issue(path, "depth_limit", target)
                        continue
                    child = os.open(name, DIRECTORY, dir_fd=fd)
                    try:
                        directories.append(str(path))
                        walk(child, path)
                    finally:
                        os.close(child)
                elif name == "mvnw" and (not directory.parts or "pom.xml" in names):
                    # Keep only the fingerprint. A checkout's executable flag
                    # determines the suggested launcher, not proof of execution.
                    data, opened = read_bytes(fd, path)
                    mode = stat.S_IMODE(opened.st_mode)
                    launchers[str(directory)] = mode, hashlib.sha256(data).hexdigest()
                else:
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
                        contents[str(path)] = read(fd, path)
            except ReadError as exc:
                issues.append(Issue(file=str(path), reason=str(exc)))
            except UnicodeDecodeError:
                issues.append(Issue(file=str(path), reason="invalid_encoding"))
            except OSError:
                if count > MAX_ENTRIES:
                    raise
                if target == "directory":
                    entry_issue(path, "unreadable", target)
                else:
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
    snapshot = Snapshot(
        "",
        directories,
        files,
        contents,
        issues,
        maven_profile=maven_profile,
        excluded_inputs=excluded_inputs,
        unsafe_names=unsafe_names,
        wrappers={d for d, (mode, _) in launchers.items() if mode & stat.S_IXUSR},
        maven_overrides={d for d, _ in overrides},
    )
    if parent_cache is not None:
        load_parents(snapshot, parent_cache)
    tests, snapshot.source_layouts = source_layouts(snapshot)

    def assign(
        path: PurePosixPath, src: SourceFile | Issue, content: str | None
    ) -> None:
        directory = isinstance(src, Issue) and src.target == "directory"
        if isinstance(src, Issue):
            src.usage = classify(path)
        if path.name in TOOLS or path.name == "ci.json":
            return
        # A nested build owns its sources. An inferred src/ boundary does
        # not override a test directory registered by the enclosing build.
        owner = module_for(path, build_roots)
        relative = path.relative_to(owner)
        layout = snapshot.source_layouts.get(owner)
        declared = (
            (path.suffix == ".java" or directory)
            and layout is not None
            and (
                layout.directory in relative.parents
                or (directory and layout.directory == relative)
            )
        )
        if src.usage == "excluded":
            # A dedicated build or a matching sourceDirectory owns the file.
            # A loose android/ file alone does not exclude the repository root.
            if isinstance(src, SourceFile) and (owner != "." or declared):
                src.module = owner
                snapshot.excluded_java_modules.add(owner)
            return
        # Package peers must share an owner even when their path-based usages
        # differ. Assign ownership before applying any test exclusions.
        if declared and isinstance(src, SourceFile):
            src.module = owner
        if any(
            (directory and relative in group) or not group.isdisjoint(relative.parents)
            for group in tests.get(owner, ())
            if group
        ):
            src.usage = "test"
            if isinstance(src, SourceFile):
                # A registered test root may itself contain an inferred src/ boundary.
                src.module = owner
            if isinstance(src, SourceFile) and src.language == "Java":
                # Preserve the nearest registered directory, including inherited
                # test roots. An empty directory is never evidence of test sources.
                root = next(
                    ancestor
                    for ancestor in relative.parents
                    if any(ancestor in group for group in tests[owner])
                )
                src.test_root = str(PurePosixPath(owner) / root)
            return
        if not declared:
            return
        src.usage = classify(path, module=owner)
        # A diagnostic alone has no parsed package and cannot supply a type name.
        if (
            isinstance(src, Issue)
            or src.usage == "production"
            or relative.is_relative_to("src/test/java")
        ):
            return
        root = PurePosixPath(owner) / layout.directory
        folders = path.parent.relative_to(root).parts
        if (
            not folders
            or any("-" in part or "." in part for part in folders)
            or classify(root / path.name, module=owner) != "production"
        ):
            return
        if content is None:
            snapshot.uncertain_java_names.add(path.stem)
            return
        tree = parser.parse(content.encode())
        package = package_name(tree.root_node)
        src.usage = declared_usage(path, owner, root, package)
        if src.usage == "production":
            if src.file in files:
                snapshot.package_dependent.add(src.file)
        elif tree.root_node.has_error and not any(
            node.type == "package_declaration" and not node.has_error
            for node in tree.root_node.named_children
        ):
            snapshot.uncertain_java_names.add(path.stem)

    for path in paths:
        assign(path, files[str(path)], contents.get(str(path)))
    for path, issue in pending.items():
        if path not in withheld:
            assign(path, issue, None)
    # Wait for module ownership and production source roots before relaxing
    # diagnostics. Names, contents and descendants never enter the inventory.
    ignored = set()
    for index, path in blocked_names.items():
        issue = issues[index]
        owner = module_for(path, build_roots)
        layout = snapshot.source_layouts.get(owner)
        if (
            issue.usage == "test"
            and fixture_candidate(path, issue.target, owner)
            and not (
                layout and path.relative_to(owner).is_relative_to(layout.directory)
            )
        ):
            ignored.add(index)
            excluded_inputs.append(issue)
            continue
        counts = unsafe_names.setdefault(issue.target, {})
        category = name_reason(path, compact_test_csv(path, issue.target))
        counts[category] = counts.get(category, 0) + 1
    if ignored:
        issues[:] = [
            issue for index, issue in enumerate(issues) if index not in ignored
        ]
    # Withheld files may still disprove import uniqueness. Apply the same Maven
    # boundaries without adding their paths or contents to the exported inventory.
    for path, (content, public) in withheld.items():
        src = SourceFile(
            file=str(path),
            module=module_for(path, roots),
            usage=classify(path),
            language="Java",
        )
        assign(path, src, content)
        pending[path].usage = src.usage
        if src.usage == "production":
            if public is None:
                snapshot.uncertain_java_names.add(path.stem)
            else:
                snapshot.withheld_public_types.update(public)
    identity = [directories, list(files), hashes, [i.model_dump() for i in issues]]
    if withheld:
        identity.extend(
            [
                sorted(snapshot.uncertain_java_names),
                sorted(snapshot.withheld_public_types),
                sorted(snapshot.excluded_java_modules),
            ]
        )
    if excluded_inputs:
        identity.append({"excluded_inputs": [i.model_dump() for i in excluded_inputs]})
    if launchers or overrides:
        identity.append({"mvnw": launchers, "maven_overrides": sorted(overrides)})
    snapshot.id = digest(identity)
    if snapshot.external_parents or snapshot.external_boms or maven_profile:
        snapshot.source_snapshot = snapshot.id
        snapshot.id = parent_snapshot(
            snapshot.id,
            list(snapshot.external_parents.values()),
            list(snapshot.external_boms.values()),
            maven_profile,
        )
    return snapshot
