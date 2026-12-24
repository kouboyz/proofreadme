"""Source-only checks for the bounded pilot. No scanner or generator imports."""

import json
import re
from pathlib import PurePosixPath
from xml.etree import ElementTree as ET

from .oss_batch import check_bean
from .oss_imports import BUILD_FILES, JavaImports, code
from .oss_sources import DATA


class Reference:
    def __init__(self, root):
        self.files = {
            path.relative_to(root).as_posix(): path
            for path in root.rglob("*")
            if path.is_file() and (path.suffix == ".java" or path.name in BUILD_FILES)
        }
        self.imports = JavaImports(self)
        self.poms = {}
        for name, path in self.files.items():
            if path.name != "pom.xml":
                continue
            try:
                raw = path.read_text()
                if "<!DOCTYPE" in raw:
                    continue
                xml = ET.fromstring(raw)
            except (ET.ParseError, UnicodeDecodeError):
                continue
            for node in xml.iter():
                node.tag = node.tag.split("}")[-1]
            self.poms[name] = xml

    def java_name_signals(self, indexed):
        """Count the two Phase 6h basename signals independently, never emit names."""
        counts = {key: {"matched": 0, "indexed": 0} for key in ("token", "long_run")}
        for name in self.files:
            path = PurePosixPath(name)
            if path.suffix != ".java":
                continue
            if re.search("token", path.stem, re.IGNORECASE):
                reason = "token"
            elif re.search(r"[a-z0-9_+-]{48}", path.stem, re.IGNORECASE):
                reason = "long_run"
            else:
                continue
            counts[reason]["matched"] += 1
            counts[reason]["indexed"] += int(name in indexed)
        return counts

    def declaration_scope(self, name):
        return self.imports.source_kind(
            PurePosixPath(name), self.owner(name), declaration=True
        )

    def test_source(self, name):
        return self.declaration_scope(name) == "test_source"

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
                lines = (
                    code(self.files[path].read_text(), literal_marker='""')
                    if path in self.files
                    else []
                )
                ok = (
                    2 <= line <= len(lines)
                    and f"import org.springframework.batch.core.{kind}.{bean};" in lines
                    and "import org.springframework.context.annotation.Bean;" in lines
                    and re.fullmatch(r"@\s*Bean", lines[line - 2].strip())
                    and re.match(
                        rf"\s*public\s+{bean}\s+{re.escape(value)}\s*\(",
                        lines[line - 1],
                    )
                )
            if not ok or self.test_source(path):
                raise ValueError("invalid reference anchor")
        return groups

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
        if item.get("technology") == "Spring Batch" or relation in {
            "declares_job_bean",
            "declares_step_bean",
        }:
            return check_bean(self, item, groups)
        if (
            relation != "imports"
            and path.endswith(".java")
            and set(item["sections"]) != {"tree"}
        ):
            scope = self.declaration_scope(path)
            if scope != "production":
                return "test_source" if scope == "test_source" else "unchecked"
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
