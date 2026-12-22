import shutil
from pathlib import Path

import pytest
from pydantic import ValidationError

from proofreadme.analysis import analyze
from proofreadme.analysis.evidence import EvidenceStore
from proofreadme.generation import generate

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def test_child_test_scope_survives_evidence_reload_and_rendering(tmp_path):
    root = shutil.copytree(FIXTURES / "analysis/reactor/source", tmp_path / "reactor")
    parent = root / "pom.xml"
    parent.write_text(
        parent.read_text()
        .replace("<properties>", "<properties><dep.scope>compile</dep.scope>")
        .replace("<dependency>", "<dependency><scope>${dep.scope}</scope>")
    )
    child = root / "api/pom.xml"
    child.write_text(
        child.read_text().replace(
            "<dependencies>",
            "<properties><dep.scope>test</dep.scope></properties><dependencies>",
        )
    )
    store = EvidenceStore.model_validate_json(analyze(root).model_dump_json())
    assert not store.unresolved
    assert {ref.version for ref in store.evidence if ref.extractor == "maven"} == {"2"}
    audit, files = generate(store)
    selected = {item.fact_id for item in audit.sections.architecture}
    assert {(f.module, f.relation) for f in store.facts if f.id in selected} == {
        ("api", "imports"),
        ("batch", "imports"),
        ("batch", "depends_on"),
    }
    readme = files["README.md"]
    assert "- `api` から `common` への Java import\n" in readme
    assert "- `batch` から `common` への Maven 依存 (compile)、Java import\n" in readme


def test_swapped_evidence_ids_with_valid_references():
    data = analyze(FIXTURES / "evaluation/api/source").model_dump()
    first, second = [f for f in data["facts"] if f["fact_type"] == "endpoint"]
    first["evidence_id"], second["evidence_id"] = (
        second["evidence_id"],
        first["evidence_id"],
    )
    with pytest.raises(ValidationError):
        EvidenceStore.model_validate(data)


@pytest.mark.parametrize("inventory", ["directories", "modules", "files"])
def test_duplicate_inventory_keys(inventory):
    data = analyze(FIXTURES / "analysis/reactor/source").model_dump()
    entries = data[inventory]
    entries.append(entries[0])
    with pytest.raises(ValidationError):
        EvidenceStore.model_validate(data)


def test_snapshot_format_even_without_evidence(tmp_path):
    data = analyze(tmp_path).model_dump()
    for malformed in ("a" * 63, "a" * 65, "A" * 64, "x" * 64):
        with pytest.raises(ValidationError):
            EvidenceStore.model_validate({**data, "snapshot": malformed})
