# 開発ガイド

Proofreadmeでは**評価駆動開発（Eval-Driven Development）**を採用します。最初に、どんな誤りと欠落を検出したいかを小さな例で定義します。生成方法を変えるたびに同じ入力で比較し、改善した点と悪化した点を記録します。

[Phase 1の要件](docs/first-task.md) · [評価仕様](docs/evaluation.md) ·
[固定ルールとの比較](docs/benchmark.md) · [Phase 4の実測](docs/phase4.md) ·
[公開判定](docs/publication-policy.md) · [品質目標](vision.md) ·
[評価結果と開発の記録](docs/evaluation-history.md)

## ロードマップ

| Phase | 成果物 | 次に進むための確認 |
| --- | --- | --- |
| 1 | 合成リポジトリ、独立した正解データ、評価器、JSONレポート | 正例と誤例の採点が手計算と一致し、同一入力で結果が再現する |
| 2 | 静的解析とEvidence Store | Java／Mavenの複合構成で本番・テスト・モジュール・出典を区別し、抽出結果を正解と照合できる |
| 3 | AIを使わないREADME生成 | 7項目を共通テンプレートで描画し、掲載内容と根拠の対応、再現性、既知の欠落を記録できる |
| 3.5 | 合成10件での固定ルールの成績と比較仕様 | 主要機能の優先度と概要を採点し、採用条件を事前に決め、保存したJSONを再現できる |
| 4 | AIによる主要機能の選定と概要の作成 | 同一ケースでPhase 3と比較し、誤記、網羅率、出力の変動、費用を説明できる |
| 5 | 自動検証、再生成、モデル比較、公開判定 | 失敗時の処理が決まり、未確認情報が公開候補に入らない。実際の書き込みは行わない |
| 6 | 入力変更、ミューテーションテスト、故障注入、OSS5件の評価と主要機能の選定比較 | 入力変更への反応、誤記・欠落・停止理由を再現できる |
| 7a | 1件ずつ生成するCLIと共通パッケージ | 設定なしで2段階実行と一致する |
| 7b | Markdownの直接指定 | 空欄と明示変数だけを補い、原稿を保つ |
| 7c | 任意の直接AI接続 | 利用者が選んだ接続先だけを使う |
| 7d | Spring Batchの入出力 | 同じStepまでたどれる関係だけを結ぶ |
| 7e | 出典付きの説明案 | 主張と関係を照合し再描画できる |
| 7f | 会話中のエージェント連携 | 追加推論なしで提案を受け渡す |
| 7g | 3方式の比較 | 失敗と未測定を分け、同じ条件で検査する |
| 8 | 継続的な差分更新とGitHubでの自動PR | 手書き部分の保護、最新コミットの照合、重複PR防止、権限と保護ルールの順守を確認できる |

