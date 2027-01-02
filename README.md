# Proofreadme

**Java のリポジトリから、出典をたどれる日本語の README を。**

Proofreadme は、API のパス、バッチのジョブ、共通ライブラリの公開型をソースから読み取る CLI です。
標準生成はオフラインで動き、AI も JDK も不要です。既存の README は変更しません。

[クイックスタート](#クイックスタート) · [生成例](#生成例) · [書式の指定](#手元の書式を使う) ·
[AI 連携](#ai-連携) · [更新](#更新) · [開発ガイド](development.md)

```mermaid
flowchart LR
    repo("対象を選ぶ") --> standard["標準で生成<br/>generate"]
    repo --> custom["書式を指定<br/>--template"]
    standard --> readme("README.md")
    custom --> readme
    readme --> source("出典を確認")
    classDef input fill:#eef2ff,stroke:#818cf8,color:#312e81
    classDef command fill:#eff6ff,stroke:#60a5fa,color:#1e3a8a
    classDef output fill:#d1fae5,stroke:#059669,color:#064e3b,stroke-width:2px
    classDef trace fill:#f1f5f9,stroke:#94a3b8,color:#334155
    class repo input
    class standard,custom command
    class readme output
    class source trace
```

対象のリポジトリで **`proofreadme generate`** を実行します。手元の書式を使うときは `--template` を追加します。
生成した README の記述から[元のソース行までたどれます](#サンプルで出典をたどる)。

## クイックスタート

### インストール

macOS・Linux で `gh` と `uv` を使います。
未認証の場合は、このリポジトリを閲覧できるアカウントで `gh auth login` を実行してください。

```sh
gh release download -R github.com/kouboyz/proofreadme -p install.sh -O - | sh
```

### README を作る

README を作りたいリポジトリのルートで実行します。設定ファイルは不要です。

```sh
proofreadme generate
```

表示された JSON の **`readme` が指すファイルを開いてください。** 保存先は実行ごとに変わります。

```json
{
  "missing": [],
  "readme": "/tmp/proofreadme-example/README.md",
  "unresolved": 0
}
```

既定の保存先は一時ディレクトリです。結果を残すには `--output-dir` で対象の外にある
**未作成のディレクトリ**を指定します。

### よく使うコマンド

| やりたいこと | コマンド |
| --- | --- |
| 別のリポジトリを指定する | `proofreadme generate --repo ./my-api` |
| [照合済みの外部親 POM・BOM](development.md#取得処理とオフライン利用)を使う | `proofreadme generate --parent-cache ../parents` |
| [Maven プロファイル](development.md#依存の版とプロファイルを確認する)を指定する | `proofreadme generate --maven-profile audit` |
| 生成物を隣のディレクトリに残す | `proofreadme generate --output-dir ../readme-out` |
| チームの書式を使う | `proofreadme generate --template ../team.md` |
| 生成オプションを調べる | `proofreadme generate --help` |

### 実機の Codex で生成結果を検証する

```sh
proofreadme generate --repo . --no-ai --feedback
```

表示された JSON の `feedback` を開くと、主要機能の掲載・未掲載の内訳、
未解決の理由、ビルドとテストの手順の根拠、AI の採否を確認できます。
診断は 1 件ずつ、生成物とは別の一時領域に保存します。自動送信はありません。

[Codex に貼り付ける検証プロンプト](docs/codex-feedback.md)を使うと、
実ソースとの違いを確認し、開発者に渡す報告と架空の再現例を作成できます。
[診断の読み方](development.md#1件のフィードバックを確認する)

### 生成結果の読み方

標準の 7 項目は **主要技術・概要・主要機能・ディレクトリ・アーキテクチャ・ビルド・テスト** です。

主要機能は最大 5 件です。たとえば予約 API では、削除の例が続くときに作成や更新を優先します。
バッチがあれば Job を確保し、ライブラリでは公開インターフェースとその引数や戻り値に現れる
レコードを紹介します。同順位では未掲載のモジュールを優先します。
複数モジュールがある場合、ディレクトリ欄には全件の索引が付きます。
[監査記録](docs/generation.md#モジュールの選定と掲載率)で、どのモジュールに候補があり、何件を紹介できたか確認できます。

Java のソースや Maven の設定を静的に解析します。対象のコードやビルドは実行しません。
直接宣言した依存の版と用途を[管理表・BOM・プロパティの出典](docs/evidence-store.md#依存の決定元と未解決の内訳)までたどれます。
管理表だけにある依存やテスト専用の依存を主要技術に含めません。
[Java のファイル変換例](fixtures/phase7/java-main/source/src/main/java/demo/Export.java)のように、
`main` から読み取り、変換、書き込みまでをたどれた公開クラスには「主要機能」で処理の説明が付きます。
[出典と対応範囲](development.md#java-の-main-からファイル変換をたどる)も確認できます。

Spring MVC と Jakarta REST では、HTTP メソッドとパスからハンドラーの宣言行に移動できます。
共通ライブラリでは、たとえば `getJobName` と `setJobName` を「ジョブ名の取得と設定」とまとめます。
[説明に使う宣言と見出し](docs/evidence-store.md#java-の公開メンバーと見出し)は実行結果を保証しません。
標準書式の `--ai` では公開メンバー名、ハンドラー名、短い Javadoc 見出しもモデルに送る場合があります。
社内用の名称が含まれる可能性があるため、接続先を確認してください。

起動経路を確定できない場合も、本番の公開クラスのメソッド内で `readFile`、`readInputFile`、
`writeFile`、`writeOutputFile` を直接呼び出す箇所を探します。
主要機能では[呼び出し名と該当行](docs/evidence-store.md#標準ドラフトの補足情報)を示し、
リンクを安全に作れない場合は名前だけを載せます。概要に用途を載せるときはメソッド名からの推定と明記します。
実行の有無や入出力先は断定しません。

たとえば、一覧を取得して各要素をファイルに書く Java バッチでは、次のように説明できます。

> 指定期間の商品情報を取得し、差分ファイルに出力します。

取得と書き込みのコメントが同じ対象を指し、コード上でも取得した要素が書き込みに渡る場合に限ります。
分岐や呼び出し先の関係を確認できない場合は、処理の流れを断定せず、確認できた宣言や呼び出し箇所を示します。
リンクから取得行を参照できます。代表モジュールに `controller` や `service` などの
パッケージがある場合は、主要ディレクトリを役割付きで示します。

ビルド・テスト欄には、コピーして使えるコマンドを載せます。
CI の実行記録がない場合は、[POM や手順定義から導けるコマンド](development.md#実行記録がないときの表示)に
「設定上の手順（実行未確認）」と添えます。設定やテスト宣言の詳細は `audit.json` に残ります。
テストの宣言名・宣言ごとのリンクは README に掲載しません。
プロファイル未確定時は理由を示します。既存 README の照合済みの手順を引用する場合は、記載例と明記します。

独立した Maven プロジェクトで `local` が唯一の既定プロファイルの場合は、
[条件を満たせば](docs/generation.md#標準ドラフトとローカル推論)ルートからの実行例を示します。
この例を載せても CI の確認状態は変わりません。

標準生成では、技術の役割と代表パスのツリーを含む日本語のドラフトを作ります。
`--ai` を指定すると、ドラフトと根拠を使ってモデルが説明を選びます。
メソッド名から推定した役割にはその旨を明記します。
[ローカル推論の手順](development.md#ローカルでドラフトと推論結果を比較する)と
[図とコマンドの根拠](docs/generation.md#標準ドラフトとローカル推論)を参照してください。
可変長引数（`String...`）を使う `main` も、宣言行のリンクからたどれます。
継承やインターフェースの実装がある場合は、そのクラスで宣言した `main` だけを示します。
実行記録のないビルド・テストや、モジュール間の図がない構成は `missing` に残ります。
`missing` は未確認の項目（独自書式では要確認の行番号）、`unresolved` は解析で解決できなかった件数です。
[保存先と終了コードの詳細](development.md#phase-7aの再現手順)も参照してください。

`verify-readme` では、ファイル名の問題、UTF-8 の読み取り失敗、Java の参照先の
曖昧さを `diagnostics` で区別できます。原因ごとの件数や影響する用途を調べるには
[入力診断の読み方](docs/verification.md#入力診断の読み方)を参照してください。

公開候補を検証するときは、対象外で管理した取得記録を `generate --context` に渡します。
検証時も同じ記録を別途指定し、`verify-readme --from-dir` の `publication.decision` を確認します。
対象内の `ci.json` だけでは実行を証明できません。
[リポジトリ名と CI 証跡を指定する合成例](development.md#取得記録を指定して生成と検証を行う)で試せます。
複数の保存物を[一覧から再検証して集計](development.md#公開候補の一覧を集計する)するには
`proofreadme summarize-publication --manifest targets.json` を使います。
生成失敗や未判定も総数に含めます。`COMPLETE` は反映前の追加確認に進める候補です。

## 生成例

[複数モジュールのサンプル](fixtures/analysis/reactor/source)から作った README の抜粋です。

> ![Java](docs/examples/reactor/badges/java.svg)
> ![Maven](docs/examples/reactor/badges/maven.svg)
> ![Spring MVC](docs/examples/reactor/badges/spring-mvc.svg)
> ![Spring Batch](docs/examples/reactor/badges/spring-batch.svg)
>
> **概要**
>
> `api` に HTTP マッピング `GET /accounts/{id}`、`batch` に Job `reconcileAccounts` があります。

| 生成した README | 読み取れること |
| --- | --- |
| [REST API][api] | `GET /entries` と `GET /entries/{id}` の HTTP マッピング |
| [Spring Batch][batch] | CSV の 2 列を読み、大文字に変換して `people` に登録する設定 |
| [共通ライブラリ][library] | 公開レコード `money.Money` と定義元の `Money.java` |
| [単一モジュール](docs/examples/single/README.md) | `main` からの値の受け渡しと、ビルド・テストのコマンド |
| [複数モジュール][reactor] | `api` と `batch` が `common` を参照する関係を Mermaid で図示 |

[api]: docs/experiments/phase6n/synthetic/rules/api/README.md
[batch]: docs/experiments/phase7/batch/fixed/custom/README.md
[library]: docs/experiments/phase6n/synthetic/rules/library/README.md
[reactor]: docs/examples/reactor/README.md

### サンプルで出典をたどる

Proofreadme のルートで実行すると、上の複数モジュールの例を手元で試せます。

```sh
proofreadme generate --repo fixtures/analysis/reactor/source --output-dir ./reactor-out
```

1. `reactor-out/README.md` の「主要機能」で `GET /accounts/{id}` を見つけます。
2. 同じ場所の [`audit.json`][audit] で `sections.features[0]` の `evidence_id` を確認します。
3. [`evidence.json`][evidence] の `evidence` から同じ ID を探すと、
   [Accounts.java の 13 行目][accounts]にある `find` メソッドにたどり着きます。

[audit]: docs/generation.md#監査記録の読み方
[evidence]: docs/evidence-store.md
[accounts]: fixtures/analysis/reactor/source/api/src/main/java/demo/web/Accounts.java#L9-L13

README を別の場所に移すときは、バッジ画像が入った `badges/` も同じ階層に置いてください。

## 手元の書式を使う

たとえば、次の内容を対象リポジトリの親ディレクトリに `team.md` として保存します。

```markdown
# チーム向け利用案内

## 概要

## できること

{{ features }}

## 連絡先

運用チームにお問い合わせください。
```

対象リポジトリで次のコマンドを実行します。

```sh
proofreadme generate --template ../team.md
```

空の「概要」と、変数を単独行に置いた「できること」に内容が入ります。「連絡先」の本文は残ります。
Spring Batch では [入力・変換・出力の書式](fixtures/phase7/batch/template.md) も使えます。

[対応する見出しと変数](development.md#phase-7bの再現手順) · [バッチの書式別比較](docs/phase7-comparison.md)

## AI 連携

### 普段のエージェントに依頼する

利用を承認した会話で、掲載する機能や説明文を選べます。[共通スキル](proofreadme/SKILL.md)を登録し、
新しい会話で依頼してください。追加のモデルや API キーは不要です。

- **Codex** では `proofreadme agent install-skill codex` を実行後、
  `$proofreadme このリポジトリのREADMEを作って` と依頼します。
- **Claude Code** では `proofreadme agent install-skill claude` を実行後、
  `/proofreadme batch.md の書式を使って` と依頼します。
- **GitHub Copilot CLI** では `proofreadme agent install-skill copilot` を実行後、
  `proofreadme スキルでREADMEを作って` と依頼します。

### CLI からモデルを指定する

Ollama、Strata、OpenAI、Anthropic に対応しています。[接続先と送信内容](development.md#phase-7cの再現手順)を確認し、
承認済みのモデルを `PROOFREADME_MODEL` に設定して実行します。

```sh
proofreadme generate --ai
```

`--ai` を省くと、設定済みでもモデルには接続しません。
`ai.selection` と `ai.descriptions` で選定と説明文の採否を別々に確認できます。
[Ollama の再試行と説明文の再要求](development.md#ollama-の再試行と説明文の再要求)

独自書式と取得記録のない AI プレビューは[公開判定](docs/publication-policy.md)の対象外です。
標準書式では[取得記録付き AI 提案の再検証](development.md#取得記録付き-ai-提案の再検証)により、
モデルに再接続せず、保存した選択と説明をソースに照らして確認できます。
どの方法でも GitHub への自動反映は行いません。

取得記録に `managed` を指定すると、[既存 README の手書き領域を保護する](development.md#既存-readme-の手書き領域を保護する)
手順で変更案と反映対象のハッシュを取得できます。

## 更新

```sh
proofreadme --version       # 現在のバージョンを表示
proofreadme update --check  # 新しい安定版があるか確認
proofreadme update          # 新しい場合だけ更新
```

v0.5.2 では、長い業務 Java 型名と `Detoken` 分類型の照合を拡充し、
限定条件を満たすテストデータを `excluded_inputs` に除外するようになりました。
解析対象とスナップショットが変わるため、旧版の `evidence.json` や取得記録は
元のソースから再解析・再照合してください。

v0.5.1 では、本番クラスの Javadoc から抽出する `java_jobs` を追加し、
`java_titles` の末尾語に「コントローラー」「サービス実装クラス」を加えました。
主要機能の選定でも、ジョブ名があるクラスや公開契約を優先するようになりました。
旧版の監査記録や `evidence.json` を使う場合は、同じソースと取得記録から
新しい保存先に再生成してください。

v0.5.0 では主要機能の選び方と Java の説明の照合方法が変わりました。
旧版の監査や AI 提案を検証する場合は、同じソースと取得記録から新しい保存先に再生成してください。
複数の README を検証するときは、[一覧の診断](development.md#一覧の診断)で
未掲載の原因や次に確認する項目を対象ごとに確認できます。

v0.4.6 候補の修正も含みます。呼ばれない Java の出力処理を主要機能から除外しました。
`boolean isInputFile()` は「入力ファイルの判定」と表示します。
別モジュールへの依存を否定できない場合は `-Plocal` の実行例を省きます。
旧版の `evidence.json` を `generate --evidence` で読み込むと、以前の解析に基づく説明や
実行例が残ることがあります。更新後は同じコミットのソースを `generate --repo` で再解析し、
[取得記録を指定して新しい保存先に生成・検証](development.md#取得記録を指定して生成と検証を行う)してください。

v0.4.5 では、`generate` でソースを読み取るとき、名前の検査で除外した入力があれば
[`unsafe_names`](#入力名で止まった場合) に種類別・理由別の件数を表示します。
集計は生成時の JSON にだけ含まれます。`--evidence` で保存済みの根拠を使う場合は表示されません。

v0.4.4 では、HTTP ルートからハンドラーの宣言行をたどれるようになりました。
Java の公開メンバー名や Javadoc の短い見出しを使って、主要機能も説明します。
旧版で生成した説明や AI の選定を検証するときは、同じソースから新しい保存先に再生成し、
[出典を照合](development.md#java-の公開メンバーと-http-ルートの検証)してください。

v0.4.3 では、Java の取得からファイル出力までの流れと、主要なパッケージの役割を説明します。
独立した Maven プロジェクトには、条件に応じて `-Plocal` を使った実行例を載せます。
標準書式の `--ai` では、取得と書き込みのコメントから抽出した対象名が
[モデルに送るドラフト](development.md#phase-7cの再現手順)に含まれることがあります。

v0.4.2 では Java のファイル入出力に関する呼び出し行を記録し、Helidon MP 3.0.1 の
[BOM とその親 9 件](development.md#helidon-が取り込む-bom-と親の照合)を固定表に加えました。
追加分を使う場合は、新しいディレクトリに親 POM のキャッシュを作成し、取得記録の `snapshot` を更新してください。
生成と検証には同じ `--parent-cache` を指定します。

v0.4.1 では、標準ドラフトに技術の役割と代表パスのツリーを加え、監査記録を `guidance-3` に更新しました。
標準書式で `--ai` を使う前に、[モデルに送るドラフトと出典の範囲](development.md#phase-7cの再現手順)を確認してください。
旧版の標準生成物を検証する場合は、同じコミットから新しい保存先に再生成し、
[取得記録と照合](development.md#取得記録を指定して生成と検証を行う)してください。
[取得記録付き AI 版](development.md#取得記録付き-ai-提案の再検証)を再生成したら、新しい `ai_digest` を別途保管します。

v0.3.0 以前から更新する場合は、v0.4.0 で Java の入口検出と Maven の設定表示も変わっています。
v0.2.0 以前から更新する場合は、v0.3.0 で[監査記録](docs/generation.md#監査記録の読み方)に
コマンドや Java の呼び出し関係の根拠が加わったため、標準生成物を再生成してください。
`mvnw` や `.mvn` の追加設定がある場合は、[スナップショット](docs/evidence-store.md)も再確認してください。

v0.1.0 から更新する場合は、v0.2.0 で[選定規則と書式](docs/generation.md#モジュールの選定と掲載率)が変わったため、
当時の保存済み選択は引き継げません。

通常の生成時に更新を確認することはありません。[配布と更新の仕組み](development.md#cliの配布と更新)

## 開発者向け

`proofreadme doctor --json` で Markdown と Mermaid の検査環境を診断できます。
標準生成にはどちらも不要です。[配布用 wheel での設定と再検証](development.md#配布版の構文検査を診断する)

v0.4.0 からは [Markdown の行長超過](docs/verification.md#行長の警告)（`MD013`）だけでは公開判定を止めません。
`verify-readme` の `warnings` で該当行を、`summarize-publication` の `totals.warnings` で件数を確認できます。

[設計](docs/architecture.md) · [検証方法](docs/verification.md) ·
[評価結果と開発の記録](docs/evaluation-history.md) · [目指す品質](vision.md)

### 入力名で止まった場合

`generate` の結果に `unsafe_names` がある場合、除外した入力の件数を `java`、`directory` などの
種類ごとに確認できます。名前自体は記録しません。原因が重なるときは次の順で一つだけ数えます。

| キー | 判定 |
| --- | --- |
| `credential_marker` | 認証情報に似たパターン |
| `token_marker` | token を含む名前 |
| `characters` | 許可していない文字または先頭文字 |
| `path_limit` | パス長の上限超過 |
| `long_sequence` | 英数字などが48文字以上連続 |

`src/test/data` 直下のテスト用 CSV で単語間の半角空白を許容できる場合は、
空白を詰めた名前を使って原因を分類します。たとえば `api key.csv` は `credential_marker` に数えます。
パス長は元のパスで判定します。

長い Java の型名は、語の構成とファイル内の型宣言を照合して採用できる場合があります。
テストデータの名前が[限定した条件](docs/architecture.md#信頼境界と運用)を満たす場合は、
中を調べずに `evidence.json` の `excluded_inputs` に記録し、`unsafe_names` の件数から除きます。
解析対象が変わるため、更新時は元のソースから再解析し、取得記録も照合し直してください。

検出件数は秘密情報の件数を意味しません。検査で除外したディレクトリの中は調べません。
件数に応じて公開判定が緩和されることはありません。

### バッチの説明を外部ツールで利用する

本番クラスの Javadoc に「ジョブ名」と「機能概要」があれば、
[Evidence Store の java_jobs](docs/evidence-store.md#バッチの業務名と機能概要)
から該当する業務名と説明、出典行を参照できます。
取得件数は静的 README の主要機能の選定枠に依存しません。
項目がない場合と、抽出条件を満たさない場合は省略されます。

v0.5.1 では、主要機能に Javadoc のジョブ名があるクラスや公開契約を優先します。
インターフェースを含むモジュールの補助的な main や、複数のモジュールに現れる同名の
main が公開型を押し出しにくくなりました。実行入口自体は根拠データに残ります。
