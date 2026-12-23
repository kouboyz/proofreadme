# `guava`

## 主要技術

![Java](badges/java.svg)
![Maven](badges/maven.svg)

## 概要

`android/guava-tests` で公開クラス
`com.google.common.collect.ComparatorDelegationOverheadBenchmark`
と 公開クラス `com.google.common.collect.ConcurrentHashMultisetBenchmark` を定義しています。

## 主要機能

- `android/guava-tests` の公開クラス `com.google.common.collect.ComparatorDelegationOverheadBenchmark`
- `android/guava-tests` の公開クラス `com.google.common.collect.ConcurrentHashMultisetBenchmark`
- `android/guava-tests` の公開クラス `com.google.common.collect.HashMultisetAddPresentBenchmark`
- `android/guava-tests` の公開クラス `com.google.common.collect.InternersBenchmark`
- `android/guava-tests` の公開クラス `com.google.common.collect.IteratorBenchmark`

## ディレクトリ

- `android/` 配下の `ComparatorDelegationOverheadBenchmark.java`
- `guava-bom/` 配下の `pom.xml`
- `guava-gwt/` 配下の `ExtraObjectsMethodsForWeb.java`
- `guava-testlib/` 配下の `pom.xml`
- `guava-tests/` 配下の `ComparatorDelegationOverheadBenchmark.java`
- `guava/` 配下の `pom.xml`
- `pom.xml`

## アーキテクチャ

```mermaid
flowchart LR
    m1["android/guava-testlib"] -->|"Maven 依存 (compile)"| m0["android/guava"]
    m2["android/guava-tests"] -->|"Java import"| m4["guava-gwt"]
    m4["guava-gwt"] -->|"Maven 依存 (compile)"| m3["guava"]
    m5["guava-testlib"] -->|"Maven 依存 (compile)"| m3["guava"]
    m6["guava-tests"] -->|"Java import"| m4["guava-gwt"]
```

矢印は宣言元から参照先に向きます。実行時の呼び出しは未確認です。

- `android/guava-testlib` から `android/guava` への Maven 依存 (compile)
- `android/guava-tests` から `guava-gwt` への Java import
- `guava-gwt` から `guava` への Maven 依存 (compile)
- `guava-testlib` から `guava` への Maven 依存 (compile)
- `guava-tests` から `guava-gwt` への Java import

## ビルド

成果物を伴うビルド手順は未確認です。

## テスト

テストの実行実績は未確認です。
