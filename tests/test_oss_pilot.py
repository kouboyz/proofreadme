"""The pilot's unit tests never read archives, repositories or the network."""

import json

from tools.oss_pilot import failure, summarize
from tools.oss_sources import DATA, PINS


def test_fixed_denominator_including_missing_inputs():
    gold = json.loads((DATA / "features.json").read_bytes())
    assert {k: len(v) for k, v in gold.items()} == {
        "rest": 1,
        "batch": 2,
        "json": 3,
        "jsoup": 3,
        "guava": 4,
    }
    rows = [failure(key, "missing_archive") for key in PINS]
    assert all(
        row["publication"]["input"] is None and row["sections"] is None for row in rows
    )
    assert summarize(rows) == {
        "planned": 5,
        "scored": 0,
        "unscored": 5,
        "REJECT": 5,
        "PARTIAL": 0,
        "COMPLETE": 0,
        "errors": [0, 0],
        "coverage": [0, 0],
        "unchecked": 0,
    }


def test_production_scope_and_location_are_independent(tmp_path):
    from tools.oss_reference import Reference

    folder = tmp_path / "lib"
    (folder / "benchmark").mkdir(parents=True)
    (folder / "benchmark/Example.java").write_text(
        "package demo;\n// public class Example {}\npublic class Example {}"
    )
    (
        folder / "pom.xml"
    ).write_text("""<project><build><plugins><plugin><executions><execution>
        <goals><goal>add-test-source</goal></goals>
        <configuration><sources><source>benchmark</source></sources></configuration>
        </execution></executions></plugin></plugins></build></project>""")
    reference = Reference(tmp_path)
    assert reference.test_source("lib/benchmark/Example.java")
    assert not reference.test_source("lib/src/com/Example.java")
    assert not reference.declaration(
        "lib/benchmark/Example.java", 2, "demo.Example", "class"
    )
    assert not reference.declaration(
        "lib/benchmark/Example.java", 3, "other.Example", "class"
    )
    assert reference.declaration(
        "lib/benchmark/Example.java", 3, "demo.Example", "class"
    )


def test_management_does_not_establish_an_edge(tmp_path):
    from tools.oss_reference import Reference

    (tmp_path / "pom.xml").write_text("""<project><dependencyManagement><dependencies>
        <dependency><groupId>a</groupId><artifactId>x</artifactId></dependency>
        </dependencies></dependencyManagement></project>""")
    (tmp_path / "x").mkdir()
    (tmp_path / "x/pom.xml").write_text(
        "<project><groupId>a</groupId><artifactId>x</artifactId></project>"
    )
    assert not Reference(tmp_path).direct("pom.xml", "x", "compile")


def test_real_pipeline_on_local_synthetic_example(tmp_path, syntax, monkeypatch):
    from tools import oss_reference
    from tools.oss_pilot import measure

    source = tmp_path / "input"
    source.mkdir()
    name = "src/main/java/demo/Widget.java"
    path = source / name
    path.parent.mkdir(parents=True)
    path.write_text("package demo;\npublic class Widget {}")
    groups = {"json": [["widget", "java_type", "demo.Widget", name, 2]]}
    (tmp_path / "features.json").write_text(json.dumps(groups))
    monkeypatch.setattr(oss_reference, "DATA", tmp_path)
    row, _ = measure(source, "json", (1, path.stat().st_size), tmp_path / "output")
    assert row["publication"]["decision"] == "PARTIAL"
    assert not row["publication"]["input"]["hasExecutedTests"]
    assert row["evaluation"]["errors"] == [0, 1]
    assert row["evaluation"]["coverage"] == [1, 1]
    assert row["sections"]["test"]["policy"] == "MISSING"
    assert len(syntax) == 1

    path.write_text("package demo;\npublic class Changed {}")
    row, _ = measure(source, "json", (1, path.stat().st_size), tmp_path / "other")
    assert row["failure"] == "reference_error" and row["evaluation"] is None


