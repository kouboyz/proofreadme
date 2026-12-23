"""Schema and deterministic identities for one repository snapshot."""

import hashlib
import json
import re
from typing import Literal, Self

from pydantic import Field, model_validator

from ..models import Command, Record, Text, require_unique

Usage = Literal["production", "test", "sample", "generated", "build", "unknown"]
FileUsage = Usage | Literal["excluded"]
Extractor = Literal["maven", "java", "batch_xml", "ci"]
EXTRACTOR_VERSIONS: dict[Extractor, str] = {
    "maven": "2",
    "java": "1",
    "batch_xml": "1",
    "ci": "1",
}

# Never serialize unbounded free text, exception details or source excerpts.
SENSITIVE = re.compile(
    r"password|passwd|pwd|secret|api[_-]?key|access[_-]?key|private[_-]?key|"
    r"credential|bearer|token|gh[pousr]_|github_pat_|AKIA[A-Z0-9]{16}|"
    r"sk[-_](?:live|test|proj)[_-]|sk-[a-z0-9_-]{12}|xox[baprs]-|AIza[\w-]{20}|[a-z0-9_+-]{48}",
    re.IGNORECASE,
)


def safe(value: str) -> bool:
    return 0 < len(value) <= 512 and not SENSITIVE.search(value)


def digest(value: object) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


class SourceFile(Record):
    file: Text
    module: Text
    usage: FileUsage
    language: str | None = None
    build_tool: str | None = None


class Issue(Record):
    file: Text
    reason: Text
    line: int | None = None


class Execution(Command):
    exit_code: int
    artifact: Text | None = None
    tests_run: int | None = Field(default=None, ge=0)
    tests_verified: bool

    @model_validator(mode="after")
    def check_tests(self) -> Self:
        if self.tests_verified != (self.exit_code == 0 and (self.tests_run or 0) > 0):
            raise ValueError("inconsistent test status")
        return self


class Claim(Record):
    module: Text
    fact_type: Text
    usage: Usage
    subject: Text
    relation: Text
    object: Text
    scope: Text | None = None
    command: Execution | Command | None = None

    @model_validator(mode="after")
    def command_kind(self) -> Self:
        expected = {"ci_run": Execution, "command_definition": Command}.get(
            self.fact_type
        )
        if type(self.command) is not (expected or type(None)):
            raise ValueError("inconsistent command kind")
        return self


class Fact(Claim):
    id: Text
    evidence_id: Text


class Evidence(Record):
    id: Text
    file: Text
    line: int | None = Field(default=None, ge=1)
    symbol: Text
    extractor: Extractor
    version: Text
    technology: Text | None = None


def fact_id(repository: str, claim: Claim, file: str, symbol: str) -> str:
    # Exclude the IDs of a deserialized Fact. Line shifts preserve its identity.
    meaning = claim.model_dump(include=set(Claim.model_fields))
    return "f_" + digest([repository, meaning, file, symbol])


def evidence_id(
    repository: str,
    snapshot: str,
    file: str,
    line: int | None,
    symbol: str,
    extractor: Extractor,
    version: str,
    technology: str | None,
) -> str:
    return "e_" + digest(
        [repository, snapshot, file, line, symbol, extractor, version, technology]
    )


class EvidenceStore(Record):
    schema_version: Literal["1"] = "1"
    repository: Text
    snapshot: str = Field(pattern=r"^[0-9a-f]{64}$")
    directories: list[str]
    modules: list[str]
    files: list[SourceFile]
    facts: list[Fact]
    evidence: list[Evidence]
    unresolved: list[Issue]

    @model_validator(mode="after")
    def references(self) -> Self:
        require_unique(self.directories)
        require_unique(self.modules)
        require_unique([item.file for item in self.files])
        require_unique([item.id for item in self.facts])
        require_unique([item.id for item in self.evidence])
        modules = set(self.modules)
        if any(item.module not in modules for item in [*self.files, *self.facts]):
            raise ValueError("unknown module")
        files = {item.file for item in self.files}
        if any(item.file not in files for item in self.evidence):
            raise ValueError("unknown file")
        refs = {item.id: item for item in self.evidence}
        if {f.evidence_id for f in self.facts} != refs.keys():
            raise ValueError("inconsistent evidence")
        for ref in self.evidence:
            if ref.id != evidence_id(
                self.repository,
                self.snapshot,
                ref.file,
                ref.line,
                ref.symbol,
                ref.extractor,
                ref.version,
                ref.technology,
            ):
                raise ValueError("inconsistent evidence ID")
        for fact in self.facts:
            ref = refs[fact.evidence_id]
            if fact.id != fact_id(self.repository, fact, ref.file, ref.symbol):
                raise ValueError("inconsistent fact ID")
        return self


class Collector:
    def __init__(self, repository: str, snapshot: str, issues: list[Issue]):
        self.repository = repository
        self.snapshot = snapshot
        self.issues = issues.copy()
        self.facts: dict[str, Fact] = {}
        self.evidence: dict[str, Evidence] = {}

    def issue(self, file: str, reason: str, line: int | None = None) -> None:
        self.issues.append(Issue(file=file, reason=reason, line=line))

    def add(
        self,
        source: SourceFile,
        extractor: Extractor,
        symbol: str,
        fact_type: str,
        subject: str,
        relation: str,
        target: str,
        *,
        line: int | None = None,
        module: str | None = None,
        usage: Usage | None = None,
        scope: str | None = None,
        command: Execution | Command | None = None,
        technology: str | None = None,
    ) -> None:
        if not all(safe(s) for s in (symbol, subject, target)):
            self.issue(source.file, "unsafe_value", line)
            return
        claim = Claim(
            module=module or source.module,
            usage=usage or source.usage,
            fact_type=fact_type,
            subject=subject,
            relation=relation,
            object=target,
            scope=scope,
            command=command,
        )
        fid = fact_id(self.repository, claim, source.file, symbol)
        if fid in self.facts:
            return
        version = EXTRACTOR_VERSIONS[extractor]
        eid = evidence_id(
            self.repository,
            self.snapshot,
            source.file,
            line,
            symbol,
            extractor,
            version,
            technology,
        )
        self.evidence[eid] = Evidence(
            id=eid,
            file=source.file,
            line=line,
            symbol=symbol,
            extractor=extractor,
            version=version,
            technology=technology,
        )
        self.facts[fid] = Fact(id=fid, evidence_id=eid, **claim.model_dump())
