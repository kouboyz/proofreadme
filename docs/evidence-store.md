# Evidence Storeの読み方

1ファイルに1リポジトリの1入力分を保存します。解析実行の例です。

```sh
uv run --offline python -m proofreadme analyze \
  --repo fixtures/analysis/reactor/source --repository ledger \
  --output reports/evidence.json
```

`facts` から対象モジュールと用途を選び、`evidence_id` と同じ `id` を持つ `evidence` を引きます。
たとえばこの入力では、
次の事実から [Accounts.java の13行目](../fixtures/analysis/reactor/source/api/src/main/java/demo/web/Accounts.java#L13)
にある `find` メソッドをたどれます。以下ではIDの後半と他のレコードを省略しました。

```json
{
  "schema_version": "1",
  "repository": "ledger",
  "snapshot": "b821c192…",
  "facts": [{
    "id": "f_db36fec7…",
    "module": "api",
    "fact_type": "endpoint",
    "usage": "production",
    "scope": null,
    "subject": "demo.web.Accounts",
    "relation": "declares",
    "object": "GET /accounts/{id}",
    "command": null,
    "evidence_id": "e_d40ebd8b…"
  }],
  "evidence": [{
    "id": "e_d40ebd8b…",
    "file": "api/src/main/java/demo/web/Accounts.java",
    "line": 13,
    "symbol": "find",
    "extractor": "java",
    "version": "1",
    "technology": "Spring MVC"
  }]
}
```

## データの単位

| 項目 | 意味 |
| --- | --- |
| `repository` | 呼び出し側で指定する論理名。既定の `local` は単体試行用。比較・集約では一意の固定名を使う |
| `snapshot` | 解析した内容のハッシュ、対象パス、ディレクトリ、スキャン診断から計算したSHA-256 |
| `directories`, `modules`, `files` | 相対パスと物理モジュールの目録。用途、言語、ビルドツールも記録 |
| `facts` | 対象モジュール、用途、種類、主語・関係・対象、任意のscopeとコマンド、出典への参照。出典を共有する事実もある |
| `evidence` | 相対パス、行番号（1始まり）、シンボル、抽出器名・規則版、関連技術 |
| `unresolved` | 相対パス、必要に応じ行番号、理由コード。未解決のまま本番の事実に昇格させない |
| `excluded_inputs` | 対象外と確認したテスト用 CSV、テストデータ用ディレクトリ、定義ファイル、Excel の一時ファイルの診断。該当なしならキーを省略 |

目録に入れられない名前やリンクなどは、診断に `target`（種類）と `usage`（用途）を記録します。
名前を保留した場合は `file` に検査済みの親ディレクトリだけを残します。
診断の用途にも Maven の本番・テスト用ルートを適用します。たとえば
`testSourceDirectory` が `qa` の場合、`qa/Broken file.java` の診断は
`file=qa`、`usage=test` です。名前の違反による検証の停止条件は変わりません。
[対象外の判定条件](architecture.md#信頼境界と運用)を満たした CSV も診断をスナップショットに含めます。
元の名前や本文は含めないため、同じ場所で同じ種類・件数の対象外データを差し替えても識別できません。
診断は [検証レポート](verification.md#入力診断の読み方)の匿名 ID と照合できます。
固定済みの実験を再生できるよう、Java 抽出器の版と既存の ID 計算式は維持しています。
新しい診断を含む結果や同名型の解決結果を利用するには、同じバージョンの Proofreadme で元のソースから
再解析し、取得記録のスナップショットも再照合してください。

`snapshot` はGitのコミットや対象外ファイルの内容を含みません。
XMLとCIの行番号は `null` で、要素の値や実行IDで探します。
未解決の理由には `invalid_pom`、`unresolved_dependency`、
`unresolved_endpoint`、`invalid_ci` などがあります。

事実の `usage` は production、test、sample、generated、build、unknown です。
ファイル目録に限り、[対象外のAndroid Java](architecture.md#android-javaの扱い)を `excluded` とします。
用途が不明な `unknown` と区別し、対象外ファイルからJavaの事実を作りません。
旧版の読み込み側は `excluded` を扱えないため、新しい解析器と生成器を組み合わせてください。
用途の判定はファイルの配置と宣言に基づきます。テスト用Kafkaの宣言は `scope=test`、`usage=test` になります。
技術名だけを集めるとテスト用途が混入するため、必ず対応する事実で用途を絞ります。

## 関係の違い

| 関係 | 読み取れること |
| --- | --- |
| `maven_project`, `aggregates`, `inherits` | 自身の座標、集約元から子、子から継承元。集約と継承は個別に判定 |
| `java_release`, `java_source`, `java_target` | Mavenのコンパイラ設定 |
| `java_version` | MavenプロパティのJavaバージョン設定 |
| `java_sources` | モジュールに適用する本番ルート。宣言元POMと正規化した相対パスを記録 |
| `declares_dependency`, `depends_on` | 依存宣言の座標と、同じ座標をスキャン内で一意に特定できたモジュールへの依存 |
| `imports_bom` | 管理依存で取り込んだローカル BOM への参照。ビルド設定上の関係 |
| `mentions_module` | 未解決の集約宣言で名指しされたローカルモジュール。手順を保留する範囲の確認に限定 |
| `imports` | importを持つモジュールから型を宣言したモジュールへの参照。実際の呼び出しは未確認 |
| `declares_class`, `declares_interface`, `declares_record` | 公開型の宣言 |
| `declares` | HTTPマッピングの宣言 |
| `defines_job`, `has_step`, `defines_step` | XMLのJobと配下のStep、Builderの明示名 |
| `declares_job_bean`, `declares_step_bean` | Job・Stepを返すBean宣言メソッド名 |
| `defines_command`, `recorded` | コマンド定義、実行記録。実行の有無を区別 |

`bom_import` は、ローカル BOM の管理依存を使う直接依存がなくても記録します。
未解決の設定がどのビルド単位に影響するかを確認するために使います。
この参照だけでは利用技術や本番モジュール間の依存図に加えません。

Mavenプロパティやコンパイラプラグインの設定から実行JDKのバージョンは分かりません。

`lifecycles` はモジュール単位にパッケージ形式、ビルドとテストのフェーズ候補、
明示的なプラグイン設定の有無、プロファイル、保留理由、参照した POM を記録します。
`replaced_tests` が真なら、既定のテスト配置だけからテスト手順を導きません。
`profile_modules` は明示したプロファイルを解決したローカルの POM の所属先です。
`wrappers` は実行権限がある `mvnw` の設置先です。解析対象の Wrapper は内容のハッシュと
モードをスナップショットに含め、原文を保存しません。`maven_overrides` は
`.mvn/maven.config`・`.mvn/jvm.config`・`.mvn/extensions.xml` などがある場所です。
これらの内容を読まず、存在する場合は影響する範囲のコマンド推定を保留します。

Maven がテスト用に登録したディレクトリで Java ソースを確認した場合は、
`files[].test_root` にそのファイルを含む最も近い登録先を記録します。
標準配置の `src/test/java` は登録がなくてもテスト用として扱います。
空の配置先や依存の宣言だけからテストの存在を推定しません。

`settings` は明示されたパッケージ形式、コンパイル設定、JUnit Jupiter の `@Test` を
モジュール、値、出典ファイル、行とともに記録します。プロパティを直接参照する場合は
その定義行も記録します。`java.version` だけではコンパイル対象を示しません。

親の解決失敗や、未選択のプロファイルとの競合でコンパイル設定を確定できない場合は、
対象 POM に直書きされた `maven.compiler.target` などの値と宣言行を
`declaration_only: true` で保存します。親の解決に失敗した場合の `packaging` も同様です。
この記録から `java_version` の事実や実行コマンドを作りません。

`entries` は本番の公開クラスの事実・出典 ID と `main` の位置を持ちます。
`String[]` と `String...` は、要素型が `java.lang.String` と確認できる場合に同じ入口として扱います。
継承・インターフェース実装があっても、クラス自身が宣言した入口を記録します。
親からの継承だけでは入口を追加せず、継承先の同名メソッドが関わり得る呼び出しは保留します。
`calls` は同じモジュールで確認した直接呼び出しの位置とメソッドの宣言位置、
`transfers` は戻り値を渡す側と受け取る側の呼び出し番号、引数番号、行です。
行は 1 始まり、配列と引数の番号は 0 始まりです。import や同名の型だけでは追加しません。
`settings` と `entries` は空なら省略し、検証時はソースから再計算します。

合成 `ci.json` は `module`、`cwd`、実行ファイルを含む順序付き `argv` のみなら定義です。
実行記録には `run_id` と整数の `exit_code` が必要です。`artifact` と0以上の `tests_run` は任意です。
`tests_run` は実行した件数です。併せて0以上の `tests_skipped` を指定できます。
スキップ数は実行数に含めません。実行0件でスキップ数の記録がなければ、全件スキップと断定しません。
事実の `module` は確認した物理ディレクトリ、`subject` はCI記録のモジュール名です。
単体でルートに別名を使う場合、POMがあればartifactIdとの一致が必要です。複合では作業場所と対象モジュールを一致させます。
Mavenの既知のゴールとオプションだけを受け入れます。
`tests_verified` は記録上の終了コードが0かつスキップを除く実行件数が正のときだけ真です。
テストに達しないゴールだけで正の実行数が記録されていれば未解決とします。記録が存在しても実行環境の真正性は保証しません。

## Spring Batchの名前と出典

Phase 6hでも `fact_type` は `job` または `step`、`subject` は宣言元の完全修飾型名です。
Javaでは `relation` によって `object`、出典の `symbol` と `line` の意味を区別します。

| Javaの関係 | 対象とシンボル | 行番号 |
| --- | --- | --- |
| `defines_job`, `defines_step` | Builderの明示名 | 先頭引数の文字列リテラル |
| `declares_job_bean`, `declares_step_bean` | Bean宣言メソッド名 | メソッド名の識別子 |

同じ綴りでも関係が違えば事実IDが異なります。Beanの別名や実行時の名前は記録しません。
同名のBeanと競合した掲載候補に `ambiguous_batch_method` を記録します。
公開メソッド1件と `protected` メソッド1件の重複なら、公開メソッドの行に1件だけ残します。
型や引数が確定しない候補は
`unresolved_batch_builder` に残し、式の内容を保存しません。
既存の事実と出典IDを維持するため、保存形式とJava抽出器の版は据え置きです。
新しい関係を扱える生成器を使い、旧版の保存物は元ソースから再解析してください。

## 親POMへのたどり方

`api` の `declares_dependency` で `org.example:ledger-core:1.2.0` を調べる場合、
直接の出典は [api/pom.xml](../fixtures/analysis/reactor/source/api/pom.xml) の
`ledger-core` です。この宣言には版がありません。
`api` の `inherits` で親 `.` を確認し、
[親のpom.xml](../fixtures/analysis/reactor/source/pom.xml) の
`dependencyManagement` で同じgroupIdとartifactIdを探します。
`${project.version}` は子のプロジェクトの版を指します。この例では子が親の版 `1.2.0` を継承しています。

Maven抽出器の版 `2` では、[Mavenの継承と変数展開の順序](https://maven.apache.org/guides/introduction/introduction-to-the-pom.html#project-interpolation-and-variables)
に合わせ、親の管理宣言にある式を子ごとのプロパティで解決します。
親の `${dep.scope}` が `compile` でも、子で `dep.scope` を `test` に変更すれば、その子の依存宣言とモジュール間依存はテスト用途になります。
解決できない値は未解決として記録します。
版 `1` の保存結果には、子が上書きしたテスト用途の依存を本番用途としたものがあります。
保存時のIDが一致していても用途は訂正されないため、READMEの生成前に版 `2` で再解析してください。

各事実の出典 ID は主な宣言を 1 つ指します。直接依存に補った値の決定元も記録します。

### 依存の決定元と未解決の内訳

`dependency_origins` は `declares_dependency` の事実 ID で引きます。
たとえば上記の `ledger-core` は `version_source` が `management`、
`scope_source` が `default` です。[確認用のコマンド](../development.md#依存の版とプロファイルを確認する)

| 項目 | 意味 |
| --- | --- |
| `direct` | 対象モジュールの直接宣言 |
| `version_source`、`scope_source` | 直接 `direct`、管理 `management`、既定 `default` |
| `management` | 同じ依存の管理行を優先順に列挙。管理値を使う場合は先頭を採用 |
| `imports`、`import_properties` | 採用した管理行へ至る import の列と、各 BOM の版に使ったプロパティ |
| `version_properties`、`scope_properties` | 採用した項目から参照した定義と上書き元。各参照について近い定義が先 |

各位置の `file` は対象内の相対パスか固定済みの `maven:<GAV>` です。
`profile` があれば `profiles/profile` の 1 始まりの順番です。`index` はその範囲の
直接依存、管理依存、プロパティ、プロファイルを `section` ごとに 1 から数えます。
`project` は groupId、artifactId、version の順です。未解決の式や値は転記しません。

`maven_diagnostics` は未解決のうち対象の POM に対応するものをモジュールと理由で集計します。
`count` は `unresolved` の診断数、`declarations` は影響を受けた宣言の位置です。
同じ依存の競合 1 件に直接宣言が 2 個あれば両方の位置が残ります。XML 自体が壊れている場合は位置が空です。
出典も診断も該当する項目がない場合は省略します。

### プロパティを使ったプロジェクト座標

子の `<artifactId>${child.artifactId}</artifactId>` が親のプロパティで
`widget` に解決されると、`maven_project` の出典は子の `pom.xml`、シンボルは
`widget` です。子のXMLにこの文字列が直接現れない場合もあります。
[出典の照合](../proofreadme/maven_locations.py) では子の座標の式から出発し、
参照のたびに子から親の順に宣言を探します。親の式が別のプロパティを使う場合にも
子の上書きが有効です。ローカル親はルートから48段までたどります。

展開するのは許可したキーへの単独の参照です。`project.*` と `pom.*` のうち対応するのは
`project.groupId`、`project.artifactId`、`project.version` だけです。
同名のプロパティでこれらの座標を置き換えることはできません。
参照先の欠落、循環、重複した宣言、展開上限超過では座標を確定せず、式や値は診断に含めません。

## IDと保存

事実IDは論理名、意味の全項目、出典ファイル、シンボルを正規化したJSONのSHA-256に `f_` を付けます。行移動だけでは変わりません。
出典IDは論理名、スナップショット、ファイル、位置、シンボル、抽出器名と版、技術名から作り、`e_` を付けます。スナップショット変更時は出典IDが変わります。
事実は同一スナップショット内で重複を除き、ID順に保存します。時刻や絶対パスは入れません。

[スキーマ](../proofreadme/analysis/evidence.py) は
`EvidenceStore.model_validate_json` で再読込できます。JSON書き込みはCLIが担当します。
将来のSQLite保存ではリポジトリとスナップショットで区切り、その中で事実と出典をIDで関連付けられます。

[対応範囲と信頼境界](architecture.md) · [評価仕様](evaluation.md)

## Phase 3での再読込

事実IDと出典IDの計算は作成時と再読込時で共通です。スナップショットの形式、目録の重複、参照先の存在を検査し、内容から再計算したIDが一致しなければ生成前に停止します。既存のIDの算出方法と保存形式は変えていません。

IDは整合性の検査用です。入力ファイル全体の真正性は保証しません。元ソースなしではスナップショットを再計算できず、内容とIDを一緒に作り直した場合や、同じファイル・シンボルにある別の出典に付け替えた場合は、ID照合だけで判別できないことがあります。生成には管理下の解析結果を使い、合成データの評価では元ソースと手書き正解を別に照合します。

## Phase 6eの用途変更

Mavenが直接追加した[テスト用ディレクトリ](architecture.md#追加のテスト用ディレクトリ)では、
目録の `usage` とそこから得たJavaの事実の用途を `test` にします。用途を含む事実IDも変わります。
入力内容と走査診断が同じ場合、スナップショットは変わりません。保存形式と各言語の抽出器の版も維持します。
旧版の解析結果だけを `generate` に渡しても新しいフラグは反映されないため、
対象のソースから再度 `analyze` してください。保存済み生成物の検証ではソースを再解析し、
旧版の監査記録だけを添えた場合も選定の差を拒否します。

## Phase 6fの本番ルート

`build/sourceDirectory` をローカルに解決できたモジュールごとに `source_directory` を記録します。
`usage=build`、`relation=java_sources` とし、`module` と `subject` は適用先、`object` は
そのモジュールからの正規化した相対パスです。出典は宣言元POMの `sourceDirectory` です。
複数の子が同じ根拠を参照できます。ルート自体は監査記録に `build_metadata` として残り、
READMEの機能や技術には採用しません。

生成時は目録上のモジュール、親子関係、経路上の同じルートの根拠、パスの範囲を照合します。
本番ルートの宣言がある場合はファイル名とビルド種別を照合し、型の事実を持たないJavaファイルも含めて
その配下の所属を確認します。旧版の目録に推定モジュールが残っていた場合は生成を停止します。
ソース付きの検証では目録を照合し、XMLから親子関係と最寄りの宣言を読み直して、
欠落や付け替えを検出します。目録の用途とJavaの事実の用途も一致する必要があります。
入力のスナップショットが同じでも、用途、事実ID、掲載判断が変わり得ます。
旧版の保存データは元ソースから再解析してください。[対象範囲](architecture.md#mavenの本番ソース配置)

## Phase 6iの保留と再解析

Javaファイル名のうち、[型宣言まで照合した名前](architecture.md#javaファイル名と型宣言の安全検査)は
目録・出典・型名の対象です。保留した名前は目録に入れず、`unsafe_name` の `file` には検査済みの
親ディレクトリだけを使います。読み取り、復号、構文解析、宣言との一致確認に失敗した候補も同様です。
通常のファイルで不採用にした値には `unsafe_value` などの理由と出典を残し、値を転記しません。

保留したJavaファイルがimportの競合に影響する場合、解析中だけ保持する同名候補・競合する完全修飾名と
対象外モジュールの集合をスナップショットの計算に含めます。JSONにはこれらの集合を追加しません。
新たに読み取ったファイルがあれば、内容と目録が変わり、同じ事実の出典IDも変わります。
保存形式、抽出器の版、事実IDの式は据え置きです。旧版の除外を見直すには元ソースから再解析し、
取得記録のスナップショットと照合し直してください。保存済みストア単体では宣言の実在を再確認できません。

## 外部親POMの出典

Phase 6jでは、検査済みの外部親がある場合だけ次の2項目を追加します。

- `external_parents` の各要素は対象内の `file` と、近い親から順に並べた `chain` です。
  各親の `gav`、`url`、`sha256` を[管理下の固定表](../proofreadme/parent_pins.json)と照合します。
  SHA-256は改行を含む元のバイト列に対する値です。本文やキャッシュの絶対パスは保存しません。
- `source_snapshot` はソース側の目録、内容ハッシュと走査診断から従来の方法で計算します。
  `snapshot` は `[source_snapshot, external_parents]` を既存の正規化JSONでハッシュした値です。
  未使用のキャッシュ項目や保管場所には依存しません。親の内容が変われば出典IDも変わります。
  外部親がなく、次の追加条件もない場合は従来の `snapshot` を維持します。

外部 BOM を取り込むと `external_boms` の各 `chain` に BOM とその親を順に記録します。
明示した ID は `maven_profile` に残します。どちらかがある場合は
`["maven-inputs-1", source_snapshot, external_parents, external_boms, maven_profile]`
のハッシュを `snapshot` に使います。空の列は `[]`、未指定のプロファイルは `null` として計算します。

子の `parent` 事実は、ローカルなら `inherits` で親モジュール、外部なら
`inherits_external` で直接の親GAVを指します。主な出典は子のPOMです。
外部のコンパイラ設定の出典は `maven:<GAV>` と設定名です。この識別子はファイルパスとして開けません。
読み込み時には対象のモジュールからローカル親を経て到達する外部親の列と照合します。
依存の主な出典は子の直接宣言であり、管理版は該当する親列の `dependencyManagement` から確認します。

[Batchの記録](experiments/phase6j/comparison.json)では、`pom.xml` が2段の外部親を使い、
親の `maven.compiler.release` に子の `java.version` を適用します。
祖先の `hsqldb.version` と管理宣言からHSQLDBの版を補い、子で明示したruntimeを保持します。
[再検証](verification.md#外部親pomの再検証)には同じソースと照合済みキャッシュを用意してください。

[Phase 6jの追加修正](phase6j.md#追加レビューでの再評価)では保存形式とIDの計算式を維持しました。
同じ入力でも、依存のscopeと用途を訂正すると `declares_dependency` と `depends_on` の事実IDが変わります。
コンパイラ設定を置き換えた子には、親の設定だけを根拠にした `java_release` は残りません。
ローカル親自身の設定はそのままです。旧版のJSONだけでは修正が反映されないため、
元ソースを再解析し、外部親がある場合は同じキャッシュを指定して取得記録も照合してください。

## Phase 7dのBatch拡張

プレビューでは従来の `evidence.json`（版1）と同じスナップショットから、
追加の `batch.json`（`batch-1`）を作ります。版1のID、掲載候補、固定比較の入力は変わりません。
旧データだけから配線を復元できないため、元ソースから再解析します。

- `start` はJobと開始Step、`reader`、`processor`、`writer`、`chunk` はStepを参照します。
  `job_id` と `step_id` は版1の本番事実IDです。`bean` は宣言メソッド名です。
  Builderの明示名や実行時名と区別します。
- `input` はCSVファイル名と列名、`uppercase` は変換したフィールド、
  `insert` はテーブル名と列名です。独立した事実なので単独では接続を意味しません。
  `unresolved` は解決できない位置と理由です。式、SQL全文、CSVの中身は保存しません。
- `b_` で始まるIDは版・スナップショット・ファイル・物理行・所属・意味・参照から再計算します。
  `audit.json` の各欄の `evidence` から開始関係、配線、変換などをたどれます。
  [verify_flow](../proofreadme/analysis/batch_store.py) は元ツリーを再走査し、
  版1と拡張の全記録を照合します。[verify_slots](../proofreadme/generation/flow.py)
  は再構成した関係と掲載欄のID列を照合します。IDだけを根拠に未知の保存物を信用しません。

大文字変換は、レコードの対象項目が `java.lang.String` と確認できる場合に限ります。
別の同名型、解決できない一括インポート、再代入や参照後のローカル宣言は根拠に使いません。
入れ子の設定や戻り値型が不明なBeanも同じ型の候補になる場合は、Stepとの接続を保留します。

## 標準ドラフトの補足情報

標準ドラフトの補足情報を `evidence.json` に保存します。空の項目は省略します。
[標準ドラフトの生成規則](generation.md#標準ドラフトとローカル推論)と併せて参照してください。

| 項目 | 記録する内容 |
| --- | --- |
| `method_sites` | 本番の入口 ID、同じクラスで宣言したメソッドの名前と行番号。名前から推定する役割に使い、呼び出しとは区別します。 |
| `io_calls` | 本番の公開クラスの事実 ID ごとに、ファイル入出力に関連するメソッド名と呼び出し行を記録します。 |
| `batch_links` | Spring Batch の配線解析に未解決の項目がない場合の事実。再検証ではソースから配線を再構成します。 |
| `documented_commands` | 取得記録のハッシュと一致した README の手書き部分から引用できる Maven の記載例。定義や実行実績には数えません。 |

v0.4.2 で追加した `io_calls` は、`readFile`、`readInputFile`、`writeFile`、`writeOutputFile` が対象です。
メソッド本体にある直接の呼び出しから、名前ごとに 1 件を記録します。
`main` と照合済みの直接の呼び出し先を優先します。入口がないクラスでは公開メソッドと、
そこから直接呼ぶクラス内の一意な引数なしの private メソッドを優先します。
同順位ならソース順で最初のものを選びます。呼び出し元を確認できない private メソッド内の処理、
`if (false)` などの明らかに通らない分岐や短絡評価で省かれる呼び出しは除きます。
行番号はメソッド名の位置です。ラムダ式や入れ子の型の中は除き、引数や呼び出し先の型は保存しません。
再検証ではソースから呼び出しを調べ直し、主要機能の各項目をそのクラスの出典と照合します。

一覧取得からファイル書き込みまでの受け渡しをたどれた場合は `io_calls` の要素に `flow` を追加します。
上記の優先対象内で、メソッド直下または初回の条件が成立する単純な for 文の直下にある
取得と拡張 for 文を調べます。取得や書き込みと同名のメソッドが同じクラスにあるときは、
呼び出し先が引数を使うか判断できないため `flow` を付けません。
この解析では一般の分岐、間接的な呼び出しや実行時の副作用を証明できません。
`query_line` は取得式の行、`subject` は取得と書き込みの両方の直前コメントから照合した対象名、
`output` は同じコメントから得た出力の種類です。コメント全文や引数の値は保存しません。
`dated` は開始と終了のアクセサーの組、`partitions` は検索の引数に渡す外側のループ変数の上限です。
実際の処理件数やファイル数を表す値ではありません。

`lifecycles` の `local_example` は `package` または `package-test` です。
未評価プロファイルの診断を保持しながら、コマンドの記載例に使えるフェーズを示します。
再検証では POM とソースを解析し直し、追加項目とディレクトリ一覧を照合します。

## Java main の出典

[ファイル変換](architecture.md#java-main-のファイル変換)を確認できたときだけ、本番公開クラスの
`evidence` に `main_flow`（`java-main-1`）を付けます。位置はすべて同じ `file` の1始まりの行番号です。

| 項目 | 記録する内容 |
| --- | --- |
| `entry_line` | `main` の宣言行 |
| `input`、`output` | `call_line` は読み書きの呼び出し行、`path_line` はパスの引数の行、`path` は相対パス |
| `transform` | `method` の呼び出し行と宣言行（`call_line`、`declaration_line`） |
| `transform.operation` | 確認した操作。行番号は `operation_line` |

値を解決できないパスは `null` とし、`unresolved_main_input` または `unresolved_main_output` を残します。
クラス宣言の事実IDは変わりません。出典IDの計算には追加した項目全体を含めます。
従来の出典だけでは処理内容は復元できないため、元のソースで再解析します。
独自書式では欄ごとにクラスの事実IDと `出典ID#/main_flow/input` などの参照を保存します。
出力欄からは入力と変換もたどれます。公開検証では、同じスナップショットから処理のつながりを再構成し、
[主要機能の記述も照合します](../proofreadme/verification/claims.py)。

## インターフェースに現れるレコード

`signature_records` の外側のキーは公開インターフェースの事実 ID、
内側のキーは公開レコードの事実 ID、値は引数か戻り値にその型名が最初に現れる行番号です。
同じ本番モジュール・パッケージ内で、参照先が一意な単純型名を選定に使います。
継承のあるインターフェース、private や static のメソッド、型変数、配列、
型引数内だけの参照などは対象外です。候補となる単純型名が 32 件を超える場合は
そのインターフェースの集計を省きます。該当する宣言がなければ項目自体を省きます。

この対応表をモジュール依存図やメソッドの呼び出し関係に転用しません。
検証時に宣言と行番号を再抽出します。選定結果が変わらない場合も、対応表の改変を拒否します。

## Java の公開メンバーと見出し

本番の公開クラスやインターフェースに直接宣言した公開メンバーを事実 ID ごとに記録します。
`public_members` には[対応する名前](../proofreadme/analysis/members.py)と宣言行を最大 16 件保存します。
取得メソッドは引数なしで戻り値があるもの、設定メソッドは引数が 1 つのものに限ります。
引数なしの `isXxx` は戻り値が `boolean` または `java.lang.Boolean` と確認できた場合だけ
`predicate: true` を記録し、「判定」と説明します。旧版の印のない `isXxx` は説明の根拠に使いません。
`getInputFile` などで戻り値が真偽値の場合はファイルの取得を推定しません。
この情報に引数名、実装本文、定数値は含みません。継承元や入れ子の型の宣言も含めません。

`java_titles` は型の直前にある Javadoc の最初の空でない行と行番号を記録します。
「商品検索」「注文登録API」など、文字種と語尾の条件を満たし、除外語を含まない短い見出しに限ります。
API で終わる見出しは同じ型で検出した HTTP ルートにも対応付けます。
コメントが古い場合は実装と食い違うことがあります。再検証は出典との一致を確認します。
抽出条件は業務用語の匿名化を保証しません。

### バッチの業務名と機能概要

`java_jobs` は本番の公開クラスの事実 ID をキーにした任意の辞書です。
静的 README の代表例の件数にかかわらず、対象となった各クラスの直前の Javadoc から
「ジョブ名」を `label` と `line` に記録します。
対応する「機能概要」が指定の語尾で完結する短い日本語の行なら、
`summary` と `summary_line` も記録します。行番号はともに1始まりです。
宣言との間に空行を挟まず連続する行コメントがある場合、その行コメントを読み飛ばします。
ソースファイルはクラスの `evidence_id` から引けます。

例えば「ジョブ名：注文明細作成」
「機能概要：注文ファイルから、明細ファイルを作成する。」を取得できます。
見出しの重複、タグ以降の情報、自由記述の続き、機微な語句や許可外の文字は採用しません。
コメントは実行時の入出力を証明しません。公開前には出典と照合してください。
