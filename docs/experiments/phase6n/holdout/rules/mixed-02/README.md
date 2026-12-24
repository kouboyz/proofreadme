# `mixed-02`

## 主要技術

![Java](badges/java.svg)
![Spring MVC](badges/spring-mvc.svg)
![Spring Batch](badges/spring-batch.svg)

## 概要

`GET /prices/{sku}` と `GET /prices/{sku}/currency` の HTTP マッピングを宣言しています。

## 主要機能

- `reader` の HTTP マッピング `GET /prices/{sku}`
- `reader` の HTTP マッピング `GET /prices/{sku}/currency`
- `reader` の HTTP マッピング `GET /prices/{sku}/history`
- `reader` の HTTP マッピング `GET /prices/{sku}/limits`
- `refresh` の Job `rebuildQuotes`

## ディレクトリ

- `contracts/` 配下の `Price.java`
- `reader/` 配下の `Quotes.java`
- `refresh/` 配下の `PriceFlow.java`

## アーキテクチャ

モジュール間の依存・参照は未確認です。

## ビルド

成果物を伴うビルド手順は未確認です。

## テスト

テストの実行実績は未確認です。
