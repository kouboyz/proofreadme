import json

import pytest

from proofreadme.single import run


def test_generate_only_reports_blocked_name_counts(tmp_path):
    repo = tmp_path / "source"
    repo.mkdir()
    (repo / "pom.xml").write_text("<project/>")
    output = tmp_path / "out"
    names = ("HiddenPassword.java", "MyToken.java", "space file", "D" * 49)
    for name in names:
        (repo / name).touch()
    (repo / ("B" * 50)).mkdir()
    result = run(repo, output)
    assert result["unsafe_names"] == {
        "java": {"credential_marker": 1, "token_marker": 1},
        "file": {"characters": 1, "long_sequence": 1},
        "directory": {"long_sequence": 1},
    }
    evidence = (output / "evidence.json").read_text()
    assert "unsafe_names" not in evidence
    assert (
        sum(i["reason"] == "unsafe_name" for i in json.loads(evidence)["unresolved"])
        == 5
    )
    for name in names:
        assert name not in json.dumps(result) + evidence


def test_clean_output_unchanged(tmp_path):
    repo = tmp_path / "source"
    repo.mkdir()
    (repo / "pom.xml").write_text("<project/>")
    assert "unsafe_names" not in run(repo, tmp_path / "out")


def test_diagnostics_count_only_rejected_names(tmp_path):
    from proofreadme.analysis.scanner import scan

    repo = tmp_path / "project"
    src = repo / "src/main/java"
    src.mkdir(parents=True)
    (src / "JsonTokenizer.java").write_text("public class JsonTokenizer {}")
    (src / "SecretToken.java").write_text("public class SecretToken {}")
    csv = repo / "src/test/data/example rows.csv"
    csv.parent.mkdir(parents=True)
    csv.touch()
    nested = repo
    for _ in range(13):
        nested = nested / ("n" * 40)
        nested.mkdir()
    snapshot = scan(repo)
    assert "src/main/java/JsonTokenizer.java" in snapshot.files
    assert len(snapshot.excluded_inputs) == 1
    assert snapshot.unsafe_names == {
        "java": {"credential_marker": 1},
        "directory": {"path_limit": 1},
    }


def test_counts_are_diagnostic_only(tmp_path):
    repo = tmp_path / "source"
    repo.mkdir()
    (repo / "pom.xml").write_text("<project/>")
    original = repo / "TokenData.txt"
    original.touch()
    before, after = tmp_path / "before", tmp_path / "after"
    first = run(repo, before)
    original.rename(repo / "SecretData.txt")
    second = run(repo, after)
    assert first["unsafe_names"] == {"file": {"token_marker": 1}}
    assert second["unsafe_names"] == {"file": {"credential_marker": 1}}
    assert first["unresolved"] == second["unresolved"]
    for filename in ("evidence.json", "audit.json", "README.md"):
        assert (before / filename).read_bytes() == (after / filename).read_bytes()


def test_template_counts_each_rejected_input_once(tmp_path):
    repo = tmp_path / "source"
    repo.mkdir()
    (repo / "Context.java").write_text("public class Context {}")
    (repo / "Secret Token.txt").touch()
    (repo / "MyToken.txt").touch()
    (repo / "Other TOKEN.txt").touch()
    blocked = repo / "blocked folder"
    blocked.mkdir()
    (blocked / "NestedToken.java").touch()
    template = tmp_path / "template.md"
    template.write_text("## 主要機能")
    result = run(repo, tmp_path / "out", template=template)
    assert result["unsafe_names"] == {
        "file": {"credential_marker": 1, "token_marker": 2},
        "directory": {"characters": 1},
    }
    assert result["unresolved"] == 4


@pytest.mark.parametrize(
    ("name", "reason"),
    [
        ("api key.csv", "credential_marker"),
        ("access key.csv", "credential_marker"),
        ("private key.csv", "credential_marker"),
        ("Token API Key.csv", "credential_marker"),
        ("to ken.csv", "token_marker"),
        ("A" * 24 + " " + "B" * 24 + ".csv", "long_sequence"),
    ],
)
def test_spaced_csv_reports_the_blocking_reason(tmp_path, name, reason):
    repo = tmp_path / "source"
    data = repo / "src/test/data"
    data.mkdir(parents=True)
    (data / "example rows.csv").touch()
    (data / name).write_text("unread-data")
    output = tmp_path / "out"
    result = run(repo, output)
    assert result["unsafe_names"] == {"csv": {reason: 1}}
    evidence = json.loads((output / "evidence.json").read_text())
    assert [item["reason"] for item in evidence["unresolved"]] == ["unsafe_name"]
    assert len(evidence["excluded_inputs"]) == 1
    recorded = json.dumps(result) + json.dumps(evidence)
    assert all(
        raw not in recorded for raw in (name, name.replace(" ", ""), "unread-data")
    )


def test_spacing_exception_is_limited_to_eligible_csv_files(tmp_path):
    repo = tmp_path / "source"
    data = repo / "src/test/data"
    data.mkdir(parents=True)
    (repo / "api key.csv").touch()
    (data / "api key.txt").touch()
    (data / "api  key.csv").touch()
    (data / "api key.csv").mkdir()
    assert run(repo, tmp_path / "out")["unsafe_names"] == {
        "csv": {"characters": 2},
        "file": {"characters": 1},
        "directory": {"characters": 1},
    }


def test_spaced_csv_uses_original_path_for_length_limit(tmp_path):
    repo = tmp_path / "source"
    data = repo.joinpath(*(["n" * 40] * 12), "src/test/data")
    data.mkdir(parents=True)
    file = data / "a b.csv"
    assert len(str(file.relative_to(repo))) == 513
    file.touch()
    assert run(repo, tmp_path / "out")["unsafe_names"] == {"csv": {"path_limit": 1}}
