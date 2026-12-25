# Proofreadme

**Java のリポジトリから、記述の根拠をたどれる日本語の README を作ります。**

どんな API があるか、バッチは何を読み書きするか、どのモジュールから読めばよいか。
Proofreadme は Java のソースや Maven の設定を静的に解析し、
初めてそのリポジトリを開く人に向けて、主要な機能と構成をまとめます。

ローカルのリポジトリを1件ずつ読み取ります。標準生成にはネットワークも AI も必要ありません。
対象のコードやビルドを実行せず、手書きの README も変更しません。

[生成例を見比べる](#目的別の生成例) · [書式を指定する](#手元の書式を使う) ·
[AI を使う](#aiの使い方) · [アーキテクチャ](#proofreadme-のアーキテクチャ) ·
[出典を調べる](#出典と未確認の項目を調べる) · [開発方針](#開発方針)

## まず試す

POSIX 環境で Python 3.13 と uv を用意し、Proofreadme のルートで一度だけインストールします。

```sh
uv tool install .
```

README を作りたいリポジトリに移動して実行します。対象に設定ファイルを置く必要はありません。

```sh
proofreadme generate
```

標準出力の JSON にある `readme` のパスを開くと、生成した README を読めます。
既定の保存先は一時ディレクトリです。出力を残すには、対象の外に新しく作るディレクトリを
`--output-dir` で指定します。

```sh
# Proofreadme のルートから、同梱のサンプルで試す
proofreadme generate --repo fixtures/analysis/reactor/source \
  --output-dir ./reactor-out
```

この例では、`reactor-out/README.md` の主要機能に `GET /accounts/{id}` と
Job `reconcileAccounts` が載ります。
生成した図からは、`api` と `batch` がどちらも `common` を参照することが分かります。
矢印は Maven の依存宣言と Java の import を示し、実行時の呼び出しは未確認です。

```mermaid
flowchart LR
    m0["api"] -->|"Maven 依存 (compile) / Java import"| m2["common"]
    m1["batch"] -->|"Maven 依存 (compile) / Java import"| m2["common"]
```

同じプロジェクトの [pom.xml](fixtures/analysis/reactor/source/api/pom.xml#L19-L24) には
Kafka も登場しますが、テスト専用の依存なので主要技術のバッジには含めません。

## 目的別の生成例

標準の README には、主要技術、概要、主要機能、ディレクトリ、アーキテクチャ、ビルド、テストの
7項目があります。主要機能は最大5件に絞ります。技術名はローカルの SVG バッジで、
モジュール間の関係は Mermaid の図と文章で示します。

以下は合成リポジトリで作った例です。書式を指定すると、バッチの入出力なども掲載できます。

| リポジトリの例 | README で分かること |
| --- | --- |
| [REST API][api] | `GET /entries` と `GET /entries/{id}` の HTTP マッピング |
| [Spring Batch][fixed-custom] | CSV の入力列、値の変換、データベースの登録先 |
| [ライブラリ][library] | 公開レコード `money.Money` と定義元の `Money.java` |
| [複数モジュール][reactor] | 共通モジュールへの依存、合成 CI 記録にあるビルドとテストの実績 |
| [テスト用の宣言のみ][sparse] | 本番の技術や機能を特定できない欄は「未確認」 |

[api]: docs/experiments/phase6n/synthetic/rules/api/README.md
[library]: docs/experiments/phase6n/synthetic/rules/library/README.md
[reactor]: docs/examples/reactor/README.md
[sparse]: docs/experiments/phase6n/synthetic/rules/sparse/README.md

### 同じバッチを6通りで見比べる

[氏名を取り込むバッチ](fixtures/phase7/batch/source) を使い、3つの生成方法と
2つの書式を組み合わせました。表のリンクから README の全文を読めます。
CLI から AI に依頼する例と会話中のエージェントに依頼する例には、同じ模擬応答を使っています。

| 生成方法 | 標準の7項目 | [独自の書式](fixtures/phase7/outline.md) |
| --- | --- | --- |
| 固定ルール | [Job と Step の宣言][fixed-std] | [入力・変換・出力を別々の欄に掲載][fixed-custom] |
| CLI から AI に依頼 | [処理の流れを概要に掲載][direct-std] | [登録先テーブルの欄も補完][direct-custom] |
| 会話中のエージェントに依頼 | [概要と主要機能を文章で紹介][agent-std] | [工程別の説明と未確認の運用時刻][agent-custom] |

[fixed-std]: docs/experiments/phase7/batch/fixed/standard/README.md
[fixed-custom]: docs/experiments/phase7/batch/fixed/custom/README.md
[direct-std]: docs/experiments/phase7/batch/direct/standard/README.md
[direct-custom]: docs/experiments/phase7/batch/direct/custom/README.md
[agent-std]: docs/experiments/phase7/batch/agent/standard/README.md
[agent-custom]: docs/experiments/phase7/batch/agent/custom/README.md

固定ルールでも、書式に「入力」「変換」「出力」を用意すると、
[同じ Step に結び付く設定][step]を次のように掲載できます。

```md
## 入力

Step の Bean 宣言メソッド `importNames` の Reader は `sample-data.csv`
から `firstName, lastName` を読み取る設定です。チャンクサイズは3です。

## 変換

Step の Bean 宣言メソッド `importNames` の Processor
は `firstName`, `lastName` を大文字に変換します。

## 出力

Step の Bean 宣言メソッド `importNames` の Writer は JDBC
で `people(first_name, last_name)` に INSERT する設定です。
```

[入力列][reader]、[大文字への変換][processor]、[登録先][writer]はソースで確認できます。
運用時刻は宣言から分からないため、書式に欄があっても「未確認」となります。

[step]: fixtures/phase7/batch/source/ImportConfig.java#L19-L28
[reader]: fixtures/phase7/batch/source/ImportConfig.java#L31-L35
[processor]: fixtures/phase7/batch/source/Capitalize.java#L7-L11
[writer]: fixtures/phase7/batch/source/ImportConfig.java#L43-L47

[Spring 公式サンプルでの生成例と出典](docs/phase7-batch.md) も確認できます。

## 手元の書式を使う

`--template` に Markdown ファイルを指定します。書式の登録や AI 接続は不要です。
Proofreadme のルートから、同梱の[3項目の書式](fixtures/phase7/batch/template.md)で
上の抜粋を再現できます。

```sh
proofreadme generate --repo fixtures/phase7/batch/source \
  --template fixtures/phase7/batch/template.md --output-dir ./batch-out
```

自分の書式では、対応する見出しを空欄にするか、任意の見出しの下に変数を単独行で置きます。
次の例では「概要」と「できること」を補い、「連絡先」の本文はそのまま残します。

```md
# チーム向け利用案内

## 概要

## できること

{{ features }}

## 連絡先

運用チームにお問い合わせください。
```

[使える見出しと変数](development.md#phase-7bの再現手順) ·
[Spring Batch の追加項目](development.md#phase-7dの再現手順)

## AIの使い方

### 普段のエージェントに依頼する

エージェントは `proofreadme agent prepare` で候補を取得し、利用を承認した会話の中で
主要機能と説明文を選びます。`proofreadme agent render` に選択結果を渡すと、
CLI が出典を照合して README のプレビューを作ります。別のモデルは呼び出しません。

```mermaid
sequenceDiagram
    actor User as 利用者
    participant Agent as Codex / Claude Code / Copilot
    participant CLI as Proofreadme CLI

    User->>Agent: README を作って
    Agent->>CLI: agent prepare
    CLI->>CLI: ソースを静的解析
    CLI-->>Agent: 機能候補・文案・根拠 ID
    Agent->>Agent: 掲載する機能と説明文を選ぶ
    Agent->>CLI: agent render に選択結果を渡す
    CLI->>CLI: 根拠を照合し、プレビューを生成
    CLI-->>Agent: 保存先・未確認項目・見送り理由
    Agent-->>User: プレビューと確認事項を報告
```

使うツールに合わせて[共通スキル](proofreadme/SKILL.md)を登録し、新しい会話で依頼します。

- **Codex** で `proofreadme agent install-skill codex` を実行後、
  `$proofreadme このリポジトリのREADMEを作って` と依頼します。
- **Claude Code** で `proofreadme agent install-skill claude` を実行後、
  `/proofreadme batch.md の書式を使って` と依頼します。
- **GitHub Copilot CLI** で `proofreadme agent install-skill copilot` を実行後、
  `proofreadme スキルを使ってREADMEを作って` と依頼します。

[登録せずに使う方法と、会話に渡す情報の確認手順](development.md#phase-7fの再現手順)もあります。

### CLI から直接依頼する

Ollama、Strata（OpenAI 互換）、OpenAI、Anthropic に対応しています。
[接続先と送信内容](development.md#phase-7cの再現手順)を確認し、利用を承認したモデルを
環境変数 `PROOFREADME_MODEL` に指定します。接続先によっては API キーも必要です。

```sh
proofreadme generate --ai
proofreadme generate --ai --template ~/Documents/batch.md
```

`--ai` を省略すると、接続設定があっても通信しません。
AI の説明案は、対象の欄・文面・根拠の組み合わせを照合できたものだけ採用します。
保存した案を使えば、[再推論せずに同じ README を作れます](development.md#phase-7eの再現手順)。

## Proofreadme のアーキテクチャ

Proofreadme は [静的解析](docs/architecture.md) で得た事実と関係を、出典と結び付けて
[Evidence Store](docs/evidence-store.md) に記録します。ここから README を生成し、
標準版の検証は別のコマンドで行います。

```mermaid
flowchart TB
    subgraph validation["標準版の検証と判定"]
        direction TB
        context["ソースと取得記録"] --> verify["verify-readme"]
        saved["保存した標準版"] -.->|任意| verify
        verify --> checks["再解析・出典の照合<br/>構文と安全性の検査"]
        checks --> policy["公開判定"]
        policy --> result["COMPLETE<br/>PARTIAL<br/>REJECT"]
    end

    subgraph generation["README の生成"]
        direction TB
        src["Java・Maven・CI 記録"] -->|静的解析| store
        store["Evidence Store<br/>事実・関係・出典"]
        store --> fixed["固定ルールで選定"]
        store -->|候補と文案| ai["指定した AI または<br/>会話中のエージェント"]
        ai -->|選定と説明案| review["根拠と照合"]
        fixed -->|標準書式| standard["標準版 README"]
        fixed -->|独自書式| preview["プレビュー"]
        review -->|標準・独自書式| preview
    end

    classDef action fill:#f3f5fa,stroke:#6d7e97,color:#23354a
    class src,context,fixed,ai,review,verify,checks,policy action
    classDef evidence fill:#e3f1fc,stroke:#4178a3,color:#173959
    classDef output fill:#e0f3eb,stroke:#308164,color:#164937
    classDef draft fill:#fff1d6,stroke:#b48232,color:#644411
    class store,result evidence
    class standard,saved output
    class preview draft
    style generation fill:transparent,stroke:#8996a5
    style validation fill:transparent,stroke:#8996a5
```

**生成**では、固定ルールと標準書式の組み合わせで標準版を作ります。
独自書式、AI への直接依頼、会話中のエージェント連携のいずれかを使うと、出力はプレビューになります。
提案された機能や説明は、元の根拠と照合してから掲載します。

**検証**では、`verify-readme` が元のソースを再解析し、管理側の取得記録と照合します。
`--from-dir` を指定すると、図の点線のように保存済みの標準版を検証します。
省略すると、標準版を生成してから検証します。
[検証結果](docs/verification.md) に基づく [公開判定](docs/publication-policy.md) で
`COMPLETE` になったものは、次の検証に進める候補です。GitHub への自動反映は行いません。

## 出典と未確認の項目を調べる

生成先には `README.md` と、掲載内容を調べるための記録が残ります。
たとえば最初のサンプルで `GET /accounts/{id}` の出典を知るには、`audit.json` の
`sections.features[0].evidence_id` と同じ ID を `evidence.json` の `evidence` から探します。
この ID から [Accounts.java の13行目][accounts]にある `find` メソッドを特定できます。

[accounts]: fixtures/analysis/reactor/source/api/src/main/java/demo/web/Accounts.java#L13

| 確認したいこと | 参照先 |
| --- | --- |
| どの宣言を掲載し、何を除外したか | [`audit.json` の読み方](docs/generation.md#監査記録の読み方) |
| ファイル、行、モジュール、用途 | [`evidence.json` の読み方](docs/evidence-store.md) |
| プレビューで使った Step と入出力の関係 | [`batch.json` の読み方](docs/evidence-store.md#phase-7dのbatch拡張) |

標準出力の `missing` は未確認の項目（独自書式では要確認の行番号）、
`unresolved` は解析で解決できなかった件数です。たとえば解析の未解決が0件でも、
CI の実行記録がなければビルドやテストの実績は未確認です。
[終了コードと保存先の注意点](development.md#phase-7aの再現手順)も参照してください。

## 開発方針

**CLI だけで README の生成から検証、差分の確認、更新まで完結できること**を目指します。
エージェントを使うと、会話の中で掲載する機能や説明文を選べます。
次は固定ルールでの掲載漏れを減らし、保存した README を手元で検証できる範囲を広げます。
手書き部分を保った差分更新と GitHub での自動 PR は[今後の開発計画](development.md#ロードマップ)に含まれます。

**評価駆動開発（Eval-Driven Development）** を採用しています。
最初に小さな正例と反例を作り、実装と独立した[正解データ](fixtures/evaluation)を用意します。
不具合を修正するときも、まず失敗を再現するテストを追加します。
変更前後で入力と掲載件数の上限をそろえ、**誤記と掲載漏れを別々に測ります**。

たとえば[固定ルールで評価した合成10件](docs/benchmark.md#固定ルールで何が落ちたか)では、
掲載した54件の事実に誤記はありませんでした。必須機能は30件中18件を掲載しました。
残る12件のうち1件は解析で見落とし、11件は候補にあっても選定から漏れました。

**メタモルフィックテスト（Metamorphic Testing）** では、入力変更の前後で出力を比べます。
たとえば HTTP パスを書き換えたら、概要と主要機能の2か所だけが変わることを確認します。

| 検証方法 | 確認すること |
| --- | --- |
| [プロパティベーステスト](tests/test_scoring.py) | 同じ事実を重複させても網羅率が上がらない |
| [メタモルフィックテスト](tests/test_metamorphic.py) | テスト専用の依存を加えても本番のバッジや依存図が変わらない |
| [ミューテーションテスト](docs/evaluation.md#phase-6bのミューテーションテスト) | 検証コードの条件を弱めたときにテストが失敗する |
| [故障注入](docs/verification.md#phase-6cの故障注入) | 生成した図の矢印を逆にすると検証器が拒否する |
| [公開判定の全数検査](tests/test_publication.py) | 有効な入力全17,496通りで独立した判定表と結果が一致する |

AI を使う場合も固定ルールを基準にし、失敗や未測定の項目を記録します。
[3方式の比較](docs/phase7-comparison.md)では、合成5件・2書式の全30条件で
再描画した README とバッジが一致しました。実モデルでの品質向上や費用は未測定です。

[開発ガイドとロードマップ](development.md) · [設計](docs/architecture.md) ·
[評価仕様](docs/evaluation.md) · [AI の選定実験と採用判断](docs/phase6n.md) ·
[目指す品質](vision.md)
