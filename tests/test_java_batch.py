"""Spring Batch declarations in synthetic Java sources, without a classpath."""

import shutil
from pathlib import Path

import pytest

from proofreadme.analysis import analyze

CORE = "org.springframework.batch.core"
BEAN = "org.springframework.context.annotation.Bean"
PACKAGES = {
    "Job": CORE,
    "Step": CORE,
    "JobBuilder": CORE + ".job.builder",
    "StepBuilder": CORE + ".step.builder",
}
REACTOR = Path("fixtures/analysis/reactor/source")


def batch_facts(store):
    return {
        (f.fact_type, f.object) for f in store.facts if f.fact_type in {"job", "step"}
    }


def config(kind="Job", *, imports="", base="", member="", local=""):
    return f"""package demo;
import {BEAN};
import {CORE}.{kind};
import {CORE}.{kind.lower()}.builder.{kind}Builder;
{imports}
public class Config {base} {{
    @Bean public {kind} create() {{
        {local}
        return new {kind}Builder("operation", repository).build();
    }}
    {member}
}}"""


def check_conflict(source):
    store = analyze(source)
    assert not batch_facts(store)
    assert [(i.file, i.line, i.reason) for i in store.unresolved] == [
        ("Config.java", 7, "unresolved_batch_builder")
    ]


@pytest.mark.parametrize("name", PACKAGES)
@pytest.mark.parametrize(
    "scope", ["member", "inherited", "import", "static", "framework"]
)
def test_each_type_must_resolve_independently(tmp_path, name, scope):
    kind = name.removesuffix("Builder")
    declaration = f"public static class {name} {{}}"
    match scope:
        case "member":
            java = config(kind, member=declaration)
        case "inherited":
            (tmp_path / "Base.java").write_text(
                f"package demo; interface Types {{ {declaration} }} class Base implements Types {{}}"
            )
            java = config(kind, base="extends Base")
        case "import":
            java = config(kind, imports=f"import other.{name};")
        case "static":
            (tmp_path / "Other.java").write_text(
                f"package demo; class Other {{ {declaration} }}"
            )
            java = config(kind, imports=f"import static demo.Other.{name};")
        case "framework":
            (tmp_path / f"{name}.java").write_text(
                f"package {PACKAGES[name]}; public class {name} {{}}"
            )
            java = config(kind)
    (tmp_path / "Config.java").write_text(java)
    check_conflict(tmp_path)


@pytest.mark.parametrize("name", PACKAGES)
def test_package_peer_wins_over_star_but_not_single_import(tmp_path, name):
    (tmp_path / "Peer.java").write_text(f"package demo; class {name} {{}}")
    path = tmp_path / "Config.java"
    kind = name.removesuffix("Builder")
    java = config(kind)
    path.write_text(java.replace(f"{PACKAGES[name]}.{name};", f"{PACKAGES[name]}.*;"))
    check_conflict(tmp_path)
    path.write_text(java)
    store = analyze(tmp_path)
    assert not store.unresolved
    assert batch_facts(store) == {(kind.lower(), "operation")}


@pytest.mark.parametrize("name", PACKAGES)
def test_fully_qualified_source_impostor(tmp_path, name):
    package = PACKAGES[name]
    (tmp_path / f"{name}.java").write_text(
        f"package {package}; public class {name} {{}}"
    )
    java = config(name.removesuffix("Builder")).replace(f"import {package}.{name};", "")
    java = java.replace(f" {name}", f" {package}.{name}", 1)
    (tmp_path / "Config.java").write_text(java)
    check_conflict(tmp_path)


@pytest.mark.parametrize(
    "java",
    [
        config(local="class JobBuilder {}"),
        config().replace("new JobBuilder", "other.new JobBuilder"),
        config().replace("public Job", "public <Job> Job"),
        config().replace("class Config ", "class Config<Job> "),
        config().replace(f"import {CORE}.Job;", ""),
        config().replace(f"import {CORE}.Job;", f"import {CORE}.*; import other.*;"),
        config().replace(
            f"import {CORE}.Job;", f"import {CORE}.*; import static demo.Other.*;"
        ),
    ],
)
def test_uncertain_return_or_builder_is_a_gap(tmp_path, java):
    (tmp_path / "Other.java").write_text(
        "package demo; class Other { static class Job {} }"
    )
    (tmp_path / "Config.java").write_text(java)
    check_conflict(tmp_path)


