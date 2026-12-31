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

- [`.`](./)
- [`api`](./api/)
- [`batch`](./batch/)
- [`common`](./common/)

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

CI は `api` で `mvn -B verify` を実行しました（終了コード0）。
成果物は `target/ledger-web-1.2.0.jar` です。実行環境は未確認です。

## テスト

上記のビルドで `api` のテストを3件実行しました。
