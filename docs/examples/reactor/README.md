# `reactor`

## 主要技術

![Java](badges/java.svg)
![Maven](badges/maven.svg)
![Spring MVC](badges/spring-mvc.svg)
![Spring Batch](badges/spring-batch.svg)

## 概要

`api` に HTTP マッピング `GET /accounts/{id}`、`batch` に Job `reconcileAccounts` があります。

## 主要機能

- `api` の HTTP マッピング `GET /accounts/{id}`
- `batch` の Job `reconcileAccounts`
- `batch` の Step `checkAccount`
- `common` の公開レコード `demo.core.Account`

## ディレクトリ

- `api/` 配下の `Accounts.java`
- `batch/` 配下の `Reconcile.java`
- `common/` 配下の `Account.java`
- `pom.xml`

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

- Maven の設定は [`pom.xml`](../../../fixtures/analysis/reactor/source/pom.xml) にあります。
- Maven の設定は [`api/pom.xml`](../../../fixtures/analysis/reactor/source/api/pom.xml) にあります。
- Maven の設定は [`batch/pom.xml`](../../../fixtures/analysis/reactor/source/batch/pom.xml) にあります。
- Maven の設定は [`common/pom.xml`](../../../fixtures/analysis/reactor/source/common/pom.xml) にあります。
- ルートでは、パッケージ形式は `POM` です。 [`pom.xml`](../../../fixtures/analysis/reactor/source/pom.xml#L6)
- ルートでは、Java のコンパイル対象は `21` です。 [`pom.xml`](../../../fixtures/analysis/reactor/source/pom.xml#L13)
- `api` では、Java のコンパイル対象は `21` です。 [`pom.xml`](../../../fixtures/analysis/reactor/source/pom.xml#L13)
- `batch` では、Java のコンパイル対象は `21` です。 [`pom.xml`](../../../fixtures/analysis/reactor/source/pom.xml#L13)
- `common` では、Java のコンパイル対象は `21` です。 [`pom.xml`](../../../fixtures/analysis/reactor/source/pom.xml#L13)

成果物を伴うビルド手順は未確認です。

## テスト

- [`api/src/test/java/`](../../../fixtures/analysis/reactor/source/api/src/test/java/) に Java のテスト用ソースがあります。
- [`api/pom.xml`](../../../fixtures/analysis/reactor/source/api/pom.xml) のテスト用依存に `org.apache.kafka:kafka-clients:3.8.0`
  が宣言されています。

テストの実行実績は未確認です。
