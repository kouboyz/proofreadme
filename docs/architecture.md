# Phase 2のアーキテクチャ

ひとつの解析単位は、固定したソースディレクトリの読み取りです。Git、JDK、Maven、モデル、外部CIを起動しません。解析時の通信はありません。外部親を使う場合は固定したPOMを別に用意します。リポジトリを複数扱うときは呼び出し側で論理名を分けます。

## データの流れ

| 順序 | 担当 | 入力と出力 |
| --- | --- | --- |
| 1 | [scanner.py](../proofreadme/analysis/scanner.py) | 配下の相対パス、言語、ビルド定義、モジュール、用途を列挙し、解析対象の本文を一度だけ読み、スナップショットを作成 |
| 2 | [maven.py](../proofreadme/analysis/maven.py) | ローカルPOMを索引化し、親と集約の関係、プロパティ、依存宣言、座標から特定できたモジュール間依存を記録 |
| 3 | [java_names.py](../proofreadme/analysis/java_names.py) と [java.py](../proofreadme/analysis/java.py) | 宣言とimportを先に索引化。同じスナップショットから公開型、HTTPマッピング、Batch定義を収集し、本番の公開型と明示的なimportを照合 |
| 4 | [records.py](../proofreadme/analysis/records.py) | Jakarta BatchのXMLと合成CI記録を検査し、定義と実行実績を区別 |
| 5 | [evidence.py](../proofreadme/analysis/evidence.py) | 事実と出典に別々のIDを付けて重複と参照を検査。[CLI](../proofreadme/__main__.py)がJSONを保存 |
| 6 | [analysis_report.py](../proofreadme/analysis_report.py) | 評価時だけ独立した正解を読み、同じスナップショットで出典・意味・機能を照合 |

Phase 1の固定候補の採点は独立して動きます。Phase 2の解析経路に評価用ディレクトリ、手書きID、正解ファイルの内容は渡しません。評価時に出典を調べるときも、出力されたパスを使ってファイルを開き直すことはありません。

## 技術選定

