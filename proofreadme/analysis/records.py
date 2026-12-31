"""Bounded XML parsing, Jakarta Batch job definitions and synthetic CI records."""

import json
import re
from xml.etree import ElementTree as ET

from pydantic import Field

from ..models import Command, Text, unique_keys
from .evidence import Collector, Execution, SourceFile, safe


class _Builder(ET.TreeBuilder):
    def doctype(self, name, pubid, system):
        raise ValueError("doctype not permitted")


def parse_xml(text: str) -> ET.Element:
    parser = ET.XMLParser(target=_Builder())
    try:
        return ET.fromstring(text, parser=parser)
    except ET.ParseError as exc:
        raise ValueError("invalid xml") from exc


def batch_xml(source: SourceFile, text: str, out: Collector) -> None:
    try:
        job = parse_xml(text)
    except ValueError:
        out.issue(source.file, "invalid_batch_xml")
        return
    prefix = "{https://jakarta.ee/xml/ns/jakartaee}"
    name = job.get("id", "")
    if job.tag != prefix + "job" or not identifier(name):
        out.issue(source.file, "invalid_job")
        return
    out.add(
        source,
        "batch_xml",
        name,
        "job",
        source.module,
        "defines_job",
        name,
        technology="Jakarta Batch",
    )
    for step in job.iter(prefix + "step"):
        item = step.get("id", "")
        if not identifier(item):
            out.issue(source.file, "invalid_step")
            continue
        out.add(
            source,
            "batch_xml",
            item,
            "step",
            name,
            "has_step",
            item,
            technology="Jakarta Batch",
        )


def identifier(value: str) -> bool:
    return bool(re.fullmatch(r"[\w][\w.-]*", value) and safe(value))


class CI(Command):
    run_id: Text | None = None
    module: Text
    exit_code: int | None = None
    artifact: Text | None = None
    tests_run: int | None = Field(default=None, ge=0)
    tests_skipped: int | None = Field(default=None, ge=0)


GOALS = {
    "clean",
    "compile",
    "test",
    "test-compile",
    "package",
    "verify",
    "install",
    "validate",
    "integration-test",
}
FLAGS = {
    "-B",
    "--batch-mode",
    "-o",
    "--offline",
    "-q",
    "--quiet",
    "-ntp",
    "--no-transfer-progress",
}


def relative(value: str) -> bool:
    return safe(value) and (
        value == "." or all(identifier(p) for p in value.split("/"))
    )


def ci(
    source: SourceFile,
    text: str,
    out: Collector,
    modules: set[str],
    root_artifact: str | None,
) -> None:
    try:
        row = CI.model_validate(json.loads(text, object_pairs_hook=unique_keys))
    except (ValueError, RecursionError):
        out.issue(source.file, "invalid_ci")
        return
    goals = set(row.argv[1:]) & GOALS
    if (
        row.argv[0] not in {"mvn", "mvnw", "./mvnw"}
        or not goals
        or len(row.argv) > 32
        or set(row.argv[1:]) - GOALS - FLAGS
        or any(
            not safe(str(n))
            for n in (row.exit_code, row.tests_run, row.tests_skipped)
            if n is not None
        )
        or not relative(row.module)
        or not relative(row.cwd)
        or (row.run_id is not None and not identifier(row.run_id))
        or (row.artifact is not None and not relative(row.artifact))
    ):
        out.issue(source.file, "unsafe_ci")
        return
    # A standalone record may carry a logical name for the root module.
    alias = (
        modules == {"."}
        and row.cwd == "."
        and identifier(row.module)
        and (root_artifact is None or root_artifact == row.module)
    )
    if row.cwd != row.module and not alias:
        out.issue(source.file, "ci_module_mismatch")
        return
    if row.cwd not in modules:
        out.issue(source.file, "ci_module_mismatch")
        return
    if source.usage != "build" or source.file != "ci.json":
        out.issue(source.file, "unsupported_ci_location")
        return
    usage = "test" if goals & {"test", "integration-test"} else "build"
    if row.exit_code is None or row.run_id is None:
        if row.model_fields_set == {"cwd", "module", "argv"}:
            out.add(
                source,
                "ci",
                "argv",
                "command_definition",
                row.module,
                "defines_command",
                row.argv[0],
                command=Command(cwd=row.cwd, argv=row.argv),
                module=row.cwd,
                usage=usage,
                technology="Maven",
            )
        else:
            out.issue(source.file, "command_without_run")
        return
    if row.tests_skipped is not None and row.tests_run is None:
        out.issue(source.file, "invalid_ci")
        return
    if (row.tests_run or row.tests_skipped) and not goals & {
        "test",
        "package",
        "verify",
        "integration-test",
        "install",
    }:
        out.issue(source.file, "ci_goal_mismatch")
        return
    execution = Execution(
        cwd=row.cwd,
        argv=row.argv,
        exit_code=row.exit_code,
        artifact=row.artifact,
        tests_run=row.tests_run,
        tests_skipped=row.tests_skipped,
        tests_verified=row.exit_code == 0 and (row.tests_run or 0) > 0,
    )
    out.add(
        source,
        "ci",
        row.run_id,
        "ci_run",
        row.module,
        "recorded",
        row.run_id,
        command=execution,
        module=row.cwd,
        usage=usage,
        technology="Maven",
    )
