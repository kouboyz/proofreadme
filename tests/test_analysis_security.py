import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from proofreadme.analysis import analyze
from proofreadme.analysis.scanner import MAX_FILE

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
REACTOR = FIXTURES / "analysis/reactor/source"


def invoke(*args):
    return subprocess.run(
        [sys.executable, "-m", "proofreadme", *args], capture_output=True, check=False
    )


def test_cli_bytes_read_only_and_output_guard(tmp_path):
    repo = tmp_path / "src"
    repo.mkdir()
    original = b"public interface Root {}"
    code = repo / "Root.java"
    code.write_bytes(original)
    output = tmp_path / "reports/evidence.json"
    args = ["analyze", "--repo", repo, "--repository", "demo"]
    assert invoke(*args, "--output", output).returncode == 0
    repeated = invoke(*args)
    assert output.read_bytes() == repeated.stdout
    assert str(tmp_path).encode() not in repeated.stdout
    assert json.loads(repeated.stdout)["repository"] == "demo"
    alias = tmp_path / "alias"
    alias.symlink_to(repo, target_is_directory=True)
    link = tmp_path / "link"
    link.symlink_to(code)
    for destination in [repo / "child/report.json", code, alias / "report.json", link]:
        assert invoke(*args, "--output", destination).returncode == 2
    assert code.read_bytes() == original and list(repo.iterdir()) == [code]
    assert invoke("analyze", "--repo", alias).returncode == 2


def test_report_reproducible():
    a = invoke("evaluate-analysis")
    b = invoke("evaluate-analysis")
    assert a.stdout == b.stdout and a.returncode == b.returncode == 0
    assert json.loads(a.stdout)["overall"]["tp"] == 49


def test_symlinks_special_files_and_large_files(tmp_path):
    repo = tmp_path / "source"
    repo.mkdir()
    data = tmp_path / "Outside.java"
    data.write_text("public class Outside {}")
    (repo / "Other.java").symlink_to(data)
    (repo / "loop").symlink_to(tmp_path, target_is_directory=True)
    (repo / "Hard.java").hardlink_to(data)
    os.mkfifo(repo / "pipe.java")
    (repo / "Huge.java").write_bytes(b"a" * (MAX_FILE + 1))
    store = analyze(repo)
    assert not store.facts
    assert sorted(i.reason for i in store.unresolved) == [
        "size_limit",
        "symlink",
        "symlink",
        "unsafe_file",
        "unsafe_file",
    ]
    assert {
        (i.file, i.target) for i in store.unresolved if i.reason == "unsafe_file"
    } == {
        ("Hard.java", "link"),
        ("pipe.java", "special"),
    }


def test_no_dtd_expansion_or_build_execution(tmp_path):
    repo = tmp_path / "source"
    repo.mkdir()
    marker = tmp_path / "marker"
    marker.write_text("mustStayPrivate")
    script = repo / "mvnw"
    script.write_text(f"#!/bin/sh\necho invoked > {marker}\n")
    script.chmod(0o755)
    (
        repo / "pom.xml"
    ).write_text(f'''<!DOCTYPE project [<!ENTITY v SYSTEM "{marker.as_uri()}">]>
    <project><modelVersion>4.0.0</modelVersion><groupId>org</groupId><artifactId>a</artifactId>
    <version>&v;</version></project>''')
    (repo / "ci.json").write_text('{"module":".","cwd":".","argv":["./mvnw","test"]}')
    store = analyze(repo)
    assert [i.reason for i in store.unresolved] == ["invalid_pom"]
    assert "mustStayPrivate" not in store.model_dump_json()
    assert marker.read_text() == "mustStayPrivate"


@pytest.mark.parametrize(
    "mutation",
    [
        {"argv": ["mvn", "test", "-Dpassword=hiddenValue"]},
        {"argv": ["sh", "hiddenValue"]},
        {"extra": "hiddenValue"},
        {"cwd": "../hiddenValue"},
        {"artifact": "https://user:hiddenValue@host"},
        {"tests_run": True},
        {"tests_run": -1},
        {"tests_run": "hiddenValue"},
        {"module": "batch", "cwd": "api"},
        {"run_id": "ghp_hiddenValue"},
    ],
)
def test_ci_untrusted_input_is_not_logged(tmp_path, mutation):
    row = json.loads((REACTOR / "ci.json").read_text())
    row.update(cwd=".", module=".")
    row.update(mutation)
    (tmp_path / "ci.json").write_text(json.dumps(row))
    result = invoke("analyze", "--repo", tmp_path)
    assert b"hiddenValue" not in result.stdout + result.stderr
    assert result.returncode == 1
    assert not json.loads(result.stdout)["facts"]


def test_do_not_leak_raw_text_identifiers_or_property_values(tmp_path):
    (tmp_path / "Secrets.java").write_text("public class Secrets {}")
    (tmp_path / "Example.java").write_text("""
        package a./*hiddenValue*/b;
        import jakarta.ws.rs.*;
        @Path("/private/ghp_hiddenValue") public class Example {
            String field = "hiddenValue";
            @GET public void get(){}
        }
    """)
    (tmp_path / "pom.xml").write_text("""<project><modelVersion>4.0.0</modelVersion>
        <groupId>org</groupId><artifactId>x</artifactId>
        <properties><db.password>hiddenValue</db.password></properties>
        <version>${db.password}</version></project>""")
    data = analyze(tmp_path).model_dump_json()
    assert "hiddenValue" not in data
    assert "Secrets.java" not in data


def test_oversized_files_are_not_read(tmp_path, monkeypatch):
    from proofreadme.analysis import scanner

    monkeypatch.setattr(scanner, "MAX_TOTAL", 16)
    monkeypatch.setattr(scanner, "MAX_FILE", 8)
    for i in range(10):
        (tmp_path / f"{i}.java").write_bytes(b" " * 12)
    original = os.fdopen

    class Guard:
        def __init__(self, *args, **kwargs):
            self.stream = original(*args, **kwargs)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.stream.close()

        def fileno(self):
            return self.stream.fileno()

        def read(self, *args):
            pytest.fail("oversized file read")

    monkeypatch.setattr(scanner.os, "fdopen", Guard)
    assert len(scanner.scan(tmp_path).issues) == 10


def test_hidden_credentials(tmp_path):
    (tmp_path / "pom.xml").write_text("""<project><modelVersion>4.0.0</modelVersion>
        <groupId>org</groupId><artifactId>x</artifactId>
        <properties><db.pwd>hiddenValue</db.pwd></properties>
        <version>${db.pwd}</version></project>""")
    (tmp_path / "ci.json").write_text(
        json.dumps(
            {
                "module": ".",
                "cwd": ".",
                "argv": ["mvn", "package"],
                "exit_code": 0,
                "artifact": "target/sk_live_hiddenValue.jar",
                "run_id": "package1",
            }
        )
    )
    assert "hiddenValue" not in analyze(tmp_path).model_dump_json()


def test_intermediate_link_rejected(tmp_path):
    external = tmp_path / "other"
    (external / "source").mkdir(parents=True)
    alias = tmp_path / "alias"
    alias.symlink_to(external, target_is_directory=True)
    with pytest.raises(OSError):
        analyze(alias / "source")
