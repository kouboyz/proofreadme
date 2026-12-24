# 1リポジトリのREADMEを3方式で比較する

**合成Batchの入力・変換・出力・チャンクサイズは、書式を指定した固定版だけで4項目すべてを確認できました。**
同じ4項目を標準の概要にまとめることも、模擬応答で確認しました。
実モデルが同じ内容を選べるか、読者がより速く理解できるかは未測定です。

## 同じBatchを初めて読むとき

| 確認事項 | 旧来の標準固定版 | 拡張後の固定版と独自書式 | 模擬AIの標準版 |
| --- | --- | --- | --- |
| 掲載例 | [README全文][old] | [README全文][fixed] | [README全文][direct] |
| 手掛かり | Jobの `load` とStepの `importNames` | 入力・変換・出力の3見出し | 概要に3工程を記載 |
| 入力 | 掲載なし | `sample-data.csv` の2列 | 同じ2列 |
| 変換 | 掲載なし | `firstName` と `lastName` を大文字化 | 同じ2項目 |
| 出力 | 掲載なし | `people(first_name, last_name)` に INSERT | 同じテーブルと操作 |
| チャンクサイズ | 掲載なし | 3 | 3 |
| 未確認 | ビルドなど3欄 | 登録先の別名、運用時刻、構成 | ビルドなど3欄 |
| 扱い | 標準生成、公開判定未実施 | プレビュー | プレビュー |

[old]: experiments/phase7/batch/fixed/standard/README.md
[fixed]: experiments/phase7/batch/fixed/custom/README.md
[direct]: experiments/phase7/batch/direct/standard/README.md

[Jobの開始と配線](../fixtures/phase7/batch/source/ImportConfig.java#L19-L28)を起点に、
[ReaderのCSVと列](../fixtures/phase7/batch/source/ImportConfig.java#L31-L35)、
[Processorの戻り値](../fixtures/phase7/batch/source/Capitalize.java#L7-L11)、
[WriterのINSERT](../fixtures/phase7/batch/source/ImportConfig.java#L43-L47)を照合しました。
旧来の標準では配線を主要機能の選定対象に加えていないので、4項目は掲載漏れとして残ります。
固定版と模擬AIの[独自書式](experiments/phase7/batch/direct/custom/README.md)は同じ根拠を使います。
模擬AIでは「登録先テーブル」にも説明が入ります。同じ出力先を再掲しても加点は1回です。
[会話の標準版](experiments/phase7/batch/agent/standard/README.md)と
[独自書式版](experiments/phase7/batch/agent/custom/README.md)にも同じ条件を適用しました。

## 30条件の結果

[合成5件の正解](../fixtures/phase7/expected.json)で、予約APIの主要機能5件、Batchの4件、
ライブラリ1件、複合2件の合計12件を採点しました。テスト専用の宣言しかない例の正解は0件です。
未確認の欄を正解に含めません。[比較JSON](experiments/phase7/comparison.json)に全条件を保存しています。

| 方式 | 書式 | 完了 | 掲載 | 解析漏れ | 掲載漏れ | 未確認欄 | 模擬接続 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 固定 | 標準 | 5/5 | 4/12 | 1 | 7 | 17 | 0 |
| 固定 | 独自 | 5/5 | 8/12 | 1 | 3 | 28 | 0 |
| 直接接続 | 標準 | 5/5 | 11/12 | 1 | 0 | 17 | 5 |
| 直接接続 | 独自 | 5/5 | 11/12 | 1 | 0 | 27 | 5 |
| 会話 | 標準 | 5/5 | 11/12 | 1 | 0 | 17 | 0 |
| 会話 | 独自 | 5/5 | 11/12 | 1 | 0 | 27 | 0 |

- 全条件で同じ入力ごとのスナップショットと根拠を照合しました。対象の記述の誤りは0件、
  出典をたどれない掲載は0件です。採点範囲外の説明や読みやすさは評価していません。
- 固定版では[予約の作成・変更・確定](../fixtures/benchmark/analysis/api-many/source/src/main/java/booking/Reservations.java#L8-L14)
  が5枠から漏れました。直接接続と会話には、5機能が入る番号を人が指定した
  [同じ模擬応答](../fixtures/phase7/responses.json)を使いました。差分の3件はその指定によるものです。
- 全方式で[複合のCSV出力](../fixtures/evaluation/mixed/source/batch/src/main/java/batch/EntryWriter.java#L7-L9)
  は解析漏れです。クラス名だけの掲載では得点になりません。書式ごとに欄数が異なるので、
  未確認欄の総数だけで方式の優劣は決められません。
- 再描画ではREADMEとローカルSVGが30/30件一致しました。実際の推論は0回です。
  直接接続の模擬呼び出しは選定と説明を合わせて10回、会話経由の追加呼び出しは0回です。
  再推論の変動・推論時間・トークン・料金は未測定です。実機での品質向上は判定できません。
- 2回のオフライン比較で30条件の処理時間の合計は約1.06秒、1.01秒でした。
  初回描画、再描画、採点とファイル操作を含みます。再現用JSONには時間を入れません。

## 反例と公開判定

入力の出典を出力先に使った案は `wrong_evidence`、午前2時の追加は `unsupported_text` で見送りました。
書式変更と古い応答は描画前に拒否し、不正なモデル選定は3回で固定版に戻りました。
入力を欠いた対照では処理失敗を記録しました。これらの6反例は正常な30条件から分けています。
[故障を入れた検査](../tests/test_phase7_score.py)では、否定文、別Stepの割当、追跡不能も検出します。

公開判定v0の固定12件、異常入力、全17,496通りの検査を維持しました。
今回の30条件には公開判定を適用していません。標準の検証と照合できないプレビューを完全版に数えません。
[固定OSSでの補足確認](phase7-batch.md)と[再現手順](../development.md#phase-7gの再現手順)も参照してください。
