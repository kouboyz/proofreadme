"""Java syntax only. No classpath, reflection, annotation processors or execution."""

import re
from collections import defaultdict
from dataclasses import dataclass

import tree_sitter_java
from tree_sitter import Language, Node, Parser

from .evidence import Collector, SourceFile, safe
from .scanner import Snapshot

JAVA = Language(tree_sitter_java.language())
TYPES = {
    "class_declaration": "class",
    "interface_declaration": "interface",
    "record_declaration": "record",
}
REST = "jakarta.ws.rs."
MVC = "org.springframework.web.bind.annotation."
BATCH = "org.springframework.batch.core."
VERBS = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}
MAPPINGS = {
    MVC + v.title() + "Mapping": v for v in ("GET", "POST", "PUT", "PATCH", "DELETE")
}
MAPPINGS[MVC + "RequestMapping"] = ""
BUILDERS = {
    BATCH + "job.builder.JobBuilder": "job",
    BATCH + "step.builder.StepBuilder": "step",
}


def text(node: Node | None) -> str:
    return node.text.decode() if node is not None else ""


def children(node: Node | None) -> list[Node]:
    return [c for c in node.named_children if not c.is_extra] if node else []


def qualified_name(node: Node) -> str:
    # Extract identifiers, never comments/whitespace inside a scoped name.
    pending = [node]
    names = []
    while pending:
        part = pending.pop()
        if part.type == "identifier":
            names.append(text(part))
        else:
            pending.extend(reversed(children(part)))
    return ".".join(names)


def modifiers(node: Node) -> list[Node]:
    for child in node.named_children:
        if child.type == "modifiers":
            return child.children
    return []


def line(node: Node) -> int:
    return node.start_point.row + 1


@dataclass
class Unit:
    source: SourceFile
    imports: dict[str, str]
    stars: set[str]
    out: Collector

    def qualify(self, name: str) -> str:
        if "." in name:
            return name
        if name in self.imports:
            return self.imports[name]
        if len(self.stars) == 1:
            return next(iter(self.stars)) + "." + name
        return ""

    def annotations(self, node: Node) -> tuple[dict[str, Node], bool]:
        annotations = {}
        unresolved = False
        for mod in modifiers(node):
            if mod.type not in {"annotation", "marker_annotation"}:
                continue
            name = qualified_name(mod.child_by_field_name("name"))
            resolved = self.qualify(name)
            if not resolved and (
                name in VERBS or name == "Path" or name.endswith("Mapping")
            ):
                unresolved = True
                self.out.issue(self.source.file, "unresolved_annotation", line(mod))
            if resolved:
                annotations[resolved] = mod
        return annotations, unresolved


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


def declarations(unit: Unit, root: Node, package: str, owners: dict) -> None:
    for node in children(root):
        if node.type not in TYPES or not any(
            m.type == "public" for m in modifiers(node)
        ):
            continue
        name = node.child_by_field_name("name")
        owner = package + text(name)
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
        for method in children(node.child_by_field_name("body")):
            if method.type != "method_declaration":
                continue
            mods = {m.type for m in modifiers(method)}
            if "private" in mods or "protected" in mods:
                continue
            attrs, ambiguous_method = unit.annotations(method)
            if (
                not ambiguous_base
                and not ambiguous_method
                and (
                    "public" in mods
                    or node.type == "interface_declaration"
                    or any(k in MAPPINGS for k in attrs)
                )
            ):
                endpoints(unit, owner, annotations, method, attrs)
            if "org.springframework.context.annotation.Bean" in attrs:
                spring_batch(unit, owner, method)


def extract_java(snapshot: Snapshot, out: Collector) -> None:
    parser = Parser(JAVA)
    owners = defaultdict(list)
    references = []
    for path, content in snapshot.contents.items():
        source = snapshot.files[path]
        if source.language != "Java":
            continue
        root = parser.parse(content.encode()).root_node
        if root.has_error:
            out.issue(path, "invalid_java")
            continue
        unit = Unit(source, {}, set(), out)
        package = ""
        for node in children(root):
            if node.type == "package_declaration":
                package = qualified_name(children(node)[-1]) + "."
            if node.type != "import_declaration":
                continue
            parts = children(node)
            name = qualified_name(parts[0])
            if any(n.type == "static" for n in node.children):
                continue
            if parts[-1].type == "asterisk":
                unit.stars.add(name)
                continue
            simple = name.rpartition(".")[2]
            unit.imports[simple] = "" if simple in unit.imports else name
            references.append((source, name, line(parts[0])))
        declarations(unit, root, package, owners)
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
