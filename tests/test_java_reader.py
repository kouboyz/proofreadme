import pytest

from proofreadme.analysis import extract
from proofreadme.analysis.scanner import scan
from proofreadme.generation import generate
from proofreadme.verification.binding import trace
from proofreadme.verification.checks import sections
from proofreadme.verification.claims import read_claims

SOURCE = """package demo.controller;
public class Export {
    private static final int PARTS = 8;
    public void run() {
        for (int part = 1; part <= PARTS; part++) {
            // 商品情報レコード取得
            var rows = query.findProducts(input.getStartDate(), input.getEndDate(), part);
            for (Product row : rows) {
                // 商品情報差分ファイル書き込み
                writer.writeFile(out, row);
            }
        }
    }
}"""


def sample(root, code=SOURCE, extra=""):
    src = root / "src/main/java/demo/controller/Export.java"
    src.parent.mkdir(parents=True)
    src.write_text(code)
    test = root / "src/test/java/ExportTest.java"
    test.parent.mkdir(parents=True)
    test.write_text("public class ExportTest {}")
    (root / "src/test/resources/features").mkdir(parents=True)
    (root / "pom.xml").write_text(f"""<project><modelVersion>4.0.0</modelVersion>
    <groupId>demo</groupId><artifactId>{root.name}</artifactId><version>1</version>
    <profiles><profile><id>local</id><activation><activeByDefault>true</activeByDefault></activation>
    {extra}</profile></profiles></project>""")


def draft(root):
    snapshot = scan(root)
    store = extract(snapshot)
    audit, files = generate(store)
    md = files["README.md"]
    assert trace(snapshot, store)
    assert not read_claims(sections(md), store, audit, files)
    return store, audit, files, md


def test_parallel_modules_are_summarized_with_real_paths(tmp_path):
    for name in ["books", "sales"]:
        sample(tmp_path / name)
    store, audit, files, md = draft(tmp_path)
    assert "商品情報を8" in md and "指定期間" in md
    assert "controller/" in md and "features/" in md and "logic/" not in md
    assert "mvn -f books/pom.xml -Plocal package" in md
    assert "mvn -f books/pom.xml -Plocal test" in md
    assert {"build", "test"} <= set(audit.missing)
    for old, new, key in [
        ("8", "9", "features"),
        ("controller/", "logic/", "tree"),
        ("books/pom.xml", "fake/pom.xml", "build"),
    ]:
        assert key in read_claims(sections(md.replace(old, new)), store, audit, files)


@pytest.mark.parametrize(
    "old,new",
    [
        ("row : rows", "row : other"),
        ("out, row", "out, another"),
        ("商品情報差分", "売上情報差分"),
        ("商品情報", "社外秘123"),
        ("for (Product", "rows = other; for (Product"),
    ],
)
def test_decline_unproven_flow(tmp_path, old, new):
    sample(tmp_path, SOURCE.replace(old, new))
    assert "差分ファイル" not in draft(tmp_path)[-1]


def test_skip_and_override(tmp_path):
    sample(tmp_path, extra="<properties><skipTests>true</skipTests></properties>")
    assert "-Plocal test" not in draft(tmp_path)[-1]
    (tmp_path / ".mvn").mkdir()
    (tmp_path / ".mvn/maven.config").write_text("-DskipTests")
    assert "-Plocal" not in draft(tmp_path)[-1]


def test_summary_only_accepts_bound_subject_count_and_output(tmp_path):
    import json

    from proofreadme.generation.descriptions import build_request, review
    from proofreadme.generation.menu import menu, selection_schema

    sample(tmp_path)
    store, audit, files, md = draft(tmp_path)
    request = build_request(None, store, None, None, audit, [1])
    prompt, decode = menu(request)
    fields = json.loads(prompt)
    assert "query_line" in prompt
    assert "query.findProducts" not in prompt

    def proposed(summary):
        picks = selection_schema(request)(
            ticket=request["request_id"],
            choices=[1] * len(fields["rows"]),
            summaries=[summary],
        )
        reply = decode(picks)
        return review(request, reply)

    valid = "商品情報を8区分に分けて検索し、差分ファイルに出力します。"
    overrides, _, rejected = proposed(valid)
    assert not rejected and valid in overrides["features"].text
    for invalid in (valid.replace("8", "9"), valid.replace("商品", "顧客")):
        overrides, accepted, rejected = proposed(invalid)
        assert "features" not in overrides
        assert all(row.field != "features" for row in accepted.descriptions)
        assert rejected == [{"index": 1, "reason": "unsupported_text"}]
        assert invalid not in str((accepted, rejected))
    assert "features" in read_claims(
        sections(
            md.replace("取得し、差分ファイルに書き込み", "検索し、差分ファイルに出力し")
        ),
        store,
        audit,
        files,
    )
    snapshot = scan(tmp_path)
    store.io_calls.clear()
    assert not trace(snapshot, store)


