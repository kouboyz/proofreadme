"""Synthetic inputs only. Expected decisions and relationships are hand-written."""

import json
import os
import shutil

import pytest
from maven_sources import helper, pom, verify, write
from reactor import SOURCE, context

from proofreadme.__main__ import main
from proofreadme.analysis import analyze
from proofreadme.analysis.evidence import EvidenceStore, fact_id
from proofreadme.generation import generate, save
from proofreadme.publication_report import publication
from proofreadme.verification import run_verification


def diagnostic(reason, target, usage, *references, impact="unresolved"):
    return {
        "reason": reason,
        "target": target,
        "usage": usage,
        "impact": impact,
        "count": len(references),
        "references": list(references),
    }


def test_only_confirmed_csv_is_out_of_scope(tmp_path, syntax):
    repo = shutil.copytree(SOURCE, tmp_path / "source")
    original = run_verification(repo, context(repo))
    for name in ["sample 01.csv", "other 02.csv"]:
        write(repo, "api/src/test/data/" + name, "privateValue")
    ctx = context(repo)
    first = run_verification(repo, ctx, bind_context=True)
    assert publication(first)["decision"] == "COMPLETE"
    assert first.files == original.files
    assert not first.store.unresolved
    assert first.report["diagnostics"] == [
        diagnostic(
            "unsafe_name",
            "csv",
            "test",
            "excluded_inputs-1",
            "excluded_inputs-2",
            impact="excluded",
        )
    ]
    assert not any(
        word in first.store.model_dump_json() + json.dumps(first.report)
        for word in ("sample 01", "other 02", "privateValue")
    )
    bundle = tmp_path / "bundle"
    save(bundle, first.audit, first.files, first.store)
    assert run_verification(repo, ctx, from_dir=bundle) == first
    (repo / "api/src/test/data/sample 01.csv").unlink()
    assert run_verification(repo, ctx).report["issues"] == ["snapshot_mismatch"]


@pytest.mark.parametrize(
    ("name", "kind", "target"),
    [
        ("sample 01.csv", "symlink", "link"),
        ("sample 01.csv", "hardlink", "link"),
        ("sample 01.csv", "directory", "directory"),
        ("sample 01.csv", "fifo", "special"),
        ("unreadable 01.csv", "stat_failed", "unknown"),
        ("secret 01.csv", "file", "csv"),
        ("sample 01.java", "file", "java"),
        ("sample 01.xml", "file", "file"),
        ("sample 01.bin", "file", "file"),
        ("sample\n01.csv", "file", "csv"),
        ("sample.csv", "hardlink", "link"),
        ("sample.csv", "symlink", "link"),
        ("sample.csv", "fifo", "special"),
    ],
)
def test_data_directory_does_not_hide_unsafe_entries(
    tmp_path, syntax, monkeypatch, name, kind, target
):
    repo = tmp_path / "repo"
    path = repo / "src/test/data" / name
    path.parent.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.write_text("privateValue")
    if kind == "symlink":
        path.symlink_to(outside)
    elif kind == "hardlink":
        path.hardlink_to(outside)
    elif kind == "fifo":
        os.mkfifo(path)
    elif kind == "directory":
        path.mkdir()
    else:
        path.write_text("privateValue")
    if kind == "stat_failed":
        original = os.stat

        def fail_stat(entry, *args, **kwargs):
            if entry == name:
                raise OSError("privateValue")
            return original(entry, *args, **kwargs)

        monkeypatch.setattr(os, "stat", fail_stat)
    store = analyze(repo)
    result = verify(repo, store)
    assert publication(result)["decision"] == "REJECT"
    assert result.report["issues"] == ["unsafe_input"] and not syntax
    assert result.report["diagnostics"][0]["target"] == target
    assert name not in json.dumps(result.report)
    if name != "sample.csv":
        assert name not in store.model_dump_json()
    assert "privateValue" not in json.dumps(result.report) + store.model_dump_json()


