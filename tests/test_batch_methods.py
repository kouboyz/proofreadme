"""Repository-only Spring Batch builders identify Bean methods, never runtime names."""

import json
import shutil

import pytest
from reactor import SOURCE, context

from proofreadme.analysis import analyze
from proofreadme.analysis.evidence import EvidenceStore, fact_id
from proofreadme.analysis.scanner import scan
from proofreadme.generation import generate, save
from proofreadme.publication_report import publication
from proofreadme.verification import Context, run_verification
from proofreadme.verification.binding import trace
from proofreadme.verification.checks import sections
from proofreadme.verification.claims import read_claims
from tools import oss_reference
from tools.oss_pilot import evaluate_preview

CORE = "org.springframework.batch.core"
CONFIG = f"""package demo;
import org.springframework.context.annotation.Bean;
import {CORE}.job.Job;
import {CORE}.job.builder.JobBuilder;
import {CORE}.step.Step;
import {CORE}.step.builder.StepBuilder;
import {CORE}.repository.JobRepository;

public class Config {{
    @Bean
    public Job syncOrders(JobRepository catalog, Step stage) {{
        return new JobBuilder(catalog).start(stage).build();
    }}
    @Bean
    public Step loadOrders(JobRepository catalog,
                           Reader<Order> input) {{
        return new StepBuilder(catalog)
            .<Order, Order>chunk(2).reader(input).build();
    }}
}}"""
JOB_ONLY = CONFIG.split("    @Bean\n    public Step")[0] + "}"
FILE = "src/main/java/demo/Config.java"


def source(root, java=CONFIG, file=FILE):
    path = root / file
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(java)
    return root


def batch(store):
    refs = {e.id: e for e in store.evidence}
    return {
        (f.fact_type, f.relation, f.subject, f.object, f.usage): (
            refs[f.evidence_id].file,
            refs[f.evidence_id].line,
            refs[f.evidence_id].symbol,
            refs[f.evidence_id].technology,
        )
        for f in store.facts
        if f.fact_type in {"job", "step"}
    }


def test_repository_only_builders_cite_method_names(tmp_path, pipeline_syntax):
    root = source(tmp_path / "input")
    store = analyze(root)
    assert not store.unresolved
    assert batch(store) == {
        ("job", "declares_job_bean", "demo.Config", "syncOrders", "production"): (
            FILE,
            11,
            "syncOrders",
            "Spring Batch",
        ),
        ("step", "declares_step_bean", "demo.Config", "loadOrders", "production"): (
            FILE,
            15,
            "loadOrders",
            "Spring Batch",
        ),
    }
    assert trace(scan(root), EvidenceStore.model_validate_json(store.model_dump_json()))
    audit, files = generate(store)
    assert generate(analyze(root)) == (audit, files)
    body = files["README.md"]
    assert sections(body)["features"].splitlines()[2:] == [
        "- Job の Bean 宣言メソッド `syncOrders`",
        "- Step の Bean 宣言メソッド `loadOrders`",
    ]
    assert (
        "Job の Bean 宣言メソッド `syncOrders` と Step の Bean 宣言メソッド `loadOrders`"
        in body
    )
    assert not read_claims(sections(body), store, audit, files)
    forged = body.replace(" の Bean 宣言メソッド", "")
    assert read_claims(sections(forged), store, audit, files) == {
        "overview",
        "features",
    }

    target = {
        "repository": "local",
        "commit": "3" * 40,
        "snapshot": store.snapshot,
        "modules": ["."],
        "profile": "default",
        "environment": "test",
    }
    ctx = Context(target=target, source=target, execution=None)
    result = run_verification(root, ctx)
    assert result.report["final"] == "incomplete" and result.files == files
    bundle = tmp_path / "bundle"
    save(bundle, ctx.bind(audit), files, store)
    (bundle / "README.md").write_text(forged)
    report = run_verification(root, ctx, from_dir=bundle).report
    assert report["final"] == "blocked"
    assert (
        report["sections"]["features"]
        == report["sections"]["overview"]
        == "contradiction"
    )


