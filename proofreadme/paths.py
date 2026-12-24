"""Keep managed inputs separate from untrusted trees and outputs."""

from pathlib import Path


def overlaps(output: Path, protected: Path) -> bool:
    """Check path components as well as aliases on case-insensitive filesystems."""
    root = protected.resolve()
    if output.resolve().is_relative_to(root):
        return True
    return root.exists() and any(
        p.exists() and p.samefile(root) for p in (output, *output.absolute().parents)
    )


def check_parent_cache(cache: Path | None, *paths: Path | None) -> None:
    if cache is not None and any(
        overlaps(path, cache) or overlaps(cache, path)
        for path in paths
        if path is not None
    ):
        raise ValueError("parent cache overlaps another input or output")
