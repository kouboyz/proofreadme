# Phase 6h　Spring Batchの抽出精度改善

**Batchの代表宣言2件を抽出し、両方を概要と主要機能に掲載できました。**
固定した公開OSS5件の主要機能に載った代表宣言は3/13件から5/13件に増えました。
掲載事実37件の誤記・未測定はともに0件です。公開判定は5件ともREJECTのままです。

[Batchの変更前全文](experiments/phase6h-before/batch/README.md) ·
[変更後全文](experiments/phase6h/batch/README.md) ·
[変更前の比較JSON](experiments/phase6h-before/comparison.json) ·
[変更後の比較JSON](experiments/phase6h/comparison.json) ·
[再現手順](../development.md#phase-6hの再現手順)

## 何を根拠にしたか

`spring-guides/gs-batch-processing` の
[固定ソースのimport](https://github.com/spring-guides/gs-batch-processing/blob/03103917548789dd6837fefed9362fa9f6dc0e4c/complete/src/main/java/com/example/batchprocessing/BatchConfiguration.java#L5-L14)
には、`org.springframework.batch.core.job.Job` と
`org.springframework.batch.core.step.Step` が明記されています。
従来の抽出器は `core.Job` と `core.Step`、Builderの先頭引数にある文字列だけを対象にしていました。

| 戻り値 | Bean宣言メソッドと出典 | 直接返す連鎖の起点 | 記録する関係 |
| --- | --- | --- | --- |
| Job | [`importUserJob` 51行](https://github.com/spring-guides/gs-batch-processing/blob/03103917548789dd6837fefed9362fa9f6dc0e4c/complete/src/main/java/com/example/batchprocessing/BatchConfiguration.java#L50-L56) | `new JobBuilder(jobRepository)` | `declares_job_bean` |
| Step | [`step1` 59行](https://github.com/spring-guides/gs-batch-processing/blob/03103917548789dd6837fefed9362fa9f6dc0e4c/complete/src/main/java/com/example/batchprocessing/BatchConfiguration.java#L58-L68) | `new StepBuilder(jobRepository)` | `declares_step_bean` |

どちらもSpringの `@Bean` が付き、唯一のコンストラクタ引数は同じメソッドの
`JobRepository` 型の仮引数です。READMEには「Job の Bean 宣言メソッド」「Step の Bean 宣言メソッド」と記しました。
実行時のJob名・Step名、Beanの登録名、業務目的、処理順序、データフローは未確認です。

文字列で明示された名前には従来の `defines_job` と `defines_step` を使います。
同じ綴りでも[出典の意味](evidence-store.md#spring-batchの名前と出典)を区別し、
文字列の掲載だけでBean宣言メソッドの掲載点を与えません。

## 同一条件での再評価

比較元は[#17](https://github.com/kouboyz/proofreadme/pull/17)の追加レビュー後のコミット
`f8967b182e0ca1604fa03dd6735ab6bcf6d2e48d` です。
まず変更前の実装で[Phase 6gの保存結果](experiments/phase6g/comparison.json)を再現しました。
次に、変更前と変更後の両方に[同じ独立評価器](evaluation.md#phase-6hの抽出と掲載)を使い、
掲載枠から漏れた事実の抽出も照合しました。比較元とPhase 6gの比較JSONの違いは抽出数の追加だけです。

[アーカイブ・範囲・コミット](../fixtures/oss/pins.json)と[手書きの代表宣言](../fixtures/oss/features.json)、
固定ルール、主要機能5件・概要2件の上限、公開条件v0、実行証明なしの条件を維持しました。
照合済みのアーカイブをローカルで読み、対象のコード・フック・ビルドを実行せず、モデルも使っていません。

| 検査用の見本 | 代表宣言の抽出　前 → 後 | 主要機能への掲載　前 → 後 | 誤記 / 照合事実　前 → 後 | 未測定　前 → 後 | 停止理由 |
| --- | ---: | ---: | ---: | ---: | --- |
| [REST](experiments/phase6h/rest/README.md) | 1/1 → 1/1 | 1/1 → 1/1 | 0/3 → 0/3 | 0 → 0 | extraction_gap |
| [Batch](experiments/phase6h/batch/README.md) | 0/2 → 2/2 | 0/2 → 2/2 | 0/5 → 0/6 | 0 → 0 | extraction_gap |
| [JSON-java](experiments/phase6h/json/README.md) | 2/3 → 2/3 | 1/3 → 1/3 | 0/6 → 0/6 | 0 → 0 | unsafe_input |
| [jsoup](experiments/phase6h/jsoup/README.md) | 3/3 → 3/3 | 1/3 → 1/3 | 0/6 → 0/6 | 0 → 0 | unsafe_input |
| [Guava](experiments/phase6h/guava/README.md) | 3/4 → 3/4 | 0/4 → 0/4 | 0/16 → 0/16 | 0 → 0 | unsafe_input |
| **合計** | 9/13 → 11/13 | 3/13 → 5/13 | 0/36 → 0/37 | 0 → 0 | REJECT 5件 |

- Batchの抽出事実は5件から7件に増え、`unresolved_batch_builder` が2件解消しました。
  外部親POMの `unresolved_parent` が1件残り、検証は `extraction_gap` で停止します。
  掲載点は検査用の見本に対する評価です。公開対象は増えていません。
- 主要機能は5枠のままです。宣言元の `BatchConfiguration` は重複紹介を省き、
  `PersonItemProcessor` は上限で外れました。前者はJavaバッジとディレクトリの根拠に残り、
  新しいSpring BatchバッジはJob宣言を引用します。引用した事実を重複なく数えると6件です。
- 残る代表宣言8件のうち、JSON-javaとGuavaの各1件は未抽出、6件は抽出後の選定漏れです。
  他4件では解析、引用、独立採点、検証、判定、README全文とバッジが前後で一致しました。
  変更前後とも5件すべてを採点し、各2回の出力が計測値を除いて一致しました。
  [変更前の計測](experiments/phase6h-before/metrics.json)と[変更後の計測](experiments/phase6h/metrics.json)
  には解析時間と解析終了までの最大RSSを記録しています。

## 追加レビューでの再評価

同じモジュールの公開クラス2つに `@Bean Job syncOrders(...)` を置き、
片方を `protected` にすると、もう一方が一意な宣言として掲載されていました。
重複を数えてから掲載可否を決めるようにし、公開側の行に `ambiguous_batch_method` を残します。
競合側の `@Bean` を外すと掲載が戻ります。明示名、別モジュール、テスト用途も個別に検査しました。

[独立照合](evaluation.md#phase-6hの抽出と掲載)では、保存済みの主張を固定して入力を変えました。

| 入力変更 | 期待した採点 |
| --- | --- |
| `StepBuilder( storage )`、`StepBuilder(/*repo*/storage)` | `supported` |
| 引数を別名に変更、または仮引数の型を `String` に変更 | `wrong_batch_declaration` |
| 引数が複合式、識別子が分断、仮引数が重複 | `unchecked` |
| 同名Beanのある `qa` から `qas` にテストルートを変更 | 本番の宣言は `supported` → `unchecked` |
| 出典の上にネストしたGradle定義や壊れたPOMを追加 | 上位の所属を流用せず `unchecked` |

修正前の#18（`01e2539`）、#17取り込み後（`e4d77da`）、修正後で各2回測定しました。
固定のBatchには今回の競合がなく、`importUserJob` と `step1` の根拠は変わりません。
5件の比較JSON・README・バッジは一致し、抽出11/13件、掲載5/13件、誤記0/37件、
未測定・評価不能0件、全件REJECTです。抽出と掲載の2件増は#17から#18への機能追加によるものです。

### ワイルドカードと型の隠蔽を含む再検査

合成reactorの別クラスに同名の `@Bean protected Job reconcile()` を置きました。
修正前は `import java.util.*;` を加えただけで重複の診断が消え、公開判定が
REJECT から COMPLETE に変わりました。修正後はどちらも REJECT です。
一方、戻り値が独自の `Job` と分かる場合は、未使用のSpring importを残しても COMPLETE です。
実際の構文検査を含む独立再レビューで、競合6件と競合しない6件の両方を確認しました。

| 独立照合で変更した入力 | 修正後の採点 |
| --- | --- |
| 完全修飾したJobRepositoryの先頭を独自型 `org` が隠す | 未測定、抽出・掲載とも0/1件 |
| 別の引数に `model.storage.Service extra` を追加 | 仮引数が `storage` なら照合、`repo` なら誤記 |
| Builderの明示名の前後に空白、コメント、改行を追加 | 文字列の出典行を照合、メソッド名の点は付けない |
| 明示名の第2引数が未対応の式 `this.storage` | 未測定、誤記に数えない |
| 外部親の座標が空白、親の相対パスが重複、入れ子のGradle設定のみ | 未測定 |

修正前の `9f689c8`、#17を取り込んだ `420ae8e`、修正後を各2回測定しました。
固定の5件に今回の誤判定条件はなく、計測値を除く比較JSON、見本、バッジは一致しました。
抽出11/13件、掲載5/13件、誤記0/37件、未測定・評価不能0件、REJECT 5件です。

## 誤認防止と回帰確認

- 修正前の[抽出・生成テスト](../tests/test_batch_methods.py)では47件中15件が失敗しました。
  [独立照合テスト](../tests/test_oss_batch.py)では22件中3件が失敗し、
  メソッド行を明示名の出典として扱う誤りも再現しました。
- 独立レビューで見つかった同名の別Bean、匿名クラス内の宣言、テスト用ルート、
  独自型とコメントを含むパッケージ名、同じ行の別名と文字列の混同を合成例で検査しました。
  既存の明示名を保持し、確認できないメソッド名の掲載を保留します。
  掲載枠を他の5件が占める合成例では、抽出2/2件、掲載0/2件と判定しました。
- 追加レビューでは実装変更前に抽出側3件と独立照合側14件の失敗を再現しました。
  文字列の混在、Android配下、標準配置外の同名型や仮引数の表記も独立レビュー後に検査しました。
- 今回の再レビューでは、実装前に生成側9件、独立照合側21件の失敗を確認しました。
  追加の入力変更で見つかったstatic import、別メソッドの注釈、本番パッケージ内のテスト配置に
  似た名前なども回帰テストに加え、独立再レビューで解消を確認しました。
- 全986テストとRuffの検査・整形確認に合格しました。Phase 1〜3.5の繰り返しと固定基準、
  Phase 4・5cの保存済み選定750件の再生と再採点、5bの保存物検査、5dの公開判定10件が一致しました。
  合成README 765件のMarkdown検査で指摘は0件でした。実構文検査を有効にした
  Phase 6a・6c・6e・6f・6hのテスト173件が合格し、
  6bの変異検出は対策前11/18件、対策後18/18件で固定記録と一致しました。

[抽出規則](architecture.md#spring-batchの宣言)は、リポジトリ引数を直接渡して返す単純な宣言に限定しています。
フィールド参照や複数文の解析、外部親POMの解決、AIによる選定改善は今回の対象外です。
この5件から、他のリポジトリでの抽出精度や文章の自然さは判断できません。
