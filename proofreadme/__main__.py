import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

from .report import InputError, evaluate, load


def overlaps(output: Path, protected: Path) -> bool:
    """Check path components as well as aliases on case-insensitive filesystems."""
    root = protected.resolve()
    if output.resolve().is_relative_to(root):
        return True
    return root.exists() and any(
        p.exists() and p.samefile(root) for p in (output, *output.absolute().parents)
    )


def write_report(output: Path | None, result: dict, protected: Path | None) -> None:
    content = (
        json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    ).encode()
    if output is None:
        sys.stdout.buffer.write(content)
        return
    if protected is not None and (output.is_symlink() or overlaps(output, protected)):
        raise ValueError("unsafe output")
    # Replace the entry, never truncate a hard link to an input file.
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
    generate_parser = commands.add_parser(
        "generate", help="根拠からREADMEと掲載記録を生成"
    )
    generate_parser.add_argument("--evidence", type=Path, required=True)
    generate_parser.add_argument(
        "--output-dir", type=Path, required=True, help="生成物専用のディレクトリ"
    )
    for action, description in (
        ("evaluate-generation", "合成ケースのREADMEと掲載記録を評価"),
        ("evaluate-benchmark", "既存・追加ケースで機能選定と概要を評価"),
    ):
        generation_parser = commands.add_parser(action, help=description)
        generation_parser.add_argument("--dataset", type=Path, default=Path("fixtures"))
        generation_parser.add_argument("--output", **output)
        group = generation_parser.add_mutually_exclusive_group()
        group.add_argument(
            "--samples-dir", type=Path, help="ケース別の生成物と根拠の保存先"
        )
        group.add_argument("--from-dir", type=Path, help="保存済みの生成物を再評価")
    args = parser.parse_args()
    protected = bundle = None
    try:
        if args.action == "analyze":
            from .analysis import analyze

            protected = args.repo
            store = analyze(args.repo, args.repository)
            result = store.model_dump()
            partial = bool(store.unresolved)
        elif args.action == "generate":
            from .analysis.evidence import EvidenceStore
            from .generation import generate, save

            store = load(args.evidence, EvidenceStore)
            audit, files = generate(store)
            try:
                save(args.output_dir, audit, files)
            except (OSError, ValueError):
                parser.error(
                    "生成物を保存できません。空の専用ディレクトリを指定してください"
                )
            return int(bool(store.unresolved))
        elif args.action in {"evaluate-generation", "evaluate-benchmark"}:
            if args.action == "evaluate-benchmark":
                from .benchmark import evaluate_benchmark as evaluate_samples
            else:
                from .generation_report import evaluate_generation as evaluate_samples

            protected = args.dataset
            if args.samples_dir and (
                overlaps(args.samples_dir, protected)
                or overlaps(protected, args.samples_dir)
            ):
                parser.error(
                    "評価データと生成物には互いを含まないディレクトリを指定してください"
                )
            bundle = args.samples_dir or args.from_dir
            if args.output and (
                args.output.suffix != ".json"
                or (bundle and overlaps(args.output, bundle))
            ):
                parser.error("生成物の外に評価用JSONの保存先を指定してください")
            result = evaluate_samples(
                args.dataset, samples_dir=args.samples_dir, from_dir=args.from_dir
            )
            partial = bool(
                result["overall"]["unscored"] or result["overall"]["unresolved"]
            )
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
        parser.error(f"入力データを読み込めません（{exc}）")
    except (OSError, ValueError):
        parser.error("入力を解析できません")
    try:
        if bundle and args.output and overlaps(args.output, bundle):
            parser.error("生成物の外に評価用JSONの保存先を指定してください")
        write_report(args.output, result, protected)
    except (OSError, ValueError):
        parser.error("JSONを書き込めません。解析対象外の保存先を指定してください")
    return int(partial)


if __name__ == "__main__":
    sys.exit(main())
