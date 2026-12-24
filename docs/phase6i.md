# Phase 6i　安全検査の過剰検出改善

**固定OSSで `unsafe_name` は35件から0件になり、代表宣言の抽出は11/13件から12/13件に増えました。**
主要機能への掲載は5/13件から4/13件に減りました。35件を解析目録に戻した結果と、
掲載候補の増加が既存の5枠に及ぼした影響を分けて評価しました。
掲載事実の誤記は0/37件、未測定0件です。公開判定は5件ともREJECTです。

[変更前の比較JSON](experiments/phase6h/comparison.json) ·
[変更後の比較JSON](experiments/phase6i/comparison.json) ·
[計測値](experiments/phase6i/metrics.json) · [再現手順](../development.md#phase-6iの再現手順)

## 何を変更したか

従来はファイル名の部分一致だけで走査を止めていたため、宣言と照合する機会がありませんでした。
今回の[安全検査](architecture.md#javaファイル名と型宣言の安全検査)では、
字句解析の用語や型の役割を含む綴りを絞り込み、同名のトップレベル型宣言を構文木で確認します。
認証情報らしい値や判定が難しい値は保留し、親パスと文字列リテラルには従来の検査を適用します。
検査に通ったファイルでも、本文から読み取る各値に別途検査が必要です。

| 見本 | 旧 `token` | 旧48文字以上 | `unsafe_name` 前 → 後 | 目録 前 → 後 | 停止理由 前 → 後 |
| --- | ---: | ---: | ---: | ---: | --- |
| [REST](experiments/phase6i/rest/README.md) | 0 | 0 | 0 → 0 | 6 → 6 | extraction_gap → extraction_gap |
| [Batch](experiments/phase6i/batch/README.md) | 0 | 0 | 0 → 0 | 8 → 8 | extraction_gap → extraction_gap |
| [JSON-java](experiments/phase6i/json/README.md) | 6 | 0 | 6 → 0 | 83 → 89 | unsafe_input → extraction_gap |
| [jsoup](experiments/phase6i/jsoup/README.md) | 9 | 0 | 9 → 0 | 208 → 217 | unsafe_input → extraction_gap |
| [Guava](experiments/phase6i/guava/README.md) | 8 | 12 | 20 → 0 | 3,187 → 3,207 | unsafe_input → extraction_gap |
| **合計** | 23 | 12 | **35 → 0** | 3,492 → 3,527 | unsafe_input 3件 → 0件 |

[分類](evaluation.md#phase-6iの安全検査)では対象パスや候補文字列を列挙せず、件数だけを記録しました。
2分類とも変更後の保留は0件です。全35件で同名の型宣言が確認できました。
目録にはテスト用と解析対象外のAndroid Javaも含みます。
固定OSS全体に対する秘密値の正解一覧はないため、機密情報の見逃しと誤検出の総数は未測定です。

## 抽出と掲載の差

| 対象 | 代表宣言の抽出 前 → 後 | 主要機能への掲載 前 → 後 | 誤記 / 照合した掲載事実 前 → 後 | 未測定 前 → 後 |
| --- | ---: | ---: | ---: | ---: |
| REST | 1/1 → 1/1 | 1/1 → 1/1 | 0/3 → 0/3 | 0 → 0 |
| Batch | 2/2 → 2/2 | 2/2 → 2/2 | 0/6 → 0/6 | 0 → 0 |
| JSON-java | 2/3 → 3/3 | 1/3 → 0/3 | 0/6 → 0/6 | 0 → 0 |
| jsoup | 3/3 → 3/3 | 1/3 → 1/3 | 0/6 → 0/6 | 0 → 0 |
| Guava | 3/4 → 3/4 | 0/4 → 0/4 | 0/16 → 0/16 | 0 → 0 |
| **合計** | **11/13 → 12/13** | **5/13 → 4/13** | **0/37 → 0/37** | **0 → 0** |

JSON-javaの[代表宣言](../fixtures/oss/features.json)である
[`JSONTokener` の19行目](https://github.com/stleary/JSON-java/blob/d7dd3e85a89dd5542f9017486d48dc50ef48ed45/src/main/java/org/json/JSONTokener.java#L19)
を抽出できました。公開型の候補は従来通り同一モジュール内で完全修飾名の順に並びます。
[変更前](experiments/phase6h/json/README.md)の第5項 `JSONArray` の前に、
[`HTTPTokener` の13行目](https://github.com/stleary/JSON-java/blob/d7dd3e85a89dd5542f9017486d48dc50ef48ed45/src/main/java/org/json/HTTPTokener.java#L13)
が入りました。[変更後](experiments/phase6i/json/README.md)の5枠には
`JSONArray`、`JSONObject`、`JSONTokener` の3件とも入りません。
残り36件の事実ID、出典ファイルと行、掲載欄は一致しました。ほか4件の本文と全バッジも同一です。

全体で未抽出は2件から1件、抽出後の選定漏れは6件から8件になりました。
残る未抽出はGuavaの `Preconditions` です。掲載枠の拡大やAIによる選定改善は行っていません。

## 公開を停止した理由

変更前後とも **COMPLETE 0件、PARTIAL 0件、REJECT 5件** です。
変更後は5件すべてでMarkdownと必要な図の構文検査を通過し、再解析でも未解決が残りました。
以下は変更後の内訳です。

- RESTとBatchには外部親POMの `unresolved_parent` が各1件残ります。
- JSON-javaには `profiles_not_evaluated` が1件あります。
- jsoupには `profiles_not_evaluated` 1件、`unresolved_dependency` 2件、
  `unresolved_management` 1件があります。
- Guavaの `ambiguous_import` は310件から317件に増えました。参照先を確定できない7件も保留しました。
  ほかに `invalid_java` 7件、`profiles_not_evaluated` 4件、`unresolved_dependency` 3件、
  `unresolved_java_version` 4件、`unresolved_parent` 3件があります。

公開条件v0を維持し、実行証明はありません。保存したREADMEは検査用の見本です。
外部親POMの解決、対象の実行、モデル呼び出し、対象リポジトリへの書き込みは行っていません。

## 安全性の合成評価

[合成テスト](../tests/test_java_safety.py)で同名の型宣言を持つ入力を比較しました。
従来の検査は下記の通常名6件をすべて除外していました。

| 手書きの対照群 | 変更後の判定 | 誤り |
| --- | --- | ---: |
| 通常の型名6件 | ストア、概要、主要機能、ディレクトリ、構文検査、模擬モデルで確認 | 誤検出 0/6 |
| 機密相当の合成名13件 | 目録に残さずモデル・構文検査の前で停止 | 見逃し 0/13 |
| 認証・値を示唆する名前など15件 | すべて保留 | 誤許可 0/15 |

初回は51テスト中18件が失敗しました。旧実装では、長い数値をCIの件数や終了コードに置くとストアに残り、
検査済みストアとは別に選定候補を差し替えるとモデルへの要求に入りました。両経路の検査を追加しました。

[出力と外部境界](verification.md#phase-6iの機密情報の検査)では、HTTP経路・Batch名、
未使用の文字列、コメント、監査記録やREADME・SVGの改変を調べました。
合成した機密候補が生成物、ストア、CLIの標準出力・標準エラー、ログ、検証報告、
模擬モデルや外部構文検査への引数に現れないことを確認しました。
通常の識別子と同じ綴り・構文を持つ秘密値を完全に区別できる保証はありません。

## 比較条件と回帰確認

比較元は最新mainから分岐した時点の `72d940ca06bf69d78803dc2c7857181edbe54819` です。
[アーカイブのSHA・範囲](../fixtures/oss/pins.json)、代表宣言13件、採点規則、
主要機能5件・概要2件の上限と固定選定を維持しました。
変更前と変更後を同じローカルアーカイブで各2回評価し、両版とも5件すべてを採点できました。
版ごとの繰り返しで計測値以外のファイルがバイト単位で一致しました。

セキュリティ、静的解析と互換性、評価の独立性について別々にレビューを依頼しました。
役割名を付けた16進列や反復列、重複宣言、読めない同名型の本番・テスト判定を
合成例で再現して修正しました。保留したファイルの公開型も競合の確認に使い、競合が変われば
スナップショットに反映します。比較テストでは、検査の実行回数と、変更のない36件の出典も確認します。
長いパッケージ名を多数の公開型と連結してメモリを消費する例も再現し、
完全修飾名の512文字上限を連結前に確認するようにしました。3観点すべてで再レビューを受け、
指摘の解消を確認しました。

[開発ガイドの手順](../development.md#phase-6iの再現手順)で全1,068テストと
Ruffの検査・整形確認が通りました。Phase 1〜3.5の繰り返し・再採点と固定基準、
Phase 4・5cの保存済み選定750件の再生・再採点、5bの保存物の再検証、5dの部分版10件が一致しました。
合成README 765件のMarkdown検査で指摘はありませんでした。
実構文検査を有効にしたPhase 6a・6c・6e・6f・6h・6iのテスト253件が合格し、
6bの変異検出は対策前11/18件、対策後18/18件で固定記録と一致しました。
更新した文書7件と固定OSSの見本5件のMarkdown検査でも指摘はありませんでした。
