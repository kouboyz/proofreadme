"""GitHub Releases に添付する wheel と実行時の依存制約を作る。"""

import argparse
import re
import subprocess
import tomllib
from pathlib import Path
from tempfile import TemporaryDirectory

from proofreadme.updates import VERSION


def build(tag: str, out: Path) -> None:
    project = tomllib.loads(Path("pyproject.toml").read_text())["project"]
    version = project["version"]
    if (
        project["name"] != "proofreadme"
        or tag != f"v{version}"
        or not re.fullmatch("v" + VERSION, tag)
    ):
        raise ValueError("タグ vX.Y.Z と proofreadme のバージョンを一致させてください")
    if out.exists():
        raise FileExistsError(out)

    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as stage:
        constraints = Path(stage) / "constraints.txt"
        with constraints.open("wb") as output:
            subprocess.run(
                [
                    "uv",
                    "export",
                    "--locked",
                    "--no-emit-project",
                    "--no-dev",
                    "--no-header",
                    "--no-annotate",
                ],
                stdout=output,
                check=True,
            )
        subprocess.run(["uv", "build", "--wheel", "--out-dir", stage], check=True)
        wheel = Path(stage) / f"proofreadme-{version}-py3-none-any.whl"
        if not wheel.is_file() or b"--hash=sha256:" not in constraints.read_bytes():
            raise ValueError("wheel またはハッシュ付きの依存制約がありません")
        out.mkdir()
        for asset in (wheel, constraints):
            asset.rename(out / asset.name)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        build(args.tag, args.output)
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
