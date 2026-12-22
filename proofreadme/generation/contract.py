"""Common citation format, vocabulary and budgets shared by selection and evaluation."""

from typing import Literal

from pydantic import Field

from ..analysis.evidence import Evidence, Execution, Fact
from ..models import Identifier, Record

FEATURE_LIMIT = 5
OVERVIEW_LIMIT = 2
FEATURES = ("endpoint", "job", "step", "java_type")
EDGES = ("module_dependency", "static_import")
BADGES = ("java_type", "project", "dependency", "endpoint", "job", "step", "ci_run")
TREE = ("java_type", "job", "project")
Section = Literal[
    "badges", "overview", "features", "tree", "architecture", "build", "test"
]


class Citation(Record):
    fact_id: str = Field(pattern=r"^f_[0-9a-f]{64}$")
    evidence_id: str = Field(pattern=r"^e_[0-9a-f]{64}$")


class Sections(Record):
    badges: list[Citation]
    overview: list[Citation]
    features: list[Citation]
    tree: list[Citation]
    architecture: list[Citation]
    build: list[Citation]
    test: list[Citation]


class Exclusion(Citation):
    section: Section | None = None
    reason: Literal[
        "out_of_scope",
        "build_metadata",
        "already_represented",
        "unsupported_fact",
        "container_type",
        "duplicate",
        "feature_limit",
        "not_selected",
        "definition_only",
        "failed_run",
        "no_build_artifact",
        "not_build_run",
        "tests_not_verified",
        "unverified_run",
    ]


class Audit(Record):
    policy_version: Identifier
    template_version: Literal["ja-1"]
    repository: str
    snapshot: str
    sections: Sections
    excluded: list[Exclusion]
    missing: list[Section]
    unresolved_count: int


def tree_path(ref: Evidence) -> str:
    parts = ref.file.split("/")
    if len(parts) == 1:
        return ref.file
    depth = 2 if ref.extractor == "batch_xml" and len(parts) > 2 else 1
    return "/".join(parts[:depth]) + "/"


def in_scope(fact: Fact) -> bool:
    return fact.usage in {"production", "build"} and fact.scope != "test"


def command_exclusion(fact: Fact, section: Section) -> str | None:
    run = fact.command
    if not isinstance(run, Execution):
        return "definition_only"
    if run.exit_code != 0:
        return "failed_run"
    if section == "build":
        if fact.usage != "build" or not set(run.argv) & {
            "package",
            "verify",
            "install",
        }:
            return "not_build_run"
        if not run.artifact:
            return "no_build_artifact"
    elif section == "test" and not run.tests_verified:
        return "tests_not_verified"
    return None
