"""Hand-written HTTP expectations, independent of the scanner's lookup tables."""

import shutil
from pathlib import Path

import pytest

from proofreadme.analysis import analyze

SPRING = "org.springframework.web.bind.annotation"
REST = "jakarta.ws.rs"


def endpoints(store):
    return {f.object for f in store.facts if f.fact_type == "endpoint"}


@pytest.mark.parametrize(
    "name, verb",
    [
        ("GetMapping", "GET"),
        ("PostMapping", "POST"),
        ("PutMapping", "PUT"),
        ("PatchMapping", "PATCH"),
        ("DeleteMapping", "DELETE"),
        ("RequestMapping", "GET"),
    ],
)
def test_spring_package_type_precedes_star_but_not_single_import(tmp_path, name, verb):
    # Same package, different compilation unit. The filename and sort order
    # cannot establish the annotation's owner.
    arguments = '"/action"'
    members = "String value();"
    if name == "RequestMapping":
        arguments = 'value="/action", method=RequestMethod.GET'
        members += f" {SPRING}.RequestMethod method();"
    (tmp_path / "Z.java").write_text(f"package demo; @interface {name} {{ {members} }}")
    java = f"""package demo;
import {SPRING}.*;
public class Web {{
    @{name}({arguments}) public void action() {{}}
}}"""
    path = tmp_path / "Web.java"
    path.write_text(java)
    store = analyze(tmp_path)
    assert not endpoints(store)
    assert [(i.file, i.line, i.reason) for i in store.unresolved] == [
        ("Web.java", 4, "unresolved_annotation")
    ]

    for valid in (
        java.replace("public class", f"import {SPRING}.{name}; public class"),
        java.replace(f"@{name}", f"@{SPRING}.{name}"),
    ):
        path.write_text(valid)
        store = analyze(tmp_path)
        assert not store.unresolved
        assert endpoints(store) == {f"{verb} /action"}


@pytest.mark.parametrize(
    "name", ["Path", "GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"]
)
def test_jakarta_shadowing_including_method_path(tmp_path, name):
    (tmp_path / "Local.java").write_text(
        f'package demo; @interface {name} {{ String value() default ""; }}'
    )
    verb = "GET" if name == "Path" else name
    path = tmp_path / "Web.java"
    java = f"""package demo;
import {REST}.*;
@jakarta.ws.rs.Path("/v1") public class Web {{
    @{verb} @Path("item") public void read() {{}}
}}"""
    path.write_text(java)
    store = analyze(tmp_path)
    assert not endpoints(store)
    assert [i.reason for i in store.unresolved] == ["unresolved_annotation"]
    path.write_text(java.replace(".*;", f".*; import {REST}.{name};"))
    store = analyze(tmp_path)
    assert not store.unresolved
    assert endpoints(store) == {f"{verb} /v1/item"}


@pytest.mark.parametrize(
    "declaration, body, reason",
    [
        (
            "@interface RequestMapping { String value(); }",
            '@RequestMapping("/v1") public class Web { @GetMapping("/x") void x() {} }',
            "unresolved_annotation",
        ),
        (
            "enum RequestMethod { GET }",
            "public class Web { @RequestMapping(method=RequestMethod.GET) void x() {} }",
            "unresolved_endpoint",
        ),
        (
            "",
            """public class Web {
               @GetMapping("/x") void x() {}
               @interface GetMapping { String value(); }
            }""",
            "unresolved_annotation",
        ),
        (
            "import static local.Annotations.GetMapping;",
            'public class Web { @GetMapping("/x") void x() {} }',
            "unresolved_annotation",
        ),
        (
            "import static local.Annotations.*;",
            'public class Web { @GetMapping("/x") void x() {} }',
            "unresolved_annotation",
        ),
    ],
)
def test_ambiguous_http_components_do_not_yield_partial_routes(
    tmp_path, declaration, body, reason
):
    (tmp_path / "Web.java").write_text(f"import {SPRING}.*; {declaration} {body}")
    store = analyze(tmp_path)
    assert not endpoints(store)
    assert [i.reason for i in store.unresolved] == [reason]


