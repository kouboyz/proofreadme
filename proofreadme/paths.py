"""Keep managed inputs separate from untrusted trees and outputs."""

from pathlib import Path


def overlaps(output: Path, protected: Path) -> bool:
    """Check path components as well as aliases on case-insensitive filesystems."""
    root = protected.resolve()
    resolved = output.resolve()
    if resolved.is_relative_to(root):
        return True
    # A missing component before ".." can hide a later alias from stat().
    # Keep the original ancestry too, in case a symlink leads out of the tree.
    return root.exists() and any(
        part.exists() and part.samefile(root)
        for path in {output.absolute(), resolved}
        for part in (path, *path.parents)
    )


def check_parent_cache(cache: Path | None, *paths: Path | None) -> None:
    if cache is not None and any(
        overlaps(path, cache) or overlaps(cache, path)
        for path in paths
        if path is not None
    ):
        raise ValueError("parent cache overlaps another input or output")
