"""Bounded source-only witness for explicit Java imports in the OSS pilot.

Use the original files and a small lexical subset, independently of the
production parser, its type index and its Maven dependency graph.
"""

import re
from functools import cached_property
from pathlib import PurePosixPath

BUILD_FILES = {
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "settings.gradle",
    "settings.gradle.kts",
}
IDENTIFIER = r"[A-Za-z_$][A-Za-z0-9_$]*"
QUALIFIED = rf"{IDENTIFIER}(?:\.{IDENTIFIER})+"
PACKAGE = re.compile(rf"package[ \t]+({IDENTIFIER}(?:\.{IDENTIFIER})*);")
IMPORT = re.compile(rf"import[ \t]+({QUALIFIED});")
PUBLIC = re.compile(
    rf"public\s+(?:(?:abstract|final|sealed|strictfp)\s+)*"
    rf"(class|interface|record|enum)\s+({IDENTIFIER})(?![\w$])"
)
# Consume comments and literals before counting braces or matching declarations.
# An unfinished token or a Unicode escape can change the apparent Java structure.
MASK = re.compile(
    r'//[^\n]*|/\*.*?(?:\*/|\Z)|"""(?:\\.|(?!""")[^\\])*+"""'
    r"""|"(?:\\.|[^"\\\n])*+"|'(?:\\.|[^'\\\n])*+'|["']""",
    re.DOTALL,
)


def code(text, *, literal_marker=" ", expected_literal=None):
    def mask(match):
        token = match[0]
        if len(token) == 1 or (token.startswith("/*") and not token.endswith("*/")):
            raise ValueError("incomplete Java token")
        if token == expected_literal and token.startswith('"'):
            return token
        marker = " " if token.startswith("/") else literal_marker
        return marker + "\n" * token.count("\n")

    if re.search(r"\\u+[0-9a-fA-F]{4}", text):
        raise ValueError("unsupported Java escape")
    return MASK.sub(mask, text).split("\n")


def import_at(lines, number):
    """Only accept a single complete ordinary import in the file header."""
    if type(number) is not int or not 1 <= number <= len(lines):
        return "wrong_import"
    statement = lines[number - 1].strip()
    match = IMPORT.fullmatch(statement)
    if not match:
        # A partial import, or multiple statements on the same physical
        # line, falls outside the exact one-line format this oracle checks.
        if re.search(r"\bimport\b", statement) or any(
            re.search(r"\bimport\b[^;]*$", line) for line in lines[: number - 1]
        ):
            return "unchecked"
        return "wrong_import"
    for line in lines[: number - 1]:
        line = line.strip()
        if line and not PACKAGE.fullmatch(line) and not line.startswith("import "):
            return "unchecked"
    return match[1]


def declaration(lines):
    """Locate the package and a public, top-level type in a conventional unit."""
    package = found = None
    depth = 0
    for number, line in enumerate(lines, 1):
        if depth == 0:
            if match := PACKAGE.fullmatch(line.strip()):
                if package:
                    return None
                package = match[1]
            if match := PUBLIC.match(line.strip()):
                if not package or found or "{" not in line:
                    return None
                found = f"{package}.{match[2]}", number, match[1]
        for brace in re.findall(r"[{}]", line):
            depth += 1 if brace == "{" else -1
            if depth < 0:
                return None
    return found if depth == 0 else None


def literal(node):
    """Only literal module-relative directories from the pinned Maven subset."""
    if len(node):
        raise ValueError("unsupported directory")
    value = re.sub(r"^\$\{(?:project\.)?basedir\}/", "", (node.text or "").strip())
    path = PurePosixPath(value)
    if (
        not re.fullmatch(r"[\w./-]+", value)
        or path.is_absolute()
        or ".." in path.parts
        or not path.parts
    ):
        raise ValueError("unsupported directory")
    return path


def scalar(project, field, default=None):
    nodes = project.findall(field)
    if not nodes and default is not None:
        return default
    if len(nodes) != 1 or len(nodes[0]):
        raise ValueError("ambiguous Maven field")
    return (nodes[0].text or "").strip()


def parent_coordinates(project):
    values = []
    for key in ("groupId", "artifactId", "version"):
        if (
            key != "artifactId"
            and project.tag == "project"
            and project.find(key) is None
        ):
            key = "parent/" + key
        value = scalar(project, key)
        if not re.fullmatch(r"[A-Za-z0-9_.+-]+", value):
            raise ValueError("unknown Maven coordinate")
        values.append(value)
    return tuple(values)


