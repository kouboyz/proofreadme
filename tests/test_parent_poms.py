"""Independent synthetic controls for the acquisition and cache boundaries."""

import hashlib
import json
import os
import socket

import pytest

from proofreadme import parent_poms
from proofreadme.parent_poms import ParentPin, pins, read_pom
from tools import fetch_parents

GAV = "org.example:demo-parent:1.2.3"
PATH = "/maven2/org/example/demo-parent/1.2.3/demo-parent-1.2.3.pom"
URL = "https://repo.maven.apache.org" + PATH
BODY = b"<project>\r\n</project>\r\n"
LIMIT = 2 * 1024 * 1024


def approved(data=BODY):
    return ParentPin(gav=GAV, url=URL, sha256=hashlib.sha256(data).hexdigest())


@pytest.fixture
def manifest(tmp_path, monkeypatch):
    path = tmp_path / "approved.json"
    monkeypatch.setattr(parent_poms, "MANIFEST", path)
    path.write_text(f'{{"{GAV}":"{approved().sha256}"}}')
    return path


def test_only_packaged_pins_count(manifest, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "parent_pins.json").write_text("{}")
    assert pins() == {GAV: approved()}


def test_packaged_pins_still_reject_symlinks(manifest, monkeypatch, tmp_path):
    link = tmp_path / "parent_pins.json"
    link.symlink_to(manifest)
    monkeypatch.setattr(parent_poms, "MANIFEST", link)
    with pytest.raises((OSError, ValueError)):
        pins()


@pytest.mark.parametrize("data", ["[]", "null", '{"a":{}}', "duplicate"])
def test_bad_manifest(manifest, data):
    if data == "duplicate":
        row = f'"{GAV}":"{approved().sha256}"'
        data = f"{{{row},{row}}}"
    manifest.write_text(data)
    with pytest.raises(ValueError):
        pins()


@pytest.mark.parametrize(
    "gav",
    [
        "org..example:demo:1",
        "org.example:..:1",
        "org.example:demo:../1",
        "org.example:demo:1&x",
        "org.example:demo:1%0a",
        "org.example:demo:1\n",
        "org.example:demo:${env.version}",
        "org.example:demo:1:jar",
        "org.example:demo:1-SNAPSHOT",
        "org.example:demo:LATEST",
        "org.example:demo:RELEASE",
    ],
)
def test_unsupported_gav_never_constructs_url(manifest, gav):
    manifest.write_text(json.dumps({gav: approved().sha256}))
    with pytest.raises(ValueError):
        pins()


@pytest.mark.parametrize(
    "url",
    [
        "http://repo.maven.apache.org" + PATH,
        "https://repo.maven.apache.org.evil.example" + PATH,
        "https://repo.maven.apache.org@evil.example" + PATH,
        URL + "?next=something",
        URL.replace("1.2.3", "1.2.4"),
    ],
)
def test_pin_binds_exact_url(url):
    with pytest.raises(ValueError):
        ParentPin(gav=GAV, url=url, sha256=approved().sha256)


@pytest.mark.parametrize(
    "sha", ["", "f" * 63, "A" * 64, "a" * 63 + "/", "a" * 64 + "\n"]
)
def test_invalid_hash_rejected(sha):
    with pytest.raises(ValueError):
        ParentPin(gav=GAV, url=URL, sha256=sha)


def test_cache_offline_raw_bytes_and_recheck(tmp_path, monkeypatch):
    monkeypatch.setattr(socket, "socket", lambda *_: pytest.fail("network"))
    pin = approved()
    path = tmp_path / f"{pin.sha256}.pom"
    with pytest.raises(OSError):
        read_pom(tmp_path, pin)
    path.write_bytes(BODY)
    assert read_pom(tmp_path, pin).encode() == BODY
    path.write_bytes(BODY.replace(b"\r\n", b"\n"))
    with pytest.raises(ValueError):
        read_pom(tmp_path, pin)


