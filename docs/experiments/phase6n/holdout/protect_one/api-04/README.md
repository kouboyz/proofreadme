# `api-04`

## 主要技術

![Java](badges/java.svg)
![Spring MVC](badges/spring-mvc.svg)

## 概要

`GET /results/{id}` と `PATCH /results/{id}/visibility` の HTTP マッピングを宣言しています。

## 主要機能

- HTTP マッピング `GET /results/{id}`
- HTTP マッピング `PATCH /results/{id}/visibility`
- HTTP マッピング `POST /attempts`
- HTTP マッピング `POST /attempts/{id}/submit`
- HTTP マッピング `POST /results/{id}/appeals`

## ディレクトリ

- `src/` 配下の `Attempts.java`

## アーキテクチャ

モジュール間の依存・参照は未確認です。

## ビルド

成果物を伴うビルド手順は未確認です。

## テスト

テストの実行実績は未確認です。
