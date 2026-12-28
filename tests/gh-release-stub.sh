#!/bin/sh
# Exercise the actual bootstrap script against local release assets.
set -eu
repo=github.com/kouboyz/proofreadme
wheel="proofreadme-${MOCK_TAG#v}-py3-none-any.whl"
case "$*" in
  "release download -R $repo -p install.sh -O -")
    cat "$MOCK_DIST/install.sh" ;;
  "auth status --hostname github.com --active")
    test "${FAULT:-}" != auth ;;
  "release download $MOCK_TAG --repo $repo --pattern $wheel --pattern constraints.txt")
    test "${FAULT:-}" != download
    cp "$MOCK_DIST/$wheel" "$MOCK_DIST/constraints.txt" . ;;
  *) exit 2 ;;
esac
