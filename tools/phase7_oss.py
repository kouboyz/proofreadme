"""Compare the two fixed views on one pre-downloaded Spring Batch sample."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

from proofreadme.analysis.batch_store import analyze_flow, verify_flow
from proofreadme.generation import generate_baseline, json_text
from proofreadme.generation.flow import passages, verify_slots
from proofreadme.generation.templates import custom, plan
from tools.oss_sources import DATA, PINS, checked, unpack

ROOT = DATA.parents[1]
JAVA = "src/main/java/com/example/batchprocessing/"
CONFIG = JAVA + "BatchConfiguration.java"
PROCESSOR = JAVA + "PersonItemProcessor.java"
EXPECTED = {
    "start": (CONFIG, 54, "importUserJob", ["step1"]),
    "chunk": (CONFIG, 62, "step1", ["3"]),
    "reader": (CONFIG, 64, "reader", ["step1"]),
    "processor": (CONFIG, 65, "processor", ["step1"]),
    "writer": (CONFIG, 66, "writer", ["step1"]),
    "input": (CONFIG, 27, "reader", ["sample-data.csv", "firstName", "lastName"]),
    "uppercase": (PROCESSOR, 14, "processor", ["firstName", "lastName"]),
    "insert": (CONFIG, 42, "writer", ["people", "first_name", "last_name"]),
}


def validate(store, data):
    rows = {r.kind: (r.file, r.line, r.bean, r.values) for r in data.facts}
    if len(data.facts) != len(EXPECTED) or rows != EXPECTED or data.unresolved:
        raise ValueError("unexpected Batch evidence")
    ids = {f.id: (f.relation, f.object) for f in store.facts}
    for row in data.facts:
        if row.kind in {"start", "chunk", "reader", "processor", "writer"} and ids.get(
            row.step_id
        ) != ("declares_step_bean", "step1"):
            raise ValueError("unexpected Step")
        if row.kind == "start" and ids.get(row.job_id) != (
            "declares_job_bean",
            "importUserJob",
        ):
            raise ValueError("unexpected Job")


def views(store, data):
    audit, standard = generate_baseline(store)
    layout = plan(ROOT / "fixtures/phase7/batch/template.md")
    preview, custom_files = custom(store, audit, layout, passages(store, data))
    verify_slots(store, data, [slot.model_dump() for slot in preview.slots])
    return {
        "standard": standard["README.md"],
        "standard_missing": audit.missing,
        "preview": custom_files["README.md"],
        "preview_missing": preview.missing,
    }


def compare(archives: Path):
    archive = checked(archives, "batch")
    pin = PINS["batch"]
    with TemporaryDirectory() as directory:
        root = Path(directory).resolve()
        unpack(archive, pin.prefix, root)
        store, data = analyze_flow(root)
        verify_flow(root, store, data)
    validate(store, data)
    result = views(store, data)
    previous = (ROOT / "docs/experiments/phase6h/batch/README.md").read_text()
    if result["standard"] != previous.replace("# `batch`\n", "# `local`\n", 1):
        raise ValueError("changed fixed README")
    if result["preview_missing"] or any(
        value not in result["preview"]
        for value in (
            "sample-data.csv",
            "firstName",
            "lastName",
            "大文字",
            "people(first_name, last_name)",
            "INSERT",
            "チャンクサイズは3",
        )
    ):
        raise ValueError("missing Batch description")
    return {
        **result,
        "commit": pin.commit,
        "unresolved": [item.model_dump() for item in store.unresolved],
        "batch": data.model_dump(),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archives", type=Path, required=True)
    print(json_text(compare(parser.parse_args().archives)), end="")
