"""Expected shell snippets and omissions, independent of phase selection."""

import json
import shutil
from pathlib import Path

import pytest
from reactor import SOURCE, context

from proofreadme.analysis import analyze
from proofreadme.generation import generate
from proofreadme.publication_report import publication
from proofreadme.single import run
from proofreadme.verification import run_verification
from proofreadme.verification.checks import sections

SINGLE = Path("fixtures/guidance/single/source")
NOTE = "設定上の手順（実行未確認）"
# When no execution is enabled, the declarations remain visible without a command.
DISABLED = "有効なテスト実行を確認できないため、コマンドは未掲載です（実行未確認）。"
SINGLE_DISABLED = (
    DISABLED
    + "\n\n- テスト用ソースの配置 [`src/test/java`](./src/test/java/)"
    + "\n- JUnit Jupiter のテスト宣言 `trimsInput`"
    + "\n  [`src/test/java/demo/ImportTest.java`](./src/test/java/demo/ImportTest.java#L6)"
)


def sample(path, extra="", package="jar"):
    shutil.copytree(SINGLE, path)
    pom = path / "pom.xml"
    text = pom.read_text().replace(
        "<packaging>jar</packaging>", package and f"<packaging>{package}</packaging>"
    )
    pom.write_text(text.replace("</project>", extra + "</project>"))
    return path


def render(path, **options):
    audit, files = generate(analyze(path, **options))
    blocks = sections(files["README.md"])
    return audit, {k: blocks[k].split("\n", 1)[1].strip() for k in ("build", "test")}


def shell(command):
    return NOTE + "\n\n```sh\n" + command + "\n```"


def test_explicit_jar_and_tests_are_static_only():
    audit, bodies = render(SINGLE)
    assert bodies == {"build": shell("mvn package"), "test": shell("mvn test")}
    assert {"build", "test"} <= set(audit.missing)
    assert not audit.guidance.executions
    assert {cmd.origin for cmd in audit.guidance.commands} == {"pom"}


def test_reactor_modular_test_and_independent_build():
    audit, bodies = render(SOURCE)
    assert bodies == {
        "build": shell("mvn package"),
        "test": shell("mvn -pl api -am test"),
    }
    build, test = audit.guidance.commands
    assert build.targets == ["api", "batch", "common"] and test.targets == ["api"]
    assert "verify" not in str(bodies) and "3件" not in str(bodies)


def test_profile_and_verified_wrapper_for_reactor(tmp_path):
    source = shutil.copytree(SOURCE, tmp_path / "repo")
    pom = source / "api/pom.xml"
    pom.write_text(
        pom.read_text().replace(
            "</project>",
            """<profiles><profile><id>dev</id>
      <build><plugins><plugin><artifactId>maven-failsafe-plugin</artifactId>
      <executions><execution><goals><goal>integration-test</goal><goal>verify</goal></goals>
      </execution></executions></plugin></plugins></build>
      </profile></profiles></project>""",
        )
    )
    wrapper = source / "mvnw"
    wrapper.write_text("#!/bin/sh\nexit 2\n")
    wrapper.chmod(0o755)
    audit, bodies = render(source, maven_profile="dev")
    assert bodies["test"] == shell("./mvnw -pl api -am -Pdev verify")
    assert bodies["build"] == shell("./mvnw -Pdev package")
    assert all(row.cwd == "." for row in audit.guidance.commands)
    assert not analyze(source, maven_profile="dev").unresolved
    assert not render(source)[0].guidance.commands
    assert not render(source, maven_profile="unknown")[0].guidance.commands
    wrapper.chmod(0o644)
    assert render(source, maven_profile="dev")[1]["test"] == shell(
        "mvn -pl api -am -Pdev verify"
    )


@pytest.mark.parametrize(
    "extra",
    [
        "<properties><skipTests>true</skipTests></properties>",
        "<properties><maven.test.skip>true</maven.test.skip></properties>",
        "<properties><skipTests>${env.SKIP}</skipTests></properties>",
        "<build><plugins><plugin><artifactId>maven-surefire-plugin</artifactId><configuration><skip>true</skip></configuration></plugin></plugins></build>",
    ],
)
def test_no_test_recipe_on_skip_or_unknown(tmp_path, extra):
    folder = sample(tmp_path / "project")
    pom = folder / "pom.xml"
    if extra.startswith("<properties>"):
        extra = extra.removeprefix("<properties>").removesuffix("</properties>")
        pom.write_text(
            pom.read_text().replace("</properties>", extra + "</properties>")
        )
    else:
        pom.write_text(pom.read_text().replace("</project>", extra + "</project>"))
    audit, bodies = render(folder)
    assert "mvn" not in bodies["test"]
    assert {r.section for r in audit.guidance.commands} == {"build"}


