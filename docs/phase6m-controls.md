# Phase 6m　追加の合成4件

[本比較](benchmark.md#phase-6mの比較範囲)で見た機能名や構成に選定が依存していないかを、
新たな4件で調べます。既存の合成10件・固定OSS5件とは別集計です。各ケースのソースと
手書きの評価対象を、選定器の変更前に `7d5f33f` で固定しました。

| 構成と正解 | 候補 | 対象 | Aの掲載 | 確認する差 |
| --- | ---: | ---: | ---: | --- |
| [API](../fixtures/phase6m/buoys.json) | 8 | 5 | 2 | 多数の照会があるときの設置・移動・校正 |
| [Batch](../fixtures/phase6m/survey.json) | 7 | 4 | 3 | Job・Step各1件と複数の公開型の併存 |
| [Library](../fixtures/phase6m/spectrum.json) | 8 | 5 | 3 | 同じ語で始まるレコードと異なる操作の公開型 |
| [複合](../fixtures/phase6m/tickets.json) | 9 | 5 | 3 | 2つのXML JobとそれぞれのStep、HTTP操作、共通の型 |
| 合計 | 32 | 19 | 11 | 同じグループはケース内で1点 |

- APIは一覧と個別の照会を1点とし、測深値の照会と3種類の更新操作を別々に数えます。
- Batchは調査の公表と匿名化のBean宣言、入力と出力の公開型を1点ずつとします。
  宣言名は検査しますが、実際の処理内容や両Beanの呼び出し関係は検査しません。
- Libraryはフレームと周波数帯の型、フィルター、検出、変換のインターフェースを対象とします。
- 複合は起票、重要度変更、期限確認、通知、共通の型を対象とします。
  XMLでは親Job名を含むStepと親Jobを同じグループにまとめます。

[診断コード](../tools/supplement_controls.py)は共通の選定器・描画・見本の検査を使います。
モデルに渡すのは候補の宣言情報だけです。各選定後に `match_facts` で本番用途、モジュール、
関係、対象、出典を手書きの正解と照合し、主要機能に掲載したグループを数えます。
候補の不一致、入力や検査の失敗は `unscored` として残し、分母から除外します。
AIが失敗して方式Aに戻った場合は `plan.fallback` に理由を記録し、復帰後の出力を採点します。
この診断では掲載事実全体の誤記率、最重要、時間、費用、公開可否は評価しません。
4件から他の対象での有効性は判断できません。

## 保存記録の再生

次のコマンドはモデルを呼びません。入力と正解を読み直し、6方式、3シード、4件の計72例で、
選定過程、生成物のハッシュ、掲載と欠落を含む[記録](experiments/phase6m/controls.json)を照合します。
`unscored` が1件でもある場合や選定記録が欠けた場合は、再生失敗とします。

```sh
uv run --offline pytest tests/test_supplement_controls.py
uv run --offline python - <<'PY'
from pathlib import Path
from proofreadme.generation import json_text
from tools.supplement_controls import controls

path = Path("docs/experiments/phase6m/controls.json")
result = controls(recording=path)
assert json_text(result).encode() == path.read_bytes()
for trial in result["trials"]:
    print(trial["seed"], trial["method"], trial["coverage"], trial["unscored"])
PY
```

## 新規測定

本比較と同じローカルOllamaと導入済みモデルを使います。新規の出力先を指定してください。

```sh
mkdir -p reports
uv run --offline python - <<'PY'
from pathlib import Path
from proofreadme.generation import json_text
from proofreadme.ollama import Ollama
from tools.supplement_controls import controls

path = Path("reports/phase6m-controls.json")
with path.open("x", encoding="utf-8") as stream:
    result = controls(model=Ollama("qwen4:35b-a3b-nvfp4"))
    stream.write(json_text(result))
assert controls(recording=path) == result
assert result["provider_check"] == "ok"
assert all(not trial["unscored"] for trial in result["trials"])
PY
```
