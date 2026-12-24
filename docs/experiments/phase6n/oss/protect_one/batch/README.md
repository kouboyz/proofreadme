# `batch`

## 主要技術

![Java](badges/java.svg)
![Maven](badges/maven.svg)
![Spring Batch](badges/spring-batch.svg)

## 概要

Job の Bean 宣言メソッド `importUserJob` と Step の Bean 宣言メソッド `step1` を定義しています。

## 主要機能

- Job の Bean 宣言メソッド `importUserJob`
- 公開クラス `com.example.batchprocessing.BatchProcessingApplication`
- 公開クラス `com.example.batchprocessing.JobCompletionNotificationListener`
- 公開レコード `com.example.batchprocessing.Person`
- 公開クラス `com.example.batchprocessing.PersonItemProcessor`

## ディレクトリ

- `pom.xml`
- `src/` 配下の `BatchConfiguration.java`

## アーキテクチャ

モジュール間の依存・参照は未確認です。

## ビルド

成果物を伴うビルド手順は未確認です。

## テスト

テストの実行実績は未確認です。
