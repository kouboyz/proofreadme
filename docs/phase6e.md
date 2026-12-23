# Phase 6e　Mavenのテスト用ソースを掲載対象から外す

Guavaでテスト用の公開型5件を主要機能に載せ、同じ用途のJava参照2件を図に載せていました。
POMのテスト用ディレクトリをJavaの解析前に反映した結果、**用途違反は7件から0件**になりました。
Guavaの代表宣言の掲載は引き続き0/4件で、5件とも公開判定は REJECT です。

[修正前のGuava](experiments/phase6d/guava/README.md) ·
[修正後のGuava](experiments/phase6e/guava/README.md) ·
[修正前のJSON](experiments/phase6d/comparison.json) ·
[修正後のJSON](experiments/phase6e/comparison.json) ·
[再現手順](../development.md#phase-6eの再現手順)

## 同じ5件の比較

[#14の先頭コミット](https://github.com/kouboyz/proofreadme/tree/a8478a156ebd63f27ff885205f28c565985a228a)
で[先行評価](phase6d.md)を再現してから変更しました。
[5件のSHA、範囲、アーカイブハッシュ](../fixtures/oss/pins.json)、
[代表宣言13件](../fixtures/oss/features.json)、独立照合、掲載上限、固定ルール、検証・公開条件は共通です。
全件で入力スナップショット、抽出事実数、未解決の件数・理由、検証結果と判定入力が一致しました。
対象コード・ビルド・フックの実行、モデル利用、CI実行証明の付与はありません。

| 検査用の見本 | 誤記 / 照合事実　修正前 | 修正後 | 代表宣言の掲載　前後共通 | 未解決 | 停止理由　前後共通 |
| --- | ---: | ---: | ---: | ---: | --- |
| [gs-rest-service](experiments/phase6e/rest/README.md) | 0/3 | 0/3 | 1/1 | 1 | extraction_gap |
| [gs-batch-processing](experiments/phase6e/batch/README.md) | 0/5 | 0/5 | 0/2 | 3 | extraction_gap |
| [JSON-java](experiments/phase6e/json/README.md) | 0/6 | 0/6 | 1/3 | 7 | unsafe_input |
| [jsoup](experiments/phase6e/jsoup/README.md) | 0/6 | 0/6 | 1/3 | 13 | unsafe_input |
| [Guava](experiments/phase6e/guava/README.md) | 7/16 | 0/14 | 0/4 | 47 | unsafe_input |
| **合計** | **7/36** | **0/34** | **3/13** | **71** | **REJECT 5件** |

前後とも COMPLETE 0、PARTIAL 0、REJECT 5、評価不能0、照合範囲で未測定の掲載事実0です。
検証器の停止と切り離して作った見本を採点しています。Guavaは引き続き安全検査で停止し、
7欄とも検証未実施で判定入力は FAIL です。他の4件は見本・個別の比較JSONとも変化しません。

## Guavaで変わったもの

[通常版のPOM](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/guava-tests/pom.xml#L132-L138)
と[Android版のPOM](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/android/guava-tests/pom.xml#L132-L138)
は、どちらも `benchmark` をテスト用に追加します。通常版とAndroid版それぞれ18ファイルで、
計36型と2件のimportをテスト用途の事実として保持しました。抽出事実は前後とも3,063件です。

| 項目 | 修正前 | 修正後 |
| --- | --- | --- |
| 主要技術 | Java、Maven | 同じ2技術。Javaの出典が変化 |
| 概要 | テスト用の2型、166文字 | guava-gwtの2型、111文字 |
| 主要機能 | ベンチマーク用の5型 | guava-gwtの5型 |
| ディレクトリ | 7件 | 7件。2か所で出典がベンチマークの型からPOMに変更 |
| アーキテクチャ | Maven依存3本、Java参照2本 | Maven依存3本の向きを維持。テスト用の参照2本を除外 |
| ビルド・テスト | いずれも未確認 | いずれも未確認 |

事実IDで重複を除くと、8件が残り、8件が外れ、6件が新たに掲載されました。
外れた8件のうち、1件は場所だけを示していたため用途違反に数えません。
新たな6件は公開型4件とPOM 2件です。主要機能に入った5型のうち1型は従来から場所の出典に含まれていました。
80字超の行は3行から0行に減りました。自然な読みやすさは未測定です。

`guava/src/` の3型は用途未確定、`Preconditions` はJava解析エラーが残ります。
代表機能の欠落は全体で抽出漏れ4件、用途未確定3件、選定漏れ3件です。
今回確認した範囲だけから、本番機能の網羅や500件への無人展開の可否は判断できません。

## 計測値

[修正前の再計測](experiments/phase6e-before-metrics.json) と[修正後の計測](experiments/phase6e/metrics.json) は
[先行評価と同じ測定範囲](phase6d.md#解析の規模と未解決) です。各1回の観測値から速度差の有意性は判定していません。

| 対象 | 解析 ms　前 | 後 | 最大RSS MiB　前 | 後 |
| --- | ---: | ---: | ---: | ---: |
| REST | 1.50 | 1.62 | 37.62 | 37.70 |
| Batch | 2.14 | 2.38 | 37.55 | 37.72 |
| JSON-java | 70.67 | 70.43 | 45.52 | 45.55 |
| jsoup | 196.59 | 197.43 | 49.00 | 48.95 |
| Guava | 2,290.02 | 2,343.07 | 120.08 | 120.14 |

[ソース用途の判定範囲](architecture.md#追加のテスト用ディレクトリ) · [Evidence Storeの再解析](evidence-store.md#phase-6eの用途変更)
