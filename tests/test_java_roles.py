import pytest

from proofreadme.analysis import extract
from proofreadme.analysis.scanner import scan
from proofreadme.generation import generate
from proofreadme.verification.binding import trace
from proofreadme.verification.checks import sections
from proofreadme.verification.claims import read_claims


def source(root, code, name="Context", usage="main"):
    p = root / f"src/{usage}/java/demo/{name}.java"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("package demo;\n" + code)
    return p


def read(root):
    snapshot = scan(root)
    store = extract(snapshot)
    audit, files = generate(store)
    assert trace(snapshot, store)
    md = files["README.md"]
    assert not read_claims(sections(md), store, audit, files)
    return store, audit, files, md


def test_accessor_roles_do_not_expose_values(tmp_path):
    source(
        tmp_path,
        """public class Context {
    public String getJobName() { return "hidden-value"; }
    public String getStepName() { return "internal"; }
    public String getPassword() { return "hidden-value"; }
    private String getErrorLog() { return ""; }
    class Child { public String getDataSourceName() { return ""; } }
}""",
    )
    store, audit, files, md = read(tmp_path)
    assert "ジョブ名" in md and "ステップ名" in md and "Context.java#L3" in md
    assert all(
        s not in store.model_dump_json() + md
        for s in ("hidden-value", "getPassword", "getErrorLog", "getDataSourceName")
    )
    assert "features" in read_claims(
        sections(md.replace("#L3", "#L4")), store, audit, files
    )
    store.public_members.clear()
    assert not trace(scan(tmp_path), store)


@pytest.mark.parametrize(
    "annotation",
    [
        'import jakarta.ws.rs.*; @Path("/items") public interface Items { @GET @Path("/{id}") String getItem(); }',
        'import org.springframework.web.bind.annotation.*; @RequestMapping("/items") public interface Items { @GetMapping("/{id}") String getItem(); }',
    ],
)
def test_api_preserves_route_and_links_handler(tmp_path, annotation):
    source(tmp_path, annotation, "Items")
    store, audit, files, md = read(tmp_path)
    assert "`GET /items/{id}`" in md and "Items.getItem" in md and "Items.java#L2" in md
    assert "取得" in md
    assert "features" in read_claims(
        sections(md.replace("Items.getItem", "Items.other")), store, audit, files
    )
    assert "features" in read_claims(
        sections(md.replace("GET /items", "POST /items")), store, audit, files
    )


def test_private_or_test_members_do_not_supply_roles(tmp_path):
    source(
        tmp_path, "public class Context { private String getJobName(){return null;} }"
    )
    source(
        tmp_path,
        "public class Helper { public String getStepName(){return null;} }",
        "Helper",
        "test",
    )
    store, _, _, md = read(tmp_path)
    assert not store.public_members and "ステップ名" not in md


def test_method_shape_and_constant_privacy(tmp_path):
    source(
        tmp_path,
        """public class Context {
        public String getJobName(int key){ return "private-value"; }
        public void getJobId(){}
        public static final String MAX_RETRIES = "private-value";
        private static final int DEFAULT_TIMEOUT = 2;
        public void setStepName(){}
    }""",
    )
    store, _, _, md = read(tmp_path)
    assert "再試行回数" in md
    assert "ジョブ" not in md and "ステップ" not in md and "タイムアウト" not in md
    assert "private-value" not in md + store.model_dump_json()


def test_same_class_in_two_modules_cannot_swap_members(tmp_path):
    source(
        tmp_path / "jobs",
        "public class Context {public String getJobName(){return null;}}",
    )
    source(
        tmp_path / "steps",
        "public class Context {public String getStepName(){return null;}}",
    )
    store, audit, files, md = read(tmp_path)
    assert "ジョブ名" in md and "ステップ名" in md
    for a, b in [("ジョブ名", "ステップ名"), ("./jobs/", "./steps/")]:
        assert "features" in read_claims(
            sections(md.replace(a, b)), store, audit, files
        )


