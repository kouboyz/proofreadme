# `demo-import`

## 主要技術

![Java](../reactor/badges/java.svg)
![Maven](../reactor/badges/maven.svg)

Java（実装言語）、Maven（ビルドと依存管理）。

## 概要

公開クラス `demo.Converter` と 公開クラス `demo.CsvReader` を定義しています。

## 主要機能

- 公開クラス `demo.Converter`
- 公開クラス `demo.CsvReader`
- 公開クラス `demo.ImportMain`

## ディレクトリ

```text
./
├── pom.xml
└── src/main/java/demo/
    └── Converter.java
```

## アーキテクチャ

```mermaid
flowchart LR
    m["pom.xml"] -->|Maven packaging| j["JAR"]
```

Maven のパッケージ形式は JAR です。実行は未確認です。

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
