# 実験記録の検索用データベース

実行原本は実行IDごとのファイルとして保管する。PostgreSQL 17 には照合済みの完了記録を登録し、実験条件と指標をまとめて検索できるようにする。登録はホスト側で行う。既存の CPU Worker は DB 接続情報も追加依存も必要としない。

## 登録に必要な機能

スキーマの作成、人工データによるトランザクション試験、SQL の確認には台帳の機能だけを使う。実行記録を登録するときは、公開関数 `register` が[実験記録の照合](../harness/README.md)を行う `research_tools.harness.run_record` を呼び出す。このモジュールを読み込めない場合は DB に接続する前に登録を停止する。

## 試験

リポジトリのルートから実行する。通常の単体試験は Python 標準ライブラリとメモリ内 SQLite で、テーブルへの追加・重複・不正な上流参照・失敗時の取り消しを確認する。実運用の接続先は PostgreSQL を想定する。

```bash
python -B -m unittest -v research_tools.tests.test_phase2b
```

登録側の仮想環境にだけ次の依存を導入する。最後のコマンドは接続せずに初期 SQL を出力する。

```bash
python -m pip install -r research_tools/database/requirements-db.txt
python -B -m alembic -c research_tools/database/alembic.ini upgrade head --sql
```

ローカルの試験専用 PostgreSQL 17 で結合試験を行う場合は、スキーマ作成権限のある接続先を `TEST_DATABASE_URL` に指定して単体試験と同じコマンドを実行する。専用の一時スキーマで移行・登録・障害・検索を検査し、最後にトランザクション全体を取り消す。公開関数を使う試験では実行原本を再照合し、ハッシュ不一致・重複・出力差し替えを拒否することも確認する。接続先が未設定の場合は結合試験4件をスキップする。

## 初期設定

既存の PostgreSQL 17 を用意するか、必要に応じてルートの `compose.db.yaml` を別プロジェクトとして使う。Compose では `WM_DB_PASSWORD` を外部から渡し、変更する場合だけ `WM_DB_PORT` を指定する。既定はローカルの 55432 番、DB 名は `worldmodel`、初期所有者は `wm_owner`。保存領域は専用の名前付きボリュームとする。接続情報は Git、実験記録、ログに書かない。

新規 DB への移行は接続先を確認してから行う。移行用の `DATABASE_URL` と試験用の `TEST_DATABASE_URL` は分け、どちらも `postgresql+psycopg://` 形式を使う。

```bash
python -B -m alembic -c research_tools/database/alembic.ini upgrade head
python -B -m alembic -c research_tools/database/alembic.ini current
```

共有環境では初期所有者と登録担当、閲覧担当を分ける。登録担当には対象スキーマの利用と4表の SELECT、INSERT を許可し、閲覧担当は SELECT に限る。初期移行にロールや権限の自動付与は含めていない。

## 登録

完成した実行フォルダと、確定時に別途保全した `run.json` 全体の SHA-256 を用意する。ファイル内の `record_sha256` とは対象が異なる。`current` は承認済みの条件と照合元の原本から毎回新しい `run_record.snapshot(...)` を作る関数とする。

```python
from research_tools.database import register

register(engine, folder, current, expected_id=run_id, trusted_sha256=receipt)
```

SQLAlchemy Engine を渡すと1トランザクションで確定する。ドライバの自動コミットが有効なら Engine、Connection の両方で書き込み前に停止する。既にトランザクション中の Connection を渡すと、セーブポイントを使い、最後の確定は呼出側が行う。

| テーブル | 保存内容 |
|---|---|
| experiments | 実験ID、目的、元データ区分、分析区分 |
| runs | 実行ID、再実行元と理由、上流工程、条件、シード、版、環境、計測値、外部ハッシュ |
| artifacts | 入出力の相対パス、件数、バイト数、ハッシュ |
| metrics | 検証した集計ファイルから取り出した指標 |

工程は通常の `run`（省略時）、選択の `select`、採点の `evaluate` に限る。選択には choices.json、採点には summary.json を出力として必須にし、各ファイルを他の工程の出力に含めることを禁止する。採点だけに upstream を指定する。移行 0002_stage は工程名と上流IDの有無を検査する。既存の 0001_catalog にも適用できる。不正な既存行がある場合は移行が停止するため、原本を確認する。自動修正や削除は行わない。

選択工程 `select` は採点工程 `evaluate` より先に登録する。採点記録の `contract.upstream` と登録済みの選択記録について、実行ID、実験ID、学習シード、記録全体のハッシュを照合する。採点入力の `runs/<選択ID>/run.json` と `runs/<選択ID>/choices.json` も必須。前者は台帳の実行記録、後者は選択時の出力の SHA-256 と一致することを確認する。再実行元 `original_run_id` には未登録の失敗試行もあり得るため、上流工程と区別する。