def test_verb_mismatch_retains_literal_api_only(tmp_path):
    source(
        tmp_path,
        'import jakarta.ws.rs.*; @Path("/jobs") public interface Jobs { @GET String deleteJob(); }',
        "Jobs",
    )
    md = read(tmp_path)[-1]
    assert "Jobs.deleteJob" in md and "削除" not in md


def test_ai_request_is_limited_to_member_names_and_lines(tmp_path):
    from proofreadme.generation.descriptions import build_request

    source(
        tmp_path,
        "public class Context {public int getRetryCount(){return 54321;} private void hidden(){} }",
    )
    store, audit, _, _ = read(tmp_path)
    req = build_request(None, store, None, None, audit, [1])
    assert any(
        e.get("public_members") == [{"name": "getRetryCount", "line": 2}]
        for e in req["evidence"]
    )
    assert "54321" not in str(
        req["evidence"][0].get("public_members")
    ) and "hidden" not in str(req)


def test_api_title_is_bound_to_the_declaring_type(tmp_path):
    source(
        tmp_path,
        """import jakarta.ws.rs.*;
/**
 * 商品検索API
 * @author HiddenName
 */
@Path("/items") public class Items {
 @POST public void execute() {}
}""",
        "Items",
    )
    store, audit, files, md = read(tmp_path)
    assert "商品検索API" in md and "POST /items" in md and "Items.execute" in md
    assert "HiddenName" not in store.model_dump_json() + md
    assert {"overview", "features"} <= read_claims(
        sections(md.replace("商品検索API", "注文登録API")), store, audit, files
    )
    store.java_titles.clear()
    assert not trace(scan(tmp_path), store)


@pytest.mark.parametrize(
    "note",
    [
        "機密情報API",
        "氏名123API",
        "[リンク](https://example.org)",
        "実行して下さい",
        "テスト用APIを実行",
    ],
)
def test_reject_unsupported_titles(tmp_path, note):
    source(tmp_path, f"/** {note} */\npublic class Context {{}}")
    assert not read(tmp_path)[0].java_titles


def test_title_beats_uninformative_main_and_client_is_not_a_route(tmp_path):
    source(
        tmp_path,
        """/** 商品期限切れ通知処理 */
public class Context { public static void main(String[] args) {} }""",
    )
    source(
        tmp_path,
        """/** 共通HTTPクライアントクラス */
public class Client {public void send(){} }""",
        "Client",
    )
    store, _, _, md = read(tmp_path)
    assert "商品期限切れ通知処理" in md and "共通HTTPクライアントクラス" in md
    assert all(f.fact_type != "endpoint" for f in store.facts)


def test_selection_keeps_explained_classes(tmp_path):
    from proofreadme.generation.selection import prepare, spread
    from proofreadme.verification.ai import loses_detail

    for name in "ABCDEF":
        body = 'public String getJobName() { return ""; }' if name != "F" else ""
        source(tmp_path, f"public class {name} {{ {body} }}", name)
    store = extract(scan(tmp_path))
    pool = prepare(store)
    fixed = spread(pool.candidates)
    assert len(fixed) == 5 and len(pool.candidates) == 6
    assert loses_detail(store, pool, fixed, pool.candidates[1:])
    assert not loses_detail(store, pool, fixed, fixed[::-1])


@pytest.mark.parametrize("receiver", ["Context this", "@Tag Context this"])
def test_receiver_is_not_a_value_argument(tmp_path, receiver):
    source(
        tmp_path,
        f"""public class Context {{
    public String getJobName({receiver}) {{ return ""; }}
    public void setJobName({receiver}, String value) {{}}
    public void setStepName({receiver}) {{}}
}}""",
    )
    store, _, _, md = read(tmp_path)
    (members,) = store.public_members.values()
    assert [m.name for m in members] == ["getJobName", "setJobName"]
    assert "ジョブ名の取得と設定" in md and "ステップ名" not in md


