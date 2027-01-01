"""Java syntax only. No classpath, reflection, annotation processors or execution."""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from pathlib import PurePosixPath

from tree_sitter import Node, Parser

from .entrypoints import EntryIndex
from .evidence import Collector, Fact, SourceFile, Usage, safe
from .imports import ImportTargets
from .java_names import (
    BATCH_RESULTS,
    BEAN,
    BUILDERS,
    JAVA,
    JOB_REPOSITORY,
    MAPPINGS,
    MVC,
    REST,
    TYPE_DECLARATIONS,
    TYPES,
    VERBS,
    Unit,
    children,
    index_units,
    line,
    modifiers,
    qualified_name,
    supertypes,
    text,
    type_declarations,
    type_parameters,
)
from .jobs import job_heading
from .main_flow import ambiguous_lexing, extract_main
from .maven import LocalDependencies
from .members import public_members, title
from .methods import MethodSite, file_calls, role
from .safety import MAX_VALUE, safe_type
from .scanner import Snapshot
from .settings import junit_settings


def literal(node: Node | None) -> str | None:
    if node is None or node.type != "string_literal":
        return None
    value = text(node)[1:-1]
    if not re.fullmatch(r"[\w./{}~-]*", value) or (value and not safe(value)):
        return None
    return value


def arguments(annotation: Node) -> dict[str, Node]:
    result = {}
    for arg in children(annotation.child_by_field_name("arguments")):
        if arg.type == "element_value_pair":
            key = text(arg.child_by_field_name("key"))
            value = arg.child_by_field_name("value")
        else:
            key, value = "value", arg
        result[key] = value
    return result


def route(annotation: Node | None) -> str | None:
    if annotation is None:
        return ""
    args = arguments(annotation)
    if "path" in args and "value" in args:
        return None
    path = args.get("path") or args.get("value")
    return literal(path) if path else ""


def endpoints(
    unit: Unit,
    owner: str,
    annotations: dict[str, Node],
    method: Node,
    method_annotations: dict[str, Node],
    *,
    reliable_source: bool,
) -> Fact | None:
    http = [
        a[len(REST) :]
        for a in method_annotations
        if a.startswith(REST) and a[len(REST) :] in VERBS
    ]
    spring = [a for a in method_annotations if a in MAPPINGS]
    if not http and not spring:
        return
    name = method.child_by_field_name("name")

    def unresolved():
        unit.out.issue(unit.source.file, "unresolved_endpoint", line(name))

    if not reliable_source or len(http) + len(spring) != 1:
        unresolved()
        return
    if http:
        if REST + "Path" not in annotations:
            unresolved()
            return
        base = route(annotations[REST + "Path"])
        suffix = route(method_annotations.get(REST + "Path"))
        verb = http[0]
        tech = "Jakarta REST"
    else:
        tech = "Spring MVC"
        prefix = annotations.get(MVC + "RequestMapping")
        base = route(prefix)
        mapping = method_annotations[spring[0]]
        suffix = route(mapping)
        verb = MAPPINGS[spring[0]]
        if not verb:
            value = text(arguments(mapping).get("method"))
            qualifier, _, verb = value.rpartition(".")
            if unit.qualify(qualifier) != MVC + "RequestMethod":
                verb = ""
        if prefix and "method" in arguments(prefix):
            verb = ""
    if base is None or suffix is None or verb not in VERBS:
        unresolved()
        return
    if base and suffix:
        path = base.removesuffix("/") + "/" + suffix.removeprefix("/")
    else:
        path = base or suffix
    if not path.startswith("/"):
        path = "/" + path
    return unit.out.add(
        unit.source,
        "java",
        text(name),
        "endpoint",
        owner,
        "declares",
        f"{verb} {path}",
        line=line(name),
        technology=tech,
    )


def batch_type(node: Node) -> str:
    # Do not collapse arrays or generic containers to their element type.
    if node.child_by_field_name("dimensions"):
        return ""
    typ = node.child_by_field_name("type")
    if typ and typ.type in {"type_identifier", "scoped_type_identifier"}:
        return qualified_name(typ)
    return ""