指標は `summary.json` の C、D、L_short、L_full、retained と、人工例の `scores.csv` の平均だけを対象にする。登録時は非負の損失、保持率の範囲、C + D = L_short を確認する。採点そのものの独立検算は別工程で行う。

検索例は [catalog_query.sql](catalog_query.sql) にある。同一シードの再試行は履歴として残し、解析では採用する実行IDと理由を別途記録する。重複・不一致・書込失敗時は対象トランザクションを取り消す。処理を取り外すときは登録を止めて原本を保全する。履歴削除を伴う自動ダウングレードは実装していない。

## 人が確認する手順

### 作業環境を用意する

Python 3.12 と Git を使う。手元に実験記録と台帳のコードが揃っていれば、リポジトリ直下で `git rev-parse HEAD` を実行して対象の版を控える。新しく取得する場合は、書き込み可能な親フォルダで次のコマンドを実行する。

```bash
git clone --depth 1 --branch main https://github.com/haruharu0326/worldmodel_assignment.git
cd worldmodel_assignment
git rev-parse HEAD
```

Bash または WSL2 では、次の手順で仮想環境を用意する。

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r research_tools/database/requirements-db.txt
```

Windows PowerShell では次の手順を使う。仮想環境の有効化に制限がある場合は、有効化を省き、以降の `python` を `.\.venv\Scripts\python.exe` に読み替える。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r research_tools/database/requirements-db.txt
```

### 実行と期待値

1. まず `TEST_DATABASE_URL` が未設定のターミナルで、下記の実験記録と台帳の試験を行う。[実験記録の確認手順](../harness/README.md#人が確認する手順)も参照。
2. PostgreSQL 17 のローカル試験専用DBで、専用スキーマを作成できるユーザーを用意する。既存の共有DBや実験DBは使わない。接続先の例は `postgresql+psycopg://wm_test@127.0.0.1:5432/wm_test`。DB名とポートは実際の試験環境に合わせ、パスワードは接続ユーザーの pgpass などで管理する。
3. Bash では `export TEST_DATABASE_URL='接続先'`、PowerShell では `$env:TEST_DATABASE_URL='接続先'` を指定して、同じ試験を再実行する。移行用の DATABASE_URL や Docker は不要。試験側で一時スキーマを作成し、最後にロールバックする。

```bash
python -B -m unittest -v research_tools.tests.test_phase2a_record research_tools.tests.test_phase2a_regression
python -B -m unittest -v research_tools.tests.test_phase2b
```

| 試験用 PostgreSQL 17 の接続先 | 実験記録の試験 | 台帳の試験 |
|---|---|---|
| 未設定 | 39件成功 | 8件成功、結合試験4件をスキップ |
| 設定済み | 39件成功 | 12件成功、スキップなし |

実験記録の試験には、ハードリンクとシンボリックリンクを作成できる一時領域を使う。シンボリックリンクを作れない環境では該当試験がスキップされる。試験名ごとの結果、実施日時、担当者、対象コミット、Python と PostgreSQL の版をメモする。接続情報は記録に含めない。

### 登録結果を自分で確かめる

試験用 DB の接続先を設定した仮想環境で `python -B` を起動する。次の例は実験用ファイルを使わずに、登録済みの親と異なる選択結果を入力したときの行数を確認する。試験用の内部関数を使う。実際の取込は必ず公開関数 register を経由する。

```python
from research_tools.tests.test_phase2b import CatalogTests, synthetic, evaluation, DIGEST
from research_tools.database import repository as db

case = CatalogTests()
child = evaluation()
key = "runs/parent/choices.json"
child["contract"]["input_files"][key]["sha256"] = "c" * 64
with case.postgresql() as conn:
    db._write(conn, synthetic("parent", "select"), DIGEST, {})
    try:
        db._write(conn, child, "d" * 64, {"C": 1})
    except ValueError as exc:
        print(exc)
    print(conn.exec_driver_sql("SELECT run_id, stage FROM runs ORDER BY run_id").all())
    print(conn.exec_driver_sql("SELECT count(*) FROM metrics").scalar())

case.doCleanups()
```

親の choices.json のハッシュは b が64個。上の例で c を指定した場合は upstream のエラー、親1件、指標0件が期待値。次に同じ例の c を b に変えて先頭から再実行すると、親子2件、指標1件になる。子の学習シードを変更した場合にも親との対応不一致で停止する。

追加で試験名 `test_autocommit_rejected_before_sql` がエンジンと接続の両方でSQL発行前に停止すること、`test_postgresql_17` が最後の指標書込に失敗すると4表の追加がすべて0件に戻ること、`test_selection_receipt_with_phase2a` が実ファイルを使う公開関数でも差し替えを拒否することを確認する。