def test_diagnostics_match_cli_without_leaking_names_or_source(
    tmp_path, syntax, monkeypatch, capsys
):
    repo = tmp_path / "repo"
    write(repo, "src/main/data/privateValue 01.csv", "privateValue")
    write(repo, "src/test/data/privateValue 02.java", "privateValue")
    for path in [
        "src/main/java/A.java",
        "src/main/java/B.java",
        "src/test/data/C.java",
    ]:
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_bytes(b"privateValue\xff")
    ctx = tmp_path / "context.json"
    ctx.write_text(verify(repo, analyze(repo)).context.model_dump_json())

    def invoke(*args):
        monkeypatch.setattr(
            "sys.argv", ["proofreadme", *map(str, args), "--repo", str(repo)]
        )
        assert main() == 1
        out, err = capsys.readouterr()
        assert "privateValue" not in out + err
        return out

    store = json.loads(invoke("analyze"))
    assert [i["reason"] for i in store["unresolved"]] == [
        "unsafe_name",
        "invalid_encoding",
        "invalid_encoding",
        "unsafe_name",
        "invalid_encoding",
    ]
    args = ("verify-readme", "--context", ctx)
    raw = invoke(*args)
    assert raw == invoke(*args)
    report = json.loads(raw)
    assert report["publication"]["decision"] == "REJECT"
    assert report["issues"] == ["unsafe_input"]
    assert report["diagnostics"] == [
        diagnostic(
            "invalid_encoding", "java", "production", "unresolved-2", "unresolved-3"
        ),
        diagnostic("invalid_encoding", "java", "test", "unresolved-5"),
        diagnostic("unsafe_name", "csv", "production", "unresolved-1"),
        diagnostic("unsafe_name", "java", "test", "unresolved-4"),
    ]
    assert "src/" not in raw


def test_decoding_never_guesses_or_drops_bytes(tmp_path, syntax):
    (tmp_path / "Broken.java").write_bytes(
        b"public class Broken {} // privateValue\xff"
    )
    store = analyze(tmp_path)
    assert not store.facts
    result = verify(tmp_path, store)
    assert publication(result)["decision"] == "REJECT"
    assert [a["issues"] for a in result.report["attempts"]] == [["extraction_gap"]] * 2
    assert result.report["diagnostics"] == [
        diagnostic("invalid_encoding", "java", "production", "unresolved-1")
    ]
    assert "privateValue" not in json.dumps(result.report) + store.model_dump_json()


def project(repo, module, *deps):
    declarations = "".join(
        f"""<dependency><groupId>demo</groupId><artifactId>{target}</artifactId>
        <version>1</version><scope>{scope}</scope></dependency>"""
        for target, scope in deps
    )
    write(
        repo,
        f"{module}/pom.xml",
        f"""<project><modelVersion>4.0.0</modelVersion>
        <groupId>demo</groupId><artifactId>{module}</artifactId><version>1</version>
        <dependencies>{declarations}</dependencies></project>""",
    )


def duplicates(repo, *deps):
    for owner in ("left", "right"):
        project(repo, owner)
        write(
            repo,
            f"{owner}/src/main/java/demo/Value.java",
            "package demo; public class Value {}",
        )
    project(repo, "app", *deps)
    write(repo, "app/src/main/java/App.java", "import demo.Value; public class App {}")


@pytest.mark.parametrize(
    ("scope", "other"),
    [
        ("compile", ()),
        ("provided", (("right", "test"),)),
        ("compile", (("right", "runtime"),)),
    ],
)
def test_import_requires_unique_visible_production_owner(
    tmp_path, syntax, scope, other
):
    repo = tmp_path / "repo"
    duplicates(repo, ("left", scope), *other)
    store = analyze(repo)
    assert not store.unresolved
    assert [(f.module, f.object) for f in store.facts if f.relation == "imports"] == [
        ("app", "left")
    ]
    result = verify(repo, store)
    assert publication(result)["decision"] == "PARTIAL"
    text = result.files["README.md"]
    # The rendering contract combines declarations in the same direction.
    assert f"`app` から `left` への Maven 依存 ({scope})、Java import" in text
    assert text.count("Java import") == 2  # once in Mermaid and once in prose
    saved = tmp_path / "bundle"
    save(saved, result.audit, result.files, store)
    assert verify(repo, store, saved) == result
    edge = next(f for f in store.facts if f.relation == "imports")
    ref = next(r for r in store.evidence if r.id == edge.evidence_id)
    edge.object = "right"
    edge.id = fact_id(store.repository, edge, ref.file, ref.symbol)
    with pytest.raises(ValueError):
        generate(EvidenceStore.model_validate_json(store.model_dump_json()))


