# `api-02`

## 主要技術

![Java](badges/java.svg)
![Spring MVC](badges/spring-mvc.svg)

## 概要

`DELETE /drafts/{draft}` と `DELETE /editions/{edition}` の HTTP マッピングを宣言しています。

## 主要機能

- HTTP マッピング `PATCH /drafts/{draft}`
- HTTP マッピング `POST /drafts`
- HTTP マッピング `POST /drafts/{draft}/footnotes`
- HTTP マッピング `POST /editions`
- HTTP マッピング `POST /editions/{edition}/errata`

## ディレクトリ

- `src/` 配下の `Drafts.java`

## アーキテクチャ

モジュール間の依存・参照は未確認です。

## ビルド

成果物を伴うビルド手順は未確認です。

## テスト

テストの実行実績は未確認です。
