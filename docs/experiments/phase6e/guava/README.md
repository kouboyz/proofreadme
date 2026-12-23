# `guava`

## 主要技術

![Java](badges/java.svg)
![Maven](badges/maven.svg)

## 概要

公開クラス `com.google.common.base.ExtraObjectsMethodsForWeb`
と 公開クラス `com.google.common.collect.EnumMultiset` を定義しています。

## 主要機能

- `guava-gwt` の公開クラス `com.google.common.base.ExtraObjectsMethodsForWeb`
- `guava-gwt` の公開クラス `com.google.common.collect.EnumMultiset`
- `guava-gwt` の公開クラス `com.google.common.collect.ForwardingSortedMultiset`
- `guava-gwt` の公開クラス `com.google.common.collect.ImmutableBiMap`
- `guava-gwt` の公開クラス `com.google.common.collect.ImmutableCollection`

## ディレクトリ

- `android/` 配下の `pom.xml`
- `guava-bom/` 配下の `pom.xml`
- `guava-gwt/` 配下の `ExtraObjectsMethodsForWeb.java`
- `guava-testlib/` 配下の `pom.xml`
- `guava-tests/` 配下の `pom.xml`
- `guava/` 配下の `pom.xml`
- `pom.xml`

## アーキテクチャ

```mermaid
flowchart LR
    m1["android/guava-testlib"] -->|"Maven 依存 (compile)"| m0["android/guava"]
    m3["guava-gwt"] -->|"Maven 依存 (compile)"| m2["guava"]
    m4["guava-testlib"] -->|"Maven 依存 (compile)"| m2["guava"]
```

矢印は宣言元から参照先に向きます。実行時の呼び出しは未確認です。

- `android/guava-testlib` から `android/guava` への Maven 依存 (compile)
- `guava-gwt` から `guava` への Maven 依存 (compile)
- `guava-testlib` から `guava` への Maven 依存 (compile)

## ビルド

成果物を伴うビルド手順は未確認です。

## テスト

テストの実行実績は未確認です。
