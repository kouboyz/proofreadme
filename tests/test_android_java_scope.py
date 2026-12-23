"""Android Java is outside the analysis scope. Maven and input checks still apply."""

import pytest
from maven_sources import helper, pom, verify, write

from proofreadme.analysis import analyze, extract
from proofreadme.analysis.scanner import scan
from proofreadme.generation import generate
from proofreadme.publication_report import publication
from proofreadme.verification.binding import trace


@pytest.mark.usefixtures("pipeline_syntax")
def test_android_java_is_not_an_import_owner_or_readme_source(tmp_path):
    for module in ("core", "android/core"):
        pom(
            tmp_path,
            module,
            "<sourceDirectory>src</sourceDirectory>" + helper("benchmark"),
        )
        write(
            tmp_path,
            f"{module}/src/org/Value.java",
            "package org; public class Value {}",
        )
        write(tmp_path, f"{module}/benchmark/Probe.java", "public class Probe {}")
    write(
        tmp_path,
        "android/core/src/org/Phone.java",
        "package org; import demo.App; public class Phone {}",
    )
    write(tmp_path, "android/core/src/org/Broken.java", "public class Broken {")
    write(
        tmp_path,
        "client/src/main/java/demo/App.java",
        "package demo; import org.Value; public class App {}",
    )
    store = analyze(tmp_path)
    assert not store.unresolved
    assert {s.file for s in store.files if s.usage == "excluded"} == {
        "android/core/src/org/Value.java",
        "android/core/src/org/Phone.java",
        "android/core/src/org/Broken.java",
        "android/core/benchmark/Probe.java",
    }
    assert [(f.module, f.object) for f in store.facts if f.relation == "imports"] == [
        ("client", "core")
    ]
    assert [(f.module, f.usage) for f in store.facts if f.object == "Probe"] == [
        ("core", "test")
    ]
    assert any(e.file == "android/core/pom.xml" for e in store.evidence)
    assert not any(
        e.file.startswith("android/") and e.extractor == "java" for e in store.evidence
    )
    result = verify(tmp_path, store)
    assert publication(result)["decision"] == "PARTIAL"
    text = result.files["README.md"]
    assert "Phone" not in text and "Probe" not in text and "org.Value" in text
    assert text.count("-->") == 1 and "`client` から `core` への Java import" in text
    write(tmp_path, "android/core/src/org/Broken.java", "public class Fixed {}")
    changed = analyze(tmp_path)
    assert changed.snapshot != store.snapshot
    assert generate(changed)[1] == result.files


def test_exact_root_does_not_exclude_similar_modules_or_packages(tmp_path):
    for module, name in [("android-utils", "Support"), ("core", "Widget")]:
        write(
            tmp_path,
            f"{module}/src/main/java/com/android/{name}.java",
            f"package com.android; public class {name} {{}}",
        )
    write(tmp_path, "android/src/main/java/Phone.java", "public class Phone {}")
    store = analyze(tmp_path)
    assert {f.object for f in store.facts} == {
        "com.android.Support",
        "com.android.Widget",
    }


def test_exclusion_preserves_input_safety(tmp_path, syntax):
    write(tmp_path, "core/src/main/java/Widget.java", "public class Widget {}")
    folder = tmp_path / "android"
    folder.mkdir()
    (folder / "Link.java").symlink_to("../core/src/main/java/Widget.java")
    store = analyze(tmp_path)
    result = verify(tmp_path, store)
    assert result.report["issues"] == ["unsafe_input"]
    assert publication(result)["decision"] == "REJECT" and not syntax


def test_old_android_claims_cannot_be_published_with_matching_snapshot(tmp_path):
    name = "android/src/main/java/Phone.java"
    write(tmp_path, name, "public class Phone {}")
    previous = scan(tmp_path)
    previous.files[name].usage = "production"
    stale = extract(previous)
    assert any(f.object == "Phone" for f in stale.facts)
    current = scan(tmp_path)
    assert current.id == stale.snapshot
    assert not trace(current, stale)
    with pytest.raises(ValueError):
        generate(stale)


@pytest.mark.parametrize("scope", ["compile", "test"])
@pytest.mark.parametrize(
    ("module", "directory"),
    [
        ("android/mobile", "src/main/java"),
        ("android/mobile", "code/src"),
        (".", "android/src"),
    ],
)
def test_unavailable_maven_target_cannot_be_mistaken_for_another_owner(
    tmp_path, scope, module, directory, syntax
):
    write(
        tmp_path,
        f"{module}/pom.xml",
        f"""<project><modelVersion>4.0.0</modelVersion>
    <groupId>example</groupId><artifactId>mobile</artifactId><version>1</version>
    <build><sourceDirectory>{directory}</sourceDirectory></build></project>""",
    )
    pom(tmp_path, "other")
    android = f"{module}/{directory}"
    for src in (android, "other/src/main/java"):
        write(tmp_path, f"{src}/org/Value.java", "package org; public class Value {}")
    write(
        tmp_path,
        f"{android}/my/GetMapping.java",
        "package my; public @interface GetMapping {}",
    )
    write(
        tmp_path,
        "caller/pom.xml",
        f"""<project><modelVersion>4.0.0</modelVersion>
    <groupId>example</groupId><artifactId>caller</artifactId><version>1</version>
    <dependencies><dependency><groupId>example</groupId><artifactId>mobile</artifactId>
    <version>1</version><scope>{scope}</scope></dependency></dependencies></project>""",
    )
    write(
        tmp_path,
        "caller/src/main/java/my/App.java",
        """
package my;
import org.springframework.web.bind.annotation.*;
import org.Value;
public class App {
    @GetMapping("/status") public int status() { return 1; }
}""",
    )
    store = analyze(tmp_path)
    assert any(f.object == "my.App" for f in store.facts)
    if scope == "compile":
        assert [i.reason for i in store.unresolved] == ["excluded_java_dependency"]
        assert not any(
            f.fact_type in {"endpoint", "static_import"} for f in store.facts
        )
        assert publication(verify(tmp_path, store))["decision"] == "REJECT"
    else:
        assert not store.unresolved
        assert any(f.object == "GET /status" for f in store.facts)


def test_unrelated_android_file_at_the_root_does_not_mask_normal_api(tmp_path):
    write(tmp_path, "android/Phone.java", "public class Phone {}")
    write(
        tmp_path,
        "Widget.java",
        """
import org.springframework.web.bind.annotation.GetMapping;
public class Widget {
    @GetMapping("/status") public int status() { return 1; }
}""",
    )
    store = analyze(tmp_path)
    assert not store.unresolved
    assert {f.object for f in store.facts} == {"Widget", "GET /status"}
