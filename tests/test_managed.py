"""The operator supplies before-images independently of the generated tree."""

import hashlib
import json
import shutil

import pytest
from reactor import SOURCE, context

from proofreadme.publication_report import publication
from proofreadme.single import run
from proofreadme.verification import Context, run_verification

START = b"<!-- proofreadme:start -->"
END = b"<!-- proofreadme:end -->"
NOTES = "# 手順\r\n\r\n```sh\r\nkeep-this\r\n```\r\n連絡先".encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def repo(tmp_path):
    return shutil.copytree(SOURCE, tmp_path / "source")


def record(repo, *, previous=None, initialize=True):
    data = context(repo).model_dump()
    path = repo / "README.md"
    data["managed"] = previous or {
        "initialize": initialize,
        "readme_sha256": sha(path.read_bytes()) if path.exists() else None,
        "managed_sha256": None,
        "images": {},
    }
    key = repo.parent / "context.json"
    key.write_text(json.dumps(data))
    return key


def verify(repo, key, out):
    return run_verification(
        repo, Context.model_validate_json(key.read_bytes()), from_dir=out
    )


@pytest.mark.parametrize("original", [None, b"", NOTES, NOTES + b"\r\n", b"keep\n"])
def test_scope_is_byte_exact_and_idempotent(repo, tmp_path, original, syntax):
    if original is not None:
        (repo / "README.md").write_bytes(original)
    key = record(repo)
    out = tmp_path / "first"
    summary = run(repo, out, context=key)
    data = (out / "README.md").read_bytes()
    assert data.startswith(original or b"")
    assert data.count(START) == data.count(END) == 1
    if original:
        assert data.endswith(b"\n") == original.endswith(b"\n")
    assert (repo / "README.md").exists() == (original is not None)
    manifest = summary["changes"]
    assert manifest["handwritten_changes"] == 0
    actual = {
        p.relative_to(out).as_posix(): sha(p.read_bytes())
        for p in out.rglob("*")
        if p.is_file() and p.suffix != ".json"
    }
    assert len(actual) > 1 and actual == manifest["files"]
    result = verify(repo, key, out)
    assert publication(result)["decision"] == "COMPLETE"
    assert manifest == result.report["changes"]
    assert not any("keep-this" in md for md, _ in syntax)
    for path in actual:
        (repo / path).parent.mkdir(exist_ok=True)
        shutil.copyfile(out / path, repo / path)
    next_key = record(repo, previous=manifest["next"])
    other = tmp_path / "second"
    second = run(repo, other, context=next_key)
    assert second["changes"]["files"] == actual
    assert second["changes"]["changed"] == []
    assert publication(verify(repo, next_key, other))["decision"] == "COMPLETE"


@pytest.mark.parametrize(
    "raw",
    [
        START,
        END,
        END + b"\n" + START,
        START + b"\n" + START + b"\n" + END + b"\n" + END,
        (START + b"\n" + END + b"\n") * 2,
        b"```md\n" + START + b"\n" + END + b"\n```",
        b"~~~\n" + START + b"\n" + END + b"\n~~~",
        b"```md\nopen",
        b"    " + START + b"\n    " + END,
        b"text " + START + b"\n" + END,
    ],
)
def test_ambiguous_boundaries_never_create_outputs(repo, tmp_path, raw):
    (repo / "README.md").write_bytes(raw)
    with pytest.raises(ValueError, match="managed_"):
        run(repo, tmp_path / "out", context=record(repo))
    assert not (tmp_path / "out").exists()


def test_no_implicit_adoption(repo, tmp_path):
    (repo / "README.md").write_bytes(NOTES)
    with pytest.raises(ValueError, match="managed_"):
        run(repo, tmp_path / "out", context=record(repo, initialize=False))
    (repo / "README.md").write_bytes(START + b"\nold\n" + END)
    with pytest.raises(ValueError, match="managed_"):
        run(repo, tmp_path / "out", context=record(repo))


def test_preserve_both_sides_and_reject_hand_edits(repo, tmp_path, syntax):
    head = NOTES + b"\r\n\r\n" + START + b"\r\n"
    tail = END + b"\r\n\r\nprivate-end"
    original = head + b"old\r\n" + tail
    (repo / "README.md").write_bytes(original)
    expected = {
        "initialize": False,
        "readme_sha256": sha(original),
        "managed_sha256": sha(b"old\r\n"),
        "images": {},
    }
    out = tmp_path / "out"
    key = record(repo, previous=expected)
    run(repo, out, context=key)
    content = (out / "README.md").read_bytes()
    assert content.startswith(head) and content.endswith(tail)
    assert publication(verify(repo, key, out))["decision"] == "COMPLETE"
    (repo / "README.md").write_bytes(original + b"x")
    assert publication(verify(repo, key, out))["decision"] == "REJECT"
    edited = head + b"manual\r\n" + tail
    (repo / "README.md").write_bytes(edited)
    expected["readme_sha256"] = sha(edited)
    with pytest.raises(ValueError, match="managed_"):
        run(repo, tmp_path / "another", context=record(repo, previous=expected))


