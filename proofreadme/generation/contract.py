"""Common citation format, vocabulary and budgets shared by selection and evaluation."""

import re
from typing import Literal, Self

from pydantic import Field, model_validator

from ..analysis.entrypoints import Entry
from ..analysis.evidence import Evidence, Execution, Fact
from ..analysis.settings import Setting
from ..models import Command, Identifier, Record
from .architecture_choice import Choice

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


ModuleStatus = Literal["selected", "feature_limit", "no_candidate", "out_of_scope"]


class ModuleCoverage(Record):
    numerator: int = Field(ge=0, le=FEATURE_LIMIT)
    denominator: int = Field(ge=0)
    rate: float | None = Field(ge=0, le=1)

    @classmethod
    def from_status(cls, status: dict[str, ModuleStatus]) -> Self:
        shown = sum(value == "selected" for value in status.values())
        eligible = shown + sum(value == "feature_limit" for value in status.values())
        return cls(
            numerator=shown,
            denominator=eligible,
            rate=shown / eligible if eligible else None,
        )


class Instruction(Command):
    section: Literal["build", "test"]
    origin: Literal["pom", "definition", "execution"]
    targets: list[str] = Field(min_length=1)


class Guidance(Record):
    """Additional citations. Never count these as verified runs or diagrams."""

    version: Literal["guidance-3"] = "guidance-3"
    commands: list[Instruction]
    projects: list[Citation]
    settings: list[Setting]
    test_dependencies: list[Citation]
    test_sources: list[str]
    definitions: list[Citation]
    executions: list[Citation]
    entries: list[Entry]


class Audit(Record):
    guidance: Guidance | None = Field(default=None, exclude_if=lambda v: v is None)
    architecture_choice: Choice | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    policy_version: Identifier
    template_version: Literal["ja-1", "ja-2"]
    repository: str
    snapshot: str
    sections: Sections
    excluded: list[Exclusion]
    missing: list[Section]
    unresolved_count: int
    module_status: dict[str, ModuleStatus] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    module_coverage: ModuleCoverage | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def versioned_fields(self) -> Self:
        if self.policy_version in {"rules-3", "verified-ai-2", "preview-ai-2"}:
            if (
                self.template_version != "ja-2"
                or self.module_status is None
                or self.module_coverage
                != ModuleCoverage.from_status(self.module_status)
            ):
                raise ValueError("invalid module coverage")
        elif (
            self.template_version != "ja-1"
            or self.module_status is not None
            or self.module_coverage is not None
        ):
            raise ValueError("invalid legacy audit")
        return self


def parameterized_route(fact: Fact) -> bool:
    return fact.fact_type == "endpoint" and any(
        re.fullmatch(r"\{[\w.-]+\}", part)
        for part in fact.object.partition(" ")[2].split("/")
    )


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
