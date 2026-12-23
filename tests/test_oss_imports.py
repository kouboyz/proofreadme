"""Independent Java import checks on synthetic source trees only."""

import json

import pytest

from tools.oss_reference import Reference

SOURCE = "client/src-super/app/Caller.java"
TARGET = "core/src/lib/Value.java"
CALLER = "package app;\nimport lib.Value;\npublic class Caller {}\n"
TYPE = "package lib;\npublic interface Value {}\n"
CLAIM = {
    "sections": ["architecture"],
    "file": SOURCE,
    "line": 2,
    "symbol": "lib.Value",
    "module": "client",
    "subject": "client",
    "relation": "imports",
    "value": "core",
    "scope": None,
    "technology": None,
}


def write(root, name, text):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def project(root, module, build=""):
    write(
        root,
        f"{module}/pom.xml",
        f"""<project><modelVersion>4.0.0</modelVersion><groupId>org.demo</groupId>
        <artifactId>{module}</artifactId><version>1</version><build>{build}</build></project>""",
    )


@pytest.fixture
def source(tmp_path):
    root = tmp_path / "source"
    project(root, "core", "<sourceDirectory>src</sourceDirectory>")
    project(root, "client")
    write(root, SOURCE, CALLER)
    write(root, TARGET, TYPE)
    return root


@pytest.mark.parametrize("declaration", ["public interface", "public abstract class"])
def test_import_needs_no_maven_edge_and_ignores_test_and_android_duplicates(
    source, declaration
):
    write(source, TARGET, TYPE.replace("public interface", declaration))
    for folder in (
        "android/core/src",
        "other/src/test/java",
        "other/test",
        "other/benchmark",
    ):
        write(source, f"{folder}/lib/Value.java", TYPE)
    project(source, "other", "<testSourceDirectory>benchmark</testSourceDirectory>")
    assert Reference(source).check(CLAIM, []) == "supported"


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"module": "core"}, "wrong_module"),
        ({"subject": "core"}, "wrong_module"),
        ({"value": "client"}, "wrong_target"),
        ({"value": "other"}, "wrong_target"),
        ({"symbol": "lib.Other"}, "wrong_import"),
        ({"line": 3}, "wrong_import"),
        ({"file": "absent.java"}, "missing_path"),
        ({"scope": "compile"}, "unchecked"),
        ({"technology": "Maven"}, "unchecked"),
    ],
)
def test_reference_rejects_wrong_direction_location_or_symbol(source, changes, reason):
    assert Reference(source).check({**CLAIM, **changes}, []) == reason


@pytest.mark.parametrize(
    "statement",
    [
        "import static lib.Value.ITEM;",
        "import lib.*;",
        "// import lib.Value;",
        "/* import lib.Value; */",
        'public class Text { String s = "import lib.Value;"; }',
    ],
)
def test_unsupported_or_spurious_import_is_never_confirmed(source, statement):
    write(source, SOURCE, CALLER.replace("import lib.Value;", statement))
    assert Reference(source).check(CLAIM, []) != "supported"


def test_text_block_and_wrong_line_do_not_establish_an_import(source):
    write(
        source,
        SOURCE,
        '''package app;
import lib.Other;
public class Caller {
    String text = """
import lib.Value;
""";
}''',
    )
    reference = Reference(source)
    assert reference.check(CLAIM, []) == "wrong_import"
    assert reference.check({**CLAIM, "line": 5}, []) != "supported"


@pytest.mark.parametrize(
    "code",
    [
        "package unrelated;\npublic interface Value {}",
        "package lib;\ninterface Value {}",
        "package lib;\npublic class Outer {\npublic interface Value {}\n}",
        "package lib;\n/* public interface Value {} */",
        'package lib;\npublic class Note { String text = """\npublic interface Value {}\n"""; }',
    ],
)
def test_target_requires_a_public_top_level_type_in_the_right_package(source, code):
    write(source, TARGET, code)
    assert Reference(source).check(CLAIM, []) == "unchecked"


@pytest.mark.parametrize(
    "folder", ["test", "src/test/java", "target/generated-sources", "samples"]
)
def test_test_or_nonproduction_target_is_not_sufficient(source, folder):
    (source / TARGET).unlink()
    write(source, f"core/{folder}/lib/Value.java", TYPE)
    assert Reference(source).check(CLAIM, []) == "unchecked"


def test_ambiguous_real_owner_is_unchecked_even_if_claim_points_to_one(source):
    project(source, "other")
    write(source, "other/src/main/java/lib/Value.java", TYPE)
    assert Reference(source).check(CLAIM, []) == "unchecked"


def test_source_must_be_production_even_if_the_import_is_real(source):
    test_file = "client/src/test/java/app/Caller.java"
    write(source, test_file, CALLER)
    assert Reference(source).check({**CLAIM, "file": test_file}, []) == "test_source"


def test_pilot_derives_and_records_the_destination_from_sources(
    source, tmp_path, syntax, monkeypatch
):
    from tools import oss_reference
    from tools.oss_pilot import measure

    (tmp_path / "features.json").write_text(json.dumps({"json": []}))
    monkeypatch.setattr(oss_reference, "DATA", tmp_path)
    row, _ = measure(source, "json", (4, 0), tmp_path / "results")
    evaluation = row["evaluation"]
    assert evaluation["unchecked"] == 0
    assert evaluation["errors"] == [0, len(evaluation["claims"])]
    (edge,) = [c for c in evaluation["claims"] if c["relation"] == "imports"]
    assert edge["symbol"] == "lib.Value" and edge["check"] == "supported"
    assert edge["target"] == {"file": TARGET, "line": 2, "kind": "interface"}
