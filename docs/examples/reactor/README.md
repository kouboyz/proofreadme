# `reactor`

## 主要技術

![Java](badges/java.svg)
![Maven](badges/maven.svg)
![Spring MVC](badges/spring-mvc.svg)
![Spring Batch](badges/spring-batch.svg)

Java（実装言語）、Maven（ビルドと依存管理）、Spring MVC（HTTP リクエスト処理）、Spring Batch（バッチ処理）。

## 概要

`api` に HTTP マッピング `GET /accounts/{id}`、`batch` に Job `reconcileAccounts` があります。

## 主要機能

- `api` の `GET /accounts/{id}` → [`Accounts.find`](../../../fixtures/analysis/reactor/source/api/src/main/java/demo/web/Accounts.java#L13)（メソッド名から検索と推定）
- `batch` の Job `reconcileAccounts`
- `batch` の Step `checkAccount`
- `common` の公開レコード `demo.core.Account`

## ディレクトリ

```text
./
├── api/src/main/java/demo/web/
│   └── Accounts.java
├── batch/src/main/java/demo/jobs/
│   └── Reconcile.java
├── common/src/main/java/demo/core/
│   └── Account.java
└── pom.xml
```

モジュール索引

- [`.`](../../../fixtures/analysis/reactor/source/)
- [`api`](../../../fixtures/analysis/reactor/source/api/)
- [`batch`](../../../fixtures/analysis/reactor/source/batch/)
- [`common`](../../../fixtures/analysis/reactor/source/common/)

## アーキテクチャ

```mermaid
flowchart LR
    m0["api"] -->|"Maven 依存 (compile) / Java import"| m2["common"]
    m1["batch"] -->|"Maven 依存 (compile) / Java import"| m2["common"]
```

矢印は宣言元から参照先に向きます。実行時の呼び出しは未確認です。

- `api` から `common` への Maven 依存 (compile)、Java import
- `batch` から `common` への Maven 依存 (compile)、Java import

## ビルド

設定上の手順（実行未確認）

```sh
mvn package
```

## テスト

設定上の手順（実行未確認）

```sh
mvn -pl api -am test
```