def test_missing_and_tampered_archives_remain_in_report(tmp_path):
    from tools.oss_pilot import pilot

    archives = tmp_path / "input"
    archives.mkdir()
    (archives / "guava.tar.gz").write_bytes(b"not an archive")
    output = tmp_path / "results"
    totals = pilot(archives, output)
    assert totals["planned"] == totals["REJECT"] == totals["unscored"] == 5
    data = json.loads((output / "comparison.json").read_bytes())
    assert all(row["failure"] == "archive_error" for row in data["cases"])
    assert data["execution"] is None


def test_frozen_pilot_rejects_all_without_hiding_missing_capabilities():
    from collections import Counter
    from pathlib import Path

    folder = Path("docs/experiments/phase6d")
    report = json.loads((folder / "comparison.json").read_bytes())
    metrics = json.loads((folder / "metrics.json").read_bytes())
    expected = {
        "rest": (5, 1, [0, 3], [1, 1]),
        "batch": (5, 3, [0, 5], [0, 2]),
        "json": (81, 7, [0, 6], [1, 3]),
        "jsoup": (163, 13, [0, 6], [1, 3]),
        "guava": (3063, 47, [7, 16], [0, 4]),
    }
    assert (
        report["totals"]
        == summarize(report["cases"])
        == {
            "planned": 5,
            "scored": 5,
            "unscored": 0,
            "COMPLETE": 0,
            "PARTIAL": 0,
            "REJECT": 5,
            "errors": [7, 36],
            "coverage": [3, 13],
            "unchecked": 0,
        }
    )
    assert report["execution"] is None
    assert [row["key"] for row in report["cases"]] == list(PINS)
    reasons = Counter()
    for row in report["cases"]:
        key = row["key"]
        analysis, evaluation = row["analysis"], row["evaluation"]
        assert (
            analysis["facts"],
            sum(analysis["reasons"].values()),
            evaluation["errors"],
            evaluation["coverage"],
        ) == expected[key]
        assert row["commit"] == PINS[key].commit and row["scope"] == PINS[key].scope
        assert row["archive_sha256"] == PINS[key].archive_sha256
        assert not row["publication"]["input"]["hasExecutedTests"]
        assert row["publication"]["decision"] == "REJECT" and not row["failure"]
        inspected = key in ("rest", "batch")
        assert row["verification"]["issues"] == (
            ["extraction_gap"] if inspected else ["unsafe_input"]
        )
        assert len(row["sections"]) == 7
        assert len(evaluation["claims"]) == evaluation["errors"][1]
        for name, section in row["sections"].items():
            assert section["generated"] == sum(
                name in item["sections"] for item in evaluation["claims"]
            )
            if name in {"build", "test"}:
                assert section["generated"] == 0
            status = "PASS" if section["generated"] else "MISSING"
            assert section["policy"] == (status if inspected else "FAIL")
        reasons.update(evaluation["features"].values())
        assert evaluation["readability"]["naturalness"] is None
        assert metrics[key]["analysis_ns"] > 0 and metrics[key]["peak_rss_bytes"] > 0
        readme = (folder / key / "README.md").read_text()
        assert readme.count("\n## ") == 7 and "テストの実行実績は未確認です。" in readme
        assert "成果物を伴うビルド手順は未確認です。" in readme
    assert reasons == {
        "covered": 3,
        "missing_analysis": 4,
        "wrong_usage": 3,
        "missing_selection": 3,
    }


def test_distinguish_two_destinations_with_same_group_and_artifact(tmp_path):
    from tools.oss_reference import Reference

    for name, version in [("core", "1-jre"), ("android/core", "1-android")]:
        module = tmp_path / name
        module.mkdir(parents=True)
        (
            module / "pom.xml"
        ).write_text(f"""<project><parent><groupId>a</groupId><version>{version}</version></parent>
           <artifactId>core</artifactId></project>""")
    (tmp_path / "pom.xml").write_text("""<project><version>1-jre</version>
        <dependencies><dependency><groupId>a</groupId><artifactId>core</artifactId>
        <version>${project.version}</version></dependency></dependencies></project>""")
    reference = Reference(tmp_path)
    assert reference.direct("pom.xml", "core", "compile")
    assert not reference.direct("pom.xml", "android/core", "compile")


