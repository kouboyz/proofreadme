"""Source locations and negative controls for direct calls from production main."""

import pytest

from proofreadme.analysis import analyze
from proofreadme.analysis.entrypoints import validate_entries
from proofreadme.analysis.evidence import digest
from proofreadme.analysis.scanner import scan
from proofreadme.verification.binding import trace

SRC = "src/main/java/demo/"
MAIN = """package demo;
public class ImportMain {
  public static void main(String[] args) {
    String value = CsvReader.read();
    Converter.convert(value);
  }
  static void unused() { Output.write("unused"); }
}
"""
READER = """package demo;
public class CsvReader {
  public static String read() { return "data"; }
}
"""
CONVERTER = """package demo;
public class Converter {
  public static String convert(String data) { return data.trim(); }
}
"""


def source(folder, name, data):
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data)


def project(folder, main=MAIN, reader=READER, converter=CONVERTER):
    source(folder, SRC + "ImportMain.java", main)
    source(folder, SRC + "CsvReader.java", reader)
    source(folder, SRC + "Converter.java", converter)
    store = analyze(folder)
    entries = store.entries
    validate_entries(entries, store.files, store.facts, store.evidence)
    return entries


def test_source_sites_exclude_unused_and_test_only_helpers(tmp_path):
    source(tmp_path, SRC + "CsvReader2.java", READER.replace("CsvReader", "CsvReader2"))
    source(tmp_path, "src/test/java/demo/ImportMain.java", MAIN)
    source(tmp_path, "src/test/java/demo/CsvReader.java", READER)
    source(
        tmp_path,
        SRC + "Output.java",
        "package demo; class Output { static void write(String value) {} }",
    )
    (entry,) = project(tmp_path)
    assert (entry.module, entry.file, entry.line, entry.owner) == (
        ".",
        SRC + "ImportMain.java",
        3,
        "demo.ImportMain",
    )
    assert [call.model_dump() for call in entry.calls] == [
        {
            "owner": "demo.CsvReader",
            "method": "read",
            "file": SRC + "CsvReader.java",
            "line": 3,
            "call_line": 4,
        },
        {
            "owner": "demo.Converter",
            "method": "convert",
            "file": SRC + "Converter.java",
            "line": 3,
            "call_line": 5,
        },
    ]
    assert [edge.model_dump() for edge in entry.transfers] == [
        {"source": 0, "target": 1, "argument": 0, "line": 5}
    ]


@pytest.mark.parametrize(
    "statements",
    [
        "Converter.convert(CsvReader.read());",
        "var value = CsvReader.read(); String copy = value; Converter.convert(copy);",
    ],
)
def test_nested_and_aliased_values(tmp_path, statements):
    main = MAIN.replace(
        "String value = CsvReader.read();\n    Converter.convert(value);", statements
    )
    (entry,) = project(tmp_path, main, converter=CONVERTER.replace("public ", ""))
    assert [call.method for call in entry.calls] == ["read", "convert"]
    assert [(edge.source, edge.target, edge.line) for edge in entry.transfers] == [
        (0, 1, 4)
    ]


def test_calls_do_not_imply_value_transfer(tmp_path):
    (entry,) = project(tmp_path, MAIN.replace("convert(value)", 'convert("different")'))
    assert [c.method for c in entry.calls] == ["read", "convert"]
    assert not entry.transfers


@pytest.mark.parametrize(
    "change",
    [
        "void main(String value)",
        "int main(String[] args)",
        "void Main(String[] args)",
        "void main(Object[] args)",
        "void main(String[][] args)",
    ],
)
def test_similar_names_and_other_signatures_are_not_entries(tmp_path, change):
    assert not project(tmp_path, MAIN.replace("void main(String[] args)", change))


@pytest.mark.parametrize(
    "declaration",
    [
        "class String {}",
        "class Other { } class String {}",
    ],
)
def test_package_peer_shadows_string(tmp_path, declaration):
    source(tmp_path, SRC + "String.java", "package demo; " + declaration)
    assert not project(tmp_path)


@pytest.mark.parametrize(
    "replacement",
    [
        "static CsvReader CsvReader;",
        "static class CsvReader {static String read(){return null;}}",
    ],
)
def test_shadowing_member_cannot_supply_a_receiver(tmp_path, replacement):
    (entry,) = project(
        tmp_path,
        MAIN.replace(
            "public static void main", replacement + " public static void main"
        ),
    )
    assert "read" not in {c.method for c in entry.calls}
    assert not entry.transfers


