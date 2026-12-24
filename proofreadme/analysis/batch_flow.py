"""Conservative Spring Batch wiring for direct Java Bean declarations."""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, replace

from tree_sitter import Node, Parser

from .evidence import Collector, EvidenceStore, safe
from .java import literal
from .java_names import (
    BATCH_RESULTS,
    BEAN,
    BUILDERS,
    JAVA,
    Unit,
    children,
    index_units,
    line,
    modifiers,
    qualified_name,
    text,
    type_declarations,
    type_parameters,
)
from .maven import extract_maven
from .scanner import Snapshot

ITEM = "org.springframework.batch.infrastructure.item."
READER = ITEM + "file.FlatFileItemReader"
WRITER = ITEM + "database.JdbcBatchItemWriter"
RESOURCE = "org.springframework.core.io.ClassPathResource"
STEP_CALLS = {"chunk", "transactionManager", "reader", "processor", "writer", "build"}
IDENT = r"[a-zA-Z_][a-zA-Z_0-9]*"
INSERT = re.compile(
    rf"INSERT\s+INTO\s+({IDENT})\s*\(\s*({IDENT}(?:\s*,\s*{IDENT})*)\s*\)"
    rf"\s*VALUES\s*\(\s*(:{IDENT}(?:\s*,\s*:{IDENT})*)\s*\)\s*;?",
    re.IGNORECASE | re.ASCII,
)


def name(node: Node) -> str:
    return text(node.child_by_field_name("name"))


def args(node: Node) -> list[Node]:
    return children(node.child_by_field_name("arguments"))


def resolved(unit: Unit, node: Node) -> str:
    typ = node.child_by_field_name("type")
    if (
        not typ
        or typ.type not in {"generic_type", "type_identifier", "scoped_type_identifier"}
        or node.child_by_field_name("dimensions")
    ):
        return ""
    return resolve_type(unit, typ)


def resolve_type(unit: Unit, typ: Node) -> str:
    raw = qualified_name(typ)
    first = raw.partition(".")[0]
    if unit.shadowed(first) or (
        "." in raw and (first in unit.imports or unit.declared(unit.package + first))
    ):
        return ""
    if raw not in unit.imports and unit.declared(unit.package + raw):
        return unit.package + raw
    target = unit.qualify(raw)
    if target.startswith("org.springframework.") and (
        unit.declared(target) or unit.static_conflict(first, unit.static_stars)
    ):
        return ""
    return target


def string_component(unit: Unit, param: Node) -> bool:
    typ = param.child_by_field_name("type")
    if (
        not typ
        or typ.type not in {"type_identifier", "scoped_type_identifier"}
        or param.child_by_field_name("dimensions")
        or unit.declared("java.lang.String")
    ):
        return False
    raw = qualified_name(typ)
    if raw == "java.lang.String":
        return (
            resolve_type(unit, typ) == raw
            and not unit.static_conflict("java", unit.static_stars)
            and not any(unit.declared(pkg + ".java") for pkg in unit.stars)
        )
    if raw != "String" or unit.shadowed(raw):
        return False
    if raw in unit.imports:
        return unit.imports[raw] == "java.lang.String"
    # An unknown on-demand import may also provide a String class.
    return (
        not unit.declared(unit.package + raw)
        and not unit.static_conflict(raw, unit.static_stars)
        and unit.stars <= {"java.lang"}
    )


def walk(node: Node):
    pending = [node]
    while pending:
        current = pending.pop()
        yield current
        pending.extend(children(current))


def creation(node: Node) -> bool:
    return node.type == "object_creation_expression" and not any(
        n.type in {".", "class_body"} for n in node.children
    )


@dataclass
class Bean:
    unit: Unit
    method: Node
    result: str
    ref: str | None
    calls: dict[str, Node]
    constructor: Node | None

    @property
    def label(self):
        return name(self.method)

    @property
    def builder(self):
        return resolved(self.unit, self.constructor) if self.constructor else ""

    def call_line(self, role):
        return line(self.calls[role].child_by_field_name("name"))


