"""Apply one reviewed change per offline pytest run, only in a temporary copy."""

import argparse
import json
import os
import shutil
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
BINDING = "verification/binding.py"
VERIFY = "verification/__init__.py"
CHECKS = "verification/checks.py"
POLICY = "publication.py"
REJECT = """    if not checks.snapshotMatches or not checks.safetyPassed or "FAIL" in states:
        return "REJECT"
"""
PARTIAL = """    if "MISSING" in states or not checks.hasExecutedTests:
        return "PARTIAL"
"""
SUITE = (
    "verification",
    "publication",
    "publication_report",
    "maven_provenance",
    "metamorphic",
)


@dataclass(frozen=True)
class Change:
    name: str
    path: str
    old: str
    new: str
    equivalent: bool = False


CHANGES = [
    Change(
        "zero_tests", CHECKS, "(run.tests_run or 0) > 0", "(run.tests_run or 0) >= 0"
    ),
    Change(
        "single_test", CHECKS, "(run.tests_run or 0) > 0", "(run.tests_run or 0) > 1"
    ),
    Change(
        "positive_integer",
        CHECKS,
        "(run.tests_run or 0) > 0",
        "(run.tests_run or 0) >= 1",
        True,
    ),
    Change(
        "zero_in_report",
        "publication_report.py",
        "(f.command.tests_run or 0) > 0",
        "(f.command.tests_run or 0) >= 0",
    ),
    Change("scan_snapshot", BINDING, "or target.snapshot != snapshot.id", ""),
    Change(
        "source_commit",
        BINDING,
        "target != ctx.source",
        'target.model_copy(update={"commit": ctx.source.commit}) != ctx.source',
    ),
    Change(
        "run_commit",
        BINDING,
        "target == run.target",
        'target.model_copy(update={"commit": run.target.commit}) == run.target',
    ),
    Change("modules", BINDING, "or target.modules != store.modules", ""),
    Change(
        "run_module",
        BINDING,
        "executions == [(run.module, run.run_id)]",
        "[r for _, r in executions] == [run.run_id]",
    ),
    Change("trace", VERIFY, "or not trace(snapshot, store)", ""),
    Change("unsafe_input", VERIFY, "elif reasons & UNSAFE:", "elif False:"),
    Change(
        "sensitive_output",
        CHECKS,
        "if any(SENSITIVE.search(text) for text in files.values()):",
        "if False:",
    ),
    Change("reject_snapshot", POLICY, "not checks.snapshotMatches or ", ""),
    Change("reject_safety", POLICY, "not checks.safetyPassed or ", ""),
    Change("reject_fail", POLICY, ' or "FAIL" in states', ""),
    Change("priority", POLICY, REJECT + PARTIAL, PARTIAL + REJECT),
    *(
        Change(
            f"constant_{value}",
            POLICY,
            "    if not isinstance(data, dict):",
            f'    return "{value}"\n    if not isinstance(data, dict):',
        )
        for value in ("COMPLETE", "PARTIAL", "REJECT")
    ),
]


def classify(code, xml):
    try:
        cases = ET.fromstring(xml).findall(".//testcase")
    except ET.ParseError:
        return "unevaluated", "invalid_report"
    if not cases or any(
        case.find("error") is not None or case.find("skipped") is not None
        for case in cases
    ):
        return "unevaluated", "incomplete_suite"
    failed = [case for case in cases if case.find("failure") is not None]
    if code == 0 and not failed:
        return "passed", None
    if code == 1 and len(failed) == 1:
        case = failed[0]
        message = case.find("failure").get("message", "")
        if message.startswith(("assert ", "AssertionError")):
            return "detected", f"{case.get('classname')}.{case.get('name')}"
    return "unevaluated", "test_error"


def summarize(rows):
    totals = Counter(row["status"] for row in rows)
    return {
        "planned": len(rows),
        **{
            key: totals[key]
            for key in ("detected", "missed", "equivalent", "unevaluated")
        },
    }


def run(folder, tests):
    report = folder / "result.xml"
    try:
        process = subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                "-m",
                "pytest",
                "-x",
                "-q",
                "--junitxml=result.xml",
                *tests,
            ],
            cwd=folder,
            env={
                "PATH": os.defpath,
                "HOME": str(folder),
                "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
                "PYTHONDONTWRITEBYTECODE": "1",
            },
            timeout=90,
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return classify(process.returncode, report.read_bytes())
    except (OSError, subprocess.TimeoutExpired):
        return "unevaluated", "runner_error"


def trial(tests, change=None):
    """Never reuse code, bytecode, or test outputs across trials."""
    try:
        with TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            for name in ("proofreadme", "fixtures", "tests"):
                shutil.copytree(
                    ROOT / name,
                    folder / name,
                    ignore=shutil.ignore_patterns("__pycache__"),
                )
            shutil.copy(ROOT / "pyproject.toml", folder)
            if change is None:
                return run(folder, tests)
            path = folder / "proofreadme" / change.path
            original = path.read_text()
            if original.count(change.old) != 1 or change.old == change.new:
                return "unevaluated", "invalid_patch"
            path.write_text(original.replace(change.old, change.new))
            status, reason = run(folder, tests)
    except (OSError, UnicodeError):
        return "unevaluated", "copy_error"
    if change.equivalent:
        if status == "passed":
            return "equivalent", "integer_domain"
        return "unevaluated", "equivalence_not_confirmed"
    return ("missed", None) if status == "passed" else (status, reason)


def measure(original):
    names = SUITE if original else ("mutation_guards", *SUITE)
    tests = [f"tests/test_{name}.py" for name in names]
    rows = []
    green = trial(tests)[0] == "passed"
    for change in CHANGES:
        status, reason = (
            trial(tests, change) if green else ("unevaluated", "baseline_failed")
        )
        rows.append({"name": change.name, "status": status, "detail": reason})
    return {
        "tests": tests,
        "baseline_passed": green,
        "cases": rows,
        "totals": summarize(rows),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--original", action="store_true", help="exclude the new regression guards"
    )
    result = measure(parser.parse_args().original)
    print(json.dumps(result, sort_keys=True, indent=2))
    raise SystemExit(
        int(bool(result["totals"]["missed"] or result["totals"]["unevaluated"]))
    )