@pytest.mark.parametrize(
    "reader",
    [
        READER.replace("public static", "private static"),
        READER.replace("static ", ""),
        READER.replace("read()", "read(String path)"),
        READER.replace(
            "read()", "read(String p){return null;} public static String read()"
        ),
        READER.replace("CsvReader", "Other"),
        READER.replace("package demo;", "package other;"),
        READER.replace(
            "public class CsvReader", "public class CsvReader extends Other"
        ),
    ],
)
def test_method_name_alone_does_not_resolve_a_call(tmp_path, reader):
    (entry,) = project(tmp_path, reader=reader)
    assert "read" not in {c.method for c in entry.calls}
    assert not entry.transfers


def test_entry_only_for_unverified_targets_or_imports(tmp_path):
    source(tmp_path, "src/test/java/demo/CsvReader.java", READER)
    source(tmp_path, "other/src/main/java/demo/Converter.java", CONVERTER)
    main = MAIN.replace("package demo;", "package demo; import other.Input;")
    (entry,) = project(tmp_path, main, "package demo;", "package demo;")
    assert entry.owner == "demo.ImportMain"
    assert not entry.calls and not entry.transfers


@pytest.mark.parametrize(
    "body",
    [
        'value = "different"; Converter.convert(value);',
        "if (false) Converter.convert(value);",
        "Runnable nested = () -> Converter.convert(value);",
        'Converter.convert(value = "different");',
    ],
)
def test_no_transfer_across_unsupported_or_reassigned_values(tmp_path, body):
    (entry,) = project(tmp_path, MAIN.replace("Converter.convert(value);", body))
    assert not entry.transfers


def test_explicit_import_must_have_a_direct_invocation(tmp_path):
    main = MAIN.replace("package demo;", "package demo; import util.CsvReader;")
    (entry,) = project(tmp_path, main, READER.replace("package demo;", "package util;"))
    assert [call.owner for call in entry.calls] == ["util.CsvReader", "demo.Converter"]


def test_multiple_calls_are_distinguished_and_transfer_direction_is_checked(tmp_path):
    main = MAIN.replace("String value", "CsvReader.read(); String value")
    (entry,) = project(tmp_path, main)
    assert [(t.source, t.target) for t in entry.transfers] == [(1, 2)]
    store = analyze(tmp_path)
    entry.transfers[0].source = 2
    entry.transfers[0].target = 1
    entry.id = "a_" + digest(entry.model_dump(exclude={"id"}))
    with pytest.raises(ValueError, match="invalid argument source"):
        validate_entries([entry], store.files, store.facts, store.evidence)


def test_only_the_same_module_production_target_can_be_cited(tmp_path):
    fake = "src/test/java/demo/CsvReader.java"
    source(tmp_path, fake, READER)
    (entry,) = project(tmp_path)
    store = analyze(tmp_path)
    entry.calls[0].file = fake
    entry.id = "a_" + digest(entry.model_dump(exclude={"id"}))
    with pytest.raises(ValueError, match="unbound Java entry"):
        validate_entries([entry], store.files, store.facts, store.evidence)


def test_fabricated_owner_and_method_do_not_survive_serialization(tmp_path):
    (entry,) = project(tmp_path)
    data = entry.model_dump()
    data["calls"][0]["method"] = "unused"
    with pytest.raises(ValueError):
        type(entry).model_validate(data)


def test_unsafe_package_does_not_leak_via_method_target(tmp_path):
    main = MAIN.replace("package demo;", "package demo; import secret.CsvReader;")
    (entry,) = project(
        tmp_path, main, READER.replace("package demo;", "package secret;")
    )
    assert "secret" not in entry.model_dump_json()
    assert not entry.transfers


def test_ambiguous_java_lexing_in_peer_cannot_create_a_call(tmp_path):
    source(tmp_path, SRC + "Other.java", r"package demo; // \u000aclass CsvReader{}")
    assert not project(tmp_path)


def test_duplicate_package_private_declarations_prevent_resolution(tmp_path):
    source(tmp_path, SRC + "Other.java", "package demo; class CsvReader {}")
    (entry,) = project(tmp_path)
    assert "read" not in {call.method for call in entry.calls}
    assert not entry.transfers


def test_multiline_nested_calls_and_second_argument(tmp_path):
    main = MAIN.replace(
        "String value = CsvReader.read();\n    Converter.convert(value);",
        'Converter.convert("fixed",\n      CsvReader.read());',
    )
    converter = CONVERTER.replace("String data", "String first, String data")
    (entry,) = project(tmp_path, main, converter=converter)
    assert [c.call_line for c in entry.calls] == [5, 4]
    assert [(t.source, t.target, t.argument, t.line) for t in entry.transfers] == [
        (0, 1, 1, 5)
    ]


def test_wrong_argument_type_does_not_supply_a_relation(tmp_path):
    converter = CONVERTER.replace("String data", "int data").replace(
        "data.trim()", "null"
    )
    (entry,) = project(tmp_path, converter=converter)
    assert [call.method for call in entry.calls] == ["read"]
    assert not entry.transfers


