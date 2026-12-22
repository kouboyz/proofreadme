import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

from .report import InputError, evaluate


def write_report(output: Path | None, result: dict, protected: Path | None) -> None:
    content = (
        json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    ).encode()
    if output is None:
        sys.stdout.buffer.write(content)
        return
    if protected is not None:
        root = protected.resolve(strict=True)
        if output.is_symlink() or output.resolve().is_relative_to(root):
            raise ValueError("unsafe output")
        # Also catch case-insensitive aliases. Replace the entry, never truncate
        # a hard link to an input file.
        for parent in output.absolute().parents:
            if parent.exists() and parent.samefile(root):
                raise ValueError("unsafe output")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=output.parent, delete=False) as fp:
        tmp = Path(fp.name)
        try:
            fp.write(content)
            fp.close()
            os.replace(tmp, output)
        finally:
            tmp.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="python -m proofreadme",
        description="既定で固定候補の誤記と主要機能の網羅率を評価します。",
    )
    parser.add_argument(
        "--dataset",
        type=Path,
        default=Path("fixtures/evaluation"),
        help="Phase 1 の manifest.json があるディレクトリ",
    )
    output = {"type": Path, "help": "JSON の保存先（省略時は標準出力）"}
    parser.add_argument("--output", **output)
    commands = parser.add_subparsers(dest="action")
    analyze_parser = commands.add_parser("analyze", help="ソースだけを静的解析")
    analyze_parser.add_argument("--repo", type=Path, required=True)
    analyze_parser.add_argument("--repository", default="local", help="保存用の論理名")
    analyze_parser.add_argument("--output", **output)
    score_parser = commands.add_parser(
        "evaluate-analysis", help="静的解析の事実単位の評価"
    )
    score_parser.add_argument("--dataset", type=Path, default=Path("fixtures"))
    score_parser.add_argument("--output", **output)
    args = parser.parse_args()
    protected = None
    try:
        if args.action == "analyze":
            from .analysis import analyze

            protected = args.repo
            store = analyze(args.repo, args.repository)
            result = store.model_dump()
            partial = bool(store.unresolved)
        elif args.action == "evaluate-analysis":
            from .analysis_report import evaluate_analysis

            protected = args.dataset
            result = evaluate_analysis(args.dataset)
            partial = bool(
                result["overall"]["unscored"] or result["overall"]["unresolved"]
            )
        else:
            result = evaluate(args.dataset)
            partial = bool(result["overall"]["unscored"])
    except InputError as exc:
        parser.error(f"評価対象の一覧を読み込めません（{exc}）")
    except (OSError, ValueError):
        parser.error("入力を解析できません")
    try:
        write_report(args.output, result, protected)
    except (OSError, ValueError):
        parser.error("JSONを書き込めません。解析対象外の保存先を指定してください")
    return int(partial)


if __name__ == "__main__":
    sys.exit(main())