def returned_builder(body: Node) -> Node | None:
    # Only direct return new ...Builder(...)...build() chains.
    returns = [n for n in children(body) if n.type == "return_statement"]
    if len(returns) != 1 or len(children(returns[0])) != 1:
        return None
    node = children(returns[0])[0]
    if (
        node.type != "method_invocation"
        or text(node.child_by_field_name("name")) != "build"
        or children(node.child_by_field_name("arguments"))
    ):
        return None
    node = node.child_by_field_name("object")
    intermediate_build = False
    while node and node.type == "method_invocation":
        call = text(node.child_by_field_name("name"))
        if call == "name":
            return None
        intermediate_build |= call == "build"
        node = node.child_by_field_name("object")
    if (
        node
        and node.type == "object_creation_expression"
        # Neither receiver.new Builder(...) nor an anonymous subclass.
        and not any(c.type in {".", "class_body"} for c in node.children)
    ):
        # Preserve explicitly named chains with intermediate builds. For a
        # method-only declaration require a single terminal build().
        if intermediate_build:
            args = children(node.child_by_field_name("arguments"))
            if not args or not literal(args[0]):
                return None
        return node
    return None


def repository_parameter(signature: Unit, method: Node, arg: Node) -> bool:
    """A bare name could also be a dynamic String. Require the formal type."""
    if arg.type != "identifier":
        return False
    matches = [
        p
        for p in children(method.child_by_field_name("parameters"))
        if text(p.child_by_field_name("name")) == text(arg)
    ]
    return (
        len(matches) == 1
        and matches[0].type == "formal_parameter"
        and signature.qualify(batch_type(matches[0])) == JOB_REPOSITORY
    )


type MethodKey = tuple[str, Usage, str, str]


@dataclass
class BatchMethods:
    """Defer method labels until all Bean declarations in scope are known."""

    counts: Counter[MethodKey] = field(default_factory=Counter)
    pending: list[tuple[MethodKey, SourceFile, str, int]] = field(default_factory=list)

    def emit(self, out: Collector) -> None:
        for key, src, owner, number in self.pending:
            if self.counts[key] > 1:
                out.issue(src.file, "ambiguous_batch_method", number)
                continue
            _, _, kind, name = key
            out.add(
                src,
                "java",
                name,
                kind,
                owner,
                f"declares_{kind}_bean",
                name,
                line=number,
                technology="Spring Batch",
            )


def spring_batch(
    unit: Unit, owner: str, method: Node, methods: BatchMethods, *, eligible: bool
) -> None:
    result = batch_type(method)
    simple = result.rpartition(".")[2]
    if simple not in {"Job", "Step"}:
        return
    # A Bean can compete for the method label regardless of its visibility,
    # builder shape or explicit name. Only eligible methods supply facts.
    src = unit.source
    kind = simple.lower()
    name = method.child_by_field_name("name")
    key = (src.module, src.usage, kind, text(name))
    signature = replace(unit, local=unit.local | type_parameters(method))
    candidate = signature.possible_spring_type(result)
    if candidate:
        methods.counts[key] += 1
    if not eligible:
        return

    body = method.child_by_field_name("body")
    creation = returned_builder(body) if body else None
    builder = batch_type(creation) if creation else ""
    if not candidate and not (
        builder.rpartition(".")[2] in BUILDERS and unit.spring_candidate(builder)
    ):
        return

    # A block-local class can hide the builder, but not the return type.
    if creation and signature.qualify(result) in BATCH_RESULTS[simple]:
        local = {
            name
            for name, node in type_declarations(body).items()
            if node.start_byte < creation.start_byte
        }
        block = replace(signature, local=signature.local | local)
        args = children(creation.child_by_field_name("arguments"))
        if block.qualify(builder) == BUILDERS[simple + "Builder"]:
            if len(args) in {1, 2} and (value := literal(args[0])):
                unit.out.add(
                    src,
                    "java",
                    value,
                    kind,
                    owner,
                    "defines_" + kind,
                    value,
                    line=line(args[0]),
                    technology="Spring Batch",
                )
                return
            if (
                len(args) == 1
                and repository_parameter(signature, method, args[0])
                and len(children(body)) == 1
            ):
                methods.pending.append((key, src, owner, line(name)))
                return
    unit.out.issue(unit.source.file, "unresolved_batch_builder", line(method))


def signature_sites(unit: Unit, node: Node) -> dict[str, int]:
    """Bare types on an interface, for ranking only. Keep no method text."""
    if unit.incomplete_scope or supertypes(node) or unit.static_stars:
        return {}
    sites = {}
    for method in children(node.child_by_field_name("body")):
        if method.type != "method_declaration" or any(
            mod.type in {"private", "static"} for mod in modifiers(method)
        ):
            continue
        blocked = (
            unit.local
            | type_parameters(method)
            | unit.imports.keys()
            | unit.static_imports.keys()
        )
        for decl in [method, *children(method.child_by_field_name("parameters"))]:
            typ = decl.child_by_field_name("type")
            if (
                decl.type not in {"method_declaration", "formal_parameter"}
                or decl.child_by_field_name("dimensions")
                or not typ
                or typ.type != "type_identifier"
            ):
                continue
            simple = text(typ)
            name = unit.package + simple
            if simple in blocked:
                continue
            scopes = [
                scope for scope, _ in unit.types.get(name, ()) if scope in unit.scopes
            ]
            if scopes == [(unit.source.module, "production")]:
                sites.setdefault(name, line(typ))
                if len(sites) > 32:
                    return {}
    return sites


