# `mixed-03`

## 主要技術

![Java](badges/java.svg)
![Jakarta REST](badges/jakarta-rest.svg)
![Spring MVC](badges/spring-mvc.svg)

## 概要

`GET /books` と `GET /books/{isbn}` の HTTP マッピングを宣言しています。

## 主要機能

- `storefront` の HTTP マッピング `GET /books`
- `storefront` の HTTP マッピング `GET /books/{isbn}`
- `storefront` の HTTP マッピング `GET /books/{isbn}/authors`
- `storefront` の HTTP マッピング `GET /orders/{id}`
- `storefront` の HTTP マッピング `POST /orders`

## ディレクトリ

- `checkout/` 配下の `Basket.java`
- `storefront/` 配下の `Catalog.java`
- `warehouse/` 配下の `Returns.java`

## アーキテクチャ

モジュール間の依存・参照は未確認です。

## ビルド

成果物を伴うビルド手順は未確認です。

## テスト

テストの実行実績は未確認です。