@pytest.mark.parametrize(
    ("deps", "indirect"),
    [
        ((), False),
        ((("left", "test"),), False),
        ((("left", "runtime"),), False),
        ((("left", "compile"), ("right", "provided")), False),
        ((("left", "compile"),), True),
    ],
)
def test_ambiguous_import_has_no_java_arrow(tmp_path, syntax, deps, indirect):
    duplicates(tmp_path, *deps)
    if indirect:
        project(tmp_path, "left", ("right", "compile"))
    store = analyze(tmp_path)
    assert [(i.reason, i.line) for i in store.unresolved] == [("ambiguous_import", 1)]
    assert not any(f.relation == "imports" for f in store.facts)
    assert "Java import" not in generate(store)[1]["README.md"]
    result = verify(tmp_path, store)
    assert publication(result)["decision"] == "REJECT"
    assert result.report["issues"] == ["extraction_gap"]
    assert result.report["diagnostics"] == [
        diagnostic("ambiguous_import", "java_import", "production", "unresolved-1")
    ]


def test_test_data_suffix_inside_a_production_package_is_not_an_exception(
    tmp_path, syntax
):
    write(tmp_path, "src/main/java/src/test/data/sample 01.csv", "")
    store = analyze(tmp_path)
    result = verify(tmp_path, store)
    assert publication(result)["decision"] == "REJECT"
    assert result.report["diagnostics"] == [
        diagnostic("unsafe_name", "csv", "production", "unresolved-1")
    ]


@pytest.mark.parametrize(
    "extra", ["unreadable", "same_module", "unresolved", "private", "importer"]
)
def test_direct_dependency_cannot_outweigh_other_uncertainty(tmp_path, syntax, extra):
    duplicates(tmp_path, ("left", "compile"))
    if extra == "unreadable":
        (tmp_path / "right/src/main/java/demo/Value.java").write_bytes(b"\xff")
    elif extra == "same_module":
        write(
            tmp_path,
            "left/src/main/java/other/Value.java",
            "package demo; public class Value {}",
        )
    elif extra == "unresolved":
        project(tmp_path, "app", ("left", "compile"), ("right", "${missing}"))
    elif extra == "private":
        write(
            tmp_path,
            "app/src/main/java/demo/Value.java",
            "package demo; class Value {}",
        )
    elif extra == "importer":
        write(
            tmp_path,
            "app/src/main/java/demo/Value.java",
            "package demo; public class Value {}",
        )
    store = analyze(tmp_path)
    assert any(i.reason == "ambiguous_import" for i in store.unresolved)
    assert not any(f.relation == "imports" for f in store.facts)
    assert "Java import" not in generate(store)[1]["README.md"]
    assert publication(verify(tmp_path, store))["decision"] == "REJECT"


@pytest.mark.parametrize("peer", ["Other.java", "Zed.java", "Value.java"])
def test_package_private_duplicate_in_selected_module_holds_import(
    tmp_path, syntax, peer
):
    duplicates(tmp_path, ("left", "compile"))
    # Cover either file order and two declarations in one compilation unit.
    declaration = "package demo; class Value {}"
    if peer == "Value.java":
        declaration += " public class Value {}"
    write(tmp_path, f"left/src/main/java/demo/{peer}", declaration)
    store = analyze(tmp_path)
    assert [(i.reason, i.line) for i in store.unresolved] == [("ambiguous_import", 1)]
    assert not any(f.relation == "imports" for f in store.facts)
    assert "Java import" not in generate(store)[1]["README.md"]
    assert publication(verify(tmp_path, store))["decision"] == "REJECT"


def test_only_visible_declaration_is_package_private(tmp_path, syntax):
    duplicates(tmp_path, ("right", "compile"))
    write(
        tmp_path, "right/src/main/java/demo/Value.java", "package demo; class Value {}"
    )
    write(
        tmp_path,
        "app/src/main/java/App.java",
        "package demo; import demo.Value; public class App { Value v; }",
    )
    store = analyze(tmp_path)
    assert [(i.reason, i.line) for i in store.unresolved] == [("ambiguous_import", 1)]
    assert [
        (f.relation, f.object)
        for f in store.facts
        if f.relation in {"imports", "depends_on"}
    ] == [("depends_on", "right")]
    assert [f.module for f in store.facts if f.object == "demo.Value"] == ["left"]
    assert "Java import" not in generate(store)[1]["README.md"]
    assert publication(verify(tmp_path, store))["decision"] == "REJECT"