@pytest.mark.parametrize("style", ["old", "qualified", "stars", "alias"])
def test_method_names_are_independent_of_bean_aliases_and_import_style(tmp_path, style):
    java = JOB_ONLY
    if style == "old":
        java = java.replace("core.job.Job;", "core.Job;")
    if style == "qualified":
        for name in ("job.Job", "job.builder.JobBuilder", "repository.JobRepository"):
            java = java.replace(f"import {CORE}.{name};", "")
        java = java.replace("public Job ", f"public {CORE}.job.Job ").replace(
            "new JobBuilder", f"new {CORE}.job.builder.JobBuilder"
        )
        java = java.replace("(JobRepository", f"({CORE}.repository.JobRepository")
    if style == "stars":
        for name in ("Job", "JobBuilder", "JobRepository", "Bean"):
            java = java.replace(f".{name};", ".*;")
    if style == "alias":
        java = java.replace("@Bean", '@Bean(name="customAlias")')
    store = analyze(source(tmp_path, java))
    assert not store.unresolved
    assert list(batch(store)) == [
        ("job", "declares_job_bean", "demo.Config", "syncOrders", "production")
    ]


@pytest.mark.parametrize(
    "original, replacement",
    [
        ("@Bean", ""),
        ("@Bean", "@custom.Bean"),
        ("@Bean", "static @interface Bean {} @Bean"),
        ("class Config", "class Config<Job>"),
        ("public Job", "public <JobRepository> Job"),
        ("public Job", "public other.Job"),
        ("public Job", "public Step"),
        ("public Job", "public Job[]"),
        ("public Job", "public java.util.List<Job>"),
        ("return new", "class JobBuilder {} return new"),
        ("return new", "return receiver.new"),
        ("return new", "return new other."),
        ("new JobBuilder", "new StepBuilder"),
        ("(catalog).start", "(catalog) {}.start"),
        ("(catalog).start", "(name(), catalog).start"),
        ("(catalog).start", '(prefix + "suffix").start'),
        ("(catalog).start", "(catalog, catalog).start"),
        ("(catalog).start", "(field).start"),
        ("(catalog).start", "().start"),
        ("(catalog).start", "(catalog).name(dynamic()).start"),
        ("JobRepository catalog", "String catalog"),
        ("JobRepository catalog", "JobRepository[] catalog"),
        ("JobRepository catalog", "JobRepository catalog[]"),
        ("JobRepository catalog", "other.JobRepository catalog"),
        ("JobRepository catalog", "JobRepository different"),
        ("build()", "build(1)"),
        ("build()", "create()"),
        ("return new", "if (skip) return other; return new"),
        ("core.job.Job;", "core.job.*; import org.springframework.batch.core.*;"),
        ("core.job.Job;", "core.job.*; import other.*;"),
        ("core.job.Job;", "core.job.Job; import other.Job;"),
        ("builder.JobBuilder;", "builder.JobBuilder; import other.JobBuilder;"),
        ("repository.JobRepository;", "repository.*; import other.*;"),
        ("annotation.Bean;", "annotation.Bean; import other.Bean;"),
    ],
)
def test_unproven_builder_never_falls_back_to_the_method(
    tmp_path, original, replacement
):
    assert original in JOB_ONLY
    store = analyze(source(tmp_path, JOB_ONLY.replace(original, replacement)))
    assert not batch(store)
    assert "syncOrders" not in generate(store)[1]["README.md"]
    if original != "@Bean" and replacement not in {
        "public Job[]",
        "public java.util.List<Job>",
    }:
        assert store.unresolved


