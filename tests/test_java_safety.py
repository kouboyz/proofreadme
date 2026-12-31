"""Independent controls for names, values, saved bundles and outgoing requests."""

import json
from unittest.mock import Mock

import pytest
from maven_sources import verify, write
from test_analysis_security import invoke

from proofreadme.analysis import analyze
from proofreadme.analysis.evidence import EvidenceStore, fact_id
from proofreadme.generation import generate, save
from proofreadme.generation.ai import choose
from proofreadme.generation.selection import prepare
from proofreadme.publication_report import publication
from proofreadme.verification import run_verification

LONG_TYPE = "ConcurrentCollectionModificationNotificationHandlerTest"
ORDINARY = (
    "CsvTokener",
    "XMLTokenizer",
    "TokenStream",
    "TypeToken",
    "Token",
    LONG_TYPE,
)
# Deliberately artificial. No values from scanned repositories.
OPAQUE = "A9bQ" * 12
MARKER = "ghp_" + "syntheticMarker"
SENSITIVE_NAMES = (
    "TokenStream" + MARKER,
    "AKIA" + "1" * 16 + "Tokener",
    "AIza" + "X" * 22 + "Tokenizer",
    OPAQUE,
    "Token" + OPAQUE,
    "A" * 48,
    "Abcd" * 12,
    "0123456789abcdef" * 3,
    ("AbcdBadeCafeFeedDeadBeef" * 2) + "Parser",
    "Aba" * 16 + "LongWideSimpleParser",
    "TokenAbcdefghIjklmnopQrstuvwxYzabcdefGhijklmnOpqrstuvParser",
    "TokenQplmnsdfazxcvbnmFactory",
    "MkjhgtaypqRbmqncusghBmqncdytghZxcvbnomlkFjmkleyghaTest",
)
AMBIGUOUS_NAMES = (
    "TokenTestAbcdefgh",
    "TokenValueTest",
    "TokenStreamAbcdefgh",
    "TokenStream" * 5,
    "AccessToken",
    "RefreshTokenTest",
    "TokenValue",
    "TokenAbcdefgh",
    "TokenAbcdefghParser",
    "Token_Example",
    "ApiKeyTokenStream",
    "PasswordTokenizer",
    "BearerToken",
    "SecretTokenTest",
    "PrivateKeyTokenizer",
)


def model():
    return Mock(complete=Mock(return_value='{"overview":[1],"features":[1]}'))


@pytest.mark.parametrize("name", ORDINARY)
def test_declaration_reaches_store_readme_syntax_and_model(tmp_path, syntax, name):
    qualified = f"demo.{name}"
    file = f"src/main/java/demo/{name}.java"
    write(tmp_path, file, f"package demo;\npublic class {name} {{}}")
    store = analyze(tmp_path)
    assert not store.unresolved
    assert [e.file for e in store.evidence] == [file]
    assert [(f.object, f.usage) for f in store.facts] == [(qualified, "production")]
    audit, files = generate(EvidenceStore.model_validate_json(store.model_dump_json()))
    assert len(audit.sections.features) == len(audit.sections.overview) == 1
    assert f"`{qualified}`" in files["README.md"]
    assert f"└── {name}.java" in files["README.md"]
    result = verify(tmp_path, store)
    assert publication(result)["decision"] == "PARTIAL"
    assert syntax == [(files["README.md"], None)]
    adapter = model()
    checked = run_verification(
        tmp_path, result.context, model=adapter, bind_context=False
    )
    # The frozen model comparison retains the original missing-section wording.
    from proofreadme.generation import generate_baseline

    _, legacy_files = generate_baseline(store)
    assert f"`{name}.java`" in legacy_files["README.md"]
    assert checked.files == legacy_files
    adapter.complete.assert_called_once()
    assert json.loads(adapter.complete.call_args.kwargs["prompt"])["candidates"] == [
        {"id": 1, "module": ".", "relation": "declares_class", "object": qualified}
    ]


