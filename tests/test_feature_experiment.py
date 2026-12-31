"""Freeze synthetic expectations separately from staged ranking."""

import json

import pytest
from test_staged import Last

from proofreadme.analysis.evidence import digest
from proofreadme.report import InputError
from tools.feature_experiment import experiment


@pytest.fixture(scope="module")
def comparison(tmp_path_factory):
    folder = tmp_path_factory.mktemp("features") / "live"
    model = Last()
    result = experiment(folder, model=model)
    return folder, result, model


def test_three_seeds_and_shared_input(comparison):
    folder, result, model = comparison
    assert list(result) == ["rules", "diverse", "staged"]
    assert {r[3] for r in model.requests} == {11, 23, 47}
    for method, row in result.items():
        assert row["stable_cases"] == 10
        assert row["replayed"] == [True] * 3
        assert row["checks"]["comparable"] and row["checks"]["accuracy"]
        assert not row["eligible"] and row["totals"]["cost_yen"] is None
        assert row["totals"]["model_calls"] == (
            len(model.requests) if method == "staged" else 0
        )
        for trial in row["trials"]:
            assert trial["summary"]["extraction"] == [29, 30]
            if method == "rules":
                assert trial["summary"]["coverage"] == [18, 30]
                assert trial["summary"]["errors"] == [0, 54]
                assert trial["summary"]["primary"] == [11, 20]
            assert trial["summary"]["overview"] == [8, 16]
            assert trial["summary"]["untraced"] == 0
            for name, case in trial["results"].items():
                assert (folder / case["readme"]).is_file()
                assert case["stages"][-1]["retained"][0] == len(case["covered"])
                if name == "sparse":
                    assert case["stages"][-1]["retained"] == [0, 0]
    assert result["staged"]["totals"]["prompt_tokens"] is None
    assert result["staged"]["trials"][0]["cases"]["api-many"]["lost"]["covered"]


def test_byte_replay_and_rehashed_mutations(comparison, tmp_path):
    folder, summary, _ = comparison
    path = folder / "recording.json"
    out = tmp_path / "repeat"
    assert experiment(out, recording=path) == summary

    def contents(root):
        return {
            p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()
        }

    assert contents(folder) == contents(out)
    for index in range(4):
        data = json.loads(path.read_bytes())
        item = data["trials"]["staged"][0]["cases"]["api-many"]
        if index == 0:
            item["plan"]["calls"].clear()
        elif index == 1:
            item["plan"]["calls"][0]["offered"].reverse()
        elif index == 2:
            data["catalog"]["api-many"]["candidates"].reverse()
        else:
            item["plan"]["selected"].reverse()
        del data["integrity"]
        data["integrity"] = digest(data)
        bad = tmp_path / "bad.json"
        bad.write_text(json.dumps(data))
        with pytest.raises((ValueError, InputError)):
            experiment(tmp_path / f"bad{index}", recording=bad)


def test_transport_fallback_keeps_scoring_and_forbids_promotion(tmp_path):
    result = experiment(tmp_path / "fallback", model=Last({1: OSError("hidden")}))
    row = result["staged"]
    assert row["totals"]["fallbacks"] == row["totals"]["final_failures"] == 1
    assert not row["checks"]["accuracy"] and row["totals"]["scored"] == 30
    assert "hidden" not in (tmp_path / "fallback/recording.json").read_text()


def test_missing_archives_remain_unscored(tmp_path):
    model = Last()
    rows = experiment(
        tmp_path / "missing",
        model=model,
        archives=tmp_path / "archives",
        parent_cache=tmp_path / "parents",
    )
    for method in rows.values():
        assert method["totals"]["unscored"] == 15 and not method["eligible"]
        assert method["stable_cases"] == 0
        assert not any(method["replayed"])
    assert not model.requests


@pytest.mark.parametrize("title", ["# password=hidden", "# different"])
def test_modified_preview_is_not_a_sample(title):
    from proofreadme.analysis import analyze
    from proofreadme.generation import generate_baseline
    from tools.feature_experiment import DATASET, check_preview

    store = analyze(DATASET / "benchmark/analysis/api-many/source")
    baseline = generate_baseline(store)
    audit, files = generate_baseline(store)
    files["README.md"] = title + "\n\n" + files["README.md"]
    with pytest.raises(ValueError):
        check_preview(store, audit, files, baseline)