def chain(method: Node):
    """Only the returned receiver chain counts, never a call in its arguments."""
    body = children(method.child_by_field_name("body"))
    if len(body) != 1 or body[0].type != "return_statement" or not children(body[0]):
        return {}, None
    node = children(body[0])[0]
    calls = {}
    while node and node.type == "method_invocation":
        if name(node) in calls or (not calls and (name(node) != "build" or args(node))):
            return {}, None
        calls[name(node)] = node
        node = node.child_by_field_name("object")
    return (calls, node) if node and creation(node) else ({}, None)


def source_types(snapshot, store):
    if not any(
        "Bean" in src
        and snapshot.files[path].language == "Java"
        and snapshot.files[path].usage == "production"
        for path, src in snapshot.contents.items()
    ):
        return
    index = Collector(store.repository, snapshot.id, [])
    _, deps = extract_maven(snapshot, index)
    parser = Parser(JAVA)
    units, _ = index_units(snapshot, index, parser, deps)
    # A malformed production source can conceal a competing Bean.
    invalid = {
        snapshot.files[i.file].module
        for i in index.issues
        if i.reason == "invalid_java" and snapshot.files[i.file].usage == "production"
    }
    for unit in units:
        if (
            unit.source.usage != "production"
            or unit.incomplete_scope
            or unit.source.module in invalid
        ):
            continue
        source = snapshot.contents[unit.source.file]
        if not any(word in source for word in ("Bean", "ItemProcessor", "record")):
            continue
        root = parser.parse(source.encode()).root_node
        for node in children(root):
            if node.type not in {
                "class_declaration",
                "record_declaration",
                "interface_declaration",
                "enum_declaration",
            }:
                continue
            owner = unit.package + name(node)
            body = node.child_by_field_name("body")
            local = (
                unit.local
                | type_declarations(body).keys()
                | type_parameters(node)
                | unit.inherited(owner).names
            )
            yield owner, replace(unit, local=local), node


def csv(bean):
    calls = bean.calls
    if (
        not {"resource", "delimited", "names"}
        <= calls.keys()
        <= {"name", "resource", "delimited", "names", "targetType", "build"}
    ):
        return
    resources = args(calls["resource"])
    if (
        len(resources) != 1
        or not creation(resources[0])
        or resolved(bean.unit, resources[0]) != RESOURCE
    ):
        return
    paths = args(resources[0])
    path = literal(paths[0]) if len(paths) == 1 else None
    fields = [literal(arg) for arg in args(calls["names"])]
    if (
        path
        and re.fullmatch(r"[A-Za-z0-9_-]+\.csv", path)
        and fields
        and len(set(fields)) == len(fields)
        and all(f and re.fullmatch(IDENT, f) for f in fields)
        and not args(calls["delimited"])
    ):
        return [path, *fields]


def insert(bean):
    if "sql" not in bean.calls or not bean.calls.keys() <= {
        "name",
        "sql",
        "dataSource",
        "beanMapped",
        "build",
    }:
        return
    sql = args(bean.calls["sql"])
    if len(sql) != 1 or sql[0].type != "string_literal":
        return
    match = INSERT.fullmatch(text(sql[0])[1:-1].strip())
    if match:
        table, cols, params = match.groups()
        fields = [s.strip() for s in cols.split(",")]
        if len(fields) == len(set(fields)) == len(params.split(",")) and all(
            safe(s) for s in (table, *fields)
        ):
            return [table, *fields]


def transformed(unit, method, records):
    """Follow local aliases to the record actually returned by process()."""
    params = children(method.child_by_field_name("parameters"))
    typ = resolved(unit, method)
    fields = records.get(typ)
    if (
        not fields
        or len(params) != 1
        or resolved(unit, params[0]) != typ
        or type_parameters(method)
    ):
        return
    body = children(method.child_by_field_name("body"))
    if not body or body[-1].type != "return_statement" or not children(body[-1]):
        return
    if any(
        n.type in {"assignment_expression", "update_expression"}
        for n in walk(method.child_by_field_name("body"))
    ):
        return
    aliases = {}
    for stmt in body[:-1]:
        if stmt.type == "expression_statement" and children(stmt):
            call = children(stmt)[0]
            if (
                call.type == "method_invocation"
                and name(call) == "info"
                and text(call.child_by_field_name("object")) == "log"
                and all(
                    arg.type in {"string_literal", "identifier"} for arg in args(call)
                )
            ):
                continue
        decl = stmt.child_by_field_name("declarator")
        if (
            stmt.type != "local_variable_declaration"
            or not decl
            or len(stmt.children_by_field_name("declarator")) != 1
            or name(decl) in aliases
        ):
            return
        aliases[name(decl)] = decl.child_by_field_name("value")

    def follow(node):
        if node.type != "identifier":
            return node
        value = aliases.get(text(node))
        return value if value and value.end_byte < node.start_byte else None

    result = follow(children(body[-1])[0])
    if (
        not result
        or not creation(result)
        or resolved(unit, result) != typ
        or len(args(result)) != len(fields)
    ):
        return
    upper = []
    for arg, field in zip(args(result), fields, strict=True):
        expr = follow(arg)
        if not expr or expr.type != "method_invocation" or args(expr):
            continue
        value = expr.child_by_field_name("object")
        if (
            name(expr) == "toUpperCase"
            and value
            and value.type == "method_invocation"
            and not args(value)
            and name(value) == field
            and text(value.child_by_field_name("object")) == name(params[0])
        ):
            upper.append((field, line(expr)))
    if upper:
        return upper[0][1], [field for field, _ in upper]


