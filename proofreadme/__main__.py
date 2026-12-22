import argparse
import json
import sys
from pathlib import Path

from .report import InputError, evaluate


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="python -m proofreadme",
        description="固定候補の誤記と主要機能の網羅率を評価します。",
    )
    parser.add_argument(
        "--dataset",
        type=Path,
        default=Path("fixtures/evaluation"),
        help="manifest.json のあるディレクトリ（既定は fixtures/evaluation）",
    )
    parser.add_argument("--output", type=Path, help="JSON の保存先（省略時は標準出力）")
    args = parser.parse_args()
    try:
        result = evaluate(args.dataset)
    except InputError as exc:
        parser.error(f"評価対象の一覧を読み込めません（{exc}）")

    content = json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    try:
        if args.output is None:
            sys.stdout.buffer.write(content.encode("utf-8"))
        else:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(content, encoding="utf-8", newline="\n")
    except OSError:
        parser.error("評価レポートを書き込めません")
    return 1 if result["overall"]["unscored"] else 0


if __name__ == "__main__":
    sys.exit(main())
