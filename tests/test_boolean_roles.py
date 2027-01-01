"""A predicate about a file cannot supply a claim that the file is retrieved."""

import pytest

from proofreadme.analysis import extract
from proofreadme.analysis.scanner import scan
from proofreadme.generation import generate
from proofreadme.generation.descriptions import Reply, build_request, review
from proofreadme.verification.binding import trace
from proofreadme.verification.checks import sections
from proofreadme.verification.claims import read_claims


def draft(root, body, *, prefix="", bases=""):
    source = root / "src/main/java/demo/Export.java"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text(
        f"package demo;{prefix}\npublic interface Export{bases} {{\n{body}\n}}"
    )
    snapshot = scan(root)
    store = extract(snapshot)
    audit, files = generate(store)
    assert trace(snapshot, store)
    md = files["README.md"]
    assert not read_claims(sections(md), store, audit, files)
    return store, audit, files, md


@pytest.mark.parametrize("kind", ["boolean", "Boolean", "java.lang.Boolean"])
def test_predicate_is_not_a_getter(tmp_path, kind):
    store, audit, files, md = draft(
        tmp_path, f"{kind} isInputFile();\n{kind} isOutputFile();"
    )
    assert "入力ファイル・出力ファイルの判定" in sections(md)["features"]
    assert "取得" not in md and "Export.java#L3" in md
    for bad in (md.replace("判定", "取得"), md.replace("#L3", "#L4")):
        assert "features" in read_claims(sections(bad), store, audit, files)


@pytest.mark.parametrize(
    ("body", "prefix", "bases"),
    [
        ("String isInputFile();", "", ""),
        ("boolean[] isInputFile();", "", ""),
        ("boolean isInputFile()[];", "", ""),
        ("boolean isInputFile(String name);", "", ""),
        ("boolean isInputFile(String... names);", "", ""),
        ("Boolean isInputFile();", "import other.Boolean;", ""),
        ("Boolean isInputFile();", "import unknown.*;", ""),
        ("Boolean isInputFile();", "interface Boolean {}", ""),
        ("Boolean isInputFile();", "", "<Boolean>"),
        ("<Boolean> Boolean isInputFile();", "", ""),
        ("class Boolean {} Boolean isInputFile();", "", ""),
        ("Boolean isInputFile();", "", " extends External"),
        (
            "Boolean isInputFile();",
            "interface Base { class Boolean {} }",
            " extends Base",
        ),
        ("boolean getInputFile();", "", ""),
    ],
)
def test_unproven_accessor_has_no_inferred_role(tmp_path, body, prefix, bases):
    _, _, _, md = draft(tmp_path, body, prefix=prefix, bases=bases)
    assert "demo.Export" in md and "入力ファイル" not in md


def test_same_label_does_not_steal_getter_link_or_form_a_pair(tmp_path):
    store, audit, files, md = draft(
        tmp_path,
        "boolean isInputFile();\nString getInputFile();\nvoid setOutputFile(String value);\nboolean isOutputFile();",
    )
    features = sections(md)["features"]
    assert "入力ファイルの取得" in features and "出力ファイルの設定" in features
    assert "入力ファイル・出力ファイルの判定" in features
    assert "取得と設定" not in features and "Export.java#L4" in features
    assert "出力ファイル" not in sections(md)["overview"]
    assert "features" in read_claims(
        sections(md.replace("#L4", "#L3")), store, audit, files
    )


def test_true_getter_and_setter_keep_their_roles(tmp_path):
    store, _, _, md = draft(
        tmp_path,
        "String getJobName();\nvoid setJobName(String name);\nString getStepName();",
    )
    assert "ジョブ名の取得と設定" in md and "ステップ名の取得" in md
    first = next(iter(store.public_members.values()))[0]
    assert first.model_dump() == {"name": "getJobName", "line": 3}


def test_ai_cannot_restore_old_getter_text(tmp_path):
    store, audit, _, _ = draft(tmp_path, "boolean isInputFile();")
    request = build_request(None, store, None, None, audit, [1])
    evidence = [
        e["public_members"] for e in request["evidence"] if "public_members" in e
    ]
    assert evidence and all(
        row == [{"name": "isInputFile", "line": 3}] for row in evidence
    )
    field = next(f for f in request["fields"] if f["target"] == "features")
    option = field["options"][0]
    reply = Reply.model_validate(
        {
            "version": "proposal-1",
            "request_id": request["request_id"],
            "features": [1],
            "descriptions": [
                {
                    "field": field["id"],
                    "text": option["text"].replace("判定", "取得"),
                    "evidence": option["evidence"],
                }
            ],
        }
    )
    _, accepted, rejected = review(request, reply)
    assert not accepted.descriptions
    assert rejected == [{"index": 0, "reason": "unsupported_text"}]


def test_old_evidence_without_predicate_proof_cannot_be_promoted(tmp_path):
    from proofreadme.analysis.evidence import EvidenceStore

    store, _, _, _ = draft(tmp_path, "boolean isInputFile();")
    data = store.model_dump()
    member = next(iter(data["public_members"].values()))[0]
    assert member.pop("predicate") is True
    old = EvidenceStore.model_validate(data)
    assert old.model_dump() == data
    assert "入力ファイル" not in generate(old)[1]["README.md"]
    assert not trace(scan(tmp_path), old)


def test_predicate_flag_cannot_be_set_on_a_getter(tmp_path):
    from pydantic import ValidationError

    from proofreadme.analysis.evidence import EvidenceStore

    store, _, _, _ = draft(tmp_path, "String getInputFile();")
    data = store.model_dump()
    next(iter(data["public_members"].values()))[0]["predicate"] = True
    with pytest.raises(ValidationError):
        EvidenceStore.model_validate(data)


def test_unreadable_peer_may_shadow_boolean(tmp_path):
    invalid = tmp_path / "src/main/java/demo/Boolean.java"
    invalid.parent.mkdir(parents=True)
    invalid.write_text("package demo; class Boolean {")
    _, _, _, md = draft(tmp_path, "Boolean isInputFile();\nboolean isOutputFile();")
    assert "入力ファイル" not in md and "出力ファイルの判定" in md


def test_qualified_boolean_ignores_unrelated_local_type(tmp_path):
    _, _, _, md = draft(
        tmp_path, "java.lang.Boolean isInputFile();", prefix="class Boolean {}"
    )
    assert "入力ファイルの判定" in md


def test_boolean_getter_of_state_keeps_existing_role(tmp_path):
    _, _, _, md = draft(tmp_path, "boolean getInitialized();")
    assert "初期化状態の取得" in md


@pytest.mark.parametrize(
    "kind",
    [
        "java.lang.@NotNull Boolean",
        "java.lang.@Flag(value = true) Boolean",
        "java . lang . Boolean",
        "java./* type */lang.Boolean",
    ],
)
def test_boxed_boolean_uses_java_type_name_not_source_spelling(tmp_path, kind):
    _, _, _, md = draft(
        tmp_path,
        f"{kind} getInputFile();\n{kind} isOutputFile();\n{kind}[] isFileName();",
    )
    assert "入力ファイル" not in md and "ファイル名" not in md
    assert "出力ファイルの判定" in md and "Export.java#L4" in md
