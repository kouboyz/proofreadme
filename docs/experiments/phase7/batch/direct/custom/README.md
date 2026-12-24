# 利用案内

## 概要

Step の Bean 宣言メソッド `importNames` では、`sample-data.csv` から `firstName, lastName`
を読み取ります。チャンクサイズは3です。`firstName, lastName` を大文字に変換します。JDBC
の INSERT で `people(first_name, last_name)` に登録します。

## 主要機能

- Job の Bean 宣言メソッド `load` があります。
- Step の Bean 宣言メソッド `importNames` があります。
- 公開クラス `sample.Capitalize` を宣言しています。
- 公開レコード `sample.Name` を宣言しています。

## 入力

`sample-data.csv` から `firstName, lastName` を読み取ります。チャンクサイズは3です。

## 変換

`firstName, lastName` を大文字に変換します。

## 出力

JDBC の INSERT で `people(first_name, last_name)` に登録します。

## 登録先テーブル

JDBC の INSERT で `people(first_name, last_name)` に登録します。

## 運用時刻

未確認

## 構成

モジュール間の依存・参照は未確認です。
