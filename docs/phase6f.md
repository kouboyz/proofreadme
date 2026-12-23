# Phase 6f　Guavaの本番ソースの認識

Guavaの親POMから `sourceDirectory` を継承し、通常版の `guava/src/` にある型が
概要と主要機能に載るようになりました。解析対象のJavaのうち、**用途未確定だった908ファイルを本番と認識**し、
テスト用668件のパス集合は維持しました。代表4型のうち3型を本番として抽出できましたが、
主要機能の5枠には入っていません。

| 比較段階 | Guavaの見本 | 5件の結果 | 解析時間と最大RSS |
| --- | --- | --- | --- |
| #15（Phase 6e） | [変更前](experiments/phase6e/guava/README.md) | [比較JSON](experiments/phase6e/comparison.json) | [再計測](experiments/phase6f-before-metrics.json) |
| 本番ルートを認識、Android Javaを含む | [中間結果](experiments/phase6f-with-android/guava/README.md) | [比較JSON](experiments/phase6f-with-android/comparison.json) | [計測値](experiments/phase6f-with-android/metrics.json) |
| Phase 6f、Android Javaを対象外に変更 | [現在の見本](experiments/phase6f/guava/README.md) | [比較JSON](experiments/phase6f/comparison.json) | [計測値](experiments/phase6f/metrics.json) |

## 同じ5件での比較

