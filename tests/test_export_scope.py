"""A query, a matching comment and a loop alone do not prove a batch export."""

import shutil

import pytest
from reactor import SOURCE, context

from proofreadme.analysis import analyze
from proofreadme.generation import generate
from proofreadme.generation.descriptions import build_request
from proofreadme.publication_report import publication
from proofreadme.single import run
from proofreadme.verification import run_verification

LOOP = """// 商品情報レコード取得
        var rows = query.findProducts();
        for (String row : rows) {
            // 商品情報差分ファイル書き込み
            writer.writeFile(row);
        }"""
MAIN = "public static void main(String[] args)"
STUB = """private static String[] findProducts() { return new String[]{"x"}; }
    private static void writeFile(String value) {}"""


def java(root, methods):
    path = root / "src/main/java/demo/web/Export.java"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("package demo.web;\npublic class Export {\n" + methods + "\n}\n")


def preview(root, methods):
    java(root, methods)
    store = analyze(root)
    audit, files = generate(store)
    request = build_request(None, store, None, None, audit, [1])
    return store, files["README.md"], str(request)


LOCAL = LOOP.replace("query.", "").replace("writer.", "")
UNREACHABLE = (
    MAIN
    + " {}\nprivate static void archive() { if (false) {\n"
    + LOCAL
    + "\n} }\n"
    + STUB
)
FLAGS = """public boolean isInputFile() { return false; }
    public boolean isOutputFile() { return true; }"""


@pytest.mark.parametrize(
    "methods,expected,misleading,old_line",
    [
        (
            UNREACHABLE,
            "Export.main",
            "商品情報",
            "- [`api`](./api/src/main/java/demo/web/Export.java#L6) で商品情報を取得し、差分ファイルに書き込みます。",
        ),
        (
            FLAGS,
            "入力ファイル・出力ファイルの判定",
            "ファイルの取得",
            "- `api` の [`Export`](./api/src/main/java/demo/web/Export.java#L3) は入力ファイル・出力ファイルの取得に使うメソッドを公開しています。",
        ),
    ],
    ids=["unreachable", "predicate"],
)
def test_only_grounded_feature_can_pass_publication(
    tmp_path, pipeline_syntax, methods, expected, misleading, old_line
):
    src = shutil.copytree(SOURCE, tmp_path / "src")
    java(src / "api", methods)
    ctx = context(src)
    out = tmp_path / "out"
    record = tmp_path / "ctx.json"
    record.write_text(ctx.model_dump_json())
    run(src, out, context=record)
    result = run_verification(src, ctx, from_dir=out)
    assert publication(result)["decision"] == "COMPLETE"
    readme = out / "README.md"
    text = readme.read_text()
    assert expected in text and misleading not in text
    assert "差分ファイル" not in text and "ファイルの出力" not in text
    assert not result.store.io_calls
    # Substitute the old claim, including the correct declaration/query link.
    features = text.partition("## 主要機能")[2].partition("## ディレクトリ")[0]
    (current,) = [
        line
        for line in features.splitlines()
        if line.startswith("- ") and "Export" in line
    ]
    readme.write_text(text.replace(current, old_line))
    changed = run_verification(src, ctx, from_dir=out)
    assert publication(changed)["decision"] == "REJECT"
    assert "claim_mismatch" in changed.report["issues"]


@pytest.mark.parametrize(
    "wrapper",
    [
        "private static void unused() { %s }",
        MAIN + " {} public static void unused() { %s }",
        MAIN + " { if (false) { %s } }",
        MAIN + " { if (true) { } else { %s } }",
        MAIN + " { if (args.length > 0) { %s } }",
        MAIN + " { for (int i = 1; i <= 0; ++i) { %s } }",
        MAIN + " { return; %s }",
        "private static final boolean ENABLED = false; "
        + MAIN
        + " { if (ENABLED) { %s } }",
    ],
)
def test_do_not_promote_unproven_flow_to_fact_or_model_hint(tmp_path, wrapper):
    store, md, request = preview(tmp_path, wrapper % ("\n" + LOOP + "\n"))
    assert not any(c.flow for calls in store.io_calls.values() for c in calls)
    for value in (md, request):
        assert "商品情報" not in value and "差分ファイル" not in value


