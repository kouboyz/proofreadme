# `mixed-01`

## 主要技術

![Java](badges/java.svg)
![Jakarta REST](badges/jakarta-rest.svg)
![Jakarta Batch](badges/jakarta-batch.svg)

## 概要

`DELETE /classes/{classId}/students/{id}` と
`GET /classes/{classId}/students` の HTTP マッピングを宣言しています。

## 主要機能

- `portal` の HTTP マッピング `DELETE /classes/{classId}/students/{id}`
- `portal` の HTTP マッピング `GET /classes/{classId}/students`
- `portal` の HTTP マッピング `GET /classes/{classId}/students/{id}`
- `portal` の HTTP マッピング `POST /classes/{classId}/students`
- `portal` の HTTP マッピング `PUT /classes/{classId}/preferences`

## ディレクトリ

- `office/src/` 配下の `rooms.xml`
- `portal/` 配下の `Signups.java`
- `schema/` 配下の `Room.java`

## アーキテクチャ

モジュール間の依存・参照は未確認です。

## ビルド

成果物を伴うビルド手順は未確認です。

## テスト

テストの実行実績は未確認です。
