"""Schema and deterministic identities for one repository snapshot."""

import hashlib
import json
import re
from collections import Counter
from typing import Literal, Self

from pydantic import Field, model_validator

from .. import parent_poms
from ..models import Command, Record, Text, require_unique
from . import safety
from .entrypoints import Entry, validate_entries
from .jobs import JavaJob
from .lifecycle import Lifecycle
from .members import JavaTitle, Member
from .methods import FileCall, MethodSite
from .settings import Setting, validate_settings

# Retain the existing strict API for non-Java consumers.
safe = safety.safe
SENSITIVE = safety.SENSITIVE

Usage = Literal["production", "test", "sample", "generated", "build", "unknown"]
FileUsage = Usage | Literal["excluded"]
Extractor = Literal["maven", "java", "batch_xml", "ci"]
EXTRACTOR_VERSIONS: dict[Extractor, str] = {
    "maven": "2",
    "java": "1",
    "batch_xml": "1",
    "ci": "1",
}


def digest(value: object) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


class SourceFile(Record):
    file: Text
    module: Text
    usage: FileUsage
    language: str | None = None
    build_tool: str | None = None
    test_root: Text | None = Field(default=None, exclude_if=lambda v: v is None)


InputTarget = Literal["java", "csv", "file", "directory", "link", "special", "unknown"]


class Issue(Record):
    file: Text
    reason: Text
    line: int | None = None
    # Name and entry failures do not have an ordinary file inventory record.
    target: InputTarget | None = Field(default=None, exclude_if=lambda v: v is None)
    usage: FileUsage | None = Field(default=None, exclude_if=lambda v: v is None)


MAX_PARENT_DEPTH = 48
MAX_EXTERNAL_DEPTH = 8


class ExternalParent(Record):
    """One local parent reference and its complete, nearest-first chain."""

    file: Text
    chain: list[parent_poms.ParentPin] = Field(
        min_length=1, max_length=MAX_EXTERNAL_DEPTH
    )


class ExternalBom(Record):
    """One exact import target followed by its pinned parents."""

    chain: list[parent_poms.ParentPin] = Field(
        min_length=1, max_length=MAX_EXTERNAL_DEPTH
    )


class MavenLocation(Record):
    """One-based XML positions, including for values that cannot be exported."""

    file: Text
    section: Literal["management", "dependency", "profile", "property", "project"]
    index: int = Field(ge=1)
    profile: int | None = Field(default=None, ge=1, exclude_if=lambda v: v is None)


class MavenDiagnostic(Record):
    module: Text
    reason: Text
    count: int = Field(gt=0)
    declarations: list[MavenLocation]


class DependencyOrigin(Record):
    direct: MavenLocation
    version_source: Literal["direct", "management"]
    scope_source: Literal["direct", "management", "default"]
    management: list[MavenLocation]
    imports: list[MavenLocation]
    import_properties: list[list[MavenLocation]]
    version_properties: list[MavenLocation]
    scope_properties: list[MavenLocation]


def check_profile(profile: str | None) -> None:
    if profile is not None and (
        not safe(profile)
        or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}", profile)
    ):
        raise ValueError("invalid Maven profile")


def parent_snapshot(
    source: str,
    links: list[ExternalParent],
    boms: list[ExternalBom] | None = None,
    profile: str | None = None,
) -> str:
    # Keep the original representation of snapshots without BOM/profile inputs.
    if boms or profile:
        return digest(
            [
                "maven-inputs-1",
                source,
                [link.model_dump() for link in links],
                [b.model_dump() for b in boms or []],
                profile,
            ]
        )
    return digest([source, [link.model_dump() for link in links]])


class Execution(Command):
    exit_code: int
    artifact: Text | None = None
    tests_run: int | None = Field(default=None, ge=0)
    tests_skipped: int | None = Field(
        default=None, ge=0, exclude_if=lambda v: v is None
    )
    tests_verified: bool

    @model_validator(mode="after")
    def check_tests(self) -> Self:
        if self.tests_skipped is not None and self.tests_run is None:
            raise ValueError("a skip count requires a separate run count")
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


def main_path(value: str) -> bool:
    return safe(value) and bool(
        re.fullmatch(
            r"[A-Za-z0-9_-][A-Za-z0-9_.-]*(?:/[A-Za-z0-9_-][A-Za-z0-9_.-]*)*", value
        )
    )