@pytest.mark.parametrize(
    ("default_phase", "skip_named", "expected"),
    [
        ("test", "true", shell("mvn test")),
        ("none", "false", shell("mvn test")),
        ("none", "true", SINGLE_DISABLED),
    ],
    ids=["default-only", "named-only", "both-disabled"],
)
def test_surefire_test_step_if_any_execution_is_enabled(
    tmp_path, default_phase, skip_named, expected
):
    project = sample(
        tmp_path / "source",
        f"""<build><plugins><plugin><artifactId>maven-surefire-plugin</artifactId>
        <executions>
          <execution><id>default-test</id><phase>{default_phase}</phase></execution>
          <execution><id>extra</id><phase>test</phase><goals><goal>test</goal></goals>
            <configuration><skipTests>{skip_named}</skipTests></configuration>
          </execution>
        </executions></plugin></plugins></build>""",
    )
    audit, bodies = render(project)
    assert bodies["test"] == expected
    assert "test" in audit.missing and not audit.guidance.executions


def test_dependency_does_not_imply_tests_but_bound_surefire_supplies_a_step(tmp_path):
    project = sample(tmp_path / "a", package="")
    shutil.rmtree(project / "src/test")
    assert render(project)[1]["test"] == "未確認です。"
    pom = project / "pom.xml"
    pom.write_text(
        pom.read_text().replace(
            "</project>",
            """
      <build><plugins><plugin><artifactId>maven-surefire-plugin</artifactId></plugin></plugins></build></project>""",
        )
    )
    assert render(project)[1]["test"] == shell("mvn test")


@pytest.mark.parametrize("package", ["pom", "bundle", "${env.PACKAGING}"])
def test_no_default_command_for_unsupported_packaging(tmp_path, package):
    project = sample(tmp_path / "project", package=package)
    assert not render(project)[0].guidance.commands


def test_sibling_projects_are_not_a_reactor(tmp_path):
    sample(tmp_path / "lib")
    sample(tmp_path / "app", package="war")
    audit, bodies = render(tmp_path)
    assert bodies["build"] == shell("(cd app && mvn package)\n(cd lib && mvn package)")
    assert all("-pl" not in row.argv for row in audit.guidance.commands)


def test_maven_config_may_change_the_phases(tmp_path):
    project = sample(tmp_path / "project")
    (project / ".mvn").mkdir()
    (project / ".mvn/maven.config").write_text("-DskipTests=true")
    assert not render(project)[0].guidance.commands


@pytest.mark.parametrize("target", ["README.md", "audit.json", "evidence.json"])
def test_command_tampering_cannot_be_promoted(tmp_path, syntax, target):
    ctx = context()
    ctx.execution = None
    key = tmp_path / "record.json"
    key.write_text(ctx.model_dump_json())
    folder = tmp_path / "out"
    run(SOURCE, folder, context=key)
    assert (
        publication(run_verification(SOURCE, ctx, from_dir=folder))["decision"]
        == "PARTIAL"
    )
    file = folder / target
    if target == "README.md":
        text = file.read_text()
        assert "mvn -pl api -am test" in text
        file.write_text(text.replace("-pl api", "-pl batch"))
    else:
        data = json.loads(file.read_bytes())
        if target == "audit.json":
            data["guidance"]["commands"][1]["argv"][2] = "batch"
        else:
            data["lifecycles"][0]["test"] = "verify"
        file.write_text(json.dumps(data))
    assert (
        publication(run_verification(SOURCE, ctx, from_dir=folder))["decision"]
        == "REJECT"
    )


