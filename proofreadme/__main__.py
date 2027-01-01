import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

from .paths import check_parent_cache, overlaps
from .report import InputError, evaluate, load


def check_report_path(parser, output: Path | None, bundle: Path | None) -> None:
    if output and (output.suffix != ".json" or (bundle and overlaps(output, bundle))):
        parser.error("生成物の外に評価用JSONの保存先を指定してください")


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
    from . import updates
    from .agent import add_commands, agent_command

    parser.add_argument(
        "--version",
        action="version",
        version=f"proofreadme {updates.installed_version()}",
    )
    commands = parser.add_subparsers(dest="action")
    update = commands.add_parser(
        "update", allow_abbrev=False, help="GitHub Releases の最新安定版に更新"
    )
    update.add_argument("--check", action="store_true", help="更新の有無だけを確認")
    add_commands(commands)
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
        "generate", allow_abbrev=False, help="根拠からREADMEと掲載記録を生成"
    )
    inputs = generate_parser.add_mutually_exclusive_group()
    inputs.add_argument("--repo", type=Path, help="対象1件（既定は現在のディレクトリ）")
    inputs.add_argument("--evidence", type=Path, help="保存済みの解析結果")
    generate_parser.add_argument(
        "--output-dir", type=Path, help="生成物専用のディレクトリ（既定は一時領域）"
    )
    generate_parser.add_argument(
        "--template", type=Path, help="Markdown書式でプレビュー"
    )
    generate_parser.add_argument(
        "--reuse-selection",
        type=Path,
        help="--ai で同じ入力の確定済み選択を使って説明文を再要求",
    )
    generate_parser.add_argument(
        "--feedback",
        action="store_true",
        help="1件の生成結果を名前やパスを含めず別の一時領域に集計",
    )
    mode = generate_parser.add_mutually_exclusive_group()
    mode.add_argument("--ai", action="store_true", help="設定済みの接続先でプレビュー")
    mode.add_argument(
        "--no-ai", dest="ai", action="store_false", help="固定ルールを使用（既定）"
    )
    mode.add_argument(
        "--replay", type=Path, help="プレビューの audit.json を再照合して再描画"
    )
    policy = commands.add_parser(
        "decide-publication", help="検証結果の判定入力を厳密に照合"
    )
    policy.add_argument("--input", type=Path, required=True)
    policy.add_argument("--output", **output)
    end_to_end = commands.add_parser(
        "evaluate-publication", help="合成10件を生成・検証し公開候補を判定"
    )
    end_to_end.add_argument("--dataset", type=Path, default=Path("fixtures"))
    end_to_end.add_argument("--output", **output)
    verify = commands.add_parser(
        "verify-readme", help="7項目と根拠・構文・変更範囲を検査"
    )
    diagnostic = commands.add_parser(
        "doctor", allow_abbrev=False, help="Markdown と Mermaid の検査環境を診断"
    )
    diagnostic.add_argument(
        "--json", action="store_true", help="診断結果を JSON で表示"
    )
    summary = commands.add_parser(
        "summarize-publication",
        allow_abbrev=False,
        help="対象一覧の保存物を再検証して集計",
    )
    summary.add_argument(
        "--manifest", type=Path, required=True, help="管理側の対象一覧"
    )
    summary.add_argument(
        "--diagnostics",
        action="store_true",
        help="対象別の次の確認事項と採点結果の内訳を追加",
    )
    for command in (diagnostic, verify, summary):
        command.add_argument("--node", type=Path, help="Node.js 本体の絶対パス")
        command.add_argument(
            "--tools-dir", type=Path, help="検査用 CLI を置いたディレクトリの絶対パス"
        )
    verify.add_argument("--repo", type=Path, required=True)
    verify.add_argument("--ai-digest", help="取得記録付き AI 選択の生成時 SHA-256")
    for command in (generate_parser, verify):
        command.add_argument(
            "--context",
            type=Path,
            required=command is verify,
            help="対象外にある取得記録とCI証跡のJSON（標準のソース生成と検証用）",
        )
    verify.add_argument("--output", **output)
    for source_command in (analyze_parser, generate_parser, verify):
        source_command.add_argument(
            "--parent-cache",
            type=Path,
            help="照合用の固定済み外部親POM・BOMディレクトリ",
        )
        source_command.add_argument(
            "--maven-profile",
            action="append",
            help="明示的に有効にする Maven プロファイルの ID",
        )
    artifacts = verify.add_mutually_exclusive_group()
    artifacts.add_argument("--from-dir", type=Path, help="既存の生成物を検査")
    artifacts.add_argument("--save-dir", type=Path, help="検査済みの生成物を新規保存")
    experiment = commands.add_parser(
        "compare-selection", help="合成10件で4方式または7方式を3回比較"
    )
    experiment.add_argument(
        "--extended", action="store_true", help="候補数別・掲載順固定を含む7方式を実測"
    )
    experiment.add_argument("--provider", help="実測に使う接続先（既定はollama）")
    source = experiment.add_mutually_exclusive_group(required=True)
    source.add_argument("--model", help="導入済みのモデル名とタグ")
    source.add_argument("--recording", type=Path, help="モデルなしで再生する実測記録")
    experiment.add_argument(
        "--output-dir", type=Path, required=True, help="新規の保存先"
    )
    experiment.add_argument("--yen-per-hour", type=float, help="計算資源単価（円/時）")
    replay = commands.add_parser(
        "verify-selection", help="保存済みの比較結果を再描画・再採点"
    )
    replay.add_argument("--from-dir", type=Path, required=True)
    replay.add_argument("--output", **output)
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
    if args.action == "update":
        return updates.command(args.check)
    if args.action in {"doctor", "verify-readme", "summarize-publication"} and any(
        path is not None and not path.is_absolute()
        for path in (args.node, args.tools_dir)
    ):
        parser.error("--node と --tools-dir には絶対パスを指定してください")
    if args.action == "doctor":
        from .verification.syntax import SyntaxTools, doctor

        result = doctor(SyntaxTools(args.node, args.tools_dir))
        if args.json:
            write_report(None, result, None)
        else:
            for tool, status in result["syntax"].items():
                reason = result["reasons"].get(tool)
                print(f"{tool}  {status}" + (f" ({reason})" if reason else ""))
        return int(not result["ok"])
    protected = bundle = None
    if args.action in {"analyze", "generate", "verify-readme"}:
        if args.maven_profile is not None:
            if len(args.maven_profile) != 1:
                parser.error("--maven-profile は 1 件のみ指定してください")
            args.maven_profile = args.maven_profile[0]
        paths = [args.repo, args.output]
        if args.action == "generate":
            if args.evidence and args.feedback:
                parser.error("--feedback はソースからの生成に指定してください")
            if args.evidence and args.maven_profile is not None:
                parser.error("--maven-profile はソースからの生成に指定してください")
            if args.evidence and args.parent_cache:
                parser.error("--parent-cache はソースからの生成に指定してください")
            paths = [
                args.repo or Path.cwd(),
                args.output_dir,
                args.context,
                args.template,
                args.replay,
                args.reuse_selection,
            ]
        elif args.action == "verify-readme":
            paths.extend([args.context, args.from_dir, args.save_dir])
        try:
            check_parent_cache(args.parent_cache, *paths)
        except (ValueError, OSError):
            parser.error("外部親POMは他の入力・保存先と分けてください")
    try:
        if args.action == "agent":
            try:
                write_report(None, agent_command(args), None)
            except (OSError, ValueError):
                parser.error(
                    "対象、書式、応答、保存先を確認してください。既存のスキルは上書きできません"
                )
            return 0
        if args.action in {"compare-selection", "verify-selection"}:
            from .experiment import experiment as run_experiment
            from .experiment import recheck

            protected = Path("fixtures")
            if args.action == "compare-selection":
                from .providers import create_model

                if args.recording and (args.extended or args.provider is not None):
                    parser.error("再生時の方式と接続先は記録から読み取ります")
                if args.provider not in (None, "ollama") and not args.extended:
                    parser.error("追加モデルには --extended を指定してください")

                if overlaps(args.output_dir, protected) or overlaps(
                    protected, args.output_dir
                ):
                    parser.error("評価データと保存先を分けてください")
                model = None
                if args.model is not None:
                    provider = "ollama" if args.provider is None else args.provider
                    model = create_model(provider, args.model)
                result = run_experiment(
                    protected,
                    args.output_dir,
                    model=model,
                    extended=args.extended,
                    recording=args.recording,
                    yen_per_hour=args.yen_per_hour,
                )
            else:
                bundle = args.from_dir
                check_report_path(parser, args.output, bundle)
                result = recheck(protected, bundle)
            partial = any(
                "comparison_error" in row
                or not all(row["replayed"])
                or row["totals"]["unscored"]
                or row["totals"]["final_failures"]
                or not row["checks"]["comparable"]
                for row in result.values()
            )
            if args.action == "compare-selection":
                return int(partial)
        elif args.action == "decide-publication":
            from .publication import decide, parse_input

            protected = args.input
            check_report_path(parser, args.output, protected)
            if protected.is_symlink() or not protected.is_file():
                parser.error("通常ファイルの判定入力を指定してください")
            data = (
                parse_input(protected.read_bytes())
                if protected.stat().st_size <= 65536
                else None
            )
            result = {"decision": decide(data), "valid": data is not None}
            partial = result["decision"] != "COMPLETE"
        elif args.action == "summarize-publication":
            from .publication_summary import summarize_publication

            if args.output:
                parser.error("集計結果は標準出力に書き出します")
            result = summarize_publication(
                args.manifest,
                node=args.node,
                tools_dir=args.tools_dir,
                diagnostics=args.diagnostics,
            )
            totals = result["totals"]
            partial = bool(
                totals["REJECT"]
                or totals["not_evaluated"]
                or any(
                    r["score_failure"] not in (None, "no_reference")
                    for r in result["cases"]
                )
            )
        elif args.action == "evaluate-publication":
            from .publication_report import evaluate_publication

            protected = args.dataset
            check_report_path(parser, args.output, protected)
            result = evaluate_publication(args.dataset)
            partial = bool(result["totals"]["REJECT"])
        elif args.action == "verify-readme":
            from .generation import save
            from .publication_report import publication
            from .verification import run_verification
            from .verification.binding import load_context

            bundle = args.from_dir or args.save_dir
            protected = args.repo
            check_report_path(parser, args.output, bundle)
            if (
                overlaps(args.context, protected)
                or (
                    args.output
                    and (
                        args.output.is_symlink()
                        or (args.output.exists() and not args.output.is_file())
                        or overlaps(args.output, protected)
                        or overlaps(args.output, args.context)
                    )
                )
                or (
                    bundle
                    and (
                        overlaps(bundle, protected)
                        or overlaps(protected, bundle)
                        or overlaps(args.context, bundle)
                    )
                )
                or (args.save_dir and args.save_dir.exists())
            ):
                parser.error(
                    "取得記録、ソース、生成物、レポートは別々に指定してください"
                )
            verified = run_verification(
                args.repo,
                load_context(args.context),
                bind_context=True,
                from_dir=args.from_dir,
                ai_digest=args.ai_digest,
                parent_cache=args.parent_cache,
                maven_profile=args.maven_profile,
                node=args.node,
                tools_dir=args.tools_dir,
            )
            result = {**verified.report, "publication": publication(verified)}
            partial = result["publication"]["decision"] == "REJECT"
            if args.save_dir and not partial:
                save(args.save_dir, verified.audit, verified.files, verified.store)
        elif args.action == "analyze":
            from .analysis import analyze

            protected = args.repo
            store = analyze(
                args.repo,
                args.repository,
                parent_cache=args.parent_cache,
                maven_profile=args.maven_profile,
            )
            result = store.model_dump()
            partial = bool(store.unresolved)
        elif args.action == "generate":
            from .analysis.evidence import EvidenceStore
            from .generation import generate, save

            if args.reuse_selection and not args.ai:
                parser.error("--reuse-selection は --ai と併用してください")
            if args.context and (
                args.evidence or args.template or args.reuse_selection or args.replay
            ):
                parser.error("--context はソースからの標準生成に指定してください")
            if args.evidence is None:
                from .direct import ConfigurationError
                from .managed import ChangeError
                from .single import run

                try:
                    summary = run(
                        args.repo or Path.cwd(),
                        args.output_dir,
                        context=args.context,
                        template=args.template,
                        ai=args.ai,
                        replay=args.replay,
                        reuse_selection=args.reuse_selection,
                        feedback=args.feedback,
                        parent_cache=args.parent_cache,
                        maven_profile=args.maven_profile,
                    )
                except ChangeError as exc:
                    parser.error(f"README の変更案を作成できません（{exc}）")
                except ConfigurationError:
                    parser.error(
                        "PROOFREADME_MODEL と接続設定を確認してください（例 PROOFREADME_MODEL=ollama:demo:7b）"
                    )
                except (OSError, ValueError):
                    parser.error(
                        "入力と出力を確認してください。対象外の新規ディレクトリに保存します"
                    )
                write_report(None, summary, None)
                return int(bool(summary["unresolved"]))
            if args.template or args.ai or args.replay:
                parser.error(
                    "--template、--ai、--replay はソースからの生成に指定してください"
                )
            if args.output_dir is None:
                parser.error("--evidence には --output-dir を指定してください")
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
            check_report_path(parser, args.output, bundle)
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
