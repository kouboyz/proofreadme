# `mixed-04`

## 主要技術

![Java](badges/java.svg)
![Jakarta REST](badges/jakarta-rest.svg)
![Spring MVC](badges/spring-mvc.svg)
![Spring Batch](badges/spring-batch.svg)

## 概要

`field` に HTTP マッピング `POST /reports`、`publications`
に HTTP マッピング `GET /warnings` があります。

## 主要機能

- `field` の HTTP マッピング `POST /reports`
- `publications` の HTTP マッピング `GET /warnings`
- `refuge` の HTTP マッピング `GET /shelters/nearest`
- `printing` の Job の Bean 宣言メソッド `printBulletin`
- `districts` の公開レコード `storm.Region`

## ディレクトリ

- `districts/` 配下の `Region.java`
- `field/` 配下の `Reports.java`
- `formats/` 配下の `PageLayout.java`
- `printing/` 配下の `PrintPlan.java`
- `publications/` 配下の `Warnings.java`
- `refuge/` 配下の `Shelters.java`

## アーキテクチャ

モジュール間の依存・参照は未確認です。

## ビルド

成果物を伴うビルド手順は未確認です。

## テスト

テストの実行実績は未確認です。
