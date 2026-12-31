"""Expected Maven phases, independent of README rendering or CI outcomes."""

import pytest

from proofreadme.analysis.lifecycle import lifecycle
from proofreadme.analysis.maven import project_files, resolve_projects
from proofreadme.analysis.scanner import scan

PARENT = """<parent><groupId>demo</groupId><artifactId>base</artifactId>
<version>1</version></parent>"""
IT = """<executions><execution>
<goals><goal>integration-test</goal><goal>verify</goal></goals>
</execution></executions>"""


def pom(root, body="", module="demo"):
    root.mkdir(parents=True, exist_ok=True)
    (root / "pom.xml").write_text(
        f"""<project><modelVersion>4.0.0</modelVersion>
        <groupId>demo</groupId><artifactId>{module}</artifactId>
        <version>1</version>{body}</project>"""
    )


def plugin(name, body="", *, managed=False, group=None):
    gid = f"<groupId>{group}</groupId>" if group else ""
    plugins = (
        f"<plugins><plugin>{gid}<artifactId>maven-{name}-plugin</artifactId>"
        f"{body}</plugin></plugins>"
    )
    if managed:
        plugins = f"<pluginManagement>{plugins}</pluginManagement>"
    return f"<build>{plugins}</build>"


def plan(root, body, *, module=".", profile=None):
    pom(root / module, body)
    snap = scan(root, maven_profile=profile)
    projects = resolve_projects(snap, project_files(snap), [])
    return lifecycle(projects[module], snap)


@pytest.mark.parametrize("kind", ["", "jar", "war"])
def test_standard_binding_is_not_a_test_declaration(tmp_path, kind):
    result = plan(tmp_path, f"<packaging>{kind}</packaging>" if kind else "")
    assert result.packaging == (kind or "jar")
    assert result.build == "package" and result.test == "test"
    assert not result.explicit_test
    assert result.sources[0].file == "pom.xml"
    assert result.sources[0].kind == ("packaging" if kind else "default_jar")


@pytest.mark.parametrize("kind", ["pom", "", "bundle", "${env.EXTENSION}", "jar;exit"])
def test_no_extension_or_aggregator_guesses(tmp_path, kind):
    assert plan(tmp_path, f"<packaging>{kind}</packaging>") is None


@pytest.mark.parametrize(
    "name", ["skipTests", "maven.test.skip", "maven.test.skip.exec"]
)
@pytest.mark.parametrize("value", ["true", "TRUE", "${env.PRIVATE}", "maybe"])
def test_test_suppression_does_not_overwrite_build(tmp_path, name, value):
    result = plan(tmp_path, f"<properties><{name}>{value}</{name}></properties>")
    assert result.build == "package" and result.test is None and result.reason
    assert "PRIVATE" not in result.model_dump_json()


def test_ancestor_and_explicit_profile_resolve_property_at_child(tmp_path):
    pom(
        tmp_path,
        "<packaging>pom</packaging><properties><disabled>true</disabled></properties>"
        + plugin(
            "surefire",
            "<configuration><skipTests>${disabled}</skipTests></configuration>",
        ),
        "base",
    )
    body = PARENT + (
        "<profiles><profile><id>dev</id><properties><disabled>false</disabled>"
        "</properties></profile></profiles>"
    )
    selected = plan(tmp_path, body, module="app", profile="dev")
    assert selected.module == "app" and selected.profile == "dev"
    assert selected.test == "test" and selected.explicit_test
    assert {s.file for s in selected.sources} == {"app/pom.xml", "pom.xml"}
    assert any(s.profile == 1 for s in selected.sources)
    unknown = plan(tmp_path, body, module="app")
    assert unknown.profile is None and unknown.test is None


@pytest.mark.parametrize(
    "body",
    [
        plugin("surefire", "<configuration><skip>true</skip></configuration>"),
        plugin(
            "surefire",
            "<configuration><skipTests>true</skipTests></configuration>",
            managed=True,
        ),
        plugin(
            "surefire",
            "<executions><execution><id>default-test</id><phase>none</phase></execution></executions>",
        ),
        plugin(
            "surefire",
            "<configuration><skipTests>${missing}</skipTests></configuration>",
        ),
        plugin(
            "surefire",
            "<configuration><skipTests>true</skipTests><skipTests>false</skipTests></configuration>",
        ),
        plugin(
            "surefire",
            "<configuration combine.self='override'><skip>false</skip></configuration>",
        ),
    ],
)
def test_no_command_for_disabled_or_ambiguous_unit_execution(tmp_path, body):
    result = plan(tmp_path, body)
    assert result.test is None and result.reason


