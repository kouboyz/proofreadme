# Proofreadme

**Generate READMEs. Verify every claim.**

ローカルの1リポジトリから出典付きの日本語READMEを作れます。
対象に設定ファイルは不要です。標準生成は通信せず、対象のコードやビルドを実行しません。

## インストール

macOS・Linuxで `gh` と `uv` を使います。非公開リポジトリの閲覧権限が必要です。
未認証の場合は `gh auth login --hostname github.com` を先に実行してください。
[初回の安定版の公開](https://github.com/kouboyz/proofreadme/releases)後、次のブロックを一度実行します。

```sh
(
  set -eu
  cd "$(mktemp -d)"
  gh release download -R github.com/kouboyz/proofreadme \
    -p 'proofreadme-*-py3-none-any.whl' -p constraints.txt
  uv tool install --no-config --no-build --python 3.13 \
    --constraints constraints.txt ./proofreadme-*-py3-none-any.whl
)
proofreadme --version
```

`uv` が必要に応じてPython 3.13と依存パッケージを取得します。利用者側でのビルドは不要です。
コマンドが見つからない場合は `uv tool update-shell` を実行し、ターミナルを開き直してください。
開発用のチェックアウトからは `uv tool install .` でも導入できます。

## 更新

```sh
proofreadme update --check  # 新しい安定版があるか確認するだけ
proofreadme update          # 新しい場合だけ更新
```

更新時はGitHubの配布情報と照合してからインストールします。
通常の生成中に更新を確認することはありません。[配布と検証の手順](development.md#cliの配布と更新)

## READMEを作る

対象リポジトリで `proofreadme generate` を実行します。
標準出力の `readme` を開いてください。対象外の新しい一時ディレクトリに
README、`badges/`（該当時）、掲載記録 `audit.json`、出典 `evidence.json` を保存します。
手書き原稿は変更しません。保存先を残すには
`proofreadme generate --repo ./sample --output-dir ./out` と指定します。
未確認欄は `missing`、解析の未解決件数は `unresolved` です。
[終了コードと検証手順](development.md#phase-7aの再現手順)も参照してください。

## 普段のエージェントに依頼する

> Proofreadmeで、このリポジトリのREADMEを作って。書式は手元のbatch.mdを使って。

承認済みの会話で依頼します。[共通スキル](proofreadme/SKILL.md)を使えば、
そのエージェントが案を作り、CLIが照合します。別のモデルやAPIキーは不要です。

- Codex は `proofreadme agent install-skill codex` で登録します。
  会話で `$proofreadme このリポジトリのREADMEを作って` と依頼します。
- Claude Code は `proofreadme agent install-skill claude` で登録します。
  会話で `/proofreadme batch.md の書式を使って` と依頼します。
- GitHub Copilot CLI は `proofreadme agent install-skill copilot` で登録します。
  会話で「proofreadme スキルを使ってREADMEを作って」と依頼します。

登録せずに、会話で `proofreadme agent prepare` と `proofreadme agent render` を使うよう
[手順を指定](development.md#phase-7fの再現手順)することもできます。

## 手元のMarkdownを使う

`proofreadme generate --template ~/Documents/batch.md` はファイルをその都度読みます。
たとえば空の `## 概要` を埋め、`## 連絡先` に書いた本文を保ちます。
独自の見出しの下に `{{ features }}` を1行で置くと主要機能を差し込めます。
[対応する書式](development.md#phase-7bの再現手順)を参照してください。
書式を渡しただけでは通信しません。独自書式は公開判定の対象外のプレビューです。

[Spring Batchの書式例](fixtures/phase7/batch/template.md)では「入力」「変換」「出力」を指定できます。
確認できた同じStepのCSV列、変換、登録先をAIなしで表示します。
[合成例で試す手順](development.md#phase-7dの再現手順)もあります。

## CLIから直接AIを使う場合

同じインストールのまま、利用を承認した接続先とモデルを自分の環境変数に設定します。
たとえばローカルに導入したモデルなら `export PROOFREADME_MODEL=ollama:demo:7b` のように
モデル名を指定し、`proofreadme generate --ai` を実行します。
主要機能の候補が5件以下なら選定を省き、説明できる欄があれば別途1回問い合わせます。
`--ai --template ~/Documents/batch.md` では「取込元ファイル」「登録先テーブル」などにも対応します。
採用した説明案は出典と照合し、[モデルなしで再描画](development.md#phase-7eの再現手順)できます。
`--ai` を省いた場合と `--no-ai` は、設定後も固定ルールで動作します。
[4種類の接続設定と送信範囲](development.md#phase-7cの再現手順)を事前に確認してください。

## Phase 7の比較結果

合成5件、3方式、2書式の30条件で、READMEとバッジの再描画が一致しました。
合成Batchでは入力・変換・出力・チャンクサイズの4項目を固定ルールで確認できました。
直接接続と会話の比較には模擬応答を使いました。実モデルでの改善は未測定です。

[3方式と生成例](docs/phase7-comparison.md) · [固定OSSでの照合](docs/phase7-batch.md) ·
[再現手順](development.md#phase-7gの再現手順)

## Phase 6nの主要機能の選定

**Phase 6nでは、AIの選定後に照会やJobの偏りを調べるF3で、既知の合成4件の掲載を
15/19件から18/19件に増やしました。** 校正・通知・重要度変更を3回とも回復しました。
既存合成は必須27/30件、最重要19/20件、固定OSSは代表10/13件で、BatchのJobとStepを維持しました。

独立作成の未使用16件では追加交換が0件で、効果を判定できませんでした。固定OSSの掲載順は
4/5件で3回一致し、目標の5/5件は未達です。7方式735件の誤記は0件、再生一致は100%でした。
費用は未測定です。**通常生成は固定ルールを維持します。** 公開判定v0は固定OSS全件でREJECTです。

[比較と採用判断](docs/phase6n.md) · [再現手順](development.md#phase-6nの再現手順) ·
[複合のE3](docs/experiments/phase6n/known/library_roles/tickets/README.md) ·
[複合のF3](docs/experiments/phase6n/known/update_balance/tickets/README.md) ·
[未使用16件の評価対象](fixtures/phase6n/README.md)

## Phase 6mの選定後の補完

**Phase 6mでは、AIの選定後に欠けた宣言を補い、ライブラリの選定指示も変えたE3で、
合成の必須27/30件、最重要19/20件を3回とも掲載できました。**
Phase 6lのD1が回復した予約取消・住所・イベントを残し、料金計算、座標変換、地図照合も掲載しました。

固定OSSは毎回10/13件で、BatchのJobとStepを両方掲載し、掲載順も5/5件で3回一致しました。
6方式270件の誤記は0件、再生一致は100%です。別の合成4件ではD1が載せた校正と通知が欠けました。
費用は未測定で、**通常生成は固定ルールを維持します。** 公開判定v0は固定OSS全件でREJECTです。

[比較と採用判断](docs/phase6m.md) · [再現手順](development.md#phase-6mの再現手順) ·
[ライブラリのE3](docs/experiments/phase6m/synthetic/library_roles/library-many/README.md)
· [BatchのD1](docs/experiments/phase6m/oss/protect_one/batch/README.md) ·
[BatchのE3](docs/experiments/phase6m/oss/library_roles/batch/README.md)

## Phase 6lの主要機能の保護

**Phase 6lでは、ルールで最大1件を保護して残りをAIで選ぶと、合成の必須機能は18/30件から24/30件に増えました。**
固定ルールが載せた必須機能を3回とも維持できました。最大2件の保護では23/30件です。
一方、最重要はそれぞれ16/20件、15/20件で、AIだけで選んだ17〜18/20件を下回りました。

固定OSSでは両方式とも掲載IDが5/5件で3回一致しましたが、BatchのStepが主要機能から外れ、
代表機能はAIだけの10/13件から9/13件に減りました。5方式225件の誤記は0件、再生一致は100%です。
費用は未測定で、**通常生成は固定ルールを維持します。** 公開判定v0は固定OSS全件でREJECTです。

[比較と採用判断](docs/phase6l.md) · [再現手順](development.md#phase-6lの再現手順) ·
[複合構成のAI段階選定](docs/experiments/phase6l/synthetic/staged/mixed-skew/README.md) ·
[1件保護](docs/experiments/phase6l/synthetic/protect_one/mixed-skew/README.md) ·
[2件保護](docs/experiments/phase6l/synthetic/protect_two/mixed-skew/README.md)

## Phase 6kの主要機能選定

**Phase 6kの実験では、固定OSS5件で代表機能の掲載が4/13件から10/13件に増えました。**
主要機能だけを対象に、固定ルール、多様性を考慮したルール、ローカルAIの段階選定を比較しました。
抽出は全方式で12/13件です。掲載は3回とも固定4件、多様性6件、AI 10件で、誤記は各0件でした。

AIは固定OSSの既存4件を維持しました。掲載IDの3回一致は3/5件で、合成10件では固定版の必須機能が一部落ちました。
[比較と採用判断](docs/phase6k.md) · [モデルなしでの再生手順](development.md#phase-6kの再現手順) ·
[JSON-javaの固定版](docs/experiments/phase6k/oss/rules/json/README.md) ·
[段階選定版](docs/experiments/phase6k/oss/staged/json/README.md)

## Phase 6jの外部親POM

固定OSSのRESTとBatchの外部親POMをオフラインで解決し、
Javaの設定や依存宣言など11件の事実を追加しました。
5件合計の `unresolved_parent` は5件から3件になりました。親で指定されたBOMの取込などが
新たに見つかり、未解決全体は345件から461件に増えました。公開判定は全件REJECTです。

[REST](docs/experiments/phase6j/rest/README.md) と
[Batch](docs/experiments/phase6j/batch/README.md) の見本にMavenバッジと
`pom.xml` が加わりました。代表宣言の抽出は12/13件、掲載は4/13件で変わりません。
掲載事実は誤記0/39件、未測定0件です。依存の版や実際の動作はこの採点の範囲外です。

[追加レビュー](docs/phase6j.md#追加レビューでの再評価)で、プラグイン固有のXMLと空の依存管理を
受け付け、親子の管理宣言とコンパイラ設定の上書きを修正しました。
固定5件の結果は同じです。該当する保存物は元ソースと同じ親POMから再解析してください。

[Phase 6jの比較と残課題](docs/phase6j.md) · [外部親POMの準備](development.md#phase-6jの再現手順) ·
[Phase 6iの結果と停止理由](docs/phase6i.md) ·
[JSON-javaの変更前](docs/experiments/phase6h/json/README.md) ·
[変更後](docs/experiments/phase6i/json/README.md) ·
[安全検査の範囲](docs/architecture.md#javaファイル名と型宣言の安全検査) ·
[BatchのBean宣言](docs/phase6h.md) ·
[GuavaのJava import参照](docs/phase6g.md) ·
[本番ソースの認識とAndroid Javaの除外](docs/phase6f.md) ·
[テスト用途の分離](docs/phase6e.md) · [初回の評価](docs/phase6d.md) · [再解析の注意](docs/evidence-store.md#spring-batchの名前と出典)

[Java参照の追加レビュー](docs/phase6g.md#追加レビューでの再評価)では、Mavenの本番ルート直下にある
`org.example` や `org.build` などをパッケージとして照合します。同名の公開型が競合する場合や、
競合候補を読み取れない場合は図への掲載を保留します。
[Batchの追加レビュー](docs/phase6h.md#追加レビューでの再評価)では、掲載しないメソッドを含めて
同名のBeanを確認します。ワイルドカードの追加で所属が曖昧になった競合も掲載を保留し、
戻り値が独自の型や型引数と分かる場合は競合から除きます。
修正前の保存物を使う場合は、元ソースから再解析してください。

## 既存の生成と検証

Phase 6では[入力変更](docs/evaluation.md#phase-6aの入力変更)と
[検証・判定の変異](docs/evaluation.md#phase-6bのミューテーションテスト)を試し、
回帰テストの追加で重要な変異の検出が11/18件から18/18件になりました。
[故障注入](docs/verification.md#phase-6cの故障注入)では監査記録まで合わせた誤記を含む30通りを拒否しました。

Java／Mavenの静的解析結果から、7項目のREADME、ローカルSVGバッジ、監査記録を作成します。
[合成10件の判定](docs/experiments/phase5d.json) は全件が部分版でした。
既存のCI記録ではコミットと実行環境の対応を確認できず、ビルドとテストの手順を省いています。

[JavaとMavenの根拠の確認](docs/verification.md#javaとmavenの根拠を確認する) では、
[非標準のソース配置](docs/phase6f.md#追加レビュー後の再評価)でも同名の独自アノテーションによる
HTTP操作の誤認を防ぎ、親POMから継承したプロパティの宣言をたどります。
Spring Batchは `@Bean`、戻り値、Builderの型を照合し、Builderに明示された文字列と
[`JobRepository` だけを渡す宣言](docs/architecture.md#spring-batchの宣言)を区別します。

[生成例](docs/examples/reactor/README.md) はPhase 3の出力です。
[Phase 5の検証](docs/verification.md) で掲載対象が変わる理由と
[公開判定の条件](docs/publication-policy.md) を確認できます。
5件を超える規模での精度と自動反映は未検証です。GitHubへの反映処理はありません。

[開発ガイド](development.md) · [アーキテクチャ](docs/architecture.md) ·
[Evidence Store](docs/evidence-store.md) · [評価仕様](docs/evaluation.md) ·
[比較仕様と採用条件](docs/benchmark.md) · [目指す品質](vision.md)

## 静的解析からREADMEを作る

Python 3.13とuvを用意して、リポジトリのルートで実行します。依存関係の導入後はオフラインで動作します。JDK、Maven、モデル、APIキーは不要です。

```sh
uv sync --locked
uv run --offline python -m proofreadme analyze \
  --repo fixtures/analysis/reactor/source --repository ledger \
  --output reports/evidence.json
uv run --offline python -m proofreadme generate \
  --evidence reports/evidence.json --output-dir reports/ledger
uv run --offline python -m proofreadme evaluate-analysis --output reports/analysis.json
uv run --offline python -m proofreadme evaluate-generation \
  --samples-dir reports/generated --output reports/generation.json
uv run --offline python -m proofreadme evaluate-benchmark --output reports/benchmark.json
cmp fixtures/benchmark/baseline.json reports/benchmark.json
```

`analyze` は既定では対象ディレクトリだけを読みます。外部親を使う場合は、
[固定した4件](proofreadme/parent_pins.json)を別途取得し、`analyze` と `verify-readme` に
同じ `--parent-cache` を指定します。解析結果のJSONは両方の入力の外に保存します。
`reports/evidence.json` の `facts` から `evidence_id` を引くと、宣言の場所と抽出器をたどれます。
たとえば `api` と `batch` はどちらも `common` を参照し、Kafkaはテスト専用です。対象コードやビルドは実行しません。

`generate` は `reports/ledger/README.md` と `badges/`、`audit.json` を作ります。保存先には新しい専用ディレクトリを指定します。内容が異なるファイルを上書きしません。未確認の項目も見出しを残します。
`--samples-dir` で生成例を保存する場合は、評価データの `--dataset` と互いを含まないディレクトリを選んでください。

## 生成から公開判定までを確認する

[構文検査ツールの導入](development.md#markdownと図の検査) 後に実行します。

```sh
uv run --offline python -m proofreadme evaluate-publication \
  --output reports/publication.json
```

`cases` に各ケースの検査履歴、判定入力、判定結果が入り、`totals` に件数が入ります。
完全版の `COMPLETE` は次の検証に進める候補です。部分版の `PARTIAL` と不合格の `REJECT` は反映しません。
[個別の検証手順](development.md#phase-5bの自動検証) と [判定の再現手順](development.md#phase-5dの公開判定)
を参照してください。

## Phase 5cのモデル比較

[3モデル・7方式の実測](docs/phase5c.md) では、候補数別の選定と掲載順の固定を組み合わせると、
AI要求が40%減り、全モデルで合成10件の掲載順と概要が3回一致しました。
一方、固定ルールで掲載した機能の欠落があるため、通常生成には引き続き固定ルールを使います。

## Phase 4でAIを使うと何が変わったか

ローカルのQwenに上限適用前の候補から掲載するIDを選ばせ、従来のテンプレートで描画しました。
各方式で同じ10件を3回ずつ評価した結果です。全120件で掲載事実の誤記は0件でした。

| 選定方式 | 必須機能 | 最重要 | 概要優先 | 選択順と概要が3回一致 |
| --- | ---: | ---: | ---: | ---: |
| 固定ルール | 18/30 | 11/20 | 8/16 | 10/10 |
| 主要機能のみAI | 23〜24/30 | 17/20 | 8/16 | 7/10 |
| 概要のみAI | 18/30 | 11/20 | 11〜12/16 | 8/10 |
| 両方AI | 23/30 | 17〜18/20 | 8〜9/16 | 7/10 |

モデルなしで[実測時の選択](docs/experiments/phase4.json)を再生できます。新しい保存先を指定してください。

```sh
uv run --offline python -m proofreadme compare-selection \
  --recording docs/experiments/phase4.json --output-dir reports/phase4
```

[READMEの変更例と採用を見送った理由](docs/phase4.md) ·
[再採点と実モデルでの測定手順](development.md#phase-4の再現手順)

## 固定ルールの比較

`evaluate-benchmark` では、主要機能は最大5件、概要は最大2件という条件で、手書きの正解と照合します。
追加した5件のうち4件は候補が12〜30件、残る1件はテスト専用の宣言しかない例です。

| 対象 | 誤記 / 掲載事実 | 必須機能 | うち最重要 | 概要の優先機能 | 概要の形式 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 既存5件 | 0/29 | 9/10 | 7/8 | 7/8 | 5/5 |
| 追加5件 | 0/25 | 9/20 | 4/12 | 1/8 | 4/4 |
| 全10件 | 0/54 | 18/30 | 11/20 | 8/16 | 9/9 |

未掲載の必須機能12件のうち、1件は解析で拾えず、11件は抽出後の選定で落ちました。
追加5件の概要は形式を満たしていても、優先機能は8件中1件しか伝えていません。
概要の根拠がない1件では未確認の表示を確認し、形式の分母から除きます。自然な読みやすさは未評価です。
生成した10件は、既定の規則での [Markdown検査](development.md#生成した10件のmarkdown検査) にも合格しました。
[固定した実測レポート](fixtures/benchmark/baseline.json) と
[再現手順](development.md#phase-35の再現手順) からケース別の結果を確認できます。

### Phase 2・3の既存5件

`evaluate-generation` は5件のREADMEと根拠を `reports/generated/<ケースID>/` に、
評価を `reports/generation.json` に保存します。
掲載事実の誤記は **0/29件**、出典追跡は **29/29件**、抽出済み必須機能の掲載は **9/9件** です。
全必須機能での網羅率は **9/10件** です。[採点契約](docs/evaluation.md#phase-3の採点契約) に測定範囲をまとめています。

`evaluate-analysis` は合成5件の正解50事実と比較します。49件が一致し、誤検出0件、見逃し1件です。既存の複合ケースにあるCSV出力は静的な宣言から確定できず、必須機能の網羅率は9/10です。この数値は合成データ上の結果です。

## Phase 1の固定候補を評価する

```sh
uv run --offline python -m proofreadme --output reports/evaluation.json
```

`reports/evaluation.json` の `cases` に候補ごとの誤記理由と欠落した機能、`by_kind` に種別ごとの集計、
`overall` に全体の集計が入ります。固定11候補には意図的な誤例を含みます。
評価器が期待どおりに検出したかは `uv run --offline pytest` で確認できます。

## どうやって品質を測るか

明細の取得API、明細を出力するジョブ、テスト用のPostgreSQLが同居するリポジトリを考えます。この3つが存在するだけでは、ジョブがそのDBに書き込むことや、毎晩実行されることは分かりません。

| 出力例 | 評価 |
| --- | --- |
| APIとジョブを、それぞれの根拠に沿って紹介した | 主要機能を2件とも掲載 |
| ジョブが毎晩PostgreSQLに書き込むと説明した | 実行時刻と書き込み先の根拠がない |
| 誤りを避けるためAPIだけを紹介した | 誤記は0件でも主要機能の網羅率は50% |

[固定候補](fixtures/evaluation) と生成結果をそれぞれの手書き正解と照合します。
AIによる選定や要約を試すときも、同じ入力、同じ候補、同じ掲載件数の上限で誤記と網羅率を測ります。

## 生成するREADMEの7項目

| 項目 | 掲載の基準 |
| --- | --- |
| 主要技術 | 本番・ビルド用途から選び、Shields形式のローカルSVGバッジで表示 |
| 概要 | 確認できた対象と提供機能を1〜2文で説明 |
| 主要機能 | API操作、Job、公開型などから代表的なものを最大5件選定。少数なら全件掲載 |
| ディレクトリ | 出典から主要パスを上位1〜2階層に絞って表示。Gitの追跡状態は未確認 |
| アーキテクチャ | 根拠のある関係だけを作図。依存方向と関係の種類を短い文章でも説明 |
| ビルド | CI記録の作業場所、コマンド、成果物を記載。実行環境は未確認 |
| テスト | 実行を確認した手順を記載。成功扱いでも実行0件なら未確認 |

## 生成から反映までの設計

1. コミットを固定し、モジュールごとにコード、ビルド定義、CI結果を解析します。
2. 事実と関係を出典付きで記録します。必要に応じてAIが主要機能の候補を選びます。
3. 選択を照合し、共通テンプレートで描画します。図の矢印やコマンドは検証済みデータから組み立てます。
4. 根拠、構文、機密情報、変更範囲を検査し、[公開判定](docs/publication-policy.md) に従って完全版、部分版、不合格に分けます。
5. 完全版だけを反映候補とし、最新コミットとブランチ保護を再確認します。手書き部分は保持します。

[開発ガイド](development.md)に、テスト、静的検査、レポートの再現性を確認する手順をまとめています。