def declarations(
    unit: Unit,
    root: Node,
    owners: dict,
    methods: BatchMethods,
    *,
    signatures: dict[str, dict[str, int]],
    reliable_lexing: bool,
    boolean_scope: bool,
) -> None:
    direct_declarations = not root.has_error and (
        reliable_lexing or not ambiguous_lexing(text(root))
    )
    for node in children(root):
        if node.type not in TYPE_DECLARATIONS or not any(
            m.type == "public" for m in modifiers(node)
        ):
            continue
        name = node.child_by_field_name("name")
        src = unit.source
        simple = text(name)
        if len(unit.package) + len(simple) > MAX_VALUE:
            unit.out.issue(src.file, "unsafe_value", line(name))
            continue
        owner = unit.package + simple
        if not safe_type(owner, src.file):
            if src.usage == "production":
                owners[owner].append(None)
            unit.out.issue(src.file, "unsafe_value", line(name))
            continue
        # A competing public enum or annotation can block an import without
        # being a supported README feature or a target on its own.
        if src.usage == "production":
            owners[owner].append(src.module if node.type in TYPES else None)
        if node.type not in TYPES:
            continue
        body = node.child_by_field_name("body")
        inherited = unit.inherited(owner) if not unit.incomplete_scope else None
        member = replace(
            unit,
            local=unit.local
            | type_declarations(body).keys()
            | type_parameters(node)
            | (inherited.names if inherited else set()),
        )
        fact = unit.out.add(
            src,
            "java",
            simple,
            "java_type",
            src.module,
            "declares_" + TYPES[node.type],
            owner,
            line=line(name),
            technology="Java",
            main_flow=extract_main(member, node, reliable_lexing=reliable_lexing),
        )
        if (
            fact
            and src.usage == "production"
            and reliable_lexing
            and not node.has_error
            and node.type == "class_declaration"
            and (calls := file_calls(body))
        ):
            unit.out.io_calls[fact.id] = calls
        # Direct source declarations do not depend on resolving names in peer files.
        heading = None
        if (
            fact
            and src.usage == "production"
            and direct_declarations
            and node.type in {"class_declaration", "interface_declaration"}
        ):
            if (
                node.type == "interface_declaration"
                and reliable_lexing
                and (sites := signature_sites(member, node))
            ):
                signatures[fact.id] = sites
            # Boxed Boolean requires checking the enclosing type and visible peers.
            scope = (
                member if boolean_scope and inherited and inherited.complete else None
            )
            if members := public_members(
                body, node.type == "interface_declaration", scope
            ):
                unit.out.public_members[fact.id] = members
            if node.type == "class_declaration" and (job := job_heading(node)):
                unit.out.java_jobs[fact.id] = job
            if heading := title(node):
                unit.out.java_titles[fact.id] = heading
        if unit.incomplete_scope:
            continue
        annotations, ambiguous_base, _ = unit.annotations(node)
        for method in children(body):
            if method.type != "method_declaration":
                continue
            mods = {m.type for m in modifiers(method)}
            eligible = not mods.intersection({"private", "protected"})
            attrs, ambiguous_method, possible_bean = member.annotations(
                method, report=eligible
            )
            if BEAN in attrs or possible_bean:
                spring_batch(
                    member, owner, method, methods, eligible=eligible and BEAN in attrs
                )
            if (
                eligible
                and not ambiguous_base
                and not ambiguous_method
                and (
                    "public" in mods
                    or node.type == "interface_declaration"
                    or any(k in MAPPINGS for k in attrs)
                )
            ):
                endpoint = endpoints(
                    member,
                    owner,
                    annotations,
                    method,
                    attrs,
                    reliable_source=direct_declarations,
                )
                if endpoint and heading and heading.label.endswith("API"):
                    unit.out.java_titles[endpoint.id] = heading