def test_failure_in_stage_scoring_keeps_denominator(tmp_path, monkeypatch):
    from tools import feature_experiment as exp

    original = exp.synthetic_groups

    def missing(dataset, row, store):
        if row["case_id"] == "api-many":
            raise ValueError("hidden")
        return original(dataset, row, store)

    monkeypatch.setattr(exp, "synthetic_groups", missing)
    for method in experiment(tmp_path / "broken", model=Last()).values():
        assert method["totals"]["scored"] == 27 and method["totals"]["unscored"] == 3
        assert not method["checks"]["accuracy"] and not method["checks"]["comparable"]
        assert method["stable_cases"] == 9
        assert all(
            t["failures"] == {"api-many": "reference_error"} for t in method["trials"]
        )


def test_saved_selection_must_match_citation_order(monkeypatch, tmp_path):
    from tools import feature_experiment as exp

    original = exp.choose_features

    def swapped(store, pool, method, *args, **kwargs):
        audit, plan = original(store, pool, method, *args, **kwargs)
        if method == "staged" and store.repository == "api-many":
            audit.sections.features.reverse()
        return audit, plan

    monkeypatch.setattr(exp, "choose_features", swapped)
    row = experiment(tmp_path / "swapped", model=Last())["staged"]
    assert row["totals"]["unscored"] == row["totals"]["final_failures"] == 3
    assert not row["checks"]["comparable"]


def test_replay_never_copies_arbitrary_metadata(comparison, tmp_path):
    folder, _, _ = comparison
    data = json.loads((folder / "recording.json").read_bytes())
    call = data["trials"]["staged"][0]["cases"]["api-many"]["plan"]["calls"][0]
    call["request_digest"] = "password=hidden"
    del data["integrity"]
    data["integrity"] = digest(data)
    bad = tmp_path / "unsafe.json"
    bad.write_text(json.dumps(data))
    with pytest.raises((InputError, ValueError)):
        experiment(tmp_path / "out", recording=bad)
    assert not (tmp_path / "out/recording.json").exists()


def test_transient_output_failure_does_not_erase_trial(tmp_path, monkeypatch):
    from tools.feature_experiment import Session

    original = Session.sample

    def fail_once(self, method, key, seed, files):
        if self.model and (method, key, seed) == ("staged", "api-many", 11):
            raise OSError("hidden")
        return original(self, method, key, seed, files)

    monkeypatch.setattr(Session, "sample", fail_once)
    report = experiment(tmp_path / "partial", model=Last())["staged"]
    assert report["totals"]["unscored"] == 1
    assert report["replayed"] == [False, True, True]
    assert report["trials"][0]["failures"] == {"api-many": "output_error"}


@pytest.mark.parametrize("kind", ["existing", "link", "overlap"])
def test_output_boundaries(tmp_path, kind):
    output = tmp_path / "new"
    model = Last()
    if kind == "existing":
        output.mkdir()
        (output / "README.md").write_text("handwritten")
    if kind == "link":
        output.symlink_to(tmp_path, target_is_directory=True)
        output = output / "child"
    archives = tmp_path if kind == "overlap" else tmp_path / "archives"
    with pytest.raises(ValueError):
        experiment(
            output, model=model, archives=archives, parent_cache=tmp_path / "cache"
        )
    assert model.requests == []
    if kind == "existing":
        assert (output / "README.md").read_text() == "handwritten"


def test_post_selection_failure_does_not_erase_valid_requests(tmp_path, monkeypatch):
    from proofreadme.generation import staged

    original = staged.reconstruct

    def broken(store, *args):
        if store.repository == "api-many":
            raise ValueError("hidden")
        return original(store, *args)

    monkeypatch.setattr(staged, "reconstruct", broken)
    model = Last()
    report = experiment(tmp_path / "broken", model=model)["staged"]
    assert report["totals"]["unscored"] == 3
    assert report["totals"]["model_calls"] == len(model.requests)
    assert report["totals"]["final_failures"] == 3


def test_phase6_archives_only_require_their_original_parent_cache(
    tmp_path, monkeypatch
):
    from tools import feature_experiment as exp

    seen = set()
    monkeypatch.setattr(exp, "checked", lambda *_: b"")
    monkeypatch.setattr(exp, "unpack", lambda *_: None)
    monkeypatch.setattr(exp.parent_poms, "read_pom", lambda _, p: seen.add(p.gav))
    exp.sources(tmp_path, tmp_path / "archives", tmp_path / "parents")
    assert seen == {
        f"org.springframework.boot:{artifact}:{version}"
        for artifact in ("spring-boot-starter-parent", "spring-boot-dependencies")
        for version in ("4.0.10", "4.2.0")
    }
