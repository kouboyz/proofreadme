import json

from proofreadme.analysis import extract, scan
from proofreadme.analysis.batch_store import BatchStore, extract_flow
from proofreadme.analysis.evidence import Issue
from proofreadme.feedback_analysis import analysis_feedback


def test_analysis_counts_issues_and_distinct_modules_without_names(tmp_path):
    for module, filename in [
        ("internalAlpha", "First"),
        ("internalAlpha", "Second"),
        ("internalBeta", "Third"),
    ]:
        src = tmp_path / module / "src/main/java"
        src.mkdir(parents=True, exist_ok=True)
        (src / f"{filename}.java").write_bytes(b"internal data\xff")
    data = tmp_path / "src/test/data"
    data.mkdir(parents=True)
    (data / "private rows.csv").touch()
    (data / "MainToken.csv").touch()
    snapshot = scan(tmp_path)
    store = extract(snapshot, "internalLabel")
    assert analysis_feedback(store, None, snapshot.unsafe_names) == {
        "modules": 2,
        "lifecycle_reasons": {},
        "unresolved": {
            "count": 4,
            "groups": [
                {
                    "reason": "invalid_encoding",
                    "target": "java",
                    "usage": "production",
                    "count": 3,
                    "affected_modules": 2,
                },
                {
                    "reason": "unsafe_name",
                    "target": "csv",
                    "usage": "test",
                    "count": 1,
                    "affected_modules": None,
                },
            ],
        },
        "excluded_inputs": {
            "count": 1,
            "groups": [
                {
                    "reason": "unsafe_name",
                    "target": "csv",
                    "usage": "test",
                    "count": 1,
                    "affected_modules": None,
                }
            ],
        },
        "unsafe_names": {"csv": {"token_marker": 1}},
        "batch_unresolved": None,
    }


def test_no_findings_differ_from_unmeasured_inputs(tmp_path):
    snapshot = scan(tmp_path)
    store, flow = extract_flow(snapshot)
    empty = {"count": 0, "groups": []}
    assert analysis_feedback(store, flow, snapshot.unsafe_names) == {
        "modules": 0,
        "lifecycle_reasons": {},
        "unresolved": empty,
        "excluded_inputs": empty,
        "unsafe_names": {},
        "batch_unresolved": empty,
    }
    result = analysis_feedback(store, None, None)
    assert result["batch_unresolved"] is None
    assert result["unsafe_names"] is None


def test_only_fixed_categories_survive_and_unknowns_are_merged(tmp_path):
    (tmp_path / "privateSite.java").write_text("public class privateSite {}")
    store = extract(scan(tmp_path))
    file = "privateSite.java"
    store.unresolved = [
        Issue(file=file, reason="privateReason", line=999),
        Issue(file=file, reason="privateAlternative"),
        Issue(file=file, reason="ambiguous_import"),
    ]
    flow = BatchStore(
        snapshot=store.snapshot,
        facts=[],
        unresolved=[
            Issue(file=file, reason="unresolved_batch_writer"),
            Issue(file=file, reason="unresolved_batch_private"),
        ],
    )
    unsafe = {
        "privateTarget": {"privateCategory": 2},
        "privateOther": {"characters": 1, "privateData": 3},
    }
    result = analysis_feedback(store, flow, unsafe)
    assert result["unresolved"] == {
        "count": 3,
        "groups": [
            {
                "reason": "ambiguous_import",
                "target": "java_import",
                "usage": "production",
                "count": 1,
                "affected_modules": 1,
            },
            {
                "reason": "other",
                "target": "java",
                "usage": "production",
                "count": 2,
                "affected_modules": 1,
            },
        ],
    }
    assert result["batch_unresolved"]["count"] == 2
    assert [g["reason"] for g in result["batch_unresolved"]["groups"]] == [
        "other",
        "unresolved_batch_writer",
    ]
    assert result["unsafe_names"] == {"other": {"characters": 1, "other": 5}}
    raw = json.dumps(result)
    assert "private" not in raw and store.snapshot not in raw and "999" not in raw
    store.unresolved.reverse()
    assert analysis_feedback(store, flow, unsafe) == result


def test_maven_diagnostics_are_not_counted_again(tmp_path):
    (tmp_path / "pom.xml").write_text(
        "<project><modelVersion>4.0.0</modelVersion>"
        "<groupId>example</groupId><artifactId>app</artifactId><version>1</version>"
        "<dependencies><dependency><groupId>example</groupId>"
        "<artifactId>privateLibrary</artifactId></dependency></dependencies>"
        "</project>"
    )
    snapshot = scan(tmp_path)
    store = extract(snapshot)
    assert len(store.maven_diagnostics) == 1
    result = analysis_feedback(store, None, snapshot.unsafe_names)
    assert result["unresolved"] == {
        "count": 1,
        "groups": [
            {
                "reason": "unresolved_dependency",
                "target": "maven",
                "usage": "build",
                "count": 1,
                "affected_modules": 1,
            }
        ],
    }


def test_invalid_name_counts_are_not_reported_as_measurements(tmp_path):
    store = extract(scan(tmp_path))
    for count in ("private data", True, -1):
        result = analysis_feedback(store, None, {"file": {"characters": count}})
        assert result["unsafe_names"] is None
