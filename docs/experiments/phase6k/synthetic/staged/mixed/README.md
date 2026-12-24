# `mixed`

## 主要技術

![Java](badges/java.svg)
![Jakarta REST](badges/jakarta-rest.svg)
![Maven](badges/maven.svg)

## 概要

`api` に HTTP マッピング `GET /entries/{id}`、`batch` に公開クラス `batch.EntryWriter` があります。

## 主要機能

- `api` の HTTP マッピング `GET /entries/{id}`
- `batch` の公開クラス `batch.EntryWriter`
- `common` の公開レコード `common.Entry`

## ディレクトリ

- `api/` 配下の `EntryApi.java`
- `batch/` 配下の `EntryWriter.java`
- `common/` 配下の `Entry.java`

## アーキテクチャ

```mermaid
flowchart LR
    m0["api"] -->|"Java import"| m2["common"]
    m1["batch"] -->|"Java import"| m2["common"]
```

矢印は宣言元から参照先に向きます。実行時の呼び出しは未確認です。

- `api` から `common` への Java import
- `batch` から `common` への Java import

## ビルド

CI は `api` で `mvn -B package` を実行しました（終了コード0）。
成果物は `target/api.jar` です。実行環境は未確認です。

## テスト

テストの実行実績は未確認です。
