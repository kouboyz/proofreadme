"""A default profile is not evidence that separate Maven builds are independent."""

import pytest

from proofreadme.analysis import extract
from proofreadme.analysis.scanner import scan
from proofreadme.generation import generate
from proofreadme.verification.binding import trace
from proofreadme.verification.checks import sections
from proofreadme.verification.claims import read_claims


def projects(
    root, *, group="demo", version="${lib.version}", scope="compile", same_ga=False
):
    for module in ("app", "lib"):
        test = root / module / "src/test/java/AppTest.java"
        test.parent.mkdir(parents=True)
        test.write_text("public class AppTest {}")
        artifact, release = (
            ("lib", "2") if module == "app" and same_ga else (module, "1")
        )
        dependency = ""
        if module == "app":
            dependency = f"""<dependencies><dependency>
                <groupId>{group}</groupId><artifactId>lib</artifactId>
                <version>{version}</version><scope>{scope}</scope>
            </dependency></dependencies>"""
        (root / module / "pom.xml").write_text(f"""<project>
            <modelVersion>4.0.0</modelVersion>
            <groupId>demo</groupId><artifactId>{artifact}</artifactId><version>{release}</version>
            {dependency}
            <profiles><profile><id>local</id>
                <activation><activeByDefault>true</activeByDefault></activation>
                <properties><lib.version>1</lib.version><lib.groupId>demo</lib.groupId></properties>
            </profile></profiles>
        </project>""")


def draft(root, profile=None):
    snapshot = scan(root, maven_profile=profile)
    store = extract(snapshot)
    audit, files = generate(store)
    blocks = sections(files["README.md"])
    assert trace(snapshot, store)
    assert not read_claims(blocks, store, audit, files)
    assert {"build", "test"} <= set(audit.missing)
    return store, audit, blocks, files


@pytest.mark.parametrize(
    "options",
    [
        {},
        {"group": "${project.groupId}", "scope": "test"},
        {"group": "${lib.groupId}"},
        {"version": "1"},
        {"same_ga": True},
    ],
)
def test_default_profile_may_bind_direct_dependency_to_sibling(tmp_path, options):
    projects(tmp_path, **options)
    store, audit, blocks, _ = draft(tmp_path)
    assert not audit.guidance.commands
    assert all("-Plocal" not in blocks[k] for k in ("build", "test"))
    assert any(i.reason == "profiles_not_evaluated" for i in store.unresolved)

    explicit, audit, _, _ = draft(tmp_path, "local")
    assert not explicit.unresolved
    assert any(
        f.relation == "depends_on" and f.module == "app" and f.object == "lib"
        for f in explicit.facts
    )
    assert {tuple(r.argv) for r in audit.guidance.commands} == {
        ("mvn", "-Plocal", "package"),
        ("mvn", "-Plocal", "test"),
    }


def test_external_group_with_profile_version_keeps_only_the_independent_example(
    tmp_path,
):
    projects(tmp_path / "independent", group="external")
    external, audit, allowed, _ = draft(tmp_path / "independent")
    assert any(i.reason == "unresolved_dependency" for i in external.unresolved)
    assert not audit.guidance.commands
    assert "mvn -f app/pom.xml -Plocal package" in allowed["build"]
    assert "mvn -f app/pom.xml -Plocal test" in allowed["test"]

    projects(tmp_path / "linked")
    store, audit, blocks, files = draft(tmp_path / "linked")
    for key in ("build", "test"):
        blocks[key] = allowed[key]
    assert read_claims(blocks, store, audit, files) == {"build", "test"}

    # A stale example flag in saved evidence cannot justify the pasted command.
    store.lifecycles = external.lifecycles
    assert not trace(scan(tmp_path / "linked"), store)