@pytest.mark.parametrize("name", SENSITIVE_NAMES + AMBIGUOUS_NAMES)
def test_ambiguous_or_sensitive_even_when_declaration_matches(tmp_path, syntax, name):
    write(tmp_path, f"{name}.java", f"public class {name} {{}}")
    store = analyze(tmp_path)
    assert [(i.file, i.reason) for i in store.unresolved] == [(".", "unsafe_name")]
    assert not store.files and not store.facts
    cli = invoke("analyze", "--repo", tmp_path)
    assert cli.returncode == 1 and name.encode() not in cli.stdout + cli.stderr
    audit, files = generate(store)
    ctx = verify(tmp_path, store).context
    adapter = model()
    result = run_verification(tmp_path, ctx, model=adapter, bind_context=False)
    assert result.report["issues"] == ["unsafe_input"]
    assert publication(result)["decision"] == "REJECT"
    assert not syntax and not adapter.complete.called
    assert name not in json.dumps(
        [store.model_dump(), audit.model_dump(), files, result.report]
    )


@pytest.mark.parametrize(
    "case",
    [
        "directory",
        "parent",
        "extension",
        "symlink",
        "hardlink",
        "invalid",
        "oversize",
        "broken",
        "comment",
        "nested",
        "different",
        "empty",
    ],
)
def test_tentative_name_is_private_until_confirmed(tmp_path, case):
    root = tmp_path / "root"
    root.mkdir()
    name = "TokenStream"
    path = root / f"{name}.java"
    if case == "directory":
        path.mkdir()
    elif case == "parent":
        write(root, f"{name}/Normal.java", "public class Normal {}")
    elif case == "extension":
        path.with_suffix(".kt").write_text("class TokenStream")
    elif case in {"symlink", "hardlink"}:
        other = tmp_path / "external"
        other.write_text("public class TokenStream {}")
        (path.symlink_to if case == "symlink" else path.hardlink_to)(other)
    else:
        path.write_bytes(
            {
                "invalid": b"\xff",
                "oversize": b" " * (2 * 1024 * 1024 + 1),
                "broken": b"public class TokenStream {",
                "comment": b"// public class TokenStream {}",
                "nested": b"class Holder { class TokenStream {} }",
                "different": b"public class Other {}",
                "empty": b"",
            }[case]
        )
    store = analyze(root)
    assert name not in store.model_dump_json()
    assert [(i.file, i.reason) for i in store.unresolved] == [(".", "unsafe_name")]


def test_import_resolution_keeps_unreadable_competitor(tmp_path, pipeline_syntax):
    path = "src/main/java/demo/TokenStream.java"
    write(tmp_path, f"core/{path}", "package demo; public interface TokenStream {}")
    write(tmp_path, f"android/{path}", "package demo; public interface TokenStream {}")
    write(
        tmp_path,
        "app/src/main/java/App.java",
        "import demo.TokenStream; public class App {}",
    )
    store = analyze(tmp_path)
    assert not store.unresolved
    assert [(f.subject, f.object) for f in store.facts if f.relation == "imports"] == [
        ("app", "core")
    ]
    assert verify(tmp_path, store).report["safety_passed"]
    write(tmp_path, f"other/{path}", "package demo; public class TokenStream {")
    held = analyze(tmp_path)
    assert not any(f.relation == "imports" for f in held.facts)
    assert {i.reason for i in held.unresolved} == {"ambiguous_import", "unsafe_name"}


