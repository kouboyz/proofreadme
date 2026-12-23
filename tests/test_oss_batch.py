"""Check the source witness independently of extracted facts and rendered text."""

import json

import pytest

from tools import oss_reference

FILE = "src/main/java/org/example/CalendarConfig.java"


def source(kind):
    name = kind.title()
    call = ".<Calendar, Calendar>chunk(3)" if kind == "step" else ".start(next)"
    return f"""package org.example;
import org.springframework.context.annotation.Bean;
import org.springframework.batch.core.{kind}.{name};
import org.springframework.batch.core.{kind}.builder.{name}Builder;
import org.springframework.batch.core.repository.JobRepository;

public class CalendarConfig {{
    @Bean
    public {name} schedule(JobRepository storage,
                      Report<Calendar> report) {{
        return new {name}Builder(storage)
            {call}
            .listener(report)
            .build();
    }}
}}"""


def fixture(root, monkeypatch, kind="step"):
    path = root / FILE
    path.parent.mkdir(parents=True)
    path.write_text(source(kind))
    groups = [["calendar", kind, "schedule", FILE, 9]]
    (root / "features.json").write_text(json.dumps({"batch": groups}))
    monkeypatch.setattr(oss_reference, "DATA", root)
    item = {
        "file": FILE,
        "line": 9,
        "module": ".",
        "sections": ["features"],
        "value": "schedule",
        "symbol": "schedule",
        "subject": "org.example.CalendarConfig",
        "relation": f"declares_{kind}_bean",
        "technology": "Spring Batch",
    }
    return item, groups


@pytest.mark.parametrize("kind", ["job", "step"])
def test_method_is_evidence_only_for_the_declaration(tmp_path, monkeypatch, kind):
    item, groups = fixture(tmp_path, monkeypatch, kind)
    reference = oss_reference.Reference(tmp_path)
    assert reference.required("batch") == groups
    assert reference.check(item, groups) == "supported"
    for change in (
        {"line": 11},
        {"symbol": "notTheMethod"},
        {"subject": "org.example.Other"},
        {"value": "notTheMethod"},
        {"relation": "defines_" + kind},
        {"relation": "defines_" + kind, "line": 11},
        {"relation": "declares_step_bean" if kind == "job" else "declares_job_bean"},
        {"technology": "Java"},
    ):
        assert reference.check(item | change, groups) == "wrong_batch_declaration"


@pytest.mark.parametrize(
    "old,new",
    [
        ("@Bean", "// @Bean"),
        ("annotation.Bean;", "annotation.Bean; import local.Bean;"),
        ("core.step.Step;", "core.step.Step; import local.Step;"),
        ("core.step.builder.", "other."),
        ("core.repository.", "other."),
        ("JobRepository storage", "String storage /*, JobRepository storage, */"),
        ("public Step", "public Job"),
        ("JobRepository storage", "String storage"),
        ("JobRepository storage", "JobRepository storage, String storage"),
        ("StepBuilder(storage)", "StepBuilder(storage).name(dynamic)"),
        ("StepBuilder(storage)", "StepBuilder(dynamicName)"),
        ("StepBuilder(storage)", 'StepBuilder("schedule", storage)'),
        ("StepBuilder(storage)", "StepBuilder(next(), storage)"),
        ("StepBuilder(storage)", "StepBuilder(storage).build(); return new X()"),
        ("new StepBuilder", "new JobBuilder"),
        ("return new", "// return new"),
        (".build();", ".build(1);"),
        ("public class", "class StepBuilder {} public class"),
        (".build();", ".build();\n    }\n    public Step schedule() { return null;"),
        ("public class CalendarConfig {", "public class CalendarConfig<Step> {"),
        (
            "public class CalendarConfig {",
            "public class CalendarConfig { class Nested {",
        ),
        ("    @Bean", '    String text = """\n    @Bean'),
    ],
)
def test_source_change_cannot_confirm_saved_claim(tmp_path, monkeypatch, old, new):
    item, groups = fixture(tmp_path, monkeypatch)
    changed = source("step").replace(old, new)
    if "class Nested" in changed:
        changed += "}"
    assert changed != source("step")
    (tmp_path / FILE).write_text(changed)
    assert oss_reference.Reference(tmp_path).check(item, groups) != "supported"


def test_source_type_using_the_framework_name_is_not_proof(tmp_path, monkeypatch):
    item, groups = fixture(tmp_path, monkeypatch)
    fake = tmp_path / "src/main/java/Step.java"
    fake.write_text(
        "package org.springframework.batch.core.step;\npublic class Step {}"
    )
    assert oss_reference.Reference(tmp_path).check(item, groups) != "supported"