@pytest.mark.parametrize(
    "kind", ["parent", "cache", "file", "hard", "fifo", "directory"]
)
def test_cache_rejects_indirection_and_special_files(tmp_path, kind):
    root = tmp_path / "root"
    cache = root / "cache"
    cache.mkdir(parents=True)
    pin = approved()
    path = cache / f"{pin.sha256}.pom"
    original = tmp_path / "original"
    original.write_bytes(BODY)
    if kind == "file":
        path.symlink_to(original)
    elif kind == "hard":
        os.link(original, path)
    elif kind == "fifo":
        os.mkfifo(path)
    elif kind == "directory":
        path.mkdir()
    else:
        path.write_bytes(BODY)
        link = tmp_path / "link"
        link.symlink_to(root if kind == "parent" else cache)
        cache = link / "cache" if kind == "parent" else link
    with pytest.raises((ValueError, OSError)):
        read_pom(cache, pin)


@pytest.mark.parametrize(
    "data", [b"\xff", b"x" * (LIMIT + 1)], ids=["encoding", "size"]
)
def test_matching_digest_alone_does_not_validate_cache(tmp_path, data):
    pin = approved(data)
    (tmp_path / f"{pin.sha256}.pom").write_bytes(data)
    with pytest.raises(ValueError):
        read_pom(tmp_path, pin)


@pytest.fixture
def endpoint(manifest, monkeypatch):
    calls = []

    class Server:
        status = 200
        body = BODY

        def __init__(self, host, *, timeout):
            assert host == "repo.maven.apache.org"
            assert 0 < timeout <= 60

        def request(self, method, path):
            calls.append((method, path))

        def getresponse(self):
            return self

        def read(self, limit):
            assert limit == LIMIT + 1
            return self.body[:limit]

        def close(self):
            pass

    monkeypatch.setenv("HTTPS_PROXY", "https://wrong.example")
    monkeypatch.setattr(fetch_parents, "HTTPSConnection", Server)
    return calls, Server


def test_acquisition_only_writes_checked_bytes_once(endpoint, tmp_path):
    calls, _ = endpoint
    cache = tmp_path / "cache"
    fetch_parents.fetch(cache)
    assert calls == [("GET", PATH)]
    assert list(cache.iterdir()) == [cache / f"{approved().sha256}.pom"]
    assert read_pom(cache, approved()).encode() == BODY
    with pytest.raises(OSError):
        fetch_parents.fetch(cache)
    assert calls == [("GET", PATH)]


@pytest.mark.parametrize("status", [200, 301, 307, 404, 500])
def test_never_follow_redirects_or_save_unverified_bytes(endpoint, tmp_path, status):
    calls, server = endpoint
    server.status = status
    if status == 200:
        server.body = b"forged"
    cache = tmp_path / "cache"
    with pytest.raises(ValueError):
        fetch_parents.fetch(cache)
    assert calls == [("GET", PATH)]
    assert not list(cache.glob("*"))


def test_output_parent_must_not_be_a_link(endpoint, tmp_path):
    link = tmp_path / "link"
    link.symlink_to(tmp_path)
    with pytest.raises(OSError):
        fetch_parents.fetch(link / "cache")
    assert not endpoint[0]


def test_oversize_download_rejected_even_with_matching_pin(
    endpoint, manifest, tmp_path
):
    _, server = endpoint
    server.body = b"x" * (LIMIT + 1)
    manifest.write_text(json.dumps({GAV: approved(server.body).sha256}))
    cache = tmp_path / "cache"
    with pytest.raises(ValueError):
        fetch_parents.fetch(cache)
    assert not list(cache.iterdir())


def test_reject_invalid_bundle_before_first_request(endpoint, manifest, tmp_path):
    manifest.write_text(json.dumps({GAV: approved().sha256, "wrong": "a" * 64}))
    with pytest.raises(ValueError):
        fetch_parents.fetch(tmp_path / "cache")
    assert not endpoint[0]


def test_manifest_overflow_is_a_pin_validation_failure(manifest):
    manifest.write_text("[" * 50000 + "]" * 50000)
    with pytest.raises(ValueError):
        pins()


def test_empty_manifest_does_not_claim_a_successful_fetch(endpoint, manifest, tmp_path):
    manifest.write_text("{}")
    with pytest.raises(ValueError):
        fetch_parents.fetch(tmp_path / "cache")
    assert not endpoint[0]


def test_download_never_connects_for_an_unlisted_digest(endpoint):
    calls, _ = endpoint
    with pytest.raises(ValueError):
        fetch_parents.download(approved(b"substitute"))
    assert not calls
