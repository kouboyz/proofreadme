# Codexへの最初の依頼

以下をリポジトリのルートで起動したCodexへ渡します。

## 1. 仕様を確認する

```text
Proofreadme の最初の開発です。AGENTS.md、README.md、vision.md、
development.md、docs/publication-policy.md、fixtures/publication-cases.json
を読んでください。

GitHub Next の PDD Kit が使えるか確認し、使える場合は pdd-plan で
plan only を実施してください。対象は TypeScript の公開判定関数です。
.pdd-kit/backends.json の LemmaScript を使用してください。

P1〜P3を形式化し、正規化済み入力と外部JSONの検査を区別してください。
特に、常に拒否する実装、実行件数0の誤受理、FAIL と MISSING が
重なったときの誤判定を見つけられる仕様か確認してください。

仕様、反例、信頼する前提、検証手順、未決定事項を短く日本語で報告してください。
PDD Kit が利用できない場合も同じ論点を文書化し、未証明と明記してください。
今回は実装・公開・実リポジトリの解析を行いません。
```

## 2. 仕様確認後に実装する

```text
Prove the plan.

合意した公開判定を TypeScript の純粋関数として実装してください。
不正なJSON入力を拒否する境界処理を分離し、公開処理は含めないでください。
固定12件と全17,496通りを独立した期待値で検査し、不正入力や条件の
欠落もテストしてください。合計件数だけで判断しないでください。

PDD Kit を利用できれば検証器を実行し、結果と仮定を保存してください。
利用不可の場合は実行可能なテストを進め、証明は保留と記載してください。
仕様を弱めて通さず、反例があれば説明してください。

新規チェックアウトで再現できるビルド・テスト手順を development.md に
追記し、README.md の実装状況を更新してください。最初のPR相当の
差分に限定し、外部サービスへの書き込みは行わないでください。
```

[開発ガイド](../development.md) · [判定仕様](publication-policy.md)
