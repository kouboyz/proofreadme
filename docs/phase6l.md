# Phase 6l　ルールとAIを組み合わせた主要機能の選定

**合成では、1件を保護するD1で予約取消・住所・イベントの欠落を防ぎ、必須機能を毎回24/30件掲載できました。**
一方で、Cが掲載した料金計算が落ち、最重要は16/20件でした。固定OSSではBatchのStepが落ち、
D1・D2とも代表機能はCの10/13件から9/13件に減りました。**通常生成はAを維持します。**

次の[Phase 6m](phase6m.md)では、AIの選定後に欠けた機能だけを補う方法を調べました。

[合成の比較](experiments/phase6l/synthetic/comparison.json) ·
[合成の選定記録](experiments/phase6l/synthetic/recording.json) ·
[固定OSSの比較](experiments/phase6l/oss/comparison.json) ·
[固定OSSの選定記録](experiments/phase6l/oss/recording.json) ·
[再現手順](../development.md#phase-6lの再現手順)

## 何を比べたか

起点はmainの `5f49714b8c8f1ddee0fc79ca53dcd08f3bdda046` です。
[Phase 6k](phase6k.md)と同じ合成10件の95候補、[固定OSS5件](../fixtures/oss/pins.json)の
703候補を使い、全方式を測り直しました。両集合ともスナップショット、解析結果、候補の順序と出典、
モデルと設定が前回の記録と一致しました。合成とOSSの採点は別々です。

| 方式 | 主要機能の選定 |
| --- | --- |
| A `rules` | 固定ルールの先頭5件 |
| B `diverse` | モジュールや宣言種別、パッケージ、名前の偏りを抑える |
| C `staged` | 群ごとにAIが最大5件ずつ通過させ、統合して繰り返す |
| D1 `protect_one` | 固定ルールから最大1件を先に確保し、残りを段階選定 |
| D2 `protect_two` | 同じ規則で最大2件を先に確保し、残りを段階選定 |

[保護条件と順位](generation.md#phase-6lの保護規則)と[目標](benchmark.md#phase-6lの比較範囲)を
実測前の `ef0dae7` で固定しました。Aに載る宣言から、Job、パラメーター付きHTTP操作、
パッケージ名に対応する公開型、複数の関連型と名前を共有する公開型を優先します。
根拠は検証済みの候補だけです。対象名の辞書、手書き正解、優先度、得点は選定に使いません。
保護IDを初回からAIの入力から外し、最終要求だけ5件から実保護数を引きます。
全候補が5件以下なら全件掲載し、AIを呼びません。概要など他の6欄とSVGはAに固定しました。

2026年12月24日（日本時間）、Darwin arm64、Python 3.13.16、Ollama 0.40.22で実行しました。
ローカルの `qwen4:35b-a3b-nvfp4` を使い、温度0、文脈4,096、出力上限128、
思考出力とストリーミングは無効です。指示、スキーマ、再試行の余裕を含めて3,500バイト以内としました。
合成、固定OSSの順で、各集合ともシード11、23、47ごとにA・B・C・D1・D2を逐次実行しました。
選定のキャッシュ、外部推論API、対象のビルド・コード実行は使っていません。

## 合成10件

全150件を採点できました。各回の抽出は29/30件、概要優先は8/16件、概要形式は9/9件です。
掲載可能な42欄を維持し、未解決、出典不明、未測定の掲載事実は0件でした。
表はシード11、23、47の順です。Aからの欠落は、各ケースでAが正しく掲載した必須グループを数えます。

| 方式 | 必須 /30 | 最重要 /20 | Aから欠落 /回 | 誤記 / 掲載事実（3回計） | 掲載順と概要の3回一致 |
| --- | ---: | ---: | ---: | ---: | ---: |
| A | 18、18、18 | 11、11、11 | 0 | 0/162 | 10/10 |
| B | 21、21、21 | 14、14、14 | 3 | 0/168 | 10/10 |
| C | 22、23、22 | 17、18、17 | 3 | 0/171 | 9/10 |
| D1 | 24、24、24 | 16、16、16 | 0 | 0/165 | 10/10 |
| D2 | 23、23、23 | 15、15、15 | 0 | 0/165 | 10/10 |

### ケース別の増減

既存5件と候補0件の `sparse` は全方式で同じです。既存の `mixed` のCSV出力は未抽出のままです。
残り4件はどれも1段階で選びました。表の「＋」「−」は必須グループの増減で、
座標変換の差だけはCが `Geocoder` を載せたシード23に限ります。

| ケース | BがAから落とした機能 | CがAから落とした機能 | D1のCとの差 | D2のCとの差 |
| --- | --- | --- | --- | --- |
| api-many | なし | 予約取消 | ＋予約取消 | ＋予約取消、−確定 |
| batch-many | 検針値収集 | なし | −料金計算 | なし |
| library-many | 座標 | 住所 | ＋住所、−座標変換（23） | ＋住所、−座標変換（23） |
| mixed-skew | イベント | イベント | ＋イベント | ＋イベント、−発送 |

D1の必須掲載率は80.0%、D2は76.7%です。D1はCから毎回3件を回復し、1〜2件を失いました。
D2も3件を回復しましたが、2〜3件を失いました。回復した3件はいずれも最重要の対象外です。
Cから落ちた機能はすべて最重要です。そのため最重要の掲載率はD1が80.0%、D2が75.0%にとどまりました。

### 保護の内訳

| ケース | D1の保護IDと宣言 | D2で加わるIDと宣言 |
| --- | --- | --- |
| API | 1 予約のDELETE | 2 `guests` のDELETE |
| Batch | 1 `archiveReceipts` | 2 `collectReadings` |
| Library | 1 `Address` | 該当なし |
| 複合 | 3 イベントのGET | 4 ラベルのGET |

各回ともD1は4ケース4枠のうち3枠、D2は4ケース7枠のうち4枠が必須機能でした。
どちらもCが落とした機能に対応したのは3枠です。D2で加わる収集JobはCにもあります。
`guests` の削除、ラベル取得、アーカイブJobは正しい宣言でも必須機能の得点にはなりません。
[保護と増減の採点](evaluation.md#phase-6lの保護と増減の採点)では、これらを誤記と区別しています。

### READMEでの違い

[複合のC](experiments/phase6l/synthetic/staged/mixed-skew/README.md)から
[D1](experiments/phase6l/synthetic/protect_one/mixed-skew/README.md)への差分です。
発送Jobを残してStepを外し、必須5グループすべてを掲載できました。

```diff
 - `api` の HTTP マッピング `GET /parcels`
+- `api` の HTTP マッピング `GET /parcels/{id}/events`
 - `api` の HTTP マッピング `POST /parcels`
 - `batch` の Job `dispatchParcels`
-- `batch` の Job `dispatchParcels` に Step `prepareDispatch` を定義
 - `common` の公開レコード `model.Parcel`
```

[D2](experiments/phase6l/synthetic/protect_two/mixed-skew/README.md)はさらにラベルを保護し、
発送Jobも外れました。[予約のD1](experiments/phase6l/synthetic/protect_one/api-many/README.md)から
[D2](experiments/phase6l/synthetic/protect_two/api-many/README.md)でも次の交代があります。

```diff
+- HTTP マッピング `DELETE /reservations/{id}/guests/{guestId}`
-- HTTP マッピング `POST /reservations/{id}/confirm`
```

[経路ライブラリのD2](experiments/phase6l/synthetic/protect_two/library-many/README.md)は1枠だけ保護し、
残り4枠をAIが選びます。D1と同じ結果でした。
[BatchのD1](experiments/phase6l/synthetic/protect_one/batch-many/README.md)
では、Cの `rateReadings` が `purgeDrafts` に替わりました。保護した `archiveReceipts` は
もともとCにもあり、保護対象を入力から外すことで、残る候補の選ばれ方も変わりました。

## 固定OSS5件

3回とも代表宣言の抽出は12/13件で、下表の掲載数も同じでした。未抽出を分母に含めています。
75件すべてを採点し、出典不明と未測定の掲載事実は各0件でした。

| 対象 | 候補 | 抽出 | A | B | C | D1 | D2 | D1・D2の保護IDと宣言 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| REST | 3 | 1/1 | 1 | 1 | 1 | 1 | 1 | 全件掲載 |
| Batch | 6 | 2/2 | 2 | 2 | 2 | 1 | 1 | 1 `importUserJob` |
| JSON-java | 24 | 3/3 | 0 | 2 | 3 | 3 | 3 | なし |
| jsoup | 69 | 3/3 | 1 | 1 | 3 | 3 | 3 | 3 `Jsoup` |
| Guava | 601 | 3/4 | 0 | 0 | 1 | 1 | 1 | なし |
| 合計 | 703 | 12/13 | 4 | 6 | 10 | 9 | 9 | 各2件 |

| 方式 | 代表機能 | Aからの欠落 /回 | 誤記 / 掲載事実（3回計） | 掲載順の3回一致 |
| --- | ---: | --- | ---: | ---: |
| A | 4/13（30.8%） | なし | 0/117 | 5/5 |
| B | 6/13（46.2%） | なし | 0/132 | 5/5 |
| C | 10/13（76.9%） | なし | 0/135 | 3/5 |
| D1 | 9/13（69.2%） | BatchのStep | 0/138 | 5/5 |
| D2 | 9/13（69.2%） | BatchのStep | 0/138 | 5/5 |

D1・D2の保護は各回2ケースで各1枠です。どちらも代表機能ですが、Cも掲載していたので保護による上積みは0件です。
Aからは[JSON-java](experiments/phase6l/oss/protect_one/json/README.md)で3件、jsoupで2件、
Guavaで1件が増えました。Cとの代表機能の差は、BatchのStepの欠落1件だけです。

[BatchのC](experiments/phase6l/oss/staged/batch/README.md)から
[D1](experiments/phase6l/oss/protect_one/batch/README.md)・[D2](experiments/phase6l/oss/protect_two/batch/README.md)
への差分です。Jobを保護した後、残る5件からAIが公開型4件を選びました。
`step1` は概要に残りますが、主要機能の得点には入りません。

```diff
-- Step の Bean 宣言メソッド `step1`
 - 公開クラス `com.example.batchprocessing.BatchProcessingApplication`
+- 公開クラス `com.example.batchprocessing.JobCompletionNotificationListener`
```

公開判定v0では各回461件の未解決が残り、全方式で5件とも `extraction_gap` によるREJECTでした。
構文検査は通過しました。採点対象は診断用の見本です。未掲載の全事実の正確性と、対象の実行結果は未測定です。

### Guavaの選定段階

C・D1・D2の全9試行で、どの段階にどの代表宣言が残ったかは同じでした。
A・Bは最初の601件から5件を選ぶ1段階で、代表宣言は0件です。

| 段階 | 候補数 | AI要求 /試行 | 抽出済みの残存 | 残った代表宣言 |
| --- | ---: | ---: | ---: | --- |
| 入力 | 601 | 0 | 3/3 | ImmutableList、CacheBuilder、MoreExecutors |
| 1 | 175 | 35 | 2/3 | ImmutableList、CacheBuilder |
| 2 | 60 | 12 | 1/3 | ImmutableList |
| 3 | 20 | 4 | 1/3 | ImmutableList |
| 4 | 5 | 1 | 1/3 | ImmutableList |

`Preconditions` は未抽出で、選定の機会がありませんでした。Aの先頭5件に保護条件を満たす候補はなく、
D1・D2でも各試行52要求を独立に実行しました。

### 一致率の解釈

Cではシード11だけ、[Guava](experiments/phase6l/oss/staged/guava/README.md)の
`TypeToken` が[シード23](experiments/phase6l/oss/staged/guava-23/README.md)・47の
`ImmutableMap` に代わって掲載されました。jsoupでも[シード11](experiments/phase6l/oss/staged/jsoup/README.md)
の `Selector` と[シード23](experiments/phase6l/oss/staged/jsoup-23/README.md)・47の
`Parser` が入れ替わります。いずれも代表機能の得点は同じです。

D1・D2は[Guava](experiments/phase6l/oss/protect_one/guava/README.md)で
`ImmutableMap` を、[jsoup](experiments/phase6l/oss/protect_two/jsoup/README.md)で
`Parser` と `Selector` を毎回掲載しました。
ただし、Guavaのシード11の第1段階では、35群とも要求のハッシュが3方式で同じなのに、
3群目でC・D2はID 43、D1はID 50を通過させています。
保護なしでも応答が変わるため、今回の5/5件一致を保護の効果とは断定できません。

## 時間・要求数・費用

各集合で3回分の合計です。候補を渡してから検証済みの描画が完了するまでを測り、解析、採点、
保存、公開判定、再生は含めません。追加秒は同じ集合のAとの差を予定件数で割った値です。

| 集合 | 方式 | 予定件数 | AI要求 | 入力トークン | 出力トークン | 秒 | 追加秒/件 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 合成 | A | 30 | 0 | 0 | 0 | 0.034 | 基準 |
| 合成 | B | 30 | 0 | 0 | 0 | 0.033 | −0.00004 |
| 合成 | C | 30 | 12 | 7,245 | 186 | 10.940 | 0.364 |
| 合成 | D1 | 30 | 12 | 6,996 | 153 | 4.132 | 0.137 |
| 合成 | D2 | 30 | 12 | 6,783 | 129 | 3.502 | 0.116 |
| OSS | A | 15 | 0 | 0 | 0 | 0.926 | 基準 |
| OSS | B | 15 | 0 | 0 | 0 | 0.926 | −0.00003 |
| OSS | C | 15 | 177 | 108,162 | 3,813 | 78.108 | 5.145 |
| OSS | D1 | 15 | 177 | 108,042 | 3,801 | 64.586 | 4.244 |
| OSS | D2 | 15 | 177 | 108,047 | 3,801 | 60.841 | 3.994 |

全567要求で初回失敗・再試行・最終失敗・固定への復帰は0件です。
Ollamaの `prompt_eval_count` と `eval_count` を合計し、最大の入力は775トークンでした。
最初のAI要求を含む合成CのAPIは6.922秒、続く2回は0.313秒と0.274秒です。
順番を固定したため、起動や初回処理の影響を切り分けられず、所要時間の差だけでは方式の優劣を判断できません。
ローカルの計算資源の円単価は不明で、全方式の費用と追加10円以内の条件は未測定です。

## 採用判断と次の課題

- D1・D2は合成で毎回、Aの必須・最重要・概要優先、掲載可能な欄と概要形式を維持しました。
  最重要が増えた追加ケースはD1が3件、D2が4件です。必須23/30、誤記0件、合成の独立一致9/10、
  平均追加30秒以内は達成しました。**最重要18/20とOSSの10/13は未達**です。
- OSSの従来目標8/13は上回りましたが、AのStepを失い、ケース別非劣化に失敗しました。
  合成の[従来の採用条件](benchmark.md#phase-4で採用を検討する条件)も費用を判定できません。
  概要を変更しておらず、読みやすさの盲検評価は対象外です。通常生成の選定と公開判定v0を維持します。
- 保存した選定の再生は**合成150/150、固定OSS75/75、合計225/225件（100%）**で一致しました。
  独立試行の一致率とは区別します。次の実験では、同じ種類の操作を2枠保護する影響や、Jobを除いた
  入力からStepを選ぶ難しさを、未使用の合成例でも検証する必要があります。
  Guavaでは、早期に落ちる宣言を検証するため、候補の分け方と同一要求での変動を分けて測る必要があります。

## レビューと回帰検証

選定の境界、根拠と安全性、評価の独立性を3者が個別にレビューしました。
別パッケージの型を同じまとまりに数える問題を[小さな例](../tests/test_protected.py)で再現し、
同じモジュール・パッケージに限定しました。固定に復帰した組の比較と、モデルの照合に失敗した場合の
目標判定を保留し、[故障注入](../tests/test_hybrid_experiment.py)と
[手計算のテスト](../tests/test_protection_scores.py)で確認しました。

実測は `87b1215` で行いました。修正後の実装で保護、提示列、選定と採点を再計算し、
実測時の全記録・比較JSON・見本とバイト単位で照合しました。修正による差分はありません。
[保存物の検査](../tests/test_phase6l.py)はモデルやOSSアーカイブなしでも実行できます。

全1,392テスト、実構文検査を有効にした429テスト、Ruffの検査と整形確認、Pythonの構文検査を通過しました。
Phase 1〜3.5の再実行・再採点、固定基準と図、Phase 4・5cの750件の再生、Phase 5b・5dの
保存物と判定、Phase 6bの変異検出を再確認しました。Phase 6kの135件も旧形式のまま再生でき、
固定OSSのAの見本はPhase 6jと一致しました。