@pytest.mark.parametrize("value", ["TokenStream", LONG_TYPE, MARKER, OPAQUE])
def test_literal_never_inherits_type_permission(tmp_path, value, syntax):
    write(
        tmp_path,
        "CsvTokener.java",
        f"""
        import org.springframework.web.bind.annotation.GetMapping;
        import org.springframework.context.annotation.Bean;
        import org.springframework.batch.core.job.Job;
        import org.springframework.batch.core.job.builder.JobBuilder;
        public class CsvTokener {{
            @GetMapping("/{value}") public void read() {{}}
            @Bean public Job task() {{ return new JobBuilder("{value}").build(); }}
        }}
    """,
    )
    store = analyze(tmp_path)
    assert [f.object for f in store.facts] == ["CsvTokener"]
    assert [i.reason for i in store.unresolved] == [
        "unresolved_endpoint",
        "unresolved_batch_builder",
    ]
    adapter = model()
    result = run_verification(
        tmp_path, verify(tmp_path, store).context, model=adapter, bind_context=False
    )
    assert publication(result)["decision"] == "REJECT"
    audit, files = generate(store)
    captured = [
        store.model_dump(),
        files,
        audit.model_dump(),
        result.report,
        syntax,
        [call.kwargs for call in adapter.complete.call_args_list],
    ]
    assert value not in json.dumps(captured)
    cli = invoke("analyze", "--repo", tmp_path)
    assert cli.returncode == 1 and value.encode() not in cli.stdout + cli.stderr


def test_safe_file_does_not_authorize_package_or_other_type(tmp_path):
    write(
        tmp_path, "CsvTokener.java", "package TokenStream; public class CsvTokener {}"
    )
    write(tmp_path, "Other.java", "public class TokenStream {}")
    store = analyze(tmp_path)
    assert not store.facts
    assert [i.reason for i in store.unresolved] == ["unsafe_value", "unsafe_value"]
    assert "TokenStream" not in store.model_dump_json()


def test_unused_literal_and_comments_never_leave_parser(
    tmp_path, syntax, caplog, capsys
):
    root = tmp_path / "source"
    write(
        root,
        "TokenStream.java",
        f"""
        // {MARKER}
        import org.springframework.web.bind.annotation.GetMapping;
        public class TokenStream {{
            String field = "{OPAQUE}";
            @GetMapping("/items") public void list() {{}}
        }}
    """,
    )
    store = analyze(root)
    assert not store.unresolved
    adapter = model()
    result = run_verification(
        root, verify(root, store).context, model=adapter, bind_context=False
    )
    assert result.report["safety_passed"] and syntax and adapter.complete.called
    assert "GET /items" in result.files["README.md"]
    folder = tmp_path / "bundle"
    save(folder, result.audit, result.files, result.store)
    captured = capsys.readouterr()
    sent = json.dumps([syntax, adapter.complete.call_args.kwargs, result.report])
    saved = "".join(path.read_text() for path in folder.rglob("*") if path.is_file())
    for value in (MARKER, OPAQUE):
        assert value not in saved + sent + caplog.text + captured.out + captured.err


@pytest.mark.parametrize(
    "file", ["audit.json", "evidence.json", "README.md", "badges/java.svg"]
)
def test_tampering_never_reaches_tools_or_report(tmp_path, syntax, file):
    root = tmp_path / "source"
    write(root, "TokenStream.java", "public class TokenStream {}")
    store = analyze(root)
    bundle = tmp_path / "bundle"
    save(bundle, *generate(store), store)
    path = bundle / file
    if file.endswith(".json"):
        data = json.loads(path.read_bytes())
        data["repository"] = MARKER
        path.write_text(json.dumps(data))
    else:
        path.write_text(path.read_text() + f"\n`TokenStream` {MARKER}\n")
    result = verify(root, store, bundle)
    assert publication(result)["decision"] == "REJECT"
    if not file.endswith(".json"):
        assert result.report["issues"] == ["sensitive_output"]
    assert not result.files and not result.audit and not syntax
    assert MARKER not in json.dumps(result.report)


def test_model_checks_the_actual_pool(tmp_path):
    write(tmp_path, "Normal.java", "public class Normal {}")
    store = analyze(tmp_path)
    pool = prepare(store)
    pool.candidates[0] = pool.candidates[0].model_copy(update={"object": MARKER})
    adapter = model()
    with pytest.raises(ValueError):
        choose(store, pool, "both", adapter, 11, [])
    adapter.complete.assert_not_called()


