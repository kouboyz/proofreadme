"""Audit the fixed experiment against the XML declarations and earlier report."""

import json
from pathlib import Path

from tools.oss_pilot import summarize

BEFORE = Path("docs/experiments/phase6i")
AFTER = Path("docs/experiments/phase6j")
BOOT = "org.springframework.boot:"
# Hand-read from complete/pom.xml, starter-parent and dependencies. No imported
# BOM contents are available to prove a version for spring-batch-test.
PROJECTS = {
    "rest": (
        "rest-service-complete",
        "4.0.10",
        43,
        {
            (BOOT + "spring-boot-starter-webmvc:4.0.10", "compile", "production"),
            (BOOT + "spring-boot-starter-webmvc-test:4.0.10", "test", "test"),
        },
    ),
    "batch": (
        "batch-processing-complete",
        "4.2.0",
        46,
        {
            (BOOT + "spring-boot-starter-batch-jdbc:4.2.0", "compile", "production"),
            ("org.hsqldb:hsqldb:2.7.3", "runtime", "production"),
            (BOOT + "spring-boot-starter-test:4.2.0", "test", "test"),
        },
    ),
}


def test_fixed_comparison_and_maven_evidence():
    old, new = [
        json.loads((d / "comparison.json").read_bytes()) for d in (BEFORE, AFTER)
    ]
    assert new == {**old, "cases": new["cases"], "totals": new["totals"]}
    assert (
        new["totals"]
        == summarize(new["cases"])
        == {
            **old["totals"],
            "errors": [0, 39],
            "unchecked": 0,
            "extraction": [12, 13],
            "coverage": [4, 13],
            "COMPLETE": 0,
            "PARTIAL": 0,
            "REJECT": 5,
            "scored": 5,
            "unscored": 0,
        }
    )
    pins = json.loads(Path("proofreadme/parent_pins.json").read_text())
    assert {key for key in pins if key.startswith(BOOT)} == {
        f"{BOOT}{artifact}:{version}"
        for _, version, _, _ in PROJECTS.values()
        for artifact in ("spring-boot-starter-parent", "spring-boot-dependencies")
    }
    for a, b in zip(old["cases"], new["cases"], strict=True):
        name = a["key"]
        for field in (
            "key",
            "repo",
            "scope",
            "commit",
            "archive_sha256",
            "publication",
            "failure",
        ):
            assert a[field] == b[field]
        assert b["verification"]["issues"] == ["extraction_gap"]
        assert len(b["verification"]["attempts"]) == 2
        for attempt in b["verification"]["attempts"]:
            assert attempt["issues"] == ["extraction_gap"]
            assert attempt["syntax"] == {
                "markdownlint": "passed",
                "mermaid": "passed" if name == "guava" else "not_applicable",
            }
        before = (BEFORE / name / "README.md").read_text()
        badges = {
            svg.name: svg.read_bytes()
            for svg in (BEFORE / name / "badges").glob("*.svg")
        }
        if name in PROJECTS:
            badges["maven.svg"] = (BEFORE / "jsoup/badges/maven.svg").read_bytes()
        assert {
            svg.name: svg.read_bytes()
            for svg in (AFTER / name / "badges").glob("*.svg")
        } == badges
        if name not in PROJECTS:
            assert a == b
            assert (AFTER / name / "README.md").read_text() == before
            continue
        artifact, version, imports, dependencies = PROJECTS[name]
        analysis = b["analysis"]
        assert (
            analysis["source_snapshot"]
            == a["analysis"]["snapshot"]
            != analysis["snapshot"]
        )
        assert analysis["modules"] == ["."]
        assert analysis["facts"] == a["analysis"]["facts"] + 3 + len(dependencies)
        assert analysis["reasons"] == {
            "profiles_not_evaluated": 1,
            "unresolved_bom_import": imports,
            # 5 classified jars and 8 long literal artifact identifiers per ancestor.
            "unresolved_management": 13,
            **({"unresolved_dependency": 1} if name == "batch" else {}),
        }
        assert analysis["unresolved"] == sum(analysis["reasons"].values())
        (link,) = analysis["external_parents"]
        assert link["file"] == "pom.xml"
        chain = [
            BOOT + "spring-boot-" + n + ":" + version
            for n in ("starter-parent", "dependencies")
        ]
        assert [p["gav"] for p in link["chain"]] == chain
        for p in link["chain"]:
            assert p["sha256"] == pins[p["gav"]]
            aid = p["gav"].split(":")[1]
            assert (
                p["url"]
                == f"https://repo.maven.apache.org/maven2/org/springframework/boot/{aid}/{version}/{aid}-{version}.pom"
            )
        facts = analysis["maven_facts"]
        assert len(facts) == len(dependencies) + 3
        assert {(f["relation"], f["value"], f["scope"], f["usage"]) for f in facts} == {
            ("inherits_external", chain[0], None, "build"),
            ("maven_project", f"com.example:{artifact}:0.0.1-SNAPSHOT", None, "build"),
            ("java_release", "17", None, "build"),
            *(("declares_dependency", *row) for row in dependencies),
        }
        for fact in facts:
            assert fact["module"] == fact["subject"] == "."
            if fact["relation"] == "java_release":
                assert fact["file"] == "maven:" + chain[0]
                assert fact["symbol"] == "maven.compiler.release"
            else:
                assert fact["file"] == "pom.xml"
                assert fact["symbol"] == fact["value"].split(":")[1]
        # Only the displayed local Maven project enters the scoring denominator.
        for field in ("features", "extraction", "coverage"):
            assert b["evaluation"][field] == a["evaluation"][field]
        claims = b["evaluation"]["claims"]
        (extra,) = [f for f in claims if f["technology"] == "Maven"]
        assert extra["sections"] == ["badges", "tree"]
        assert extra["check"] == "supported"
        assert len(claims) == len(a["evaluation"]["claims"]) + 1
        project = next(f for f in facts if f["relation"] == "maven_project")
        assert all(extra[key] == project[key] for key in extra.keys() & project.keys())
        for row in a["evaluation"]["claims"]:
            (new_row,) = [c for c in claims if c["fact_id"] == row["fact_id"]]
            assert new_row == {**row, "evidence_id": new_row["evidence_id"]}
            assert new_row["evidence_id"] != row["evidence_id"]
        assert (AFTER / name / "README.md").read_text() == before.replace(
            "![Java](badges/java.svg)",
            "![Java](badges/java.svg)\n![Maven](badges/maven.svg)",
        ).replace("## ディレクトリ\n\n", "## ディレクトリ\n\n- `pom.xml`\n")