@pytest.mark.parametrize(
    "path, package",
    [
        ("src/test/java/demo/GetMapping.java", "demo"),
        ("src/main/java/other/GetMapping.java", "other"),
        ("other/src/main/java/demo/GetMapping.java", "demo"),
    ],
)
def test_only_relevant_declarations_can_shadow_production(tmp_path, path, package):
    other = tmp_path / path
    other.parent.mkdir(parents=True)
    other.write_text(f"package {package}; public @interface GetMapping {{}}")
    (tmp_path / "Web.java").write_text(
        f"""package demo; import {SPRING}.*;
        public class Web {{ @GetMapping("/x") void x() {{}} }}
        class Unrelated {{ @interface GetMapping {{}} }}
        """
    )
    store = analyze(tmp_path)
    assert not store.unresolved
    assert endpoints(store) == {"GET /x"}


@pytest.mark.parametrize(
    "use",
    [f"import {SPRING}.*;", f"import {SPRING}.GetMapping;", ""],
)
def test_source_type_with_framework_name_is_not_external(tmp_path, use):
    (tmp_path / "GetMapping.java").write_text(
        f"package {SPRING}; public @interface GetMapping {{ String value(); }}"
    )
    annotation = "GetMapping" if use else f"{SPRING}.GetMapping"
    (tmp_path / "Web.java").write_text(
        f'{use} public class Web {{ @{annotation}("/x") void x() {{}} }}'
    )
    store = analyze(tmp_path)
    assert not endpoints(store)
    assert [i.reason for i in store.unresolved] == ["unresolved_annotation"]


def test_duplicate_identical_import_and_member_scope(tmp_path):
    (tmp_path / "Web.java").write_text(
        f"""import {SPRING}.GetMapping;
        import {SPRING}.GetMapping;
        public class Web {{
            @GetMapping("/x") void x() {{}}
        }}
        """
    )
    store = analyze(tmp_path)
    assert not store.unresolved
    assert endpoints(store) == {"GET /x"}


@pytest.mark.parametrize(
    "route, conflict",
    [
        ("direct", True),
        ("direct-optional", True),
        ("transitive", True),
        ("transitive-optional", False),
        ("excluded", False),
        ("unrelated-exclusion", True),
        ("also-direct", True),
    ],
)
def test_reactor_dependency_package_type_shadows_wildcard(tmp_path, route, conflict):
    source = shutil.copytree(
        Path("fixtures/analysis/reactor/source"), tmp_path / "input"
    )
    path = source / "api/src/main/java/demo/web/Accounts.java"
    path.write_text(path.read_text().replace("annotation.GetMapping;", "annotation.*;"))
    folder = source / "common/src/main/java/demo/core"
    api = source / "api/pom.xml"
    if route == "direct-optional":
        api.write_text(
            api.read_text().replace(
                "</dependency>", "<optional>true</optional></dependency>", 1
            )
        )
    if not route.startswith("direct"):
        folder = source / "annotations"
        folder.mkdir()
        ga = "<groupId>demo</groupId><artifactId>annotations</artifactId><version>1</version>"
        (folder / "pom.xml").write_text(
            f"<project><modelVersion>4.0.0</modelVersion>{ga}</project>"
        )
        pom = source / "common/pom.xml"
        optional = "<optional>true</optional>" if route == "transitive-optional" else ""
        pom.write_text(
            pom.read_text().replace(
                "</project>",
                f"<dependencies><dependency>{ga}{optional}</dependency></dependencies></project>",
            )
        )
        if route in {"excluded", "unrelated-exclusion", "also-direct"}:
            group = "other" if route == "unrelated-exclusion" else "demo"
            exclusion = (
                f"<exclusions><exclusion><groupId>{group}</groupId>"
                "<artifactId>annotations</artifactId></exclusion></exclusions>"
            )
            extra = f"<dependency>{ga}</dependency>" if route == "also-direct" else ""
            api.write_text(
                api.read_text().replace(
                    "</dependency>", exclusion + "</dependency>" + extra, 1
                )
            )
    (folder / "GetMapping.java").write_text(
        "package demo.web; public @interface GetMapping { String path(); }"
    )
    store = analyze(source)
    if not conflict:
        assert endpoints(store) == {"GET /accounts/{id}"}
        assert not store.unresolved
        assert {
            f.module
            for f in store.facts
            if f.relation == "depends_on" and f.object == "annotations"
        } == {"common"}
        return
    assert not endpoints(store)
    assert [i.reason for i in store.unresolved] == ["unresolved_annotation"]