def test_recomputed_id_does_not_turn_route_into_identifier(tmp_path):
    write(
        tmp_path,
        "Normal.java",
        """
        import org.springframework.web.bind.annotation.GetMapping;
        public class Normal { @GetMapping("/items") public void list() {} }
    """,
    )
    store = analyze(tmp_path)
    fact = next(f for f in store.facts if f.fact_type == "endpoint")
    ref = next(e for e in store.evidence if e.id == fact.evidence_id)
    fact.object = "GET /TokenStream"
    fact.id = fact_id(store.repository, fact, ref.file, ref.symbol)
    adapter = model()
    with pytest.raises(ValueError):
        choose(store, prepare(store), "both", adapter, 11, [])
    adapter.complete.assert_not_called()
    with pytest.raises(ValueError):
        generate(store)


@pytest.mark.parametrize("key", ["exit_code", "tests_run"])
def test_long_ci_numbers_are_not_a_side_channel(tmp_path, key):
    value = "9" * 48
    ci = {
        "module": ".",
        "cwd": ".",
        "argv": ["mvn", "verify"],
        "run_id": "r",
        "exit_code": 0,
    }
    ci[key] = int(value)
    write(tmp_path, "ci.json", json.dumps(ci))
    store = analyze(tmp_path)
    assert value not in store.model_dump_json()
    assert [i.reason for i in store.unresolved] == ["unsafe_ci"]


@pytest.mark.parametrize(
    ("package", "path", "layout", "unreadable", "ambiguous"),
    [
        ("org.test", "src/org/test", "", True, True),
        (
            "org.demo",
            "src/org/demo",
            "<testSourceDirectory>src/org/demo</testSourceDirectory>",
            False,
            False,
        ),
        ("org.build", "src/generated/org/build", "", False, False),
    ],
)
def test_unconfirmed_competitor_obeys_maven_scope(
    tmp_path, package, path, layout, unreadable, ambiguous
):
    from maven_sources import pom

    pom(tmp_path, "other", "<sourceDirectory>src</sourceDirectory>" + layout)
    write(
        tmp_path,
        "core/src/main/java/TokenStream.java",
        f"package {package}; public class TokenStream {{}}",
    )
    write(
        tmp_path,
        "app/src/main/java/App.java",
        f"import {package}.TokenStream; public class App {{}}",
    )
    rival = tmp_path / f"other/{path}/TokenStream.java"
    write(tmp_path, rival, f"package {package}; public class TokenStream {{")
    if unreadable:
        rival.write_bytes(b"\xff")
    before = analyze(tmp_path)
    assert str(rival.relative_to(tmp_path)) not in before.model_dump_json()
    assert any(i.reason == "ambiguous_import" for i in before.unresolved) == ambiguous
    assert any(f.relation == "imports" for f in before.facts) != ambiguous
    rival.rename(rival.with_name("TokenReader.java"))
    after = analyze(tmp_path)
    assert any(f.relation == "imports" for f in after.facts)
    if ambiguous:
        assert before.snapshot != after.snapshot


@pytest.mark.parametrize(
    "text",
    [
        "public class TokenStream {} public class Other {}",
        "class TokenStream {} public class Other {}",
        "public class TokenStream {} interface TokenStream {}",
    ],
)
def test_conflicting_declarations_do_not_confirm_the_stem(tmp_path, text):
    write(tmp_path, "TokenStream.java", text)
    store = analyze(tmp_path)
    assert [i.reason for i in store.unresolved] == ["unsafe_name"]
    assert "TokenStream" not in store.model_dump_json()
    assert not generate(store)[0].sections.features


def test_mismatched_competitor_still_blocks_unique_import(tmp_path):
    write(
        tmp_path,
        "core/src/main/java/TokenStream.java",
        "package abc; public class TokenStream {}",
    )
    write(
        tmp_path,
        "other/src/main/java/Other.java",
        "package abc; public enum TokenStream {}",
    )
    write(
        tmp_path,
        "app/src/main/java/App.java",
        "import abc.TokenStream; public class App {}",
    )
    store = analyze(tmp_path)
    assert {i.reason for i in store.unresolved} == {"unsafe_value", "ambiguous_import"}
    assert not any(f.relation == "imports" for f in store.facts)