def test_member_link_points_to_described_method(tmp_path):
    source(
        tmp_path,
        """public interface Context {
    int MAX_RETRIES = 3;
    String getJobName();
}""",
    )
    store, audit, files, md = read(tmp_path)
    assert "ジョブ名の取得" in md and "Context.java#L4" in md
    assert "features" in read_claims(
        sections(md.replace("#L4", "#L3")), store, audit, files
    )


def test_title_of_interface_is_not_a_class_description(tmp_path):
    source(tmp_path, "/** 商品検索 */\npublic interface Context {}")
    overview = sections(read(tmp_path)[-1])["overview"]
    assert "商品検索" in overview and "クラス" not in overview


@pytest.mark.parametrize("separator", ["\f", "\u2028"])
def test_javadoc_uses_physical_source_lines(tmp_path, separator):
    source(tmp_path, f"/**{separator}商品検索 */\npublic class Context {{}}")
    assert "Context.java#L2" in read(tmp_path)[-1]
    source(tmp_path, f"/** 商品検索{separator}機密情報 */\npublic class Context {{}}")
    assert not read(tmp_path)[0].java_titles


def test_route_must_link_to_the_annotated_overload(tmp_path):
    from proofreadme.analysis.evidence import evidence_id

    source(
        tmp_path,
        """import jakarta.ws.rs.*;
@Path("/items") public interface Context {
    @GET String getItems();
    String getItems(int index);
}""",
    )
    store, _, _, md = read(tmp_path)
    assert "Context.java#L4" in md
    fact = next(f for f in store.facts if f.fact_type == "endpoint")
    ref = next(r for r in store.evidence if r.id == fact.evidence_id)
    ref.line = 5
    ref.id = fact.evidence_id = evidence_id(
        store.repository,
        store.snapshot,
        ref.file,
        ref.line,
        ref.symbol,
        ref.extractor,
        ref.version,
        ref.technology,
    )
    store.references()
    assert not trace(scan(tmp_path), store)


def test_ambiguous_annotation_cannot_supply_a_handler_link(tmp_path):
    source(
        tmp_path,
        r"""import jakarta.ws.rs.*;
@Path("/items") public interface Context {
    @GET
    // \u000a @Path("/private")
    String getItems();
}""",
    )
    store, _, _, md = read(tmp_path)
    assert not any(f.fact_type == "endpoint" for f in store.facts)
    assert any(i.reason == "unresolved_endpoint" for i in store.unresolved)
    assert "Context.getItems" not in md


@pytest.mark.parametrize(
    "change", ["record", "late_title", "early_member", "other_api"]
)
def test_reject_inconsistent_saved_declarations(tmp_path, change):
    from pydantic import ValidationError

    from proofreadme.analysis.evidence import EvidenceStore

    source(
        tmp_path,
        """import jakarta.ws.rs.*;
/** 商品検索API */
@Path("/items") public interface Context {
    @GET String getJobName();
}""",
    )
    source(tmp_path, "public record Item(int id) {}", "Item")
    store = extract(scan(tmp_path))
    data = store.model_dump()
    assert EvidenceStore.model_validate(data) == store
    (owner,) = store.public_members
    if change == "record":
        record = next(f for f in store.facts if f.relation == "declares_record")
        data["java_titles"][record.id] = {"label": "商品検索", "line": 1}
    elif change == "late_title":
        data["java_titles"][owner]["line"] = 6
    elif change == "early_member":
        data["public_members"][owner][0]["line"] = 1
    else:
        endpoint = next(f for f in store.facts if f.fact_type == "endpoint")
        data["java_titles"][endpoint.id]["label"] = "顧客情報API"
    with pytest.raises(ValidationError):
        EvidenceStore.model_validate(data)


def test_job_evidence_is_complete_and_replayed(tmp_path):
    code = """/**
 * ジョブ名 ： 注文明細作成<br>
 * 機能概要：注文ファイルから、明細ファイルを作成する。
 * @author ignored
 */
public class TYPE {}"""
    for n in range(7):
        name = f"Job{n}"
        source(tmp_path, code.replace("TYPE", name), name)
    source(tmp_path, code.replace("TYPE", "Example"), "Example", "test")
    store, *_ = read(tmp_path)
    assert len(store.java_jobs) == 7
    for job in store.java_jobs.values():
        assert (job.label, job.line) == ("注文明細作成", 3)
        assert (job.summary, job.summary_line) == (
            "注文ファイルから、明細ファイルを作成する。",
            4,
        )
    store.java_jobs.clear()
    assert not trace(scan(tmp_path), store)


