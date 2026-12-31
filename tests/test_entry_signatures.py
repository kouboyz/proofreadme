"""Independent entry, source position and call expectations for Java main."""

from pathlib import Path

import pytest

from proofreadme.analysis import analyze
from proofreadme.generation import generate
from proofreadme.publication_report import publication
from proofreadme.single import run
from proofreadme.verification import Context, run_verification
from proofreadme.verification.checks import sections

FILE = "src/main/java/demo/Main.java"
MAIN = """package demo;
public class Main {
    public static void main(String... args) { print("sample"); }
    public static void print(String value) {}
}
"""
FORMS = ["String[]", "java.lang.String[]", "String...", "java.lang.String..."]


def project(tmp_path, java, *, test=False):
    repo = tmp_path / "demo"
    source = repo / (FILE.replace("/main/", "/test/") if test else FILE)
    source.parent.mkdir(parents=True)
    source.write_text(java)
    (repo / "pom.xml").write_text(
        "<project><modelVersion>4.0.0</modelVersion><groupId>demo</groupId>"
        "<artifactId>app</artifactId><version>1.0</version><packaging>jar</packaging>"
        "<properties><maven.compiler.target>17</maven.compiler.target></properties>"
        "</project>"
    )
    return repo


def checked(repo, tmp_path):
    target = {
        "repository": "demo",
        "commit": "1" * 40,
        "environment": "synthetic",
        "profile": "default",
        "modules": ["."],
        "snapshot": analyze(repo).snapshot,
    }
    ctx = Context.model_validate(
        {"source": target, "target": target, "execution": None}
    )
    record = tmp_path / "context.json"
    record.write_text(ctx.model_dump_json())
    folder = tmp_path / "out"
    run(repo, folder, context=record)
    result = run_verification(repo, ctx, from_dir=folder)
    assert publication(result)["decision"] == "PARTIAL"
    (entry,) = result.audit.guidance.entries
    text = (folder / "README.md").read_text()
    assert "`demo.Main.main`" in sections(text)["architecture"]
    assert f"](./{FILE}#L3)" in sections(text)["architecture"]
    return entry, folder, ctx


@pytest.mark.parametrize("form", FORMS)
def test_main_argument_forms_share_the_same_source_positions(tmp_path, syntax, form):
    repo = project(tmp_path, MAIN.replace("String...", form))
    entry, folder, ctx = checked(repo, tmp_path)
    assert (entry.file, entry.owner, entry.line) == (FILE, "demo.Main", 3)
    (call,) = entry.calls
    assert (call.owner, call.method, call.file, call.line, call.call_line) == (
        "demo.Main",
        "print",
        FILE,
        4,
        3,
    )
    readme = folder / "README.md"
    assert "`demo.Main.print`" in sections(readme.read_text())["architecture"]
    readme.write_text(readme.read_text().replace("Main.java#L3", "Main.java#L4"))
    assert (
        publication(run_verification(repo, ctx, from_dir=folder))["decision"]
        == "REJECT"
    )


@pytest.mark.parametrize("form", ["String[]", "final java.lang.String..."])
@pytest.mark.parametrize(
    ("clause", "extra"),
    [
        ("extends Base", "class Base {}"),
        ("implements Runnable", ""),
        ("implements Worker", "interface Worker {}"),
    ],
)
def test_declared_entry_survives_hierarchy(tmp_path, syntax, form, clause, extra):
    source = MAIN.replace("String...", form).replace("Main {", f"Main {clause} {{")
    source = source.replace("\n}", "\n    public void run() {}\n}")
    repo = project(tmp_path, source + extra)
    entry, _, _ = checked(repo, tmp_path)
    assert entry.owner == "demo.Main" and entry.line == 3


@pytest.mark.parametrize(
    "source",
    [
        MAIN + "class String {}",
        MAIN.replace("package demo;", "package demo; import my.String;"),
        MAIN.replace("Main {", "Main { static class String {}"),
        MAIN.replace("Main {", "Main<String> {"),
        MAIN.replace("Main {", "Main extends Base {")
        + "class Base { static class String {} }",
        MAIN.replace("Main {", "Main implements Work {")
        + "interface Work { class String {} }",
        MAIN.replace("String...", "String[]..."),
        MAIN.replace("String...", "Object..."),
        MAIN.replace("String...", "int n, String..."),
        MAIN.replace("String... args", "String... args[]"),
        MAIN.replace("static void main", "void main"),
        MAIN.replace("public static void main", "private static void main"),
        (
            "package demo; public class Main extends Base {} "
            "class Base { public static void main(String... args) {} }"
        ),
    ],
)
def test_non_entries_and_shadowed_strings(tmp_path, source):
    assert not analyze(project(tmp_path, source)).entries


def test_test_only_varargs_is_not_a_production_entry(tmp_path):
    assert not analyze(project(tmp_path, MAIN, test=True)).entries


@pytest.mark.parametrize(
    "source",
    [
        MAIN.replace("void print(String value) {}", "void print(int n) {}"),
        MAIN.replace("\n}", "\nstatic void print(Object other) {}\n}"),
        MAIN.replace("Main {", "Main extends Base {").replace(
            "String value", "Object value"
        )
        + "class Base { static void print(String value) {} }",
    ],
)
def test_unresolved_or_inherited_call_keeps_only_the_entry(tmp_path, source):
    audit, files = generate(analyze(project(tmp_path, source)))
    (entry,) = audit.guidance.entries
    assert not entry.calls and not entry.transfers
    arch = sections(files["README.md"])["architecture"]
    assert "`demo.Main.main`" in arch and f"](./{FILE}#L3)" in arch
    assert "print" not in arch and "呼び出し" not in arch