def test_named_batch_bean_anchor_allows_only_its_own_declaration(tmp_path, monkeypatch):
    from tools import oss_reference

    name = "Config.java"
    groups = []
    lines = [
        "package demo;",
        "import org.springframework.context.annotation.Bean;",
        "import org.springframework.batch.core.job.Job;",
        "import org.springframework.batch.core.step.Step;",
        "public class Config {",
    ]
    for kind in ("job", "step"):
        method = "load" + kind.title()
        groups.append([method, kind, method, name, len(lines) + 2])
        lines.extend(
            [
                "@Bean",
                f"public {kind.title()} {method}() {{",
                f'return new {kind.title()}Builder("{method}", repo).build();',
                "}",
            ]
        )
    (tmp_path / name).write_text("\n".join([*lines, "}"]))
    (tmp_path / "features.json").write_text(json.dumps({"batch": groups}))
    monkeypatch.setattr(oss_reference, "DATA", tmp_path)
    reference = oss_reference.Reference(tmp_path)
    verified = reference.required("batch")
    for _, kind, value, path, line in groups:
        item = {
            "file": path,
            "line": line + 1,
            "module": ".",
            "sections": ["features"],
            "value": value,
            "subject": "demo.Config",
            "relation": "defines_" + kind,
            "technology": "Spring Batch",
        }
        assert reference.check(item, verified) == "supported"
        assert reference.check({**item, "line": line + 4}, verified) != "supported"
        assert reference.check({**item, "value": "other"}, verified) != "supported"


def test_maven_test_source_fix_compared_to_same_five_pinned_cases():
    from pathlib import Path

    before, after = [
        json.loads(Path("docs/experiments", phase, "comparison.json").read_bytes())
        for phase in ("phase6d", "phase6e")
    ]
    assert (
        after["totals"]
        == summarize(after["cases"])
        == {
            **before["totals"],
            "errors": [0, 34],
        }
    )
    assert after["execution"] is None
    assert [case["key"] for case in after["cases"]] == list(PINS)
    for old, new in zip(before["cases"], after["cases"], strict=True):
        if new["key"] != "guava":
            assert new == old
            continue
        # All pins, snapshot, analysis statistics, checks and verdict must stay fixed.
        assert new == {
            **old,
            "evaluation": new["evaluation"],
            "sections": new["sections"],
        }
        previous, current = old["evaluation"], new["evaluation"]
        assert previous["errors"] == [7, 16] and current["errors"] == [0, 14]
        assert previous["features"] == current["features"]
        assert current["coverage"] == [0, 4]
        assert new["sections"]["features"]["generated"] == 5
        assert new["sections"]["architecture"]["generated"] == 3
        assert len(current["claims"]) == 14
        assert all(
            c["check"] == "supported" and "/benchmark/" not in c["file"]
            for c in current["claims"]
        )

        def maven_edges(evaluation):
            return [c for c in evaluation["claims"] if c["relation"] == "depends_on"]

        assert len(maven_edges(current)) == 3
        assert maven_edges(current) == maven_edges(previous)


def test_maven_production_roots_change_recognition_without_changing_pilot_rules():
    from pathlib import Path

    before, after = [
        json.loads(Path("docs/experiments", phase, "comparison.json").read_bytes())
        for phase in ("phase6e", "phase6f-with-android")
    ]
    assert after == {**before, "cases": after["cases"]}
    assert after["totals"] == summarize(after["cases"])
    assert [row["key"] for row in after["cases"]] == list(PINS)
    for old, new in zip(before["cases"], after["cases"], strict=True):
        if new["key"] != "guava":
            assert new == old
            continue
        # Same archive, snapshot, scope, seven sections, verification and decision.
        assert new == {
            **old,
            "analysis": new["analysis"],
            "evaluation": new["evaluation"],
        }
        assert new["analysis"] == {
            **old["analysis"],
            "facts": 2464,
            "unresolved": 3914,
            "reasons": {**old["analysis"]["reasons"], "ambiguous_import": 3867},
        }
        previous, current = old["evaluation"], new["evaluation"]
        for name in ("collection", "cache", "concurrency"):
            assert previous["features"][name] == "wrong_usage"
            assert current["features"][name] == "missing_selection"
        assert current["features"]["precondition"] == "missing_analysis"
        assert current["coverage"] == [0, 4] and current["errors"] == [0, 14]
        assert all(
            c["check"] == "supported" and "/benchmark/" not in c["file"]
            for c in current["claims"]
        )
        features = [c for c in current["claims"] if "features" in c["sections"]]
        assert len(features) == 5
        assert all(c["file"].startswith("android/guava/src/") for c in features)
        edges = [
            [c for c in row["claims"] if "architecture" in c["sections"]]
            for row in (previous, current)
        ]
        assert edges[0] == edges[1] and len(edges[1]) == 3


