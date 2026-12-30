# Phase 2B　実験記録の検索用データベース

実行原本は実行IDごとのファイルとして保管する。PostgreSQL 17 には照合済みの完了記録を登録し、実験条件と指標をまとめて検索できるようにする。登録はホスト側で行う。既存の CPU Worker は DB 接続情報も追加依存も必要としない。

## 導入順

Phase 2B 単独でスキーマの作成、人工データによるトランザクション試験、SQL の確認ができる。実行記録を取り込む公開関数は Phase 2A の `research_tools.harness.run_record` を呼び出す。2A が未導入なら、DB に接続する前に登録を停止する。2A と 2B の取り込み順はどちらが先でもよい。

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

ローカルの試験専用 PostgreSQL 17 で結合試験を行う場合は、スキーマ作成権限のある接続先を `TEST_DATABASE_URL` に指定して単体試験と同じコマンドを実行する。専用の一時スキーマで移行・登録・障害・検索を検査し、最後にトランザクション全体を取り消す。2A の導入後は公開関数で実行原本を再照合し、ハッシュ不一致・重複・出力差し替えを拒否する試験も行う。接続先を未指定の場合は2件、2A だけが未導入の場合は公開関数の1件をスキップする。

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

SQLAlchemy Engine を渡すと1トランザクションで確定する。既にトランザクション中の Connection を渡すと、セーブポイントを使い、最後の確定は呼出側が行う。

| テーブル | 保存内容 |
|---|---|
| experiments | 実験ID、目的、元データ区分、分析区分 |
| runs | 実行ID、再実行元と理由、上流工程、条件、シード、版、環境、計測値、外部ハッシュ |
| artifacts | 入出力の相対パス、件数、バイト数、ハッシュ |
| metrics | 検証した集計ファイルから取り出した指標 |

選択工程 `select` は採点工程 `evaluate` より先に登録する。採点記録の `contract.upstream` と登録済みの選択記録について、実行ID、実験ID、学習シード、記録全体のハッシュを照合する。再実行元 `original_run_id` には未登録の失敗試行もあり得るため、上流工程と区別する。

指標は `summary.json` の C、D、L_short、L_full、retained と、人工例の `scores.csv` の平均だけを対象にする。登録時は非負の損失、保持率の範囲、C + D = L_short を確認する。採点そのものの独立検算は別工程で行う。

検索例は [catalog_query.sql](catalog_query.sql) にある。同一シードの再試行は履歴として残し、解析では採用する実行IDと理由を別途記録する。重複・不一致・書込失敗時は対象トランザクションを取り消す。処理を取り外すときは登録を止めて原本を保全する。履歴削除を伴う自動ダウングレードは実装していない。
