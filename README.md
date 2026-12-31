# worldmodel_assignment

世界モデルの予測精度と，その予測に基づく行動選択の信頼性との関係を調べます．

[研究計画書の目次](docs/research_plan/README.md) ｜ [先行研究との比較と主張の根拠](docs/research_evidence.md)

## ディレクトリ構成

```text
worldmodel_assignment/
├── .github/
│   └── workflows/              # GitHub Actions の設定
├── README.md                   # プロジェクト概要・共同作業の手順
├── compose.yaml                # CPU Worker用のDocker Compose設定
├── docs/                       # 研究資料
│   ├── research_evidence.md    # 先行研究比較表・主張と根拠の対応表
│   └── research_plan/          # 研究計画書
└── research_tools/             # 研究支援ツール・実験基盤
    ├── AGENTS.md               # AIエージェントの作業規約
    ├── agents/                 # エージェントの役割・権限
    ├── infra/                  # Dockerfile・依存関係・環境検査
    ├── loops/                  # CPU Workerの並列起動確認
    ├── rules/                  # 研究・実験に関する規約
    └── tests/                  # 試験コード
```

## CPU Worker の動作確認

[Worker の CI](.github/workflows/research-ci.yml) は，`main` 向けの PR で次のファイルを変更すると自動で動きます．README などの文書だけの変更では起動しません．

- `research_tools/infra/`・`research_tools/loops/` 配下（`.md` を除く）と `research_tools/tests/test_infra*.py`
- `compose.yaml`，`.dockerignore`，`.github/workflows/research-ci.yml`

PR の **Checks** または [Actions の実行履歴](https://github.com/haruharu0326/worldmodel_assignment/actions/workflows/research-ci.yml) で，対象のコミットと `worker` ジョブのログを確認します．手動で確認する場合は，実行履歴の **Run workflow** を選びます．

| 試験 | 確認すること |
| --- | --- |
| [単体試験](research_tools/tests/test_infra_checks.py)（9件） | ホスト上で資源上限やスレッド数を模擬し，異常値や取得漏れを検出できるかを確認します． |
| [結合試験](research_tools/tests/test_infra.py)（1件） | Docker 内の実効上限，依存関係，入力の読み取り専用設定を確認します．Worker 数が 2 と 1 のときは各1件の JSON を保存し，0 のときは保存せずに拒否します． |

上限はコンテナ全体で **2 CPU・4 GiB・PID 64** です．親プロセスと各 Worker で，数値ライブラリの各スレッドプールを 1 スレッドに制限します．

両試験の件数とスキップなしの `OK`，保存した JSON 2件が合格条件です．必要な試験のスキップは[共通の試験方針](research_tools/AGENTS.md#共通の試験方針)に従い「未実施」とします．このジョブの確認範囲に，DB 登録，通し試験，世界モデルの学習・評価は含みません．

### 手元で再確認する場合

リポジトリ直下で Python 3.12 を使います．単体試験は Docker なしで実行できます．

```bash
python -B -m unittest -v research_tools.tests.test_infra_checks
```

結合試験には Docker Compose と cgroup v2 が必要です．Linux の一般ユーザーで以下を実行します．`unittest discover` ではスキップされるため，最後に試験ファイルを直接実行します．

```bash
export COMPOSE_DISABLE_ENV_FILE=1
export WORKER_USER="$(id -u):$(id -g)"
docker compose -f compose.yaml config --quiet
docker compose -f compose.yaml build worker
python -B research_tools/tests/test_infra.py
```

結果は `.local/phase1b/test-*/check-*.json` に保存されます．

## プロジェクトメンバー向けの手順

実験にはGoogle DriveとGoogle Colabを使います．連絡や質問はSlackのgr41のスレッドにまとめます．

### Google Drive のアクセス申請

1. 初回相談用PDFの2ページ目にある「実験用フォルダを開く」を選びます．
2. 実験に使うGoogleアカウントでアクセス権をリクエストします．申請すると，アカウントの名前とメールアドレスがフォルダの所有者に通知されます．

専用フォルダの「一般的なアクセス」は「制限付き」に設定し，共同作業に必要なファイルだけを置きます．フォルダのリンクはGitHubに掲載しません．

### Google Colab での実行

実験コードはこのリポジトリに含まれていません．ノートブックは版ごとに動作を検証してから，Google Driveの「02_実験用ノートブック」に追加します．共有後，各自の都合のよい時間に次の手順で実行します．

1. 同じ版のノートブックをColabで開き，各自のマイドライブに作業用のコピーを保存します．
2. CPUランタイムを選び，Pythonとライブラリの版を確認します．必要な設定はノートブック冒頭の手順に従います．
3. 実験条件と乱数シードを確認し，先頭から順にセルを実行します．

予備実験の基準環境は Python 3.12.16，NumPy 2.3.5，SciPy 1.17.0，scikit-learn 1.8.0 です．

### 実験の記録と確認

1. 実行した人は，ランタイムを終了する前に結果をダウンロードします．「04_実行結果」に実行IDごとのフォルダを作り，共有するファイルを保存します．
2. 実行IDをgr41のスレッドで共有します．記録担当者が「03_実験記録」の「世界モデル実験結果管理表.xlsx」に実行ID，日時，実行者，コードの版，シード，実行環境，実験条件，結果の保存先を記入します．
3. 実行者とは別のメンバーが同じ条件で再実行し，結果を照合します．再実行には新しいIDを付け，元の実行IDと一緒に管理表に記録します．各回の結果を残し，差があれば条件や集計方法を同じスレッドで確認します．