def test_non_batch_beans_do_not_create_gaps(tmp_path):
    (tmp_path / "Config.java").write_text(f"""package demo;
        import {BEAN};
        import {CORE}.*;
        import other.Job;
        import other.JobBuilder;
        public class Config {{
            @Bean String title() {{ return "job"; }}
            @Bean Job custom() {{ return new JobBuilder("other").build(); }}
            @Bean other.Step step() {{ return new other.StepBuilder("local").build(); }}
            @Bean List<Job> jobs() {{ return List.of(); }}
            @Bean Step[] steps() {{ return null; }}
            @Bean Step moreSteps()[] {{ return null; }}
        }}""")
    (tmp_path / "Local.java").write_text(f"""package demo;
        import {BEAN};
        public class Local {{
            static class Job {{}}
            @Bean Job local() {{ return new Job(); }}
        }}""")
    store = analyze(tmp_path)
    assert not store.unresolved and not batch_facts(store)


@pytest.mark.parametrize(
    "module,usage,conflict",
    [("common", "main", True), ("common", "test", False), ("api", "main", False)],
)
def test_only_visible_module_types_shadow_batch(tmp_path, module, usage, conflict):
    source = shutil.copytree(REACTOR, tmp_path / "input")
    path = source / "batch/src/main/java/demo/jobs/Reconcile.java"
    path.write_text(path.read_text().replace("core.Job;", "core.*;"))
    peer = source / module / f"src/{usage}/java/demo/jobs/Job.java"
    peer.parent.mkdir(parents=True)
    peer.write_text("package demo.jobs; public class Job {}")
    store = analyze(source)
    assert [i.reason for i in store.unresolved] == (
        ["unresolved_batch_builder"] if conflict else []
    )
    expected = {("step", "checkAccount")}
    if not conflict:
        expected.add(("job", "reconcileAccounts"))
    assert batch_facts(store) == expected


def test_batch_wildcards_check_other_imported_packages(tmp_path):
    (tmp_path / "Config.java").write_text(f"""package demo;
import org.springframework.context.annotation.*;
import {CORE}.*;
import {CORE}.job.builder.*;
import {CORE}.step.builder.*;
public class Config {{
    @Bean public Job create() {{ return new JobBuilder("operation", repository).build(); }}
}}""")
    store = analyze(tmp_path)
    assert not store.unresolved
    assert batch_facts(store) == {("job", "operation")}

    (tmp_path / "Job.java").write_text(
        f"package {CORE}.step.builder; public class Job {{}}"
    )
    check_conflict(tmp_path)


def test_static_status_import_cannot_hide_a_source_type(tmp_path):
    (tmp_path / "RepeatStatus.java").write_text(
        "package org.springframework.batch.repeat;"
        "public class RepeatStatus { public static class Job {} }"
    )
    java = config(
        imports="import static org.springframework.batch.repeat.RepeatStatus.*;"
    )
    (tmp_path / "Config.java").write_text(java.replace("core.Job;", "core.*;"))
    check_conflict(tmp_path)


@pytest.mark.parametrize("imported", ["org", "*"])
def test_static_values_do_not_shadow_a_type_or_package(tmp_path, imported):
    (tmp_path / "Util.java").write_text(
        "package demo; class Util extends Parent { static String org() {return null;} }"
        "class Parent { static final int VALUE = 1; }"
    )
    java = config(imports=f"import static demo.Util.{imported};").replace(
        "core.Job;", "core.*;"
    )
    if imported == "org":
        java = java.replace("public Job ", f"public {CORE}.Job ")
    java = java.replace(
        "@Bean public",
        '@org.springframework.web.bind.annotation.GetMapping("/valid") void api() {} @Bean public',
    )
    (tmp_path / "Config.java").write_text(java)
    store = analyze(tmp_path)
    assert not store.unresolved
    assert batch_facts(store) == {("job", "operation")}
    assert [f.object for f in store.facts if f.fact_type == "endpoint"] == [
        "GET /valid"
    ]


@pytest.mark.parametrize("base", ["Unknown", "Alias.Missing"])
def test_incomplete_static_owner_does_not_prove_a_wildcard_safe(tmp_path, base):
    (tmp_path / "Alias.java").write_text(
        f"package demo; import static demo.Alias.*; class Alias extends {base} {{}}"
    )
    java = config(imports="import static demo.Alias.*;")
    (tmp_path / "Config.java").write_text(java.replace("core.Job;", "core.*;"))
    check_conflict(tmp_path)
