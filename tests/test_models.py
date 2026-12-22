import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from proofreadme.models import Candidate, Manifest, Reference

DATASET = Path(__file__).resolve().parents[1] / "fixtures/evaluation"


@pytest.mark.parametrize(
    "change",
    [
        {"feature": "lookup"},
        {"module": 42},
        {"usage": "other"},
        {"object": "  "},
        {"evidence_id": None},
        {"relation": "build"},
        {"command": {"cwd": ".", "argv": ["mvn", "test"]}},
    ],
)
def test_candidate_cannot_supply_features_or_malformed_fields(change):
    data = json.loads((DATASET / "api/candidates/valid.json").read_bytes())
    data["facts"][0].update(change)
    with pytest.raises(ValidationError):
        Candidate.model_validate(data)


@pytest.mark.parametrize("argv", [[], ["mvn", 1], "mvn test"])
def test_command_needs_an_argument_list(argv):
    data = json.loads((DATASET / "batch/candidates/unverified.json").read_bytes())
    data["facts"][-1]["command"]["argv"] = argv
    with pytest.raises(ValidationError):
        Candidate.model_validate(data)


@pytest.mark.parametrize("bad", ["duplicate", "conflict", "evidence", "required"])
def test_inconsistent_reference_is_rejected(bad):
    data = json.loads((DATASET / "api/reference.json").read_bytes())
    if bad == "duplicate":
        data["facts"].append(data["facts"][0])
    if bad == "conflict":
        data["forbidden"][0]["id"] = data["facts"][0]["id"]
    if bad == "evidence":
        del data["evidence"]["list-route"]
    if bad == "required":
        data["required_features"].append("detail")
    with pytest.raises(ValidationError):
        Reference.model_validate(data)


@pytest.mark.parametrize("candidates", [[], ["a", "a"], ["../outside"], ["/absolute"]])
def test_manifest_rejects_invalid_candidate_lists(candidates):
    case = {"case_id": "api", "kind": "api", "candidates": candidates}
    with pytest.raises(ValidationError):
        Manifest.model_validate({"version": "1", "cases": [case]})
