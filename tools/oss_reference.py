"""Source-only checks for the bounded pilot. No scanner or generator imports."""

import json
import re
from functools import cached_property
from pathlib import PurePosixPath
from xml.etree import ElementTree as ET

from .oss_imports import JavaImports
from .oss_sources import DATA


class Reference:
    def __init__(self, root):
        self.files = {
            path.relative_to(root).as_posix(): path
            for path in root.rglob("*")
            if path.is_file()
            and (
                path.suffix == ".java"
                or path.name in {"pom.xml", "build.gradle", "build.gradle.kts"}
            )
        }
        self.imports = JavaImports(self)
        self.poms = {}
        for name, path in self.files.items():
            if path.name != "pom.xml":
                continue
            raw = path.read_text()
            if "<!DOCTYPE" in raw:
                continue
            try:
                xml = ET.fromstring(raw)
            except ET.ParseError:
                continue
            for node in xml.iter():
                node.tag = node.tag.split("}")[-1]
            self.poms[name] = xml

    @cached_property
    def test_roots(self):
        prefixes = set()
        for name, project in self.poms.items():
            for execution in project.findall(
                "build/plugins/plugin/executions/execution"
            ):
                if "add-test-source" in [
                    n.text for n in execution.findall("goals/goal")
                ]:
                    for source in execution.findall("configuration/sources/source"):
                        if source.text:
                            prefixes.add(
                                PurePosixPath(name).parent / source.text.strip()
                            )
        return prefixes

    def test_source(self, name):
        path = PurePosixPath(name)
        return "src/test/" in name or any(
            root in path.parents for root in self.test_roots
        )

    @staticmethod
    def coordinates(project):
        return (
            project.findtext("groupId") or project.findtext("parent/groupId"),
            project.findtext("artifactId"),
            project.findtext("version") or project.findtext("parent/version"),
        )

    def direct(self, name, target, scope):
        """Require a unique local GAV. Only resolve the pilot's simple version forms."""
        dest = self.poms.get(str(PurePosixPath(target) / "pom.xml"))
        if dest is None or name not in self.poms:
            return False
        gav = self.coordinates(dest)
        if not all(v and "$" not in v for v in gav):
            return False
        if sum(self.coordinates(p) == gav for p in self.poms.values()) != 1:
            return False
        project = self.poms[name]
        for dependency in project.findall("dependencies/dependency"):
            group, artifact, version = self.coordinates(dependency)
            if version == "${project.version}":
                version = self.coordinates(project)[2]
            if (group, artifact, version) == gav and dependency.findtext(
                "scope", "compile"
            ) == scope:
                return True
        return False

    def java(self, name):
        if name not in self.files or not name.endswith(".java"):
            return []
        raw = self.files[name].read_text()
        return re.sub(
            r"/\*.*?\*/|//[^\n]*",
            lambda m: "\n" * m[0].count("\n"),
            raw,
            flags=re.DOTALL,
        ).splitlines()

    def declaration(self, name, line, value, kind):
        package, _, short = value.rpartition(".")
        lines = self.java(name)
        return bool(
            line
            and 1 <= line <= len(lines)
            and f"package {package};" in lines
            and re.match(
                rf"^public\s+(?:(?:abstract|final|sealed|strictfp)\s+)*{re.escape(kind)}\s+{re.escape(short)}\b",
                lines[line - 1],
            )
        )

    def required(self, key):
        groups = json.loads((DATA / "features.json").read_bytes())[key]
        for _, kind, value, path, line in groups:
            lines = self.java(path)
            if kind == "java_type":
                ok = self.declaration(path, line, value, "class")
            elif kind == "endpoint":
                ok = (
                    "import org.springframework.web.bind.annotation.GetMapping;"
                    in lines
                    and value.startswith("GET /")
                    and lines[line - 1].strip() == f'@GetMapping("{value[4:]}")'
                    and re.search(r"\bgreeting\s*\(", lines[line])
                )
            else:
                bean = {"job": "Job", "step": "Step"}[kind]
                ok = (
                    f"import org.springframework.batch.core.{kind}.{bean};" in lines
                    and "import org.springframework.context.annotation.Bean;" in lines
                    and lines[line - 2].strip() == "@Bean"
                    and f"public {bean} {value}(" in lines[line - 1]
                )
            if not ok or self.test_source(path):
                raise ValueError("invalid reference anchor")
        return groups

    def bean(self, item, groups):
        """The evidence may locate the Bean signature or its Builder literal."""
        lines = self.java(item["file"])
        for _, kind, value, path, start in groups:
            if (
                kind not in {"job", "step"}
                or item["relation"] != "defines_" + kind
                or item["file"] != path
                or item["value"] != value
            ):
                continue
            end = next(
                (i for i in range(start, len(lines)) if lines[i].strip() == "}"), None
            )
            line = item["line"]
            if end is None or not line or not start <= line <= end:
                continue
            if line == start or (
                f"{kind.title()}Builder(" in lines[line - 1]
                and f'"{value}"' in lines[line - 1]
            ):
                return True
        return False

    def owner(self, path):
        return next(
            (
                str(p)
                for p in PurePosixPath(path).parents
                if str(p / "pom.xml") in self.poms
            ),
            ".",
        )

    def check(self, item, groups):
        """Only grade the displayed projection, not hidden Maven versions or runtime behavior."""
        path, line = item["file"], item["line"]
        if path not in self.files:
            return "missing_path"
        relation, value = item["relation"], item["value"]
        if (
            relation != "imports"
            and set(item["sections"]) != {"tree"}
            and self.test_source(path)
        ):
            return "test_source"
        if self.owner(path) != item["module"]:
            return "wrong_module"
        if relation == "imports":
            return self.imports.check(item)
        if (
            relation.startswith("declares_")
            and self.declaration(path, line, value, relation.removeprefix("declares_"))
            and item["technology"] == "Java"
        ):
            return "supported"
        if item["technology"] == "Spring Batch" and self.bean(item, groups):
            return "supported"
        if (
            relation == "declares"
            and item["technology"] == "Spring MVC"
            and any(
                k == "endpoint" and v == value and p == path and n + 1 == line
                for _, k, v, p, n in groups
            )
        ):
            return "supported"
        if (
            relation == "maven_project"
            and path in self.poms
            and item["technology"] == "Maven"
            and self.poms[path].tag == "project"
        ):
            return "supported"
        if (
            relation == "depends_on"
            and item["subject"] == str(PurePosixPath(path).parent)
            and self.direct(path, value, item["scope"])
        ):
            return "supported"
        return "unchecked"
