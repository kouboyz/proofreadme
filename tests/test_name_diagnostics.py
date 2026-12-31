import json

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
