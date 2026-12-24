"""Fetch only pinned parent POMs into a new offline cache."""

import argparse
import os
import signal
from contextlib import closing
from http.client import HTTPException, HTTPSConnection
from pathlib import Path
from urllib.parse import urlsplit

from proofreadme import parent_poms
from proofreadme.analysis.scanner import DIRECTORY, open_directory
from proofreadme.parent_poms import HOST, LIMIT, ParentPin, checked_text


def download(pin: ParentPin) -> bytes:
    # No proxy, credentials, redirect handling or URLs from target metadata.
    pin = ParentPin.model_validate(pin)
    if parent_poms.pins().get(pin.gav) != pin:
        raise ValueError("unapproved download")
    with closing(HTTPSConnection(HOST, timeout=30)) as connection:
        connection.request("GET", urlsplit(pin.url).path)
        response = connection.getresponse()
        if response.status != 200:
            raise ValueError("unexpected parent response")
        data = response.read(LIMIT + 1)
    checked_text(data, pin)
    return data


def fetch(cache: Path) -> None:
    approved = parent_poms.pins()
    if not approved:
        raise ValueError("no approved parents")
    parent = open_directory(cache.parent)
    try:
        os.mkdir(cache.name, mode=0o700, dir_fd=parent)
        directory = os.open(cache.name, DIRECTORY, dir_fd=parent)
    finally:
        os.close(parent)
    try:
        for pin in approved.values():
            data = download(pin)
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
            fd = os.open(f"{pin.sha256}.pom", flags, 0o600, dir_fd=directory)
            with os.fdopen(fd, "wb") as dest:
                dest.write(data)
    finally:
        os.close(directory)


def deadline(*_):
    raise TimeoutError("parent download deadline")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path)
    args = parser.parse_args()
    signal.signal(signal.SIGALRM, deadline)
    signal.alarm(180)
    try:
        fetch(args.cache)
    except (OSError, HTTPException, ValueError):
        raise SystemExit("親POMの取得または照合に失敗しました。") from None
    finally:
        signal.alarm(0)