def test_duplicate_bean_in_another_class_is_ambiguous_only_in_production(
    tmp_path, monkeypatch
):
    item, groups = fixture(tmp_path, monkeypatch)
    other = source("step").replace("CalendarConfig", "Backup")
    path = tmp_path / "src/test/java/Backup.java"
    path.parent.mkdir(parents=True)
    path.write_text(other)
    assert oss_reference.Reference(tmp_path).check(item, groups) == "supported"
    (tmp_path / "src/main/java/Backup.java").write_text(other)
    assert oss_reference.Reference(tmp_path).check(item, groups) == "unchecked"


def test_literal_does_not_prove_a_method_or_vice_versa(tmp_path, monkeypatch):
    item, groups = fixture(tmp_path, monkeypatch)
    path = tmp_path / FILE
    path.write_text(source("step").replace("(storage)", '("schedule", storage)'))
    reference = oss_reference.Reference(tmp_path)
    literal = item | {"relation": "defines_step", "line": 11}
    assert reference.check(item, groups) != "supported"
    assert reference.check(literal, groups) == "supported"
    assert reference.check(literal | {"line": 9}, groups) == "wrong_batch_declaration"
    path.write_text(
        source("step").replace("(storage)", '(name, storage) // "schedule"')
    )
    assert oss_reference.Reference(tmp_path).check(literal, groups) != "supported"
    path.write_text(
        source("step")
        .replace("JobRepository storage,", "/* JobRepository storage,")
        .replace("(storage)", '("schedule", storage)')
        .replace("    }\n}", "    } */ String other) { return null; }\n}")
    )
    assert oss_reference.Reference(tmp_path).check(literal, groups) != "supported"


def test_anonymous_class_is_not_the_anchored_owner(tmp_path, monkeypatch):
    item, groups = fixture(tmp_path, monkeypatch)
    java = source("step").replace(
        "\n\npublic class CalendarConfig {",
        "\npublic class CalendarConfig {\n    Object inner = new Object() {",
    )
    (tmp_path / FILE).write_text(java + "; }")
    assert oss_reference.Reference(tmp_path).check(item, groups) != "supported"


@pytest.mark.parametrize(
    "folder, declaration",
    [
        ("src/integrationTest/java", ""),
        ("src/main/java", "<testSourceDirectory>src/main/java</testSourceDirectory>"),
        (
            "src/main/java",
            "<testSourceDirectory>${project.basedir}/src/main/java</testSourceDirectory>",
        ),
    ],
)
def test_reference_excludes_test_layout_even_with_an_external_parent(
    tmp_path, monkeypatch, folder, declaration
):
    item, groups = fixture(tmp_path, monkeypatch)
    name = FILE.replace("src/main/java", folder)
    if name != FILE:
        (tmp_path / name).parent.mkdir(parents=True)
        (tmp_path / FILE).rename(tmp_path / name)
    groups[0][3] = name
    (tmp_path / "pom.xml").write_text(
        f"<project><parent><artifactId>external</artifactId></parent><build>{declaration}</build></project>"
    )
    reference = oss_reference.Reference(tmp_path)
    assert reference.check(item | {"file": name}, groups) != "supported"


def test_legacy_literal_without_builder_import_cannot_shadow_a_local_type(
    tmp_path, monkeypatch
):
    item, groups = fixture(tmp_path, monkeypatch)
    java = (
        source("step")
        .replace("(storage)", '("schedule", storage)')
        .replace("import org.springframework.batch.core.step.builder.StepBuilder;", "")
    )
    (tmp_path / FILE).write_text(java)
    (tmp_path / FILE).with_name("StepBuilder.java").write_text(
        "package org.example; class StepBuilder {}"
    )
    literal = item | {"relation": "defines_step", "line": 11}
    assert oss_reference.Reference(tmp_path).check(literal, groups) != "supported"


def test_comments_in_a_framework_impostors_package(tmp_path, monkeypatch):
    item, groups = fixture(tmp_path, monkeypatch)
    (tmp_path / "JobRepository.java").write_text(
        "package org.springframework.batch.core.repository /* note */; public class JobRepository {}"
    )
    assert oss_reference.Reference(tmp_path).check(item, groups) != "supported"


@pytest.mark.parametrize(
    "argument, status",
    [
        (" storage ", "supported"),
        ("/*repo*/storage", "supported"),
        ("\n // repo\n storage /* catalog */ ", "supported"),
        ("/* storage */ missing", "wrong_batch_declaration"),
        ("sto/* not whitespace inside a name */rage", "unchecked"),
        ("this.storage", "unchecked"),
        ("storage, other", "unchecked"),
        ("/* storage */", "unchecked"),
        ('"not a comment" storage', "unchecked"),
        ('storage "not a comment"', "unchecked"),
    ],
)
def test_builder_argument_changes_on_frozen_preview(
    tmp_path, monkeypatch, argument, status
):
    from proofreadme.analysis import analyze
    from proofreadme.generation import generate
    from tools.oss_pilot import evaluate_preview

    fixture(tmp_path, monkeypatch)
    store = analyze(tmp_path)
    audit, files = generate(store)
    changed = source("step").replace("Builder(storage)", f"Builder({argument})")
    (tmp_path / FILE).write_text(changed)
    scores = evaluate_preview(tmp_path, "batch", store, audit, files)
    (bean,) = [c for c in scores["claims"] if c["relation"] == "declares_step_bean"]
    assert bean["check"] == status
    assert scores["unchecked"] == int(status == "unchecked")
    assert scores["errors"] == [
        int(status == "wrong_batch_declaration"),
        len(scores["claims"]) - scores["unchecked"],
    ]
    count = int(status == "supported")
    assert scores["coverage"] == scores["extraction"] == [count, 1]
    assert scores["features"] == {"calendar": "covered" if count else "unsupported"}