def test_noninherited_skip_does_not_hide_child_binding(tmp_path):
    pom(
        tmp_path,
        "<packaging>pom</packaging>"
        + plugin(
            "surefire",
            "<inherited>false</inherited><configuration><skip>true</skip></configuration>",
        ),
        "base",
    )
    result = plan(tmp_path, PARENT, module="app")
    assert result.test == "test" and not result.explicit_test


@pytest.mark.parametrize(
    "body",
    [
        IT,
        IT.replace(
            "<goal>verify</goal>",
            "</goals></execution><execution><id>check</id><goals><goal>verify</goal>",
        ),
    ],
)
def test_verify_requires_both_integration_goals(tmp_path, body):
    result = plan(tmp_path, plugin("failsafe", body))
    assert result.build == "package" and result.test == "verify"
    assert result.explicit_test
    assert "failsafe" in {s.kind for s in result.sources}


@pytest.mark.parametrize(
    "body",
    [
        plugin("failsafe", IT, managed=True),
        plugin("failsafe", IT, group="different"),
        plugin("failsafe", ""),
        plugin("failsafe", IT.replace("<goal>verify</goal>", "")),
        plugin("failsafe", IT.replace("<goals>", "<phase>none</phase><goals>")),
        plugin(
            "failsafe", IT + "<configuration><skipITs>true</skipITs></configuration>"
        ),
        "<properties><skipITs>true</skipITs></properties>" + plugin("failsafe", IT),
    ],
)
def test_never_turn_inactive_or_unproven_integration_goals_into_verify(tmp_path, body):
    result = plan(tmp_path, body)
    assert not result.explicit_test and result.test != "verify"


def test_unrelated_default_goal_is_never_interpolated(tmp_path):
    result = plan(tmp_path, "<build><defaultGoal>deploy</defaultGoal></build>")
    assert result.build == "package" and "deploy" not in result.model_dump_json()


def test_aggregator_parent_does_not_disable_children(tmp_path):
    pom(
        tmp_path,
        "<packaging>pom</packaging><modules><module>app</module></modules>",
        "base",
    )
    result = plan(tmp_path, PARENT, module="app")
    assert result.build == "package" and result.test == "test"


def test_explicit_only_test_plugin_profile(tmp_path):
    body = (
        "<profiles><profile><id>dev</id>"
        + plugin("failsafe", IT)
        + "</profile></profiles>"
    )
    inactive = plan(tmp_path, body)
    assert inactive.build is None and inactive.test is None
    result = plan(tmp_path, body, profile="dev")
    assert result.test == "verify" and result.profile == "dev"
    assert any(s.kind == "failsafe" and s.profile == 1 for s in result.sources)


@pytest.mark.parametrize(
    "invalid",
    [
        plugin("real", IT),
        plugin("failsafe", IT, group="custom.group"),
        plugin("failsafe", IT.replace("verify", "deploy")),
        plugin("failsafe", IT.replace("<execution>", "<execution><weird/>")),
        plugin(
            "failsafe", IT + "<configuration><argLine>unknown</argLine></configuration>"
        ),
        plugin("failsafe", IT).replace("</build>", "<resources/></build>"),
    ],
)
def test_profile_never_accepts_unrelated_build_changes(tmp_path, invalid):
    result = plan(
        tmp_path,
        f"<profiles><profile><id>dev</id>{invalid}</profile></profiles>",
        profile="dev",
    )
    assert result.profile is None and result.build is result.test is None
    assert result.reason == "unresolved_profile"


@pytest.mark.parametrize(
    "body",
    [
        plugin(
            "jar",
            "<executions><execution><id>default-jar</id><phase>none</phase></execution></executions>",
        ),
        plugin("jar", "<configuration><skipIfEmpty>true</skipIfEmpty></configuration>"),
        "<build><extensions><extension/></extensions></build>",
        "<build/><build/>",
    ],
)
def test_unsupported_packaging_binding_does_not_imply_packaging(tmp_path, body):
    assert plan(tmp_path, body).build is None


def test_duplicate_failsafe_execution_never_implies_a_valid_binding(tmp_path):
    repeated = IT.replace(
        "</executions>",
        "<execution><goals><goal>verify</goal></goals></execution></executions>",
    )
    assert plan(tmp_path, plugin("failsafe", repeated)).test != "verify"


def test_registered_external_parent_switch_binds_to_its_pinned_model(
    tmp_path, monkeypatch
):
    from maven_sources import offline_parents

    from proofreadme.analysis import analyze

    repo, cache, pin = offline_parents(tmp_path, monkeypatch)
    gav = "<groupId>org.demo</groupId><artifactId>base</artifactId><version>1</version>"
    pin(
        "base",
        f"<project><modelVersion>4.0.0</modelVersion>{gav}<packaging>pom</packaging>"
        "<properties><maven.test.skip>true</maven.test.skip></properties></project>",
    )
    pom(repo, f"<parent>{gav}<relativePath/></parent>")
    assert not analyze(repo).lifecycles
    record = analyze(repo, parent_cache=cache)
    (binding,) = record.lifecycles
    assert binding.test is None and binding.reason == "skipped"
    assert [(site.file, site.kind) for site in binding.sources] == [
        ("pom.xml", "default_jar"),
        ("maven:org.demo:base:1", "property"),
    ]


