from pathlib import Path

import pytest

from proofreadme.analysis.batch_store import analyze_flow
from tools.phase7_oss import compare, validate


def test_refuse_unpinned_archive(tmp_path):
    (tmp_path / "batch.tar.gz").write_bytes(b"invalid")
    with pytest.raises(ValueError, match="archive mismatch"):
        compare(tmp_path)


def test_synthetic_flow_is_not_the_pinned_sample():
    store, data = analyze_flow(Path("fixtures/phase7/batch/source"))
    assert len(data.facts) == 8
    with pytest.raises(ValueError, match="unexpected Batch evidence"):
        validate(store, data)


def test_one_scan_two_fixed_views():
    from tools.phase7_oss import views

    store, data = analyze_flow(Path("fixtures/phase7/batch/source"))
    result = views(store, data)
    assert "sample-data.csv" not in result["standard"]
    assert "sample-data.csv" in result["preview"]
    assert "people(first_name, last_name)" in result["preview"]
    assert result["preview_missing"] == []
    assert result == views(store, data)
