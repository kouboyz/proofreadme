"""Literal local declarations survive an incomplete model without resolving it."""

import pytest

from proofreadme.analysis import analyze
from proofreadme.analysis.evidence import EvidenceStore, digest
from proofreadme.analysis.scanner import scan
from proofreadme.generation import generate
from proofreadme.verification.binding import trace
from proofreadme.verification.checks import sections
from proofreadme.verification.claims import read_claims

HEADER = """<parent>
    <groupId>io.helidon.applications</groupId>
    <artifactId>helidon-mp</artifactId>
    <version>3.0.1</version>
    <relativePath/>
  </parent>"""
TARGET = "<properties><maven.compiler.target>17</maven.compiler.target></properties>"
OVERRIDE = """
  <profiles><profile><id>p</id>
    <properties><maven.compiler.target>21</maven.compiler.target></properties>
  </profile></profiles>"""


def write(
    root,
    *,
    parent="",
    compiler=TARGET,
    profile="",
    packaging="<packaging>jar</packaging>",
):
    pom = root / "pom.xml"
    pom.write_text(f"""<project>
  <modelVersion>4.0.0</modelVersion>
  {parent}
  <groupId>demo</groupId><artifactId>app</artifactId><version>1.0</version>
  <!-- <packaging>war</packaging><maven.compiler.target>8</maven.compiler.target> -->
  {packaging}
  {compiler}{profile}
</project>""")
    return pom


@pytest.mark.parametrize(
    "parent,profile,package_line,reason",
    [
        ("", OVERRIDE, 6, "profiles_not_evaluated"),
        (HEADER, "", 11, "unresolved_parent"),
    ],
)
def test_declared_target_keeps_its_local_site_only(
    tmp_path, parent, profile, package_line, reason
):
    write(tmp_path, parent=parent, profile=profile)
    store = analyze(tmp_path)
    assert reason in {i.reason for i in store.unresolved}
    assert not any(f.fact_type == "java_version" for f in store.facts)
    if parent:
        assert not store.facts and not store.lifecycles
    assert [(s.kind, s.value, s.line) for s in store.settings] == [
        ("packaging", "jar", package_line),
        ("compiler_target", "17", package_line + 1),
    ]
    package, target = store.settings
    assert target.declaration_only and package.declaration_only is bool(parent)
    assert all(s.file == "pom.xml" and s.property_file is None for s in store.settings)
    assert trace(
        scan(tmp_path), EvidenceStore.model_validate_json(store.model_dump_json())
    )
    audit, files = generate(store)
    assert not audit.guidance.commands
    assert {"build", "test"} <= set(audit.missing)
    blocks = sections(files["README.md"])
    build = blocks["build"]
    assert f"宣言 `jar` [`pom.xml`](./pom.xml#L{package_line})" in build
    assert f"（`target`） `17` [`pom.xml`](./pom.xml#L{package_line + 1})" in build
    assert "実行未確認" in build and "mvn" not in build and "`21`" not in build
    assert not read_claims(blocks, store, audit, files)


def test_selected_profile_keeps_its_effective_source_and_old_schema(tmp_path):
    write(tmp_path, profile=OVERRIDE)
    store = analyze(tmp_path, maven_profile="p")
    assert [f.object for f in store.facts if f.fact_type == "java_version"] == ["21"]
    assert [(s.value, s.line) for s in store.settings] == [("jar", 6), ("21", 9)]
    assert "declaration_only" not in store.model_dump_json()


@pytest.mark.parametrize(
    "compiler",
    [
        "",
        "<properties><java.version>17</java.version></properties>",
        TARGET.replace("17", "${env.TARGET}"),
        TARGET.replace("17", "1２"),
        TARGET.replace("17", "<nested>17</nested>"),
        TARGET.replace("17", "17</maven.compiler.target><maven.compiler.target>21"),
        "<profiles><profile><id>p</id>" + TARGET + "</profile></profiles>",
        "<build><plugins><plugin><artifactId>other</artifactId><configuration><target>17</target></configuration></plugin></plugins></build>",
    ],
)
def test_missing_parent_never_supplies_defaults_or_expressions(tmp_path, compiler):
    write(tmp_path, parent=HEADER, packaging="", compiler=compiler)
    assert not analyze(tmp_path).settings


@pytest.mark.parametrize(
    "old,new",
    [
        ("<project>", "<!DOCTYPE project><project>"),
        ("<artifactId>app", "<artifactId>secretValue"),
        ("<artifactId>app", "<artifactId>${env.NAME}"),
        ("<artifactId>helidon-mp", "<artifactId>secretValue"),
        ("<relativePath/>", "<relativePath/><relativePath/>"),
        ("<relativePath/>", "<relativePath>${env.FILE}</relativePath>"),
        ("<properties>", "<properties>broken"),
        ("<groupId>demo", "<groupId>demo</groupId><groupId>other"),
    ],
)
def test_invalid_or_tainted_model_cannot_supply_declarations(tmp_path, old, new):
    pom = write(tmp_path, parent=HEADER)
    pom.write_text(pom.read_text().replace(old, new))
    assert not analyze(tmp_path).settings


def test_replay_rejects_rehashed_local_declaration(tmp_path):
    write(tmp_path, parent=HEADER)
    payload = analyze(tmp_path).model_dump()
    site = payload["settings"][1]
    site["value"] = "21"
    site.pop("id")
    site["id"] = "s_" + digest(site)
    assert not trace(scan(tmp_path), EvidenceStore.model_validate(payload))
    site.pop("declaration_only")
    site.pop("id")
    site["id"] = "s_" + digest(site)
    with pytest.raises(ValueError):
        EvidenceStore.model_validate(payload)
