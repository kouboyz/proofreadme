# `tickets`

## 主要技術

![Java](badges/java.svg)
![Jakarta REST](badges/jakarta-rest.svg)
![Jakarta Batch](badges/jakarta-batch.svg)

## 概要

`GET /tickets/{ref}` と `GET /tickets/{ref}/assignee` の HTTP マッピングを宣言しています。

## 主要機能

- `web` の HTTP マッピング `GET /tickets/{ref}`
- `web` の HTTP マッピング `GET /tickets/{ref}/assignee`
- `web` の HTTP マッピング `PATCH /tickets/{ref}/severity`
- `web` の HTTP マッピング `POST /tickets`
- `worker` の Job `ageTickets`

## ディレクトリ

- `contract/` 配下の `Ticket.java`
- `web/` 配下の `Intake.java`
- `worker/src/` 配下の `age.xml`

## アーキテクチャ

モジュール間の依存・参照は未確認です。

## ビルド

成果物を伴うビルド手順は未確認です。

## テスト

テストの実行実績は未確認です。
