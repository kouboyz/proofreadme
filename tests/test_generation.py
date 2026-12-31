import json
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from proofreadme.analysis import analyze
from proofreadme.analysis.evidence import EvidenceStore

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
REACTOR = FIXTURES / "analysis/reactor/source"


def invoke(*args):
    return subprocess.run(
        [sys.executable, "-m", "proofreadme", *args], capture_output=True, check=False
    )


@pytest.mark.parametrize(
    "change", ["fact", "line", "snapshot", "repository", "argv", "technology"]
)
def test_id_content_mismatch(change):
    data = analyze(REACTOR).model_dump()
    if change == "fact":
        data["facts"][0]["object"] = "hiddenValue"
    elif change == "line":
        data["evidence"][0]["line"] = 999
    elif change == "technology":
        data["evidence"][0]["technology"] = "hiddenValue"
    elif change == "argv":
        next(f for f in data["facts"] if f["command"])["command"]["argv"].append(
            "clean"
        )
    else:
        data[change] = "a" * 64
    with pytest.raises(ValidationError):
        EvidenceStore.model_validate_json(json.dumps(data))


def test_hand_counted_generation(tmp_path):
    from proofreadme.generation_report import evaluate_generation

    result = evaluate_generation(FIXTURES, samples_dir=tmp_path)
    cases = {r["case_id"]: r for r in result["cases"]}
    counts = {
        "api": (5, 2),
        "batch": (2, 1),
        "library": (1, 1),
        "mixed": (7, 1),
        "reactor": (14, 4),
    }
    assert cases.keys() == counts.keys()
    for name, (size, covered) in counts.items():
        row = cases[name]
        assert row["status"] == "scored"
        assert row["findings"] == []
        assert row["errors"] == {"numerator": 0, "denominator": size, "rate": 0}
        assert row["traceability"] == {
            "numerator": size,
            "denominator": size,
            "rate": 1,
        }
        assert row["inclusion"] == {
            "numerator": covered,
            "denominator": covered,
            "rate": 1,
        }
        assert row["missing_generation"] == []
        assert row["missing_analysis"] == (["export"] if name == "mixed" else [])
        root = tmp_path / name
        text = (root / "README.md").read_text()
        assert [line[3:] for line in text.splitlines() if line.startswith("## ")] == [
            "主要技術",
            "概要",
            "主要機能",
            "ディレクトリ",
            "アーキテクチャ",
            "ビルド",
            "テスト",
        ]
        assert all(
            s not in text
            for s in [
                "Kafka",
                "Fixture",
                "MoneyCheck",
                "CSV",
                "毎晩",
                "https://",
                "JDK 21",
            ]
        )
        audit = json.loads((root / "audit.json").read_text())
        evidence = json.loads((root / "evidence.json").read_text())
        refs = {f["id"]: f["evidence_id"] for f in evidence["facts"]}
        selected = set()
        for entries in audit["sections"].values():
            for item in entries:
                assert refs[item["fact_id"]] == item["evidence_id"]
                selected.add(item["fact_id"])
        assert len(selected) == size
        assert set(refs) - selected <= {
            e["fact_id"] for e in audit["excluded"] if e["reason"]
        }
        for svg in (root / "badges").glob("*.svg"):
            assert f"badges/{svg.name}" in text
            assert "<script" not in svg.read_text()
    overall = result["overall"]
    assert overall["scored"] == overall["planned"] == 5
    assert overall["errors"]["denominator"] == 29
    assert overall["coverage"] == {"numerator": 9, "denominator": 10, "rate": 0.9}
    assert result["by_kind"]["mixed"]["coverage"]["rate"] == 5 / 6

    def read(name):
        return (tmp_path / name / "README.md").read_text()

    assert "`GET /entries`" in read("api") and "`GET /entries/{id}`" in read("api")
    assert "exportEntries" in read("batch") and "writeCsv" in read("batch")
    assert "mvn" not in read("batch") and "未確認" in read("batch")
    assert "money.Money" in read("library")
    assert "`mvn -B package`" in read("mixed") and "Maven 依存" not in read("mixed")
    reactor = read("reactor")
    for token in (
        "GET /accounts/{id}",
        "checkAccount",
        "reconcileAccounts",
        "demo.core.Account",
        "Maven 依存",
        "Java import",
        "`mvn -B verify`",
        "3件",
        "ledger-web-1.2.0.jar",
    ):
        assert token in reactor
    assert reactor.count("-->") == 2
    assert "実行環境は未確認" in reactor


