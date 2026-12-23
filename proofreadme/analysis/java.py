"""Java syntax only. No classpath, reflection, annotation processors or execution."""

import re
from collections import defaultdict
from dataclasses import replace

import tree_sitter_java
from tree_sitter import Language, Node, Parser

from .evidence import Collector, safe
from .java_names import (
    BEAN,
    MAPPINGS,
    MVC,
    REST,
    TYPES,
    VERBS,
    Unit,
    children,
    index_units,
    line,
    modifiers,
    text,
    type_declarations,
)
from .maven import LocalDependencies
from .scanner import Snapshot

JAVA = Language(tree_sitter_java.language())
BATCH = "org.springframework.batch.core."
BUILDERS = {
    BATCH + "job.builder.JobBuilder": "job",
    BATCH + "step.builder.StepBuilder": "step",
}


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
) -> None:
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

    if len(http) + len(spring) != 1:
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
    unit.out.add(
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


def spring_batch(unit: Unit, owner: str, method: Node) -> None:
    # Only direct return new ...Builder("name", ...)...build() chains.
    body = method.child_by_field_name("body")
    returns = [n for n in children(body) if n.type == "return_statement"]
    expected = unit.qualify(text(method.child_by_field_name("type")))
    if expected not in {BATCH + "Job", BATCH + "Step"}:
        return
    if len(returns) == 1 and len(children(returns[0])) == 1:
        node = children(returns[0])[0]
        if (
            node.type == "method_invocation"
            and text(node.child_by_field_name("name")) == "build"
        ):
            while node and node.type == "method_invocation":
                node = node.child_by_field_name("object")
            if node and node.type == "object_creation_expression":
                builder = unit.qualify(text(node.child_by_field_name("type")))
                kind = BUILDERS.get(builder)
                args = children(node.child_by_field_name("arguments"))
                value = literal(args[0]) if args else None
                if kind and expected == BATCH + kind.title() and value:
                    unit.out.add(
                        unit.source,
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
    unit.out.issue(unit.source.file, "unresolved_batch_builder", line(method))


def declarations(unit: Unit, root: Node, owners: dict) -> None:
    for node in children(root):
        if node.type not in TYPES or not any(
            m.type == "public" for m in modifiers(node)
        ):
            continue
        name = node.child_by_field_name("name")
        owner = unit.package + text(name)
        src = unit.source
        if not safe(owner):
            unit.out.issue(src.file, "unsafe_value", line(name))
            continue
        if src.usage == "production":
            owners[owner].append(src.module)
        unit.out.add(
            src,
            "java",
            text(name),
            "java_type",
            src.module,
            "declares_" + TYPES[node.type],
            owner,
            line=line(name),
            technology="Java",
        )
        annotations, ambiguous_base = unit.annotations(node)
        body = node.child_by_field_name("body")
        member = replace(
            unit,
            local=unit.local | type_declarations(body).keys() | unit.inherited(owner),
        )
        for method in children(body):
            if method.type != "method_declaration":
                continue
            mods = {m.type for m in modifiers(method)}
            if "private" in mods or "protected" in mods:
                continue
            attrs, ambiguous_method = member.annotations(method)
            if (
                not ambiguous_base
                and not ambiguous_method
                and (
                    "public" in mods
                    or node.type == "interface_declaration"
                    or any(k in MAPPINGS for k in attrs)
                )
            ):
                endpoints(member, owner, annotations, method, attrs)
            if BEAN in attrs:
                spring_batch(member, owner, method)


def extract_java(
    snapshot: Snapshot, out: Collector, dependencies: LocalDependencies
) -> None:
    parser = Parser(JAVA)
    owners = defaultdict(list)
    units, references = index_units(snapshot, out, parser, dependencies)
    for unit in units:
        root = parser.parse(snapshot.contents[unit.source.file].encode()).root_node
        declarations(unit, root, owners)
    for src, name, number in references:
        targets = owners.get(name, [])
        if len(targets) > 1:
            out.issue(src.file, "ambiguous_import", number)
        elif targets and targets[0] != src.module:
            out.add(
                src,
                "java",
                name,
                "static_import",
                src.module,
                "imports",
                targets[0],
                line=number,
            )