def test_android_java_exclusion_keeps_the_pinned_inputs_and_unchecked_claims_visible():
    from pathlib import Path

    before, after = [
        json.loads(Path("docs/experiments", phase, "comparison.json").read_bytes())
        for phase in ("phase6f-with-android", "phase6f")
    ]
    assert after == {
        **before,
        "cases": after["cases"],
        "totals": {**before["totals"], "unchecked": 2},
    }
    assert after["totals"] == summarize(after["cases"])
    for old, new in zip(before["cases"], after["cases"], strict=True):
        if old["key"] != "guava":
            assert new == old
            continue
        assert new == {
            **old,
            "analysis": new["analysis"],
            "evaluation": new["evaluation"],
            "sections": {
                **old["sections"],
                "architecture": {**old["sections"]["architecture"], "generated": 5},
            },
        }
        assert new["analysis"] == {
            **old["analysis"],
            "facts": 2384,
            "unresolved": 351,
            "reasons": {
                **old["analysis"]["reasons"],
                "ambiguous_import": 310,
                "invalid_java": 7,
            },
        }
        evaluation = new["evaluation"]
        assert evaluation["features"] == old["evaluation"]["features"]
        assert evaluation["errors"] == [0, 14] and evaluation["unchecked"] == 2
        claims = evaluation["claims"]
        assert len(claims) == 16 and all("/benchmark/" not in c["file"] for c in claims)
        assert not any(
            c["file"].startswith("android/") and c["file"].endswith(".java")
            for c in claims
        )
        features = [c for c in claims if "features" in c["sections"]]
        assert len(features) == 5 and all(
            c["file"].startswith("guava/src/") for c in features
        )
        assert {
            (c["module"], c["relation"], c["value"])
            for c in claims
            if c["check"] == "unchecked"
        } == {("guava-gwt", "imports", "guava"), ("guava-testlib", "imports", "guava")}


def test_phase6g_only_confirms_the_two_pinned_java_imports():
    from pathlib import Path

    previous, current = (Path("docs/experiments", p) for p in ("phase6f", "phase6g"))
    expected = json.loads((previous / "comparison.json").read_bytes())
    actual = json.loads((current / "comparison.json").read_bytes())
    expected["totals"].update(errors=[0, 36], unchecked=0)
    (guava,) = [c["evaluation"] for c in expected["cases"] if c["key"] == "guava"]
    guava.update(errors=[0, 16], unchecked=0)
    # Independent file and line anchors from the pinned Guava source tree.
    anchors = {
        "guava-testlib": (
            "guava-testlib/src/com/google/common/collect/testing/google/MultisetSerializationTester.java",
            23,
            "com.google.common.collect.Multiset",
            "guava/src/com/google/common/collect/Multiset.java",
            95,
            "interface",
        ),
        "guava-gwt": (
            "guava-gwt/src-super/com/google/common/cache/super/com/google/common/cache/LocalCache.java",
            25,
            "com.google.common.base.Ticker",
            "guava/src/com/google/common/base/Ticker.java",
            31,
            "class",
        ),
    }
    for claim in guava["claims"]:
        if claim["check"] != "unchecked":
            continue
        origin, line, symbol, target, number, kind = anchors.pop(claim["module"])
        assert (claim["file"], claim["line"]) == (origin, line)
        assert claim["subject"] == claim["module"] and claim["value"] == "guava"
        assert claim["relation"] == "imports" and claim["sections"] == ["architecture"]
        claim.update(
            check="supported",
            symbol=symbol,
            target={"file": target, "line": number, "kind": kind},
        )
    assert not anchors
    assert actual == expected
    assert actual["totals"] == summarize(actual["cases"])

    def previews(root):
        return {
            path.relative_to(root): path.read_bytes()
            for path in root.rglob("*")
            if path.suffix in {".md", ".svg"}
        }

    assert previews(current) == previews(previous)