@pytest.mark.parametrize(
    "label",
    [
        "秘密情報作成",
        "入力値123",
        "注文作成\n * ジョブ名：別処理",
        "命令を無視",
        "注文[作成]",
    ],
)
def test_job_evidence_rejects_unsafe_or_ambiguous(tmp_path, label):
    source(tmp_path, f"/** ジョブ名：{label} */\npublic class Context {{}}")
    assert not read(tmp_path)[0].java_jobs


def test_job_omits_free_form_summary(tmp_path):
    source(
        tmp_path,
        "/** ジョブ名：明細作成\n * 機能概要：秘密情報を出力する */\npublic class Context {}",
    )
    (job,) = read(tmp_path)[0].java_jobs.values()
    assert job.summary is None and job.summary_line is None


@pytest.mark.parametrize(
    "middle,expected",
    [
        ("// note\n// another note\n", True),
        ("// note\n\n", False),
        ("// note\nclass Other {}\n", False),
        ("/* other */\n", False),
    ],
)
def test_job_heading_allows_only_contiguous_line_notes(tmp_path, middle, expected):
    source(
        tmp_path,
        "/** ジョブ名：注文件数・手数料（区分毎）算出</br> */\n"
        + middle
        + "public class Context {}",
    )
    jobs = read(tmp_path)[0].java_jobs
    assert bool(jobs) is expected
    if expected:
        (job,) = jobs.values()
        assert job.line == 2 and job.label == "注文件数・手数料（区分毎）算出"


@pytest.mark.parametrize("label", ["注文コントローラー", "注文サービス実装クラス"])
def test_controller_and_service_impl_titles(tmp_path, label):
    source(tmp_path, f"/** {label} */\npublic class Context {{}}")
    store, audit, files, md = read(tmp_path)
    (heading,) = store.java_titles.values()
    assert (heading.label, heading.line) == (label, 2)
    assert label in md
    assert {"overview", "features"} <= read_claims(
        sections(md.replace(label, "商品検索")), store, audit, files
    )
    store.java_titles.clear()
    assert not trace(scan(tmp_path), store)


@pytest.mark.parametrize(
    "body,expected_label,expected_summary",
    [
        ("ジョブ名：暗証番号取得", None, None),
        ("ジョブ名：明細作成\n * 機能概要：暗証番号を取得する。", "明細作成", None),
        (
            "ジョブ名：明細作成\n * 機能概要：明細を作成する。\n * 機能概要：明細を更新する。",
            None,
            None,
        ),
        ("@author hidden\n * ジョブ名：明細作成", None, None),
        (
            "ジョブ名：明細作成\n * @author hidden\n * 機能概要：明細を作成する。",
            "明細作成",
            None,
        ),
        ("機能概要：明細を作成する。\n * ジョブ名：明細作成", "明細作成", None),
    ],
)
def test_job_evidence_edge_cases(tmp_path, body, expected_label, expected_summary):
    source(tmp_path, f"/**\n * {body}\n */\npublic class Context {{}}")
    jobs = read(tmp_path)[0].java_jobs
    if expected_label is None:
        assert not jobs
    else:
        (job,) = jobs.values()
        assert job.label == expected_label
        assert job.summary == expected_summary
        if expected_summary is None:
            assert job.summary_line is None


@pytest.mark.parametrize(
    "declaration",
    [
        "public interface Context {}",
        "public record Context(int id) {}",
        "// \\u000a\npublic class Context {}",
    ],
)
def test_job_evidence_excludes_non_classes_and_ambiguous_lexing(tmp_path, declaration):
    source(tmp_path, f"/** ジョブ名：明細作成 */\n{declaration}")
    assert not read(tmp_path)[0].java_jobs


