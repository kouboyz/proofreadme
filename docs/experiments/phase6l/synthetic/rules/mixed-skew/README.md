# `mixed-skew`

## 主要技術

![Java](badges/java.svg)
![Jakarta REST](badges/jakarta-rest.svg)
![Jakarta Batch](badges/jakarta-batch.svg)

## 概要

`GET /parcels` と `GET /parcels/{id}` の HTTP マッピングを宣言しています。

## 主要機能

- `api` の HTTP マッピング `GET /parcels`
- `api` の HTTP マッピング `GET /parcels/{id}`
- `api` の HTTP マッピング `GET /parcels/{id}/events`
- `api` の HTTP マッピング `GET /parcels/{id}/label`
- `api` の HTTP マッピング `GET /parcels/{id}/receipt`

## ディレクトリ

- `api/` 配下の `Parcels.java`
- `batch/src/` 配下の `dispatch.xml`
- `common/` 配下の `Parcel.java`

## アーキテクチャ

```mermaid
flowchart LR
    m0["api"] -->|"Java import"| m1["common"]
```

矢印は宣言元から参照先に向きます。実行時の呼び出しは未確認です。

- `api` から `common` への Java import

## ビルド

成果物を伴うビルド手順は未確認です。

## テスト

テストの実行実績は未確認です。