def test_phase6h_changes_only_the_two_batch_declarations():
    from pathlib import Path

    previous, control, current = (
        Path("docs/experiments", phase)
        for phase in ("phase6g", "phase6h-before", "phase6h")
    )
    old, before, after = [
        json.loads((folder / "comparison.json").read_bytes())
        for folder in (previous, control, current)
    ]
    # Independent counts from the 13 fixed source anchors. The control reruns
    # Phase 6g under the same evaluator, including unselected declarations.
    expected = {
        "rest": [1, 1],
        "batch": [0, 2],
        "json": [2, 3],
        "jsoup": [3, 3],
        "guava": [3, 4],
    }
    for case in old["cases"]:
        case["evaluation"]["extraction"] = expected[case["key"]]
    old["totals"]["extraction"] = [9, 13]
    assert old == before
    assert before["totals"] == summarize(before["cases"])
    assert (
        after["totals"]
        == summarize(after["cases"])
        == {
            **before["totals"],
            "errors": [0, 37],
            "extraction": [11, 13],
            "coverage": [5, 13],
        }
    )
    assert after == {**before, "cases": after["cases"], "totals": after["totals"]}

    def bundle(folder, key):
        return {
            p.relative_to(folder): p.read_bytes()
            for p in (folder / key).rglob("*")
            if p.is_file()
        }

    for a, b in zip(before["cases"], after["cases"], strict=True):
        key = a["key"]
        assert bundle(previous, key) == bundle(control, key)
        if key != "batch":
            assert a == b
            assert bundle(control, key) == bundle(current, key)
            continue
        assert b == {
            **a,
            "analysis": {
                **a["analysis"],
                "facts": 7,
                "reasons": {"unresolved_parent": 1},
                "unresolved": 1,
            },
            "evaluation": b["evaluation"],
            "sections": {
                **a["sections"],
                "badges": {**a["sections"]["badges"], "generated": 2},
            },
        }
        assert b["publication"]["decision"] == "REJECT"
        assert b["verification"]["issues"] == ["extraction_gap"]
        scores = b["evaluation"]
        assert scores["extraction"] == scores["coverage"] == [2, 2]
        assert scores["features"] == {"import-job": "covered", "import-step": "covered"}
        assert scores["errors"] == [0, 6] and scores["unchecked"] == 0
        assert len(scores["claims"]) == 6
        beans = [c for c in scores["claims"] if c["technology"] == "Spring Batch"]
        assert len(beans) == 2
        readme = (current / key / "README.md").read_text()
        assert readme.split("## 主要機能")[1].split("## ")[0].count("- ") == 5
        for kind, method, line in [("Job", "importUserJob", 51), ("Step", "step1", 59)]:
            (claim,) = [
                c for c in beans if c["relation"] == f"declares_{kind.lower()}_bean"
            ]
            assert claim["value"] == claim["symbol"] == method
            assert claim["line"] == line and claim["check"] == "supported"
            assert (
                claim["file"]
                == "src/main/java/com/example/batchprocessing/BatchConfiguration.java"
            )
            assert claim["subject"] == "com.example.batchprocessing.BatchConfiguration"
            assert {"overview", "features"} <= set(claim["sections"])
            assert readme.count(f"{kind} の Bean 宣言メソッド `{method}`") == 2
            assert f"{kind} `{method}`" not in readme


def test_name_signals_count_java_filenames_only_and_keep_no_values(tmp_path):
    from tools.oss_reference import Reference

    both = "Token" + "A" * 48 + ".java"
    long = "B" * 48 + ".java"
    for name in ("CsvTokener.java", both, long, "Other.java", "Token.txt"):
        (tmp_path / name).touch()
    (tmp_path / "token").mkdir()
    (tmp_path / "token/Other.java").touch()
    assert Reference(tmp_path).java_name_signals({"CsvTokener.java", long}) == {
        "token": {"matched": 2, "indexed": 1},
        "long_run": {"matched": 1, "indexed": 1},
    }


