import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from proofreadme.models import Candidate, Reference
from proofreadme.scoring import score

LIST = {
    "id": "list",
    "module": "api",
    "usage": "production",
    "subject": "Items",
    "relation": "exposes",
    "object": "GET /items",
    "evidence_id": "route",
}
SEARCH = {**LIST, "id": "search", "object": "GET /search", "evidence_id": "query"}
BUILD = {
    "id": "compile",
    "module": "api",
    "usage": "build",
    "subject": "api",
    "relation": "build",
    "object": "jar",
    "evidence_id": "ci",
    "command": {"cwd": "api", "argv": ["mvn", "clean", "package"]},
}
EVIDENCE = {
    "route": "source/Items.java#list",
    "query": "source/Items.java#search",
    "ci": "source/build.json#compile",
}
REFERENCE = Reference.model_validate(
    {
        "case_id": "demo",
        "required_features": ["browse"],
        "evidence": EVIDENCE,
        "facts": [
            {**LIST, "feature": "browse"},
            {**SEARCH, "feature": "browse"},
            BUILD,
        ],
        "forbidden": [],
    }
)


def candidate(*facts):
    return Candidate.model_validate(
        {"case_id": "demo", "candidate_id": "sample", "facts": list(facts)}
    )


@pytest.mark.parametrize(
    ("field", "value", "reason"),
    [
        ("id", "unknown", "unknown_fact"),
        ("module", "batch", "module_mismatch"),
        ("usage", "test", "usage_mismatch"),
        ("subject", "Order", "subject_mismatch"),
        ("relation", "calls", "relation_mismatch"),
        ("object", "GET /orders", "object_mismatch"),
        ("evidence_id", "query", "evidence_mismatch"),
    ],
)
def test_incorrect_claim_cannot_cover_a_feature(field, value, reason):
    claim = {**LIST, field: value}
    result = score(REFERENCE, candidate(claim))
    assert result["findings"] == [{"id": claim["id"], "reason": reason}]
    assert result["errors"] == {"numerator": 1, "denominator": 1, "rate": 1}
    assert result["covered"] == []
    assert result["missing"] == ["browse"]
    assert result["coverage"] == {"numerator": 0, "denominator": 1, "rate": 0}


def test_distinct_claims_with_same_id_and_multiple_errors_in_one_claim():
    wrong = {
        **BUILD,
        "command": {"cwd": "batch", "argv": ["mvn", "package", "clean"]},
    }
    result = score(REFERENCE, candidate(BUILD, wrong, wrong))
    assert result["findings"] == [
        {"id": "compile", "reason": "argv_mismatch"},
        {"id": "compile", "reason": "cwd_mismatch"},
    ]
    assert result["errors"] == {"numerator": 1, "denominator": 2, "rate": 0.5}


def test_no_required_features_has_undefined_coverage_even_with_a_correct_claim():
    reference = Reference.model_validate(
        {
            "case_id": "demo",
            "required_features": [],
            "evidence": {"ci": EVIDENCE["ci"]},
            "facts": [BUILD],
            "forbidden": [],
        }
    )
    result = score(reference, candidate(BUILD))
    assert result["coverage"] == {"numerator": 0, "denominator": 0, "rate": None}
    assert result["covered"] == result["missing"] == []


CLAIMS = [
    LIST,
    SEARCH,
    BUILD,
    {**LIST, "module": "batch"},
    {**BUILD, "evidence_id": "route"},
]


@given(st.lists(st.sampled_from(CLAIMS)))
@example(CLAIMS)
def test_order_and_repetition_do_not_change_scoring(facts):
    result = score(REFERENCE, candidate(*facts))
    assert score(REFERENCE, candidate(*reversed(facts), *facts)) == result
    covered = int(LIST in facts or SEARCH in facts)
    assert result["coverage"] == {
        "numerator": covered,
        "denominator": 1,
        "rate": covered,
    }