[ast-grepのPython API](https://ast-grep.github.io/guide/api-usage/py-api.html) は、
複数言語で構文パターンを検索する用途に向いています。
今回はJavaのトップレベル宣言とメソッドの所属を調べ、構文エラーがあるファイルを切り離し、識別子の行を記録します。
[Tree-sitterのNode API](https://tree-sitter.github.io/py-tree-sitter/classes/tree_sitter.Node.html)
と [Java文法](https://github.com/tree-sitter/tree-sitter-java) を直接使い、
依存追加を `tree-sitter` と `tree-sitter-java` に絞りました。両者の版はuv.lockに固定しています。
対応するネイティブパッケージの導入が必要です。Javaの型検査、アノテーション処理、バイトコード解析は行いません。

XMLには標準ライブラリのElementTreeを使い、
[PythonのXMLの注意事項](https://docs.python.org/3.13/library/xml.html#xml-security)
を踏まえてDOCTYPEを拒否します。XMLから読み取った相対パスはスキャン済みの索引との照合にだけ使います。
PydanticでJSONを検査し、CLIは標準のargparseを使います。

## 対応範囲と判断の境界

- **構成**　モジュールはPOMやGradle定義のあるディレクトリ、または `src` の直前のディレクトリです。単体の合成ソースはルート `.` に置けます。Java、Kotlin、Python、JavaScript、TypeScript、Go、Rust、Scalaを拡張子で識別します。詳細な構文解析はJavaだけです。Gradleは定義ファイルの存在までです。
- **Maven**　モデル4.0.0のローカル親、[固定した外部親](#外部親pomの解決)、集約、版やscopeなどに限定した単純なプロパティ参照、
  コンパイラプラグインのrelease・source・target、dependencyManagementの管理版・scope、
  直接宣言したjar依存を扱います。
  [Mavenの依存関係](https://maven.apache.org/guides/introduction/introduction-to-dependency-mechanism.html)
  のうち、compile、provided、runtime、testを保存します。宣言の省略時は管理値、次に既定のcompileを使います。
  [BOM と明示プロファイル](#bom-の取り込みと明示プロファイル)を扱います。任意の親の取得、推移依存、プラグイン実行、成果物の存在確認は対象外です。依存の一覧は宣言元単位です。
  親の直接依存を各子に複製しません。Java設定の値が競合する場合は版を未解決とします。
- **Java**　公開トップレベルのclass、interface、recordを記録します。ネストした型とパッケージ内限定の型を除きます。
  明示的な型importと同じ完全修飾名の本番公開型が一意なら、参照元から宣言元へ静的参照を張ります。
  複数の場合は[本番の依存関係で絞れる場合](#javaの同名型を探す範囲)に限ります。
  同一パッケージ、ワイルドカード、static import、本文中の完全修飾名からのモジュール参照は対象外です。
  外部型すべての存在を判定する機能はありません。
- **HTTP**　Jakarta RESTのクラスとメソッドのPath、HTTPメソッド、SpringのRequestMappingとGet/Post/Put/Patch/DeleteMappingを読みます。単一の文字列リテラルと特定可能なHTTPメソッドが対象です。動的なパスや複数の値は未解決とします。サーバーのベースURL、認証、実際に有効な経路は確定しません。
  [Javaの名前解決規則](https://docs.oracle.com/javase/specs/jls/se21/html/jls-6.html#jls-6.4.1)
  に従い、同一パッケージの別ファイルの宣言はワイルドカードimportより優先し、
  単一型の明示的なimportはその別ファイルの宣言より優先します。
  クラス内の型と、ソースからたどれる継承元のメンバー型もメソッドの判定に使います。
  フレームワークと同じ完全修飾名の型が対象ソースにある場合も所属を確定しません。
  名前の衝突を調べるために使った非公開型やネスト型は、公開型の事実に追加しません。
- **Batch**　Jakarta名前空間の `META-INF/batch-jobs/*.xml` はJobとStepの包含関係を記録します。
  Springは `@Bean` メソッドが直接返すBuilderの連鎖から、[名前の根拠](#spring-batchの宣言)を調べます。
  戻り値と生成する型の組が `Job` と `JobBuilder` または `Step` と `StepBuilder` で、
  両方がSpring Batchに属することをHTTPと共通の宣言索引で確認します。
  型パラメータや、戻り文の前に宣言されたローカルのBuilder型も確認します。
  SpringのBean間配線、スケジュール、出力形式、データフローは推測しません。
- **CI**　ルートの合成記録1件だけを扱います。コマンドの形、実行結果、モジュール、作業場所、成果物、テスト実行数を保存します。実環境やコミットとの照合、成果物の検証は後続の課題です。

### 外部親POMの解決

[取得ツール](../tools/fetch_parents.py)は対象のソースを読みません。
[固定表](../proofreadme/parent_pins.json)のGAV（groupId、artifactId、version）から
Maven CentralのHTTPS URLを組み立て、SHA-256が一致したPOMだけを新しいディレクトリへ保存します。
通信先は `repo.maven.apache.org` のみです。転送先、プロキシ、対象のリポジトリ設定、
ローカルのMaven設定や認証情報を使いません。1ファイル2 MiB、ソケット30秒、取得全体180秒を上限とします。

1. [走査](../proofreadme/analysis/scanner.py)ではソースと重ならない明示指定のキャッシュだけを使います。
   空の `relativePath` はローカル探索を無効にします。省略時は目録の `../pom.xml` を優先し、
   存在しない場合だけ固定表を引きます。明示された空でない相対パスは従来のローカル照合に限定します。
   存在するローカル親の不一致を別の親で補いません。
2. [照合](../proofreadme/analysis/parents.py)では固定表のハッシュからファイル名を決め、
   [通常ファイルの検査](../proofreadme/parent_poms.py)と生バイトの照合を経てUTF-8のXMLを読みます。
   GAVはリテラルのみです。親自身のgroupIdとversionはその親の宣言からも補えます。
   `packaging=pom` と完全な親列を要求し、外部親からソース内のファイルは探しません。
   [Helidon MP 3.0.1の親5件](../development.md#helidon-mp-301の照合)では、
   各POMのGAVごとに親GAVと `relativePath` の宣言を照合します。省略と空欄も区別します。
   既知の3つの相対パスは文字列として比較するだけで、次のPOMも親GAVの固定ハッシュで取得します。
   ほかの外部親に空でない相対パスがあれば親列全体を保留します。
   取得漏れ、不一致、循環、外部8段または親子合計48段の超過では `unresolved_parent` を残します。
   外部XMLの要素数を適用先ごとに累積し、50万要素を超える処理も保留します。
3. [Maven解析](../proofreadme/analysis/maven.py)では、各子のプロパティで管理宣言を解決します。
   子の管理値による上書きと依存側の明示値を扱い、同じ通常jarの重複宣言は保留します。
   別のtypeやclassifierの管理を通常jarへ流用しません。BOM取込が未解決で対応する直接管理もない場合、
   版だけ指定された依存のscopeは推測しません。コンパイラ設定では非継承を除き、同じ系列では子を優先し、
   値の衝突や解決できない設定を `unresolved_java_version` とします。
4. 外部親はローカルのファイル、モジュール、集約、依存先、掲載候補に加えません。
   外部親自身の直接依存は `unsupported_parent_dependencies` とします。
   外部親が指定するソースルートには対応せず、解決を保留します。
   子が直接宣言した依存とその用途は従来の掲載規則で扱います。

[出典の記録](evidence-store.md#外部親pomの出典) · [測定結果](phase6j.md)

### BOM の取り込みと明示プロファイル

`dependencyManagement` 内で `type=pom`、`scope=import` を指定した宣言から、
版まで一致する `packaging=pom` の管理表を探します。対象内の宣言では、本番ビルドの POM が
一意に一致すればそれを使います。複数の候補がある場合は保留します。外部 POM からの取り込みと
ローカルに該当する座標がない場合は、[親と同じ固定表とキャッシュ](#外部親pomの解決)に限定します。
外部 BOM の親も GAV と SHA-256 を照合します。対象のリポジトリ設定やローカル Maven は参照しません。

1. 変数を展開する前に groupId、artifactId、type、classifier を比較します。
   子に同じキーがあれば、子の scope が test でも親の import は使いません。
   親から継承した import の版を子のプロパティで決めます。取り込む管理表の中は
   その BOM と親のプロパティで解決し、利用側の同名プロパティと区別します。
2. 通常の管理宣言は親子で統合した後も import より優先します。
   別の BOM が同じ通常 jar を管理する場合は子の import、次に親の import を調べ、
   同じ POM 内では先に指定した BOM を優先します。管理表だけでは利用技術を追加しません。
3. 取り込みは末端から最大 8 段まで解決します。管理行の出典と診断の転記には全体で 50 万件の上限を設けます。
   循環、上限超過、欠落、版が不明な場合は `unresolved_bom_import` を残し、
   不完全な取り込みから版や scope を補いません。子の未取得 BOM もこの理由に揃え、
   通常の管理行の未解決 `unresolved_management` と区別します。
   type と scope がともに式で import の可能性を除外できない場合も、BOM の未解決として扱います。

依存と import BOM の版には、値全体が `${version.lib.*}` や `${jackson.version.*}` の形式に
一致する参照も使えます。追加した形式では、展開後に数字で始まる版だけを認めます。
この拡張を scope やプロジェクト座標の解決には使いません。

固定済み外部 BOM とその親に未評価のプロファイルがある場合、
識別子、有効化条件、ビルド、リポジトリ、配布設定、`argLine` プロパティだけを含むものは、
通常の依存管理に影響しないため取り込みを継続します。
`profiles_not_evaluated` は記録します。管理表やその他のプロパティを含む場合は取り込みを保留します。

`--maven-profile` は一意な ID を明示した場合だけ、各 POM の該当プロファイルから
`properties`、`dependencyManagement`、`dependencies` を読みます。さらに明示選択した
`build/plugins` のうち、[限定した Surefire と Failsafe の設定](../proofreadme/analysis/lifecycle.py)
をコマンド選定に使います。プラグインの任意のゴールや引数は転記しません。
有効化条件を環境やファイルから判定しません。明示指定したプロパティを同じ POM の通常のプロパティより
優先します。直接依存や管理行が重複して決められない場合は保留します。
未選択の管理表により用途が変わり得るときは、本番の既定値を使いません。

### ローカル親と外部親に共通の継承規則

プロファイルの有効・無効は推測しません。未選択でもプロファイルが一意のIDと
`build/plugins` だけを持ち、Apache Mavenの署名・ソース添付・Javadoc用プラグインだけを
指定する場合は、抽出する宣言に影響しないため診断を省きます。有効化条件やプロパティ、
未知のプラグインなどがあれば `profiles_not_evaluated` を残します。

[POMモデル4.0.0のスキーマ](https://maven.apache.org/xsd/maven-4.0.0.xsd)に合わせて、
`dependencyManagement` の中の `dependencies` は省略できます。
空の管理セクションは祖先の管理宣言を消しません。重複したセクション、想定外の子要素、
要素間の空白以外の文字列は拒否します。
プラグイン、実行、レポートセットの `configuration` 内ではプラグイン固有のXMLを許します。
依存宣言、Build Helperのソース一覧、コンパイラの版など、読み取る項目は名前空間も検査します。

依存の版とscopeはMaven 3.9.11の処理順に沿って決めます。

1. [親子の統合](https://github.com/apache/maven/blob/maven-3.9.11/maven-model-builder/src/main/java/org/apache/maven/model/inheritance/DefaultInheritanceAssembler.java#L59-L66)で
   [管理リスト](https://github.com/apache/maven/blob/maven-3.9.11/maven-model/src/main/java/org/apache/maven/model/merge/ModelMerger.java#L1081-L1088)の
   同一キーには[子の宣言全体](https://github.com/apache/maven/blob/maven-3.9.11/maven-model/src/main/java/org/apache/maven/model/merge/ModelMerger.java#L2357-L2389)を使います。
   [管理キー](https://github.com/apache/maven/blob/maven-3.9.11/maven-model-builder/src/main/java/org/apache/maven/model/merge/MavenModelMerger.java#L542-L544)は
   groupId、artifactId、type、classifierの組で、解析対象はclassifierなしの通常jarです。
   異なるキーが子のプロパティ展開後に初めて一致する場合は、
   管理値を確定せず `unresolved_management` に残します。
2. [直接依存への適用](https://github.com/apache/maven/blob/maven-3.9.11/maven-model-builder/src/main/java/org/apache/maven/model/management/DefaultDependencyManagementInjector.java#L59-L78)では、
   直接宣言にない項目だけを補います。版は[補完後の直接依存に必要](https://github.com/apache/maven/blob/maven-3.9.11/maven-model-builder/src/main/java/org/apache/maven/model/validation/DefaultModelValidator.java#L890-L895)です。
   未解決の管理値がなく、scopeがどちらにもない場合は `compile` です。

[コンパイラ設定の結合](https://maven.apache.org/pom.html#plugins)では、
子のプラグインの `configuration` に `combine.self="override"` があれば、
親の既定設定と `pluginManagement` から不足分を補いません。
独立したプロパティと[実行IDごとの継承指定](https://github.com/apache/maven/blob/maven-3.9.11/maven-model-builder/src/main/java/org/apache/maven/model/merge/MavenModelMerger.java#L468-L496)は別に確認します。
実行単位の `override`、`combine.children="append"`、未知の結合指定、版の競合がある場合は
`unresolved_java_version` を残し、版の事実を作りません。完全な実効POMは構築しません。

### Javaの同名型を探す範囲

本番の解析ではテスト専用の宣言と依存を除きます。同じモジュールに加え、
ローカルPOMで特定できる依存先も名前の衝突の確認に使います。
親の依存は子のプロパティと依存管理で解決し、子の直接指定を優先します。
ローカルのcompile依存をたどる際は、明示された `optional=true` と
groupId・artifactIdで特定できる `exclusions` を考慮します。
間接的に参照する型を調べても、依存の事実や図の矢印は直接の宣言だけから作ります。

本番の公開型と同じ完全修飾名の宣言がほかにもあるときは、次の条件をすべて満たす場合だけ
[明示的な import の参照先](../proofreadme/analysis/imports.py)を確定します。

1. 参照元が本番 Java で、POM に未解決がなく、参照先は本番の `compile` または `provided` の直接依存先です。
   `runtime` や `test` の依存は本番のコンパイル時に見えるという根拠には使いません。
2. 同一モジュールと、直接依存からローカルの `compile` 依存をたどった範囲で、該当する宣言は 1 件です。
   保存済みの宣言には `optional` や `exclusions` がないため、再描画時にも検査できるよう、
   それらがなければ競合する経路を含めて数えます。間接依存だけでは参照先を選びません。
3. ソースの索引でも、継承した依存や非公開型を含めて同じ公開型の宣言だけが見えます。
   同じファイルやモジュール内でも宣言を 1 件ずつ数えます。見える宣言が非公開型だけの場合、
   依存先にない同名の公開型には結び付けません。
   読めない同名の候補や保留した競合型があれば確定しません。

確定できないときは `ambiguous_import` を残し、Java import の矢印を描きません。
独立して確認できた Maven の直接依存は引き続き表示します。

外部のクラスパスや生成コードを含むコンパイラの型検査、Mavenの完全な依存解決は行いません。
複数のワイルドカードimportや、外部型のstatic importで候補を絞れない場合は、
実際には有効なHTTPマッピングやBatch定義も保留することがあります。
Springの `Bean` とBatchの型は、対応するパッケージのワイルドカードimportを
組み合わせても、候補を1つに絞れる場合に限り採用します。
`RepeatStatus.*` のstatic importは定数の参照として扱います。
同じ完全修飾名の `RepeatStatus` がソースにあれば、そのメンバー型を調べます。
ワイルドカードで取り込む型には、import元が継承したメンバー型も含まれます。
たとえば `org` という型が見える場合、`org.springframework` で始まる完全修飾名も保留します。
ローカルの宣言をたどって定数やメソッドと区別できる場合は同名でも衝突としません。

### Spring Batchの宣言

公開トップレベル型のメソッドで、`org.springframework.context.annotation.Bean` と次の組を確認します。
表の型名は `org.springframework.batch.core.` からの相対名です。

| 戻り値 | 直接生成する型 |
| --- | --- |
| `Job` または `job.Job` | `job.builder.JobBuilder` |
| `Step` または `step.Step` | `step.builder.StepBuilder` |

例えば `core.*` と `core.job.*` が並んでいて `Job` の所属を決められない場合は保留します。
上の表にない同名型や、対象ソース内でフレームワークの完全修飾名を使う型は採用しません。

1. 直接返す `new …Builder(…)` から `.build()` までを構文木でたどります。
   引数が1個か2個で先頭が許可した文字列リテラルなら、その明示名を優先します。
2. 引数が識別子1個なら、同じメソッドに同名の仮引数が一つあり、
   その型が `repository.JobRepository` と解決できる場合だけ、メソッド名を記録します。
   この形式は単一のreturn文と末尾1回の `.build()` に限定します。
   フィールド、別メソッドの戻り値、動的な名前や途中の `.name(…)` には対応しません。
3. 同じモジュール・用途・戻り値の種類でBeanメソッド名が重複すれば、メソッド名の掲載を保留します。
   公開トップレベル型の `protected`・`private` メソッドも重複判定に含めます。
   これらのメソッド自体からは名前やBuilderの事実を作りません。
   複数のワイルドカードで `@Bean` を解決できず、Springの宣言である可能性が残る場合も、
   同じ名前と戻り値の種類の候補に限って重複判定に含めます。
   クラスのメンバー型、クラスやメソッドの型引数、単一のstatic importで指定された
   独自の型が優先されるときは、未使用のSpring importがあっても競合に含めません。
   掲載候補のBuilderにある明示名は引き続き使えます。テストの宣言は本番の候補に影響しません。

Beanの別名、実行時名、JobとStepのつながりや実行順は推定しません。
[記録形式](evidence-store.md#spring-batchの名前と出典)と[固定5件での評価](phase6h.md)を参照してください。

### 追加のテスト用ディレクトリ

Phase 6eの[スキャナ](../proofreadme/analysis/scanner.py)は、読み取り済みのPOMから
[Mavenのテスト用ディレクトリ](https://maven.apache.org/pom.html#the-build-element)の
`build/testSourceDirectory` と、`build/plugins` にある
[Build Helperのadd-test-source](https://www.mojohaus.org/build-helper-maven-plugin/add-test-source-mojo.html)
を読みます。`org.codehaus.mojo:build-helper-maven-plugin` の該当実行にある
`configuration/sources/source` を使い、一覧がない場合だけプラグインの共通設定を参照します。
実行条件の判定やプラグインの起動は行いません。

- モジュール内の相対パスと、先頭が `${basedir}/` または `${project.basedir}/` のパスを扱います。
  起点は設定を適用するモジュールです。XMLの値でファイルを開かず、目録内のディレクトリ単位で照合します。
- 子のビルド定義を越えず、兄弟、似た接頭辞、Javaパッケージの同名ディレクトリには適用しません。
  POMやCI記録は元の分類を保ちます。Javaの型索引を作る前にテスト用とし、
  本番の名前解決とimportの参照先から除外します。型やテストから本番への参照はテスト用途で記録します。
- 親POM未解決時も当該POMの直接宣言を読みます。プロファイル、
  pluginManagementや任意のプロパティ展開は対象外です。
  絶対パス、上位参照、解釈できない変数や不足した一覧は値を出さず `unresolved_test_source` に残します。

[Phase 6eの評価結果](phase6e.md)を参照してください。

### Mavenの本番ソース配置

Phase 6fでは、[ローカルで解決したPOM](../proofreadme/analysis/maven.py)の
`build/sourceDirectory` をJavaの型索引作成前に反映します。Guavaでは親が指定した `src`
を子の `guava/src` や `android/guava/src` で照合します。固有のリポジトリ名は判定に使いません。

1. 直接指定を優先し、なければ座標と親の `packaging=pom` を確認できた親子関係をたどります。
   集約やパスの近さだけでは継承しません。親が未解決なら本番の指定を使いません。
   テスト用と同じパス制約を使い、不正な上書きは親の指定に戻さず `unresolved_source_directory` とします。
2. テスト指定を先に適用します。`testSourceDirectory` は最も近い宣言を使い、
   `add-test-source` は祖先の追加分を含め、プラグインか実行に `inherited=false` がある分は宣言元に限定します。
   同一の実行IDに対する設定のマージやプロファイルによる切り替えは評価しません。
3. 最も近いビルド定義の範囲で、宣言された本番ルートにあるJavaの所属を用途にかかわらず統一します。
   例えば `core/pom.xml` が `code/src` を指定すれば、直下とパッケージ配下のどちらも `core` に属します。
   これにより、同じパッケージの独自アノテーションが型の照合から漏れるのを防ぎます。
   本番ルートまでのパスとその配下を分け、明示したテストルートとモジュール直下の
   `src/test/java` を優先します。テスト・サンプル・生成物に見える部分は、本番ルートからの
   相対ディレクトリがJava構文木のパッケージと要素ごとに一致する場合だけ用途判定から外します。
   例えば `org/build` と `package org.build;` は一致し、1階層の `org.build` は一致しません。
   本番ルート自体が生成物の配下なら、パッケージが一致しても除外します。
   有効なコンパイル対象の全件や、ファイルが実際にビルドされたかどうかは確定しません。

同じ完全修飾名の公開型を上の条件で絞れない場合や、同じファイル名の本番Javaを解析できない場合は、
参照の掲載を保留し `ambiguous_import` を残します。公開enumとアノテーション型も競合の確認に使います。
本番パッケージの可能性がある同名ファイルを読めない場合やパッケージ宣言が壊れている場合も保留します。
生成物と確認できるファイルの本文だけが壊れていれば構文の診断を残し、競合には数えません。
用途をパッケージで訂正した参照元に公開型の事実がない場合は、保存物でパッケージを再確認できないため
`unresolved_import_source` とします。
[Phase 6fの比較](phase6f.md)と[根拠の再検査](evidence-store.md#phase-6fの本番ルート)を参照してください。

### Android Javaの扱い

解析ルート直下の `android/` 配下にある `.java` だけを `excluded` として目録に残します。
用途判定の前に対象外とし、型・アノテーション・参照の解析を省きます。パスの比較は大文字と小文字を区別します。
`android-utils/` や `src/main/java/com/android/` は通常通り扱います。Android向けのビルド全般を自動判別する機能はありません。
POMの依存宣言、ファイルの安全検査、サイズ制限とスナップショット計算は維持します。

ローカルのMaven依存をたどって対象外のJavaが別モジュールから見える場合は、
同名の型やアノテーションを誤認する可能性があります。このため依存元では該当する用途について公開型の宣言を残し、
importの参照先やアノテーションに基づく事実を保留して `excluded_java_dependency` を記録します。
テスト依存だけなら本番の解析に影響しません。[合成テスト](../tests/test_android_java_scope.py)

## 信頼境界と運用

入力は内容が固定された読み取り専用の作業コピーを想定します。
POSIXのディレクトリ記述子と `O_NOFOLLOW` でディレクトリとファイルを順に開き、リンクや通常ファイル以外を読みません。
隠し項目、vendor、node_modules、正解と候補を除外します。
最大深さ48、項目数50,000、解析ファイル当たり2 MiB、読み込む本文の合計64 MiBです。項目数超過は処理を止めます。
他の上限超過や読めないファイルは未解決に残します。

走査対象の項目は、名前に問題がある場合もリンクをたどらずに種別を確認します。
テスト用途の `src/test/data/` 直下にある小文字の `.csv` は、ハードリンク数が 1 の通常ファイルで、
通常の名前の構成要素を半角空白 1 個ずつで区切った場合だけ、名前の違反を
[対象外](evidence-store.md#データの単位)として記録します。空白を除いた場合も機密パターンを検査します。
本文は開きません。制御文字、リンク、特殊ファイル、種別を確認できない入力や、
Java などの解析対象にはこの例外を使いません。

さらに、モジュール直下のテスト用途に限り、次の名前を対象外として記録します。

- `src/test/ita/` の `data`、`input`、`expected` 配下のディレクトリと、
  `src/test/resources/definition` 直下の拡張子なしの通常ファイルが対象です。
  名前は48〜96文字で、1〜40文字の英数字をアンダースコアで5〜21個つないだ形に限ります。
- `src/test/ita/input` 配下では、`~$` と英数字・アンダースコアに続いて
  `.xlsx` で終わり、パスの安全検査を通る通常ファイルも対象外にします。

対象は読み込まず、ディレクトリ内も走査しません。除外した項目の名前は出力しません。
リンク、複数のハードリンクがあるファイル、認証情報の印や token を含む名前、
入れ子の src、判明した Maven の本番ソース配下にはこの例外を適用しません。

許可した識別子やコマンドだけを採用し、本文、例外詳細、環境変数や任意の引数をログに残しません。秘密値に見える名前は除外します。通常の識別子と同じ形式の秘密値を完全には判別できません。出力には内部の構成・経路・型名が含まれるため、入力と同じ機密度で扱います。書き込み先は入力の外にある管理下のディレクトリを使います。解析中に他のプロセスが入力や出力先を差し替える運用は対象外です。

[Phase 3の生成経路](generation.md) は、保存した事実と出典から掲載候補を選びます。解析器は生成規則や正解データに依存しません。未解決の診断やCIの記録だけで公開可否を決めることはできません。500件への一括適用の前には、隔離環境での資源上限、実データでの抽出漏れと実行時間、保存と再開の検証が必要です。

### Javaファイル名と型宣言の安全検査

Phase 6iでは[検査規則](../proofreadme/analysis/safety.py)で、認証情報を示すパターンと、
`token` の部分一致・英数字などの48文字連続を分けます。通常の検査では両方を保留します。
後者を再検討できるのは、Javaの型名を確認できる場所だけです。

1. 親ディレクトリとパス長を従来通り検査します。末尾が `.java` の場合も、認証情報の印、
   アクセスやセッションなどの語、長い16進列や反復は保留します。対象は最大96文字で、
   大文字から始まる英単語や短い略語に分けられる綴りです。母音が極端に少ない語も保留します。
2. `Token` は独立した語として、型の役割を表す語との組み合わせやテスト名、単独の型名を検査します。
   字句解析の `Tokenizer` なども語単位で確認します。48文字以上なら異なる語が5個以上あり、
   型の役割を表す語を含み、役割名かテストを示す語で終わることも求めます。
   v0.5.2 では token を含まない長い型名の役割語に `Dto`、`Dao`、`Api` などを追加しました。
   異なる語が6個以上あり、うち2種類以上が処理名の許可リストに入る場合も候補になります。
   `Detoken` は分類を表す3語の型名だけを個別に照合します。
   数字や区切り記号を混ぜた値にはこの扱いを広げません。
3. [走査](../proofreadme/analysis/scanner.py)ではリンクをたどらず、サイズ制限内の通常ファイルを読みます。
   構文エラーがなく、ファイル名に一致するトップレベル型が1件だけあり、
   別名の公開型がない場合に目録へ登録します。非公開型も名前解決には必要です。
   Androidの対象外指定やテスト用途はこの確認とは別に適用します。
4. [Java解析](../proofreadme/analysis/java.py)と事実の収集では、完全修飾名のパッケージを通常の規則で検査し、
   型宣言とメンバーの所属型をファイル名と照合します。import先は一意な本番公開型を要求します。
   保留したファイルにも競合する公開型があれば、同じMavenの用途判定を経て参照の確定を止めます。
   ファイルを読めないときは本番の可能性がある同名候補を考慮します。

リポジトリ名、モジュール名、パッケージ、メソッド名、Maven座標・プロパティ・ソースルート、
XMLのID、CI記録は従来の厳しい検査を使います。CIの終了コードとテスト件数も文字列表現を検査します。
HTTP経路・Batchの明示名は文字列リテラルの検査を通過した値だけを使います。
未使用のリテラルやコメントは出力候補に含めません。リポジトリ全体の秘密値の発見を保証する機能ではありません。

[保存形式と再解析](evidence-store.md#phase-6iの保留と再解析) ·
[出力と外部境界](verification.md#phase-6iの機密情報の検査) · [比較結果](phase6i.md)

## Phase 6dの読み取り専用評価

[取得](../tools/oss_sources.py)は固定SHAのアーカイブを読み、[評価](../tools/oss_pilot.py)は
照合済みのローカルデータだけを使います。取得条件にプロファイルも実行環境も確認できない旨を記録し、
実行証明は常に空です。対象のGit作業ツリーやビルド環境を作りません。
検証器が停止した後も、原因調査用に別途、固定ルールの見本を生成します。
見本から公開処理への経路はありません。対象コードはモデルに渡しません。
[根拠と評価範囲](phase6d.md)を確認してください。

## Phase 7dのSpring Batch配線

[Batchの追加抽出](../proofreadme/analysis/batch_flow.py)では、本番Javaの同じモジュールで
直接返すBuilderの呼び出しと型が一意なBeanの仮引数を追います。対象は固定サンプルの
`infrastructure.item` 系のReaderとWriter、レコードを返すProcessorです。
対象の実行やDIコンテナの起動は行いません。同型の競合、別モジュール、動的なパスやSQL、
別名を解釈しなければならない接続は保留します。
[表示処理](../proofreadme/generation/flow.py)では開始Stepが1つに決まり、
そのStepで3つの配線を確認できたときにだけ、各Beanの事実を見出しに対応させます。
複数の開始関係から代表を選んだり、実行成功、業務目的、時刻を補ったりしません。

## Java main のファイル変換

[解析器](../proofreadme/analysis/main_flow.py)は本番の公開クラスで、
`public static void main(String[] args)` または `public static void main(String... args)`
から始まる次の形を扱います。どちらも `java.lang.String` と明記できます。

1. 末尾の `Files.writeString(path, value)` の第2引数を、先に初期化されたローカル変数までさかのぼります。
2. 同じクラスにある一意の `static String` メソッドが受け取った文字列に、
   引数のない `toUpperCase`、`toLowerCase`、`trim`、`strip` のいずれかを適用し、直接返すことを確認します。
3. そのメソッドに渡した値を `Files.readString(path)` までたどります。
   `Files`、`Path`、`Paths` は `java.nio.file`、`String` は `java.lang` の型を要求します。
   ファイル名は `Path.of` または `Paths.get` の単一の文字列リテラルから安全な相対パスだけを採用します。

ローカル変数の初期化と末尾の呼び出しだけを扱います。分岐、再代入、別クラスの処理、
オーバーロード、継承、static import、名前の衝突などで関係を確定できなければ説明を加えません。
[テスト例](../tests/test_java_main_flow.py)で未使用の出力、テスト用の入口、変換前の値の書き込みを区別します。
パスに対応するファイルを開きません。実行の成否、時刻、業務上の意図は推定しません。

Java はコメントの判定より先に Unicode エスケープを展開します。単独の CR でも行が終わり、
識別子の比較では一部の制御文字や書式文字を無視します。構文木と解釈がずれると、
再代入や同名型を見落とす可能性があります。このため、本番から参照できる Java ソースに
これらの表記がある場合はファイル変換の説明を保留し、`unresolved_main_source` を行番号なしで残します。
コメントや文字列にだけ該当する表記がある場合も保留します。LF と CRLF の行番号は従来通りです。