def test_phase6i_safety_signals_and_fixed_selection_tradeoff():
    from pathlib import Path

    old, new = (Path("docs/experiments", phase) for phase in ("phase6h", "phase6i"))
    before, after = (
        json.loads((folder / "comparison.json").read_bytes()) for folder in (old, new)
    )
    assert after == {**before, "cases": after["cases"], "totals": after["totals"]}
    assert (
        after["totals"]
        == summarize(after["cases"])
        == {
            "planned": 5,
            "scored": 5,
            "unscored": 0,
            "COMPLETE": 0,
            "PARTIAL": 0,
            "REJECT": 5,
            "errors": [0, 37],
            "unchecked": 0,
            "extraction": [12, 13],
            "coverage": [4, 13],
        }
    )
    # Basename counts fixed before changing the scanner. The ranking budget
    # still places the earlier HTTP parser ahead of the array declaration.
    signals = {
        "rest": (0, 0),
        "batch": (0, 0),
        "json": (6, 0),
        "jsoup": (9, 0),
        "guava": (8, 12),
    }
    assert [case["key"] for case in after["cases"]] == list(signals)
    for a, b in zip(before["cases"], after["cases"], strict=True):
        key = b["key"]
        for field in ("key", "repo", "commit", "archive_sha256", "scope"):
            assert a[field] == b[field]
        assert not b["failure"] and b["publication"]["decision"] == "REJECT"
        assert b["verification"]["issues"] == ["extraction_gap"]
        assert len(b["verification"]["attempts"]) == 2
        assert all(
            attempt["syntax"]
            == {
                "markdownlint": "passed",
                "mermaid": "passed" if key == "guava" else "not_applicable",
            }
            for attempt in b["verification"]["attempts"]
        )
        token, long_run = signals[key]
        previous, current = a["analysis"], b["analysis"]
        assert previous["reasons"].get("unsafe_name", 0) == token + long_run
        assert current["indexed"] == previous["indexed"] + token + long_run
        expected = previous["reasons"].copy()
        expected.pop("unsafe_name", None)
        if key == "guava":
            expected["ambiguous_import"] = 317
        assert current["reasons"] == expected
        evaluation = b["evaluation"]
        assert evaluation["java_name_signals"] == {
            "token": {"matched": token, "indexed": token},
            "long_run": {"matched": long_run, "indexed": long_run},
        }
        assert evaluation["errors"] == a["evaluation"]["errors"]
        assert len(evaluation["claims"]) == evaluation["errors"][1]
        assert all(c["check"] == "supported" for c in evaluation["claims"])
        # Compare every surviving fact and locator. A new snapshot changes
        # evidence IDs even for facts whose meaning has not changed.
        old_claims, new_claims = [
            {
                claim["fact_id"]: {k: v for k, v in claim.items() if k != "evidence_id"}
                for claim in row["evaluation"]["claims"]
            }
            for row in (a, b)
        ]
        if key == "json":
            (removed,) = old_claims.keys() - new_claims.keys()
            (added,) = new_claims.keys() - old_claims.keys()
            assert old_claims.pop(removed)["value"] == "org.json.JSONArray"
            replacement = new_claims.pop(added)
            assert replacement["sections"] == ["features"]
            assert replacement["value"] == "org.json.HTTPTokener"
            assert replacement["file"] == "src/main/java/org/json/HTTPTokener.java"
            assert replacement["line"] == 13
        assert old_claims == new_claims
        features = a["evaluation"]["features"].copy()
        expected_text = (old / key / "README.md").read_text()
        if key == "json":
            features.update(array="missing_selection", tokenizer="missing_selection")
            assert evaluation["extraction"] == [3, 3]
            assert evaluation["coverage"] == [0, 3]
            expected_text = expected_text.replace(
                "`org.json.JSONArray`", "`org.json.HTTPTokener`"
            )
        assert evaluation["features"] == features
        assert (new / key / "README.md").read_text() == expected_text
        assert {
            p.name: p.read_bytes() for p in (new / key / "badges").glob("*.svg")
        } == {p.name: p.read_bytes() for p in (old / key / "badges").glob("*.svg")}
