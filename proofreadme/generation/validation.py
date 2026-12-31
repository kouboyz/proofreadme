"""Constrain the display vocabulary even when an input's hashes were recomputed."""

import re
from collections import defaultdict
from pathlib import PurePosixPath
from unicodedata import category

from ..analysis.evidence import (
    EXTRACTOR_VERSIONS,
    Evidence,
    EvidenceStore,
    Execution,
    Fact,
    safe,
)
from ..analysis.imports import ImportTargets
from ..analysis.java import VERBS
from ..analysis.maven import MAX_PARENT_DEPTH, TECH, source_path
from ..analysis.records import FLAGS, GOALS, identifier, relative
from ..analysis.safety import java_file, safe_fields
from ..analysis.scanner import TOOLS, classify, declared_usage, module_for
from .contract import (
    BADGES,
    EDGES,
    FEATURE_LIMIT,
    FEATURES,
    OVERVIEW_LIMIT,
    TREE,
    Audit,
    command_exclusion,
    in_scope,
)
from .guidance import collect

JAVA_TYPES = {"declares_class", "declares_record", "declares_interface"}
SCOPES = {"compile", "provided", "runtime"}


def java_qualified_name(value: str) -> bool:
    """Keep Java spelling, including combining marks, but exclude invisible controls."""
    for part in value.split("."):
        if not part:
            return False
        for index, char in enumerate(part):
            kind = category(char)
            if kind.startswith("L") or kind in {"Nl", "Sc", "Pc"}:
                continue
            if index == 0 or kind not in {"Nd", "Mn", "Mc"}:
                return False
    return True


def check_ci(
    f: Fact, ref: Evidence, active: set[str], root_artifact: str | None
) -> bool:
    cmd = f.command
    if not cmd:
        return False
    goals = set(cmd.argv[1:]) & GOALS
    alias = (
        active == {"."} and identifier(f.subject) and root_artifact in (None, f.subject)
    )
    if not (
        ref.extractor == "ci"
        and ref.file == "ci.json"
        and ref.technology == "Maven"
        and f.module == cmd.cwd
        and f.module in active
        and (f.module == f.subject or alias)
        and cmd.argv[0] in {"mvn", "./mvnw", "mvnw"}
        and len(cmd.argv) <= 32
        and goals
        and set(cmd.argv[1:]) <= GOALS | FLAGS
        and f.usage == ("test" if goals & {"test", "integration-test"} else "build")
    ):
        return False
    if isinstance(cmd, Execution):
        return bool(
            f.relation == "recorded"
            and f.object == ref.symbol
            and safe(str(cmd.exit_code))
            and (cmd.tests_run is None or safe(str(cmd.tests_run)))
            and (
                cmd.tests_skipped is None
                or (cmd.tests_run is not None and safe(str(cmd.tests_skipped)))
            )
            and cmd.tests_verified == (cmd.exit_code == 0 and (cmd.tests_run or 0) > 0)
            and identifier(f.object)
            and (not cmd.artifact or relative(cmd.artifact))
            and (
                not (cmd.tests_run or cmd.tests_skipped)
                or goals & {"test", "integration-test", "package", "verify", "install"}
            )
        )
    return f.relation == "defines_command" and f.object == cmd.argv[0]


def check_declaration(f: Fact, ref: Evidence, usage: str, active: set[str]) -> bool:
    kind, rel, tech = f.fact_type, f.relation, ref.technology
    if kind in ("project", "dependency", "module_dependency"):
        if (
            ref.extractor != "maven"
            or usage != "build"
            or f.subject != f.module
            or PurePosixPath(ref.file).name != "pom.xml"
        ):
            return False
        if kind == "project":
            return rel == "maven_project" and f.usage == "build" and tech == "Maven"
        if f.scope not in SCOPES or f.usage != "production":
            return False
        if kind == "dependency":
            return rel == "declares_dependency" and tech == TECH.get(
                f.object.rpartition(":")[0]
            )
        return rel == "depends_on" and f.object in active and f.object != f.subject
    if f.usage != "production" or usage != "production" or f.scope is not None:
        return False
    if ref.extractor == "batch_xml":
        return (
            tech == "Jakarta Batch"
            and ref.symbol == f.object
            and identifier(f.object)
            and (
                (kind == "job" and rel == "defines_job")
                or (kind == "step" and rel == "has_step" and identifier(f.subject))
            )
        )
    if ref.extractor != "java" or not ref.file.endswith(".java"):
        return False
    if kind == "static_import":
        return (
            rel == "imports"
            and f.subject == f.module
            and f.object in active
            and f.subject != f.object
        )
    if kind == "java_type":
        return (
            rel in JAVA_TYPES
            and tech == "Java"
            and f.object.rpartition(".")[2] == ref.symbol
            and java_qualified_name(f.object)
        )
    if kind == "endpoint":
        verb, _, path = f.object.partition(" ")
        return (
            rel == "declares"
            and tech in {"Spring MVC", "Jakarta REST"}
            and verb in VERBS
            and bool(re.fullmatch(r"/[\w./{}~-]*", path))
        )
    if kind not in {"job", "step"} or tech != "Spring Batch" or ref.symbol != f.object:
        return False
    if rel == f"declares_{kind}_bean":
        return (
            ref.line is not None
            and "." not in f.object
            and java_qualified_name(f.object)
            and java_qualified_name(f.subject)
        )
    return rel == f"defines_{kind}" and bool(re.fullmatch(r"[\w./{}~-]+", f.object))