@pytest.mark.parametrize(
    ("filename", "declaration", "ambiguous"),
    [
        ("TokenStream", "public class TokenStream {} interface TokenStream {}", True),
        ("TokenStream", "public class TokenStream {} public class Other {}", True),
        ("TokenReader", "public class TokenStream {}", True),
        ("TokenStream", "public class Other {}", False),
        ("TokenStream", "class Other {}", False),
    ],
)
def test_rejected_file_can_still_contain_a_competing_public_type(
    tmp_path, filename, declaration, ambiguous
):
    write(
        tmp_path,
        "core/src/main/java/TokenStream.java",
        "package abc; public class TokenStream {}",
    )
    path = f"other/src/main/java/{filename}.java"
    write(tmp_path, path, "package abc; " + declaration)
    write(
        tmp_path,
        "app/src/main/java/App.java",
        "import abc.TokenStream; public class App {}",
    )
    store = analyze(tmp_path)
    assert path not in store.model_dump_json()
    assert any(i.reason == "ambiguous_import" for i in store.unresolved) == ambiguous
    assert any(f.relation == "imports" for f in store.facts) != ambiguous


@pytest.mark.parametrize(
    "extra", ["`TokenStream`", "TokenStream", "`TokenStream.java`", "`CsvTokener`"]
)
def test_output_allowance_is_limited_to_actual_citations(tmp_path, syntax, extra):
    root = tmp_path / "source"
    write(root, "TokenStream.java", "public class TokenStream {}")
    store = analyze(root)
    bundle = tmp_path / "bundle"
    save(bundle, *generate(store), store)
    path = bundle / "README.md"
    path.write_text(path.read_text() + extra + "\n")
    result = verify(root, store, bundle)
    assert result.report["issues"] == ["sensitive_output"]
    assert not syntax and not result.files


def test_type_approval_does_not_extend_to_other_fields(tmp_path, syntax):
    with pytest.raises(ValueError):
        analyze(tmp_path, "TokenStream")
    write(
        tmp_path,
        "Normal.java",
        """
        import org.springframework.web.bind.annotation.GetMapping;
        public class Normal { @GetMapping("/items") public void tokenize() {} }
    """,
    )
    write(
        tmp_path,
        "ci.json",
        json.dumps(
            {
                "module": ".",
                "cwd": ".",
                "argv": ["mvn", "verify"],
                "exit_code": 0,
                "run_id": "TokenStream",
            }
        ),
    )
    write(
        tmp_path,
        "META-INF/batch-jobs/job.xml",
        '<job xmlns="https://jakarta.ee/xml/ns/jakartaee" id="TokenStream"/>',
    )
    write(
        tmp_path,
        "pom.xml",
        """<project><modelVersion>4.0.0</modelVersion>
          <groupId>example</groupId><artifactId>TokenStream</artifactId>
          <version>1</version></project>""",
    )
    store = analyze(tmp_path)
    assert sorted(i.reason for i in store.unresolved) == [
        "invalid_job",
        "invalid_pom",
        "unsafe_ci",
        "unsafe_value",
    ]
    assert "token" not in store.model_dump_json().lower()
    assert verify(tmp_path, store).report["issues"] == ["unsafe_input"]
    assert not syntax


def test_overlong_package_not_expanded_into_conflict_index(tmp_path):
    from proofreadme.analysis.scanner import scan

    declarations = " ".join(f"public class Item{i} {{}}" for i in range(120))
    package = "p" * 8192
    write(tmp_path, "TokenStream.java", f"package {package}; {declarations}")
    snapshot = scan(tmp_path)
    assert not snapshot.withheld_public_types
    assert [i.reason for i in snapshot.issues] == ["unsafe_name"]


def test_role_and_test_suffix_do_not_rescue_an_alphabet_sequence(tmp_path):
    name = "TypeTokenAbcdefghTest"
    write(tmp_path, f"{name}.java", f"public class {name} {{}}")
    store = analyze(tmp_path)
    assert [i.reason for i in store.unresolved] == ["unsafe_name"]
    assert name not in store.model_dump_json()