def test_unsafe_project_identity_never_gets_an_inferred_command(tmp_path):
    pom(tmp_path, "", module="widget")
    path = tmp_path / "pom.xml"
    path.write_text(path.read_text().replace("demo", "abc." * 126 + "d"))
    snap = scan(tmp_path)
    projects = resolve_projects(snap, project_files(snap), [])
    assert lifecycle(projects["."], snap) is None


@pytest.mark.parametrize(
    "body",
    [
        IT.replace("<execution>", "<execution><phase>deploy</phase>"),
        IT.replace("<execution>", "<execution><phase>${env.PHASE}</phase>"),
        IT.replace("<execution>", "<execution><inherited>maybe</inherited>"),
    ],
)
def test_explicit_activation_cannot_legitimize_unknown_plugin_fields(tmp_path, body):
    profile = (
        "<profiles><profile><id>dev</id>"
        + plugin("failsafe", body)
        + "</profile></profiles>"
    )
    assert plan(tmp_path, profile, profile="dev").reason == "unresolved_profile"


def test_disabled_integration_does_not_cancel_surefire(tmp_path):
    result = plan(
        tmp_path,
        "<properties><skipITs>true</skipITs></properties>" + plugin("failsafe", IT),
    )
    assert result.test == "test" and not result.explicit_test


def test_namespaced_test_switch_is_ambiguous(tmp_path):
    result = plan(
        tmp_path,
        plugin(
            "surefire",
            '<configuration><skip xmlns="urn:example">true</skip></configuration>',
        ),
    )
    assert result.test is None and result.reason == "unresolved_tests"


@pytest.mark.parametrize(
    "boundary",
    [
        "<inherited>false</inherited>",
        "<executions><execution><inherited>false</inherited></execution></executions>",
    ],
)
def test_nearer_plugin_boundary_cannot_restore_grandparent_goals(tmp_path, boundary):
    pom(tmp_path, "<packaging>pom</packaging>" + plugin("failsafe", IT), "base")
    pom(
        tmp_path / "middle",
        PARENT + "<packaging>pom</packaging>" + plugin("failsafe", boundary),
        "middle",
    )
    result = plan(tmp_path, PARENT.replace("base", "middle"), module="middle/leaf")
    assert result.test != "verify" and not result.explicit_test


def switch(value, key="skipTests"):
    return f"<configuration><{key}>{value}</{key}></configuration>"


def run_config(body, label="default-test"):
    return f"<executions><execution><id>{label}</id>{body}</execution></executions>"


@pytest.mark.parametrize("managed", [False, True])
@pytest.mark.parametrize("execution", [False, True])
@pytest.mark.parametrize(
    ("inherited", "local", "expected"),
    [
        ("true", "false", "test"),
        ("false", "true", None),
        ("${env.UNSET}", "false", "test"),
    ],
)
def test_nearest_switch_wins_before_interpolation(
    tmp_path, managed, execution, inherited, local, expected
):
    def setting(value):
        config = switch(value)
        return run_config(config) if execution else config

    pom(
        tmp_path,
        "<packaging>pom</packaging>"
        + plugin("surefire", setting(inherited), managed=managed),
        "base",
    )
    result = plan(tmp_path, PARENT + plugin("surefire", setting(local)), module="app")
    assert result.test == expected
    assert "UNSET" not in result.model_dump_json()


def test_explicit_profile_overrides_base_plugin(tmp_path):
    body = (
        plugin("surefire", switch("true"))
        + "<profiles><profile><id>dev</id>"
        + plugin("surefire", switch("false"))
        + "</profile></profiles>"
    )
    assert plan(tmp_path, body, profile="dev").test == "test"


def test_execution_setting_precedes_plugin_and_preserves_other_switches(tmp_path):
    body = switch("true") + run_config(switch("false"))
    assert plan(tmp_path, plugin("surefire", body)).test == "test"
    different_key = switch("true", "skip") + run_config(switch("false"))
    assert plan(tmp_path, plugin("surefire", different_key)).test is None
    different_id = switch("true") + run_config(switch("false"), "other")
    assert plan(tmp_path, plugin("surefire", different_id)).test is None


def test_explicit_plugin_settings_beat_management_defaults(tmp_path):
    base = plugin("surefire", switch("true"), managed=True)
    body = base.replace("</build>", "") + plugin(
        "surefire", switch("false")
    ).removeprefix("<build>")
    assert plan(tmp_path, body).test == "test"