def check_edges(store: EvidenceStore, refs: dict[str, Evidence]) -> None:
    """Match both ends independently against declarations in this snapshot."""
    owners = defaultdict(list)
    java_sources = set()
    methods = set()
    projects = defaultdict(list)
    declarations = set()
    jobs = set()
    for f in store.facts:
        if f.fact_type == "java_type" and f.usage == "production":
            owners[f.object].append(f.module)
            java_sources.add((f.module, f.object, refs[f.evidence_id].file))
        elif f.relation == "defines_job" and f.usage == "production":
            jobs.add((refs[f.evidence_id].file, f.object))
        elif f.fact_type == "project" and f.usage == "build":
            projects[f.object].append(f.module)
        elif f.fact_type == "dependency" and f.usage == "production":
            ref = refs[f.evidence_id]
            declarations.add((f.module, f.scope, ref.file, ref.symbol, f.object))
    imports = ImportTargets(store.facts)
    linked = {
        (src, scope, file, symbol, projects[gav][0])
        for src, scope, file, symbol, gav in declarations
        if len(projects[gav]) == 1
    }
    for f in store.facts:
        if not in_scope(f):
            continue
        ref = refs[f.evidence_id]
        if f.relation in {"declares_job_bean", "declares_step_bean"}:
            key = (f.module, f.relation, f.object)
            if key in methods or (f.module, f.subject, ref.file) not in java_sources:
                raise ValueError("ambiguous or missing Bean method owner")
            methods.add(key)
        if f.relation == "has_step" and (ref.file, f.subject) not in jobs:
            raise ValueError("job mismatch")
        if (
            f.fact_type == "static_import"
            and imports.resolve(f.module, owners[ref.symbol]) != f.object
        ):
            raise ValueError("import target mismatch")
        if (
            f.fact_type == "module_dependency"
            and (f.module, f.scope, ref.file, ref.symbol, f.object) not in linked
        ):
            raise ValueError("dependency target mismatch")


def production_roots(
    store: EvidenceStore, refs: dict[str, Evidence]
) -> dict[str, PurePosixPath]:
    """Check the Maven lineage of every effective sourceDirectory."""
    projects = {
        f.module: refs[f.evidence_id].file
        for f in store.facts
        if f.fact_type == "project" and f.usage == "build"
    }
    parents = {
        f.module: f.object
        for f in store.facts
        if f.fact_type == "parent"
        and f.usage == "build"
        and f.relation == "inherits"
        and refs[f.evidence_id].file == projects.get(f.module)
    }
    declarations = {
        f.module: (f.evidence_id, f.object)
        for f in store.facts
        if f.fact_type == "source_directory"
    }
    roots = {}
    for f in store.facts:
        if f.fact_type != "source_directory":
            continue
        ref = refs[f.evidence_id]
        path = source_path(f.object)
        if not (
            f.module == f.subject
            and f.module not in roots
            and f.usage == "build"
            and f.relation == "java_sources"
            and f.scope is None
            and ref.extractor == "maven"
            and ref.version == EXTRACTOR_VERSIONS["maven"]
            and ref.symbol == "sourceDirectory"
            and ref.line is None
            and ref.technology is None
            and str(path) == f.object
        ):
            raise ValueError("invalid source directory")
        origin = f.module
        for _ in range(MAX_PARENT_DEPTH + 1):
            if projects.get(origin) != str(
                PurePosixPath(origin) / "pom.xml"
            ) or declarations.get(origin) != (f.evidence_id, f.object):
                break
            if projects[origin] == ref.file:
                roots[f.module] = PurePosixPath(f.module) / path
                break
            if origin not in parents:
                break
            origin = parents[origin]
        if f.module not in roots:
            raise ValueError("invalid source origin")
    return roots


def declared_java_files(
    store: EvidenceStore, roots: dict[str, PurePosixPath]
) -> set[str]:
    """Check even non-public package peers that have no published facts."""
    declared = set()
    if not roots:
        return declared
    builds = set()
    for src in store.files:
        path = PurePosixPath(src.file)
        tool = TOOLS.get(path.name)
        if src.build_tool != tool:
            raise ValueError("invalid build tool")
        if tool:
            builds.add(path.parent)
    for src in store.files:
        if not src.file.endswith(".java"):
            continue
        path = PurePosixPath(src.file)
        owner = module_for(path, builds)
        if roots.get(owner) in path.parents:
            if src.module != owner or src.language != "Java":
                raise ValueError("invalid Java source owner")
            declared.add(src.file)
    return declared