@pytest.mark.parametrize(
    "change",
    [
        "handwriting",
        "removed_badge",
        "wrong_badge",
        "extra",
        "broken_link",
        "source_badge",
        "removed_marker",
    ],
)
def test_external_changes_fail_closed(repo, tmp_path, change, syntax):
    (repo / "README.md").write_bytes(NOTES)
    out = tmp_path / "out"
    key = record(repo)
    run(repo, out, context=key)
    readme = out / "README.md"
    img = next((out / "badges").glob("*.svg"))
    if change == "handwriting":
        readme.write_bytes(readme.read_bytes().replace(b"keep-this", b"drop-this"))
    if change == "removed_badge":
        img.unlink()
    if change == "wrong_badge":
        img.write_bytes(b"<svg/>")
    if change == "extra":
        (out / "review.md").write_text("private")
    if change == "broken_link":
        readme.write_bytes(readme.read_bytes().replace(b"badges/", b"absent/"))
    if change == "removed_marker":
        readme.write_bytes(readme.read_bytes().replace(START, b""))
    if change == "source_badge":
        (repo / "badges").mkdir()
        (repo / "badges" / img.name).write_text("old")
        key = record(repo)
        with pytest.raises(ValueError, match="managed_"):
            run(repo, tmp_path / "conflict", context=key)
    assert publication(verify(repo, key, out))["decision"] == "REJECT"


@pytest.mark.parametrize(
    "name", ["../outside.md", "%2e%2e/private", "missing.md", "nested/no.md", "link.md"]
)
def test_missing_or_unsafe_local_link(repo, tmp_path, name):
    (repo / "README.md").write_text(f"[Runbook]({name})\n")
    (repo / "link.md").symlink_to(tmp_path / "outside.md")
    (tmp_path / "outside.md").write_text("outside")
    with pytest.raises(ValueError, match="managed_link"):
        run(repo, tmp_path / "proposed", context=record(repo))
    assert not (tmp_path / "proposed").exists()


def test_local_links_and_no_network_for_remote_links(repo, tmp_path):
    (repo / "手順.md").write_text("steps")
    (repo / "README.md").write_text(
        "[手順](手順.md) と [参照](https://invalid.example/)\n"
    )
    assert (
        run(repo, tmp_path / "proposal", context=record(repo))["changes"][
            "handwritten_changes"
        ]
        == 0
    )


def test_reject_changed_source_image_and_audit_downgrade(repo, tmp_path, syntax):
    out = tmp_path / "initial"
    first = run(repo, out, context=record(repo))
    for path in first["changes"]["files"]:
        (repo / path).parent.mkdir(exist_ok=True)
        shutil.copyfile(out / path, repo / path)
    key = record(repo, previous=first["changes"]["next"])
    next_out = tmp_path / "next"
    run(repo, next_out, context=key)
    downgraded = context(repo)
    result = run_verification(repo, downgraded, from_dir=next_out)
    assert publication(result)["decision"] == "REJECT"
    next((repo / "badges").glob("*.svg")).write_bytes(b"manual")
    result = verify(repo, key, next_out)
    assert result.report["issues"] == ["managed_image_conflict"]
    assert publication(result)["decision"] == "REJECT"


def test_generate_cli_does_not_disclose_handwritten_content(
    repo, tmp_path, monkeypatch, capsys
):
    from proofreadme.__main__ import main

    (repo / "README.md").write_bytes(NOTES + b"\n\n" + END)
    key = record(repo)
    out = tmp_path / "out"
    monkeypatch.setattr(
        "sys.argv",
        [
            "proofreadme",
            "generate",
            "--repo",
            str(repo),
            "--context",
            str(key),
            "--output-dir",
            str(out),
        ],
    )
    with pytest.raises(SystemExit, match="2"):
        main()
    message = capsys.readouterr()
    assert "managed_boundary" in message.err
    assert "keep-this" not in message.err + message.out
    assert not out.exists()


@pytest.mark.parametrize(
    "markup", ["![Logo]()", "![Logo](api/)", "[Guide](POM.XML)", "![Alt](pom.xml/)"]
)
def test_local_destinations_match_repository_entries(repo, markup):
    from proofreadme.managed import check_links

    check_links(repo, "[API guide](api/)", {})
    with pytest.raises(ValueError, match="managed_link"):
        check_links(repo, markup, {})


def test_live_change_manifest_cannot_be_mutated_after_checks(repo, tmp_path, syntax):
    key = record(repo)
    out = tmp_path / "initial"
    run(repo, out, context=key)
    result = verify(repo, key, out)
    assert publication(result)["decision"] == "COMPLETE"
    changes = result.report["changes"]
    changes["files"]["review.md"] = "0" * 64
    changes["changed"].append("review.md")
    changes["handwritten_changes"] = 1
    assert publication(result)["decision"] == "REJECT"


def test_temporarily_unused_badges_keep_their_verified_identity(repo):
    from proofreadme.managed import Managed, propose

    with_logo = {"README.md": "![logo](badges/logo.svg)\n", "badges/logo.svg": "<svg/>"}
    plain = {"README.md": "plain\n"}
    spec = Managed(initialize=True, readme_sha256=None, managed_sha256=None, images={})
    for files in [with_logo, plain, with_logo]:
        proposal, changes = propose(repo, spec, files)
        for name, content in proposal.items():
            (repo / name).parent.mkdir(exist_ok=True)
            (repo / name).write_bytes(content.encode())
        spec = Managed.model_validate(changes["next"])
    assert changes["changed"] == ["README.md"]