class FileAccess(Record):
    call_line: int = Field(ge=1)
    path_line: int = Field(ge=1)
    path: str | None

    @model_validator(mode="after")
    def check_path(self) -> Self:
        if self.path is not None and not main_path(self.path):
            raise ValueError("invalid file literal")
        return self


class StringTransform(Record):
    call_line: int = Field(ge=1)
    method: str = Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")
    declaration_line: int = Field(ge=1)
    operation_line: int = Field(ge=1)
    operation: Literal["toUpperCase", "toLowerCase", "trim", "strip"]

    @model_validator(mode="after")
    def check_name(self) -> Self:
        if not safe(self.method):
            raise ValueError("invalid method")
        return self


class MainFlow(Record):
    """Physical sites in the cited production Java class, all in the same file."""

    version: Literal["java-main-1"] = "java-main-1"
    entry_line: int = Field(ge=1)
    input: FileAccess
    transform: StringTransform
    output: FileAccess


class Evidence(Record):
    id: Text
    file: Text
    line: int | None = Field(default=None, ge=1)
    symbol: Text
    extractor: Extractor
    version: Text
    technology: Text | None = None
    main_flow: MainFlow | None = Field(default=None, exclude_if=lambda v: v is None)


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
    main_flow: MainFlow | None = None,
) -> str:
    fields = [repository, snapshot, file, line, symbol, extractor, version, technology]
    if main_flow is not None:
        fields.append(main_flow.model_dump())
    return "e_" + digest(fields)


class BatchFact(Record):
    id: str
    kind: Literal[
        "start",
        "reader",
        "processor",
        "writer",
        "chunk",
        "input",
        "uppercase",
        "insert",
    ]
    module: str
    file: str
    line: int = Field(ge=1)
    bean: str
    values: list[str] = Field(min_length=1)
    step_id: str | None
    job_id: str | None