def check_bom_imports(store: EvidenceStore, refs: dict[str, Evidence]) -> None:
    """A BOM is a local build input and may be declared by a local parent."""
    links = [
        f
        for f in store.facts
        if f.fact_type == "bom_import" or f.relation == "imports_bom"
    ]
    if not links:
        return
    packaging = {
        s.module for s in store.settings if s.kind == "packaging" and s.value == "pom"
    }
    projects = {
        f.module: refs[f.evidence_id].file
        for f in store.facts
        if f.fact_type == "project" and f.usage == "build"
    }
    parents = {f.module: f.object for f in store.facts if f.relation == "inherits"}
    for f in links:
        ref = refs[f.evidence_id]
        module = f.module
        seen = set()
        while module in projects and module not in seen:
            seen.add(module)
            if projects[module] == ref.file:
                break
            module = parents.get(module)
        else:
            raise ValueError("invalid local BOM source")
        if not (
            f.fact_type == "bom_import"
            and f.relation == "imports_bom"
            and f.usage == "build"
            and f.scope is None
            and f.module == f.subject
            and f.object in projects
            and f.object in packaging
            and ref.extractor == "maven"
            and ref.symbol == "import"
            and ref.line is None
            and ref.technology is None
        ):
            raise ValueError("invalid local BOM import")


def check_inputs(store: EvidenceStore) -> None:
    if not identifier(store.repository) or not all(relative(m) for m in store.modules):
        raise ValueError("invalid name")
    refs = {r.id: r for r in store.evidence}
    files = {s.file: s for s in store.files}
    roots = production_roots(store, refs)
    declared = declared_java_files(store, roots)
    packages = {
        refs[f.evidence_id].file: f.object.rpartition(".")[0]
        for f in store.facts
        if f.fact_type == "java_type"
    }
    active = {s.module for s in store.files if s.usage in {"production", "build"}}
    root = next(
        (
            f.object.split(":")[1]
            for f in store.facts
            if f.fact_type == "project" and f.module == "." and f.object.count(":") == 2
        ),
        "" if "pom.xml" in files else None,
    )
    for f in store.facts:
        ref = refs[f.evidence_id]
        if f.command is not None:
            if not check_ci(f, ref, active, root):
                raise ValueError("invalid CI")
            continue
        if not in_scope(f) or f.fact_type not in (*BADGES, *EDGES):
            continue
        src = files[ref.file]
        path = PurePosixPath(ref.file)
        usage = classify(path)
        if ref.extractor == "java" and ref.file in declared:
            usage = declared_usage(
                path, src.module, roots[src.module], packages.get(ref.file, "")
            )
        valid_path = relative(ref.file) or (
            ref.extractor == "java"
            and src.language == "Java"
            and relative(str(path.parent))
            and java_file(ref.file)
            and ref.file == str(path)
        )
        if not (
            valid_path
            and src.module == f.module
            and path.is_relative_to(f.module)
            and src.usage == usage
            and safe_fields(
                ref.file, ref.extractor, f.relation, ref.symbol, f.subject, f.object
            )
            and check_declaration(f, ref, src.usage, active)
        ):
            raise ValueError("invalid declaration")
    check_edges(store, refs)
    check_bom_imports(store, refs)


def validate_selection(store: EvidenceStore, audit: Audit) -> dict[str, Fact]:
    """Guard the renderer even if a caller bypassed the default ranking."""
    store.references()
    check_inputs(store)
    if audit.guidance is not None:
        if audit.guidance != collect(store, executed=bool(audit.guidance.executions)):
            raise ValueError("invalid supplemental evidence")
    elif audit.architecture_choice is not None:
        raise ValueError("architecture choice without evidence")
    if audit.template_version == "ja-2" and (
        set(store.modules) != {source.module for source in store.files}
        or any(
            not PurePosixPath(source.file).is_relative_to(source.module)
            for source in store.files
        )
    ):
        raise ValueError("invalid module inventory")
    if (store.repository, store.snapshot) != (audit.repository, audit.snapshot):
        raise ValueError("wrong snapshot")
    if (
        len(audit.sections.features) > FEATURE_LIMIT
        or len(audit.sections.overview) > OVERVIEW_LIMIT
    ):
        raise ValueError("selection exceeds budget")
    facts = {f.id: f for f in store.facts}
    refs = {e.id: e for e in store.evidence}
    kinds = {
        "features": FEATURES,
        "overview": FEATURES,
        "architecture": EDGES,
        "tree": TREE,
        "badges": BADGES,
    }
    for section, citations in audit.sections:
        for item in citations:
            fact = facts.get(item.fact_id)
            if not fact or item.evidence_id != fact.evidence_id:
                raise ValueError("invalid citation")
            if section in {"build", "test"} or fact.command:
                target = "build" if section == "badges" else section
                if target not in {"build", "test"} or command_exclusion(fact, target):
                    raise ValueError("unverified command")
            elif not in_scope(fact) or fact.fact_type not in kinds[section]:
                raise ValueError("ineligible fact")
            if section == "badges" and not refs[item.evidence_id].technology:
                raise ValueError("unknown technology")
    return facts