class Beans:
    def __init__(self):
        self.by_type = defaultdict(list)
        self.uncertain = set()

    def block(self, method):
        typ = method.child_by_field_name("type")
        if typ:
            self.uncertain.add(qualified_name(typ).rpartition(".")[2])

    def unique(self, typ):
        choices = self.by_type.get(typ, [])
        if typ and typ.rpartition(".")[2] not in self.uncertain and len(choices) == 1:
            return choices[0]


def binding(bean, role, beans):
    call = bean.calls.get(role)
    if not call or len(args(call)) != 1 or args(call)[0].type != "identifier":
        return
    params = [
        p
        for p in children(bean.method.child_by_field_name("parameters"))
        if name(p) == text(args(call)[0])
    ]
    if len(params) != 1 or any(
        m.type.endswith("annotation") for m in modifiers(params[0])
    ):
        return
    return beans.unique(resolved(bean.unit, params[0]))


def collect(snapshot: Snapshot, store: EvidenceStore, emit, issue) -> None:
    refs = {e.id: e for e in store.evidence}
    anchors = {
        (
            refs[f.evidence_id].file,
            f.subject,
            refs[f.evidence_id].line,
            f.object,
            f.fact_type,
        ): f.id
        for f in store.facts
        if f.fact_type in {"job", "step"}
        and f.usage == "production"
        and refs[f.evidence_id].extractor == "java"
    }
    modules = defaultdict(list)
    for owner, unit, node in source_types(snapshot, store):
        modules[unit.source.module].append((owner, unit, node))
    for module, types in modules.items():
        records = {}
        processors = {}
        beans = Beans()
        counts = Counter()
        owners = Counter(owner for owner, _, _ in types)
        for owner, unit, node in types:
            file = unit.source.file
            # A nested configuration or unresolved return type can compete
            # for an injection point even when we cannot model its builder.
            body = node.child_by_field_name("body")
            for nested in walk(body):
                if nested.type != "method_declaration" or (
                    nested.parent == body and node.type == "class_declaration"
                ):
                    continue
                if any(
                    m.type.endswith("annotation")
                    and qualified_name(m.child_by_field_name("name")).split(".")[-1]
                    == "Bean"
                    for m in modifiers(nested)
                ):
                    beans.block(nested)
                    counts[name(nested)] += 1
            if node.type == "record_declaration":
                params = children(node.child_by_field_name("parameters"))
                if (
                    owners[owner] == 1
                    and not children(node.child_by_field_name("body"))
                    and all(
                        string_component(unit, p)
                        and safe(name(p))
                        and re.fullmatch(IDENT, name(p))
                        for p in params
                    )
                ):
                    records[owner] = [name(p) for p in params]
                continue
            if node.type != "class_declaration":
                continue
            methods = [
                m
                for m in children(node.child_by_field_name("body"))
                if m.type == "method_declaration"
            ]
            interfaces = children(node.child_by_field_name("interfaces"))
            process = [m for m in methods if name(m) == "process"]
            if (
                len(process) == 1
                and owners[owner] == 1
                and interfaces
                and any(
                    resolve_type(unit, t) == ITEM + "ItemProcessor"
                    for t in children(interfaces[0])
                )
            ):
                processors[owner] = (unit, process[0])
            for method in methods:
                attrs, _, maybe = unit.annotations(method, report=False)
                if BEAN not in attrs and not maybe:
                    continue
                label = name(method)
                counts[label] += 1
                scope = replace(unit, local=unit.local | type_parameters(method))
                result = resolved(scope, method)
                if not result:
                    beans.block(method)
                    continue
                calls, new = chain(method)
                anchor = method.child_by_field_name("name")
                symbol = label
                if new and args(new) and literal(args(new)[0]):
                    anchor = args(new)[0]
                    symbol = literal(anchor)
                ref = anchors.get(
                    (
                        file,
                        owner,
                        line(anchor),
                        symbol,
                        result.rpartition(".")[2].lower(),
                    )
                )
                if (
                    BEAN not in attrs
                    or args(attrs[BEAN])
                    or owners[owner] != 1
                    or not re.fullmatch(IDENT, label)
                    or not safe(label)
                    or any(
                        m.type in {"private", "protected"} for m in modifiers(method)
                    )
                ):
                    new = None
                beans.by_type[result].append(
                    Bean(scope, method, result, ref, calls, new)
                )
        for group in beans.by_type.values():
            for bean in group:
                inspect(bean, module, records, processors, beans, counts, emit, issue)