@pytest.mark.parametrize(
    "base", ["extends Base<String>", "implements Contract", "extends demo.Base<String>"]
)
def test_inherited_member_type_shadows_even_single_import(tmp_path, base):
    (tmp_path / "Base.java").write_text(
        """package demo;
        interface Contract { @interface GetMapping { String value(); } }
        class Base<T> implements Contract {}
        """
    )
    (tmp_path / "Web.java").write_text(
        f"""package demo;
        import {SPRING}.GetMapping;
        public class Web {base} {{
            @GetMapping("/local") void local() {{}}
            @{SPRING}.GetMapping("/real") void real() {{}}
        }}
        """
    )
    store = analyze(tmp_path)
    assert endpoints(store) == {"GET /real"}
    assert [i.reason for i in store.unresolved] == ["unresolved_annotation"]


def test_explicitly_unrelated_annotation_is_not_a_framework_conflict(tmp_path):
    (tmp_path / "Path.java").write_text("package other; public @interface Path {}")
    (tmp_path / "Web.java").write_text(
        f"""import other.Path;
        import {SPRING}.*;
        public class Web {{
            @Path @GetMapping("/real") public void real() {{}}
        }}
        """
    )
    store = analyze(tmp_path)
    assert not store.unresolved
    assert endpoints(store) == {"GET /real"}


@pytest.mark.parametrize(
    "parent, imports",
    [
        ("Local.Base", ""),
        ("other.Local.Base", ""),
        ("Local.Base", "import other.Local;"),
        ("Base", "import other.Local.Base;"),
        ("Base", "import static other.Local.Base;"),
    ],
)
def test_annotation_inherited_from_nested_base(tmp_path, parent, imports):
    package = "other" if imports or parent.startswith("other.") else "demo"
    (tmp_path / "Local.java").write_text(
        f"""package {package};
        public class Local {{
            public static class Base {{
                public @interface GetMapping {{ String value(); }}
            }}
        }}"""
    )
    (tmp_path / "Web.java").write_text(
        f"""package demo; import {SPRING}.*; {imports}
        public class Web extends {parent} {{
            @GetMapping("/fake") void fake() {{}}
        }}
        """
    )
    store = analyze(tmp_path)
    assert not endpoints(store)
    assert [i.reason for i in store.unresolved] == ["unresolved_annotation"]


@pytest.mark.parametrize(
    "imports, annotation",
    [
        (f"import {SPRING}.GetMapping;", "@Local.AuditMapping"),
        (f"import {SPRING}.*;", "@Local.GetMapping"),
        (f"import {SPRING}.*; import static demo.Constants.*;", ""),
    ],
)
def test_unrelated_nested_annotation_or_static_constants(tmp_path, imports, annotation):
    (tmp_path / "Local.java").write_text(
        """package demo;
        class Local { @interface AuditMapping {} @interface GetMapping {} }
        class Constants { static final int VALUE = 1; }
        """
    )
    (tmp_path / "Web.java").write_text(
        f"""package demo; {imports}
        public class Web {{
            {annotation} @GetMapping("/real") void real() {{}}
        }}
        """
    )
    store = analyze(tmp_path)
    assert not store.unresolved
    assert endpoints(store) == {"GET /real"}


@pytest.mark.parametrize(
    "scope, override, conflict",
    [
        ("compile", "", True),
        ("test", "", False),
        ("runtime", "", False),
        ("test", "compile", True),
        ("compile", "test", False),
        ("compile", "direct-test", False),
        ("test", ("test", "compile"), True),
        ("test", ("compile", "test"), True),
    ],
)
def test_maven_parent_dependency_visibility(tmp_path, scope, override, conflict):
    for module in ("api", "lib"):
        (tmp_path / module).mkdir()
    parent = "<groupId>demo</groupId><artifactId>root</artifactId><version>1</version>"
    lib = "<groupId>demo</groupId><artifactId>lib</artifactId><version>1</version>"
    header = "<project><modelVersion>4.0.0</modelVersion>"
    (tmp_path / "pom.xml").write_text(
        f"{header}{parent}<packaging>pom</packaging>"
        f"<properties><dep.scope>{scope}</dep.scope></properties>"
        f"<dependencies><dependency>{lib}<scope>${{dep.scope}}</scope></dependency></dependencies></project>"
    )
    (tmp_path / "lib/pom.xml").write_text(f"{header}{lib}</project>")
    child = ""
    if isinstance(override, tuple):
        declarations = "".join(
            f"<dependency>{lib}<scope>{item}</scope></dependency>" for item in override
        )
        child = f"<dependencies>{declarations}</dependencies>"
    elif override == "direct-test":
        child = f"<dependencies><dependency>{lib}<scope>test</scope></dependency></dependencies>"
    elif override:
        child = f"<properties><dep.scope>{override}</dep.scope></properties>"
    (tmp_path / "api/pom.xml").write_text(
        f"{header}<parent>{parent}</parent><artifactId>api</artifactId>{child}</project>"
    )
    (tmp_path / "lib/GetMapping.java").write_text(
        "package demo; public @interface GetMapping { String value(); }"
    )
    (tmp_path / "api/Web.java").write_text(
        f'package demo; import {SPRING}.*; public class Web {{ @GetMapping("/x") void x() {{}} }}'
    )
    store = analyze(tmp_path)
    if conflict:
        assert not endpoints(store)
        expected = ["unresolved_annotation"]
        if isinstance(override, tuple):
            expected.append("unresolved_dependency")
        assert [i.reason for i in store.unresolved] == expected
    else:
        assert endpoints(store) == {"GET /x"}
        assert not store.unresolved