class EvidenceStore(Record):
    schema_version: Literal["1"] = "1"
    repository: Text
    snapshot: str = Field(pattern=r"^[0-9a-f]{64}$")
    directories: list[str]
    modules: list[str]
    files: list[SourceFile]
    external_parents: list[ExternalParent] = Field(
        default_factory=list, exclude_if=lambda items: not items
    )
    external_boms: list[ExternalBom] = Field(
        default_factory=list, exclude_if=lambda v: not v
    )
    maven_profile: str | None = Field(default=None, exclude_if=lambda v: v is None)
    dependency_origins: dict[str, DependencyOrigin] = Field(
        default_factory=dict, exclude_if=lambda v: not v
    )
    maven_diagnostics: list[MavenDiagnostic] = Field(
        default_factory=list, exclude_if=lambda v: not v
    )
    source_snapshot: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$", exclude_if=lambda value: value is None
    )
    signature_records: dict[str, dict[str, int]] = Field(
        default_factory=dict, exclude_if=lambda v: not v
    )
    java_jobs: dict[str, JavaJob] = Field(
        default_factory=dict, exclude_if=lambda v: not v
    )
    java_titles: dict[str, JavaTitle] = Field(
        default_factory=dict, exclude_if=lambda v: not v
    )
    public_members: dict[str, list[Member]] = Field(
        default_factory=dict, exclude_if=lambda v: not v
    )
    io_calls: dict[str, list[FileCall]] = Field(
        default_factory=dict, exclude_if=lambda v: not v
    )
    method_sites: list[MethodSite] = Field(
        default_factory=list, exclude_if=lambda v: not v
    )
    documented_commands: list[
        Literal[
            "mvn clean package -P local",
            "mvn clean package",
            "mvn clean install",
            "mvn test",
        ]
    ] = Field(default_factory=list, exclude_if=lambda v: not v, max_length=2)
    batch_links: list[BatchFact] = Field(
        default_factory=list, exclude_if=lambda v: not v
    )
    settings: list[Setting] = Field(default_factory=list, exclude_if=lambda v: not v)
    entries: list[Entry] = Field(default_factory=list, exclude_if=lambda v: not v)
    lifecycles: list[Lifecycle] = Field(
        default_factory=list, exclude_if=lambda v: not v
    )
    profile_modules: list[str] = Field(default_factory=list, exclude_if=lambda v: not v)
    wrappers: list[str] = Field(default_factory=list, exclude_if=lambda v: not v)
    maven_overrides: list[str] = Field(default_factory=list, exclude_if=lambda v: not v)
    facts: list[Fact]
    evidence: list[Evidence]
    unresolved: list[Issue]
    excluded_inputs: list[Issue] = Field(
        default_factory=list, exclude_if=lambda items: not items
    )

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
        if any(name.startswith("maven:") for name in files | modules):
            raise ValueError("external source in local inventory")
        refs = {item.id: item for item in self.evidence}
        if {f.evidence_id for f in self.facts} != refs.keys():
            raise ValueError("inconsistent evidence")
        check_profile(self.maven_profile)
        if (
            self.external_parents
            or self.external_boms
            or self.maven_profile
            or self.source_snapshot
        ):
            self.check_parents(refs)
        elif any(ref.file not in files for ref in self.evidence) or any(
            f.relation == "inherits_external" for f in self.facts
        ):
            raise ValueError("unknown file")
        for source in self.files:
            if source.test_root is not None and not (
                source.usage == "test"
                and source.language == "Java"
                and source.file.endswith(".java")
                and source.file.startswith(source.test_root + "/")
                and (
                    source.module == "."
                    or source.test_root.startswith(source.module + "/")
                )
                and safe(source.test_root)
                and re.fullmatch(r"\w[\w.-]*(?:/\w[\w.-]*)*", source.test_root)
            ):
                raise ValueError("invalid registered test source")
        self.check_lifecycles()
        self.check_maven_locations()
        validate_settings(
            self.settings, self.files, self.facts, self.evidence, self.unresolved
        )
        validate_entries(self.entries, self.files, self.facts, self.evidence)
        if self.signature_records:
            self.check_signatures(refs)
        if self.java_jobs or self.java_titles or self.public_members:
            self.check_java_declarations(refs)
        if self.io_calls:
            owners = {
                f.id
                for f in self.facts
                if f.fact_type == "java_type"
                and f.usage == "production"
                and f.relation == "declares_class"
            }
            for key, calls in self.io_calls.items():
                if key not in owners or not calls:
                    raise ValueError("invalid file call owner")
                require_unique([c.name for c in calls])
        if self.method_sites:
            entries = {e.id for e in self.entries}
            require_unique([(s.entry_id, s.name) for s in self.method_sites])
            if any(s.entry_id not in entries for s in self.method_sites):
                raise ValueError("unknown entry method")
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
                ref.main_flow,
            ):
                raise ValueError("inconsistent evidence ID")
        for fact in self.facts:
            ref = refs[fact.evidence_id]
            if ref.main_flow is not None:
                if not (
                    ref.extractor == "java"
                    and ref.line is not None
                    and fact.usage == "production"
                    and fact.fact_type == "java_type"
                    and fact.relation == "declares_class"
                ):
                    raise ValueError("invalid main flow owner")
                MainFlow.model_validate(ref.main_flow.model_dump())
            if fact.id != fact_id(self.repository, fact, ref.file, ref.symbol):
                raise ValueError("inconsistent fact ID")
        return self

    def check_signatures(self, refs: dict[str, Evidence]) -> None:
        types = {
            f.id: f
            for f in self.facts
            if f.fact_type == "java_type"
            and f.usage == "production"
            and refs[f.evidence_id].extractor == "java"
        }
        for key, records in self.signature_records.items():
            owner = types.get(key)
            if (
                not owner
                or owner.relation != "declares_interface"
                or not 1 <= len(records) <= 32
            ):
                raise ValueError("invalid signature owner")
            line = refs[owner.evidence_id].line
            for target, site in records.items():
                peer = types.get(target)
                if not (
                    peer
                    and peer.relation == "declares_record"
                    and peer.module == owner.module
                    and peer.object.rpartition(".")[0]
                    == owner.object.rpartition(".")[0]
                    and line
                    and site >= line
                ):
                    raise ValueError("invalid signature reference")

    def check_java_declarations(self, refs: dict[str, Evidence]) -> None:
        types = {}
        routes = {}
        headings = {}
        for fact in self.facts:
            ref = refs[fact.evidence_id]
            if fact.usage != "production" or ref.extractor != "java" or not ref.line:
                continue
            if fact.fact_type == "java_type" and fact.relation in {
                "declares_class",
                "declares_interface",
            }:
                types[fact.id] = ref.line
                if heading := self.java_titles.get(fact.id):
                    headings[fact.module, ref.file, fact.object] = heading
            elif fact.fact_type == "endpoint":
                routes[fact.id] = (fact.module, ref.file, fact.subject)
        classes = {f.id for f in self.facts if f.relation == "declares_class"}
        for key, job in self.java_jobs.items():
            if (
                key not in classes
                or key not in types
                or (job.summary_line or job.line) > types[key]
            ):
                raise ValueError("invalid job owner")
        for key, heading in self.java_titles.items():
            if key in types:
                if heading.line > types[key]:
                    raise ValueError("title after declaration")
            elif (
                key not in routes
                or not heading.label.endswith("API")
                or headings.get(routes[key]) != heading
            ):
                raise ValueError("invalid title owner")
        for key, members in self.public_members.items():
            if (
                key not in types
                or not 1 <= len(members) <= 16
                or any(m.line < types[key] for m in members)
            ):
                raise ValueError("invalid member owner")
            require_unique([m.name for m in members])

    def check_lifecycles(self) -> None:
        projects = {
            f.module
            for f in self.facts
            if f.fact_type == "project" and f.usage == "build"
        }
        poms = {s.file for s in self.files if s.build_tool == "Maven"}
        poms.update(
            "maven:" + pin.gav for link in self.external_parents for pin in link.chain
        )
        if self.profile_modules and (
            self.maven_profile is None or not set(self.profile_modules) <= projects
        ):
            raise ValueError("unknown Maven profile owner")
        require_unique([item.module for item in self.lifecycles])
        for item in self.lifecycles:
            Lifecycle.model_validate(item.model_dump())
            module = item.module
            path = "pom.xml" if module == "." else f"{module}/pom.xml"
            if (
                module not in projects
                or item.sources[0].file != path
                or any(site.file not in poms for site in item.sources)
                or item.profile not in (None, self.maven_profile)
            ):
                raise ValueError("unbound lifecycle")
        directories = {".", *self.directories}
        for inventory in (self.wrappers, self.maven_overrides):
            if inventory != sorted(set(inventory)) or not set(inventory) <= directories:
                raise ValueError("invalid Maven launcher inventory")

    def check_maven_locations(self) -> None:
        """Validate references here. The verifier independently replays their order."""
        local = {f.file: f.module for f in self.files if f.build_tool == "Maven"}
        known = set(local) | {
            "maven:" + pin.gav
            for model in [*self.external_parents, *self.external_boms]
            for pin in model.chain
        }

        def check(place: MavenLocation) -> None:
            if place.file not in known or (place.profile and not self.maven_profile):
                raise ValueError("unbound Maven location")

        for fid, row in self.dependency_origins.items():
            if (
                not re.fullmatch("f_[a-f0-9]{64}", fid)
                or row.direct.file not in local
                or row.direct.section != "dependency"
                or len(row.imports) != len(row.import_properties)
                or (
                    not row.management
                    and "management" in (row.version_source, row.scope_source)
                )
            ):
                raise ValueError("invalid dependency origin")
            check(row.direct)
            for place in (*row.management, *row.imports):
                check(place)
                if place.section != "management":
                    raise ValueError("invalid management location")
            for group in (
                row.version_properties,
                row.scope_properties,
                *row.import_properties,
            ):
                for place in group:
                    check(place)
                    if place.section not in {"property", "project"}:
                        raise ValueError("invalid property location")
        if self.maven_diagnostics:
            counts = Counter(
                (local[i.file], i.reason) for i in self.unresolved if i.file in local
            )
            if sorted(counts.items()) != [
                ((g.module, g.reason), g.count) for g in self.maven_diagnostics
            ]:
                raise ValueError("inconsistent Maven diagnostics")
            for group in self.maven_diagnostics:
                for place in group.declarations:
                    check(place)

    def check_parents(self, refs: dict[str, Evidence]) -> None:
        if (
            not (self.external_parents or self.external_boms or self.maven_profile)
            or not self.source_snapshot
            or self.snapshot
            != parent_snapshot(
                self.source_snapshot,
                self.external_parents,
                self.external_boms,
                self.maven_profile,
            )
        ):
            raise ValueError("inconsistent parent inventory")
        pins = parent_poms.pins() if self.external_parents or self.external_boms else {}
        require_unique([b.chain[0].gav for b in self.external_boms])
        for bom in self.external_boms:
            require_unique([p.gav for p in bom.chain])
            if any(pins.get(p.gav) != p for p in bom.chain):
                raise ValueError("unknown external BOM")
        files = {s.file: s for s in self.files}
        require_unique([entry.file for entry in self.external_parents])
        chains = {}
        for entry in self.external_parents:
            require_unique([p.gav for p in entry.chain])
            src = files.get(entry.file)
            if (
                not src
                or src.build_tool != "Maven"
                or not entry.chain
                or any(pins.get(p.gav) != p for p in entry.chain)
            ):
                raise ValueError("unknown external parent")
            chains[entry.file] = ["maven:" + p.gav for p in entry.chain]

        local = {}
        bound = {}
        for fact in self.facts:
            if fact.relation == "inherits":
                local[fact.module] = fact.object
            if fact.relation == "inherits_external":
                ref = refs[fact.evidence_id]
                if (
                    fact.fact_type != "parent"
                    or ref.extractor != "maven"
                    or ref.file not in chains
                    or files[ref.file].module != fact.module
                    or chains[ref.file][0] != "maven:" + fact.object
                    or fact.module in bound
                ):
                    raise ValueError("inconsistent external parent")
                bound[fact.module] = chains[ref.file]
        for fact in self.facts:
            if (
                fact.fact_type == "project"
                and refs[fact.evidence_id].file in chains
                and fact.module not in bound
            ):
                raise ValueError("missing external parent")
        for fact in self.facts:
            ref = refs[fact.evidence_id]
            if ref.file in files:
                continue
            # Only compiler metadata may name a non-local source. Require an
            # unbroken path from this module to that particular approved chain.
            module = fact.module
            for _ in range(MAX_PARENT_DEPTH):
                if module not in local:
                    break
                module = local[module]
            if (
                ref.extractor != "maven"
                or fact.fact_type != "java_version"
                or ref.file not in bound.get(module, ())
            ):
                raise ValueError("unknown compiler origin")


