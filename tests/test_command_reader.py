"""Fixed Markdown controls for reading commands, independent of the renderer."""

import json
import shutil
from pathlib import Path

import pytest
from reactor import SOURCE

from proofreadme.analysis import analyze
from proofreadme.verification.checks import selection
from proofreadme.verification.guidance import read_supplement

SINGLE = Path("fixtures/guidance/single/source")
LABEL = "設定上の手順（実行未確認）\n\n"
BUILD = "```sh\n(cd api && mvn -B verify)\n```"
SHARED = "ビルド時に実行（`api`、3件）。"


def reader(source, *, attested=False):
    store = analyze(source)
    audit = selection(store, None, omit_run=not attested)
    facts = {f.id: f for f in store.facts}

    def accepts(section, text):
        return read_supplement(text, section, store, audit, facts)[1]

    return accepts


def test_pom_command_requires_label_and_single_invocation():
    accepts = reader(SINGLE)
    test = LABEL + "```sh\nmvn test\n```"
    assert accepts("test", test)
    assert not accepts("build", test)
    assert not accepts("test", "未確認です。")
    assert not accepts("test", test.removeprefix(LABEL))
    assert not accepts("test", test + "\n\nテスト成功")
    assert not accepts("test", test.replace("sh", "bash"))
    assert not accepts("test", test.replace("mvn", "./mvnw"))
    assert not accepts("test", test.replace("test", "test\nmvn test"))


def test_test_sources_do_not_override_skip_setting(tmp_path):
    repo = shutil.copytree(SINGLE, tmp_path / "repo")
    pom = repo / "pom.xml"
    pom.write_text(
        pom.read_text().replace(
            "</properties>", "<skipTests>true</skipTests></properties>"
        )
    )
    accepts = reader(repo)
    declarations = """有効なテスト実行を確認できないため、コマンドは未掲載です（実行未確認）。

- テスト用ソースの配置 [`src/test/java`](./src/test/java/)
- JUnit Jupiter のテスト宣言 `trimsInput`
  [`src/test/java/demo/ImportTest.java`](./src/test/java/demo/ImportTest.java#L6)"""
    assert not accepts("test", declarations)
    declarations = declarations.split("\n- JUnit")[0]
    assert accepts("test", declarations)
    assert not accepts("test", "未確認です。")
    assert not accepts("test", declarations.replace("./src/", "./other/"))
    assert not accepts("test", declarations + "\n\nテスト成功")
    assert not accepts("test", LABEL + "```sh\nmvn test\n```")


@pytest.mark.parametrize("attested", [True, False])
def test_definition_is_labeled_and_success_requires_attestation(tmp_path, attested):
    repo = shutil.copytree(SOURCE, tmp_path / "repo")
    if not attested:
        ci = repo / "ci.json"
        record = json.loads(ci.read_bytes())
        ci.write_text(json.dumps({k: record[k] for k in ("module", "cwd", "argv")}))
    accepts = reader(repo, attested=attested)
    assert accepts("build", BUILD) is attested
    assert accepts("build", LABEL + BUILD) is not attested
    assert accepts("test", SHARED) is attested
    assert not accepts("test", SHARED.replace("api", "batch"))
    assert not accepts("test", SHARED.replace("3件", "0件"))


@pytest.mark.parametrize(
    "command",
    [
        "mvn -B verify",
        "(cd batch && mvn -B verify)",
        "(cd api && mvn verify -B)",
        "(cd api && mvn -B -Pdev verify)",
        "(cd api && mvn -B verify) && mvn install",
        "(cd api && mvn -B verify)\necho extra",
        "(cd api && mvn -B verify)\n```\n\n```sh\necho extra",
    ],
)
def test_reject_changed_execution_scope_or_tokens(command):
    accepts = reader(SOURCE, attested=True)
    assert accepts("build", BUILD)
    assert not accepts("build", f"```sh\n{command}\n```")


def test_skips_cannot_replace_test_execution_or_imply_success(tmp_path):
    repo = shutil.copytree(SOURCE, tmp_path / "repo")
    ci = repo / "ci.json"
    record = json.loads(ci.read_bytes())
    record.update(tests_run=0, tests_skipped=3)
    ci.write_text(json.dumps(record))
    accepts = reader(repo, attested=True)
    skipped = "- `api` の CI はテスト 3 件をスキップしました。\n\n"
    status = "CI で `api` のテスト実行数は 0 件です。成功は未確認です。"
    assert accepts("test", skipped + status)
    assert not accepts("test", status)
    assert not accepts("test", skipped + SHARED)
    assert not accepts("test", skipped.replace("3 件", "2 件") + status)


@pytest.mark.parametrize(
    "shown",
    [
        "mvn test",
        "./mvnw -pl api -am test",
        "mvn -pl api -am verify",
        "mvn -pl batch -am test",
        "mvn -pl api -am -Pdev test",
        "mvn -pl api -am test -DskipTests",
    ],
)
def test_consistent_but_unbacked_instruction_and_markdown(shown):
    store = analyze(SOURCE)
    audit = selection(store, None, omit_run=True)
    row = next(r for r in audit.guidance.commands if r.section == "test")
    row.argv = shown.split(" ")
    body = LABEL + f"```sh\n{shown}\n```"
    facts = {f.id: f for f in store.facts}
    assert read_supplement(body, "test", store, audit, facts)[1] is False


def test_sibling_order_and_scope_must_match_individually(tmp_path):
    for name in ("one", "two"):
        shutil.copytree(SINGLE, tmp_path / name)
    accepts = reader(tmp_path)
    first = "(cd one && mvn package)"
    second = "(cd two && mvn package)"
    block = LABEL + f"```sh\n{first}\n{second}\n```"
    assert accepts("build", block)
    assert not accepts("build", block.replace(first, second))
    assert not accepts("build", block.replace(first + "\n", ""))
    assert not accepts("build", block.replace("cd two", "cd ../two"))


def test_command_and_targets_cannot_be_reassigned_to_a_module_without_tests():
    store = analyze(SOURCE)
    audit = selection(store, None, omit_run=True)
    row = next(r for r in audit.guidance.commands if r.section == "test")
    row.targets = ["batch"]
    row.argv = ["mvn", "-pl", "batch", "-am", "test"]
    body = LABEL + "```sh\nmvn -pl batch -am test\n```"
    facts = {f.id: f for f in store.facts}
    assert read_supplement(body, "test", store, audit, facts)[1] is False


def test_profile_owner_may_be_the_aggregator(tmp_path):
    repo = shutil.copytree(SOURCE, tmp_path / "repo")
    pom = repo / "pom.xml"
    profile = "<profiles><profile><id>dev</id></profile></profiles>"
    pom.write_text(pom.read_text().replace("</project>", profile + "</project>"))
    wrapper = repo / "mvnw"
    wrapper.write_text("#!/bin/sh\nexit 42\n")
    wrapper.chmod(0o755)
    store = analyze(repo, maven_profile="dev")
    audit = selection(store, None, omit_run=True)
    facts = {f.id: f for f in store.facts}
    body = LABEL + "```sh\n./mvnw -pl api -am -Pdev test\n```"
    assert read_supplement(body, "test", store, audit, facts)[1]
    for flag in ("-Pdev ", "-am ", "-pl api "):
        changed = body.replace(flag, "")
        assert not read_supplement(changed, "test", store, audit, facts)[1]