def additional_tests(project, inherited, *, local=False, anonymous=False):
    for plugin in project.findall("build/plugins/plugin"):
        for execution in plugin.findall("executions/execution"):
            goals = execution.findall("goals/goal")
            if not any(
                (node.text or "").strip() == "add-test-source" for node in goals
            ):
                continue
            if inherited:
                flags = {
                    scalar(node, "inherited", "true").lower()
                    for node in (plugin, execution)
                }
                if flags - {"true", "false"}:
                    raise ValueError("ambiguous plugin inheritance")
                if "false" in flags:
                    continue
            try:
                if not (
                    anonymous
                    and plugin.find("groupId") is None
                    and plugin.find("artifactId") is None
                ) and (
                    scalar(plugin, "groupId") != "org.codehaus.mojo"
                    or scalar(plugin, "artifactId") != "build-helper-maven-plugin"
                ):
                    raise ValueError("unrecognized test source plugin")
            except ValueError:
                if local:
                    continue
                raise
            groups = execution.findall("configuration/sources") or plugin.findall(
                "configuration/sources"
            )
            if (
                len(groups) != 1
                or not len(groups[0])
                or any(node.tag != "source" for node in groups[0])
            ):
                if local:
                    continue
                raise ValueError("unsupported test directories")
            yield from groups[0]


def local_test(project, relative, *, anonymous=False):
    """A missing ancestor must not erase direct evidence of a test source."""
    nodes = project.findall("build/testSourceDirectory")
    if len(nodes) != 1:
        nodes = []
    nodes.extend(additional_tests(project, False, local=True, anonymous=anonymous))
    for node in nodes:
        try:
            if literal(node) in relative.parents:
                return True
        except ValueError:
            continue
    return False