def extract_java(
    snapshot: Snapshot, out: Collector, dependencies: LocalDependencies
) -> None:
    parser = Parser(JAVA)
    owners = defaultdict(list)
    methods = BatchMethods()
    units, references = index_units(snapshot, out, parser, dependencies)
    # A package peer can shadow String, Files or a wildcard-imported Test even if
    # its name was misread or the parser rejected that file altogether.
    ambiguous = {
        (src.module, src.usage)
        for src in snapshot.files.values()
        if src.usage in {"production", "test"}
        and src.language == "Java"
        and ambiguous_lexing(snapshot.contents.get(src.file, ""))
    }
    signatures = {}
    entries = EntryIndex(snapshot, units)
    for unit in units:
        root = parser.parse(snapshot.contents[unit.source.file].encode()).root_node
        reliable_lexing = unit.scopes.isdisjoint(ambiguous)
        declarations(
            unit,
            root,
            owners,
            methods,
            signatures=signatures,
            reliable_lexing=reliable_lexing,
            boolean_scope=(
                reliable_lexing
                and unit.scopes.isdisjoint(entries.missing)
                and not {"Boolean", "java"} & snapshot.uncertain_java_names
                and not {
                    "java.lang.Boolean",
                    unit.package + "Boolean",
                    unit.package + "java",
                }
                & snapshot.withheld_public_types
            ),
        )
        if reliable_lexing:
            entries.collect(unit, root)
            out.settings.extend(junit_settings(snapshot, unit, root))
    entries.emit(out, parser)
    for entry in out.sorted_entries():
        tree = parser.parse(snapshot.contents[entry.file].encode()).root_node
        seen = set()
        for node in children(tree):
            if (
                node.type != "class_declaration"
                or node.has_error
                or text(node.child_by_field_name("name")) != entry.owner.split(".")[-1]
            ):
                continue
            body = node.child_by_field_name("body")
            if calls := file_calls(body, entry):
                out.io_calls[entry.fact_id] = calls
            for method in children(body):
                if (
                    method.type != "method_declaration"
                    or not method.child_by_field_name("body")
                ):
                    continue
                token = method.child_by_field_name("name")
                name = text(token)
                if name not in seen and role(name):
                    out.method_sites.append(
                        MethodSite(entry_id=entry.id, name=name, line=line(token))
                    )
                    seen.add(name)
                    if len(seen) == 3:
                        break
    methods.emit(out)
    indexed = {unit.source.file: unit for unit in units}
    imports = ImportTargets(out.facts.values())
    incomplete_maven = any(
        issue.file.endswith("pom.xml") or issue.file.startswith("maven:")
        for issue in out.issues
    )
    unreadable = snapshot.uncertain_java_names | {
        PurePosixPath(src.file).stem
        for src in snapshot.files.values()
        if src.language == "Java"
        and src.usage == "production"
        and src.file not in indexed
    }
    records = {
        (f.module, f.object): f.id
        for f in out.facts.values()
        if f.relation == "declares_record"
        and f.usage == "production"
        and f.object not in snapshot.withheld_public_types
        and f.object.rpartition(".")[2] not in unreadable
    }
    for owner, sites in signatures.items():
        module = out.facts[owner].module
        found = {
            records[module, name]: site
            for name, site in sites.items()
            if (module, name) in records
        }
        if found:
            out.signature_records[owner] = found
    public_files = {
        out.evidence[f.evidence_id].file
        for f in out.facts.values()
        if f.fact_type == "java_type"
    }
    for src, name, number in references:
        targets = owners.get(name, [])
        if not any(targets):
            continue
        # Count declarations before considering which of them may be shown.
        # Neither a module key nor the public facts retain private collisions.
        unit = indexed[src.file]
        candidates = [
            module for (module, usage), _ in unit.types[name] if usage == "production"
        ]
        target = imports.resolve(src.module, candidates)
        if target and len(candidates) > 1:
            # Inherited dependencies can introduce further visible declarations.
            visible = [scope for scope, _ in unit.types[name] if scope in unit.scopes]
            if (
                src.usage != "production"
                or incomplete_maven
                or visible != [(target, "production")]
            ):
                target = None
        if (
            target is None
            or None in targets
            or target not in targets
            or name in snapshot.withheld_public_types
            or name.rpartition(".")[2] in unreadable
        ):
            out.issue(src.file, "ambiguous_import", number)
        elif target != src.module:
            # Saved evidence must also establish the package of an importer
            # whose path alone would put it outside production.
            if src.file in snapshot.package_dependent and src.file not in public_files:
                out.issue(src.file, "unresolved_import_source", number)
                continue
            out.add(
                src,
                "java",
                name,
                "static_import",
                src.module,
                "imports",
                target,
                line=number,
            )
