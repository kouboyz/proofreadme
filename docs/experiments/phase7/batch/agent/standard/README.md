# `local`

## 主要技術

![Java](badges/java.svg)
![Spring Batch](badges/spring-batch.svg)

## 概要

Step の Bean 宣言メソッド `importNames` では、`sample-data.csv` から `firstName, lastName`
を読み取ります。チャンクサイズは3です。`firstName, lastName` を大文字に変換します。JDBC
の INSERT で `people(first_name, last_name)` に登録します。

## 主要機能

- Job の Bean 宣言メソッド `load` があります。
- Step の Bean 宣言メソッド `importNames` があります。
- 公開クラス `sample.Capitalize` を宣言しています。
- 公開レコード `sample.Name` を宣言しています。

## ディレクトリ

- `Capitalize.java`
- `ImportConfig.java`
- `Name.java`

## アーキテクチャ

モジュール間の依存・参照は未確認です。

## ビルド

成果物を伴うビルド手順は未確認です。

## テスト

テストの実行実績は未確認です。
