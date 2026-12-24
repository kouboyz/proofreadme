# `survey`

## 主要技術

![Java](badges/java.svg)
![Spring Batch](badges/spring-batch.svg)

## 概要

Job の Bean 宣言メソッド `publishCensus` と Step の Bean 宣言メソッド `redactNames` を定義しています。

## 主要機能

- Job の Bean 宣言メソッド `publishCensus`
- Step の Bean 宣言メソッド `redactNames`
- 公開レコード `census.Response`
- 公開インターフェース `census.SummaryWriter`
- 公開インターフェース `census.SurveyReader`

## ディレクトリ

- `src/` 配下の `District.java`

## アーキテクチャ

モジュール間の依存・参照は未確認です。

## ビルド

成果物を伴うビルド手順は未確認です。

## テスト

テストの実行実績は未確認です。
