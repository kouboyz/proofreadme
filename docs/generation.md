# Phase 3のREADME生成

[生成例](examples/reactor/README.md) · [実行手順](../development.md#phase-3の再現手順) · [採点契約](evaluation.md#phase-3の採点契約)

## 生成器に渡すもの

入力は[Evidence Store](evidence-store.md) 1件です。対象の再走査、コマンド実行、外部サービスへの問い合わせはありません。ソース、手書き正解、機能グループは生成器から参照できません。

1. 読み込み時に事実IDと出典IDを再計算し、参照関係を検査します。
   [共通の形式と件数上限](../proofreadme/generation/contract.py) は選定・描画・評価で共有します。
2. [選定](../proofreadme/generation/selection.py) は項目ごとに事実IDと出典IDの順序付きリストを返します。事実は物理モジュール、対象、主語、事実IDの順に並べ、種類の優先順位を適用します。入力配列の順番に依存しません。
3. [掲載前の検査](../proofreadme/generation/validation.py) でID、用途、出典、件数、使える文字と引数を照合し、
   [描画](../proofreadme/generation/render.py) で日本語の共通テンプレートとローカルバッジを使います。
   見出しは常に7つです。掲載できる根拠がなければ未確認と明記します。
4. [評価](../proofreadme/generation_report.py) でのみ手書き正解を読み、合成ソースで出典を照合します。生成器の入力と採点規則を固定し、今後の選定方法の比較に使います。

## 掲載規則

| 項目 | 規則 |
| --- | --- |
| 主要技術 | 本番の公開型、POM、依存・HTTP・Batch宣言、掲載したビルド記録から技術名ごとに1件を選びます。 |
| 概要 | 主要機能の先頭2件までを1文にまとめます。クラス名を業務目的に読み替えません。 |
| 主要機能 | HTTP、Job、Step、公開型の順に最大5件です。機能を宣言する型の重複紹介は省きます。 |
| ディレクトリ | 公開型、Job、プロジェクト定義の出典から上位パスごとに代表ファイルを1つ示します。 |
| アーキテクチャ | 本番モジュール間のMaven依存とJavaの明示的なimportだけを、宣言元から参照先へ描きます。 |
| ビルド | ビルド用途の実行記録にpackage、verify、installのいずれかがあり、終了コード0かつ成果物の記録がある場合に限ります。 |
| テスト | 終了コード0かつ実行数が正の記録に限ります。ビルドと同一の実行なら、その旨を示しコマンドの再掲を省きます。 |

概要では、複数のモジュールを紹介するときに各モジュール名を添えます。
1つのモジュールだけを紹介する場合も、別の掲載対象モジュールで同じ表示になる宣言があれば所属を明記します。
たとえば `sales` と `support` がどちらも `GET /items` を宣言していれば、概要だけでどちらの操作かを判別できます。
概要のMarkdownが1行80文字を超える場合は、コード表記の外にある空白で折り返します。
長い操作名などは、コード表記の途中で分割しません。

ディレクトリ欄ではルート直下はファイル名、Batch XMLは上位2階層までを示します。Gitの追跡状態は不明です。
XMLのStepは親Jobが違えば同名でも別の機能です。SpringのJobとStepは別の定義として扱います。

同じ向きの関係は矢印をまとめ、種類とscopeを図と本文に残します。
同じStoreの中で関係の両端を再照合します。Mavenでは依存宣言の出典とscope、依存先の座標を、Javaではimport先の型名と本番公開型の所属を照合します。XMLのStepも同じファイルに対応するJobが必要です。

CIの例は合成記録にある作業場所と引数列をそのまま記した実績です。対象全体での成功やローカル環境での再現は保証しません。実行環境の出典はなく、Mavenのコンパイラ設定から実行JDKを推定しません。テスト用の依存、サンプル、生成コード、用途不明の宣言は主要技術や構成の根拠にしません。

## 監査記録の読み方

`audit.json` の `repository` と `snapshot` で入力を、
`policy_version` と `template_version` で規則を特定します。
たとえば見本の `sections.features[0]` の `fact_id` を `evidence.json` の `facts[].id`
に照合すると、`api` の `GET /accounts/{id}` です。
同じ項目の `evidence_id` を `evidence[].id` で引くと
[Accounts.javaの13行目](../fixtures/analysis/reactor/source/api/src/main/java/demo/web/Accounts.java#L13)
と抽出器の版を確認できます。図の矢印は `sections.architecture` から両端が一致する事実をすべてたどります。

- `missing` に掲載可能な根拠のない項目を、`unresolved_count` に解析時の未解決件数を残します。未解決の詳細は入力側で確認します。
- `excluded` の各行に対象のIDと理由があります。特定の項目で除外したときは `section` が付き、別の欄では採用されることがあります。たとえば公開型を宣言元として紹介し、機能欄ではHTTP操作だけを載せる場合です。
- 宣言の用途外は `out_of_scope`、ビルド設定や依存宣言の詳細は `build_metadata`、
  同じ関係や技術の別の根拠は `already_represented`、未対応の事実は `unsupported_fact` です。
- 主要機能では宣言元の型を `container_type`、重複を `duplicate`、上限超過を `feature_limit` とします。
- CIでは定義だけの `definition_only`、失敗の `failed_run`、ビルド対象外の `not_build_run`、
  成果物なしの `no_build_artifact`、テスト未確認の `tests_not_verified` を区別します。

出力は入力と同じ機密度で扱います。手書きREADMEの編集や公開は行いません。対象外の処理による欠落は監査記録だけからは判別できません。たとえばMixedのCSV出力は正解と照合したときに初めて抽出漏れとして分かります。