@pytest.mark.parametrize("profile", [None, "dev"])
def test_failsafe_management_needs_explicit_plugin_activation(tmp_path, profile):
    pom(
        tmp_path,
        "<packaging>pom</packaging>" + plugin("failsafe", IT, managed=True),
        "base",
    )
    inactive = plan(tmp_path, PARENT, module="client")
    assert inactive.test != "verify" and not inactive.explicit_test
    activation = plugin("failsafe")
    if profile:
        activation = f"<profiles><profile><id>dev</id>{activation}</profile></profiles>"
    result = plan(tmp_path, PARENT + activation, module="client", profile=profile)
    assert result.test == "verify" and result.explicit_test
    assert [(s.file, s.managed) for s in result.sources if s.kind == "failsafe"] == [
        ("client/pom.xml", False),
        ("pom.xml", True),
    ]


@pytest.mark.parametrize(
    "management",
    [
        "<inherited>false</inherited>" + IT,
        IT.replace("<execution>", "<execution><inherited>false</inherited>"),
        IT.replace("<execution>", "<execution><phase>none</phase>"),
        IT.replace("<execution>", "<execution><phase>integration-test</phase>"),
        IT.replace("<goal>verify</goal>", ""),
        switch("true") + IT,
    ],
)
def test_disabled_or_incomplete_managed_execution_does_not_bind_verify(
    tmp_path, management
):
    pom(
        tmp_path,
        "<packaging>pom</packaging>" + plugin("failsafe", management, managed=True),
        "base",
    )
    result = plan(tmp_path, PARENT + plugin("failsafe"), module="app")
    assert result.test != "verify" and not result.explicit_test


@pytest.mark.parametrize(
    ("config", "expected"),
    [
        (switch("false"), "verify"),
        (switch("true"), "test"),
        (switch("false") + "<phase>none</phase>", "test"),
    ],
)
def test_active_execution_by_id_merges_managed_goals_and_overrides_defaults(
    tmp_path, config, expected
):
    managed = IT.replace("<execution>", "<execution><id>probe</id>" + switch("true"))
    pom(
        tmp_path,
        "<packaging>pom</packaging>" + plugin("failsafe", managed, managed=True),
        "base",
    )
    result = plan(
        tmp_path, PARENT + plugin("failsafe", run_config(config, "probe")), module="app"
    )
    assert result.test == expected


@pytest.mark.parametrize(
    ("primary", "extra", "expected"),
    [
        ("", switch("true") + "<goals><goal>test</goal></goals>", "test"),
        ("", "<phase>none</phase><goals><goal>test</goal></goals>", "test"),
        ("<phase>none</phase>", "<goals><goal>test</goal></goals>", "test"),
        (switch("true"), "<phase>test</phase><goals><goal>test</goal></goals>", "test"),
        (switch("true"), "<phase>test</phase>", None),
        (switch("true"), "<phase>verify</phase><goals><goal>test</goal></goals>", None),
        (switch("true"), switch("true") + "<goals><goal>test</goal></goals>", None),
    ],
)
def test_surefire_executions_are_independent(tmp_path, primary, extra, expected):
    body = (
        "<executions>"
        f"<execution><id>default-test</id>{primary}</execution>"
        f"<execution><id>extra</id>{extra}</execution>"
        "</executions>"
    )
    assert plan(tmp_path, plugin("surefire", body)).test == expected


@pytest.mark.parametrize("disabled", [switch("true"), "<phase>none</phase>"])
@pytest.mark.parametrize("complete", [False, True])
def test_disabled_failsafe_execution_neither_supplies_nor_cancels_goals(
    tmp_path, disabled, complete
):
    body = IT if complete else IT.replace("<goal>verify</goal>", "")
    body = body.replace(
        "</executions>",
        f"<execution><id>extra</id>{disabled}<goals><goal>verify</goal></goals>"
        "</execution></executions>",
    )
    assert plan(tmp_path, plugin("failsafe", body)).test == (
        "verify" if complete else "test"
    )


@pytest.mark.parametrize(
    ("kind", "goal", "expected"),
    [("surefire", "test", "test"), ("failsafe", "verify", "verify")],
)
@pytest.mark.parametrize("inactive", ["none", "no-goal"])
def test_unbound_execution_needs_no_switch_resolution(
    tmp_path, kind, goal, expected, inactive
):
    body = IT if kind == "failsafe" else "<executions></executions>"
    binding = (
        f"<phase>none</phase><goals><goal>{goal}</goal></goals>"
        if inactive == "none"
        else ""
    )
    body = body.replace(
        "</executions>",
        f"<execution><id>unused</id>{binding}{switch('${external.skip}')}</execution></executions>",
    )
    assert plan(tmp_path, plugin(kind, body)).test == expected