@pytest.mark.parametrize("name", ["job.Job", "step.Step", "repository.JobRepository"])
def test_framework_package_impostor(tmp_path, name):
    package, _, simple = name.rpartition(".")
    source(
        tmp_path,
        f"package {CORE}.{package}; public class {simple} {{}}",
        f"{simple}.java",
    )
    store = analyze(source(tmp_path))
    assert {key[0] for key in batch(store)} == {"job", "step"} - (
        {"job", "step"} if simple == "JobRepository" else {simple.lower()}
    )
    assert {i.reason for i in store.unresolved} == {"unresolved_batch_builder"}


def test_literal_with_same_spelling_is_a_separate_fact(tmp_path):
    literal = (
        JOB_ONLY.replace("Config", "Secondary")
        .replace("syncOrders", "other")
        .replace("(catalog).start", '("syncOrders", catalog).start')
    )
    source(tmp_path, literal, "Secondary.java")
    store = analyze(source(tmp_path, JOB_ONLY))
    assert not store.unresolved
    assert batch(store) == {
        ("job", "defines_job", "demo.Secondary", "syncOrders", "production"): (
            "Secondary.java",
            12,
            "syncOrders",
            "Spring Batch",
        ),
        ("job", "declares_job_bean", "demo.Config", "syncOrders", "production"): (
            FILE,
            11,
            "syncOrders",
            "Spring Batch",
        ),
    }
    audit, files = generate(store)
    assert len(audit.sections.features) == 2
    assert "- Job `syncOrders`\n" in files["README.md"]
    assert "- Job の Bean 宣言メソッド `syncOrders`\n" in files["README.md"]


def test_duplicate_method_names_are_not_silently_merged(tmp_path):
    source(tmp_path, JOB_ONLY.replace("Config", "Other"), "Other.java")
    store = analyze(source(tmp_path, JOB_ONLY))
    assert not batch(store)
    assert [i.reason for i in store.unresolved] == ["ambiguous_batch_method"] * 2


@pytest.mark.parametrize("access", ["protected", "private"])
def test_hidden_bean_blocks_method_label_but_is_never_published(tmp_path, access):
    other = FILE.replace("Config", "Other")
    hidden = JOB_ONLY.replace("Config", "Other").replace("public Job", f"{access} Job")
    alone = analyze(source(tmp_path, hidden, other))
    assert not batch(alone) and not alone.unresolved
    assert "syncOrders" not in generate(alone)[1]["README.md"]

    conflict = analyze(source(tmp_path, JOB_ONLY))
    assert not batch(conflict)
    assert [(i.file, i.line, i.reason) for i in conflict.unresolved] == [
        (FILE, 11, "ambiguous_batch_method")
    ]
    assert "syncOrders" not in generate(conflict)[1]["README.md"]

    restored = analyze(source(tmp_path, hidden.replace("@Bean", ""), other))
    assert not restored.unresolved
    assert list(batch(restored)) == [
        ("job", "declares_job_bean", "demo.Config", "syncOrders", "production")
    ]
    assert "syncOrders" in generate(restored)[1]["README.md"]


def test_protected_steps_block_only_the_matching_method_in_scope(tmp_path):
    source(tmp_path, CONFIG)
    hidden = (
        CONFIG.replace("Config", "Other")
        .replace("public Job", "protected Job")
        .replace("public Step", "protected Step")
    )
    other = FILE.replace("Config", "Other")
    source(tmp_path, hidden, "sibling/" + other)
    source(tmp_path, hidden, other.replace("main", "test"))
    original = analyze(tmp_path)
    assert not original.unresolved
    assert {f[3] for f in batch(original)} == {"syncOrders", "loadOrders"}

    # An explicit public builder name remains usable despite a method collision.
    source(
        tmp_path, CONFIG.replace("JobBuilder(catalog)", 'JobBuilder("orders", catalog)')
    )
    store = analyze(source(tmp_path, hidden, other))
    assert [(i.file, i.line, i.reason) for i in store.unresolved] == [
        (FILE, 15, "ambiguous_batch_method")
    ]
    assert list(batch(store)) == [
        ("job", "defines_job", "demo.Config", "orders", "production")
    ]
    body = generate(store)[1]["README.md"]
    assert "- Job `orders`" in body
    assert "syncOrders" not in body and "loadOrders" not in body