def test_cli_reproducible_and_preserves_handwritten_readme(tmp_path):
    source = tmp_path / "store.json"
    source.write_text(analyze(REACTOR, "ledger").model_dump_json())
    args = ["generate", "--evidence", source, "--output-dir"]
    a, b = tmp_path / "a", tmp_path / "b"
    assert invoke(*args, a).returncode == 0
    data = json.loads(source.read_text())
    for key in ("files", "facts", "evidence", "modules", "directories"):
        data[key].reverse()
    source.write_text(json.dumps(data))
    assert invoke(*args, b).returncode == 0
    for path in a.rglob("*"):
        if path.is_file():
            assert path.read_bytes() == (b / path.relative_to(a)).read_bytes()
    original = a / "README.md"
    original.write_text("handwritten")
    assert invoke(*args, a).returncode == 2
    assert original.read_text() == "handwritten"
    data["facts"][0]["object"] = "hiddenValue"
    source.write_text(json.dumps(data))
    response = invoke(*args, tmp_path / "c")
    assert (
        response.returncode == 2
        and b"hiddenValue" not in response.stderr + response.stdout
    )


def test_report_bytes_and_missing_output(tmp_path):
    args = ["evaluate-generation"]
    first = invoke(*args, "--samples-dir", tmp_path)
    assert first.returncode == 0 and first.stdout == invoke(*args).stdout
    saved = [*args, "--from-dir", tmp_path]
    assert first.stdout == invoke(*saved).stdout
    (tmp_path / "api/README.md").unlink()
    with (tmp_path / "mixed/README.md").open("a") as stream:
        stream.write("hiddenValue")
    output = invoke(*saved)
    assert (
        output.returncode == 1 and b"hiddenValue" not in output.stdout + output.stderr
    )
    report = json.loads(output.stdout)
    assert report["overall"]["failures"] == {"missing_output": 1, "render_mismatch": 1}
    assert report["overall"]["scored"] == 3
    assert report["by_kind"]["api"]["coverage"]["rate"] is None
    assert len(report["cases"]) == 5


def test_example_and_direction():
    from proofreadme.generation import generate

    _, files = generate(analyze(REACTOR, "reactor"))
    for name, content in files.items():
        # The published example lives outside the repository it describes.
        # Only relocate links into the input tree. The badge paths stay local.
        if name == "README.md":
            content = content.replace(
                "](./", "](../../../fixtures/analysis/reactor/source/"
            )
        assert (
            FIXTURES.parent / "docs/examples/reactor" / name
        ).read_bytes() == content.encode()
    text = files["README.md"]
    for index, module in enumerate(("api", "batch")):
        assert (
            f'm{index}["{module}"] -->|"Maven 依存 (compile) / Java import"| m2["common"]'
            in text
        )
        assert (
            f"`{module}` から `common` への Maven 依存 (compile)、Java import" in text
        )
    assert "mvn -B verify" not in text and "3件" not in text
    assert "mvn package" in text and "mvn -pl api -am test" in text
    assert text.count("設定上の手順（実行未確認）") == 2


def test_long_overview_wraps_between_complete_code_spans(tmp_path):
    from proofreadme.generation import generate

    (tmp_path / "Bookings.java").write_text(
        """import jakarta.ws.rs.*;
        @Path("/reservations") public interface Bookings {
            @DELETE @Path("/{id}") void cancel();
            @DELETE @Path("/{id}/guests/{guestId}") void removeGuest();
        }"""
    )
    audit, files = generate(analyze(tmp_path))
    assert audit.sections.overview == audit.sections.features[:2]
    body = files["README.md"].split("## 概要\n\n")[1].split("\n\n")[0]
    assert all(len(line) <= 80 for line in body.splitlines())
    assert all(line.count("`") % 2 == 0 for line in body.splitlines())
    assert body.replace("\n", " ") == (
        "`DELETE /reservations/{id}` と `DELETE /reservations/{id}/guests/{guestId}`"
        " の HTTP マッピングを宣言しています。"
    )


def test_overview_qualifies_public_types_only_for_in_scope_collisions(tmp_path):
    from proofreadme.generation import generate, render

    def add_type(module, usage):
        path = tmp_path / module / "src" / usage / "java" / "Item.java"
        path.parent.mkdir(parents=True)
        path.write_text("package shared; public class Item {}")

    add_type("sales", "main")
    add_type("support", "test")
    _, files = generate(analyze(tmp_path))
    assert (
        "## 概要\n\n公開クラス `shared.Item` を定義しています。" in files["README.md"]
    )

    add_type("support", "main")
    store = analyze(tmp_path)
    audit, _ = generate(store)
    audit.sections.overview = audit.sections.features[:1]
    text = render(store, audit)["README.md"]
    assert "## 概要\n\n`sales` で公開クラス `shared.Item` を定義しています。" in text


def test_cli_preserves_bundle_with_case_alias(tmp_path):
    directory = tmp_path / "out"
    alias = tmp_path / "OUT"
    directory.mkdir()
    if not alias.exists():
        alias.symlink_to(directory, target_is_directory=True)
    assert invoke("evaluate-generation", "--samples-dir", directory).returncode == 0
    audit = directory / "api/audit.json"
    before = audit.read_bytes()
    result = invoke(
        "evaluate-generation",
        "--from-dir",
        directory,
        "--output",
        alias / "api/audit.json",
    )
    assert result.returncode == 2 and audit.read_bytes() == before