各Phaseは独立して検査できるPRに分けます。約500件は組織内の利用規模です。生成は利用者が指定した1件ずつ行います。[指定した一覧を再検証して集計](#公開候補の一覧を集計する)できます。実リポジトリの読み取りや書き込みは、対象と権限が決まってから行います。

## Phase 1〜6の開発環境

Python 3.13とuvを使い、Pydanticでデータ形式を検査します。
テストにはpytestとHypothesis、静的検査と整形にはRuffを使います。PDD Kitの導入は見送ります。
形式検証が必要な規則が具体化した段階で、通常のテストに対して得られる効果を再評価します。

### 新しいチェックアウトでの実行

uvを用意してリポジトリのルートで次のコマンドを実行します。`.python-version` でPython 3.13を指定しています。
初回の `uv sync --locked` でPythonと依存パッケージを取得し、`uv.lock` に従って開発用の仮想環境を作成します。
以降は同じシェルでuvの通信を無効にします。
Phase 5の実際の構文検査には別途Node.jsとChromeを使います。自動テストは外部ツールを模擬します。
通常のテストにJDK、Maven、モデル、APIキー、実リポジトリは不要です。

```sh
uv sync --locked
export UV_OFFLINE=1
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run python -m proofreadme --output reports/evaluation.json
uv run python -m proofreadme --output reports/repeat.json
cmp reports/evaluation.json reports/repeat.json
```

`cmp` が無出力で終了コード0なら、2回のJSONはバイト単位で一致しています。`reports/` はGitの管理対象外です。
`--output` を省くと標準出力にJSONを書き出します。`--dataset` で評価対象の一覧があるディレクトリを変更できます。
既定は [fixtures/evaluation](fixtures/evaluation) です。

### Phase 1の結果の確認

データ版 `1` の手計算による期待値です。各プロジェクトの `valid` は誤記0件、網羅率100%です。ほかの候補には誤記、部分的な掲載、重複、掲載なしを含めています。

| 種別 | 採点済み / 予定 | 誤記 / 掲載事実 | 網羅した機能 / 必須機能 |
| --- | --- | --- | --- |
| API | 5 / 5 | 1 / 6 | 5 / 10 |
| バッチ | 2 / 2 | 2 / 5 | 2 / 2 |
| ライブラリ | 2 / 2 | 1 / 2 | 1 / 2 |
| 複合構成 | 2 / 2 | 3 / 8 | 2 / 4 |
| 全体 | 11 / 11 | 7 / 21 | 10 / 18 |

評価コマンドは全候補を採点できれば、誤記を検出しても終了コード0を返します。評価不能の候補があるときは、原因と採点できた分をレポートに残して1を返します。対象一覧を読めない場合や出力に失敗した場合は2を返します。

評価器の合否はpytestで確認します。手計算の結果と候補ごとの診断を照合し、Hypothesisで並べ替えや重複に対する性質を検査します。欠測、壊れたJSON、不正な入力、処理失敗のテストでは一時コピーやテスト用の例外を使います。正解データや合成ソースを実行する処理はありません。

### Phase 1のケースを追加する手順

1. [manifest.json](fixtures/evaluation/manifest.json) にケースID、種別、候補ID一覧を登録し、
   評価データの版を更新します。ケースIDと同名のディレクトリに合成ソースと模擬CI記録を `source/` として置きます。
2. 出典を読み、許可する事実、必須機能、禁止事項を `reference.json` に記入します。
   掲載する事実は `candidates/<候補ID>.json` に独立して記入します。
   [APIの例](fixtures/evaluation/api)と[入力仕様](docs/evaluation.md)を参照してください。
3. 診断、掲載した機能、欠落した機能、各指標の分子と分母を手計算して `expected.json` に固定します。値を変える場合は出典や要件の変更理由を明記し、[集計テスト](tests/test_report.py)と上表の期待値も見直します。評価器の出力から期待値を生成しません。
4. 変更前にテストで差を確認し、実装を変更してから上記コマンドを再実行します。

## Phase 2の再現手順

[アーキテクチャと制約](docs/architecture.md)、[保存形式](docs/evidence-store.md)、
[採点契約](docs/evaluation.md#phase-2の採点契約) を参照してください。初回同期の後、同じシェルで実行します。
uvの既定キャッシュに書き込めない場合は、同期の前に `export UV_CACHE_DIR="$PWD/.uv-cache"` を指定します。

```sh
export UV_OFFLINE=1
uv run pytest tests/test_models.py tests/test_report.py tests/test_scoring.py
uv run pytest tests/test_analysis.py tests/test_analysis_report.py tests/test_analysis_security.py
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run python -m proofreadme analyze \
  --repo fixtures/analysis/reactor/source --repository ledger \
  --output reports/evidence.json
uv run python -m proofreadme analyze \
  --repo fixtures/analysis/reactor/source --repository ledger \
  --output reports/evidence-repeat.json
cmp reports/evidence.json reports/evidence-repeat.json
uv run python -m proofreadme evaluate-analysis --output reports/analysis.json
uv run python -m proofreadme evaluate-analysis --output reports/analysis-repeat.json
cmp reports/analysis.json reports/analysis-repeat.json
```

- `analyze` は読み取り専用の `--repo` と任意の論理名 `--repository` を受け取ります。
  入力パスにはシンボリックリンクを含めません。macOSで一時ディレクトリを指定する場合は `/private/tmp` など実体のパスを使います。
  出力先には解析対象外を指定します。省略時は標準出力です。
- `evaluate-analysis` の `--dataset` は `analysis/` と `evaluation/` を含むディレクトリ（既定は
  `fixtures`）です。評価用一覧と手書き正解は管理下のデータを使います。抽出器は各ケースの `source/` だけを読みます。
- 新しい2コマンドは通常終了で0、未解決診断または評価不能があるときは結果を残して1、入力ルート・一覧が読めない場合や出力エラーは2を返します。FPやFNの有無は評価結果です。pytestが期待値との差を検査します。
- [新しい複合構成](fixtures/analysis/reactor/source) は単独で32事実、必須機能4件です。既存4ケースを合わせた全体では適合率49/49、再現率49/50、F1は98/99、出典追跡率49/49、主要機能9/10を期待します。未解決0件でも評価対象にあるCSV出力は欠落します。

親POMの依存管理に関する回帰だけを確認するには
`uv run pytest tests/test_analysis.py -k 'inherited or invalid_child_property'`
を実行します。子が上書きした版とscope、兄弟モジュールの独立性、直接指定の優先、未解決時の保留を検査します。

### 依存の版とプロファイルを確認する

`analyze`、ソースからの `generate`、`verify-readme` に同じ
`--maven-profile audit` を付けると、各 POM の ID が `audit` のプロファイルを明示的に選びます。
指定は 1 件です。取得記録を使う場合は対象・取得側・実行証跡の `profile` にもその ID を記録し、
プロファイルと[外部キャッシュ](#取得処理とオフライン利用)を含めて取得した `snapshot` を使います。
取得記録のラベルだけではプロファイルを有効にしません。`generate --evidence` では追加指定できません。

有効性を確認できないプロファイルは `profiles_not_evaluated`、指定した ID を適用できない場合は
`unknown_maven_profile` に残します。親・BOM の取り込み順と対象範囲は
[解析規則](docs/architecture.md#bom-の取り込みと明示プロファイル)を参照してください。

次の合成テストでは、親の版、子の上書き、BOM 内だけの管理値、テスト用途、プロファイルを分けて確認します。
ローカルと承認済みキャッシュ、欠落、循環、改変、未対応の式、診断件数、保存物の再検証も含みます。
外部取得や Maven の起動は不要です。

```sh
export UV_OFFLINE=1
uv run pytest tests/test_maven_resolution.py tests/test_maven_inheritance.py \
  tests/test_maven_profiles.py tests/test_maven_provenance.py \
  tests/test_parent_cli.py tests/test_external_parents.py tests/test_helidon_parents.py
uv run pytest tests/test_benchmark_baseline.py tests/test_phase6k.py \
  tests/test_phase6l.py tests/test_phase6m.py tests/test_phase6n.py
uv run python -m proofreadme analyze --repo fixtures/analysis/reactor/source \
  --output reports/dependencies.json
uv run python - <<'PY'
import json
from pathlib import Path

store = json.loads(Path("reports/dependencies.json").read_bytes())
for fact in store["facts"]:
    if fact["fact_type"] == "dependency":
        origin = store["dependency_origins"][fact["id"]]
        print(fact["module"], fact["object"], fact["scope"], origin["version_source"])
for group in store.get("maven_diagnostics", []):
    print(group["module"], group["reason"], group["count"], group["declarations"])
PY
```

`api` の `ledger-core` は管理表から `1.2.0` を補います。`kafka-clients` は直接指定した
`3.8.0` で、用途はテストです。[記録の読み方](docs/evidence-store.md#依存の決定元と未解決の内訳)

### 入力診断と同名型の再現手順

合成ソースの一時コピーで `analyze` と `verify-readme` の診断を照合します。
次の検査は外部の構文検査を模擬し、モデルやネットワークを使いません。

```sh
uv run --locked --offline pytest -q tests/test_scoped_names.py \
  tests/test_input_diagnostics.py \
  tests/test_analysis_security.py tests/test_java_safety.py \
  tests/test_maven_production_sources.py tests/test_verification.py \
  tests/test_publication.py tests/test_publication_report.py
```

- `tests/test_scoped_names.py` は、長い業務型名の宣言一致と不一致、テストデータを除外したときの
  出力の同一性と取得記録の失効を検査します。リンク、本番ソース、認証情報を示す名前は保留します。
- `src/test/data/sample 01.csv` は、単独の通常ファイルで名前の問題が単語間の半角空白だけなら
  読み込まずに対象外として記録します。同じ場所にリンク、FIFO、種別不明の項目や
  読めない Java ソースがあれば `REJECT` です。従来の安全性テストにあった `pipe.java` も
  通常ファイルではないため、ハードリンクとは別に `unsafe_file` を 1 件数えます。
- 合成 `reactor` で `api` が直接依存するローカルモジュールは `common` だけです。
  `batch` にも同じ完全修飾名の型を置いたとき、参照先は `common` と確定します。
  従来の生成物と本番パッケージの区別を検査する負例では、
  一時コピーに `api` から `batch` への依存を加え、両方の本番型が見えれば `REJECT` になることを確かめます。
  追加依存を外すと、実行証跡がある合成例は `COMPLETE` に戻ります。

[入力診断の読み方](docs/verification.md#入力診断の読み方)と
[Java の参照先を絞る条件](docs/architecture.md#javaの同名型を探す範囲)も参照してください。

### Phase 2の評価を拡張する手順

1. `fixtures/analysis/manifest.json` にケースを追加して版を更新します。
   新規入力は `fixtures/analysis/<case_id>/source/` に置き、既存のPhase 1データは変更せず参照できます。
2. 抽出器を実行する前にソースと合成CI記録を読み、`fixtures/analysis/<case_id>.json` に事実、ファイル、シンボル、技術名、必須機能グループを記入します。出力からの自動更新は禁止です。
3. [手計算のテスト](tests/test_analysis_report.py) に期待する分子・分母、誤検出や見逃しを記入します。異常入力・用途の混入は小さな一時コピーで再現します。抽出規則を変更したときは抽出器の版も見直します。
4. 変更後は両Phaseのテストと上記の再現手順を実行します。出典のずれ、未解決、評価不能、事実と機能の欠落を別々に調べます。

## Phase 3の再現手順

[生成規則と監査記録](docs/generation.md) · [掲載事実の正解](fixtures/generation/manifest.json) ·
[採点仕様](docs/evaluation.md#phase-3の採点契約) · [見本](docs/examples/reactor/README.md)

上記の同期とPhase 2の解析を済ませ、リポジトリのルートで実行します。出力には解析対象や手書きREADMEを置いていない専用ディレクトリを指定します。既存ファイルの内容が違うときは上書きを拒否するため、生成規則を変更して比較する場合は別の保存先を指定します。

```sh
export UV_OFFLINE=1
uv run python -m proofreadme generate --evidence reports/evidence.json \
  --output-dir reports/ledger
uv run python -m proofreadme generate --evidence reports/evidence.json \
  --output-dir reports/ledger-repeat
diff -r reports/ledger reports/ledger-repeat
uv run python -m proofreadme evaluate-generation \
  --samples-dir reports/generated \
  --output reports/generation.json
uv run python -m proofreadme evaluate-generation \
  --samples-dir reports/generated-repeat \
  --output reports/generation-repeat.json
diff -r reports/generated reports/generated-repeat
cmp reports/generation.json reports/generation-repeat.json
uv run python -m proofreadme evaluate-generation --from-dir reports/generated \
  --output reports/recheck.json
cmp reports/generation.json reports/recheck.json
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

- `generate` は保存済みJSONから `README.md`、`audit.json`、必要な `badges/*.svg` を出力します。入力の事実IDと出典IDを再計算します。通常は終了コード0、未解決診断があれば1、入力や出力の異常は2です。
- `evaluate-generation` は `--dataset`（既定は `fixtures`）の解析用一覧を使います。
  `--samples-dir` を指定するとケースIDを論理名として生成物と `evidence.json` を保存します。
  `--samples-dir` と `--dataset` が同一の場合や、一方が他方を含む場合は、
  ケース別の保存先が入力と重なるのを防ぐため、生成前に終了コード2で停止します。
  `--from-dir` は同じ配置の既存出力を評価します。
  単独生成で保存した場合も、解析時の論理名と各ディレクトリ名をケースIDに揃えておけば評価できます。両方を省くとメモリ上だけで生成します。
  レポートの出力先はケース群の外です。`--output` を省くと標準出力になります。
- 全件採点できれば0、未解決や評価不能があればレポートを残して1、一覧の入力異常・レポート出力失敗は2です。誤記や欠落の有無はpytestで検査します。
  期待値は5件採点、誤記0/29、追跡29/29、抽出済み機能の掲載9/9、全体の網羅9/10です。
  Mixedの `export` だけが `missing_analysis` に残り、`missing_generation` は全件空です。
  根拠のある25欄はすべて掲載し、10欄は未確認です。
- ケースを追加するときは解析用の正解を先に作り、生成器を動かす前に `fixtures/generation/manifest.json` の掲載可能な事実と版、[手計算の期待値](tests/test_generation.py)を更新します。規則や表示を変更したら対応する版を見直し、[見本](docs/examples/reactor/README.md)の差を出典に照らして確認します。見本を採点の正解には使いません。

### モジュール別の選定を再現する

標準生成と `evaluate-generation` は[選定規則 `rules-3` と書式 `ja-2`](docs/generation.md#モジュールの選定と掲載率)を使います。
次のテストは5モジュールの作成順を逆にして全出力を照合し、入れ子の20モジュールでは
掲載5件と全パスの索引を検査します。HTTP操作とJobの保護、テスト用の型、候補なし、上限超過、
旧版の監査や改変したリンクの拒否も検査します。構文検査はテスト内で模擬します。

```sh
export UV_OFFLINE=1 UV_PYTHON_DOWNLOADS=never
uv run pytest tests/test_module_coverage.py tests/test_generation*.py \
  tests/test_benchmark*.py tests/test_staged.py tests/test_protected.py
mkdir -p reports
out=$(mktemp -d "$PWD/reports/modules.XXXXXXXX")
uv run python -m proofreadme evaluate-generation --samples-dir "$out/new" \
  --output "$out/new.json"
uv run python -m proofreadme evaluate-generation --from-dir "$out/new" \
  --output "$out/check.json"
cmp "$out/new.json" "$out/check.json"
uv run python -m proofreadme evaluate-benchmark --output "$out/old.json"
cmp fixtures/benchmark/baseline.json "$out/old.json"
```

合成5件では `overall.module_coverage` は9/9、手書き正解に対する `overall.coverage` は9/10です。
`evaluate-benchmark` と Phase 5d の `evaluate-publication` は比較用の旧規則を再生します。
新規の公開候補は[取得記録を指定した手順](#取得記録を指定して生成と検証を行う)で生成・検証してください。

### Markdownと図の検査

Pythonの生成・採点には不要です。構文検査にはNode.jsとインストール済みのChromeを使います。初回のみ次のコマンドで検査ツールを導入します。

```sh
npm install --prefix reports/tools --ignore-scripts --no-audit --no-fund \
  --no-save markdownlint-cli2@0.18.1 @mermaid-js/mermaid-cli@11.12.0
```

導入後はローカルのCLIだけを使います。次はmacOSのChromeの例です。ほかの環境では実行ファイルの場所を合わせてください。
合成5件で図を持つのはMixedとReactorです。Mermaid CLIが確認用に書き出すSVGはREADMEの生成物と分けます。

```sh
reports/tools/node_modules/.bin/markdownlint-cli2 'reports/generated/*/README.md'
chrome="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
export PUPPETEER_EXECUTABLE_PATH="$chrome"
reports/tools/node_modules/.bin/mmdc -i reports/generated/mixed/README.md -o reports/mixed.svg
reports/tools/node_modules/.bin/mmdc -i reports/generated/reactor/README.md -o reports/reactor.svg
```

### 配布版の構文検査を診断する

v0.2.0 で追加した `doctor` は正常な短い Markdown と図を使い、`verify-readme` と同じ環境で
構文検査と SVG の生成を試します。
配布用 wheel に Node.js、検査ツール、Chrome は含まれません。

Proofreadme の開発用チェックアウトで、[開発環境](#新しいチェックアウトでの実行)と
[構文検査ツール](#markdownと図の検査)を準備します。
次の例はこの版の wheel を新しい環境に導入し、合成例を生成、保存、再検証します。
最初の依存取得には通信が必要です。Node.js 本体は管理下の実行ファイルを使い、
ラッパーで起動できない場合は `node_bin` に本体の絶対パスを直接指定します。
macOS の標準位置以外に Chrome がある場合は、事前に
`PUPPETEER_EXECUTABLE_PATH` に実行ファイルの絶対パスを設定してください。

```sh
(
  set -eu
  root=$(pwd -P)
  work=$(cd "$(mktemp -d)" && pwd -P)
  node_bin=$(node -p 'process.execPath')
  tools="$root/reports/tools/node_modules/.bin"
  uv build --wheel --out-dir "$work/dist"
  uv export --locked --no-dev --no-emit-project > "$work/constraints.txt"
  uv venv --python 3.13 "$work/env"
  uv pip install --python "$work/env/bin/python" --no-build \
    --constraints "$work/constraints.txt" "$work"/dist/*.whl
  cd "$work"
  cli="$work/env/bin/proofreadme"
  "$cli" doctor --json --node "$node_bin" --tools-dir "$tools"
  set -- --node "$node_bin" --tools-dir "$tools" \
    --repo "$root/fixtures/analysis/reactor/source" \
    --context "$root/fixtures/verification/reactor.json"
  "$cli" verify-readme "$@" --save-dir bundle --output first.json
  "$cli" verify-readme "$@" --from-dir bundle --output saved.json
  "$work/env/bin/python" - <<'PY'
import json
from pathlib import Path
first, saved = [json.loads(Path(name).read_text()) for name in ("first.json", "saved.json")]
assert first["publication"]["decision"] == saved["publication"]["decision"] == "PARTIAL"
assert first["output_digest"] == saved["output_digest"]
PY
)
```

`--node` と `--tools-dir` はいずれも絶対パスです。
省略するとそれぞれ `PATH` の Node.js と、パッケージの位置を基準にした開発用の
`reports/tools/node_modules/.bin` を使います。対象の設定ファイルや実行ファイルは使いません。
診断は信頼できる作業場所で実行します。対象リポジトリが管理するディレクトリを
ツールの配置先や `PATH` に含めないでください。

両方の検査に通ると `doctor` は終了コード 0 と次の結果を返します。
実際の文書に対しては同じツールを指定し、改めて `verify-readme` を実行します。
上の合成例は CI の実行証跡がないため、構文に合格しても `PARTIAL` です。

```json
{
  "ok": true,
  "reasons": {},
  "syntax": {"markdownlint": "passed", "mermaid": "passed"}
}
```

診断に失敗すると終了コード 1 で、`reasons` に検査ごとの理由が入ります。
引数の誤りは 2 です。実際の検証では `issues` に `markdownlint_timeout` のように
検査名を付けて記録します。図がない場合だけ Mermaid は `not_applicable` になります。

| 理由 | 確認すること |
| --- | --- |
| `missing_dependency` | Node.js、各 CLI、Chrome の有無と配置 |
| `unsafe_tool_path` | 実行ファイルとリンク先が対象や保存物の中にないか |
| `launch_failed` | 実行権限、ラッパー、ブラウザを起動できる環境 |
| `timeout` | 1 回の処理が 30 秒以内に終わるか |
| `invalid_control` | Markdown の違反例まで合格する空の CLI や設定がないか |
| `invalid_svg` | 生成した SVG の有無、形式、図のサイズ警告 |
| `invalid_report` | Markdown の検査結果の欠損、形式、終了コードと件数の整合 |
| `document_violation` | 正常例が通り、実際の文書に警告以外の違反がある場合の文書内容 |

Markdown の行長規則 [MD013](docs/verification.md#行長の警告) は 80 を目安に警告します。
`verify-readme` の `warnings` は最終回の検査結果、`attempts[].warnings` は各回の検査結果です。
他の違反や、結果を確認できない検査は従来どおり公開を止めます。

依存導入後は次のテストをオフラインで実行できます。wheel のテストは新しい仮想環境に
パッケージを導入し、既存の Python 依存を再利用します。検査ツールの動作は模擬します。

```sh
uv run --locked --offline pytest -q tests/test_syntax.py tests/test_doctor.py \
  tests/test_release_build.py tests/test_verification.py \
  tests/test_publication.py tests/test_publication_report.py
```

## Phase 3.5の再現手順

[比較仕様と採用条件](docs/benchmark.md) · [手書きの優先度](fixtures/benchmark/priorities.json) ·
[固定ルールの実測レポート](fixtures/benchmark/baseline.json)

初回同期の後、同じチェックアウトのルートで実行します。Phase 1〜3のCLIと評価件数は変わりません。
`evaluate-benchmark` は既定の `--dataset fixtures` から既存5件と `benchmark/` 配下の追加5件を読みます。
保存先や終了コードは `evaluate-generation` と共通です。

```sh
export UV_OFFLINE=1
uv run python -m proofreadme evaluate-benchmark \
  --samples-dir reports/benchmark-samples --output reports/benchmark.json
uv run python -m proofreadme evaluate-benchmark \
  --output reports/benchmark-repeat.json
uv run python -m proofreadme evaluate-benchmark \
  --from-dir reports/benchmark-samples --output reports/benchmark-recheck.json
cmp reports/benchmark.json reports/benchmark-repeat.json
cmp reports/benchmark.json reports/benchmark-recheck.json
cmp fixtures/benchmark/baseline.json reports/benchmark.json
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

1. [手計算のテスト](tests/test_benchmark_data.py) は入力と掲載規則から求めた件数を検査します。
   [再現テスト](tests/test_benchmark_baseline.py) は比較用JSONのない入力コピーでも同じ結果になることを検査します。
2. 差があれば `diff -u fixtures/benchmark/baseline.json reports/benchmark.json` でケースごとに調べます。
   先に入力、候補、正解、規則、予算の変更を確認し、次に選択や本文の差、誤記、欠落、失敗の差を確認します。
3. ケースを追加するときは [追加分の一覧](fixtures/benchmark/analysis/manifest.json) に登録し、
   解析用正解、[掲載を許可する事実](fixtures/benchmark/generation/manifest.json)、優先度と理由、手計算を先に記入します。
   既存の5件は参照のまま維持します。比較対象の変更理由と影響範囲を記録し、該当するデータや規則の版を更新します。
4. 採点契約を変更したときは比較仕様と `benchmark_version` も更新します。
   基準を改訂するときだけ、旧版との差と手計算を照合し、再実行で一致した実測レポートを `baseline.json` に保存します。
   評価コマンドやテストから自動更新しません。実測値から正解や手計算を作らないでください。

### 生成した10件のMarkdown検査

[Phase 3と同じツール](#markdownと図の検査) を導入済みの環境で、既定の規則を使います。

```sh
reports/tools/node_modules/.bin/markdownlint-cli2 'reports/benchmark-samples/*/README.md'
```

10件とも指摘は0件、終了コードは0です。`api-many` の概要では長いHTTP操作の間に改行を入れ、
各操作のコード表記を保ちつつ、MD013の既定上限80文字に収めます。概要の形式評価では、改行を含む本文を対象に
バッククォートを除いて120文字以内かを検査します。
Markdownの行長と概要の簡潔さは別々に検査します。

### 複合3件の図の検査

上記の10件から、依存・参照の図がある3件をMermaid CLIで描画します。
macOSのChromeを使う例です。検査用のSVGは生成したREADMEと別に保存します。

```sh
chrome="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
export PUPPETEER_EXECUTABLE_PATH="$chrome"
for case_id in mixed reactor mixed-skew
do
  reports/tools/node_modules/.bin/mmdc \
    -i "reports/benchmark-samples/$case_id/README.md" \
    -o "reports/benchmark-$case_id.svg"
done
```

Markdownの図には連番が付きます。各ケースの `reports/benchmark-<ケースID>-1.svg` で、
矢印が宣言元から参照先へ向き、関係の種類とともにREADMEの説明と一致することを確認します。

## Phase 4の再現手順

[採用条件](docs/benchmark.md#phase-4で採用を検討する条件) · [実測結果と変更例](docs/phase4.md) ·
[選定と監査](docs/generation.md#phase-4の比較用選定)

### モデルを呼ばずに再生する

依存関係の同期後に、リポジトリのルートで実行します。保存先は `fixtures` の外にある新規ディレクトリです。
`--recording` は管理下の実測記録を使います。既存のREADMEや採点値を正解として使いません。

```sh
export UV_OFFLINE=1
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run python -m proofreadme evaluate-benchmark --output reports/phase4-baseline.json
cmp fixtures/benchmark/baseline.json reports/phase4-baseline.json
uv run python -m proofreadme compare-selection \
  --recording docs/experiments/phase4.json --output-dir reports/phase4
uv run python -m proofreadme verify-selection \
  --from-dir reports/phase4 --output reports/phase4-recheck.json
cmp reports/phase4/comparison.json reports/phase4-recheck.json
cmp docs/experiments/phase4.json reports/phase4/recording.json
```

上のMarkdown検査ツールを導入済みなら、全120件を検査できます。

```sh
reports/tools/node_modules/.bin/markdownlint-cli2 'reports/phase4/*/*/*/README.md'
```

`compare-selection` の保存先には次のファイルが入ります。

| ファイル | 確認する内容 |
| --- | --- |
| `recording.json` | 実行条件、単価、各ケースの開始時刻と経過時間、失敗コード、切替、候補と選択、採点ハッシュ |
| `<方式>/<回>/<ケース>/` | `README.md`、バッジ、`evidence.json`、`audit.json` |
| `<方式>/<回>/scores.json` | 従来の採点と、各欄の選択順 `choices`、概要本文 `overview_text` |
| `comparison.json` | 方式別の採用条件、集計、変動、各回の差分、ケース別の `lost`・`gained`、評価不能の理由 |

`verify-selection` は記録から再生成・再採点し、結果を標準出力または生成物の外のJSONに出します。
Phase 5aからは保存済みの `comparison.json` もバイト単位で照合します。
欠落、リンク、不一致、読み取り失敗なら各方式の `comparison_error` に理由を残し、採用不可、終了コード1とします。
`replayed` は各回の全件一致、`stable_cases` は独立3回で選択順と概要が一致したケース数です。
`scores.json` の `not_evaluated` は単一試行の範囲です。費用、時間、変動は `comparison.json` で確認します。
再生時の経過時間や費用は再計測せず、実験時の記録を引き継ぎます。
記録全体の `integrity` は意図しない変更の検出用です。入力とハッシュを同時に書き換えた場合の真正性は保証しません。

通常終了は0です。評価不能、照合不一致、最終失敗、比較条件の不一致は結果を残して1を返します。
記録形式・入力一覧・保存先のエラーは2です。採用条件の未達は実験の失敗と区別し、`eligible` に反映します。

### ローカルモデルで新しく測定する

この手順だけ、ローカルで起動済みのOllamaと導入済みのモデルを使います。
`UV_OFFLINE` はuvの通信を止めます。モデル呼び出しは `127.0.0.1:11434` に限定します。
プロキシ、リダイレクト、クラウドモデル、自動ダウンロードは使いません。
モデル名と版を照合し、各要求の前にモデルのダイジェストを再確認します。Phase 4・5cの実測は合成10件に限定します。

```sh
uv run --offline python -m proofreadme compare-selection \
  --model qwen3.6:35b-mlx --output-dir reports/phase4-new
uv run --offline python -m proofreadme verify-selection \
  --from-dir reports/phase4-new --output reports/phase4-new-recheck.json
cmp reports/phase4-new/comparison.json reports/phase4-new-recheck.json
```

計算資源の時間単価が分かっているときだけ、実行前に `--yen-per-hour` で円/時を指定します。
全方式で経過秒数に単価を掛けて3,600で割ります。追加額と追加時間は各方式30件の合計から
固定ルール30件の合計を引いて30で割ります。単価を省略した場合は費用を `null` にします。

[モデルのインターフェース](proofreadme/generation/ai.py) は設定を返す `describe` と
構造化応答を返す `complete` です。[実モデル](proofreadme/ollama.py) と
[オフライン用の模擬モデル](tests/test_experiment.py) を分けています。
方式を追加するときは入力、件数、シードと採点契約を固定し、正例と異常応答のテストを先に用意します。
保存済みの実測値を新しい正解に転用しません。

## 変更を評価する方法

| 手法 | 比較するもの | 具体例 |
| --- | --- | --- |
| 固定の評価データ（Golden Dataset） | 独立した正解と候補の掲載事実 | バッチの実行時刻に出典があるか |
| プロパティベーステスト | 多様な入力で共通して成立する性質 | 同じ事実を繰り返しても機能の網羅率は上がらない |
| メタモルフィックテスト | 入力を変更する前後の出力関係 | テスト専用Kafkaを追加しても本番のバッジと依存図は変わらない |
| ミューテーションテスト | 検証コードを変えたときのテストの反応 | テスト件数の条件を `> 0` から `>= 0` に変えるとテストが失敗する |
| 生成物への故障注入 | 意図的な誤記に対する検出結果 | 矢印の反転や架空のコマンドを含むREADMEを拒否する |

Phase 1から固定例とプロパティを使い、Phase 6で実際の抽出・生成・検証を通した試験に広げます。Phase 6bではmutmutも検討し、対象を固定した変異試験を採用しました。誤りを発見したら、まず小さな再現ケースを追加します。期待値を変える場合は、元の出典や要件の変更を記録します。

## 根拠の収集と生成

各事実にID、リポジトリ、コミット、モジュール、用途、プロファイル、ファイルとシンボルまたはCI実行ID、抽出器の版を付けます。依存には向きと関係の種類も必要です。監査用の詳細はREADMEと分けて記録します。

- **API**では本番用のマッピングと契約を照合します。OpenAPIの記載だけでは稼働中かどうかを判断しません。
- **バッチ**ではJobとStepの定義を追います。スケジュールや入出力先にはそれぞれ根拠を求めます。
- **ライブラリ**では配布対象の公開型と内部用の型を区別します。
- **ビルドとテスト**では同一コミットの環境、作業場所、引数、成果物、新しいレポートを確認します。成功表示だけで全モジュールを実行済みと扱いません。

Javaの構文解析にTree-sitter、CLIにargparseを採用しました。描画にはPythonの定型文とローカルSVGを使います。
Markdownと図は共通設定のmarkdownlint-cli2、Mermaid CLIで検査し、掲載した内容と根拠も別途照合します。

## モデルの比較と失敗時の処理

- Phase 3の固定ルールを基準に、[Phase 3.5の比較仕様](docs/benchmark.md) で主要機能の選定と概要を別々に評価します。
  入力には正解を含めません。将来モジュール単位で候補を絞るときは全方式に共通の処理として元の根拠IDを保持し、基準も再測定します。
- Phase 4でAIに任せるのは主要機能と概要に載せるIDの選定と順序です。概要は共通の定型文です。
  図の辺、技術名、パス、コマンドは根拠データから描画します。
- Codex、Claude Code、Copilot CLI、利用できるGLM・DeepSeek、必要に応じてOllamaを比較します。Promptfooを使う場合も採点規則は共通です。別モデルの評価は欠落や読みやすさの調査に使い、公開可否の決定はプログラムで行います。
- 候補外の選択や形式違反は理由を返して最大2回まで再試行します。それでも通らないときは固定ルールに戻します。抽出漏れは再解析し、省略した版にも同じ検査を行います。
- Phase 5で [公開判定の12件](fixtures/publication-cases.json)、全17,496通りの有効入力、
  異常入力を検査します。
  評価用の正解がない実リポジトリでは、出典との照合や安全検査の結果から [公開判定](docs/publication-policy.md) を行います。

## 将来の差分更新

Phase 7では他のリポジトリの探索や一括実行、GitHubへの反映は行いません。

キャッシュにはコミット、共通ビルド設定、抽出器・辞書・判定規則・テンプレート・モデル・プロンプトの版を反映します。親設定の変更時は対象モジュールを再計算し、自動生成部分だけの変更による再実行の連鎖を防ぎます。

## Phase 5bの自動検証

[検査内容と失敗時の処理](docs/verification.md) を参照してください。
[Markdownと図の検査](#markdownと図の検査) と同じツールを導入後に実行します。
macOSの既定位置以外のChromeは `PUPPETEER_EXECUTABLE_PATH` で絶対パスを指定します。

```sh
export UV_OFFLINE=1
uv run pytest tests/test_verification.py tests/test_syntax.py \
  tests/test_java_annotations.py tests/test_maven_provenance.py
uv run python -m proofreadme verify-readme \
  --repo fixtures/analysis/reactor/source \
  --context fixtures/verification/reactor.json \
  --save-dir reports/verified-reactor --output reports/verification.json
uv run python -m proofreadme verify-readme \
  --repo fixtures/analysis/reactor/source \
  --context fixtures/verification/reactor.json \
  --from-dir reports/verified-reactor --output reports/verification-saved.json
uv run python - <<'PY'
import json
from pathlib import Path
first, saved = [
    json.loads(Path("reports", name).read_text())
    for name in ("verification.json", "verification-saved.json")
]
assert first["final"] == saved["final"] == "incomplete"
assert first["sections"] == saved["sections"]
assert first["output_digest"] == saved["output_digest"]
PY
```

`--save-dir` は新規専用ディレクトリです。`--from-dir` では保存済みのファイルを変更しません。
上記の例では、実行条件が未確認のビルド・テストを省いて再検査した結果が `incomplete` になります。
保存済みの検査は1回なので、両者の `sections` と `output_digest` を照合します。
検査完了は0、停止時は診断を残して1、取得記録や出力先の入力エラーは2です。

### 既存 README の手書き領域を保護する

信頼済みの取得記録で `managed` を指定すると、標準生成と検証で変更案を作れます。
ソース内の設定を採用しません。通常の生成、独自書式、直接の AI 生成ではこの処理を行いません。
次は README がない場合の合成例です。実際の取得では呼び出し側で取得時点の原本と突き合わせます。

```sh
work=$(mktemp -d)
python3 - "$work/context.json" <<'PY'
import json
import sys
from pathlib import Path

record = json.loads(Path("fixtures/verification/reactor.json").read_bytes())
record["managed"] = {
    "initialize": True,
    "readme_sha256": None,
    "managed_sha256": None,
    "images": {},
}
Path(sys.argv[1]).write_text(json.dumps(record))
PY
set -- --repo fixtures/analysis/reactor/source --context "$work/context.json"
uv run --offline proofreadme generate "$@" --output-dir "$work/proposal"
uv run --offline proofreadme verify-readme "$@" --from-dir "$work/proposal" \
  --output "$work/verified.json"
uv run --offline pytest -q tests/test_managed.py tests/test_generation_context.py
```

- `initialize: true` は境界のない初回だけです。既存文書がある場合は
  `readme_sha256` に原本全体の SHA-256 を小文字の 16 進数で指定します。
  原本をそのまま先頭に残し、空行を挟んで末尾に管理領域を追加します。
- 更新時は `initialize: false` にし、前回確認した `changes.next` の
  `managed_sha256` と `images` を使います。前者は開始コメント行の改行直後から
  終了コメント行の直前までのバイト列、後者は管理画像のパスごとの SHA-256 です。
  `readme_sha256` だけは今回の取得時点の原本に合わせます。未確認の手修正を
  管理領域の新しい基準として自動採用しないでください。
- 境界には独立した行の `<!-- proofreadme:start -->` と
  `<!-- proofreadme:end -->` を使います。入れ子、重複、片側のみ、
  コードブロック内などの疑似境界は拒否します。UTF-8 で 2 MiB までの文書を扱い、
  境界外の改行、末尾改行の有無を保ちます。相対 Markdown リンクと画像は
  出力または対象内の存在を照合します。外部 URL の取得や HTML のリンク検査はしません。
- 検証は管理部分だけを構文ツールに渡し、手書き部分は原本とバイト比較します。
  `changes.files` は反映を許す README と画像のパス別 SHA-256、
  `changes.changed` は実際に変わるパスです。監査、証拠、診断 JSON は反映しません。
  衝突時は `managed_image_conflict`、取得後の変更は `managed_source_mismatch`、
  管理部分の不一致は `managed_region_mismatch` で停止します。再現に失敗した場合は
  反映用の一覧を返しません。ソースには書き込みません。

### 名前解決と根拠の回帰テスト

合成データの一時コピーを使い、元の入力と手書きの正解は変更しません。
以下のテストは外部の構文検査だけを模擬します。実際の構文検査は上記のCLIで確認します。

```sh
uv run --offline pytest tests/test_java_annotations.py \
  tests/test_maven_provenance.py \
  tests/test_verification.py::test_reactor_local_mapping_never_reaches_verified_readme
```

- reactorの同じパッケージに独自の `GetMapping` を加えると、ワイルドカードimportでは
  `GET /accounts/{id}` が消え、再解析後も `extraction_gap` が残り停止します。
  明示的なimportに戻すと、実行記録付きの検証で同じ経路を掲載し `verified` になります。
- 親で定義した `child.artifactId` を子から参照した場合、正しい座標を追跡できます。
  子の上書き、兄弟間の独立性、未解決、循環、別の要素の値で作り直した不正な出典も検査します。

## Phase 5cの再現手順

[7方式の条件、モデルの追加方法と実測](docs/phase5c.md) を参照してください。
次のコマンドはモデルに接続せず、3モデルの全選択を再生し、保存済みの出力と採点を照合します。

```sh
export UV_OFFLINE=1
uv run pytest tests/test_extended_selection.py
for model in qwen3.6 qwen3.8 qwen4
do
  out="reports/phase5c-$model"
  uv run python -m proofreadme compare-selection \
    --recording "docs/experiments/phase5c-$model.json" --output-dir "$out"
  uv run python -m proofreadme verify-selection \
    --from-dir "$out" --output "$out.json"
  cmp "$out/comparison.json" "$out.json"
done
```

## Phase 5dの公開判定

[公開判定の仕様](docs/publication-policy.md) と [合成10件の結果](docs/experiments/phase5d.json)
を参照してください。`verify-readme` にも `publication.input` と `publication.decision` が入ります。

純粋関数と判定入力のテストはPythonだけで実行できます。固定12件と不正入力を検査し、
独立した表で全17,496通りを1件ずつ照合して、P1〜P3の成立を確認します。
期待する内訳は `COMPLETE` が1件、`PARTIAL` が255件、`REJECT` が17,240件です。

```sh
export UV_OFFLINE=1
uv run pytest tests/test_publication.py tests/test_publication_report.py
uv run python - <<'PY'
import json
from pathlib import Path
cases = json.loads(Path("fixtures/publication-cases.json").read_text())
Path("reports").mkdir(exist_ok=True)
Path("reports/input.json").write_text(json.dumps(cases[0]["input"]))
PY
uv run python -m proofreadme decide-publication --input reports/input.json
```

`decide-publication` は1件分の判定入力を取ります。入力を検証した結果を `valid`、
判定を `decision` に返します。入力自体の出所や検査済みであることは保証しません。
`COMPLETE` は終了コード0、部分版と不合格は1です。重複キーや不正な型、64 KiBを超える入力も拒否します。

[構文検査ツール](#markdownと図の検査) を導入後、合成10件の生成から判定までを繰り返します。
公開判定の `store_digest` は依存バージョンの出典も含む証拠全体が対象です。
`dependency_origins` の追加で、実測レポートの `api`（依存2件）と `reactor`（依存5件）の
ハッシュが変わりました。さらに `reactor` では、ルートの `packaging` とルート・子3件の
コンパイル対象を示す `settings` 5件を追加したため、ハッシュを更新しました。
Maven の実行フェーズの出典 `lifecycles` も `api` の1件と `reactor` の3件が照合対象です。
v0.5.0 では `library-many` の公開インターフェースからレコードへの参照を
`signature_records` に追加したため、この 1 件の `store_digest` も更新しました。
固定 10 件の判定入力と結果は従来どおりです。

```sh
uv run python -m proofreadme evaluate-publication \
  --output reports/publication.json
uv run python -m proofreadme evaluate-publication \
  --output reports/publication-repeat.json
cmp reports/publication.json reports/publication-repeat.json
cmp reports/publication.json docs/experiments/phase5d.json
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

`evaluate-publication` は全件判定して不合格がなければ0、1件でも不合格なら1です。
部分版は公開候補に含めません。一覧の異常や入出力エラーは2です。
`--dataset` は既定で `fixtures` を指し、既存5件と追加5件の一覧、取得記録、合成ソースを読みます。
検証ケースごとの期待値や採点結果を判定器に渡しません。

### 公開候補の一覧を集計する

`summarize-publication` は呼び出し側が指定した一覧だけを 1 件ずつ再検証します。
リポジトリの探索、生成、CI の起動、モデルへの問い合わせ、GitHub への反映は行いません。
判定には毎回、元ソースと取得記録、保存した生成物を使います。集計値と保存済みの判定は公開の許可に使えません。

次の例は [構文検査ツール](#markdownと図の検査)を導入したチェックアウトで実行します。
合成ライブラリは生成し、API は生成に失敗したものとして一覧に残します。

```sh
export UV_OFFLINE=1 UV_PYTHON_DOWNLOADS=never
mkdir -p reports
work=$(mktemp -d "$PWD/reports/publication.XXXXXXXX")
uv run proofreadme generate --repo fixtures/evaluation/library/source \
  --context fixtures/verification/library.json --output-dir "$work/library"
cat > "$work/targets.json" <<'JSON'
{
  "cases": {
    "library": {
      "repo": "../../fixtures/evaluation/library/source",
      "context": "../../fixtures/verification/library.json",
      "from_dir": "library",
      "reference": {"dataset": "../../fixtures", "case_id": "library"}
    },
    "failed": {
      "repo": "../../fixtures/evaluation/api/source",
      "context": "../../fixtures/verification/api.json",
      "from_dir": null,
      "reference": {"dataset": "../../fixtures", "case_id": "api"}
    }
  }
}
JSON
for name in first second; do
  uv run proofreadme summarize-publication --manifest "$work/targets.json" \
    > "$work/$name.json" || test "$?" = 1
done
cmp "$work/first.json" "$work/second.json"
cat "$work/first.json"
uv run pytest -q tests/test_publication_summary.py tests/test_publication.py
```

`totals.planned` は 2、`generated` は 1、`PARTIAL` は 1、`not_evaluated` は 1 です。
合成ライブラリの必須機能は 1 件、API は 2 件です。確認できた掲載は 1/3、
未採点の必須機能は 2 件です。生成失敗を含むので集計コマンドは終了コード 1 で JSON を返します。

- `cases` のキーには一意で公開可能な識別子を使います。各行のパスは一覧の親ディレクトリ基準です。
  一覧、取得記録、正解、構文検査ツールは全対象および全生成物の外で管理します。
  生成時と同じ `parent_cache` や `maven_profile` があれば各行に指定します。
  取得記録付き AI 版の行には生成時に別途保持した `ai_digest` も指定してください。
  検査環境の `--node` と `--tools-dir` はコマンドに指定します。
- `generated` は保存先に通常ファイルの `README.md` と `audit.json` を確認できた件数です。
  後で改変を検出し `REJECT` になったケースも含みます。生成失敗は `from_dir: null` で記録します。
  保存先の欠落や行の形式不備も `decision: null` とし、3 判定と未判定の合計は常に入力総数になります。
  `issues` は各停止理由に該当する対象の数です。同じ対象で同じ理由が複数出ても 1 件です。
- `totals.warnings` は規則別に最終回の警告を合計します。たとえば `{"MD013": 3}` は
  3 行の警告です。ほかの理由で `REJECT` になった対象も含みます。
  各行の `warnings` は警告がなければ `{}`、Markdown 検査が完了しなければ `null` です。
  検査が完了した対象の数は `totals.markdown_checked` で確認できます。
- 任意の `reference` で [Phase 3 の正解](docs/evaluation.md#phase-3の採点契約)を指定します。
  `coverage` は正解のある全必須機能に対する掲載確認数の割合です。未採点の必須機能も分母と
  `coverage.unscored` に残します。各行の `module_coverage` は候補のあるモジュールの掲載率です。
  `errors` は採点できた掲載事実の誤記件数です。正解なしや検証停止は `score_failure` に理由を残し、
  `totals.scored` と `totals.unscored` で採点範囲を示します。採点が 0 件なら誤記件数と率は `null` です。
- `handwritten_checked` は取得記録の `managed` に従って境界外を比較できた件数、
  `handwritten_changes` は境界外のバイト列が異なる README の件数です。比較できたものがなければ `null` です。
  画像や管理領域だけの差分は手書き変更に数えません。境界が壊れている場合も検証は拒否します。
- JSON は標準出力に返します。不合格、未判定、指定した正解での採点失敗があれば終了コード 1、
  一覧全体の形式エラーや入出力異常は 2、それ以外は 0 です。正解を省略した場合も判定できます。
  [Python API](proofreadme/publication_summary.py) では
  `summarize_publication(Path("targets.json"))` で同じ結果を取得できます。

### 一覧の診断

前の例の一覧に `--diagnostics` を指定すると、対象別の診断と集計に加えて、
まず調べる項目を各対象に 1 件ずつ返します。省略時は従来の JSON 形式です。

```sh
uv run --offline proofreadme summarize-publication \
  --manifest "$work/targets.json" \
  --diagnostics > "$work/details.json" || test "$?" = 1
uv run --offline pytest -q tests/test_publication_diagnostics.py
```

- `cases[].diagnostics.next_action` は `collect_ci_evidence`（実行記録の確認）、
  `check_extraction`（解析漏れ）、`check_selection`（選定漏れ）などです。
  `totals.diagnostics.next_actions` の合計は未判定を含む全入力件数です。
  `continue_validation` も追加確認へ進む目安です。自動で再実行や反映は行いません。
- `missing_sections` と `has_executed_tests` は検証が成立した場合に返します。
  `unresolved` には解析で残った理由ごとの件数を示します。
- 独立した正解で採点できた場合、`missing_analysis` と `missing_generation` は
  必須機能の解析漏れと選定漏れの件数、`fact_errors` は誤記件数と採点対象の事実数を示します。
  採点できなければ各値は `null` です。集計時は `score_failures`（未採点の理由）、
  `unknown_required`（必須機能数が不明な対象数）、`modules_checked`（掲載率の確認対象数）も確認します。
- `complete_with_errors` は採点で誤記が見つかった `COMPLETE` の件数、
  `complete_unscored` は未採点の `COMPLETE` の件数です。判定条件は変わりません。
  個別レビューが必要な件数の実測には、運用側が実際に行った確認の記録が別途必要です。

## Phase 5eのSpring Batchの名前解決

戻り値とBuilderの片方ずつの衝突、通常のBean、HTTPとMavenの回帰、
READMEの検証から公開判定までを次のコマンドで確認します。

```sh
uv run --offline pytest tests/test_java_batch.py tests/test_java_annotations.py \
  tests/test_maven_provenance.py tests/test_verification.py \
  tests/test_publication.py tests/test_publication_report.py
```

reactorの一時コピーに独自のJob・Stepと各Builderを加え、変更後のスナップショットを
取得記録と合成の実行証明に使います。実行ID、モジュールとCI記録のハッシュも照合します。
衝突時は2回の検査とも該当名をREADMEに載せず、理由は `extraction_gap` だけで、
公開判定は `REJECT` です。完全修飾名で両方の型を指定すると `COMPLETE` になります。
依存先モジュールの同一パッケージにある別ファイルの型には、明示的なimportが優先します。

外部の構文検査を模擬するテストに加え、[固定ベンチマーク](#phase-35の再現手順)、
[Phase 5cの630件の再生](#phase-5cの再現手順)、
[Phase 5dの実際の構文検査と判定](#phase-5dの公開判定) を同じ入力で繰り返します。
各モデルの再生後に `cmp "$out/recording.json" "docs/experiments/phase5c-$model.json"`
で記録も比較できます。

## Phase 6aのメタモルフィックテスト

[入力ごとの期待差分](docs/evaluation.md#phase-6aの入力変更) を定義してから、
解析、固定ルール生成、検証、公開判定を通します。HTTPのパスはHypothesisで8例を生成します。
通常は外部構文検査だけを模擬します。2行目は上記のNode.jsとChromeの用意が必要です。

```sh
uv run --offline pytest tests/test_metamorphic.py
PROOFREADME_REAL_SYNTAX=1 uv run --offline pytest tests/test_metamorphic.py
```

## Phase 6bのミューテーションテスト

[測定条件と結果](docs/evaluation.md#phase-6bのミューテーションテスト) を参照してください。
無変更の対照を先に実行します。見逃しか評価不能があれば終了コード1なので、追加前のみ1を期待します。
作業ツリーの実装は変更しません。1回のpytestにつき上限90秒です。

```sh
mkdir -p reports
uv run --offline pytest tests/test_mutations.py tests/test_mutation_guards.py
uv run --offline python -m tools.mutations --original > reports/before.json ||
  test "$?" = 1
cmp reports/before.json docs/experiments/phase6b/before.json
uv run --offline python -m tools.mutations > reports/after.json
cmp reports/after.json docs/experiments/phase6b/after.json
```

## Phase 6cの故障注入

[誤記の種類と期待する診断](docs/verification.md#phase-6cの故障注入) を先に固定します。
正常な保存物の再検証と、各故障での拒否理由・該当欄・公開判定・保存物の不変性を検査します。
2行目は外部の構文検査ツールを導入済みの環境で実行します。

```sh
uv run --offline pytest tests/test_fault_injection.py
PROOFREADME_REAL_SYNTAX=1 uv run --offline pytest tests/test_fault_injection.py
```

## Phase 6dの先行評価

初回の比較対象は [#14](https://github.com/kouboyz/proofreadme/pull/14) の
`a8478a156ebd63f27ff885205f28c565985a228a` です。以下の最終行で初回結果と一致するのはこの版です。
現在の版での照合は [Phase 6jの手順](#phase-6jの再現手順) を使います。

[比較と限界](docs/phase6d.md) · [掲載事実の出典](docs/phase6d-sources.md) ·
[許可した5件の固定版](fixtures/oss/pins.json) · [代表宣言の正解](fixtures/oss/features.json)

Python 3.13、uv、curlと[構文検査ツール](#markdownと図の検査)を用意します。
pytestでは合成入力と保存したレポートだけを使います。実測は下記の別操作です。
取得用と出力用に、同時に他のプロセスが変更しない新規ディレクトリを使用します。

```sh
export UV_OFFLINE=1
uv run pytest tests/test_oss_sources.py tests/test_oss_pilot.py
work=$(mktemp -d)
uv run python -m tools.oss_sources "$work/archives"
```

`UV_OFFLINE` はuvの通信だけを止めます。上の最終行だけがcurlでGitHubの公開アーカイブを取得します。
初回のSHAは各許可対象で `git ls-remote https://github.com/所有者/名前.git HEAD` を使って確定しました。
再現時にHEADを引き直しません。展開前にアーカイブのハッシュを検査します。
GitHubで再圧縮されてハッシュが変わった場合も停止するため、照合済みアーカイブをローカルに保管してください。
リポジトリのソースやアーカイブをGitに追加しないでください。

```sh
for run in first repeat
do
  uv run python -m tools.oss_pilot --archives "$work/archives" \
    --output-dir "$work/$run" || test "$?" = 1
done
diff -r -x metrics.json "$work/first" "$work/repeat"
diff -r -x metrics.json docs/experiments/phase6d "$work/first"
```

評価中のモデル呼び出し、ビルド、対象のフック実行、リモート書き込みはありません。
展開用の一時領域に範囲内の通常ファイルだけを書き、実行属性を復元しません。
各リポジトリの処理は240秒で打ち切り、異常終了も分母に残します。
`comparison.json` の `cases` に各欄の引用数、検証状態、判定入力、診断、照合結果を記録し、
処理できなかったケースの評価値は `null` とします。REJECTまたは評価不能があれば終了コード1です。
固定した初回結果は5件ともREJECT、評価不能0件です。時間とメモリだけを `metrics.json` に分離します。

## Phase 6eの再現手順

この節の実測結果は [#15](https://github.com/kouboyz/proofreadme/pull/15) の
`338ea207f491705dac558f2a17db10165fee1319` で再現します。

[修正前後の比較](docs/phase6e.md) · [合成テスト](tests/test_maven_test_sources.py)

テスト用の公開型・HTTP操作・importを持つ2モジュールと、本番の参照を持つ構成を使います。
追加設定がない同名パスの正例、同名型による参照先の混同、読めない宣言と旧版の監査記録の拒否も検査します。
通常のテストはOSSソースを必要としません。外部の構文検査を導入した環境では実描画も確認できます。

```sh
export UV_OFFLINE=1
uv run pytest tests/test_maven_test_sources.py tests/test_oss_pilot.py
PROOFREADME_REAL_SYNTAX=1 uv run pytest tests/test_maven_test_sources.py
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

実測には[Phase 6dの手順](#phase-6dの先行評価)で取得し、ハッシュを照合した同じ5アーカイブを使います。
下記の `work` は取得時と同じディレクトリです。新しい出力先を使い、時間とメモリを除いて比較します。

```sh
for run in after after-repeat
do
  uv run python -m tools.oss_pilot --archives "$work/archives" \
    --output-dir "$work/$run" || test "$?" = 1
done
diff -r -x metrics.json "$work/after" "$work/after-repeat"
diff -r -x metrics.json docs/experiments/phase6e "$work/after"
diff -u docs/experiments/phase6d/guava/README.md "$work/after/guava/README.md"
```

最初の2つの差分は空、最後はGuavaの変更が表示されます。
判定にREJECTを含むため実測の終了コードは1です。5件の採点完了と未測定件数はJSONで確認します。
[固定ベンチマーク](#phase-35の再現手順)、[630件の再生](#phase-5cの再現手順)、
[公開判定の再現](#phase-5dの公開判定)も実行します。

## Phase 6fの再現手順

[判定範囲](docs/architecture.md#mavenの本番ソース配置) ·
[合成ケース](tests/test_maven_production_sources.py) · [比較と見本](docs/phase6f.md)

[#15](https://github.com/kouboyz/proofreadme/pull/15)を起点に、親の相対パスを継承する本番型と、同じ本番ルート内外のテスト用型を合成しました。
修正前は最初の15件中14件が失敗しました。子の上書き、親の不一致、追加のテスト用ルート、
同名型の衝突、出典の削除やIDを再計算した改変も検査します。
[追加レビューの再現](docs/phase6f.md#追加レビュー後の再評価)では、宣言されたソースルート直下に
独自アノテーションを置き、パッケージ配下でのワイルドカードimportと明示的なimportを比較します。
古い所属が残った目録とビルド種別を変更した目録も検査します。
[Android Javaの合成テスト](tests/test_android_java_scope.py)では対象外パス、通常版との同名型、
対象外の依存先、テスト依存、入力の安全検査と旧版の出典の拒否を確認します。通常のpytestには公開OSSを使いません。

```sh
export UV_OFFLINE=1
uv run pytest
uv run ruff check .
uv run ruff format --check .
PROOFREADME_REAL_SYNTAX=1 uv run pytest tests/test_maven_test_sources.py \
  tests/test_maven_production_sources.py tests/test_android_java_scope.py
```

[固定ベンチマーク](#phase-35の再現手順)、[Phase 5cの再生](#phase-5cの再現手順)、
[Phase 5dの公開判定](#phase-5dの公開判定)は同じ入力で照合します。
OSSの実測は[Phase 6d](#phase-6dの先行評価)でハッシュを確認した5アーカイブを使います。
`work` は取得時のディレクトリです。最初に#15で[Phase 6eの手順](#phase-6eの再現手順)を実施し、
その後、#16のマージ時点 `21774008a6e4c80bdf21139e0acb8f2df206d70b` で新規出力先に2回記録します。Android Javaを含む中間結果は
`ed4a80175621256568fac2ee4a9602012132e8b9` で同じ手順を使って測定し、
[別のディレクトリ](docs/experiments/phase6f-with-android)に保存しています。

```sh
for run in phase6f phase6f-repeat
do
  uv run python -m tools.oss_pilot --archives "$work/archives" \
    --output-dir "$work/$run" || test "$?" = 1
done
diff -r -x metrics.json "$work/phase6f" "$work/phase6f-repeat"
diff -r -x metrics.json docs/experiments/phase6f "$work/phase6f"
diff -u docs/experiments/phase6e/guava/README.md "$work/phase6f/guava/README.md"
```

REJECTを含むため評価コマンドの終了コードは1です。初めの差分2つは空、最後だけ見本の変更が表示されます。
評価不能0件と公開判定は比較JSONで確認します。計測値は別に保存します。

### Guavaの用途別内訳

同じ入力を#15と現行の解析器で読み、Java目録の全件と `android/` 除外後の内訳、
両方の版から `android/` を除いて比較したテスト用パス集合のハッシュ、用途別の事実、
ベンチマークと参照先未確定の内訳を表示します。採点と分けて実行します。
下のZIPには#15のProofreadmeの解析コードだけが入ります。

```sh
git archive --format=zip 338ea207f491705dac558f2a17db10165fee1319 proofreadme > "$work/base15-jvm.zip"
for code in "$work/base15-jvm.zip" "$PWD"
do
  PYTHONPATH="$code:$PWD" uv run python -P - "$work/archives" <<'PY'
import sys
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from proofreadme.analysis import analyze
from proofreadme.analysis.evidence import digest
from tools.oss_sources import PINS, checked, unpack

with TemporaryDirectory() as tmp:
    root = Path(tmp).resolve()
    unpack(checked(Path(sys.argv[1]), "guava"), PINS["guava"].prefix, root)
    store = analyze(root, "guava")
files = {s.file: s.usage for s in store.files if s.language == "Java"}
refs = {e.id: e.file for e in store.evidence}
print(store.snapshot, Counter(files.values()))
print(Counter(u for p, u in files.items() if not p.startswith("android/")))
print(digest(sorted(p for p, u in files.items() if u == "test" and not p.startswith("android/"))))
print(Counter((f.fact_type, f.usage) for f in store.facts))
print(Counter((f.fact_type, f.usage) for f in store.facts if "/benchmark/" in refs[f.evidence_id]))
print(Counter(files[i.file] for i in store.unresolved if i.reason == "ambiguous_import"))
PY
done
```

## Phase 6gの再現手順

この節の実測は [#17](https://github.com/kouboyz/proofreadme/pull/17) の
`f8967b182e0ca1604fa03dd6735ab6bcf6d2e48d` で再現します。

[独立照合の仕様](docs/evaluation.md#phase-6gのjava参照の照合) · [5件の結果と出典](docs/phase6g.md)

実装前の[合成テスト](tests/test_oss_imports.py)で、正しい参照も行番号・向き・完全修飾名の違う参照も
未測定になることを再現しました。抽出済みの結果を固定し、参照元だけを書き換える検査も行います。
[保存結果のテスト](tests/test_oss_pilot.py)では2組の出典を固定し、採点以外の差分がないことを確認します。

[追加レビュー](docs/phase6g.md#追加レビューでの再評価)の回帰では、同名の公開型を
標準配置と `sourceDirectory=src` に置き、片方の削除とテスト指定の追加で掲載可否を確認します。
生成物と同名のパッケージ、深いルート、壊れた宣言、未解決の親とテスト指定の組み合わせも検査します。
修正前の `c0c812f`、再レビュー前の `972d2bb` と修正後で下記の実測を別々の出力先に記録し、
それぞれを保存済みの `phase6g` と照合します。計測値以外の差分はありません。

```sh
export UV_OFFLINE=1
uv run pytest tests/test_oss_imports.py tests/test_oss_pilot.py tests/test_oss_sources.py
PROOFREADME_REAL_SYNTAX=1 uv run pytest tests/test_metamorphic.py \
  tests/test_fault_injection.py tests/test_maven_test_sources.py \
  tests/test_maven_production_sources.py tests/test_android_java_scope.py
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

実測には[Phase 6dの取得手順](#phase-6dの先行評価)の同じ `$work/archives` を使います。
先に[Phase 6fの手順](#phase-6fの再現手順)で比較元を確認し、Phase 6gでは未使用の出力先に記録します。

```sh
for run in phase6g phase6g-repeat
do
  uv run python -m tools.oss_pilot --archives "$work/archives" \
    --output-dir "$work/$run" || test "$?" = 1
done
diff -r -x metrics.json "$work/phase6g" "$work/phase6g-repeat"
diff -r -x metrics.json docs/experiments/phase6g "$work/phase6g"
diff -r -x metrics.json -x comparison.json docs/experiments/phase6f "$work/phase6g"
diff -u docs/experiments/phase6f/comparison.json "$work/phase6g/comparison.json"
```

5件ともREJECTのため評価コマンドの終了コードは1です。最初の差分3つは空になります。
最後の差分はGuavaの参照2件と、Guava・全体の未測定件数と誤記の分母だけです。
計測値は毎回変わるため別ファイルで比較します。

## Phase 6hの再現手順

この節ではPhase 6hのマージ時点 `72d940ca06bf69d78803dc2c7857181edbe54819` のツールを使います。

[Spring Batchの抽出規則](docs/architecture.md#spring-batchの宣言) ·
[抽出と掲載の採点](docs/evaluation.md#phase-6hの抽出と掲載) · [変更前後の結果](docs/phase6h.md)

通常のテストでは[合成Java](tests/test_batch_methods.py)、[独立照合の合成例](tests/test_oss_batch.py)、
[保存結果](tests/test_oss_pilot.py)を使います。実構文検査には[ローカルの検査ツール](#markdownと図の検査)が必要です。

[追加レビュー](docs/phase6h.md#追加レビューでの再評価)の合成例は、競合するBeanの可視性・用途を変更し、
公開候補と診断の差を検査します。独立照合では抽出済みの事実を固定し、Builderの引数表記、
テストルートやビルド境界を変更して、誤記・未測定・網羅率の分母と分子も照合します。
ワイルドカードの追加、独自型・型引数による名前の隠蔽、明示名の行、親座標の重複も検査します。

```sh
export UV_OFFLINE=1
uv run pytest tests/test_batch_methods.py tests/test_java_batch.py \
  tests/test_oss_batch.py tests/test_oss_pilot.py
PROOFREADME_REAL_SYNTAX=1 uv run pytest tests/test_batch_methods.py
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

回帰検証では、Phase 1〜3の繰り返しと再採点、[固定基準](#phase-35の再現手順)、
[Phase 4](#モデルを呼ばずに再生する)と[5c](#phase-5cの再現手順)の保存記録再生、
[保存物の検証](#phase-5bの自動検証)、[公開判定](#phase-5dの公開判定)、
[名前解決](#phase-5eのspring-batchの名前解決)、[変異の比較](#phase-6bのミューテーションテスト)を実施します。
実構文検査はPhase 6a、6c、6e、6fでも繰り返します。

```sh
PROOFREADME_REAL_SYNTAX=1 uv run pytest tests/test_metamorphic.py \
  tests/test_fault_injection.py tests/test_maven_test_sources.py \
  tests/test_maven_production_sources.py tests/test_android_java_scope.py
```

実測では[Phase 6dの取得手順](#phase-6dの先行評価)でハッシュを確認した同じ `$work/archives` を使います。
Phase 6hのルートで、#17のコードを含むGit履歴と新規出力先を用意します。
比較元はProofreadmeのPythonパッケージだけを別ディレクトリに展開します。
両方に現行の `tools` と同じ構文検査ツールを使い、未掲載の抽出結果も同じ条件で照合します。

```sh
base=f8967b182e0ca1604fa03dd6735ab6bcf6d2e48d
out=$(mktemp -d "$work/phase6h.XXXXXXXX")
mkdir -p "$out/base/reports"
git archive "$base" proofreadme | tar -x -C "$out/base"
ln -s "$PWD/reports/tools" "$out/base/reports/tools"
for version in phase6h-before phase6h
do
  code="$PWD"
  if test "$version" = phase6h-before
  then
    code="$out/base:$PWD"
  fi
  for run in first repeat
  do
    PYTHONPATH="$code" uv run python -P -m tools.oss_pilot \
      --archives "$work/archives" --output-dir "$out/$version-$run" || \
      test "$?" = 1
  done
  diff -r -x metrics.json "$out/$version-first" "$out/$version-repeat"
  diff -r -x metrics.json "docs/experiments/$version" "$out/$version-first"
done
diff -r -x metrics.json -x comparison.json -x batch "$out/phase6h-before-first" "$out/phase6h-first"
diff -u "$out/phase6h-before-first/batch/README.md" "$out/phase6h-first/batch/README.md"
```

5件ともREJECTなので評価コマンドの終了コードは1です。各回の `unscored` は0件です。
最後の `diff -u` だけが差分を表示し、終了コード1になります。
比較JSONではBatchと合計だけが変わります。解析時間と最大RSSは `metrics.json` に分けています。

直近の追加修正だけの影響は、修正前の#18（`9f689c8`）、#17取り込み直後（`420ae8e`）、修正後の
各版で上記の `phase6h` 側を新規出力先に2回ずつ実行し、同じ保存結果と比較します。
計測値以外の差分はありません。

## Phase 6iの再現手順

この節ではPhase 6iのマージ時点 `f844131f93b523afe20895b1a418882b98a62957` を使います。

[安全検査の分担](docs/architecture.md#javaファイル名と型宣言の安全検査) ·
[評価の分母](docs/evaluation.md#phase-6iの安全検査) · [差分と検証結果](docs/phase6i.md)

通常のテストは合成入力と保存済み結果を使います。型宣言が正しい対照を構文検査と模擬モデルの入力まで追い、
機密相当の名前、判定を保留する名前、リテラル、CI、保存物の改変を別に確認します。
実構文検査には[ローカルツールとChrome](#markdownと図の検査)が必要です。

```sh
export UV_OFFLINE=1
uv run pytest tests/test_java_safety.py tests/test_oss_pilot.py
uv run pytest
uv run ruff check .
uv run ruff format --check .
PROOFREADME_REAL_SYNTAX=1 uv run pytest tests/test_metamorphic.py \
  tests/test_fault_injection.py tests/test_maven_test_sources.py \
  tests/test_maven_production_sources.py tests/test_android_java_scope.py \
  tests/test_batch_methods.py tests/test_java_safety.py
```

[Phase 1](#新しいチェックアウトでの実行)から[3.5](#phase-35の再現手順)の繰り返し・再採点、
[4](#モデルを呼ばずに再生する)と[5c](#phase-5cの再現手順)の保存記録再生・再採点と記録の一致、
[5bの保存物](#phase-5bの自動検証)、[5dの公開判定](#phase-5dの公開判定)、
[5eの名前解決](#phase-5eのspring-batchの名前解決)、[6bの変異検出](#phase-6bのミューテーションテスト)
も確認します。6bでは `sensitive_output` の変異箇所を検証器の新しい検査呼び出しに合わせました。
検査を外す変異の意味と期待結果は同じです。

### 固定アーカイブでの比較

[Phase 6dの取得手順](#phase-6dの先行評価)で使う `$work/archives` に照合済みの5件を用意します。
次のコマンドはローカルだけで動きます。比較元のツールは同じコミットのパッケージ・固定条件と組み合わせます。
対象OSSは一時ディレクトリ内のデータとして読み、対象のコード・フック・ビルドを実行しません。

```sh
base=72d940ca06bf69d78803dc2c7857181edbe54819
out=$(mktemp -d "$work/phase6i.XXXXXXXX")
mkdir -p "$out/base/reports"
git archive "$base" proofreadme tools fixtures/oss | tar -x -C "$out/base"
ln -s "$PWD/reports/tools" "$out/base/reports/tools"
for version in phase6h phase6i
do
  code="$PWD"
  if test "$version" = phase6h
  then
    code="$out/base"
  fi
  for run in first repeat
  do
    PYTHONPATH="$code" uv run python -P -m tools.oss_pilot \
      --archives "$work/archives" --output-dir "$out/$version-$run" || \
      test "$?" = 1
  done
  diff -r -x metrics.json "$out/$version-first" "$out/$version-repeat"
  diff -r -x metrics.json "docs/experiments/$version" "$out/$version-first"
done
diff -r -x metrics.json -x comparison.json -x json "$out/phase6h-first" "$out/phase6i-first"
diff -u "$out/phase6h-first/json/README.md" "$out/phase6i-first/json/README.md"
```

両版とも評価の終了コードは1です。各回 `unscored` が0件であることと、変更後は全件の
`verification.issues` が `extraction_gap` のみであることを確認します。
最後の差分だけが終了コード1となり、主要機能の第5項が変わります。
図の検査が失敗した場合は、Chromeを起動できる環境で同じ検査を繰り返してください。

変更前にどの種類のJava名が目録から外れたかは、同じシェルで次のように確認できます。
Phase 6iの[独立した照合器](tools/oss_reference.py)だけを現行版から読みます。
各分類の `indexed` は変更前が0件、変更後はすべて `matched` と一致します。

```sh
mkdir "$out/legacy"
git archive "$base" proofreadme | tar -x -C "$out/legacy"
for code in "$out/legacy:$PWD" "$PWD"
do
  PYTHONPATH="$code" uv run python -P - "$work/archives" <<'PYTHON'
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from proofreadme.analysis import analyze
from tools.oss_reference import Reference
from tools.oss_sources import PINS, checked, unpack

for key, pin in PINS.items():
    with TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        unpack(checked(Path(sys.argv[1]), key), pin.prefix, root)
        store = analyze(root, key)
        counts = Reference(root).java_name_signals({s.file for s in store.files})
        print(key, counts, sum(i.reason == "unsafe_name" for i in store.unresolved))
PYTHON
done
```

## Phase 6jの再現手順

[取得と解析の境界](docs/architecture.md#外部親pomの解決) ·
[根拠の記録](docs/evidence-store.md#外部親pomの出典) ·
[判定と比較](docs/phase6j.md)

### 合成テストと回帰

通常のテストは合成入力と保存結果だけで動きます。外部親のある場合だけ新しい項目を保存するため、
Pydanticの `exclude_if` を使います。依存の下限を2.12に合わせ、ロック済みの版を維持しました。
[開発環境](#新しいチェックアウトでの実行)と[構文検査ツール](#markdownと図の検査)の準備後に実行します。

```sh
export UV_OFFLINE=1
uv sync --locked
uv run pytest tests/test_parent_poms.py tests/test_external_parents.py \
  tests/test_parent_cli.py tests/test_phase6j.py tests/test_helidon_parents.py \
  tests/test_maven_inheritance.py tests/test_feature_experiment.py \
  tests/test_release_build.py
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run python -m compileall -q proofreadme tools tests
PROOFREADME_REAL_SYNTAX=1 uv run pytest tests/test_metamorphic.py \
  tests/test_fault_injection.py tests/test_maven_test_sources.py \
  tests/test_maven_production_sources.py tests/test_android_java_scope.py \
  tests/test_batch_methods.py tests/test_java_safety.py \
  tests/test_parent_cli.py tests/test_external_parents.py tests/test_maven_inheritance.py
reports/tools/node_modules/.bin/markdownlint-cli2 README.md development.md \
  docs/architecture.md docs/evidence-store.md docs/evaluation.md \
  docs/verification.md docs/phase6j.md 'docs/experiments/phase6j/*/README.md'
```

既存の[Phase 1](#新しいチェックアウトでの実行)〜[3.5](#phase-35の再現手順)の繰り返し、
再採点、固定基準と図の検査、[4](#モデルを呼ばずに再生する)・[5c](#phase-5cの再現手順)の
保存記録の再生、[5b](#phase-5bの自動検証)の保存物再検証、[5d](#phase-5dの公開判定)の判定、
[6b](#phase-6bのミューテーションテスト)の変異も同じ手順で比較します。モデルを起動する必要はありません。

### 取得処理とオフライン利用

[Phase 6dの手順](#phase-6dの先行評価)で用意した5件を `$work/archives` に置きます。
親POMの取得は次の1コマンドです。既存のキャッシュを使う場合は省略します。
`work` にはシンボリックリンクを含まない管理下のディレクトリを使います。

```sh
uv run --offline python -m tools.fetch_parents "$work/parents"
```

`--offline` が止めるのはuvの通信です。この取得ツールだけが
[固定表](proofreadme/parent_pins.json)の18件（Spring Boot 4件、Helidon 5件、関連 BOM とその親9件）をMaven Centralから取得します。
Phase 6の比較を再生する場合は、当時のSpring Boot 4件だけのキャッシュも使えます。
新規ディレクトリに `<SHA-256>.pom` として保存します。失敗時は取得先を使い回さず、
出典を確認してください。対象のPOMやキャッシュ内のメタデータを使って固定表を更新しません。
対象リポジトリ、外部POMの本文、キャッシュをGitに追加しません。

uvが配布物をハードリンクで導入した場合も、同梱の固定表は読み取れます。
利用者が渡す親POMのキャッシュは引き続き、複数のハードリンクを持つファイルを拒否します。
`uv run --offline pytest tests/test_parent_cli.py tests/test_parent_poms.py` で両方の条件を確認できます。

単独解析には `analyze --repo "$source" --parent-cache "$work/parents"` を使います。
ソースからの生成と再検証にも同じ `--parent-cache` を指定します。
公開候補の検証では [取得記録を指定する手順](#取得記録を指定して生成と検証を行う) に沿って、
外部親を含めた `snapshot` を記録し、`generate` と `verify-readme` に同じ `--context` を渡します。
書式指定、AI、再生の各プレビューでも `--parent-cache` は使えます。
キャッシュはソース、取得記録、テンプレート、再生用の監査、出力と分けます。
指定しなければローカルの親と BOM だけを使います。`generate --evidence` と `--parent-cache` は併用できません。
未取得や不一致は `unresolved_parent` として保留します。照合済みの親が後から変わると
[保存物の再検証](docs/verification.md#外部親pomの再検証)で停止します。

### Helidon MP 3.0.1の照合

[Maven Central](https://repo.maven.apache.org/maven2/io/helidon/applications/helidon-mp/3.0.1/)で
公開された5件のPOMを、子から近い順に示します。版はすべて `3.0.1` です。
groupIdは先頭の2件が `io.helidon.applications`、残りの3件が `io.helidon` です。
各行の親は次の行です。

| artifactId | 親への relativePath |
| --- | --- |
| `helidon-mp` | 省略 |
| `helidon-applications-project` | `../dependencies/pom.xml` |
| `helidon-dependencies` | `../bom/pom.xml` |
| `helidon-bom` | `../parent/pom.xml` |
| `helidon-parent` | 親なし |

取得処理を独立に確認するときは、上記のキャッシュを作成後、別の場所に同じ版を直接取得します。
次の例では全5件の生バイトのSHA-256を[固定表](proofreadme/parent_pins.json)と照合し、
それぞれのキャッシュと比較します。この照合でもMaven Centralに接続します。

```sh
(
  set -eu
  mkdir "$work/compare"
  base=https://repo.maven.apache.org/maven2/io/helidon
  for artifact in helidon-mp helidon-applications-project \
    helidon-dependencies helidon-bom helidon-parent
  do
    case "$artifact" in
      helidon-mp|helidon-applications-project) prefix=applications/ ;;
      *) prefix= ;;
    esac
    file="$work/compare/$artifact-3.0.1.pom"
    curl -q --fail --noproxy '*' --max-time 30 --max-filesize 2097152 \
      "$base/$prefix$artifact/3.0.1/$artifact-3.0.1.pom" -o "$file"
    sha=$(shasum -a 256 "$file" | cut -d ' ' -f 1)
    gav="io.helidon${prefix:+.applications}:$artifact:3.0.1"
    grep -F "$(printf '"%s": "%s"' "$gav" "$sha")" proofreadme/parent_pins.json
    cmp "$file" "$work/parents/$sha.pom"
  done
)
```

通常の解析、生成、検証では通信しません。子の `pom.xml` で `helidon-mp` を親に指定し、
`<relativePath/>` を置いた場合、`evidence.json` の `external_parents` の `chain` に
表の順で5件の座標、URL、SHA-256が残ります。外部親に書かれた相対パスはファイルとして開きません。
未解決の管理依存やBOMは別の診断として残り、公開判定の停止条件も変わりません。
[合成テスト](tests/test_helidon_parents.py)では実物のPOMを使わず、途中の欠落・改変や
宣言の取り違えで継承を保留し、古いスナップショットを拒否することを確かめます。

### 1件のフィードバックを確認する

`generate --feedback` はソース 1 件から診断を作成します。
実機で使うときは[Codex 用の検証プロンプト](docs/codex-feedback.md)を参照してください。
次の例は外部通信や実モデルを使いません。表示には `jq` を使います。

```sh
uv run --locked --offline pytest -q tests/test_feedback*.py
mkdir -p reports
work=$(mktemp -d "$PWD/reports/feedback.XXXXXXXX")
uv run --locked --offline proofreadme generate --no-ai --feedback \
  --repo fixtures/analysis/reactor/source \
  --context fixtures/verification/reactor.json \
  --output-dir "$work/bundle" > "$work/result.json"
report=$(jq -r .feedback "$work/result.json")
jq '{version, options, analysis, features, commands, ai}' "$report"
jq -e '.features.shown == 4 and .features.modules.shown == 3 and
  .commands.test.execution == "none" and .publication == "not_evaluated"' "$report"
```

`feedback` は生成物とは別の非公開一時ディレクトリの `feedback.json` を指します。
`--output-dir` の指定時も同様です。検証用ディレクトリにコピーすると
未許可ファイルとして拒否されます。通常の生成と同じく未解決があれば終了コードは 1 です。
生成できない場合の終了コードは 2 で、診断が得られないことがあります。
保存済みの証拠だけを使う `--evidence` は対象外です。

#### feedback-1 の読み方

- `version` と `policy` は CLI と選定規則の版です。`options` は指定の有無だけを示します。
- `analysis` は未解決、除外した入力、危険な名前、追加のバッチ解析を分けて集計します。
  `lifecycle_reasons` には、手順欄に理由が出ない場合も Maven の解析で判明した
  制約を記録します。`null` は未測定、`other` は分類外です。同じ入力が重複するため合算しません。
- `features` は検出した機能関連の事実を `detected`、候補にしなかった理由を
  `filtered`、候補数を `eligible`、選定数を `selected`、主要機能欄の掲載数を
  `shown` に記録します。`omissions` は候補のうち未掲載の理由別件数です。
  掲載上限は `feature_limit`、独自書式に載らない場合は `template` です。
  `modules` は該当モジュール数です。正解を用意するまで再現率と誤記件数は未評価です。
- `features.items` の `position` は選定順を 1 から示します。
  `ref` の `F3` は同じ生成の `evidence.json` の `facts[2]` を指します。
  番号は実行ごとの参照です。比較には手元で出典の一致を確認します。
- `architecture` は入口、直接呼び出し、値の受け渡しとモジュール間の出典
  `module_citations` を数えます。図の矢印 1 本に出典が複数ある場合があります。
- `commands` は手順の出典 `source`、対象モジュール数、手順欄の見送り理由と
  CI の確認結果 `execution` を分けます。手順数は欄ごとに数え、同じ実行が両欄に
  該当する場合もあります。`rendered` はその欄を出力したかを示します。
- `ai` は選定、説明、構成の各段階で呼び出し・採用・却下・固定版に戻った理由を示します。
  再生時の呼び出しは 0 回で、新しい採否は未評価です。
- `missing` は標準の検証に必要な出典がない欄です。例では POM から手順を表示しても、
  CI の裏付けがないためビルドとテストが残ります。`publication` は常に未評価です。

診断には名称、パス、プロファイル名、コマンド本文、モデルへの送信内容や応答原文を
保存しません。標準出力の JSON と README、証拠・監査記録は手元で扱ってください。

### v0.5.0 の回帰テスト

比較する各チェックアウトで次を実行します。生成先は版ごとに新しく作ります。
`evaluate-generation` はその版の選定、`evaluate-benchmark` は旧規則の固定比較です。

```sh
uv sync --locked
export UV_OFFLINE=1 UV_PYTHON_DOWNLOADS=never
mkdir -p reports
out=$(mktemp -d "$PWD/reports/coverage.XXXXXXXX")
uv run proofreadme --version
for dataset in fixtures fixtures/benchmark; do
  name=${dataset##*/}
  uv run proofreadme evaluate-generation --dataset "$dataset" \
    --samples-dir "$out/$name" --output "$out/$name.json"
  uv run proofreadme evaluate-generation --dataset "$dataset" \
    --from-dir "$out/$name" --output "$out/$name-repeat.json"
  cmp "$out/$name.json" "$out/$name-repeat.json"
done
```

| 合成入力 | v0.4.6 の必須機能 | v0.5.0 の必須機能 |
| --- | ---: | ---: |
| 標準 5 件 | 9/10 | 9/10 |
| 追加の API | 2/5 | 5/5 |
| 追加のバッチ | 3/5 | 5/5 |
| 追加のライブラリ | 2/5 | 5/5 |
| 追加の複合構成 | 3/5 | 5/5 |
| テスト用宣言だけの例 | 0/0 | 0/0 |

手書き正解の合計は 19/30 から 29/30、候補のあるモジュールは延べ 14/15 から 15/15 です。
バッチでは先頭の Job が主要機能から外れてもバッジの根拠に残るため、重複を除いた掲載事実は
5 件から 6 件になります。複合構成の `mixed` は CSV 出力が引き続き解析漏れです。
10 件は選定規則の開発に使った合成入力で、実プロジェクト全体の推定値には使えません。

次の検査は v0.5.0 のチェックアウトで実行します。
500 件の合成テストは構文検査を模擬し、異なるスナップショット、改変、生成失敗、
不正な行と正解のない行を混ぜ、入力順を反転しても同じ集計になることを確認します。
AI は合成応答を使います。最後のコマンドには[構文検査環境](#markdownと図の検査)が必要です。

```sh
uv run pytest -q tests/test_representative_features.py \
  tests/test_benchmark_data.py \
  tests/test_description_sources.py tests/test_publication_diagnostics.py
PROOFREADME_REAL_SYNTAX=1 uv run pytest -q tests/test_java_semantics.py \
  tests/test_line_warnings.py tests/test_export_scope.py
```

### v0.4.6 の回帰テスト

```sh
uv run --locked --offline pytest -q \
  tests/test_export_scope.py tests/test_boolean_roles.py \
  tests/test_local_examples.py tests/test_name_diagnostics.py
PROOFREADME_REAL_SYNTAX=1 uv run --locked --offline pytest -q \
  tests/test_export_scope.py tests/test_line_warnings.py
```

2 番目のコマンドでは[構文検査ツール](#markdownと図の検査)を使います。実モデルや対象の実行は不要です。
合成 reactor の CI 記録と同じ `api` モジュールに、空の `main` から呼ばれない出力処理と、
真偽値を返す `isInputFile` を別々に追加します。正しい説明なら `COMPLETE`、
旧版の誤った文に差し替えれば `claim_mismatch` で `REJECT` になることを検査します。
公開メソッドの正しい取得・設定の説明と、入口から直接呼ぶ補助メソッドの出典も確認します。

Maven では `local` に依存の版だけを設定した例と外部の同名ライブラリを比較します。
入力名のテストでは、空白を詰めて検出したマーカーを 1 件だけ集計し、
元の名前や本文を保存せず、対象外にできる CSV の範囲も変わらないことを確認します。

### Java の主要機能と Maven の実行例を検証する

```sh
uv run --locked --offline pytest -q tests/test_java_reader.py tests/test_file_calls.py tests/test_draft.py tests/test_maven_fallback.py
```

合成プロジェクトで取得したリストと拡張 for 文の対応、分割数、出典の改変、テストのスキップ、
複数の既定プロファイル、Ollama の応答の照合を検証します。
ループ変数を二重に更新する例では分割数を省き、取得したリストや書き込み引数を
変更する例では取得から出力までの説明を省きます。呼び出し自体の記録は残します。
また、`local` で別モジュールに依存する例と、同名の外部ライブラリに依存する例を比較し、
後者にだけ実行例が載ることを確かめます。
標準の `generate` と `generate --ai` は同じ静的な根拠を使います。
実モデルを使用する場合は出力先を分け、主要機能と `evidence.json` の `io_calls` を比較してください。

### Helidon が取り込む BOM と親の照合

Helidon 3.0.1 の依存管理をたどるには、上記5件に加えて Oracle JDBC、Jersey、Jackson、
OpenTelemetry、OCI Java SDK の BOM 5件とその親4件を使います。
[固定表](proofreadme/parent_pins.json)には Maven Central の原本の SHA-256 を記録します。
改行やリポジトリ設定が変わったミラーのコピーは照合に失敗します。

固定表を更新したら新しいディレクトリにキャッシュを作成します。
同じ対象でも外部 POM の追加でスナップショットが変わるため、解析結果とコンテキストを更新し、
生成と検証には同じ `--parent-cache` を指定してください。

次のテストは合成データで版の解決、管理表の取り込み、Java の呼び出し行の検証を確認します。
ルートと子モジュールに同名クラスがある例では、子の呼び出し名とリンクをルートのものに
差し替えた場合だけ、主要機能の照合に失敗することを確認します。

```sh
uv run --offline pytest tests/test_maven_inheritance.py tests/test_maven_resolution.py tests/test_file_calls.py
```

### 同じ5件の変更前後を比較する

次の操作はオフラインです。対象のビルドやフックを起動しません。
比較元のPythonパッケージと評価ツールは同じコミットから取り出します。

```sh
export UV_OFFLINE=1
base=f844131f93b523afe20895b1a418882b98a62957
out=$(mktemp -d "$work/phase6j.XXXXXXXX")
mkdir -p "$out/base/reports"
git archive "$base" proofreadme tools fixtures/oss | tar -x -C "$out/base"
ln -s "$PWD/reports/tools" "$out/base/reports/tools"
for run in first repeat
do
  PYTHONPATH="$out/base" uv run python -P -m tools.oss_pilot \
    --archives "$work/archives" --output-dir "$out/phase6i-$run" || test "$?" = 1
  uv run python -m tools.oss_pilot --archives "$work/archives" \
    --parent-cache "$work/parents" --output-dir "$out/phase6j-$run" || \
    test "$?" = 1
done
for version in phase6i phase6j
do
  diff -r -x metrics.json "$out/$version-first" "$out/$version-repeat"
  diff -r -x metrics.json "docs/experiments/$version" "$out/$version-first"
done
for key in rest batch
do
  diff -u "$out/phase6i-first/$key/README.md" \
    "$out/phase6j-first/$key/README.md" || test "$?" = 1
done
```

評価は5件ともREJECTで終了コード1です。各版の2回と保存物の差分は計測値を除き空になります。
最後の比較は両ケースでMavenバッジと `pom.xml` の2行が増えます。
`comparison.json` の `unscored` が0件、`analysis.external_parents` がREST・Batchで各2段、
`unresolved_parent` がGuavaの3件だけであることも確認します。
[固定結果テスト](tests/test_phase6j.py)は保存した版の事実・出典と判断理由を検査します。

### Phase 6jの追加レビューを再現する

[合成テスト](tests/test_maven_inheritance.py)は同じ宣言をローカル親と固定した合成外部親の両方で試します。
版だけを指定する場所を管理宣言と直接依存で切り替え、用途、依存図、Kafkaバッジ、
保存した監査記録の再検証を確認します。外部の取得やMavenの起動は不要です。

固定OSSの比較元は追加修正前の `86a578e` です。前節の `out` と同じ入力を使い、
両版で同じ親キャッシュを指定します。計測値を除き差分はありません。

```sh
uv run --offline pytest -q tests/test_maven_inheritance.py
mkdir -p "$out/review-base/reports"
review=86a578e9699f22d2cd79d85381404fc33edd8f1a
git archive "$review" proofreadme tools fixtures/oss | \
  tar -x -C "$out/review-base"
ln -s "$PWD/reports/tools" "$out/review-base/reports/tools"
PYTHONPATH="$out/review-base" uv run --offline python -P -m tools.oss_pilot \
  --archives "$work/archives" --parent-cache "$work/parents" \
  --output-dir "$out/review-before" || test "$?" = 1
diff -r -x metrics.json "$out/review-before" "$out/phase6j-first"
```

## Phase 6kの再現手順

[方式の違い](docs/generation.md#phase-6kの主要機能選定) ·
[段階別の採点](docs/evaluation.md#phase-6kの段階別採点) · [比較結果](docs/phase6k.md)

### 回帰テストと保存結果の再生

Python 3.13、ロック済みの開発環境で実行します。通常テストと合成の再生にはモデルやネットワーク、
OSSのアーカイブは不要です。以下のコマンドは新規の作業先を用います。

```sh
export UV_OFFLINE=1 UV_PYTHON_DOWNLOADS=never
export UV_CACHE_DIR="$PWD/.uv-cache"
mkdir -p reports
out=$(mktemp -d "$PWD/reports/phase6k.XXXXXXXX")
saved=docs/experiments/phase6k
uv run pytest tests/test_staged.py tests/test_ollama.py \
  tests/test_feature_experiment.py tests/test_phase6k.py
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run python -m compileall -q proofreadme tools tests
uv run python -m tools.feature_experiment \
  --recording "$saved/synthetic/recording.json" \
  --output-dir "$out/synthetic"
diff -r "$saved/synthetic" "$out/synthetic"
```

固定OSSの再生には[構文検査ツール](#markdownと図の検査)とPhase 6jで照合した5アーカイブ・親POM4件が必要です。
`work` は手元の `archives/` と `parents/` があるディレクトリです。入力、出力ともリンクを介さないパスを使います。
アーカイブとPOMは既存の固定SHAで検査します。これらのコマンドは不足ファイルを取得しません。

```sh
uv run python -m tools.feature_experiment \
  --recording "$saved/oss/recording.json" \
  --archives "$work/archives" --parent-cache "$work/parents" \
  --output-dir "$out/oss"
diff -r "$saved/oss" "$out/oss"
for name in rest batch json jsoup guava
do
  diff -r "docs/experiments/phase6j/$name" "$out/oss/rules/$name"
done
reports/tools/node_modules/.bin/markdownlint-cli2 README.md development.md \
  docs/generation.md docs/benchmark.md docs/evaluation.md docs/phase6k.md \
  'docs/experiments/phase6k/**/README.md'
```

`diff` はいずれも差分なしを期待します。固定OSSの再生は保存時と同じ構文検査の成功も必要です。
[Phase 6jの回帰手順](#合成テストと回帰)にある実構文検査、Phase 1〜3.5の2回比較、
Phase 4・5cの保存物再生、5b・5dの検証、6bの変異も確認してください。

### 導入済みのOllamaで測定する

この2コマンドだけが `127.0.0.1:11434` の起動済みローカルOllamaを使います。
測定前後と各要求前にモデルを照合します。固定OSSの測定では候補の宣言情報だけを送り、
対象コード、ビルド、フックを実行しません。外部API、モデルや対象の自動取得は使いません。

```sh
model=qwen4:35b-a3b-nvfp4
uv run python -m tools.feature_experiment --model "$model" --output-dir "$out/live-synthetic"
uv run python -m tools.feature_experiment --model "$model" \
  --archives "$work/archives" --parent-cache "$work/parents" --output-dir "$out/live-oss"
```

各集合でA・B・Cを共通の3シードで測り、保存した記録からモデルなしで再生します。
`recording.json` の `catalog` は候補番号順の事実・出典ID、`trials` はケースごとの時刻、時間、
選定、要求ごとの提示列・成功時の応答列・失敗コード・トークン数を含みます。
`comparison.json` の `trials[].results` で段階ごとの残存、見本への相対パス、Aとの本文差分を確認できます。
同じ方式・ケースの本文が初回と同じときは見本を共有し、異なる試行はケース名にシードを付けます。
測定ごとに新しい出力先を選び、過去の正解、基準、測定記録を上書きしません。

終了コード0は測定・再生の成功です。評価不能、選定の最終失敗、比較や内部再生の不一致では
結果を残して1を返します。記録の不正や外部記録の再生不一致、保存先の競合等では2を返します。
採用条件の未達や診断用見本のREJECTだけでは失敗にしません。

## Phase 6lの再現手順

[結果と判断](docs/phase6l.md) · [保護規則](docs/generation.md#phase-6lの保護規則) ·
[比較条件](docs/benchmark.md#phase-6lの比較範囲) · [差分と有効性](docs/evaluation.md#phase-6lの保護と増減の採点)

### 保護と記録の回帰テスト

Python 3.13、uv、既存のロックファイルを使います。合成の再生と通常テストは導入後オフラインです。
選定器の境界、送信前の根拠照合、再試行と復帰、保護や残存IDを改変した記録、
同じシードのA・Cとの増減と評価不能を確認します。

```sh
export UV_OFFLINE=1 UV_PYTHON_DOWNLOADS=never UV_CACHE_DIR="$PWD/.uv-cache"
uv sync --locked
mkdir -p reports
out=$(mktemp -d "$PWD/reports/phase6l.XXXXXXXX")
uv run pytest tests/test_staged.py tests/test_protected.py tests/test_ollama.py \
  tests/test_feature_experiment.py tests/test_hybrid_experiment.py \
  tests/test_protection_scores.py tests/test_phase6k.py tests/test_phase6l.py
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run python -m compileall -q proofreadme tools tests
for phase in phase6k phase6l
do
  saved="docs/experiments/$phase/synthetic"
  uv run python -m tools.feature_experiment --recording "$saved/recording.json" \
    --output-dir "$out/$phase/synthetic"
  diff -r "$saved" "$out/$phase/synthetic"
done
```

### 固定OSSを含む再生

[構文検査ツール](#markdownと図の検査)と[同じアーカイブと親POM](#取得処理とオフライン利用)を用意します。
`work` 以下の各ディレクトリはリンクを介さない実体のパスです。再生時はモデルを使いません。
両版とも比較JSON、記録、全見本の差分が空になることを確認します。

```sh
archives="$work/archives"
parents="$work/parents"
for phase in phase6k phase6l
do
  saved="docs/experiments/$phase/oss"
  uv run python -m tools.feature_experiment --recording "$saved/recording.json" \
    --archives "$archives" --parent-cache "$parents" --output-dir "$out/$phase/oss"
  diff -r "$saved" "$out/$phase/oss"
  diff -r docs/experiments/phase6k/oss/rules "$out/$phase/oss/rules"
done
reports/tools/node_modules/.bin/markdownlint-cli2 README.md development.md \
  docs/generation.md docs/benchmark.md docs/evaluation.md \
  docs/phase6k.md docs/phase6l.md \
  'docs/experiments/phase6l/**/README.md'
```

[既存回帰](#合成テストと回帰)の実構文検査、Phase 1〜3.5の反復と再採点・固定基準・図、
Phase 4・5cの再生、5b・5dの検証と判定、6bの変異検出も同じ手順で確認します。

### 5方式の新規測定

`--hybrid` を付けた測定は `features-2` の5方式、方式指定なしの測定はPhase 6kの
`features-1` の3方式です。再生は版を自動判別します。導入済みのローカルモデルだけを使います。
同じシードで同じ要求になっても、試行間・方式間の選定の使い回しは行いません。

```sh
model=qwen4:35b-a3b-nvfp4
uv run python -m tools.feature_experiment --hybrid --model "$model" \
  --output-dir "$out/live/synthetic"
uv run python -m tools.feature_experiment --hybrid --model "$model" \
  --archives "$archives" --parent-cache "$parents" --output-dir "$out/live/oss"
```

出力と終了コードは[Phase 6k](#導入済みのollamaで測定する)と共通です。
`recording.json` の `trials.<方式>[回].cases.<ケース>.plan.protected` は保護がある場合だけ記録します。
`levels` は途中の保護を含む残存ID、`selected` は最終掲載IDです。
`comparison.json` の `trials[].results` で保護理由と独立照合の結果、段階ごとの残存、
見本とAからの本文差分をたどれます。追加目標を達成しても通常生成や公開判定に反映しません。

[READMEに戻る](README.md)

## Phase 6mの再現手順

[比較結果](docs/phase6m.md) · [補完の順序](docs/generation.md#phase-6mの選定後の補完) ·
[採点と見送り](docs/evaluation.md#phase-6mの補完と最重要機能の採点) ·
[別集計の合成4件](docs/phase6m-controls.md)

### モデルなしで6方式を再生する

Python 3.13とロック済みの依存を使います。通常テストは実モデル、OSSのアーカイブとも不要です。
合成では比較・生成物を再計算し、追加4件では選定・採点と生成物のハッシュを照合します。

```sh
export UV_OFFLINE=1 UV_PYTHON_DOWNLOADS=never UV_CACHE_DIR="$PWD/.uv-cache"
uv sync --locked
mkdir -p reports
out=$(mktemp -d "$PWD/reports/phase6m.XXXXXXXX")
uv run pytest tests/test_supplement*.py tests/test_phase6m.py
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run python -m compileall -q proofreadme tools tests
for phase in phase6k phase6l phase6m
do
  saved="docs/experiments/$phase/synthetic"
  uv run python -m tools.feature_experiment --recording "$saved/recording.json" \
    --output-dir "$out/$phase/synthetic"
  diff -r "$saved" "$out/$phase/synthetic"
done
```

OSSでは[構文検査ツール](#markdownと図の検査)と[固定入力](#取得処理とオフライン利用)を用意します。
各版で全見本とJSONを照合し、さらにAをPhase 6kと突き合わせます。

```sh
archives="$work/archives"
parents="$work/parents"
for phase in phase6k phase6l phase6m
do
  saved="docs/experiments/$phase/oss"
  uv run python -m tools.feature_experiment --recording "$saved/recording.json" \
    --archives "$archives" --parent-cache "$parents" --output-dir "$out/$phase/oss"
  diff -r "$saved" "$out/$phase/oss"
  diff -r docs/experiments/phase6k/oss/rules "$out/$phase/oss/rules"
done
reports/tools/node_modules/.bin/markdownlint-cli2 README.md development.md \
  docs/generation.md docs/benchmark.md docs/evaluation.md \
  docs/phase6l.md docs/phase6m*.md 'docs/experiments/phase6m/**/README.md'
```

[合成テストと回帰](#合成テストと回帰)の実構文検査、Phase 1〜3.5の反復と再採点、固定基準、
図、Phase 4・5cの再生、5b・5dの検証と判定、6bの変異検出も引き続き確認します。

### 6方式を新規に測定する

`--post-select` で `features-3` を指定します。`--hybrid` と併用できません。
出力先は未作成のディレクトリです。各シードでA、C、D1、E1、E2、E3の順に測定します。
同じ要求が発生しても応答を再利用しません。終了コードは[従来どおり](#導入済みのollamaで測定する)です。

```sh
model=qwen4:35b-a3b-nvfp4
uv run python -m tools.feature_experiment --post-select --model "$model" \
  --output-dir "$out/live/synthetic"
uv run python -m tools.feature_experiment --post-select --model "$model" \
  --archives "$archives" --parent-cache "$parents" --output-dir "$out/live/oss"
```

合成180件と固定OSS90件の測定後、[追加4件の測定](docs/phase6m-controls.md#新規測定)を別途行います。
`recording.json` の `trials.<方式>[回].cases.<ケース>.plan` で補完前後のIDと理由を、
`comparison.json` の各ケースで採点後の増減とREADMEへのパスを確認できます。
同一方式内で同じ本文と図は同じ見本を参照します。

[READMEに戻る](README.md)

## Phase 6nの再現手順

[測定結果](docs/phase6n.md) · [事前の目標](docs/benchmark.md#phase-6nの比較範囲) ·
[交換規則](docs/generation.md#phase-6nの操作別の補完) ·
[評価と診断](docs/evaluation.md#phase-6nの独立試行とe3固定の比較)

### 合成と対照の再生

Python 3.13 と依存導入済みの uv を使用します。実モデル・外部接続・OSSの原本は不要です。
未使用16件の事前ハッシュは選定器を固定した `d251a96` のコミットメッセージに残しています。
[入力の固定と機会数のテスト](tests/test_balance_opportunities.py)が全ファイルを照合します。

```sh
export UV_OFFLINE=1 UV_PYTHON_DOWNLOADS=never UV_CACHE_DIR="$PWD/.uv-cache"
uv sync --locked
mkdir -p reports
out=$(mktemp -d "$PWD/reports/phase6n.XXXXXXXX")
uv run pytest tests/test_balance*.py tests/test_phase6n.py
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run python -m compileall -q proofreadme tools tests
for phase in phase6k phase6l phase6m phase6n
do
  saved="docs/experiments/$phase/synthetic"
  uv run python -m tools.feature_experiment --recording "$saved/recording.json" \
    --output-dir "$out/$phase/synthetic"
  diff -r "$saved" "$out/$phase/synthetic"
done
for suite in known holdout
do
  saved="docs/experiments/phase6n/$suite"
  uv run python -m tools.feature_experiment --controls "$suite" \
    --recording "$saved/recording.json" --output-dir "$out/phase6n/$suite"
  diff -r "$saved" "$out/phase6n/$suite"
done
```

既知4件はPhase 6mと同じ宣言を採点します。[旧形式の72件](docs/phase6m-controls.md#保存記録の再生)も
通常のテストで照合します。未使用16件は開封済みのため、今後の規則の調整に使った後は、
汎用性を測るために別の未使用例が必要になります。

### 固定OSSと回帰

[構文検査ツール](#markdownと図の検査)と[固定したアーカイブ・親POM](#取得処理とオフライン利用)を用意します。
Aの見本と旧版の全出力をそれぞれ比較します。対象リポジトリのコードやビルドは実行しません。

```sh
archives="$work/archives"
parents="$work/parents"
for phase in phase6k phase6l phase6m phase6n
do
  saved="docs/experiments/$phase/oss"
  uv run python -m tools.feature_experiment --recording "$saved/recording.json" \
    --archives "$archives" --parent-cache "$parents" --output-dir "$out/$phase/oss"
  diff -r "$saved" "$out/$phase/oss"
  diff -r docs/experiments/phase6k/oss/rules "$out/$phase/oss/rules"
done
reports/tools/node_modules/.bin/markdownlint-cli2 README.md development.md \
  docs/generation.md docs/evaluation.md docs/benchmark.md docs/phase6m.md \
  docs/phase6n.md fixtures/phase6n/README.md 'docs/experiments/phase6n/**/README.md'
```

[合成テストと回帰](#合成テストと回帰)の実構文検査、Phase 1〜3.5の反復・再採点と図、
Phase 4・5cの保存記録、5b・5dの検証と判定、6bの変異検出も確認します。

### 7方式を新規に測定する

導入済みのローカルOllamaを使います。`--balanced` が7方式の `features-4` です。
4集合は下記の順で実行し、シード11、23、47ごとにA、C、D1、E3、F1、F2、F3を測定します。
E3の固定応答からの増減は同じコマンド内で別集計します。出力先は新規のディレクトリにします。

```sh
model=qwen4:35b-a3b-nvfp4
uv run python -m tools.feature_experiment --balanced --model "$model" \
  --output-dir "$out/live/synthetic"
uv run python -m tools.feature_experiment --balanced --model "$model" \
  --archives "$archives" --parent-cache "$parents" --output-dir "$out/live/oss"
for suite in known holdout
do
  uv run python -m tools.feature_experiment --balanced --model "$model" \
    --controls "$suite" --output-dir "$out/live/$suite"
done
```

終了コードは[従来どおり](#導入済みのollamaで測定する)です。採用条件と追加目標の達否は
`comparison.json` の `checks`、`eligible`、`goals` で確認します。

## CLIの配布と更新

[利用者向けの導入手順](README.md#インストール)では、[gh release download](https://cli.github.com/manual/gh_release_download)
で最新の安定版から `install.sh` を取得し、シェルで実行します。開発用のチェックアウトからは `uv tool install .` でも導入できます。

[ビルド処理](tools/release_build.py)は[スクリプトのひな形](tools/install.sh.in)に版番号と2ファイルのSHA-256を埋め込みます。
`install.sh` は同じタグからwheelと `constraints.txt` を一時ディレクトリに取得し、
両方のSHA-256を照合してから `uv tool install` を実行します。導入後にCLIの版を確認します。
この照合は最初に取得するスクリプト自体には適用されません。実行前に読みたい場合は
`gh release download -R github.com/kouboyz/proofreadme -p install.sh` で保存し、
内容を確認して `sh install.sh` を実行します。
自動化する場合はBashやZshで `set -o pipefail` を有効にし、最初の `gh` の失敗も終了コードに反映させます。

`constraints.txt` は `uv.lock` で固定した実行時の依存バージョンを指定します。
Python 3.13と依存パッケージの取得先にアクセスできる環境を想定しています。
ビルドが必要な依存パッケージしかない環境では `--no-build` により導入を中止します。

### ローカルで配布物を検証する

リポジトリのルートで実行します。タグは `pyproject.toml` の版に合わせます。
GitHubからの取得だけを模擬し、ソースツリーの外から実際の `uv` とCLIを呼び出します。

```sh
uv sync --locked
uv run --locked --offline pytest -q tests/test_updates.py tests/test_release_build.py
(
  set -eu
  root=$PWD
  work=$(mktemp -d)
  export UV_TOOL_DIR="$work/tools" UV_TOOL_BIN_DIR="$work/bin"
  MOCK_TAG="v$(uv version --short)"
  export MOCK_DIST="$work/dist" MOCK_TAG
  uv run --locked python -m tools.release_build "$MOCK_TAG" "$MOCK_DIST"
  mkdir "$work/mock"
  install -m 700 tests/gh-release-stub.sh "$work/mock/gh"
  cd "$work"
  export PATH="$work/mock:$PATH"
  gh release download -R github.com/kouboyz/proofreadme -p install.sh -O - | sh
  "$work/bin/proofreadme" --version
  "$work/bin/proofreadme" generate --no-ai \
    --repo "$root/fixtures/analysis/reactor/source" --output-dir preview
  grep -Fq 'reconcileAccounts' preview/README.md
)
```

### 安定版を公開する

1. `pyproject.toml` の版と `uv.lock` を一致させ、通常のレビューと保護ルールを経て変更を `main` に取り込みます。
2. 公開権限を持つ担当者が、そのコミットに対応する新規タグ（`vX.Y.Z`）を作成してpushします。
   `v*` タグの作成・変更・削除はリポジトリのルールで公開担当者に制限することを推奨します。
3. [配布ワークフロー](.github/workflows/release.yml)が `main` に含まれるコミットかを確認し、
   Ruff、pytest、ビルド、CLIの導入と合成プロジェクトでの生成を検証します。
   公開ジョブだけに書き込み権限を与え、タグの参照先と既存のリリースを再確認して
   `install.sh`、wheel、`constraints.txt` の3ファイルを公開します。

### 更新時の検査

`proofreadme update --check` は `gh` で[最新の安定版](https://docs.github.com/en/rest/releases/releases#get-the-latest-release)
を調べるだけです。`proofreadme update` は、より新しい `vX.Y.Z` がある場合だけ
`uv tool` の導入先を確認し、そのタグから2ファイルを一時ディレクトリに取得します。
wheelと `constraints.txt` の名前、サイズ、SHA-256を[GitHubの配布情報](https://docs.github.com/en/rest/releases/assets)
と照合し、両方が一致した場合に `uv tool install` を実行します。更新時に `install.sh` の取得や実行は行いません。
同じ版と旧版は何も変更せず終了します。正常終了は0、認証・取得・検証・導入の失敗は1です。
更新には `proofreadme update` を使ってください。配布時のローカルwheelは一時ファイルです。

## Phase 7aの再現手順

POSIX環境で実行します。対象と出力の経路にリンクを含めず、実行中の差し替えを避けます。
指定した出力先は対象外の新規ディレクトリに限ります。省略すると `/tmp` の実体の下に
本人だけが読めるディレクトリを作成します。保存物は入力と同じ機密度で扱い、不要になったら削除します。

```sh
uv sync --locked
uv run --offline pytest tests/test_single.py tests/test_generation.py
work=$(mktemp -d)
uv build --wheel --out-dir "$work"
uv venv --python 3.13 "$work/env"
uv pip install --python "$work/env/bin/python" "$work"/*.whl
cp -R fixtures/analysis/reactor/source "$work/sample"
(
  cd "$work/sample" || exit 1
  ../env/bin/proofreadme --help
  ../env/bin/proofreadme generate --output-dir ../out
)
```

取得記録を指定しない場合の論理名は `local` です。
従来の `analyze` と `generate --evidence … --output-dir …` でも
同じREADME、バッジ、監査を作れます。`--evidence` と `--repo` は排他です。
生成は未解決なしで終了コード0、未解決があっても保存できれば1、引数・入出力エラーで2です。
根拠不足で未確認の欄があっても0になることがあります。公開判定は別の検査です。

次のテストで公開用プラグインだけのプロファイルと、診断が必要な設定を区別します。
構成図の矢印が80文字を超える場合はモジュール名を別の行で宣言します。
別に宣言するとMermaidの上限（UTF-16で50,000単位）を超える場合は、矢印の行に名前を残します。
どちらも図と説明で依存の向きと種類を照合し、サイズ超過の警告を表示したSVGは検査で不合格にします。

```sh
uv run --offline pytest tests/test_maven_profiles.py \
  tests/test_long_relationships.py tests/test_syntax.py
```

### 入口・設定の出典と行長警告を再現する

次の合成例は外部の親 POM や実モデルを必要としません。
通常のテストでは構文検査ツールの結果を模擬します。最後のコマンドでは
[検査ツール](#markdownと図の検査)を使い、長いモジュール名と Java の完全修飾名を含む
標準版と取得記録付き AI 版を実際に検査します。対象の Maven や Java は実行しません。

```sh
uv run --locked --offline pytest -q tests/test_entry_signatures.py \
  tests/test_helidon_parents.py tests/test_maven_fallback.py \
  tests/test_local_declarations.py tests/test_syntax.py tests/test_line_warnings.py
PROOFREADME_REAL_SYNTAX=1 uv run --locked --offline pytest -q tests/test_line_warnings.py
```

[親あり・なしの4ケース](tests/test_helidon_parents.py)は、5 件の外部親を模した POM を使います。
`String[]` と `String...` のいずれでも、宣言を確認した `main` から定義行へ移動できます。
親のプロファイルを確定できない例では、パッケージ形式と Java のコンパイル対象、
テスト用ソースの配置に出典が付きます。個別のテスト宣言は監査記録で確認します。
長い名前の例では markdownlint-cli2 0.18.1 が 3 行を警告します。
ほかの条件を満たすとき、対応する CI 記録ありで `COMPLETE`、記録なしで `PARTIAL` です。

### 実行記録がないときの表示

[単一モジュールの合成例](fixtures/guidance/single/source)には、CI 記録もモジュール間の依存もありません。
[生成例](docs/examples/single/README.md)では `ImportMain.main` の定義行にリンクし、
`mvn package` と `mvn test` を表示します。リンク先は生成した README を対象ルートに置く場合の
相対パスです。文書内の見本だけは、リンク先を合成プロジェクトと共有のバッジに合わせています。

[構文検査ツール](#markdownと図の検査)の準備後、リポジトリのルートで実行します。
対象の Maven や Java は起動しません。

```sh
work=$(mktemp -d "$PWD/reports/guidance.XXXXXXXX")
repo=fixtures/guidance/single/source
context=fixtures/guidance/single/context.json
uv run --offline proofreadme generate --repo "$repo" --context "$context" \
  --output-dir "$work/single"
uv run --offline proofreadme verify-readme --repo "$repo" --context "$context" \
  --from-dir "$work/single" --node "$(node -p 'process.execPath')" \
  --tools-dir "$PWD/reports/tools/node_modules/.bin" --output "$work/result.json"
cat "$work/single/README.md"
uv run --offline python - "$work/single/audit.json" <<'PYTHON'
import json, sys
from pathlib import Path
guidance = json.loads(Path(sys.argv[1]).read_bytes())["guidance"]
for command in guidance["commands"]:
    print(command["origin"], command["cwd"], command["targets"], command["argv"])
assert not guidance["executions"]
PYTHON
uv run --offline pytest tests/test_maven_commands.py \
  tests/test_maven_launcher.py \
  tests/test_lifecycle.py tests/test_command_reader.py
uv run --offline pytest tests/test_guidance.py tests/test_static_settings.py \
  tests/test_static_entries.py tests/test_architecture_choice.py \
  tests/test_generation_context.py tests/test_publication.py
```

期待する判定は `PARTIAL` です。`publication.input.hasExecutedTests` は `false` で、
`architecture`・`build`・`test` は `MISSING` です。`main` からの呼び出しをたどれても、
モジュール間の関係図の検証には使いません。次の `reactor` 例では従来どおり図も検査します。

- [コマンドの選び方](docs/generation.md#maven-のコマンドを選ぶ)はビルドとテストで別々に判定します。
  `reactor` の場合、ビルドは `mvn package`、テストは `mvn -pl api -am test` です。
  `api` のテスト用 Java ソースが選定根拠です。テストの実行や成功を証明するものではありません。
- [合成テスト](tests/test_maven_commands.py)では実行権限のある Wrapper と `dev` の Failsafe 設定を
  追加し、`--maven-profile dev` の指定で `./mvnw -pl api -am -Pdev verify` が生成されることを確認します。
  コマンド自体は実行しません。実際のリポジトリで試す前に Wrapper とビルド定義を確認してください。
- `audit.json` の `guidance.settings` にコンパイル対象や JUnit Jupiter 宣言の出典を残します。
  `test_sources` には標準配置と Maven の登録先を記録します。
  `integration/src/test/java` のようなパスも登録したモジュールに属します。
  空ディレクトリやテスト依存だけからテスト手順は推定しません。
- `audit.json` の `guidance` で設定・定義と実績の出典を分けます。実行失敗は成功の根拠にできません。
  `tests_run` はスキップを除く実行数です。0 件だけでは理由は分からず、
  `tests_skipped` が正ならスキップ数も表示します。ファイルや宣言の数は使いません。
- 本番の公開クラスの `main` と、同じモジュールで一意に追える直接の静的呼び出しを扱います。
  同名候補や再代入などで値の行き先を確定できないときは、その関係を載せません。
  呼び出しが確認できなければ入口とソースへのリンクだけを示します。

標準書式の `--ai` では、入口があるときに構成説明の順序と文型を選ぶ要求を追加します。
この要求には関係の種類、ID、向きのある要素 ID 列、文型候補だけを渡します。
`ai.architecture` で結果を確認できます。候補外の関係、逆向き、重複、欠落などは固定版に戻し、
`proposal.architecture.fallback` に理由を保存します。
通常のプレビューは `generate --replay`、取得記録付きの提案は
[外部に保存した照合値を使う手順](#取得記録付き-ai-提案の再検証)で、モデルに接続せず確認できます。

### 取得記録を指定して生成と検証を行う

Proofreadme のルートで、[構文検査ツール](#markdownと図の検査)の準備後に実行します。
次は合成 `reactor` の[固定済みの取得記録](fixtures/verification/reactor.json)を使います。
論理名は `demo-reactor`、対象コミットは `0597041` です。対象のビルドは行いません。

```sh
export UV_OFFLINE=1
work=$(cd "$(mktemp -d)" && pwd -P)
repo=fixtures/analysis/reactor/source
uv run python - "$work" <<'PY'
import json
import sys
from pathlib import Path

out = Path(sys.argv[1])
ctx = json.loads(Path("fixtures/verification/reactor.json").read_bytes())
for key in ("target", "source"):
    ctx[key]["repository"] = "demo-reactor"
(out / "without.json").write_text(json.dumps(ctx))
ctx["execution"] = {
    "target": ctx["target"],
    "module": "api",
    "run_id": "web-verify-12",
    "ci_sha256": "280a2222c8ff69be6a408eff16966aae502683e91d6a837cf0b54dd8d64e4049",
}
(out / "with.json").write_text(json.dumps(ctx))
PY
for name in without with; do
  uv run python -m proofreadme generate --repo "$repo" \
    --context "$work/$name.json" --output-dir "$work/$name"
  uv run python -m proofreadme verify-readme --repo "$repo" \
    --context "$work/$name.json" --from-dir "$work/$name" \
    --output "$work/$name-report.json"
done
uv run python - "$work" <<'PY'
import json
import sys
from pathlib import Path

work = Path(sys.argv[1])
for name, expected in (("without", "PARTIAL"), ("with", "COMPLETE")):
    report = json.loads((work / f"{name}-report.json").read_bytes())
    decision = report["publication"]["decision"]
    print(name, decision, report["issues"])
    assert decision == expected
PY
uv run pytest tests/test_generation_context.py tests/test_single.py \
  tests/test_verification.py tests/test_publication_report.py tests/test_publication.py
```

`without` は実行証跡がなく、ビルドとテストを未確認にします。`with` が示すのは
`api` でテストを 3 件実行したことだけで、ほかのモジュールの実績は確認できません。
両方とも検証の終了コードは 0 です。`COMPLETE` でも反映前の追加確認が必要です。

この例の実行 ID と SHA-256 は合成データ専用です。実運用では取得側が対象と取得記録を照合し、
信頼する CI から実行証跡を受け取ります。対象内のファイルから実行証跡を自動作成しないでください。
旧版の保存物を再検証するときは、[取得記録の照合方法](docs/verification.md#取得記録と保存物の照合)
に従って新しいディレクトリに再生成してください。
Python の `run_verification` も既定で取得記録との照合を要求します。
上記の `tests/test_generation_context.py` では、取得記録内のコミットを一括で差し替えた場合と、
さらに監査の `context_digest` を削除した場合に、どちらも `REJECT` になることを確認します。

[READMEに戻る](README.md)

## Phase 7bの再現手順

```sh
uv run --offline pytest tests/test_templates.py tests/test_single.py
work=$(mktemp -d)
printf '# 取込バッチ\n\n## 概要\n\n## 連絡先\n\n運用チーム\n' > "$work/sample.md"
uv run --offline proofreadme generate --repo fixtures/analysis/reactor/source \
  --template "$work/sample.md" --output-dir "$work/out"
```

UTF-8の通常ファイル（256 KiB、見出し・変数等の合計256箇所まで）を使います。
行頭の `#` 〜 `######` と空白で始まる見出しから次の見出しまでを1欄とします。
最初の独自H1は表題です。空欄は標準の7見出しに完全一致した場合だけ補います。
変数は `{{ overview }}` のように単独行で指定します。対応名は `badges`、`overview`、
`features`、`tree`、`architecture`、`build`、`test` です。式や外部参照を評価しません。
CommonMarkのブロックを解析し、最上位の通常段落の変数とATX見出しだけを使います。
コードフェンス、字下げしたコード、箇条書き、引用、HTMLブロック内の変数は保持します。
Setext形式の見出しには対応しません。
原稿の既存リンクやHTMLは残るので、信頼できる書式を使ってください。

`audit.json` の `markdown-1` には原稿のSHA-256、固定選定、行範囲と対応先を記録します。
`slots` の `filled` は挿入、`handwritten` は既存本文や表題を保持した欄です。
未知、複数の項目を含む曖昧な名前、重複、根拠不足、未対応の式はそれぞれ
`unknown`、`ambiguous`、`duplicate`、`missing`、`invalid_variable` です。
標準出力の `missing` は要確認の行番号です。公開検証の `ja-2` としては受け付けません。

## Phase 7cの再現手順

`uv tool install .` に[Pydantic AIの互換API](https://pydantic.dev/docs/ai/models/compatible-apis/)と
[Anthropic接続](https://pydantic.dev/docs/ai/models/anthropic/)を含めます。
利用者が信頼するシェルで **1行ずつ必要な設定だけ** を有効にします。
モデル名は利用できるものに置き換えます。キーは秘密管理ツールから環境変数に渡してください。
リポジトリやテンプレート、`.env` に置かないでください。

- Ollama は `export PROOFREADME_MODEL=ollama:demo:7b`。キーは不要です。
  `PROOFREADME_OLLAMA_URL` の既定値は `http://127.0.0.1:11434/v1` です。
- Strata は `export PROOFREADME_MODEL=strata:demo`。接続先も指定します。
  例は `export PROOFREADME_STRATA_URL=http://127.0.0.1:8080/v1` です。
  必要に応じて `PROOFREADME_STRATA_API_KEY` を設定します。
- OpenAI は `export PROOFREADME_MODEL=openai:example`。
  `https://api.openai.com/v1` に `PROOFREADME_OPENAI_API_KEY` を使います。
- Anthropic は `export PROOFREADME_MODEL=anthropic:example`。
  `https://api.anthropic.com` に `PROOFREADME_ANTHROPIC_API_KEY` を使います。

Ollamaはループバックに限り、クラウドを示すモデル名を拒否します。
Strataのループバック以外のURLにはHTTPSが必要です。転送やプロキシ環境変数を使いません。
互換サーバー内部の転送やモデルの実体はCLIでは判定できません。送信先と管理者を確認してください。
`--ai` の設定が不完全なら送信前に終了コード2で停止します。
`generate --ai --template ~/Documents/batch.md` のように書式も併用できます。

生成時にAIを有効にするには `--ai` を省略せず指定します。
テンプレートに補完対象の主要機能欄がない場合は選定のための通信を省きます。
選定時は本番の掲載候補ID、宣言の種類、対象名、所属モジュールと必要な親Job名を送ります。
選定の応答はIDだけを使い、範囲外や重複などを最大2回再試行します。通信失敗は既定で再試行しません。

標準書式の説明を依頼するときは、指定した接続先に生成したドラフトの先頭 24 KiB までと
選択した出典を送ります。相対パス、メソッド名、コマンド、構成図が含まれることがあります。
Java の公開メンバー名、HTTP ハンドラー名、短い Javadoc 見出しと行番号も
[説明の根拠](docs/evidence-store.md#java-の公開メンバーと見出し)として送る場合があります。
Java のファイル出力を説明する場合、取得と書き込みのコメントから抽出した対象名
（例「商品情報」）もドラフトに含まれます。
手書き領域を保護する場合も、[照合済みのコマンド例](docs/generation.md#標準ドラフトとローカル推論)は
ドラフトに含まれます。これらの情報を送信できる接続先だけを指定してください。

`audit.json` の `ai` で接続種別・モデル・呼び出し回数・失敗理由と固定版への切り替え、
`plan` で各段階の候補と選択を確認できます。失敗してもプレビューのままです。
プロンプト全文、応答原文やキーは記録しません。

従来のOllama実験はネイティブAPIでモデルのダイジェスト、シード、温度0、文脈4096、
出力上限128を指定・確認します。CLIの互換APIでは同じ条件や再推論の一致は保証しません。
次のテストは4接続を模擬し、ネットワークや実モデルを必要としません。

```sh
uv sync --locked
UV_OFFLINE=1 uv run pytest tests/test_direct.py tests/test_connection.py tests/test_staged.py
```

### Ollama の再試行と説明文の再要求

`generate --ai` の診断は標準出力と `audit.json` の `ai` に残ります。
`selection` と `descriptions` がそれぞれの採否です。従来の `ai.calls`、`error`、
`fallback` は選定についてのみ報告します。たとえば選定後に説明文が時間切れになったときの
標準出力から、該当項目を抜粋すると次のようになります。

```json
{
  "generation": "generated",
  "unresolved": 0,
  "publication": "not_evaluated",
  "description_calls": 1,
  "ai": {
    "calls": 1,
    "error": null,
    "fallback": null,
    "selection": {
      "status": "accepted", "calls": 1, "accepted": 5,
      "reasons": [], "retryable": false
    },
    "descriptions": {
      "status": "timeout", "calls": 1, "accepted": 0,
      "reasons": ["timeout"], "retryable": true
    }
  }
}
```

`calls` は実際の推論要求数、`accepted` はその段階で採用した ID または説明の件数です。
`skipped` は要求不要または固定版への切り替えによる省略、`reused` は確定済み選択の再利用です。
`accepted`、`partial`、`rejected` は届いた提案の全件採用、一部採用、採用なしを示します。
`timeout`、`connection_error`、`budget_exhausted` は時間切れ、接続失敗、呼び出し枠不足です。
選定で固定版に戻ったときは `ai.fallback` に理由が入り、形式違反などの場合は状態も `fallback` です。
`retryable` は同じ要求の再試行が有用な一時障害かどうかです。残りの枠は示しません。

Ollama に限り次の環境変数を整数で指定できます。選定の全段階と説明文を合算します。

|設定|既定値|範囲と意味|
|---|---:|---|
|`PROOFREADME_OLLAMA_TIMEOUT`|60|要求ごとに 1〜600 秒|
|`PROOFREADME_OLLAMA_MAX_CALLS`|64|形式修正と再試行を含む 1〜128 回|
|`PROOFREADME_OLLAMA_RETRIES`|0|一時的な通信障害で追加できる 0〜5 回|

通信の再試行は同じ接続先で、時間切れ、ネットワークエラー、HTTP 408・429・502・503・504 に限ります。
認証エラー、転送、却下した文章では再送しません。終了コードは従来どおり、
生成済みで未解決なしが 0、未解決ありが 1、設定や入力の不備が 2 です。生成だけでは公開を判定しません。

```sh
# 初回に保存した監査ファイルを使い、選定を再検証して説明文だけを要求
proofreadme generate --ai --repo "$source" \
  --reuse-selection "$first/audit.json" --output-dir "$next"
uv run --offline pytest -q tests/test_inference_status.py \
  tests/test_connection.py tests/test_direct.py \
  tests/test_descriptions.py tests/test_single.py
```

同じ場所、同じ内容、同じ書式で実行します。対象外に保存した監査記録から候補集合、
選択順、説明用の要求 ID、採用済みの根拠を照合します。入力変更や選定失敗時には再利用できません。
`--replay` は通信せず保存済みの説明を含めて再描画します。

## Phase 7dの再現手順

```sh
uv run --offline pytest tests/test_batch_flow.py tests/test_templates.py
uv run --offline proofreadme generate --repo fixtures/phase7/batch/source \
  --template fixtures/phase7/batch/template.md
```

合成例では `importNames` の入力・変換・出力とチャンクサイズ3を確認できます。
空の「入力」「変換」「出力」のほか、単独行の `{{ input }}`、`{{ transform }}`、
`{{ output }}` に対応します。プレビューでは `batch_unresolved` を未解決件数に含めます。
[保存形式と物理位置の再検査](docs/evidence-store.md#phase-7dのbatch拡張)を参照してください。

### Java の main からファイル変換をたどる

次の合成例は Java も AI も実行しません。標準の「主要機能」と独自書式の4欄を比較します。

```sh
export UV_OFFLINE=1
uv run pytest tests/test_java_main_flow.py tests/test_batch_flow.py \
  tests/test_batch_methods.py tests/test_descriptions.py
work=$(mktemp -d)
example=fixtures/phase7/java-main
uv run proofreadme generate --repo "$example/source" --output-dir "$work/one"
uv run proofreadme generate --repo "$example/source" --output-dir "$work/two"
diff -r "$work/one" "$work/two"
uv run proofreadme generate --repo "$example/source" \
  --template "$example/template.md" --output-dir "$work/custom"
```

[Export.java](fixtures/phase7/java-main/source/src/main/java/demo/Export.java) の7行目が入口です。
8〜9行目で `data/names.txt` を読み、10行目で呼ぶ `normalize` が15行目で大文字に変換します。
11行目でその結果を `upper.txt` に書き込むコードを確認できます。
未使用の `unused` とテスト用の `Example` は説明に含めません。
標準の `audit.json` の `sections.features` で出典IDを探し、
`evidence.json` の [main_flow](docs/evidence-store.md#java-main-の出典) で各行を照合します。

独自書式では「入口」「入力」「変換」「出力」の空欄、または
`{{ entry }}`、`{{ input }}`、`{{ transform }}`、`{{ output }}` の単独行を使います。
複数のフローを区別できない欄は未確認です。パスだけが動的なら該当する欄だけを未確認にします。
解決できないパスの式や設定値は保存しません。標準の公開検証では未解決の診断が残ります。
テストでは Unicode エスケープや単独の CR でコメントが終わり再代入が隠れる例と、
識別子の比較で無視される文字を含む同名のフィールドや型を検査します。CRLF では行番号を確認します。
出力の付け替えや変換をしない同名メソッドのほか、模擬AIが追加した時刻と出典の取り違えも検査します。
却下した文の代わりに、`audit.json` の `rejected` に位置と理由を残します。
[解析範囲](docs/architecture.md#java-main-のファイル変換)を参照してください。

## Phase 7eの再現手順

```sh
UV_OFFLINE=1 uv run pytest tests/test_descriptions.py tests/test_direct.py
```

テストは[氏名の取り込み](fixtures/phase7/batch/source)で標準・独自書式を模擬します。
実際に承認済みのモデルへ接続する場合だけ、[7cの設定](#phase-7cの再現手順)後に次を実行します。

```sh
work=$(mktemp -d)
proofreadme generate --repo fixtures/phase7/batch/source --ai --output-dir "$work/first"
proofreadme generate --repo fixtures/phase7/batch/source \
  --replay "$work/first/audit.json" --output-dir "$work/again"
cmp "$work/first/README.md" "$work/again/README.md"
```

独自書式なら両方に同じ `--template` を付けます。再生時は接続設定不要です。
選定と説明は別工程です。候補が5件以下でも説明できる欄があれば1回問い合わせます。
選定が失敗したとき、欄がないとき、説明依頼が64 KiBを超えるときは説明の通信を省きます。
`ai.calls` は選定、`description_calls` は説明の呼び出し数です。

[共通形式](proofreadme/generation/descriptions.py)の `proposal-1` は対象の実体パスを含む
識別用ハッシュ、スナップショット、書式、候補、見出しと事実の対応を実行ごとに照合します。
実体パスそのものや手書き原稿の全文は送りません。依頼には掲載候補と使用できる文案、関係を含むID列、
応答には `request_id`、選定番号 `features` と欄別の `field`、`text`、`evidence` が入ります。
標準では主要技術・概要・主要機能を扱います。Ollama では候補番号から文案と出典を復元します。
書式指定時は明示変数、既知の空欄、対応する別名の順に扱います。
自由な日本語の意味を判定せず、機械的に照合できる文とその言い換えだけを採用します。
見出しの対応表を利用者に保存させたり、手書きの欄をAIに書き直させたりしません。

監査の `proposal` は採用した案、`rejected` は除外理由です。たとえば `wrong_evidence` は
出典の取り違え、`unsupported_text` は時刻の追加や操作の変更を含む不一致です。
拒否した文は保存せず、固定文または未確認に戻します。再描画は元のソースを再解析し、
選定履歴と承認済みの案を照合します。対象の移動や書式変更の後は新しく生成してください。
取得記録なしのプレビューは公開判定の対象外です。

### 取得記録付き AI 提案の再検証

標準書式で `generate --context ... --ai` を併用すると、
直接のプレビューとは別の監査形式 `verified-ai-2` を作れます。生成時の AI 設定と
送信先を事前に確認してください。生成しただけでは公開可否は未評価です。
次は管理側の取得記録を `$ctx`、読み取り専用のソースを `$source` とした例です。

```sh
work=$(mktemp -d)
set -- --context "$ctx" --repo "$source"
uv run --offline proofreadme generate "$@" --ai --output-dir "$work/proposal" \
  > "$work/generation.json"
digest=$(python3 -c 'import json,sys; print(json.load(sys.stdin)["ai_digest"])' \
  < "$work/generation.json")
uv run --offline proofreadme verify-readme "$@" --from-dir "$work/proposal" \
  --ai-digest "$digest" --output "$work/verified.json"
```

最初の `--offline` は uv の依存取得を抑止します。`generate --ai` 自体は指定したモデルに
接続します。検証ではモデルを呼ばず、検証機に推論用の認証情報も必要ありません。
`ai_digest` は生成時の監査 JSON の SHA-256 です。生成時に信頼できる場所へ別途保存し、
検証対象から取り直さないでください。レビュー文やレポートも検証ディレクトリの外に置きます。

1. 対象 SHA、取得元、CI、解析条件と候補集合を再照合し、保存した選択要求と応答 ID を再生します。
   種類別の件数、保護対象、モジュール掲載数が固定版の要件を満たさない選定は固定版に戻します。
2. 標準の主要技術・概要・主要機能について、出典と許可された文面を再構成します。
   裏付けられない文は生成時に除き、理由を生成結果の `rejected` に残します。
   保存物に紛れ込んだ文は再検証で拒否します。
3. 組み直した全文、図、画像、指定があれば手書き領域を再検証し、
   静的版と同じ公開条件を適用します。採点や保存済み判定は使いません。

公開メソッドの説明では、取得・設定・判定の各宣言行を示す候補も使えます。
Ollama の要約が許可された文面と合わない場合、`unsupported_text` に記録し固定文に戻します。
取得記録なしの標準 `generate --ai` は `ai-preview-2` で、公開判定の対象外です。
保存したモデル応答を使う際も、以前の版と出典や選定が一致しない場合は新しく生成します。
旧プレビューの `--replay` と `--reuse-selection` はこの形式に変換しません。
独自書式には対応しません。実モデルを使わない再現には次の検査を実行します。

```sh
uv run --offline pytest -q tests/test_verified_ai.py tests/test_verification.py \
  tests/test_fault_injection.py tests/test_publication.py \
  tests/test_publication_report.py tests/test_generation_context.py
```

## Phase 7fの再現手順

インストール直後から共通CLIを利用できます。任意の `agent install-skill` は
[同じSKILL.md](proofreadme/SKILL.md)を次の1箇所に新規登録します。既存の個人用ファイルは
上書きしません。登録後に新しい会話を開き、[明示して呼び出します](README.md#普段のエージェントに依頼する)。

- [Codex](https://developers.openai.com/codex/skills/) は `~/.agents/skills/proofreadme/SKILL.md`
- [Claude Code](https://code.claude.com/docs/en/skills) は `~/.claude/skills/proofreadme/SKILL.md`
- [Copilot CLI](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-command-reference#skill-locations)
  は `~/.copilot/skills/proofreadme/SKILL.md`。
  必要なら `/skills reload`、`/skills get proofreadme` で確認します。

登録なしの場合は、次のように同じ会話で指示できます。

> この1件で proofreadme agent prepare を実行してください。候補から limit 件を選び、
> fields の各欄には同じ候補の文案と根拠IDを使って proposal-1 の応答を作り、
> proofreadme agent render の標準入力に渡してください。両方に同じ --template を指定し、
> 手書き原稿に反映せず、プレビューと見送り理由を教えてください。

利用者は事前に自分の端末で次の2行目を実行し、会話へ渡す範囲を確認できます。

```sh
UV_OFFLINE=1 uv run pytest tests/test_agent.py
proofreadme agent prepare --repo fixtures/phase7/batch/source --template fixtures/phase7/batch/template.md
```

`prepare` は現在の1件（または `--repo` の1件）について、候補の番号・説明、見出し、
許可された文案と出典ID、対象と書式の識別情報を標準出力へ返します。
補完する主要機能欄がなければ候補を渡さず、選定数は0件です。
テンプレートは親ディレクトリを含むシンボリックリンクと複数のハードリンクがあるファイルを拒否します。
交換はUTF-8のJSONで各256 KiBまで、候補は512件まで、説明は合計256件までです。
すべての欄を補完すると説明の上限を超える場合は、準備時に停止します。
`render` は同じ入力を再解析し、古い識別情報や不正な選定を終了コード2で拒否します。
個々の誤った文は `rejected` に残し、固定文か未確認で補います。
保存した監査の `proposal` 部分だけをそのまま `agent render` の標準入力に渡しても再描画できます。
交換用ファイルは不要です。応答原文や依頼全体を検証用の保存先に入れません。
CLIが追加でAIに問い合わせることはありません。会話自体の送信や料金は利用先の条件に従います。
模擬往復と一時ホームへの登録を確認しました。3ホストの実セッションは未確認です。

## Phase 7gの再現手順

[3方式の結果とBatchの比較](docs/phase7-comparison.md)、
[採点項目](docs/evaluation.md#phase-7の比較)、[固定OSS 1件の手順](docs/phase7-batch.md)を参照してください。

```sh
uv sync --locked
export UV_OFFLINE=1
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run pytest -q tests/test_phase7*.py tests/test_publication.py
out=$(mktemp -d)
uv run python -m tools.phase7 --output-dir "$out/one" > "$out/one-times.json"
uv run python -m tools.phase7 --output-dir "$out/two" > "$out/two-times.json"
diff -r "$out/one" "$out/two"
diff -r docs/experiments/phase7 "$out/one"
uv run python -m proofreadme evaluate-benchmark --output "$out/baseline.json"
cmp fixtures/benchmark/baseline.json "$out/baseline.json"
```

この開発用の比較は同梱した合成5件だけを1件ずつ扱います。複数の対象を検索する機能はありません。
外部接続は模擬し、実モデル、認証情報、OSS取得は不要です。
正常な記録と再現結果、6反例を分けて確認します。`trial_elapsed_ns` は条件ごとの処理時間です。
実モデルの再推論は、承認した接続先を[設定](#phase-7cの再現手順)してから
[同じ書式と入力](#phase-7eの再現手順)で別の出力先に生成し、選定と説明の差を確認します。
保存した応答を使う再描画と、モデルへの新しい問い合わせは別々に記録してください。

## ローカルでドラフトと推論結果を比較する

モデルなしで回帰を確認する場合は、同期後に次のテストを実行します。
同名の Java クラスをモジュール別に読み戻し、未照合の CI 記録を説明候補と出典から除外します。
既存 README の記載例は、POM にパッケージ形式の明示がなくテスト用ソースがない場合も、
実行実績に数えないことを検査します。

```sh
uv run --locked --offline pytest -q tests/test_draft.py tests/test_verified_ai.py tests/test_maven_fallback.py
```

同期済みの環境で、ローカルの Ollama に導入したモデルを指定してください。
下記は合成例を使います。出力先は毎回新しく作ります。
生成時の終了コードは `unresolved` が 0 件なら 0、未解決があり生成物を保存できた場合は 1 です。
未確認の欄は `missing` で確認してください。

```bash
export PROOFREADME_MODEL=ollama:qwen3.8:27b
export PROOFREADME_OLLAMA_URL=http://127.0.0.1:11434/v1
export PROOFREADME_OLLAMA_TIMEOUT=600
src=fixtures/guidance/single
out=$(mktemp -d)
out=$(cd "$out" && pwd -P)
uv run proofreadme generate --repo "$src/source" --context "$src/context.json" \
  --output-dir "$out/draft" || test $? = 1
uv run proofreadme generate --repo "$src/source" --context "$src/context.json" \
  --ai --output-dir "$out/ai" > "$out/status.json" || test $? = 1
diff -u "$out/draft/README.md" "$out/ai/README.md" || test $? = 1
uv run proofreadme verify-readme --repo "$src/source" --context "$src/context.json" \
  --from-dir "$out/ai" --ai-digest "$(jq -r .ai_digest "$out/status.json")" \
  --output "$out/verification.json" || test $? = 1
```

検証にはローカルの markdownlint と Mermaid CLI が必要です。
生成時のダイジェストは検証対象のディレクトリの外に保管します。
同じ入力から再検証できても、CI 実績や解析不足を含めた公開判定を別途確認してください。

### Java の公開メンバーと HTTP ルートの検証

```sh
uv run --locked --offline pytest -q tests/test_java_roles.py tests/test_verified_ai.py tests/test_metamorphic.py
```

[合成例](tests/test_java_roles.py)で宣言の範囲、見出し、リンクの改変、AI 選定時の説明件数を確認します。
明示的なレシーバー `this` は引数の個数に含めません。定数とメソッドが並ぶ場合は、
説明の先頭に挙げた項目の宣言行を確認します。HTTP ルートの検査では同名の別メソッドに
リンクを差し替えた例と、Unicode エスケープで注釈の解釈が変わる例を使います。
照合時はソースを再解析し、各機能の根拠を読み戻します。取得記録付きの AI 出力は選定も再構成します。
説明候補や選定が変わった場合は生成し直してください。過去の比較用の入力と現在の提案を区別します。

### 除外した入力名の集計

`uv run --locked --offline pytest -q tests/test_name_diagnostics.py` で、名前に複数の問題があっても入力ごとに
1回だけ集計し、対象名を出力しないことを確認します。集計はスキャン時に行います。
名前を検査した結果、宣言と照合して採用した Java ファイルや、既存規則で対象外にした
テスト用 CSV は含みません。集計値はスナップショットの識別子や公開判定の根拠に使いません。
同じ場所にある未読のファイル名を変更して除外理由だけが変わる例では、標準出力の集計が変わり、
保存した根拠、監査記録、README が一致することも確認します。

バッチの Javadoc を変更した場合は
`uv run --offline pytest tests/test_java_roles.py` で、7件の抽出、
テストコードの除外、曖昧な入力や機微語の拒否、再抽出時の改変検出を確認します。

### v0.5.1 の選定と根拠の回帰検査

`uv run --offline pytest tests/test_representative_features.py tests/test_java_roles.py`
で、補助ツールの名前順、通常クラスとレコードの違い、ジョブ名の有無、
モジュールをまたぐ同名クラスを確認します。公開契約とその入出力を調べられることを
合格条件にします。通常クラスの型参照は解決していないため、クラスが多い場合に
すべての引数型を選ぶ保証はありません。旧版の監査記録は同じソースと取得情報で
再生成してください。
