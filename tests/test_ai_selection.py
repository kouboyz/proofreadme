"""Small, hand-counted controls for the model boundary and the citation ledger."""

import json
from pathlib import Path

import pytest

from proofreadme.analysis import analyze
from proofreadme.generation import generate_baseline, render
from proofreadme.generation.ai import choose, reconstruct
from proofreadme.generation.selection import prepare
from proofreadme.generation_report import check_accounting


class Scripted:
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.requests = []

    def complete(self, **request):
        self.requests.append(request)
        answer = next(self.responses)
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.fixture
def store(tmp_path):
    for name in "ABCDEFG":
        (tmp_path / f"{name}.java").write_text(f"public interface {name} {{}}")
    (tmp_path / "test").mkdir()
    (tmp_path / "test/Excluded.java").write_text("public class Excluded {}")
    (tmp_path / "ci.json").write_text(
        '{"module":".","cwd":".","argv":["mvn","verify"]}'
    )
    return analyze(tmp_path, "omitthisname")


def run(store, mode, model):
    failures = []
    audit = choose(store, prepare(store), mode, model, 11, failures)
    check_accounting(store, audit)
    return audit, failures


def test_ordered_independent_selections_and_exclusions(store):
    model = Scripted('{"features":[7,3],"overview":[6,7]}')
    audit, failures = run(store, "both", model)
    assert not failures
    assert audit.policy_version == "ai-1"
    assert audit.selected == {"features": [7, 3], "overview": [6, 7]}
    assert reconstruct(store, prepare(store), "both", audit.selected) == audit
    expected = generate_baseline(store)[0]
    for key in ("badges", "tree", "architecture", "build", "test"):
        assert getattr(audit.sections, key) == getattr(expected.sections, key)
    text = render(store, audit)["README.md"]
    assert "公開インターフェース `F` と 公開インターフェース `G`" in text
    assert "- 公開インターフェース `G`\n- 公開インターフェース `C`" in text
    names = {f.id: f.object for f in store.facts}
    assert {
        (e.section, names[e.fact_id])
        for e in audit.excluded
        if e.reason == "not_selected"
    } == {("features", c) for c in "ABDEF"} | {("overview", c) for c in "ABCDE"}
    assert not any(e.reason == "feature_limit" for e in audit.excluded)
    (request,) = model.requests
    payload = json.loads(request["prompt"])
    assert payload == {
        "limits": {"features": 5, "overview": 2},
        "candidates": [
            {"id": i, "module": ".", "relation": "declares_interface", "object": c}
            for i, c in enumerate("ABCDEFG", 1)
        ],
    }
    assert request["seed"] == 11
    assert set(request["schema"]["required"]) == {"features", "overview"}
    assert "omitthisname" not in json.dumps(request)


@pytest.mark.parametrize(
    ("mode", "fixed"), [("overview", "features"), ("features", "overview")]
)
def test_empty_selection_is_scored_and_other_field_unchanged(store, mode, fixed):
    audit, failures = run(store, mode, Scripted(json.dumps({mode: []})))
    assert not failures and mode in audit.missing
    assert getattr(audit.sections, fixed) == getattr(
        generate_baseline(store)[0].sections, fixed
    )
    assert "未確認" in render(store, audit)["README.md"]


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        ('{"features":[8]}', "unknown_id"),
        ('{"features":[-1]}', "unknown_id"),
        ('{"features":[0]}', "unknown_id"),
        ('{"features":[1,1]}', "duplicate_id"),
        ('{"features":[1,2,3,4,5,6]}', "over_budget"),
        ('{"features":[true]}', "invalid_format"),
        ('{"features":["1"]}', "invalid_format"),
        ('{"features":[1.0]}', "invalid_format"),
        ('{"features":null}', "invalid_format"),
        ('{"features":[1],"features":[]}', "invalid_format"),
        ('{"features":[],"overview":[]}', "invalid_format"),
        ("{}", "invalid_format"),
        ('{"features":[],"text":"privateValue"}', "invalid_format"),
        ("privateValue", "invalid_format"),
    ],
)
def test_rejections_retries_and_exact_fallback(store, answer, reason):
    model = Scripted(answer, answer, answer, '{"features":[7]}')
    audit, failures = run(store, "features", model)
    assert failures == [reason] * 3
    assert len(model.requests) == 3
    assert "privateValue" not in json.dumps(model.requests)
    assert json.loads(model.requests[1]["prompt"])["previous_error"] == reason
    assert audit == generate_baseline(store)[0]


def test_retry_succeeds_and_transport_failure_is_redacted(store):
    model = Scripted('{"overview":[1,2,3]}', '{"overview":[7,6]}')
    audit, failures = run(store, "overview", model)
    assert audit.selected["overview"] == [7, 6]
    assert failures == ["over_budget"]
    model = Scripted(OSError("privateValue"))
    audit, failures = run(store, "both", model)
    assert audit == generate_baseline(store)[0] and failures == ["model_error"]


def test_no_input_with_invalid_fact_and_no_ci_in_prompt():
    store = analyze(Path("fixtures/analysis/reactor/source"))
    model = Scripted('{"overview":[]}')
    run(store, "overview", model)
    payload = json.loads(model.requests[0]["prompt"])
    assert len(payload["candidates"]) == 4
    assert not any(
        x in json.dumps(payload)
        for x in ("mvn", "ci.json", "Kafka", "evidence", "file")
    )
    store.facts[0].object = "privateValue"
    with pytest.raises(ValueError):
        run(store, "overview", model)
    assert len(model.requests) == 1