@pytest.mark.usefixtures("pipeline_syntax")
def test_extra_wildcard_cannot_restore_a_duplicate_bean_to_publication(tmp_path):
    root = shutil.copytree(SOURCE, tmp_path / "repo")
    config = root / "batch/src/main/java/demo/jobs/Reconcile.java"
    config.write_text(
        config.read_text().replace(
            'JobBuilder("reconcileAccounts", repository)', "JobBuilder(repository)"
        )
    )
    other = config.with_name("Other.java")
    peer = """package demo.jobs;
import org.springframework.context.annotation.*;
import org.springframework.batch.core.Job;
public class Other {
    @Bean protected Job reconcile() { return null; }
}
"""
    for extra in ("", "import java.util.*;"):
        other.write_text(peer.replace("public class", extra + "\npublic class"))
        store = analyze(root)
        assert [i.reason for i in store.unresolved] == ["ambiguous_batch_method"]
        assert "`reconcile`" not in generate(store)[1]["README.md"]
        result = run_verification(root, context(root))
        assert publication(result)["decision"] == "REJECT" and not result.files

    # The local return type shadows the unused Spring import.
    other.write_text(peer.replace("@Bean", "static class Job {}\n    @Bean"))
    result = run_verification(root, context(root))
    assert publication(result)["decision"] == "COMPLETE"
    assert "`reconcile`" in result.files["README.md"]


@pytest.mark.parametrize(
    ("kind", "name"), [("Job", "syncOrders"), ("Step", "loadOrders")]
)
@pytest.mark.parametrize("shadow", ["member", "method", "class"])
def test_hidden_non_batch_type_is_independent_of_unused_import(
    tmp_path, kind, name, shadow
):
    source(tmp_path)
    other = FILE.replace("Config", "Other")
    member = f"static class {kind} {{}}" if shadow == "member" else ""
    method = f"<{kind}> " if shadow == "method" else ""
    parameter = f"<{kind}>" if shadow == "class" else ""
    for extra in ("", f"import {CORE}.{kind.lower()}.{kind};"):
        peer = f"""package demo;
import org.springframework.context.annotation.Bean;
{extra}
public class Other{parameter} {{
    {member}
    @Bean protected {method}{kind} {name}() {{ return null; }}
}}"""
        store = analyze(source(tmp_path, peer, other))
        assert not store.unresolved
        assert {f[3] for f in batch(store)} == {"syncOrders", "loadOrders"}


@pytest.mark.parametrize("access", ["private", "protected"])
def test_uncertain_hidden_bean_only_blocks_its_own_label(tmp_path, access):
    source(tmp_path, CONFIG)
    other = FILE.replace("Config", "Other")
    peer = f"""package demo;
import org.springframework.context.annotation.*;
import org.springframework.batch.core.step.*;
import other.*;
public class Other {{
    @Bean {access} Step loadOrders() {{ return null; }}
}}"""
    store = analyze(source(tmp_path, peer, other))
    assert [(i.file, i.line, i.reason) for i in store.unresolved] == [
        (FILE, 15, "ambiguous_batch_method")
    ]
    assert [f[3] for f in batch(store)] == ["syncOrders"]
    for replacement in (
        "@custom.Bean",
        "static @interface Bean {} @Bean",
        "static class Step {} @Bean",
    ):
        store = analyze(source(tmp_path, peer.replace("@Bean", replacement), other))
        assert not store.unresolved
        assert {f[3] for f in batch(store)} == {"syncOrders", "loadOrders"}


