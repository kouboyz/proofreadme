# 利用案内

## 概要

Job の Bean 宣言メソッド `load` と Step の Bean 宣言メソッド `importNames` を定義しています。

## 主要機能

- Job の Bean 宣言メソッド `load`
- Step の Bean 宣言メソッド `importNames`
- 公開クラス `sample.Capitalize`
- 公開レコード `sample.Name`

## 入力

Step の Bean 宣言メソッド `importNames` の Reader は `sample-data.csv`
から `firstName, lastName` を読み取る設定です。チャンクサイズは3です。

## 変換

Step の Bean 宣言メソッド `importNames` の Processor
は `firstName`, `lastName` を大文字に変換します。

## 出力

Step の Bean 宣言メソッド `importNames` の Writer は JDBC
で `people(first_name, last_name)` に INSERT する設定です。

## 登録先テーブル

未確認

## 運用時刻

未確認

## 構成

モジュール間の依存・参照は未確認です。
