# `api-many`

## 主要技術

![Java](badges/java.svg)
![Jakarta REST](badges/jakarta-rest.svg)

## 概要

`DELETE /reservations/{id}` と
`DELETE /reservations/{id}/guests/{guestId}` の HTTP マッピングを宣言しています。

## 主要機能

- HTTP マッピング `DELETE /reservations/{id}`
- HTTP マッピング `DELETE /reservations/{id}/guests/{guestId}`
- HTTP マッピング `DELETE /reservations/{id}/notes/{noteId}`
- HTTP マッピング `GET /reservations`
- HTTP マッピング `GET /reservations/{id}`

## ディレクトリ

- `src/` 配下の `Reservations.java`

## アーキテクチャ

モジュール間の依存・参照は未確認です。

## ビルド

成果物を伴うビルド手順は未確認です。

## テスト

テストの実行実績は未確認です。
