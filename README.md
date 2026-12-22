# Proofreadme

**Generate READMEs. Verify every claim.**

API、バッチ、ライブラリなど、約500のリポジトリに向けて、コードとCIの記録から短いREADMEを作り、掲載内容を自動で検査するプロジェクトです。リポジトリごとの原稿レビューを省き、根拠が足りないときは自動反映を見送ります。

**Phase 2の静的解析とEvidence Storeを実装しました。** Java／Mavenの合成プロジェクトから、モジュール、用途、依存宣言、静的参照、公開型、HTTPマッピング、Job・Step、CI記録を出典付きで保存できます。Phase 1の固定候補の評価も利用できます。実リポジトリでの精度、README生成、モデル連携、公開判定、GitHubへの反映は今後の検証・開発範囲です。

[開発ガイド](development.md) · [アーキテクチャ](docs/architecture.md) · [Evidence Store](docs/evidence-store.md) · [評価仕様](docs/evaluation.md) · [目指す品質](vision.md)

## 静的解析を試す

Python 3.13とuvを用意して、リポジトリのルートで実行します。依存関係の導入後はオフラインで動作します。JDK、Maven、モデル、APIキーは不要です。

```sh
uv sync --locked
uv run --offline python -m proofreadme analyze \
  --repo fixtures/analysis/reactor/source --repository ledger \
  --output reports/evidence.json
uv run --offline python -m proofreadme evaluate-analysis --output reports/analysis.json
```

`analyze` には解析対象のディレクトリだけを渡し、JSONはその外に保存します。`reports/evidence.json` の `facts` から `evidence_id` を引くと、宣言の場所と抽出器をたどれます。たとえば `api` と `batch` はどちらも `common` を参照し、Kafkaはテスト専用です。対象コードやビルドは実行しません。

`evaluate-analysis` は合成5件の正解50事実と比較します。49件が一致し、誤検出0件、見逃し1件です。既存の複合ケースにあるCSV出力は静的な宣言から確定できず、必須機能の網羅率は9/10です。この数値は合成データ上の結果です。

## Phase 1の固定候補を評価する

```sh
uv run --offline python -m proofreadme --output reports/evaluation.json
```

`reports/evaluation.json` の `cases` に候補ごとの誤記理由と欠落した機能、`by_kind` に種別ごとの集計、`overall` に全体の集計が入ります。固定11候補には意図的な誤例を含みます。評価器が期待どおりに検出したかは `uv run --offline pytest` で確認できます。

## どうやって品質を測るか

明細の取得API、明細を出力するジョブ、テスト用のPostgreSQLが同居するリポジトリを考えます。この3つが存在するだけでは、ジョブがそのDBに書き込むことや、毎晩実行されることは分かりません。

| 出力例 | 評価 |
| --- | --- |
| APIとジョブを、それぞれの根拠に沿って紹介した | 主要機能を2件とも掲載 |
| ジョブが毎晩PostgreSQLに書き込むと説明した | 実行時刻と書き込み先の根拠がない |
| 誤りを避けるためAPIだけを紹介した | 誤記は0件でも主要機能の網羅率は50% |

現在は[合成ケース](fixtures/evaluation)と手計算の期待結果で評価器をテストしています。後続フェーズでは固定ルールで生成したREADMEを比較基準にし、AIによる選定や要約を加えた際も、同じ入力で誤記と網羅率を別々に測ります。

## 生成するREADMEの7項目

| 項目 | 掲載の基準 |
| --- | --- |
| 主要技術 | 本番・ビルド用途から選び、Shields形式のバッジで表示。外部通信を避ける場合は事前生成したSVGを使用 |
| 概要 | 確認できた対象と提供機能を1〜2文で説明 |
| 主要機能 | API操作、Job、公開型などから代表的なものを最大5件選定。少数なら全件掲載 |
| ディレクトリ | Git管理下の主要パスを上位1〜2階層に絞って表示 |
| アーキテクチャ | 根拠のある関係だけを作図。依存方向と関係の種類を短い文章でも説明 |
| ビルド | 確認済みの作業場所、実行環境、コマンドを記載 |
| テスト | 実行を確認した手順を記載。成功扱いでも実行0件なら未確認 |

## 生成から反映までの設計

1. コミットを固定し、モジュールごとにコード、ビルド定義、CI結果を解析します。
2. 事実と関係を出典付きで記録します。必要に応じてAIが主要機能の候補を選びます。
3. 選択を照合し、共通テンプレートで描画します。図の矢印やコマンドは検証済みデータから組み立てます。
4. 根拠、構文、機密情報、変更範囲を検査し、[公開判定](docs/publication-policy.md) に従って完全版、部分版、不合格に分けます。
5. 完全版だけを反映候補とし、最新コミットとブランチ保護を再確認します。手書き部分は保持します。

[開発ガイド](development.md)に、テスト、静的検査、レポートの再現性を確認する手順をまとめています。
