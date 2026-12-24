# Spring Batch の固定サンプルで入力・変換・出力を確かめる

[固定アーカイブ一覧](../fixtures/oss/pins.json)の `batch` 1件を使い、Spring 公式の
[完成版](https://github.com/spring-guides/gs-batch-processing/tree/03103917548789dd6837fefed9362fa9f6dc0e4c/complete)
を読み取り専用で解析しました。同じ入力から、標準の7項目と
[手元の書式](../fixtures/phase7/batch/template.md)の3項目を固定ルールで描画しました。
どちらも推論は0回です。

## 生成した README の比較

[Phase 6h の標準版](experiments/phase6h/batch/README.md)と今回の標準版は、
先頭の論理名を `batch` から `local` にそろえると全文が一致しました。概要の抜粋です。

```md
## 概要

Job の Bean 宣言メソッド `importUserJob` と Step の Bean 宣言メソッド `step1` を定義しています。
```

拡張後の書式では、次の3欄に同じ Step の設定が入りました。表題は書式に含まれる手書き部分です。
表示のため、長い行は折り返しています。

```md
# 氏名の取り込み

## 入力

Step の Bean 宣言メソッド `step1` の Reader は
`sample-data.csv` から `firstName, lastName` を読み取る設定です。チャンクサイズは3です。

## 変換

Step の Bean 宣言メソッド `step1` の Processor は `firstName`, `lastName` を大文字に変換します。

## 出力

Step の Bean 宣言メソッド `step1` の Writer は JDBC で
`people(first_name, last_name)` に INSERT する設定です。
```

## 根拠と保留した項目

[照合ツール](../tools/phase7_oss.py)で拡張した8件の値、宣言メソッド名、ファイルと行を確認しました。
再解析でも8件が一致し、Batch の未解決は0件でした。

| 件数 | 照合した設定 | 出典 |
| ---: | --- | --- |
| 1 | Job の開始 Step | [BatchConfiguration.java 50〜55行][job] |
| 4 | チャンクサイズと Reader、Processor、Writer の接続 | [同 58〜67行][step] |
| 1 | CSV のファイル名と2列 | [同 23〜31行][input] |
| 1 | 大文字化した2項目を戻り値に使用 | [同 34〜36行][bean]、[PersonItemProcessor.java 12〜22行][process] |
| 1 | INSERT のテーブルと2列 | [BatchConfiguration.java 39〜45行][output] |

[job]: https://github.com/spring-guides/gs-batch-processing/blob/03103917548789dd6837fefed9362fa9f6dc0e4c/complete/src/main/java/com/example/batchprocessing/BatchConfiguration.java#L50-L55
[step]: https://github.com/spring-guides/gs-batch-processing/blob/03103917548789dd6837fefed9362fa9f6dc0e4c/complete/src/main/java/com/example/batchprocessing/BatchConfiguration.java#L58-L67
[input]: https://github.com/spring-guides/gs-batch-processing/blob/03103917548789dd6837fefed9362fa9f6dc0e4c/complete/src/main/java/com/example/batchprocessing/BatchConfiguration.java#L23-L31
[bean]: https://github.com/spring-guides/gs-batch-processing/blob/03103917548789dd6837fefed9362fa9f6dc0e4c/complete/src/main/java/com/example/batchprocessing/BatchConfiguration.java#L34-L36
[process]: https://github.com/spring-guides/gs-batch-processing/blob/03103917548789dd6837fefed9362fa9f6dc0e4c/complete/src/main/java/com/example/batchprocessing/PersonItemProcessor.java#L12-L22
[output]: https://github.com/spring-guides/gs-batch-processing/blob/03103917548789dd6837fefed9362fa9f6dc0e4c/complete/src/main/java/com/example/batchprocessing/BatchConfiguration.java#L39-L45

外部親 POM のキャッシュを使わず、通常の解析には `unresolved_parent` が1件残りました。
標準版のアーキテクチャ・ビルド・テストは未確認です。対象を実行していないため、実行時名、
実際に登録された行や実行スケジュールは分かりません。独自書式はプレビューで、公開判定は行いません。
この1件の結果から他の構成での精度や AI の効果は判断できません。実モデルの変動・時間・トークン・料金は未測定です。

## 再現手順

開発環境の準備後、取得済みの `batch.tar.gz` を含むディレクトリを `archives` に指定します。
手元にない場合だけ、次の手順で固定した公開アーカイブ1件を新しい場所に取得します。

```sh
archives=$(mktemp -d)
curl -q --fail --proto '=https' --max-time 180 \
  --output "$archives/batch.tar.gz" \
  https://codeload.github.com/spring-guides/gs-batch-processing/tar.gz/03103917548789dd6837fefed9362fa9f6dc0e4c
```

ここからはオフラインです。保存済みの SHA-256 を照合して `complete/` だけを一時領域へ展開します。
展開したコードやビルドは実行しません。今回の2回の出力はバイト単位で一致しました。

```sh
export UV_OFFLINE=1
out=$(mktemp -d)
uv run python -m tools.phase7_oss --archives "$archives" > "$out/first.json"
uv run python -m tools.phase7_oss --archives "$archives" > "$out/second.json"
cmp "$out/first.json" "$out/second.json"
uv run pytest -q tests/test_phase7_oss.py tests/test_batch_flow.py
```

JSON の `standard` と `preview` が README 全文、`batch.facts` が出典付きの8件です。
`unresolved` と `batch.unresolved` で通常の解析と拡張部分の未解決を個別に確認できます。
アーカイブの欠落や不一致、期待した事実や出典との不一致、標準版の変更、3欄の欠落はエラーになります。
