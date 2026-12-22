import shutil
from pathlib import Path

from proofreadme.analysis_report import evaluate_analysis

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def test_hand_counted_analysis_contract():
    report = evaluate_analysis(FIXTURES)
    expected = {
        "api": (6, 0, 2, 2),
        "batch": (3, 0, 1, 1),
        "library": (1, 0, 1, 1),
        "mixed": (39, 1, 5, 6),
        "overall": (49, 1, 9, 10),
    }
    assert len(report["cases"]) == 5
    assert report["overall"]["scored"] == 5
    for kind, (tp, fn, covered, required) in expected.items():
        scores = report["overall"] if kind == "overall" else report["by_kind"][kind]
        assert scores["tp"] == tp
        assert scores["fp"] == scores["unresolved"] == 0
        assert scores["fn"] == fn
        assert scores["precision"]["rate"] == 1
        assert scores["recall"]["rate"] == tp / (tp + fn)
        assert scores["f1"]["rate"] == 2 * tp / (2 * tp + fn)
        assert scores["coverage"]["rate"] == covered / required
        assert scores["traceability"] == {"numerator": tp, "denominator": tp, "rate": 1}
    mixed = next(row for row in report["cases"] if row["case_id"] == "mixed")
    assert mixed["false_negatives"] == ["export-entries"]
    assert mixed["missing"] == ["export"]


def test_no_answers_or_sources(tmp_path):
    data = shutil.copytree(FIXTURES, tmp_path / "fixtures")
    (data / "analysis/api.json").unlink()
    (data / "evaluation/library/source").rename(tmp_path / "removed")
    report = evaluate_analysis(data)
    assert len(report["cases"]) == 5
    assert report["overall"]["unscored"] == 2
    assert report["by_kind"]["library"]["precision"]["rate"] is None
    assert report["by_kind"]["api"]["recall"]["rate"] is None


def test_mismatches_zeros_and_bad_locations():
    from proofreadme.analysis import extract
    from proofreadme.analysis.scanner import scan
    from proofreadme.analysis_report import Gold, score_analysis
    from proofreadme.report import load

    gold = load(FIXTURES / "analysis/api.json", Gold)
    snapshot = scan(FIXTURES / "evaluation/api/source")
    store = extract(snapshot)
    claimed = next(f for f in store.facts if f.object == "GET /entries")
    ref = next(e for e in store.evidence if e.id == claimed.evidence_id)
    claimed.object = "POST /entries"
    result = score_analysis(gold, store, snapshot)
    assert (result["tp"], result["fp"], result["fn"]) == (5, 1, 1)
    assert result["missing"] == ["list"]
    assert result["false_positives"] == [claimed.id]
    assert result["false_negatives"] == ["list-entries"]
    assert result["traceability"]["rate"] == 1
    claimed.object = "GET /entries"
    ref.line = 1
    result = score_analysis(gold, store, snapshot)
    assert result["traceability"]["rate"] == 5 / 6
    assert result["f1"]["rate"] == 5 / 6
    ref.symbol = "jakarta"
    assert score_analysis(gold, store, snapshot)["fp"] == 1
    store.facts = []
    result = score_analysis(gold, store, snapshot)
    assert result["recall"]["rate"] == result["f1"]["rate"] == 0
    assert result["precision"]["rate"] is result["traceability"]["rate"] is None
    empty = score_analysis(Gold(required_features=[], facts=[]), store, snapshot)
    for k in ("precision", "recall", "f1", "coverage", "traceability"):
        assert empty[k]["rate"] is None


def test_unresolved_is_scored(tmp_path):
    data = shutil.copytree(FIXTURES, tmp_path / "fixtures")
    (data / "evaluation/api/source/pom.xml").write_text("<project>")
    report = evaluate_analysis(data)
    assert report["overall"]["unresolved"] == 1
    assert report["by_kind"]["api"]["fn"] == 3
    assert report["overall"]["scored"] == 5


def test_comment_is_not_a_declaration_and_technology_is_checked(tmp_path):
    from proofreadme.analysis import extract
    from proofreadme.analysis.scanner import scan
    from proofreadme.analysis_report import Gold, score_analysis
    from proofreadme.report import load

    root = shutil.copytree(FIXTURES / "evaluation/api/source", tmp_path / "copy")
    gold = load(FIXTURES / "analysis/api.json", Gold)
    java = root / "Entries.java"
    java.write_text("// get now\n" + java.read_text())
    snapshot = scan(root)
    store = extract(snapshot)
    ref = next(e for e in store.evidence if e.symbol == "get")
    actual = ref.line
    assert score_analysis(gold, store, snapshot)["tp"] == 6
    for line in (1, None):
        ref.line = line
        result = score_analysis(gold, store, snapshot)
        assert result["traceability"]["rate"] == 5 / 6
        assert result["tp"] == 5
    ref.line = actual
    ref.technology = "Kafka"
    assert score_analysis(gold, store, snapshot)["false_negatives"] == ["get-entry"]