@pytest.mark.parametrize("change", ["part++", "break;"])
def test_nonuniform_loop_has_no_partition_claim(tmp_path, change):
    sample(tmp_path, SOURCE.replace("var rows", change + "; var rows"))
    assert "8区分" not in draft(tmp_path)[-1]


def test_no_default_example_for_a_second_default(tmp_path):
    sample(tmp_path)
    pom = tmp_path / "pom.xml"
    pom.write_text(
        pom.read_text().replace(
            "</profiles>",
            "<profile><id>other</id><activation><activeByDefault>true</activeByDefault></activation></profile></profiles>",
        )
    )
    assert "-Plocal" not in draft(tmp_path)[-1]


def test_regular_loop_is_not_a_partition_claim(tmp_path):
    sample(tmp_path, SOURCE.replace("part", "day").replace("PARTS", "DAYS"))
    md = draft(tmp_path)[-1]
    assert "8区分" not in md and "商品情報を取得" in md


def test_partial_evidence_stays_with_one_module(tmp_path):
    sample(tmp_path / "alpha")
    sample(tmp_path / "beta", SOURCE.replace("商品情報", "顧客情報"))
    store, audit, files, md = draft(tmp_path)
    assert "商品情報を8" in md and "顧客情報を8" in md
    assert "features" in read_claims(
        sections(md.replace("商品情報", "顧客情報")), store, audit, files
    )
    store.directories.remove("alpha/src/test/resources/features")
    assert not trace(scan(tmp_path), store)


@pytest.mark.parametrize(
    "old,new",
    [
        ("writer.writeFile(out, row)", "writer.writeFile(row = another, row)"),
        ("writer.writeFile(out, row)", "(row = another).writeFile(out, row)"),
        ("for (Product", "rows.add(rows.size()); for (Product"),
    ],
)
def test_modified_query_result_does_not_prove_an_export(tmp_path, old, new):
    sample(tmp_path, SOURCE.replace(old, new))
    store, _, _, md = draft(tmp_path)
    (call,) = next(iter(store.io_calls.values()))
    assert call.flow is None
    assert "[`writeFile`]" in md and "差分ファイル" not in md


@pytest.mark.parametrize(
    "code",
    [
        SOURCE.replace("part++)", "part++, part++)"),
        SOURCE.replace("part", "department").replace("PARTS", "DEPARTMENTS"),
    ],
)
def test_unsupported_loop_keeps_only_the_proven_export(tmp_path, code):
    sample(tmp_path, code)
    md = draft(tmp_path)[-1]
    assert "8区分" not in md and "商品情報を取得" in md


@pytest.mark.parametrize(
    "change",
    [
        {"name": "readFile"},
        {"query_line": 99},
        {"subject": "社外秘顧客情報"},
    ],
)
def test_reject_inconsistent_stored_export(tmp_path, change):
    from pydantic import ValidationError

    from proofreadme.analysis.evidence import EvidenceStore

    sample(tmp_path)
    store = extract(scan(tmp_path))
    data = store.model_dump()
    assert EvidenceStore.model_validate(data) == store
    (call,) = next(iter(data["io_calls"].values()))
    if "name" in change:
        call.update(change)
    else:
        call["flow"].update(change)
    with pytest.raises(ValidationError):
        EvidenceStore.model_validate(data)


@pytest.mark.parametrize("flag", [" true ", "TRUE"])
def test_second_default_profile_is_not_hidden_by_formatting(tmp_path, flag):
    sample(tmp_path)
    pom = tmp_path / "pom.xml"
    other = (
        f"<profile><id>other</id><activation><activeByDefault>{flag}</activeByDefault>"
        "</activation></profile>"
    )
    pom.write_text(pom.read_text().replace("</profiles>", other + "</profiles>"))
    assert "-Plocal" not in draft(tmp_path)[-1]


def test_local_test_example_respects_padded_plugin_name(tmp_path):
    sample(
        tmp_path,
        extra="<build><plugins><plugin><artifactId> maven-surefire-plugin </artifactId>"
        "<configuration><skipTests>true</skipTests></configuration>"
        "</plugin></plugins></build>",
    )
    md = draft(tmp_path)[-1]
    assert "-Plocal package" in md and "-Plocal test" not in md


@pytest.mark.parametrize("group", ["demo", "external"])
def test_local_profile_must_not_link_sibling_projects(tmp_path, group):
    sample(
        tmp_path / "alpha",
        extra=f"<dependencies><dependency><groupId>{group}</groupId>"
        "<artifactId>beta</artifactId><version>1</version></dependency></dependencies>",
    )
    sample(tmp_path / "beta")
    md = draft(tmp_path)[-1]
    assert ("-Plocal" in md) == (group == "external")