@pytest.mark.parametrize(
    "head",
    [
        "public void run()",
        MAIN,
        MAIN + " { archive(); } private static void archive()",
    ],
)
def test_public_flow_and_resolved_helper_still_have_citations(tmp_path, head):
    store, md, request = preview(tmp_path, head + " {\n" + LOOP + "\n}")
    assert "商品情報を取得し、差分ファイルに書き込みます" in md
    assert "./src/main/java/demo/web/Export.java#L5" in md
    assert "商品情報" in request
    assert next(iter(store.io_calls.values()))[0].flow.query_line == 5


def test_empty_local_writer_is_only_a_call_site(tmp_path):
    code = MAIN + " {\n" + LOOP.replace("writer.", "") + "\n}\n" + STUB
    _, md, request = preview(tmp_path, code)
    assert "[`writeFile`]" in md
    assert "差分ファイル" not in md + request


def test_dead_first_call_cannot_hide_a_live_flow(tmp_path):
    code = MAIN + " { if (/*disabled*/ false) writer.writeFile(null);\n" + LOOP + "\n}"
    _, md, _ = preview(tmp_path, code)
    assert "商品情報を取得し、差分ファイルに書き込みます" in md
    assert "./src/main/java/demo/web/Export.java#L5" in md


@pytest.mark.parametrize(
    "receiver", ["Export.", "demo.web.Export.", "(this).", "new Export()."]
)
def test_same_class_writer_is_not_proven_by_receiver_spelling(tmp_path, receiver):
    code = "public void run() {\n" + LOOP.replace("writer.", receiver) + "\n}\n" + STUB
    _, md, prompt = preview(tmp_path, code)
    assert "[`writeFile`]" in md
    assert "差分ファイル" not in md + prompt


@pytest.mark.parametrize(
    "prefix",
    [
        "if (true) return;",
        "if (false) { } else { throw new IllegalStateException(); }",
        "if (flag) return; else return;",
        "try {return;} finally {}",
    ],
)
def test_no_export_after_unconditional_exit(tmp_path, prefix):
    _, md, prompt = preview(tmp_path, MAIN + " { " + prefix + "\n" + LOOP + "\n}")
    assert "差分ファイル" not in md + prompt


@pytest.mark.parametrize(
    "expr", ["(false) && writer.writeFile(null)", "true || writer.writeFile(null)"]
)
def test_skipped_short_circuit_operand_is_not_a_call(tmp_path, expr):
    _, md, _ = preview(
        tmp_path, MAIN + " { boolean skip = " + expr + ";\n" + LOOP + "\n}"
    )
    assert "商品情報を取得し、差分ファイルに書き込みます" in md


def test_unused_public_method_cannot_hide_entry(tmp_path):
    code = (
        "public void unused() { writer.writeFile(null); }\n"
        + MAIN
        + " {\n"
        + LOOP
        + "\n}"
    )
    _, md, _ = preview(tmp_path, code)
    assert "商品情報を取得し、差分ファイルに書き込みます" in md


def test_same_line_overload_is_not_the_entry(tmp_path):
    code = MAIN + " {} public static void main(int arg) {\n" + LOOP + "\n}"
    _, md, prompt = preview(tmp_path, code)
    assert "差分ファイル" not in md + prompt


def test_private_helper_called_by_library_method(tmp_path):
    code = "public void run() { archive(); } private void archive() {\n" + LOOP + "\n}"
    _, md, _ = preview(tmp_path, code)
    assert "商品情報を取得し、差分ファイルに書き込みます" in md
