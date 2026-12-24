# Phase 6g　GuavaのJava import参照を独立に照合

[Phase 6f](phase6f.md)で未測定だった2件を、参照元のimport文と参照先の型宣言から確認しました。
公開OSS5件の見本で**照合できた掲載事実は34件から36件に増え、未測定は2件から0件になりました**。
5件の見本とバッジは変更前と同一です。代表宣言の掲載は3/13件で、公開判定は全件REJECTのままです。

## Guavaの2件の出典

[アーキテクチャ欄を含む見本](experiments/phase6g/guava/README.md)の各参照を、
固定コミット `43fd13441dc6637fd669d27ebe12fe000eb956d6` 上で確認しました。
表の左側のモジュールが右側の型を明示的にimportしています。

| 参照元とimport行 | 完全修飾名 | 通常版 `guava` の型宣言 |
| --- | --- | --- |
| `guava-testlib` の [MultisetSerializationTester.java 23行](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/guava-testlib/src/com/google/common/collect/testing/google/MultisetSerializationTester.java#L23) | `com.google.common.collect.Multiset` | [Multiset.java 95行](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/guava/src/com/google/common/collect/Multiset.java#L95) の公開インターフェース |
| `guava-gwt` の [LocalCache.java 25行](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/guava-gwt/src-super/com/google/common/cache/super/com/google/common/cache/LocalCache.java#L25) | `com.google.common.base.Ticker` | [Ticker.java 31行](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/guava/src/com/google/common/base/Ticker.java#L31) の公開クラス |

`guava-testlib` はテスト支援ライブラリです。参照元はこのライブラリ自身の本番ソースで、
[親POM](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/pom.xml#L150-L151)
が指定する `src` 配下にあります。
GWT側の参照元は `src-super` 配下です。参照先にはどちらもAndroid版の同名型があります。
Phase 6fの[対象範囲](architecture.md#android-javaの扱い)を維持し、直下の `android/` 配下のJavaを除きました。

## 固定した5件での比較

[変更前のmain](https://github.com/kouboyz/proofreadme/tree/21774008a6e4c80bdf21139e0acb8f2df206d70b)で
[Phase 6fの比較結果](experiments/phase6f/comparison.json)と見本を再現してから、
[独立照合](evaluation.md#phase-6gのjava参照の照合)を追加しました。
[コミット・範囲・アーカイブ](../fixtures/oss/pins.json)と[代表宣言13件の出典](../fixtures/oss/features.json)を固定し、
当初の比較では解析・生成・検証・公開判定を固定しました。対象のコード、ビルド、フックの実行、
外部へのソース送信、CI実行証明の付与はありません。

| 検査用の見本 | 誤記 / 照合事実　変更前 → 後 | 未測定　変更前 → 後 | 代表宣言の掲載 | 停止理由 |
| --- | ---: | ---: | ---: | --- |
| [REST](experiments/phase6g/rest/README.md) | 0/3 → 0/3 | 0 → 0 | 1/1 | extraction_gap |
| [Batch](experiments/phase6g/batch/README.md) | 0/5 → 0/5 | 0 → 0 | 0/2 | extraction_gap |
| [JSON-java](experiments/phase6g/json/README.md) | 0/6 → 0/6 | 0 → 0 | 1/3 | unsafe_input |
| [jsoup](experiments/phase6g/jsoup/README.md) | 0/6 → 0/6 | 0 → 0 | 1/3 | unsafe_input |
| [Guava](experiments/phase6g/guava/README.md) | 0/14 → 0/16 | 2 → 0 | 0/4 | unsafe_input |
| **合計** | **0/34 → 0/36** | **2 → 0** | **3/13** | **REJECT 5件** |

[変更後の比較JSON](experiments/phase6g/comparison.json)では全5件を採点し、評価不能は0件でした。
ファイル数、抽出事実2,638件、未解決375件とその理由、7欄の生成・検証結果、公開判定はすべて変更前と一致します。
Guavaは安全検査で停止し、7欄の検証は未実施です。見本の独立採点は公開判定に使いません。

[変更前の計測](experiments/phase6g-before-metrics.json)と[変更後の計測](experiments/phase6g/metrics.json)には、
解析時間と解析終了時点までのプロセスの最大RSSを保存しました。独立照合自体の負荷と文章の自然さは未測定です。
[再現手順](../development.md#phase-6gの再現手順)で計測値を除く2回の出力が一致します。

## 追加レビューでの再評価

本番ルートを `src` としたとき、`other/src/org/example/Value.java` の `example` が
サンプル扱いになり、`core` にもある `org.example.Value` への参照を一意と誤認しました。
[合成テスト](../tests/test_oss_imports.py)では、競合の追加で図の参照を保留し、
修正前の参照を独立に採点すると `unchecked` になることを確認しました。
`core` 側だけを削除すると `other` への参照が残り、古い向きは `wrong_target` になります。
解析器はJava構文木、評価器は元のソースの字句とPOMから、それぞれパッケージの範囲を確認します。

修正前の `c0c812f` と修正後で固定5件を各2回測定しました。
Guavaの2組の出典に競合はなく、時間・最大RSSを除き比較JSON、README、バッジは一致しました。
誤記0/36件、未測定・評価不能とも0件、代表宣言の掲載3/13件、REJECT 5件です。
旧版の保存物だけでは分類を訂正できないため、元ソースから再解析してください。

### 生成物名と本番パッケージの再検査

`972d2bb` で残った誤掲載を[本番ルートのテスト](../tests/test_maven_production_sources.py)と
[独立採点のテスト](../tests/test_oss_imports.py)で再現しました。
`org.build`、`org.generated`、`org.target` と、ルートが `code` の `test.java.util` を含みます。
合成reactorで `org.build.Value` を1件から2件に増やすと、修正前の COMPLETE から
`ambiguous_import` による REJECT に変わります。本物の生成物を加えただけなら COMPLETE のままです。

独立採点では、深い本番ルートでも宣言されたパッケージを変更すると用途を再確認します。
`src/test/app` と `package test.app;` の組は本番ルートが `src` なら公開型と参照の両方が
`supported` になり、誤記は1/4件から0/4件に変わりました。テスト指定が明確なら、
親を解決できなくても `test_source` として誤記に数えます。

`972d2bb` と修正後で固定5件を各2回評価しました。Guavaの2件は同名の本番宣言が増える条件に該当せず、
誤記0/36件、未測定・評価不能0件、代表宣言の掲載3/13件、REJECT 5件を維持しました。
計測値以外の保存結果に差分はありません。

## 測定範囲と残る課題

- 確認したのは見本に掲載された2件の静的な参照です。コンパイル時のクラスパスや実行時の利用は未測定です。
  ワイルドカード、static import、複数行の宣言など未対応の表記や、一意性が不明な参照は未測定に残します。
- Guavaの代表4型のうち3型は掲載順で主要機能の枠から漏れ、1型は未抽出です。
  次は掲載上限を維持した選定改善と、未抽出の原因の切り分けが必要です。
  公開に向けては5件の停止理由を個別に検証する課題も残ります。
