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
