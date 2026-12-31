# 予測値で候補を選び、実測報酬で採点する

1ジョブで1環境、1モデル対、1学習シード、1分割を扱う。選択と採点には[実験記録の仕組み](../README.md)を使い、それぞれ別の実行IDを付ける。DBへの登録は任意で、選択プロセスはDBに接続しない。既存の Worker、学習ループ、シミュレータには変更を加えない。

## 動作確認

Linux、Python 3.12、NumPy 2.3.5、libseccomp.so.2、ハードリンク対応の作業領域が必要。リポジトリ直下で以下を実行する。人工データの環境情報は試験用の仮値。libseccomp の版は実測する。

```bash
python -B -m unittest -v research_tools.tests.test_phase2c
```

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from research_tools.harness import run_record as rr
from research_tools.harness.selection.pipeline import execute
from research_tools.tests.test_phase2c import make_job

with TemporaryDirectory() as tmp:
    root, env, plan, truth = make_job(Path(tmp))
    sel = execute(root, lambda: env, "select", "test", plan_sha=plan)
    ev = execute(root, lambda: env, "evaluate", "test", plan_sha=plan,
                 parent=sel, truth_sha=truth)
    print(rr.read(root / "runs" / ev[0] / "summary.json"))
```

人工データ2状態の手計算値を以下に示す。ホスト試験と Docker 出力の検算では、行順と各行の全項目を照合する。例えば D の 3 と 0 を入れ替えると、平均は同じでも検査に失敗する。

| state | best | best_kept | J_short | J_full | C | D | L_short | L_full | retained |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | 9 | 7 | 4 | 9 | 2 | 3 | 5 | 0 | false |
| 1 | 10 | 10 | 10 | 10 | 0 | 0 | 0 | 0 | true |

平均は C = 1、D = 1.5、L_short = 2.5、L_full = 0、retained = 0.5。研究結果として扱わない。

## Notebook と接続する位置

1. データ生成直後、学習・重み選択・評価に使った元の初期状態と、分割以前から維持したエピソード等の識別子を保存する。倒立振子であれば、評価初期値 theta0 と omega0 は列方向に結合し、行動列が3次元なら末尾に操作次元を足す。学習・検証も同じ物理量・単位・表現を用いる。由来が分からない場合は停止する。
2. 新旧の重み確定後、同じ全候補を予測した直後に両予測表を保存する。既存の実測値を含む NPZ を子に渡さない。モデルや候補が片方だけの既存結果はここで保留する。
3. 新しいジョブ領域で一度だけ pipeline.archive_code(root) を呼び、job.json と入力ハッシュを固定する。job.json 全体の SHA-256 は別に保全する。条件例は [make_job](../../tests/test_phase2c.py) を参照。実行時は環境を取得し直す関数を渡す。`run_record.observe` が返す環境情報を `env` とし、`env["libraries"]["libseccomp"] = isolation.version()` を追加する。
4. 実測値を添字で参照する直前で select を実行する。返された実行IDと run.json 全体の SHA-256 を外部に保全する。旧予測の上位 k 本を残し、新予測でその集合内と全候補内の各1本を選ぶ。同点は候補IDの小さい方を優先する。
5. 選択確定後にだけ採点側で実測表と事前に保全したそのハッシュを渡す。evaluate は親の完了・環境・版・選択出力を再照合し、別の実行IDに各状態の得点と集計を保存する。上流は upstream で参照し、再実行元 original_run_id と区別する。

## 入力契約

job.json の input_sha256 は次の上4行に含まれる9ファイルの名前と各ファイル全体の SHA-256 の対応。実測表は別管理。事前に承認した期待値を使い、取込時に対象ファイルから期待値を作り直さない。

| ファイル | 内容 |
|---|---|
| train.npy、valid.npy、eval.npy | 各行が同じ表現の初期状態。行数は train_sizes の最終値、valid_count、states。列数は共通 |
| actions.npy | 形状 (states, n, horizon, 操作次元)。配列はすべて有限、C順、小端の float64 |
| splits.csv | split,state,source_id の順。split は train、valid、eval。同じ由来または同一初期状態の分割間重複で停止 |
| old.bin、new.bin、old.csv、new.csv | 元の重みのバイト列と予測表。列順は state,candidate,start_sha256,actions_sha256,model_sha256,prediction |
| private/truth.csv | state,candidate,start_sha256,actions_sha256,J の順。J は実測累積報酬で、候補外も含め全件必須 |

state と candidate は各軸の0始まりの連番。行順は任意。重複キー、欠損、非有限値、余分な列を拒否する。validation.array_hash は初期状態1行または行動列1本について、dtype と shape の正規化JSONと、符号付きゼロを揃えたC順の配列バイト列を続けてハッシュ化する。モデルは該当する bin 全体の SHA-256。条件の candidate_counts は [k,n]、horizons は1要素で、1 ≤ k ≤ n とする。

## 何を検証するか

- select の子は空の作業ディレクトリ、空の引き継ぎ環境、標準入出力と標準エラーのパイプで起動する。必要なモジュールを読み込んでから Linux seccomp を適用し、その後に k と2枚の予測行列だけを受け取る。ファイルを開く操作やネットワーク接続を許可しない。失敗時や30秒超過時の無制限実行への切り替えは行わない。
- 管理側は選択を別の順位計算で検査してから choices.json を確定する。採点時は選択の実行記録を照合し、`run_record` で実測表の件数とハッシュを検査する。採点側は選択を再検算した後、実測値を結合する。最大実測値を B、残した集合の最大を b、絞り込み時と全件時の選択の実測値を R、F とする。C = B − b、D = b − R、L_short = B − R、L_full = B − F。retained は B = b の割合で、同点の最良が1本でも残れば成功。C + D と L_short の照合は絶対・相対許容差ともに 1e-12。状態に等しい重みを置く。
- [検索用の台帳](../../database/README.md#登録)に登録する場合は、ホスト側で `select`、`evaluate` の順に実行記録を `register` へ渡す。current には上の execute と同じ条件、評価時は親の控えと実測表のハッシュも渡す。DBアクセス情報を Worker に渡さない。
- 選択・採点結果を保存した直後に、読み戻したバイト列から内容を照合して SHA-256 を控える。完了時の出力一覧とハッシュが一致しなければ、失敗を記録して停止する。確定後のファイルは書き換えない。
- 開始前の検査で止まれば実行IDは発行しない。開始後の処理失敗は failed にする。保存障害などで確定できない記録は採用しない。原本は上書きしない。時間は開始記録後の処理時間、メモリは親プロセスの生存期間中のピークRSS。子プロセスを含む合計の上限管理は呼出側で行う。

この検査の対象は提出された分割台帳・元配列と選択処理である。上流の学習で評価情報を使っていないこと、予測値が本当に指定の重みから得られたこと、任意の未信頼コードの安全性は保証しない。選択の子だけがOS制限の対象。元配列をメモリ上で扱うため実データでの規模確認が必要。通し試験では CI 専用の派生イメージに libseccomp を導入し、選択・採点コードを読み取り専用でマウントする。通常の Worker イメージの構成は維持する。
