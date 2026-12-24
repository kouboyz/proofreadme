# Phase 6j　外部親POMの安全な解決

**RESTとBatchで外部親を2段ずつ確認し、子のMaven設定と依存宣言を計11件追加しました。**
固定5件の `unresolved_parent` は5件から3件に減りました。親の中にある未対応の管理宣言なども
数えた結果、未解決全体は345件から461件に増えました。5件とも公開判定はREJECTです。

[変更前の記録](experiments/phase6i/comparison.json) ·
[変更後の記録](experiments/phase6j/comparison.json) ·
[時間・メモリ](experiments/phase6j/metrics.json) · [再現手順](../development.md#phase-6jの再現手順)

## 比較方法

比較元はmainの `f844131f93b523afe20895b1a418882b98a62957` です。
[アーカイブのSHAと範囲](../fixtures/oss/pins.json)、[代表宣言13件](../fixtures/oss/features.json)、
照合器、主要機能5件・概要2件の上限、固定選定、公開条件v0を維持しました。
変更前・変更後とも各2回、同じローカルアーカイブで5件すべてを採点できました。
版ごとに計測値以外の出力はバイト単位で一致し、変更前はPhase 6iの保存物とも一致しました。

外部入力はMaven Centralの `org.springframework.boot` で公開された
`spring-boot-starter-parent` と `spring-boot-dependencies` の各2版に限定しました。
初回の取得バイトから[SHA-256を固定](../proofreadme/parent_pins.json)し、
[取得ツール](../tools/fetch_parents.py)による再取得でも4件とも一致しました。
この照合で確認できるのは固定した内容との同一性です。発行者の署名検証は行っていません。
解析、生成、再検証はオフラインで行い、対象のコード、フック、Maven、プラグインを実行していません。

## 何を抽出できたか

| 対象 | 事実 前 → 後 | 未解決 前 → 後 | 親未解決 前 → 後 | 公開判定 前 → 後 |
| --- | ---: | ---: | ---: | --- |
| [REST](experiments/phase6j/rest/README.md) | 5 → 10 | 1 → 57 | 1 → 0 | REJECT → REJECT |
| [Batch](experiments/phase6j/batch/README.md) | 7 → 13 | 1 → 61 | 1 → 0 | REJECT → REJECT |
| [JSON-java](experiments/phase6j/json/README.md) | 87 → 87 | 1 → 1 | 0 → 0 | REJECT → REJECT |
| [jsoup](experiments/phase6j/jsoup/README.md) | 167 → 167 | 4 → 4 | 0 → 0 | REJECT → REJECT |
| [Guava](experiments/phase6j/guava/README.md) | 2,411 → 2,411 | 338 → 338 | 3 → 3 | REJECT → REJECT |
| **合計** | **2,677 → 2,688** | **345 → 461** | **5 → 3** | **全5件で同じ** |

[RESTの子POM](https://github.com/spring-guides/gs-rest-service/blob/331517b6d0d187f470523a4386d3ad915cdd5408/complete/pom.xml#L5-L30)
と[Batchの子POM](https://github.com/spring-guides/gs-batch-processing/blob/03103917548789dd6837fefed9362fa9f6dc0e4c/complete/pom.xml#L5-L40)
は9行目に空の `relativePath` を指定しています。両方の11〜13行目から、
`com.example` の `rest-service-complete` と `batch-processing-complete`、
版 `0.0.1-SNAPSHOT` を確認しました。

- RESTは[親4.0.10](https://repo.maven.apache.org/maven2/org/springframework/boot/spring-boot-starter-parent/4.0.10/spring-boot-starter-parent-4.0.10.pom)から
  [祖先4.0.10](https://repo.maven.apache.org/maven2/org/springframework/boot/spring-boot-dependencies/4.0.10/spring-boot-dependencies-4.0.10.pom)を参照します。
- Batchは[親4.2.0](https://repo.maven.apache.org/maven2/org/springframework/boot/spring-boot-starter-parent/4.2.0/spring-boot-starter-parent-4.2.0.pom)から
  [祖先4.2.0](https://repo.maven.apache.org/maven2/org/springframework/boot/spring-boot-dependencies/4.2.0/spring-boot-dependencies-4.2.0.pom)を参照します。

子の座標、親への関係、Java設定が各3件です。両版とも親の16行目の
`maven.compiler.release` が子の17行目の `java.version` を参照し、値は17です。
実行JDKは未確認です。残り5件は下表の直接依存です。行は固定したファイル内の位置です。

| 対象 | 依存のartifactId | 版 | scope | 子の宣言 | 祖先の管理 |
| --- | --- | --- | --- | ---: | ---: |
| REST | spring-boot-starter-webmvc | 4.0.10 | compile | 22 | 2806 |
| REST | spring-boot-starter-webmvc-test | 4.0.10 | test | 27 | 2811 |
| Batch | spring-boot-starter-batch-jdbc | 4.2.0 | compile | 22 | 2132 |
| Batch | hsqldb | 2.7.3 | runtime | 27 | 828、版は74 |
| Batch | spring-boot-starter-test | 4.2.0 | test | 32 | 2807 |

両ケースとも `source_snapshot` は変更前の値に一致します。外部親を含めた `snapshot` と出典IDは変わり、
既存の掲載事実のIDと宣言位置は同じです。外部親を内部モジュールに数えず、どちらも目録のモジュールは
`.` の1件です。[Evidence Storeの規則](evidence-store.md#外部親pomの出典)を参照してください。

## 新たに判明した未解決事項

| 診断 | 全5件 前 → 後 | 変更後の内訳 |
| --- | ---: | --- |
| `unresolved_parent` | 5 → 3 | Guava 3 |
| `unresolved_bom_import` | 0 → 89 | REST 43、Batch 46 |
| `unresolved_management` | 1 → 27 | REST 13、Batch 13、jsoup 1 |
| `profiles_not_evaluated` | 6 → 8 | REST 1、Batch 1、JSON-java 1、jsoup 1、Guava 4 |
| `unresolved_dependency` | 5 → 6 | Batch 1、jsoup 2、Guava 3 |
| `unresolved_java_version` | 4 → 4 | Guava 4 |
| `invalid_java` | 7 → 7 | Guava 7 |
| `ambiguous_import` | 317 → 317 | Guava 317 |

以前は親を解決できず、両ケースとも子POMで1件ずつ停止していました。今回、祖先の管理宣言
636件と655件を調べられました。BOMは依存の管理情報を別のPOMから取り込む仕組みです。
取込先の本文は取得せず、各宣言に1件を記録しました。ほかに各版でclassifier付き5件と、
48文字以上の識別子を安全検査で保留した8件があります。親の2プロファイル
`native` と `nativeTest` は、従来の集計単位に従って親POMごとに1件としました。

Batchの子の37行目にある `spring-batch-test` はtest用途ですが、版の指定がありません。
祖先3544行目の `spring-batch-bom` と194行目の `spring-batch.version` だけでは、
そのBOMが当該依存を管理しているかを確定できないため、依存の事実を作りませんでした。
今後は取込対象の承認、管理の優先順位と出典照合を別途検討する必要があります。
Guavaの残りの親3件は今回の固定表の対象外です。

## READMEと公開判定

| 対象 | 代表宣言の抽出 前 → 後 | 主要機能への掲載 前 → 後 | 誤記 / 照合件数 前 → 後 | 未測定 前 → 後 |
| --- | ---: | ---: | ---: | ---: |
| REST | 1/1 → 1/1 | 1/1 → 1/1 | 0/3 → 0/4 | 0 → 0 |
| Batch | 2/2 → 2/2 | 2/2 → 2/2 | 0/6 → 0/7 | 0 → 0 |
| JSON-java | 3/3 → 3/3 | 0/3 → 0/3 | 0/6 → 0/6 | 0 → 0 |
| jsoup | 3/3 → 3/3 | 1/3 → 1/3 | 0/6 → 0/6 | 0 → 0 |
| Guava | 3/4 → 3/4 | 0/4 → 0/4 | 0/16 → 0/16 | 0 → 0 |
| **合計** | **12/13 → 12/13** | **4/13 → 4/13** | **0/37 → 0/39** | **0 → 0** |

抽出率は92.3%、掲載率は30.8%です。未抽出1件と抽出後の選定漏れ8件は残っています。
[RESTの変更前](experiments/phase6i/rest/README.md)と[Batchの変更前](experiments/phase6i/batch/README.md)
に対し、いずれも主要技術にMavenのバッジ、ディレクトリに `pom.xml` の1行を追加しました。
同一の子プロジェクトを2欄で引用するため、[採点](evaluation.md#phase-6jの外部親pom)は各1件増えます。
外部親自体やテスト専用依存は掲載していません。ほか3件は比較JSONのケース全体、本文とSVGが一致しました。
自然な読みやすさ、実行実績、掲載していない事実全体の正確性は未測定です。

変更前後とも **COMPLETE 0件、PARTIAL 0件、REJECT 5件** です。
全件でスナップショットが一致し、Markdownと必要な図の構文検査を通過しました。
2回の検証とも未解決が残り、`extraction_gap` で停止しました。
実行証明はなく、公開条件を変更していません。保存したREADMEは原因調査用の見本です。

## 回帰検査とレビュー

[合成の親子関係](../tests/test_external_parents.py)を先に用意し、初回28件の失敗を確認しました。
[取得境界](../tests/test_parent_poms.py)、[CLI](../tests/test_parent_cli.py)、
[固定結果](../tests/test_phase6j.py)の検査を加えました。3観点で個別にレビューを受け、
次の指摘を合成入力で再現して修正し、再レビューで解消を確認しました。

- セキュリティでは出典の交換・欠落、メモリ上の親列や本文の変更、管理宣言の大量複製を検査しました。
- Mavenでは子の明示指定、非継承の設定、コンパイラの座標、不正なscope、重複や未解決のBOMから
  本番用途を誤認する例を検査しました。型の衝突検査と依存宣言で重複を二重計上した回帰も修正しました。
- 評価の独立性では、未解決診断を削除した故障、ローカル親を経由する子の記録漏れを検査しました。
  固定POMと子の宣言を別に読み、11件の事実と出典、診断の内訳を照合しました。

初回は[開発ガイド](../development.md#phase-6jの再現手順)に沿って、追加126件を含む全1,194テストと
Ruffの検査・整形確認、Pythonの構文検査が通りました。実構文検査を有効にした331テストも通過し、
更新文書7件と固定OSSの見本5件にMarkdown検査の指摘はありませんでした。
Phase 1〜3.5の繰り返し、再採点、固定基準と図の検査を確認しました。
Phase 4・5cの保存記録750件を再生し、合成README計765件のMarkdown検査で指摘はありませんでした。
Phase 5bの保存物、5dの部分版10件、6bの変異検出も固定記録と一致しました。

## 追加レビューでの再評価

[修正前のPR先端](https://github.com/kouboyz/proofreadme/commit/86a578e9699f22d2cd79d85381404fc33edd8f1a)で
4件を別々に再現し、[ローカル親と合成外部親のテスト](../tests/test_maven_inheritance.py)を追加しました。
[Maven公式実装と照合した処理順](architecture.md#ローカル親と外部親に共通の継承規則)を使います。

| 入力 | 確認した結果 |
| --- | --- |
| AntRunの設定に別名前空間の `ivy:resolve` | 親子関係、依存、Java設定を保持。依存のscopeに別名前空間を使った例は拒否 |
| `<dependencyManagement/>` | 空の `dependencies` を含む場合と同じ結果。重複や不正な構造は拒否 |
| 親の管理が版1・test、子の管理が版2のみ | 版2・compile・productionでKafkaバッジと依存の矢印を掲載 |
| 子の `combine.self="override"` でparametersのみ指定 | 親のrelease 17は子に残らず、Javaバッジもなし |

子が直接依存にだけ版2を指定した対照例では、親のtestが適用され、Kafkaは掲載されません。
管理宣言がscopeだけを指定する場合は直接依存の版を使えます。どちらにも版がなければ
`unresolved_dependency` です。[旧版の用途を残した監査記録](verification.md#外部親pomの再検証)は
再検証で拒否しました。

Maven解析と回帰影響を分けて再レビューし、別グループの同名プラグイン、補間後だけ一致する管理キー、
3世代の継承指定、版を指定する要素の結合属性も検査しました。実行単位で継承を指定した場合と
プラグイン全体で指定した場合を区別し、扱えない結合では版を未解決にします。
追加98件を含む全1,292テストが通り、実際のMarkdownと図の構文検査を有効にした429件も通過しました。
Ruffの検査・整形確認、Pythonの構文検査、文書と見本12件のMarkdown検査にも指摘はありませんでした。

[固定OSSの再評価](../development.md#phase-6jの追加レビューを再現する)は修正前1回と修正後2回で、
比較JSON、README 5件、SVG 12件が保存物とバイト単位で一致しました。時間とメモリは比較から除きました。
事実2,688件、未解決461件、誤記0/39件、代表宣言の抽出12/13件・掲載4/13件で変化はありません。
評価不能は0件で、5件とも `extraction_gap` が残りREJECTです。採点規則と公開条件v0は維持しました。