@pytest.mark.parametrize(
    "parent",
    [
        "",
        """<parent><groupId>demo</groupId>
    <artifactId>base</artifactId><version>1</version><relativePath/></parent>""",
    ],
)
@pytest.mark.parametrize("folder", ["src/main/java/probes", "qa"])
def test_custom_test_root_does_not_compete_with_production(
    tmp_path, monkeypatch, parent, folder
):
    item, groups = fixture(tmp_path, monkeypatch)
    other = tmp_path / folder / "Backup.java"
    other.parent.mkdir()
    other.write_text(
        source("step")
        .replace("CalendarConfig", "Backup")
        .replace("public Step", "protected Step")
    )
    pom = tmp_path / "pom.xml"

    def check(directory):
        pom.write_text(f"""<project>{parent}<build><testSourceDirectory>
            ${{project.basedir}}/{directory}</testSourceDirectory></build></project>""")
        return oss_reference.Reference(tmp_path).check(item, groups)

    assert check(folder) == "supported"
    assert check(folder + "s") == "unchecked"
    assert check("src/main/java/org") == "test_source"


@pytest.mark.parametrize("build", ["build.gradle", "build.gradle.kts", "pom.xml"])
def test_nested_build_cannot_borrow_outer_bean_ownership(tmp_path, monkeypatch, build):
    item, groups = fixture(tmp_path, monkeypatch)
    (tmp_path / "pom.xml").write_text("<project/>")
    assert oss_reference.Reference(tmp_path).check(item, groups) == "supported"
    (tmp_path / "src/main/java/org" / build).write_text("invalid")
    reference = oss_reference.Reference(tmp_path)
    for module in [".", "src/main/java/org"]:
        assert reference.check(item | {"module": module}, groups) == "unchecked"


@pytest.mark.parametrize(
    "build",
    [
        "<testSourceDirectory>one</testSourceDirectory><testSourceDirectory>two</testSourceDirectory>",
        "<sourceDirectory>${unknown}</sourceDirectory>",
        "<testSourceDirectory>${unknown}</testSourceDirectory>",
    ],
)
def test_unknown_local_layout_does_not_confirm_bean(tmp_path, monkeypatch, build):
    item, groups = fixture(tmp_path, monkeypatch)
    (tmp_path / "pom.xml").write_text(f"<project><build>{build}</build></project>")
    assert oss_reference.Reference(tmp_path).check(item, groups) == "unchecked"


def test_external_parent_cannot_restore_excluded_android_sources(tmp_path, monkeypatch):
    item, groups = fixture(tmp_path, monkeypatch)
    (tmp_path / "android").mkdir()
    (tmp_path / "src").rename(tmp_path / "android/src")
    (tmp_path / "android/pom.xml").write_text("""<project><parent>
        <groupId>demo</groupId><artifactId>base</artifactId><version>1</version>
        <relativePath/></parent></project>""")
    name = "android/" + FILE
    groups[0][3] = name
    assert (
        oss_reference.Reference(tmp_path).check(
            item | {"module": "android", "file": name}, groups
        )
        == "unchecked"
    )


def test_unclassified_shadow_cannot_prove_framework_identity(tmp_path, monkeypatch):
    item, groups = fixture(tmp_path, monkeypatch)
    (tmp_path / "pom.xml").write_text("<project/>")
    (tmp_path / "JobRepository.java").write_text(
        "package org.springframework.batch.core.repository; public class JobRepository {}"
    )
    assert oss_reference.Reference(tmp_path).check(item, groups) == "unchecked"


@pytest.mark.parametrize(
    "formal, status",
    [
        ("final JobRepository storage", "supported"),
        (
            "org.springframework.batch.core.repository.JobRepository storage",
            "supported",
        ),
        ("String storage", "wrong_batch_declaration"),
        ("JobRepository storage, String storage", "unchecked"),
        ("Provider<JobRepository> storage", "unchecked"),
    ],
)
def test_repository_parameter_needs_unambiguous_type(
    tmp_path, monkeypatch, formal, status
):
    item, groups = fixture(tmp_path, monkeypatch)
    (tmp_path / FILE).write_text(
        source("step").replace("JobRepository storage", formal)
    )
    assert oss_reference.Reference(tmp_path).check(item, groups) == status
