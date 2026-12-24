import shutil
from pathlib import Path

import pytest

from proofreadme.analysis.batch_store import analyze_flow, verify_flow
from proofreadme.single import run

BATCH = Path("fixtures/phase7/batch")
SOURCE = BATCH / "source"


def test_exact_flow():
    store, data = analyze_flow(SOURCE)
    assert not data.unresolved
    assert {f.kind: (f.bean, f.values) for f in data.facts} == {
        "start": ("load", ["importNames"]),
        "chunk": ("importNames", ["3"]),
        "reader": ("csv", ["importNames"]),
        "processor": ("convert", ["importNames"]),
        "writer": ("database", ["importNames"]),
        "input": ("csv", ["sample-data.csv", "firstName", "lastName"]),
        "insert": ("database", ["people", "first_name", "last_name"]),
        "uppercase": ("convert", ["firstName", "lastName"]),
    }
    (step,) = [f for f in store.facts if f.relation == "declares_step_bean"]
    assert {f.step_id for f in data.facts if f.step_id} == {step.id}
    assert all(f.file.endswith(".java") and f.line > 0 for f in data.facts)
    assert "VALUES" not in data.model_dump_json()
    verify_flow(SOURCE, store, data)


@pytest.mark.parametrize(
    ("before", "after", "excluded"),
    [
        ('"sample-data.csv"', "path", "input"),
        (
            '"INSERT INTO people (first_name, last_name) VALUES (:firstName, :lastName)"',
            "query",
            "insert",
        ),
        ("new StepBuilder(repo)", "new other.StepBuilder(repo)", "chunk"),
        (".reader(csv)", ".reader(other)", "reader"),
        ("@Configuration", "@Configuration", "writer"),
    ],
)
def test_unresolved(tmp_path, before, after, excluded):
    repo = shutil.copytree(SOURCE, tmp_path / "repo")
    path = repo / "ImportConfig.java"
    text = path.read_text().replace(before, after)
    if excluded == "writer":
        text = (
            text.rstrip()[:-1]
            + "@Bean public JdbcBatchItemWriter<Name> second(){return null;} }"
        )
    path.write_text(text)
    _, data = analyze_flow(repo)
    assert excluded not in {f.kind for f in data.facts}
    assert data.unresolved or excluded == "chunk"
    assert "uppercase" in {f.kind for f in data.facts}


def test_partial_uppercase(tmp_path):
    repo = shutil.copytree(SOURCE, tmp_path / "repo")
    path = repo / "Capitalize.java"
    path.write_text(path.read_text().replace("lastName().toUpperCase()", "lastName()"))
    _, data = analyze_flow(repo)
    assert [f.values for f in data.facts if f.kind == "uppercase"] == [["firstName"]]


def test_detects_changed_source_and_audit(tmp_path):
    repo = shutil.copytree(SOURCE, tmp_path / "repo")
    store, data = analyze_flow(repo)
    changed = data.model_copy(deep=True)
    next(f for f in changed.facts if f.kind == "insert").values[0] = "orders"
    with pytest.raises(ValueError):
        verify_flow(repo, store, changed)
    path = repo / "ImportConfig.java"
    path.write_text(path.read_text().replace("people", "orders"))
    with pytest.raises(ValueError):
        verify_flow(repo, store, data)


def test_preview(tmp_path):
    out = tmp_path / "out"
    result = run(SOURCE, out, template=BATCH / "template.md")
    assert not result["missing"]
    text = (out / "README.md").read_text()
    assert all(
        s in text
        for s in (
            "sample-data.csv",
            "firstName",
            "lastName",
            "大文字",
            "people",
            "first_name",
            "last_name",
            "INSERT",
            "importNames",
            "3",
        )
    )
    assert "VALUES" not in text and "成功" not in text


def test_do_not_join_different_jobs(tmp_path):
    repo = shutil.copytree(SOURCE, tmp_path / "repo")
    path = repo / "ImportConfig.java"
    src = path.read_text().replace(".writer(database)", "")
    path.write_text(
        src.rstrip()[:-1]
        + """
    @Bean
    public Job second(JobRepository repo, Step publish) {
        return new JobBuilder(repo).start(publish).build();
    }
    @Bean
    public Step publish(JobRepository repo, JdbcBatchItemWriter<Name> database) {
        return new StepBuilder(repo).<Name,Name>chunk(3).writer(database).build();
    }
}
"""
    )
    store, data = analyze_flow(repo)
    assert {"input", "insert"} <= {f.kind for f in data.facts}
    assert len({f.step_id for f in data.facts if f.kind in {"reader", "writer"}}) == 2
    from proofreadme.generation.flow import passages

    assert passages(store, data) == {}
    assert run(repo, tmp_path / "out", template=BATCH / "template.md")["missing"] == [
        3,
        5,
        7,
    ]


@pytest.mark.parametrize("other", ["src/test/java", "other"])
def test_no_binding_outside_module_and_usage(tmp_path, other):
    repo = shutil.copytree(SOURCE, tmp_path / "repo")
    target = repo / other
    target.mkdir(parents=True)
    if other == "other":
        (target / "pom.xml").write_text(
            "<project><groupId>x</groupId><artifactId>other</artifactId><version>1</version></project>"
        )
    (repo / "Capitalize.java").rename(target / "Capitalize.java")
    _store, data = analyze_flow(repo)
    assert "uppercase" not in {f.kind for f in data.facts}
    assert "processor" not in {f.kind for f in data.facts}


def test_reject_rehashed_tamper():
    from proofreadme.analysis.batch_store import identity

    store, data = analyze_flow(SOURCE)
    writer = next(f for f in data.facts if f.kind == "writer")
    writer.bean = "csv"
    writer.id = identity(store.snapshot, writer.model_dump(exclude={"id"}))
    with pytest.raises(ValueError):
        verify_flow(SOURCE, store, data)


def test_preview_audit_cannot_redirect_writer(tmp_path):
    import json

    from proofreadme.generation.flow import verify_slots

    directory = tmp_path / "preview"
    run(SOURCE, directory, template=BATCH / "template.md")
    store, data = analyze_flow(SOURCE)
    slots = json.loads((directory / "audit.json").read_bytes())["slots"]
    verify_slots(store, data, slots)
    slots[-1]["evidence"] = slots[1]["evidence"]
    with pytest.raises(ValueError):
        verify_slots(store, data, slots)
