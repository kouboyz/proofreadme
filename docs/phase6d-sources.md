# 先行評価の出典を確認する

[比較レポート](phase6d.md) の5件について、代表宣言と実際に掲載した事実を別々に示します。
リンクは固定コミットの宣言位置です。XMLは該当POMに移動します。掲載IDと根拠IDは[比較JSON](experiments/phase6d/comparison.json)にあります。
表の「一致」は評価範囲内での一致です。Mavenの版は同じ座標名を持つ依存先の識別に使います。実行結果は未測定です。

## spring-guides/gs-rest-service

[生成見本](experiments/phase6d/rest/README.md) ・ 範囲 `complete` ・ `331517b6d0d187f470523a4386d3ad915cdd5408`

| 代表宣言 | 出典 | 主要機能欄 |
| --- | --- | --- |
| `GET /greeting` | [GreetingController.java L15](https://github.com/spring-guides/gs-rest-service/blob/331517b6d0d187f470523a4386d3ad915cdd5408/complete/src/main/java/com/example/restservice/GreetingController.java#L15) | 掲載 |

| 掲載先 | 対象 | 出典 | 照合 |
| --- | --- | --- | --- |
| 技術・概要・機能・場所 | `com.example.restservice.Greeting` | [Greeting.java L3](https://github.com/spring-guides/gs-rest-service/blob/331517b6d0d187f470523a4386d3ad915cdd5408/complete/src/main/java/com/example/restservice/Greeting.java#L3) | 一致 |
| 技術・概要・機能 | `GET /greeting` | [GreetingController.java L16](https://github.com/spring-guides/gs-rest-service/blob/331517b6d0d187f470523a4386d3ad915cdd5408/complete/src/main/java/com/example/restservice/GreetingController.java#L16) | 一致 |
| 機能 | `com.example.restservice.RestServiceApplication` | [RestServiceApplication.java L7](https://github.com/spring-guides/gs-rest-service/blob/331517b6d0d187f470523a4386d3ad915cdd5408/complete/src/main/java/com/example/restservice/RestServiceApplication.java#L7) | 一致 |

## spring-guides/gs-batch-processing

[生成見本](experiments/phase6d/batch/README.md) ・ 範囲 `complete` ・ `03103917548789dd6837fefed9362fa9f6dc0e4c`

| 代表宣言 | 出典 | 主要機能欄 |
| --- | --- | --- |
| `importUserJob` | [BatchConfiguration.java L51](https://github.com/spring-guides/gs-batch-processing/blob/03103917548789dd6837fefed9362fa9f6dc0e4c/complete/src/main/java/com/example/batchprocessing/BatchConfiguration.java#L51) | 抽出漏れ |
| `step1` | [BatchConfiguration.java L59](https://github.com/spring-guides/gs-batch-processing/blob/03103917548789dd6837fefed9362fa9f6dc0e4c/complete/src/main/java/com/example/batchprocessing/BatchConfiguration.java#L59) | 抽出漏れ |

| 掲載先 | 対象 | 出典 | 照合 |
| --- | --- | --- | --- |
| 技術・概要・機能・場所 | `com.example.batchprocessing.BatchConfiguration` | [BatchConfiguration.java L20](https://github.com/spring-guides/gs-batch-processing/blob/03103917548789dd6837fefed9362fa9f6dc0e4c/complete/src/main/java/com/example/batchprocessing/BatchConfiguration.java#L20) | 一致 |
| 概要・機能 | `com.example.batchprocessing.BatchProcessingApplication` | [BatchProcessingApplication.java L7](https://github.com/spring-guides/gs-batch-processing/blob/03103917548789dd6837fefed9362fa9f6dc0e4c/complete/src/main/java/com/example/batchprocessing/BatchProcessingApplication.java#L7) | 一致 |
| 機能 | `com.example.batchprocessing.JobCompletionNotificationListener` | [JobCompletionNotificationListener.java L14](https://github.com/spring-guides/gs-batch-processing/blob/03103917548789dd6837fefed9362fa9f6dc0e4c/complete/src/main/java/com/example/batchprocessing/JobCompletionNotificationListener.java#L14) | 一致 |
| 機能 | `com.example.batchprocessing.Person` | [Person.java L3](https://github.com/spring-guides/gs-batch-processing/blob/03103917548789dd6837fefed9362fa9f6dc0e4c/complete/src/main/java/com/example/batchprocessing/Person.java#L3) | 一致 |
| 機能 | `com.example.batchprocessing.PersonItemProcessor` | [PersonItemProcessor.java L8](https://github.com/spring-guides/gs-batch-processing/blob/03103917548789dd6837fefed9362fa9f6dc0e4c/complete/src/main/java/com/example/batchprocessing/PersonItemProcessor.java#L8) | 一致 |

## stleary/JSON-java

[生成見本](experiments/phase6d/json/README.md) ・ 範囲 `.` ・ `d7dd3e85a89dd5542f9017486d48dc50ef48ed45`

| 代表宣言 | 出典 | 主要機能欄 |
| --- | --- | --- |
| `org.json.JSONObject` | [JSONObject.java L77](https://github.com/stleary/JSON-java/blob/d7dd3e85a89dd5542f9017486d48dc50ef48ed45/src/main/java/org/json/JSONObject.java#L77) | 選定漏れ |
| `org.json.JSONArray` | [JSONArray.java L63](https://github.com/stleary/JSON-java/blob/d7dd3e85a89dd5542f9017486d48dc50ef48ed45/src/main/java/org/json/JSONArray.java#L63) | 掲載 |
| `org.json.JSONTokener` | [JSONTokener.java L19](https://github.com/stleary/JSON-java/blob/d7dd3e85a89dd5542f9017486d48dc50ef48ed45/src/main/java/org/json/JSONTokener.java#L19) | 抽出漏れ |

| 掲載先 | 対象 | 出典 | 照合 |
| --- | --- | --- | --- |
| 技術・場所 | `pom.xml` | [pom.xml](https://github.com/stleary/JSON-java/blob/d7dd3e85a89dd5542f9017486d48dc50ef48ed45/pom.xml) | 一致 |
| 技術・概要・機能・場所 | `org.json.CDL` | [CDL.java L26](https://github.com/stleary/JSON-java/blob/d7dd3e85a89dd5542f9017486d48dc50ef48ed45/src/main/java/org/json/CDL.java#L26) | 一致 |
| 概要・機能 | `org.json.Cookie` | [Cookie.java L16](https://github.com/stleary/JSON-java/blob/d7dd3e85a89dd5542f9017486d48dc50ef48ed45/src/main/java/org/json/Cookie.java#L16) | 一致 |
| 機能 | `org.json.CookieList` | [CookieList.java L12](https://github.com/stleary/JSON-java/blob/d7dd3e85a89dd5542f9017486d48dc50ef48ed45/src/main/java/org/json/CookieList.java#L12) | 一致 |
| 機能 | `org.json.HTTP` | [HTTP.java L14](https://github.com/stleary/JSON-java/blob/d7dd3e85a89dd5542f9017486d48dc50ef48ed45/src/main/java/org/json/HTTP.java#L14) | 一致 |
| 機能 | `org.json.JSONArray` | [JSONArray.java L63](https://github.com/stleary/JSON-java/blob/d7dd3e85a89dd5542f9017486d48dc50ef48ed45/src/main/java/org/json/JSONArray.java#L63) | 一致 |

## jhy/jsoup

[生成見本](experiments/phase6d/jsoup/README.md) ・ 範囲 `.` ・ `d90d57521d931db7bf7ee464a4c0a1a9293db088`

| 代表宣言 | 出典 | 主要機能欄 |
| --- | --- | --- |
| `org.jsoup.Jsoup` | [Jsoup.java L25](https://github.com/jhy/jsoup/blob/d90d57521d931db7bf7ee464a4c0a1a9293db088/src/main/java/org/jsoup/Jsoup.java#L25) | 掲載 |
| `org.jsoup.nodes.Document` | [Document.java L26](https://github.com/jhy/jsoup/blob/d90d57521d931db7bf7ee464a4c0a1a9293db088/src/main/java/org/jsoup/nodes/Document.java#L26) | 選定漏れ |
| `org.jsoup.nodes.Element` | [Element.java L56](https://github.com/jhy/jsoup/blob/d90d57521d931db7bf7ee464a4c0a1a9293db088/src/main/java/org/jsoup/nodes/Element.java#L56) | 選定漏れ |

| 掲載先 | 対象 | 出典 | 照合 |
| --- | --- | --- | --- |
| 技術・場所 | `pom.xml` | [pom.xml](https://github.com/jhy/jsoup/blob/d90d57521d931db7bf7ee464a4c0a1a9293db088/pom.xml) | 一致 |
| 技術・概要・機能・場所 | `org.jsoup.Connection` | [Connection.java L48](https://github.com/jhy/jsoup/blob/d90d57521d931db7bf7ee464a4c0a1a9293db088/src/main/java/org/jsoup/Connection.java#L48) | 一致 |
| 概要・機能 | `org.jsoup.HttpStatusException` | [HttpStatusException.java L8](https://github.com/jhy/jsoup/blob/d90d57521d931db7bf7ee464a4c0a1a9293db088/src/main/java/org/jsoup/HttpStatusException.java#L8) | 一致 |
| 機能 | `org.jsoup.Jsoup` | [Jsoup.java L25](https://github.com/jhy/jsoup/blob/d90d57521d931db7bf7ee464a4c0a1a9293db088/src/main/java/org/jsoup/Jsoup.java#L25) | 一致 |
| 機能 | `org.jsoup.Progress` | [Progress.java L5](https://github.com/jhy/jsoup/blob/d90d57521d931db7bf7ee464a4c0a1a9293db088/src/main/java/org/jsoup/Progress.java#L5) | 一致 |
| 機能 | `org.jsoup.SerializationException` | [SerializationException.java L7](https://github.com/jhy/jsoup/blob/d90d57521d931db7bf7ee464a4c0a1a9293db088/src/main/java/org/jsoup/SerializationException.java#L7) | 一致 |

## google/guava

[生成見本](experiments/phase6d/guava/README.md) ・ 範囲 `.` ・ `43fd13441dc6637fd669d27ebe12fe000eb956d6`

| 代表宣言 | 出典 | 主要機能欄 |
| --- | --- | --- |
| `com.google.common.collect.ImmutableList` | [ImmutableList.java L73](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/guava/src/com/google/common/collect/ImmutableList.java#L73) | 用途未確定 |
| `com.google.common.cache.CacheBuilder` | [CacheBuilder.java L198](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/guava/src/com/google/common/cache/CacheBuilder.java#L198) | 用途未確定 |
| `com.google.common.util.concurrent.MoreExecutors` | [MoreExecutors.java L72](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/guava/src/com/google/common/util/concurrent/MoreExecutors.java#L72) | 用途未確定 |
| `com.google.common.base.Preconditions` | [Preconditions.java L118](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/guava/src/com/google/common/base/Preconditions.java#L118) | 抽出漏れ |

| 掲載先 | 対象 | 出典 | 照合 |
| --- | --- | --- | --- |
| 図 | `android/guava-testlib → android/guava` | [pom.xml](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/android/guava-testlib/pom.xml) | 一致 |
| 技術・概要・機能・場所 | `com.google.common.collect.ComparatorDelegationOverheadBenchmark` | [ComparatorDelegationOverheadBenchmark.java L35](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/android/guava-tests/benchmark/com/google/common/collect/ComparatorDelegationOverheadBenchmark.java#L35) | テスト用途 |
| 概要・機能 | `com.google.common.collect.ConcurrentHashMultisetBenchmark` | [ConcurrentHashMultisetBenchmark.java L51](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/android/guava-tests/benchmark/com/google/common/collect/ConcurrentHashMultisetBenchmark.java#L51) | テスト用途 |
| 機能 | `com.google.common.collect.HashMultisetAddPresentBenchmark` | [HashMultisetAddPresentBenchmark.java L30](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/android/guava-tests/benchmark/com/google/common/collect/HashMultisetAddPresentBenchmark.java#L30) | テスト用途 |
| 機能 | `com.google.common.collect.InternersBenchmark` | [InternersBenchmark.java L29](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/android/guava-tests/benchmark/com/google/common/collect/InternersBenchmark.java#L29) | テスト用途 |
| 機能 | `com.google.common.collect.IteratorBenchmark` | [IteratorBenchmark.java L32](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/android/guava-tests/benchmark/com/google/common/collect/IteratorBenchmark.java#L32) | テスト用途 |
| 図 | `android/guava-tests → guava-gwt` | [StripedBenchmark.java L28](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/android/guava-tests/benchmark/com/google/common/util/concurrent/StripedBenchmark.java#L28) | テスト用途 |
| 場所 | `guava-bom/pom.xml` | [pom.xml](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/guava-bom/pom.xml) | 一致 |
| 図 | `guava-gwt → guava` | [pom.xml](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/guava-gwt/pom.xml) | 一致 |
| 場所 | `com.google.common.base.ExtraObjectsMethodsForWeb` | [ExtraObjectsMethodsForWeb.java L20](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/guava-gwt/src-super/com/google/common/base/super/com/google/common/base/ExtraObjectsMethodsForWeb.java#L20) | 一致 |
| 場所 | `guava-testlib/pom.xml` | [pom.xml](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/guava-testlib/pom.xml) | 一致 |
| 図 | `guava-testlib → guava` | [pom.xml](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/guava-testlib/pom.xml) | 一致 |
| 場所 | `com.google.common.collect.ComparatorDelegationOverheadBenchmark` | [ComparatorDelegationOverheadBenchmark.java L35](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/guava-tests/benchmark/com/google/common/collect/ComparatorDelegationOverheadBenchmark.java#L35) | 一致 |
| 図 | `guava-tests → guava-gwt` | [StripedBenchmark.java L28](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/guava-tests/benchmark/com/google/common/util/concurrent/StripedBenchmark.java#L28) | テスト用途 |
| 場所 | `guava/pom.xml` | [pom.xml](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/guava/pom.xml) | 一致 |
| 技術・場所 | `pom.xml` | [pom.xml](https://github.com/google/guava/blob/43fd13441dc6637fd669d27ebe12fe000eb956d6/pom.xml) | 一致 |