def test_test_method_does_not_compete_or_supply_a_badge(tmp_path):
    source(tmp_path, CONFIG, FILE.replace("main", "test"))
    assert "Spring Batch" not in generate(analyze(tmp_path))[1]["README.md"]
    store = analyze(source(tmp_path, JOB_ONLY))
    assert not store.unresolved
    assert sorted(k[-1] for k in batch(store)) == ["production", "test", "test"]
    body = generate(store)[1]["README.md"]
    assert "syncOrders" in body and "loadOrders" not in body


def test_selection_limit_is_not_an_extraction_failure(tmp_path, monkeypatch):
    root = source(
        tmp_path / "input",
        CONFIG.replace(
            "public class Config {",
            """public class Config {
"""
            + "\n".join(
                f'    @Bean public Job early{i}() {{ return new JobBuilder("early{i}", repo).build(); }}'
                for i in range(5)
            ),
        ),
    )
    groups = [
        ["sync", "job", "syncOrders", FILE, 16],
        ["load", "step", "loadOrders", FILE, 20],
    ]
    (tmp_path / "features.json").write_text(json.dumps({"batch": groups}))
    monkeypatch.setattr(oss_reference, "DATA", tmp_path)
    store = analyze(root)
    audit, files = generate(store)
    assert len(audit.sections.features) == 5
    evaluation = evaluate_preview(root, "batch", store, audit, files)
    assert evaluation["extraction"] == [2, 2]
    assert evaluation["coverage"] == [0, 2]
    assert set(evaluation["features"].values()) == {"missing_selection"}


def test_forged_owner_does_not_pass_generation(tmp_path):
    store = analyze(source(tmp_path))
    job = next(f for f in store.facts if f.fact_type == "job")
    job.subject = "demo.Other"
    job.id = fact_id(store.repository, job, FILE, job.object)
    with pytest.raises(ValueError, match="owner"):
        generate(store)


def test_literal_on_another_bean_does_not_disambiguate_its_method(tmp_path):
    explicit = JOB_ONLY.replace("Config", "Other").replace(
        "(catalog).start", '("legacy", catalog).start'
    )
    source(tmp_path, explicit, "Other.java")
    store = analyze(source(tmp_path, JOB_ONLY))
    assert list(batch(store)) == [
        ("job", "defines_job", "demo.Other", "legacy", "production")
    ]
    assert [(i.file, i.line, i.reason) for i in store.unresolved] == [
        (FILE, 11, "ambiguous_batch_method")
    ]
    assert "syncOrders" not in generate(store)[1]["README.md"]


@pytest.mark.parametrize("explicit", [True, False])
def test_trace_distinguishes_method_tokens_from_builder_literals(tmp_path, explicit):
    java = JOB_ONLY
    if explicit:
        java = java.replace("(catalog).start", '("syncOrders", catalog).start')
    store = analyze(source(tmp_path, java))
    snapshot = scan(tmp_path)
    assert trace(snapshot, store)
    job = next(f for f in store.facts if f.fact_type == "job")
    job.relation = "declares_job_bean" if explicit else "defines_job"
    job.id = fact_id(store.repository, job, FILE, job.object)
    store.references()
    assert not trace(snapshot, store)


def test_chained_second_build_is_not_a_direct_return(tmp_path):
    java = JOB_ONLY.replace(".build()", ".build().build()")
    store = analyze(source(tmp_path, java))
    assert not batch(store)
    assert [i.reason for i in store.unresolved] == ["unresolved_batch_builder"]


def test_alias_literal_on_the_signature_line_is_not_a_builder_name(tmp_path):
    java = JOB_ONLY.replace("@Bean\n    public", '@Bean("syncOrders") public')
    store = analyze(source(tmp_path, java))
    job = next(f for f in store.facts if f.fact_type == "job")
    job.relation = "defines_job"
    job.id = fact_id(store.repository, job, FILE, job.object)
    store.references()
    assert not trace(scan(tmp_path), store)


