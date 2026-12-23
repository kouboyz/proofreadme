import io
import tarfile

import pytest

from tools.oss_sources import PINS, unpack


@pytest.mark.parametrize(
    "name", ["../outside", "/absolute", "link", "folder/../item", "pipe"]
)
def test_untrusted_members_never_materialized(name, tmp_path):
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w:gz") as tar:
        item = tarfile.TarInfo(f"root/complete/{name}")
        if name == "link":
            item.type = tarfile.SYMTYPE
            item.linkname = "../../outside"
        if name == "pipe":
            item.type = tarfile.FIFOTYPE
        tar.addfile(item)
    with pytest.raises(ValueError):
        unpack(stream.getvalue(), "root/complete/", tmp_path)
    assert not list(tmp_path.iterdir())


def test_scope_ignores_siblings_and_never_restores_execute_bit(tmp_path):
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w:gz") as tar:
        for prefix in ("complete", "complete-other", "initial"):
            item = tarfile.TarInfo(f"root/{prefix}/hook")
            item.mode = 0o755
            item.size = 1
            tar.addfile(item, io.BytesIO(b"x"))
    assert unpack(stream.getvalue(), "root/complete/", tmp_path) == (1, 1)
    assert not (tmp_path / "hook").stat().st_mode & 0o111
    assert {name: pin.scope for name, pin in PINS.items()} == {
        "rest": "complete",
        "batch": "complete",
        "json": ".",
        "jsoup": ".",
        "guava": ".",
    }
