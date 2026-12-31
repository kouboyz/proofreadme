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

設定上の手順（実行未確認）

```sh
mvn package
```

## テスト

設定上の手順（実行未確認）

```sh
mvn test
```
