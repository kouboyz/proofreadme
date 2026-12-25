"""Only release tooling can be ignored without deciding which profile is active."""

import pytest
from maven_sources import offline_parents, pom

from proofreadme.analysis import analyze

SIGN = "<plugin><artifactId>maven-gpg-plugin</artifactId></plugin>"


def profile(plugins=SIGN, extra=""):
    return (
        f"<profile><id>release</id>{extra}<build><plugins>{plugins}</plugins>"
        "</build></profile>"
    )


def test_release_plugins_do_not_change_extracted_declarations(tmp_path):
    release = profile(
        SIGN + "<plugin><groupId>org.apache.maven.plugins</groupId>"
        "<artifactId>maven-source-plugin</artifactId></plugin>"
        "<plugin><artifactId>maven-javadoc-plugin</artifactId>"
        "<executions><execution><goals><goal>jar</goal></goals></execution></executions>"
        "</plugin>"
    )
    pom(tmp_path, "app", parent=f"<profiles>{release}</profiles>")
    store = analyze(tmp_path)
    assert not store.unresolved
    assert [(f.relation, f.object) for f in store.facts] == [
        ("maven_project", "example:app:1")
    ]


@pytest.mark.parametrize(
    "profiles",
    [
        profile(extra="<properties><java.version>21</java.version></properties>"),
        profile(extra="<dependencies/>"),
        profile(extra="<activation><jdk>21</jdk></activation>"),
        profile()
        + "<profile><id>other</id><modules><module>lib</module></modules></profile>",
        profile(
            SIGN + "<plugin><artifactId>maven-compiler-plugin</artifactId></plugin>"
        ),
        profile(SIGN.replace("maven-gpg-plugin", "replacer")),
        profile(SIGN.replace("maven-gpg-plugin", "${plugin}")),
        profile(SIGN.replace("<plugin>", "<plugin><groupId>org.other</groupId>")),
        profile(SIGN.replace("<plugin>", "<plugin><extensions>true</extensions>")),
        profile(SIGN.replace("<plugin>", "<plugin><artifactId>replacer</artifactId>")),
        profile() * 2,
    ],
)
def test_ambiguous_or_mixed_profile_keeps_one_diagnostic(tmp_path, profiles):
    pom(tmp_path, "app", parent=f"<profiles>{profiles}</profiles>")
    store = analyze(tmp_path)
    assert [(i.file, i.reason) for i in store.unresolved] == [
        ("app/pom.xml", "profiles_not_evaluated")
    ]


def test_external_release_profile_does_not_hide_the_child_profile(
    tmp_path, monkeypatch
):
    repo, cache, pin = offline_parents(tmp_path, monkeypatch)
    gav = "<groupId>org.demo</groupId><artifactId>base</artifactId><version>1</version>"
    pin(
        "base",
        f"<project><modelVersion>4.0.0</modelVersion>{gav}<packaging>pom</packaging>"
        f"<profiles>{profile()}</profiles></project>",
    )
    pom(
        repo,
        "app",
        parent=f"<parent>{gav}<relativePath/></parent><profiles><profile/></profiles>",
    )
    store = analyze(repo, parent_cache=cache)
    assert len(store.external_parents) == 1
    assert [i.reason for i in store.unresolved] == ["profiles_not_evaluated"]
