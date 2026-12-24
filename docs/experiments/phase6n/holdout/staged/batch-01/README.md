# `batch-01`

## 主要技術

![Jakarta Batch](badges/jakarta-batch.svg)

## 概要

Job `importReceipts` と Job `listExceptions` を定義しています。

## 主要機能

- Job `importReceipts`
- Job `matchInvoices`
- Job `matchInvoices` に Step `pairItems` を定義
- Job `importReceipts` に Step `parseReceipts` を定義
- Job `settleBalance` に Step `sumPayments` を定義

## ディレクトリ

- `src/main/` 配下の `import.xml`

## アーキテクチャ

モジュール間の依存・参照は未確認です。

## ビルド

成果物を伴うビルド手順は未確認です。

## テスト

テストの実行実績は未確認です。