class JavaImports:
    def __init__(self, reference):
        self.reference = reference
        self.confirmed = {}

    def layout(self, module, *, allow_external=False):
        """Check only local, conventional parent links. Never open an XML path."""
        root = PurePosixPath(module)
        source = test = None
        tests = set()
        while True:
            project = self.reference.poms.get(str(root / "pom.xml"))
            if (
                project is None
                or project.tag != "project"
                or len(project.findall("build")) > 1
            ):
                raise ValueError("unknown module")
            tests.update(
                literal(node) for node in additional_tests(project, str(root) != module)
            )
            test_nodes = project.findall("build/testSourceDirectory")
            nodes = project.findall("build/sourceDirectory")
            if len(nodes) > 1 or len(test_nodes) > 1:
                raise ValueError("ambiguous source directory")
            if test_nodes and test is None:
                test = literal(test_nodes[0])
            if nodes and source is None:
                source = literal(nodes[0])
            parents = project.findall("parent")
            if not parents:
                break
            if len(parents) != 1:
                raise ValueError("ambiguous parent")
            parent = parents[0]
            gav = parent_coordinates(parent)
            relative = scalar(parent, "relativePath", "../pom.xml")
            if (
                allow_external
                and str(root) == module
                and source in {None, PurePosixPath("src/main/java")}
                and not relative
            ):
                break
            ancestor = self.reference.poms.get(str(root.parent / "pom.xml"))
            if (
                not root.parts
                or ancestor is None
                or scalar(ancestor, "packaging") != "pom"
                or relative != "../pom.xml"
                or gav != parent_coordinates(ancestor)
            ):
                raise ValueError("unknown parent")
            root = root.parent
        if test:
            tests.add(test)
        return source or PurePosixPath("src/main/java"), tests

    @cached_property
    def layouts(self):
        result = {}
        for name in self.reference.poms:
            module = str(PurePosixPath(name).parent)
            try:
                result[module] = self.layout(module)
            except ValueError:
                result[module] = None
        return result

    @cached_property
    def boundaries(self):
        # Even an unreadable nested POM or a Gradle build ends the parent module.
        return {
            path.parent
            for path in map(PurePosixPath, self.reference.files)
            if path.name in BUILD_FILES
        }

    def source_kind(self, path, module, *, declaration=False):
        """The pilot covers Maven sources and the GWT src-super overlay."""
        if path.is_relative_to("android"):
            return "excluded"
        owner = next((p for p in path.parents if p in self.boundaries), None)
        if owner is None and declaration:
            # The standalone declaration pilot also accepts plain source trees.
            # Only the outer source set is significant. A package within
            # src/main/java may itself contain the segments src.test.java.
            for parent in reversed(path.parents):
                if parent.parts[-3:] == ("src", "main", "java"):
                    return "production"
                if parent.parts[-3:] == ("src", "test", "java"):
                    return "test_source"
            return "test_source" if path.is_relative_to("src/test") else "production"
        if owner != PurePosixPath(module):
            return "unchecked"
        project = self.reference.poms.get(str(owner / "pom.xml"))
        if project is None or project.tag != "project":
            return "unchecked"
        relative = path.relative_to(module)
        if relative.is_relative_to("src/test/java"):
            return "test_source"
        layout = self.layouts.get(module)
        if layout is None:
            if local_test(project, relative, anonymous=declaration):
                return "test_source"
            if not declaration:
                return "unchecked"
            try:
                layout = self.layout(module, allow_external=True)
            except ValueError:
                return "unchecked"
        source, tests = layout
        if any(p in tests for p in relative.parents):
            return "test_source"
        if source not in relative.parents and relative.is_relative_to("src-super"):
            source = PurePosixPath("src-super")
        if source not in relative.parents:
            return "test_source" if relative.is_relative_to("src/test") else "excluded"

        # Distinguish a source set (src/samples/lib, package lib) from a
        # package (src/org/example, package org.example) using the Java header.
        hints = {
            "generated",
            "generated-sources",
            "generated-test-sources",
            "build",
            "target",
            "test",
            "tests",
            "test-super",
            "it",
            "testfixtures",
            "test-fixtures",
            "integrationtest",
            "integration-test",
            "sample",
            "samples",
            "example",
            "examples",
            "demo-app",
        }
        if hints.intersection(p.lower() for p in (owner / source).parts):
            return "excluded"
        folders = relative.parent.relative_to(source).parts
        if hints.intersection(p.lower() for p in folders):
            if any("-" in part or "." in part for part in folders):
                return "excluded"
            try:
                lines = code(self.reference.files[str(path)].read_text())
            except (ValueError, KeyError):
                return "unchecked"
            header = next((line.strip() for line in lines if line.strip()), "")
            package = PACKAGE.fullmatch(header)
            if not package:
                return "unchecked"
            if tuple(package[1].split(".")) != folders:
                return "excluded"
        return "production"

    @cached_property
    def candidates(self):
        # Only inspect files with the imported simple name. A top-level public
        # type must have its own matching file in the supported layout.
        candidates = {}
        for name in self.reference.files:
            if not name.endswith(".java"):
                continue
            path = PurePosixPath(name)
            module = self.reference.owner(name)
            kind = self.source_kind(path, module)
            if kind in {"production", "unchecked"}:
                candidates.setdefault(path.stem, []).append(
                    (name, module if kind == "production" else None)
                )
        return candidates

    def target(self, symbol):
        matches = []
        for name, module in self.candidates.get(symbol.rpartition(".")[2], []):
            try:
                found = declaration(code(self.reference.files[name].read_text()))
            except ValueError:
                return None
            # A second candidate with unsupported syntax cannot be silently
            # discarded to manufacture a unique match.
            if not found:
                return None
            if found[0] == symbol:
                if module is None:
                    return None
                matches.append(
                    (module, {"file": name, "line": found[1], "kind": found[2]})
                )
        return matches[0] if len(matches) == 1 else None

    def check(self, item):
        name, module = item["file"], item["module"]
        if item["subject"] != module:
            return "wrong_module"
        if item["value"] == module:
            return "wrong_target"
        if (
            item["sections"] != ["architecture"]
            or item.get("scope") is not None
            or item.get("technology") is not None
            or not name.endswith(".java")
        ):
            return "unchecked"
        kind = self.source_kind(PurePosixPath(name), module)
        if kind != "production":
            return "test_source" if kind == "test_source" else "unchecked"
        try:
            actual = import_at(
                code(self.reference.files[name].read_text()), item["line"]
            )
        except ValueError:
            return "unchecked"
        if actual in {"unchecked", "wrong_import"}:
            return actual
        if actual != item.get("symbol"):
            return "wrong_import"
        target = self.target(actual)
        if target is None:
            return "unchecked"
        if target[0] != item["value"]:
            return "wrong_target"
        self.confirmed[actual] = target[1]
        return "supported"
