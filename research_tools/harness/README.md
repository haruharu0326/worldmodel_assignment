# Phase 2A　実験記録と再利用

[実験管理規約](../rules/experiment_management.md) に沿って、1つの実験群と学習シードの組を1ジョブとして扱う。実行ごとに専用のディレクトリを作り、開始時の条件を `started.json` に、実行結果を `run.json` に記録する。既存の `run.py check` が出力する `check-*.json` は起動確認として別に保存する。

## 人工データで確認する

リポジトリ直下で Python 3.12 の標準ライブラリだけで実行できる。ハードリンクを作成できるローカル領域を使う。

```bash
python -B -m unittest discover -s research_tools/tests -p "test_phase2a*.py" -v
```

次の例では一時ディレクトリに2行の人工データを保存し、再利用を判定する。環境情報、経過時間、メモリはテスト用の仮値である。

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from research_tools.harness import run_record as rr
from research_tools.tests.phase2a_fixture import fixture

with TemporaryDirectory() as tmp:
    source, spec, env = fixture(Path(tmp))

    def current():
        return rr.snapshot(spec, source, env)

    folder = rr.start(tmp, current, operator="test", source_ref="../source")
    (folder / "scores.csv").write_text("state,score\n0,4\n1,6\n", encoding="utf-8")
    rr.finish(folder, current, elapsed_seconds=0.1, peak_memory_bytes=1024)
    receipt = (folder.name, rr.sha(folder / "run.json"))
    record = rr.reuse(folder, current, expected_id=receipt[0], trusted_sha256=receipt[1])
    print(record["status"])  # completed
```

## 呼び出すときの注意

- [設定例](../tests/phase2a_fixture.py) の `spec` に目的、元データの区分、分析区分、計画書タグ、コード・検算器の版、シード、比較条件、入出力、完了条件、試行上限を指定する。入力は `source`、出力は実行ディレクトリからの相対パスで指定する。CSVはヘッダーを除く行数と識別列、必要な場合は有限性を確認する列を記す。その他はファイル単位で数える。コード、検算器、入出力に `sha256` を指定すれば実体と照合する。
- `current()` は呼ばれるたびに、事前に決めた設定、入力の実体、実行環境から `snapshot()` を作る。既存の記録を期待値として流用しない。実際の環境で `observe()` を使う場合は、数値ライブラリの読み込み後に実行し、イメージの識別子、CPU型番、Worker数、追加依存先を渡す。cgroupの上限が未確認なら判定を保留する。CPUとCUDAは別条件として照合する。
- `finish()` は1回だけ呼ぶ。呼出側の処理が失敗したときは `failure` に理由、`last_confirmed` に最後の確定区間を指定する。記録の欠落、未完了、失敗、変更を検出した場合、`reuse()` は `Hold` を送出する。原本を保全し、上書きや自動再実行を避ける。再実行は新IDで `original_id` と `reason` を指定する。
- 確定時に `receipt` を実行ディレクトリの外で保管する。再利用時の `trusted_sha256` には、保管したファイル全体のハッシュを渡す。記録内部の `record_sha256` は自己参照を除いた内容を対象とする。
- この処理は指定された入出力を照合する。学習・評価の独立性、数値の正しさ、試行回数の制御、結果の採否は各工程で別に確認する。

## 人が確認する手順

Python 3.12 のターミナルで、リポジトリ直下から実行する。テストは人工データを一時領域に作る。Docker、GPU、データベースは不要。Windows で python が使えなければ py -3.12 に読み替える。

1. 上の全件試験を実行し、39件の成功を確認する。シンボリックリンクを作成できない環境では対象の試験がスキップされるため、スキップ件数も記録する。
2. 下記の5件は今回の回帰試験。出力の検査中に別の出力、入力、コード、検算器を書き換える。完了処理では failed が残り、再利用では Hold になる。読み込み済みの版が異なる場合も Hold になる。一時ファイル削除だけの失敗は警告になり、先に起きた保存エラーを隠さない。

```bash
python -B -m unittest -v research_tools.tests.test_phase2a_regression.Consistency
```

3. 手で値を変えて確認するには、ターミナルで `python -B` を起動し、次を順に貼り付ける。表示された一時フォルダだけを編集する。

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from research_tools.harness import run_record as rr
from research_tools.tests.phase2a_fixture import fixture

tmp = TemporaryDirectory()
root = Path(tmp.name)
source, spec, env = fixture(root)
current = lambda: rr.snapshot(spec, source, env)
folder = rr.start(root, current, operator="manual")
scores = folder / "scores.csv"
_ = scores.write_bytes(b"state,score\n0,4\n1,6\n")
print(rr.finish(folder, current, elapsed_seconds=1, peak_memory_bytes=1024)["status"])
digest = rr.sha(folder / "run.json")
check = lambda: rr.reuse(folder, current, expected_id=folder.name, trusted_sha256=digest)
print(check()["status"], scores)
```

2回とも completed を確認する。Python を開いたまま、表示された scores.csv の最後の行を 1,6 から 1,8 に変え、上書き保存する。その後、同じ Python で次を1行ずつ実行する。

```python
check()
print(rr.sha(folder / "run.json") == digest)
tmp.cleanup()
```

最初の行で Hold と outputs.scores.csv.sha256 が表示され、次の行が True なら合格。最後の行で試験用の一時領域だけを片付ける。結果を記録する場合はその前に日時、実行者、コミット、Python 版、期待値、実際の表示を控える。

## 検査の範囲

- 各ファイルを読み終えた時点と一連の照合の最後に、ファイルの識別子、サイズ、更新・変更時刻などを確認する。この検査はファイルをロックしない。最終確認後の書き換えを防ぐため、確定済みの領域を他の処理から更新しない。
- observe は固定5パッケージで読み込み済みのモジュールの版をインストール情報と照合する。scikit-learn のモジュール名は sklearn。Notebook で不一致が出たらカーネルを再起動し、版を再確認する。読み込み前のパッケージはインストール情報のみを記録する。
- ハードリンクによる公開後に一時ファイルの削除だけが失敗した場合、確定したファイルは有効で、警告に残存パスを出す。一時ファイルは原本と同じ実体を参照し得るため編集しない。