@pytest.mark.parametrize("kind", ["Job", "Step"])
def test_explicit_names_still_point_to_literals_with_new_return_types(tmp_path, kind):
    java = CONFIG.replace(
        f"{kind}Builder(catalog)", f'{kind}Builder("explicitName", catalog)'
    )
    if kind == "Job":
        java = java.replace(
            ".start(stage).build()", ".start(stage).end().build().build()"
        )
    store = analyze(source(tmp_path, java))
    assert not store.unresolved
    ref = batch(store)[
        (
            kind.lower(),
            "defines_" + kind.lower(),
            "demo.Config",
            "explicitName",
            "production",
        )
    ]
    assert ref == (FILE, 12 if kind == "Job" else 17, "explicitName", "Spring Batch")
    assert trace(scan(tmp_path), store)
    body = generate(store)[1]["README.md"]
    assert f"- {kind} `explicitName`" in body
    assert f"- {kind} の Bean 宣言メソッド" not in body


def test_same_named_literal_does_not_cover_a_method(tmp_path, monkeypatch):
    java = JOB_ONLY.replace("(catalog).start", '("syncOrders", catalog).start')
    root = source(tmp_path / "input", java)
    groups = [["sync", "job", "syncOrders", FILE, 11]]
    (tmp_path / "features.json").write_text(json.dumps({"batch": groups}))
    monkeypatch.setattr(oss_reference, "DATA", tmp_path)
    store = analyze(root)
    evaluation = evaluate_preview(root, "batch", store, *generate(store))
    assert evaluation["extraction"] == evaluation["coverage"] == [0, 1]
    assert evaluation["features"] == {"sync": "missing_analysis"}
    assert evaluation["errors"] == [0, 2] and evaluation["unchecked"] == 0


@pytest.mark.parametrize("kind", ["Job", "Bean"])
def test_static_member_type_precedes_wildcard_but_field_does_not(tmp_path, kind):
    source(tmp_path)
    peer = f"""package demo;
import static demo.Shadow.{kind};
import org.springframework.context.annotation.*;
import {CORE}.job.*;
public class Other {{
    @Bean protected Job syncOrders() {{ return null; }}
}}"""
    source(tmp_path, peer, FILE.replace("Config", "Other"))
    name = FILE.replace("Config", "Shadow")
    local = "class Job {}" if kind == "Job" else "@interface Bean {}"
    for declaration, conflict in [(local, False), (f"int {kind};", True)]:
        shadow = (
            "package demo; public class Shadow { public static " + declaration + " }"
        )
        store = analyze(source(tmp_path, shadow, name))
        assert [i.reason for i in store.unresolved] == [
            "ambiguous_batch_method"
        ] * conflict
        assert ("syncOrders" in {f[3] for f in batch(store)}) is not conflict


@pytest.mark.parametrize("qualified", ["Job", "Bean"])
def test_private_nested_prefix_does_not_hide_a_qualified_competitor(
    tmp_path, qualified
):
    source(tmp_path)
    flags = "package flags; public class Flags { public static int INFO; private static class org {} }"
    source(tmp_path, flags, "src/main/java/flags/Flags.java")
    other = FILE.replace("Config", "Other")
    peer = f"""package demo;
import org.springframework.context.annotation.Bean;
import {CORE}.job.Job;
public class Other {{
    @Bean protected Job syncOrders() {{ return null; }}
}}"""
    if qualified == "Job":
        peer = peer.replace("protected Job", f"protected {CORE}.job.Job")
    else:
        peer = peer.replace("@Bean", "@org.springframework.context.annotation.Bean")
    for extra in ("", "import static flags.Flags.*;"):
        store = analyze(
            source(
                tmp_path, peer.replace("public class", extra + "\npublic class"), other
            )
        )
        assert [i.reason for i in store.unresolved] == ["ambiguous_batch_method"]
        assert "syncOrders" not in generate(store)[1]["README.md"]