def test_varargs_declarator_is_the_argument_and_shadows_receiver(tmp_path):
    source = MAIN.replace(
        'String... args) { print("sample");',
        "final String... /* note */ Reader) { Reader.go(); print(Reader[0]);",
    )
    source += "class Reader { static void go() {} }"
    (entry,) = analyze(project(tmp_path, source)).entries
    assert [call.method for call in entry.calls] == ["print"]


@pytest.mark.parametrize("form", FORMS)
def test_direct_file_flow_and_main_use_the_same_argument_contract(tmp_path, form):
    source = Path("fixtures/phase7/java-main/source/src/main/java/demo/Export.java")
    java = (
        source.read_text()
        .replace("Export", "Main")
        .replace("String[] args", f"{form} args")
    )
    store = analyze(project(tmp_path, java))
    (entry,) = store.entries
    (flow,) = [ev.main_flow for ev in store.evidence if ev.main_flow]
    assert flow.entry_line == entry.line == 7
    assert [(c.method, c.call_line) for c in entry.calls] == [("normalize", 10)]
    assert (flow.input.call_line, flow.transform.call_line, flow.output.call_line) == (
        9,
        10,
        11,
    )


@pytest.mark.parametrize("form", ["java.lang.String...", "java.lang.String[]"])
def test_qualified_string_is_valid_despite_a_local_string_peer(tmp_path, form):
    java = MAIN.replace("String...", form).replace(
        "String value", "java.lang.String value"
    )
    repo = project(tmp_path, java + "class String {}")
    (entry,) = analyze(repo).entries
    assert [call.method for call in entry.calls] == ["print"]


def test_varargs_parameter_can_shadow_a_file_api_receiver(tmp_path):
    source = Path("fixtures/phase7/java-main/source/src/main/java/demo/Export.java")
    java = (
        source.read_text()
        .replace("Export", "Main")
        .replace("String[] args", "String... Files")
    )
    store = analyze(project(tmp_path, java))
    (entry,) = store.entries
    assert not entry.calls
    assert not any(ev.main_flow for ev in store.evidence)


@pytest.mark.parametrize(
    "source",
    [
        MAIN.replace("Main {", "Main extends external.Base {"),
        MAIN.replace("Main {", "Main extends Base {")
        + "class Base extends external.Root {}",
        MAIN.replace("Main {", "Main implements Runnable {").replace(
            "package demo;", "package demo; import external.Runnable;"
        ),
        MAIN.replace("Main {", "Main extends Base implements Runnable {")
        + "class Base extends external.Root {}",
        MAIN.replace("String...", "java.lang.String...").replace(
            "Main {", "Main extends Base {"
        )
        + "class Base { static class java {} }",
        MAIN.replace("String...", "java.lang.String...").replace(
            "Main {", "Main extends external.Base { static class java {}"
        ),
    ],
)
def test_unresolved_super_or_shadowed_qualifier_is_not_type_proof(tmp_path, source):
    assert not analyze(project(tmp_path, source)).entries


@pytest.mark.parametrize(
    "form,clause,extra",
    [
        ("java.lang.String...", "extends external.Base", ""),
        ("java.lang.String[]", "extends external.Base", ""),
        ("String...", "implements java.lang.Runnable", ""),
        ("String[]", "extends Base implements Runnable", "class Base {}"),
        (
            "String...",
            "extends Base",
            "class Base implements Runnable { public void run() {} }",
        ),
    ],
)
def test_inherited_type_controls(tmp_path, form, clause, extra):
    java = MAIN.replace("Main {", f"Main {clause} {{").replace("String...", form)
    java = java.replace("\n}", "\n    public void run() {}\n}")
    (entry,) = analyze(project(tmp_path, java + extra)).entries
    assert entry.owner == "demo.Main" and entry.line == 3 and not entry.calls


def test_annotation_member_string_is_inherited_across_packages(tmp_path):
    repo = project(
        tmp_path,
        MAIN.replace("class Main", "abstract class Main implements other.Work"),
    )
    work = repo / "src/main/java/other/Work.java"
    work.parent.mkdir()
    work.write_text("package other; public @interface Work { class String {} }")
    assert not analyze(repo).entries


@pytest.mark.parametrize("form", FORMS)
def test_entry_signature_filters_unrelated_main_overloads(tmp_path, form):
    source = MAIN.replace("String...", form).replace(
        "public static void main",
        "public static void main(int n) { unused(); }\n    public static void main",
    )
    source = source.replace("\n}", "\n    static void unused() {}\n}")
    repo = project(tmp_path, source)
    store = analyze(repo)
    (entry,) = store.entries
    assert entry.line == 4
    assert [(c.method, c.call_line) for c in entry.calls] == [("print", 4)]
    assert f"](./{FILE}#L4)" in generate(store)[1]["README.md"]


def test_multiple_string_array_mains_are_not_disambiguated(tmp_path):
    source = MAIN.replace(
        "\n}", "\n    public static void main(java.lang.String[] argv) {}\n}"
    )
    assert not analyze(project(tmp_path, source)).entries