[#15の先頭](https://github.com/kouboyz/proofreadme/tree/338ea207f491705dac558f2a17db10165fee1319)で
[Phase 6e](phase6e.md)を再現してから変更しました。
[コミット、範囲、アーカイブのハッシュ](../fixtures/oss/pins.json)、[独立に決めた13件の出典](../fixtures/oss/features.json)、
掲載順序・上限、[照合方法](evaluation.md#phase-6dの独立評価)、検証条件と公開判定は共通です。
対象コード・ビルド・フックの実行、ソースのモデル送信、CI実行証明の付与はありません。

中間結果を保存後、利用予定のないAndroid Javaを対象外にしました。今回の境界は
**解析ルート直下の `android/` 配下の `.java`** です。全ファイルの走査範囲と安全検査を維持し、
Javaの構文解析と名前解決から外します。Android側のPOMに基づくディレクトリとMaven依存は見本に残ります。
[対象範囲](architecture.md#android-javaの扱い) · [再現手順](../development.md#phase-6fの再現手順)

| 検査用の見本 | 抽出事実　#15 → 現在 | 未解決　#15 → 現在 | 誤記 / 照合事実 | 未測定　現在 | 代表宣言の掲載 | 停止理由 |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| [REST](experiments/phase6f/rest/README.md) | 5 → 5 | 1 → 1 | 0/3 | 0 | 1/1 | extraction_gap |
| [Batch](experiments/phase6f/batch/README.md) | 5 → 5 | 3 → 3 | 0/5 | 0 | 0/2 | extraction_gap |
| [JSON-java](experiments/phase6f/json/README.md) | 81 → 81 | 7 → 7 | 0/6 | 0 | 1/3 | unsafe_input |
| [jsoup](experiments/phase6f/jsoup/README.md) | 163 → 163 | 13 → 13 | 0/6 | 0 | 1/3 | unsafe_input |
| [Guava](experiments/phase6f/guava/README.md) | 3,063 → 2,384 | 47 → 351 | 0/14 | 2 | 0/4 | unsafe_input |
| **合計** | **3,317 → 2,638** | **71 → 375** | **0/34** | **2** | **3/13** | **REJECT 5件** |

全段階で入力スナップショットと検証・判定結果が一致し、Guava以外は見本・個別の比較JSONも同一です。
いずれも COMPLETE 0、PARTIAL 0、REJECT 5、評価不能のリポジトリ0件です。
採点対象は検査用の見本です。Guavaは安全検査で停止し、7欄とも検証未実施、判定入力は FAIL です。
最新の掲載事実36件のうち照合できた34件に誤記はなく、残り2件の正誤は未測定です。
#15と中間結果はどちらも34件すべてを照合できました。

## Guavaで認識できたもの

[通常版の親POM](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/pom.xml#L150-L151)
が本番に `src`、テストに `test` を指定し、
[子のPOM](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/guava/pom.xml#L6-L10)
が親を参照します。通常版の `guava/src` で609件、`guava-testlib` で297件、
`guava-gwt` で2件の用途が確定しました。`guava-testlib` にはテスト支援ライブラリ自身の本番ソースがあります。

| Guavaの内訳 | #15 | Android Javaを含む中間結果 | 現在 |
| --- | ---: | ---: | ---: |
| 本番Javaファイル | 54 | 1,857 | 962 |
| テスト用Javaファイル | 1,310 | 1,310 | 668 |
| 用途未確定のJavaファイル | 1,806 | 3 | 3 |
| 対象外のJavaファイル | 0 | 0 | 1,537 |
| 本番の公開型 | 18 | 1,179 | 600 |
| テスト用の公開型 | 1,179 | 1,179 | 602 |
| 抽出事実 | 3,063 | 2,464 | 2,384 |
| 未解決 | 47 | 3,914 | 351 |
| うち参照先が曖昧なimport | 0 | 3,867 | 310 |

中間結果で本番に分類した895件とテスト用642件がAndroid Javaです。
`android/` を除いたテスト用パス668件の[ダイジェスト](../development.md#guavaの用途別内訳)は
#15と現在で `311aac6f48fbe766ce53795372488f51e6d26b49a8b1d9da7e02409be8e9035f` です。
通常版のベンチマークの18型と6件の参照はテスト用途のまま掲載対象外です。
親を解決できない `futures` 配下の3ファイルは用途未確定です。

## 主要機能と参照の照合

[独立に位置を固定した4宣言](phase6d-sources.md#googleguava)のうち、`ImmutableList`、
`CacheBuilder`、`MoreExecutors` の欠落理由が `wrong_usage` から `missing_selection` に変わりました。
`Preconditions` はJava解析エラーにより引き続き `missing_analysis` です。
5件全体では抽出漏れ4件、用途未確定0件、選定漏れ6件です。

- 主要技術はJavaとMavenです。概要と主要機能の出典は `guava-gwt`、`android/guava`、`guava`
  の順に変化しました。現在の主要機能は [Ascii](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/guava/src/com/google/common/base/Ascii.java#L41)、
  [CharMatcher](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/guava/src/com/google/common/base/CharMatcher.java#L66)、
  [Charsets](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/guava/src/com/google/common/base/Charsets.java#L36)、
  [Converter](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/guava/src/com/google/common/base/Converter.java#L146)、
  [Defaults](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/guava/src/com/google/common/base/Defaults.java#L31)です。
  概要は111字、102字、87字の順に変わり、80字超の行は全段階で0行です。自然な読みやすさは未測定です。
- ディレクトリは7件、図のMaven依存は向きも含めて同じ3本です。通常版の2本にJava参照の根拠が加わりました。
  [guava-testlib](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/guava-testlib/src/com/google/common/collect/testing/google/MultisetSerializationTester.java#L23)
  と[guava-gwt](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/guava-gwt/src-super/com/google/common/cache/super/com/google/common/cache/LocalCache.java#L25)
  から `guava` への参照で、固定の独立照合にはimportの判定がなく `unchecked` です。ビルドとテスト実行は未確認です。
- `ambiguous_import` は本番112件、テスト198件です。対象を絞ったため、中間結果に比べた減少分には
  解析対象から外したファイルの診断も含まれます。残る同名型の参照先は推定しません。
  Java解析エラーは13件から7件に減り、ほかの未解決34件は変わりません。

次は掲載したJava参照を独立に検査し、同名型の参照先と代表宣言の選定漏れを切り分けます。
安全検査の停止理由も残り、500件への無人展開はまだ判断できません。

## 計測値

[初回と同じ測定範囲](phase6d.md#解析の規模と未解決)で、各段階1回の観測値です。
実行時間と最大RSSの差の有意性は未測定です。

| 対象 | 解析 ms　#15 | 中間 | 現在 | 最大RSS MiB　#15 | 中間 | 現在 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| REST | 1.72 | 1.65 | 1.73 | 37.64 | 37.78 | 37.75 |
| Batch | 2.32 | 2.32 | 2.40 | 37.64 | 37.70 | 37.78 |
| JSON-java | 71.70 | 71.69 | 76.14 | 45.48 | 45.42 | 45.53 |
| jsoup | 197.75 | 200.46 | 208.16 | 49.02 | 49.41 | 49.45 |
| Guava | 2,325.59 | 2,354.59 | 1,408.83 | 120.00 | 120.31 | 108.22 |

## 追加レビュー後の再評価

[#16の指摘](https://github.com/kouboyz/proofreadme/pull/16#discussion_r5030147109)を
[合成ケース](../tests/test_maven_production_sources.py)で再現しました。
`core/code/src/GetMapping.java` と `core/code/src/my/App.java` が同じパッケージにあっても、
前者だけが `core/code` に属し、Spring MVCのワイルドカードimportから架空の `GET /false` を掲載していました。
修正後は両方とも `core` に属します。独自アノテーションとの衝突は `unresolved_annotation` として残り、
見本からAPIとバッジが外れ、公開判定は REJECT です。Springの型を明示的にimportした正例は
APIを掲載でき、実行証明がないため PARTIAL です。

修正前の `b06930b` と修正後2回の計測で、固定した公開OSS5件の比較JSON、README見本、
バッジはバイト単位で一致しました。上表は当初の計測値です。
[追加計測の時間と最大RSS](experiments/phase6f-review-metrics.json) は別に記録しています。
今回の不具合は公開OSS5件の掲載結果だけでは検出できませんでした。
