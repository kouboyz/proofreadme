# 公開OSS 5件の先行評価

**5件とも REJECT でした。** 2026年12月23日、Phase 6c終了時点の
[固定ルール](https://github.com/kouboyz/proofreadme/tree/81cdd30) で実測しました。
公開判定は COMPLETE 0、PARTIAL 0、REJECT 5。未採点は0件です。
ビルドやテストを実行せず、外部の実行証明も与えていません。
今回の結果から500件における合格率は推定できません。

[比較JSON](experiments/phase6d/comparison.json) · [計測値](experiments/phase6d/metrics.json) ·
[掲載事実と出典の対応表](phase6d-sources.md) · [再現手順](../development.md#phase-6dの先行評価)

## 見本と結果

各リンクは固定ルールで作った**検査用の見本**です。停止時は検証器が生成物を返さないため、
検証とは別に同じソースの静的解析結果から生成しました。公開候補はありません。
見本の誤記は公開判定の根拠から独立して採点しています。

| 見本 | 掲載の用途違反等 / 照合した事実 | 主要機能 / 代表宣言 | 概要の文字数 | 80字超の行 | 停止理由 |
| --- | ---: | ---: | ---: | ---: | --- |
| [gs-rest-service](experiments/phase6d/rest/README.md) | 0/3 | 1/1 | 76 | 0 | 抽出に未解決あり |
| [gs-batch-processing](experiments/phase6d/batch/README.md) | 0/5 | 0/2 | 125 | 0 | 抽出に未解決あり |
| [JSON-java](experiments/phase6d/json/README.md) | 0/6 | 1/3 | 52 | 0 | 入力の安全検査 |
| [jsoup](experiments/phase6d/jsoup/README.md) | 0/6 | 1/3 | 79 | 0 | 入力の安全検査 |
| [guava](experiments/phase6d/guava/README.md) | 7/16 | 0/4 | 166 | 3 | 入力の安全検査 |
| 全体 | **7/36** | **3/13** | — | 3 | 5件停止 |

全例に7見出しがあります。概要は改行を空白に置き換え、バッククォートを除いた文字数です。
長い行は図も含め原文で数えました。BatchとGuavaの概要は120字を超えました。
人が読んだときの自然さ、理解時間、業務説明の完全性、実行時の挙動は全件未測定です。

### 7欄ごとの生成と検証

数字は見本の引用数で、0は未確認の表示です。右側は検証器の最終状態です。
「済」は欄単体の検証成功、「欠」は根拠不足、「未」は安全検査で停止したため未検査です。
公開判定への入力では順に PASS、MISSING、FAIL となります。

| 対象 | 技術 | 概要 | 機能 | ディレクトリ | 図 | ビルド | テスト |
| --- | --- | --- | --- | --- | --- | --- | --- |
| REST | 2 済 | 2 済 | 3 済 | 1 済 | 0 欠 | 0 欠 | 0 欠 |
| Batch | 1 済 | 2 済 | 5 済 | 1 済 | 0 欠 | 0 欠 | 0 欠 |
| JSON-java | 2 未 | 2 未 | 5 未 | 2 未 | 0 未 | 0 未 | 0 未 |
| jsoup | 2 未 | 2 未 | 5 未 | 2 未 | 0 未 | 0 未 | 0 未 |
| Guava | 2 未 | 2 未 | 5 未 | 7 未 | 5 未 | 0 未 | 0 未 |

RESTとBatchはMarkdownlintが通りましたが、再解析後も `extraction_gap` が残り停止しました。
ほかの3件は `unsafe_name` により `unsafe_input` で停止し、外部の構文検査には渡していません。
この診断だけで秘密値の存在は確定しません。全件で対象一致は真、実行確認は偽、
公開判定の安全性は偽です。証明不足だけなら部分版になり得ますが、停止条件を優先します。

## 解析の規模と未解決

[取得記録](../fixtures/oss/pins.json) に40桁のSHA、範囲、アーカイブのSHA-256を記録しました。
Springの2件は `complete/` をルートにし、ほかはリポジトリのルートから解析しました。
ファイル数とバイト数は範囲内の通常ファイル全体、目録はスキャナが採用したファイル数です。

| 対象 | ファイル | 目録 | バイト | 解析 ms | 最大RSS MiB | 事実 | 未解決 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| REST | 15 | 6 | 130,919 | 1.47 | 37.70 | 5 | 1 |
| Batch | 20 | 8 | 131,632 | 2.18 | 37.56 | 5 | 3 |
| JSON-java | 116 | 83 | 1,459,845 | 70.95 | 45.41 | 81 | 7 |
| jsoup | 330 | 208 | 3,450,332 | 197.58 | 48.88 | 163 | 13 |
| Guava | 3,276 | 3,187 | 36,604,397 | 2,298.18 | 120.02 | 3,063 | 47 |

macOS 27.0.1 arm64、Python 3.13.16で各1回の記録です。リポジトリごとに新規プロセスを起動し、
最初のスキャンと抽出だけを `perf_counter_ns` で計測しました。
最大RSSはプロセス起動から解析終了までの `ru_maxrss` で、ライブラリと展開を含みます。
通信、検証時の再解析、生成、外部構文検査は計測区間外です。所要時間の分布と一括実行時のメモリは未測定です。

| 対象 | 未解決の内訳 |
| --- | --- |
| REST | unresolved_parent 1 |
| Batch | unresolved_parent 1、unresolved_batch_builder 2 |
| JSON-java | unsafe_name 6、profiles_not_evaluated 1 |
| jsoup | unsafe_name 9、unresolved_dependency 2、profiles_not_evaluated 1、unresolved_management 1 |
| Guava | unsafe_name 20、invalid_java 13、profiles_not_evaluated 4、unresolved_java_version 4、unresolved_parent 3、unresolved_dependency 3 |

## 欠落と誤記の原因

[事前に固定した13件](../fixtures/oss/features.json) は入口となる宣言の小さな標本です。
RESTはHTTP操作、Batchは別々に宣言されたJobとStepのBean、ライブラリは代表的な公開型を選びました。
BatchはJobとStepそれぞれの検出を調べるため2件とし、実行時の名前や接続は採点していません。
この標本は合成ベンチマークの機能グループと合算しません。

- RESTは `GET /greeting` を掲載しました。外部の親POMはローカルだけでは解決できません。
- Batchは設定クラスを紹介しても、Job・StepのBeanを両方落としました。Builderから固定名を取り出せず、型名だけの説明にとどまります。
- JSON-javaは `JSONArray` を掲載しました。`JSONObject` は選定漏れです。`JSONTokener` は名前に対する安全検査で解析目録から外れます。
- jsoupは `Jsoup` を掲載し、`Document` と `Element` は抽出後に選定から漏れました。例外型などが先に並びます。
- Guavaは `Preconditions` に `invalid_java` が出て、ほかの3型は `guava/src/` で用途が `unknown` でした。
  一方、[通常版](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/guava-tests/pom.xml#L132-L138) と
  [Android版](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/android/guava-tests/pom.xml#L132-L138)
  のPOMは `benchmark` を `add-test-source` で登録します。そこから本番機能として5型と図のJava参照2本を載せたため用途違反7件です。
  図のMaven依存3本は直接宣言の向きを照合しました。テスト用の2本について実際のクラスパスは未測定です。

欠落10件の内訳は抽出漏れ4、用途未確定3、選定漏れ3です。
[独立した照合](../tools/oss_reference.py) は掲載事実をIDで重複除外し、同じ事実の掲載先の一つでも
用途違反なら1件と数えます。実在するファイルの場所だけの紹介は本番機能の主張に数えません。
Javaではファイル、行、パッケージ、公開型の種類やHTTP宣言、MavenではPOMの存在、
直接依存のgroupId・artifactId・版・scopeと向きを確認します。版は直接値、親からの継承、単純な `${project.version}` に限定し、同じgroupIdとartifactIdを持つ通常版とAndroid版を区別します。全36件でこの範囲を採点できました。
静的照合で判別できない形式は未測定として分母から除きます。
全バージョンの解決、プロファイル有効化、実際に配布される型、自由文全般の正しさは保証しません。

## 改善の順序

1. **用途の誤りを先に止める。** Guavaの2種類のソース配置を合成ケースにし、テスト用追加パスと非標準の本番パスを識別する。
   同じ型が複数モジュールにある場合の参照先も再確認する。目標は今回の用途違反7件の解消。
2. **安全検査の停止理由を切り分ける。** 生の値を記録せず、ファイル名・対象外の資材・本文の疑いを分離する。
   危険な入力が外部ツールに渡らない回帰テストを先に作る。キーワードの一括許可は行わない。
3. **未解決を小さく再現する。** 外部親、BatchのBuilder、Java構文エラーを個別に調べる。
   親を取得する場合は別の承認済み入力とし、評価中のビルド実行や外部解決を避ける。
4. **代表機能の選び方を比較する。** 用途が確定した候補で入口の型と補助型を区別し、同じ予算で掲載漏れと概要の長さを再測定する。
5. **実行証明は別経路で検証する。** 今回は取得対象外。前段の停止原因を解消しても、同一条件の実行を確認するまでビルド・テストは未確認に保つ。

[評価仕様](evaluation.md) · [開発ガイド](../development.md)