def test_invisible_package_private_peers_do_not_displace_public_import(
    tmp_path, syntax
):
    duplicates(tmp_path, ("left", "compile"))
    write(
        tmp_path, "right/src/main/java/demo/Value.java", "package demo; class Value {}"
    )
    write(
        tmp_path, "left/src/test/java/demo/Other.java", "package demo; class Value {}"
    )
    store = analyze(tmp_path)
    assert not store.unresolved
    assert [(f.module, f.object) for f in store.facts if f.relation == "imports"] == [
        ("app", "left")
    ]
    assert publication(verify(tmp_path, store))["decision"] == "PARTIAL"


@pytest.mark.parametrize(
    ("build", "folder", "usage"),
    [
        ("<testSourceDirectory>qa</testSourceDirectory>", "qa", "test"),
        (helper("probes"), "probes/pkg", "test"),
        ("<sourceDirectory>src/live</sourceDirectory>", "src/live/pkg", "production"),
        (
            (
                "<sourceDirectory>src/live</sourceDirectory>"
                "<testSourceDirectory>src/live/qa</testSourceDirectory>"
            ),
            "src/live/qa",
            "test",
        ),
        ("<testSourceDirectory>qa</testSourceDirectory>", "qa/child", "production"),
    ],
)
def test_anonymous_issue_obeys_maven_layout(tmp_path, syntax, build, folder, usage):
    pom(tmp_path, "app", build)
    if folder == "qa/child":
        pom(tmp_path, "app/qa/child")
    parent = f"app/{folder}"
    write(tmp_path, f"{parent}/Broken file.java", "privateValue")
    store = analyze(tmp_path)
    assert [(i.file, i.reason, i.target, i.usage) for i in store.unresolved] == [
        (parent, "unsafe_name", "java", usage)
    ]
    result = verify(tmp_path, store)
    assert publication(result)["decision"] == "REJECT"
    assert result.report["diagnostics"] == [
        diagnostic("unsafe_name", "java", usage, "unresolved-1")
    ]
    assert not syntax
    data = store.model_dump_json() + json.dumps(result.report)
    assert "Broken" not in data and "privateValue" not in data
    assert analyze(tmp_path) == store


@pytest.mark.parametrize(
    ("entry", "failure", "reason", "target"),
    [
        ("Bad name.java", "stat", "unsafe_name", "unknown"),
        ("Missing.java", "stat", "unreadable", "unknown"),
        ("Folder", "open", "unreadable", "directory"),
        ("Link.java", "link", "symlink", "link"),
        ("Read.java", "open", "unreadable", "java"),
        ("Decode.java", "decode", "invalid_encoding", "java"),
    ],
)
def test_failed_entries_keep_maven_test_usage(
    tmp_path, syntax, monkeypatch, entry, failure, reason, target
):
    pom(tmp_path, "app", "<testSourceDirectory>qa</testSourceDirectory>")
    path = tmp_path / "app/qa" / entry
    path.parent.mkdir()
    if failure == "link":
        path.symlink_to("../pom.xml")
    elif entry == "Folder":
        path.mkdir()
    else:
        path.write_bytes(b"privateValue\xff")
    if failure in {"stat", "open"}:
        original = getattr(os, failure)

        def fail(name, *args, **kwargs):
            if name == entry:
                raise OSError("privateValue")
            return original(name, *args, **kwargs)

        monkeypatch.setattr(os, failure, fail)
    store = analyze(tmp_path)
    result = verify(tmp_path, store)
    assert publication(result)["decision"] == "REJECT"
    assert result.report["diagnostics"] == [
        diagnostic(reason, target, "test", "unresolved-1")
    ]
    assert "privateValue" not in store.model_dump_json() + json.dumps(result.report)
    assert "Bad name" not in store.model_dump_json() + json.dumps(result.report)


def test_withheld_java_uses_the_same_package_and_layout_as_competitors(
    tmp_path, syntax
):
    pom(tmp_path, "app", "<sourceDirectory>src</sourceDirectory>")
    # The package matches the declared source root. The tentative file name
    # does not match the public declaration, so it must remain anonymous.
    write(
        tmp_path,
        "app/src/org/test/TokenStream.java",
        "package org.test; public class Rival {}",
    )
    store = analyze(tmp_path)
    result = verify(tmp_path, store)
    assert publication(result)["decision"] == "REJECT"
    assert result.report["diagnostics"] == [
        diagnostic("unsafe_name", "java", "production", "unresolved-1")
    ]
    data = store.model_dump_json() + json.dumps(result.report)
    assert "TokenStream" not in data and "Rival" not in data