class Collector:
    def __init__(self, repository: str, snapshot: str, issues: list[Issue]):
        self.repository = repository
        self.snapshot = snapshot
        self.issues = issues.copy()
        self.facts: dict[str, Fact] = {}
        self.evidence: dict[str, Evidence] = {}
        self.settings: list[Setting] = []
        self.signature_records: dict[str, dict[str, int]] = {}
        self.java_jobs: dict[str, JavaJob] = {}
        self.java_titles: dict[str, JavaTitle] = {}
        self.public_members: dict[str, list[Member]] = {}
        self.io_calls: dict[str, list[FileCall]] = {}
        self.method_sites: list[MethodSite] = []
        self.entries: list[Entry] = []
        self.lifecycles: list[Lifecycle] = []
        self.profile_modules: set[str] = set()
        self.dependency_origins: dict[str, DependencyOrigin] = {}
        self.maven_locations: dict[tuple[str, str], list[MavenLocation]] = {}

    def maven_issue(
        self, source: SourceFile, reason: str, *locations: MavenLocation
    ) -> None:
        self.issue(source.file, reason)
        self.maven_locations.setdefault((source.module, reason), []).extend(locations)

    def diagnostics(self, files: dict[str, SourceFile]) -> list[MavenDiagnostic]:
        counts: dict[tuple[str, str], int] = {}
        for issue in self.issues:
            source = files.get(issue.file)
            if source and source.build_tool == "Maven":
                key = (source.module, issue.reason)
                counts[key] = counts.get(key, 0) + 1
        return [
            MavenDiagnostic(
                module=module,
                reason=reason,
                count=count,
                declarations=self.maven_locations.get((module, reason), []),
            )
            for (module, reason), count in sorted(counts.items())
        ]

    def sorted_entries(self) -> list[Entry]:
        return sorted(self.entries, key=lambda e: (e.module, e.file, e.line, e.owner))

    def sorted_settings(self) -> list[Setting]:
        return sorted(
            self.settings, key=lambda s: (s.module, s.file, s.line, s.kind, s.value)
        )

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
        origin: DependencyOrigin | None = None,
        main_flow: MainFlow | None = None,
    ) -> Fact | None:
        if not safety.safe_fields(
            source.file, extractor, relation, symbol, subject, target
        ):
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
        if origin:
            self.dependency_origins[fid] = origin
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
            main_flow,
        )
        self.evidence[eid] = Evidence(
            id=eid,
            file=source.file,
            line=line,
            symbol=symbol,
            extractor=extractor,
            version=version,
            technology=technology,
            main_flow=main_flow,
        )
        self.facts[fid] = Fact(id=fid, evidence_id=eid, **claim.model_dump())
        return self.facts[fid]