def test_unrelated_static_import_preserves_batch_declarations(tmp_path):
    source = shutil.copytree(
        Path("fixtures/analysis/reactor/source"), tmp_path / "input"
    )
    path = source / "batch/src/main/java/demo/jobs/Reconcile.java"
    path.write_text(
        path.read_text()
        .replace("core.Job;", "core.*;")
        .replace(
            "import org.springframework.batch.core.Step;",
            "import static org.springframework.batch.repeat.RepeatStatus.*;",
        )
        .replace("return RepeatStatus.FINISHED;", "return FINISHED;")
    )
    store = analyze(source)
    assert not store.unresolved
    assert {f.object for f in store.facts if f.fact_type in {"job", "step"}} == {
        "reconcileAccounts",
        "checkAccount",
    }


def test_source_defined_bean_is_not_spring_batch(tmp_path):
    source = shutil.copytree(
        Path("fixtures/analysis/reactor/source"), tmp_path / "input"
    )
    (source / "batch/src/main/java/Bean.java").write_text(
        "package org.springframework.context.annotation; public @interface Bean {}"
    )
    store = analyze(source)
    assert not any(f.fact_type in {"job", "step"} for f in store.facts)
    assert [i.reason for i in store.unresolved] == ["unresolved_annotation"] * 2


@pytest.mark.parametrize(
    "base",
    [
        "static class Base extends Super {} static class Super",
        "static class Base implements Super {} interface Super",
    ],
)
def test_nested_base_uses_its_enclosing_members_before_imports(tmp_path, base):
    (tmp_path / "Local.java").write_text(
        f"""package demo;
        class Local {{
            {base} {{ public @interface GetMapping {{ String value(); }} }}
        }}"""
    )
    (tmp_path / "Web.java").write_text(
        f"""package demo; import {SPRING}.GetMapping;
        public class Web extends Local.Base {{
            @GetMapping("/local") void local() {{}}
            @{SPRING}.GetMapping("/real") void real() {{}}
        }}
        """
    )
    store = analyze(tmp_path)
    assert endpoints(store) == {"GET /real"}
    assert [i.reason for i in store.unresolved] == ["unresolved_annotation"]


@pytest.mark.parametrize(
    "declaration",
    [
        "enum Local { ; static class Base",
        "class Local extends Outer {} class Outer { static class Base",
        (
            "class Local extends Outer { static class Base extends Super {} } "
            "class Outer { static class Super"
        ),
    ],
)
def test_nested_base_in_enum_or_inherited_through_outer_type(tmp_path, declaration):
    (tmp_path / "Local.java").write_text(
        "package demo; "
        + declaration
        + " { public @interface GetMapping { String value(); } } }"
    )
    (tmp_path / "Web.java").write_text(
        f"""package demo; import {SPRING}.*;
        public class Web extends Local.Base {{
            @GetMapping("/local") void local() {{}}
        }}
        """
    )
    store = analyze(tmp_path)
    assert not endpoints(store)
    assert [i.reason for i in store.unresolved] == ["unresolved_annotation"]


@pytest.mark.parametrize("imported", ["GET", "*"])
def test_static_enum_constant_is_not_an_annotation(tmp_path, imported):
    (tmp_path / "Method.java").write_text("package demo; enum Method { GET }")
    (tmp_path / "Web.java").write_text(
        f"""package demo;
        import static demo.Method.GET;
        import {REST}.{imported};
        import {REST}.Path;
        @Path("/api") public class Web {{ @GET public void list() {{}} }}
        """
    )
    store = analyze(tmp_path)
    assert not store.unresolved
    assert endpoints(store) == {"GET /api"}