@pytest.mark.parametrize(
    ("args", "section", "expected"),
    [
        (["mvn", "test"], "test", SINGLE_DISABLED),
        (["./mvnw", "package"], "build", shell("mvn package")),
        (["mvn", "clean"], "build", shell("mvn package")),
        (["mvn", "verify", "clean"], "build", shell("mvn package")),
        (["mvn", "validate"], "build", shell("mvn package")),
        (["mvn", "-B", "verify"], "build", shell("mvn -B verify")),
    ],
)
def test_definition_needs_applicable_phase_and_launcher(
    tmp_path, args, section, expected
):
    source = sample(tmp_path / "source")
    pom = source / "pom.xml"
    pom.write_text(
        pom.read_text().replace(
            "</properties>", "<skipTests>true</skipTests></properties>"
        )
    )
    (source / "ci.json").write_text(
        json.dumps({"module": ".", "cwd": ".", "argv": args})
    )
    assert render(source)[1][section] == expected


def test_replaced_test_root_is_not_test_evidence(tmp_path):
    source = sample(
        tmp_path / "source",
        "<build><testSourceDirectory>specs</testSourceDirectory></build>",
    )
    assert render(source)[1]["test"] == "未確認です。"
    dest = source / "specs"
    dest.mkdir()
    (dest / "Check.java").write_text("class Check {}")
    assert render(source)[1]["test"] == shell("mvn test")


def test_many_test_modules_keep_one_copyable_command(tmp_path):
    from proofreadme.verification.claims import read_claims

    modules = [f"production{i}" for i in range(10)]
    entries = "".join(f"<module>{m}</module>" for m in modules)
    (tmp_path / "pom.xml").write_text(
        "<project><modelVersion>4.0.0</modelVersion><groupId>demo</groupId>"
        "<artifactId>parent</artifactId><version>1</version><packaging>pom</packaging>"
        f"<modules>{entries}</modules></project>"
    )
    for m in modules:
        root = sample(tmp_path / m)
        pom = root / "pom.xml"
        pom.write_text(
            pom.read_text().replace(
                "<artifactId>imports</artifactId>", f"<artifactId>{m}</artifactId>"
            )
        )
    shutil.rmtree(tmp_path / modules[-1] / "src/test")
    store = analyze(tmp_path)
    audit, files = generate(store)
    body = sections(files["README.md"])
    snippet = body["test"].split("```sh\n")[1].split("\n```")[0]
    assert max(map(len, snippet.splitlines())) <= 80
    assert (
        snippet.replace("\\\n", "") == "mvn -pl " + ",".join(modules[:-1]) + " -am test"
    )
    assert not read_claims(body, store, audit, files)
    body["test"] = body["test"].replace("\\\n", "\n")
    assert read_claims(body, store, audit, files) == {"test"}


@pytest.mark.parametrize(
    ("plugin", "managed", "activated", "expected"),
    [
        ("surefire", False, True, "test"),
        ("surefire", True, True, "test"),
        ("surefire", False, False, None),
        ("failsafe", True, True, "verify"),
        ("failsafe", True, False, "test"),
    ],
)
def test_inherited_test_instructions_without_execution(
    tmp_path, syntax, plugin, managed, activated, expected
):
    source = shutil.copytree(SOURCE, tmp_path / "source")

    def declare(path, config, management=False):
        pom = path / "pom.xml"
        plugins = (
            f"<plugins><plugin><artifactId>maven-{plugin}-plugin</artifactId>"
            f"{config}</plugin></plugins>"
        )
        if management:
            plugins = f"<pluginManagement>{plugins}</pluginManagement>"
        pom.write_text(
            pom.read_text().replace("</project>", f"<build>{plugins}</build></project>")
        )

    if plugin == "surefire":
        parent = "<configuration><skipTests>true</skipTests></configuration>"
        child = "<configuration><skipTests>false</skipTests></configuration>"
    else:
        parent = (
            "<executions><execution><id>it</id><goals><goal>integration-test</goal>"
            "<goal>verify</goal></goals></execution></executions>"
        )
        child = ""
    declare(source, parent, managed)
    if activated:
        declare(source / "api", child)
    ctx = context(source)
    ctx.execution = None
    record = tmp_path / "context.json"
    record.write_text(ctx.model_dump_json())
    folder = tmp_path / "out"
    run(source, folder, context=record)
    body = (
        sections((folder / "README.md").read_text())["test"].split("\n", 1)[1].strip()
    )
    assert body == (
        shell(f"mvn -pl api -am {expected}")
        if expected
        else (
            f"`api` は{DISABLED}\n\n- テスト用ソースの配置 [`api/src/test/java`](./api/src/test/java/)"
        )
    )
    checked = run_verification(source, ctx, from_dir=folder)
    assert publication(checked)["decision"] == "PARTIAL"
    assert not checked.report["executed_tests"]
