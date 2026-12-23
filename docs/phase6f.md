# Phase 6f　Guavaの本番ソースの認識

親POMの `sourceDirectory` を子モジュールの位置で解決した結果、Guavaで用途未確定だった
**Javaファイル1,803件を本番と認識**しました。テスト用1,310件のパス集合は前後で一致します。
代表宣言4件のうち3件を本番として抽出できました。主要機能への掲載は引き続き0/4件です。

[変更前の見本](experiments/phase6e/guava/README.md) ·
[変更後の見本](experiments/phase6f/guava/README.md) ·
[変更前の比較JSON](experiments/phase6e/comparison.json) ·
[変更後の比較JSON](experiments/phase6f/comparison.json) ·
[再現手順](../development.md#phase-6fの再現手順)

## 同じ5件での比較

[#15の先頭](https://github.com/kouboyz/proofreadme/tree/338ea207f491705dac558f2a17db10165fee1319)で
[Phase 6e](phase6e.md)の結果を再現してから修正しました。
[コミット、範囲、アーカイブのハッシュ](../fixtures/oss/pins.json)、[独立に決めた13件の出典](../fixtures/oss/features.json)、
掲載順序・上限、[照合方法](evaluation.md#phase-6dの独立評価)、検証条件と公開判定を固定しました。
対象コード・ビルド・フックの実行、ソースのモデル送信、CI実行証明の付与はありません。

| 検査用の見本 | 抽出事実　前 → 後 | 未解決　前 → 後 | 誤記 / 照合事実 | 代表宣言の掲載 | 停止理由 |
| --- | ---: | ---: | ---: | ---: | --- |
| [REST](experiments/phase6f/rest/README.md) | 5 → 5 | 1 → 1 | 0/3 | 1/1 | extraction_gap |
| [Batch](experiments/phase6f/batch/README.md) | 5 → 5 | 3 → 3 | 0/5 | 0/2 | extraction_gap |
| [JSON-java](experiments/phase6f/json/README.md) | 81 → 81 | 7 → 7 | 0/6 | 1/3 | unsafe_input |
| [jsoup](experiments/phase6f/jsoup/README.md) | 163 → 163 | 13 → 13 | 0/6 | 1/3 | unsafe_input |
| [Guava](experiments/phase6f/guava/README.md) | 3,063 → 2,464 | 47 → 3,914 | 0/14 | 0/4 | unsafe_input |
| **合計** | **3,317 → 2,718** | **71 → 3,938** | **0/34** | **3/13** | **REJECT 5件** |

右の3列は前後共通です。全件で入力スナップショットと検証・判定結果が一致し、
Guava以外は見本・個別の比較JSONも一致しました。前後とも COMPLETE 0、PARTIAL 0、REJECT 5、
評価不能0、照合範囲内の未測定事実0です。採点対象は公開を許可されていない検査用の見本です。
Guavaは安全検査で停止し、7欄とも検証未実施、判定入力は FAIL です。

## Guavaで認識できたもの

[通常版の親POM](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/pom.xml#L150-L151)
と[Android版の親POM](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/android/pom.xml#L149-L150)
が本番に `src`、テストに `test` を指定しています。
[通常版の子](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/guava/pom.xml#L6-L10)
と[Android版の子](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/android/guava/pom.xml#L6-L10)
がそれぞれ親を参照します。通常版の `guava/src` で609件、Android版で601件、
両版の `guava-testlib` で297件と294件、`guava-gwt` で2件の用途が確定しました。
`guava-testlib` はテスト支援ライブラリ自身の本番ソースを含みます。

| Java目録と抽出結果 | #15 | Phase 6f |
| --- | ---: | ---: |
| 本番ファイル | 54 | 1,857 |
| テスト用ファイル | 1,310 | 1,310 |
| 用途未確定ファイル | 1,806 | 3 |
| 本番の公開型 | 18 | 1,179 |
| テスト用の公開型 | 1,179 | 1,179 |
| うち両版のbenchmark用の型 | 36 | 36 |
| 用途未確定の公開型 | 1,164 | 3 |

親を解決できない `futures` 配下の3ファイルは用途未確定です。テスト用Javaのパスをソートした
[目録のダイジェスト](../development.md#guavaの用途別内訳)は両版で
`6488601e06aa104a4e1d1739beca9c0b7a36720d5048774fe747d5433caeb4c1` でした。
[Phase 6eの対象](phase6e.md#guavaで変わったもの)だったベンチマーク用の型・参照は掲載されていません。

## 主要機能の選定と残った課題

[独立に位置を固定した4宣言](phase6d-sources.md#googleguava)のうち、`ImmutableList`、
`CacheBuilder`、`MoreExecutors` の欠落理由が `wrong_usage` から `missing_selection` に変わりました。
`Preconditions` はJava解析エラーにより引き続き `missing_analysis` です。
5件全体では抽出漏れ4件、用途未確定0件、選定漏れ6件です。

- 主要技術はJavaとMavenです。概要と主要機能は `guava-gwt` から `android/guava` に変わりました。
  主要機能の5枠は [Ascii](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/android/guava/src/com/google/common/base/Ascii.java#L41)、
  [CharMatcher](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/android/guava/src/com/google/common/base/CharMatcher.java#L66)、
  [Charsets](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/android/guava/src/com/google/common/base/Charsets.java#L36)、
  [Converter](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/android/guava/src/com/google/common/base/Converter.java#L146)、
  [Defaults](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/android/guava/src/com/google/common/base/Defaults.java#L31)で埋まりました。
  概要は111字から102字、80字超の行は前後とも0行です。自然な読みやすさは未測定です。
- ディレクトリは7件、図のMaven依存は向きも含めて同じ3本です。ビルドとテスト実行は未確認です。
- 通常版とAndroid版などで同じ完全修飾名の公開型が見つかり、参照先が一意に決まらない
  `ambiguous_import` が3,867件増えました。本番から1,788件、テストから2,079件です。
  従来のJava参照608件（テスト386件、用途未確定222件）は、ベンチマークからの2件を含めて
  確定した辺として残りません。本番ルートの根拠9件が加わり、抽出事実は差し引き599件減りました。
  既存の未解決47件の内訳は変わりません。

次は通常版とAndroid版をまたぐ同名型の参照について、モジュールごとに可視範囲が確定する条件を
合成ケースで検証します。選定については特定のモジュールに偏る原因と代表性を別に評価し、
Javaの解析漏れも切り分けます。安全性の停止理由は独立に残り、500件への無人展開はまだ判断できません。

## 計測値

[変更前](experiments/phase6f-before-metrics.json) と [変更後](experiments/phase6f/metrics.json) は
[初回と同じ測定範囲](phase6d.md#解析の規模と未解決) です。各1回の測定で速度差の有意性は未測定です。

| 対象 | 解析 ms　前 | 後 | 最大RSS MiB　前 | 後 |
| --- | ---: | ---: | ---: | ---: |
| REST | 1.72 | 1.65 | 37.64 | 37.78 |
| Batch | 2.32 | 2.32 | 37.64 | 37.70 |
| JSON-java | 71.70 | 71.69 | 45.48 | 45.42 |
| jsoup | 197.75 | 200.46 | 49.02 | 49.41 |
| Guava | 2,325.59 | 2,354.59 | 120.00 | 120.31 |