def test_same_class_direct_helpers_and_literal_scope(tmp_path):
    main = MAIN.replace("CsvReader.read()", 'read("input")').replace(
        "Converter.convert", "convert"
    )
    main = main.replace(
        "  static void unused()",
        """
  private static String read(String name) { return "result"; }
  private static void convert(String data) {}
  static void unused()""",
    )
    (entry,) = project(tmp_path, main)
    assert [(call.owner, call.method) for call in entry.calls] == [
        ("demo.ImportMain", "read"),
        ("demo.ImportMain", "convert"),
    ]
    assert len(entry.transfers) == 1
    assert all(
        literal not in entry.model_dump_json()
        for literal in ("input", "result", "unused")
    )


@pytest.mark.parametrize(
    "shadow", ["static class String {}", "static class String<T> {}"]
)
def test_local_return_type_must_match_the_real_jdk_parameter(tmp_path, shadow):
    reader = READER.replace("public static", shadow + " public static")
    (entry,) = project(tmp_path, reader=reader)
    assert not entry.transfers


def test_visible_dependency_can_shadow_string_parameter(tmp_path):
    pom = "<project><modelVersion>4.0.0</modelVersion><groupId>demo</groupId><version>1</version>"
    source(
        tmp_path, "common/pom.xml", pom + "<artifactId>common</artifactId></project>"
    )
    source(
        tmp_path,
        "app/pom.xml",
        pom
        + """<artifactId>app</artifactId><dependencies>
      <dependency><groupId>demo</groupId><artifactId>common</artifactId><version>1</version></dependency>
    </dependencies></project>""",
    )
    source(tmp_path, "app/" + SRC + "ImportMain.java", MAIN)
    source(
        tmp_path,
        "common/" + SRC + "String.java",
        "package demo; public class String {}",
    )
    assert not analyze(tmp_path).entries
    source(
        tmp_path,
        "app/" + SRC + "ImportMain.java",
        MAIN.replace("main(String[]", "main(java.lang.String[]"),
    )
    assert len(analyze(tmp_path).entries) == 1


def test_unresolved_nested_method_cannot_bridge_two_calls(tmp_path):
    main = MAIN.replace("convert(value)", "convert(Other.trim(value))")
    (entry,) = project(tmp_path, main)
    assert [call.method for call in entry.calls] == ["read"]
    assert not entry.transfers


def test_argument_index_is_preserved_when_two_calls_feed_one_method(tmp_path):
    main = MAIN.replace("convert(value)", "convert(value, CsvReader.read())")
    (entry,) = project(
        tmp_path,
        main,
        converter=CONVERTER.replace("String data", "String data,String other"),
    )
    assert [(e.source, e.target, e.argument) for e in entry.transfers] == [
        (0, 2, 0),
        (1, 2, 1),
    ]


def test_rehashed_claim_requires_source_replay(tmp_path):
    project(tmp_path)
    store = analyze(tmp_path)
    (entry,) = store.entries
    entry.calls[1].method = "unused"
    entry.id = "a_" + digest(entry.model_dump(exclude={"id"}))
    store.references()
    assert not trace(scan(tmp_path), store)


@pytest.mark.parametrize(
    "path",
    [
        "../Input.java",
        "src/main/java/a](bad)/Main.java",
        "/opt/Other.java",
        "src/main/java/a/SECRET.java",
    ],
)
def test_untrusted_links_rejected_even_after_rehash(tmp_path, path):
    (entry,) = project(tmp_path)
    entry.calls[0].file = path
    entry.id = "a_" + digest(entry.model_dump(exclude={"id"}))
    with pytest.raises(ValueError, match="invalid call source"):
        type(entry).model_validate(entry.model_dump())


def test_unreadable_string_peer_prevents_a_jdk_claim(tmp_path):
    src = tmp_path / SRC
    src.mkdir(parents=True)
    (src / "String.java").symlink_to("missing.java")
    assert not project(tmp_path)


def test_disconnected_methods_do_not_leak_between_same_named_classes(tmp_path):
    for module in ("first", "second"):
        source(tmp_path, module + "/" + SRC + "ImportMain.java", MAIN)
    source(tmp_path, "first/" + SRC + "CsvReader.java", READER)
    source(tmp_path, "second/" + SRC + "Converter.java", CONVERTER)
    store = analyze(tmp_path)
    assert [
        (entry.module, [c.method for c in entry.calls]) for entry in store.entries
    ] == [("first", ["read"]), ("second", ["convert"])]
    assert all(not entry.transfers for entry in store.entries)


@pytest.mark.parametrize("name", ["var", "Unknown"])
def test_unverifiable_return_types_do_not_link_calls(tmp_path, name):
    (entry,) = project(tmp_path, reader=READER.replace("String read", f"{name} read"))
    assert "read" not in {c.method for c in entry.calls}
    assert not entry.transfers
