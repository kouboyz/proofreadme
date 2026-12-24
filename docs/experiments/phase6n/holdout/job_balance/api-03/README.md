# `api-03`

## 主要技術

![Java](badges/java.svg)
![Jakarta REST](badges/jakarta-rest.svg)

## 概要

`DELETE /parcels/{ref}/pickup` と `GET /parcels` の HTTP マッピングを宣言しています。

## 主要機能

- HTTP マッピング `DELETE /parcels/{ref}/pickup`
- HTTP マッピング `GET /parcels`
- HTTP マッピング `GET /parcels/{ref}/events`
- HTTP マッピング `GET /parcels/{ref}/label`
- HTTP マッピング `POST /parcels/{ref}/redirect`

## ディレクトリ

- `src/` 配下の `Parcels.java`

## アーキテクチャ

モジュール間の依存・参照は未確認です。

## ビルド

成果物を伴うビルド手順は未確認です。

## テスト

テストの実行実績は未確認です。