def inspect(bean, module, records, processors, beans, counts, emit, issue):
    file = bean.unit.source.file
    result = bean.result
    calls = bean.calls
    builder = bean.builder if counts[bean.label] == 1 else ""

    def unresolved(role):
        issue(file, line(bean.method), "unresolved_batch_" + role)

    if result in {READER, WRITER}:
        kind, key, extract = (
            ("input", "resource", csv)
            if result == READER
            else ("insert", "sql", insert)
        )
        pkg, _, cls = result.rpartition(".")
        if (
            builder == pkg + ".builder." + cls + "Builder"
            and not args(bean.constructor)
            and (values := extract(bean))
        ):
            emit(
                kind,
                module,
                file,
                bean.call_line(key),
                bean.label,
                values,
            )
        else:
            unresolved(kind)
    elif result in processors:
        unit, method = processors[result]
        if (
            builder == result
            and not calls
            and not args(bean.constructor)
            and (upper := transformed(unit, method, records))
        ):
            emit("uppercase", module, unit.source.file, upper[0], bean.label, upper[1])
        else:
            unresolved("uppercase")
    elif result in BATCH_RESULTS["Job"]:
        step = binding(bean, "start", beans)
        if (
            bean.ref
            and builder == BUILDERS["JobBuilder"]
            and calls.keys() <= {"listener", "start", "build"}
            and step
            and step.result in BATCH_RESULTS["Step"]
            and step.ref
            and step.builder == BUILDERS["StepBuilder"]
            and counts[step.label] == 1
        ):
            emit(
                "start",
                module,
                file,
                bean.call_line("start"),
                bean.label,
                [step.label],
                step.ref,
                bean.ref,
            )
        else:
            unresolved("start")
    elif result in BATCH_RESULTS["Step"]:
        if "tasklet" in calls and "chunk" not in calls:
            return
        if (
            not bean.ref
            or builder != BUILDERS["StepBuilder"]
            or "chunk" not in calls
            or not calls.keys() <= STEP_CALLS
        ):
            unresolved("chunk")
            return
        chunk = args(calls["chunk"])
        if (
            len(chunk) == 1
            and chunk[0].type == "decimal_integer_literal"
            and re.fullmatch("[1-9][0-9]{0,8}", text(chunk[0]))
        ):
            emit(
                "chunk",
                module,
                file,
                line(chunk[0]),
                bean.label,
                [text(chunk[0])],
                bean.ref,
            )
        else:
            unresolved("chunk")
        for role, allowed, expected in (
            ("reader", {READER}, ITEM + "file.builder.FlatFileItemReaderBuilder"),
            ("processor", processors, None),
            ("writer", {WRITER}, ITEM + "database.builder.JdbcBatchItemWriterBuilder"),
        ):
            target = binding(bean, role, beans)
            if (
                target
                and target.result in allowed
                and target.builder == (expected or target.result)
                and counts[target.label] == 1
            ):
                emit(
                    role,
                    module,
                    file,
                    bean.call_line(role),
                    target.label,
                    [bean.label],
                    bean.ref,
                )
            else:
                unresolved(role)
