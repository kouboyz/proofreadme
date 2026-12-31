# `demo-import`

## 主要技術

![Java](../reactor/badges/java.svg)
![Maven](../reactor/badges/maven.svg)

## 概要

公開クラス `demo.Converter` と 公開クラス `demo.CsvReader` を定義しています。

## 主要機能

- 公開クラス `demo.Converter`
- 公開クラス `demo.CsvReader`
- 公開クラス `demo.ImportMain`

## ディレクトリ

- `pom.xml`
- `src/` 配下の `Converter.java`

## アーキテクチャ

- 処理の入口は `demo.ImportMain.main` です。
  [`src/main/java/demo/ImportMain.java`](../../../fixtures/guidance/single/source/src/main/java/demo/ImportMain.java#L4)
- `demo.ImportMain.main` が `demo.CsvReader.read` を呼び出します。
- `demo.ImportMain.main` が `demo.Converter.convert` を呼び出します。
- `demo.CsvReader.read` の戻り値を `demo.Converter.convert` の第 1 引数に渡します。

## ビルド

- Maven の設定は [`pom.xml`](../../../fixtures/guidance/single/source/pom.xml) にあります。
- パッケージ形式は `JAR` です。 [`pom.xml`](../../../fixtures/guidance/single/source/pom.xml#L6)
- Java のコンパイル対象は `17` です。 [`pom.xml`](../../../fixtures/guidance/single/source/pom.xml#L8)

成果物を伴うビルド手順は未確認です。

## テスト

- [`src/test/java/demo/ImportTest.java`](../../../fixtures/guidance/single/source/src/test/java/demo/ImportTest.java#L6)
  に JUnit Jupiter のテスト `trimsInput` があります。
- [`pom.xml`](../../../fixtures/guidance/single/source/pom.xml) のテスト用依存に `org.junit.jupiter:junit-jupiter:5.11.0`
  が宣言されています。

テストの実行実績は未確認です。