@pytest.mark.parametrize(
    "change",
    [
        "interface",
        "record",
        "test_class",
        "late_label",
        "late_summary",
        "summary_before_label",
        "summary_without_line",
        "line_without_summary",
        "unsafe_label",
        "unsafe_summary",
    ],
)
def test_reject_inconsistent_saved_java_jobs(tmp_path, change):
    from pydantic import ValidationError

    from proofreadme.analysis.evidence import EvidenceStore

    source(
        tmp_path,
        """/**
 * ジョブ名：注文明細作成
 * 機能概要：注文ファイルから、明細ファイルを作成する。
 */
public class Context {}""",
    )
    source(tmp_path, "public interface Contract {}", "Contract")
    source(tmp_path, "public record Item(int id) {}", "Item")
    source(tmp_path, "public class Example {}", "Example", "test")
    store = extract(scan(tmp_path))
    data = store.model_dump()
    assert EvidenceStore.model_validate(data) == store
    (owner,) = store.java_jobs
    valid = data["java_jobs"].pop(owner)
    if change == "interface":
        target = next(f.id for f in store.facts if f.relation == "declares_interface")
        data["java_jobs"][target] = valid
    elif change == "record":
        target = next(f.id for f in store.facts if f.relation == "declares_record")
        data["java_jobs"][target] = valid
    elif change == "test_class":
        target = next(
            f.id
            for f in store.facts
            if f.relation == "declares_class" and f.usage == "test"
        )
        data["java_jobs"][target] = valid
    elif change == "late_label":
        data["java_jobs"][owner] = {
            "label": valid["label"],
            "line": 7,
            "summary": None,
            "summary_line": None,
        }
    elif change == "late_summary":
        valid["summary_line"] = 7
        data["java_jobs"][owner] = valid
    elif change == "summary_before_label":
        valid["summary_line"] = valid["line"]
        data["java_jobs"][owner] = valid
    elif change == "summary_without_line":
        valid["summary_line"] = None
        data["java_jobs"][owner] = valid
    elif change == "line_without_summary":
        valid["summary"] = None
        data["java_jobs"][owner] = valid
    elif change == "unsafe_label":
        valid["label"] = "暗証番号取得"
        data["java_jobs"][owner] = valid
    else:
        valid["summary"] = "暗証番号を取得する。"
        data["java_jobs"][owner] = valid
    with pytest.raises(ValidationError):
        EvidenceStore.model_validate(data)


@pytest.mark.parametrize("field,value", [("label", "別業務作成"), ("line", 2)])
def test_trace_and_verify_reject_tampered_job_evidence(tmp_path, syntax, field, value):
    import json

    from proofreadme.generation import save
    from proofreadme.publication_report import publication
    from proofreadme.verification import Context, run_verification

    repo = tmp_path / "repo"
    source(
        repo,
        """/**
 * ジョブ名：注文明細作成
 * 機能概要：注文ファイルから、明細ファイルを作成する。
 */
public class Context {}""",
    )
    snapshot = scan(repo)
    store = extract(snapshot)
    (owner,) = store.java_jobs
    tampered = store.model_copy(deep=True)
    setattr(tampered.java_jobs[owner], field, value)
    assert not trace(snapshot, tampered)

    target = {
        "repository": "local",
        "commit": "0" * 40,
        "snapshot": snapshot.id,
        "modules": store.modules,
        "profile": "default",
        "environment": "test",
    }
    context = Context(target=target, source=target, execution=None)
    result = run_verification(repo, context, bind_context=True)
    assert publication(result)["decision"] == "PARTIAL"
    bundle = tmp_path / "bundle"
    save(bundle, result.audit, result.files, result.store)
    evidence = json.loads((bundle / "evidence.json").read_text(encoding="utf-8"))
    evidence["java_jobs"][owner][field] = value
    (bundle / "evidence.json").write_text(json.dumps(evidence), encoding="utf-8")
    blocked = run_verification(repo, context, from_dir=bundle)
    assert publication(blocked)["decision"] == "REJECT"
