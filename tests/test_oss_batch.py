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
        ("StepBuilder(storage)", "StepBuilder(dynamicName)"),
        ("StepBuilder(storage)", 'StepBuilder("schedule", storage)'),
        ("StepBuilder(storage)", "StepBuilder(next(), storage)"),
        ("StepBuilder(storage)", "StepBuilder(storage).build(); return new X()"),
        ("new StepBuilder", "new JobBuilder"),
        ("return new", "// return new"),
        (".build();", ".build(1);"),
        ("public class", "class StepBuilder {}\npublic class"),
        (".build();", ".build();\n    }\n    public Step schedule() { return null;"),
        ("public class CalendarConfig {", "public class CalendarConfig<Step> {"),
        ("public class CalendarConfig {", "public class CalendarConfig { class Nested {"),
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
