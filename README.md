# worldmodel_assignment

世界モデルの予測精度と，その予測に基づく行動選択の信頼性との関係を調べます．

[研究計画書](docs/research_plan/README.md) ｜ [先行研究との比較と主張の根拠](docs/research_evidence.md) ｜ [メンバー向けの手順](#プロジェクトメンバー向けの手順)

## 実験基盤でできること

- [選択・採点](research_tools/harness/selection/README.md)　候補を予測値だけで選び，選択を確定してから実測報酬で採点します．
- [実験記録](research_tools/harness/README.md)　実行ごとに条件と結果を保存します．再利用時には入力，コード，実行環境，出力を記録と照合します．
- [検索用の台帳](research_tools/database/README.md)　結果の原本はファイルで保管します．照合済みの記録を PostgreSQL 17 に登録すると，条件や指標で検索できます．

## ディレクトリ構成

```text
worldmodel_assignment/
├── .agents/skills/             # Codex が各 Skill を読み込むためのリンク
├── .claude/skills/             # Claude Code が同じ Skill を読み込むためのリンク
├── .github/
│   └── workflows/              # CPU Worker と実験基盤の自動試験
├── CLAUDE.md                   # ルートでの Claude Code 起動時に作業規約を読み込む
├── README.md                   # プロジェクト概要・共同作業の手順
├── compose.yaml                # CPU Worker の起動設定
├── compose.db.yaml             # PostgreSQL の起動設定
├── docs/
│   ├── research_evidence.md    # 先行研究比較表・主張と根拠の対応表
│   └── research_plan/          # 研究計画書
└── research_tools/
    ├── AGENTS.md               # AI エージェントの作業規約
    ├── agents/                 # エージェントの役割・権限
    ├── database/               # 台帳の作成・登録・検索
    ├── harness/                # 実験記録・再利用・選択・採点
    ├── infra/                  # Dockerfile・依存関係・環境検査
    ├── loops/                  # CPU Worker の並列起動確認
    ├── rules/                  # 研究・実験に関する規約
    ├── skills/                 # 研究レビューの手順
    │   ├── literature-gap-analysis/  # 先行研究との差分分析
    │   └── claim-evidence-gate/      # 主張と根拠の照合
    └── tests/                  # 試験コード・人工データの通し試験
```

## 研究レビューに使う Skills

このリポジトリを開き，次のコマンドの後にスペースを入れて依頼内容を書きます．Codex と Claude Code は同じ手順を使います．

| 手順 | Codex | Claude Code |
| --- | --- | --- |
| [先行研究との差分分析](research_tools/skills/literature-gap-analysis/SKILL.md) | `$literature-gap-analysis` | `/literature-gap-analysis` |
| [主張と根拠の照合](research_tools/skills/claim-evidence-gate/SKILL.md) | `$claim-evidence-gate` | `/claim-evidence-gate` |

**依頼の例**

- Codex　`$literature-gap-analysis 研究計画書の第6.1節と文献[4]を比較し，探索量を増やしたときの平均成績と個別の低下をどう評価しているか整理して。`
- Claude Code　`/claim-evidence-gate 研究計画書の第6.1節にある探索量に関する主張を文献[4]と[8]の原典に照らし，確認できた範囲と不足する根拠を示して。`

各 Skill は[レビュー用の表](docs/research_evidence.md)に合わせて，追加・修正する行の案を返します．ファイルへの反映は更新を依頼した場合に限ります．検証判定と，研究者による主張の採否・公開の承認は分けて扱います．Claude Code はリポジトリ直下で起動すると，[CLAUDE.md](CLAUDE.md) から[作業規約](research_tools/AGENTS.md)を読み込みます．

`.agents/skills/` と `.claude/skills/` から `research_tools/skills/` の各フォルダを相対シンボリックリンクで参照します．リンクが通常ファイルとして展開される環境では，上表の `SKILL.md` のパスを指定して「この手順に従って」と依頼してください．

## GitHub Actions での確認

PR の **Checks** または下表の実行履歴で，対象コミットと各ステップの結果を確認します．ログの確認だけなら，手元で Docker を起動する必要はありません．どちらの CI も世界モデルの学習や本実験は実行しません．

| 実行履歴 | 現在の main で確認する内容 | 制限時間 |
| --- | --- | --- |
| [Worker](https://github.com/haruharu0326/worldmodel_assignment/actions/workflows/research-ci.yml) | 資源上限などを模擬する単体試験9件と，Docker で実測する結合試験1件 | 10分 |
| [実験基盤（記録・選択・採点・台帳）](https://github.com/haruharu0326/worldmodel_assignment/actions/workflows/phase2-ci.yml) | CI の判定4件，実験記録39件，SQLite 8件，選択・採点23件，PostgreSQL 結合4件の計78件と，人工データの通し試験 | 20分 |

**Worker** では，コンテナ全体の実効上限（2 CPU・4 GiB・PID 64）と，親子プロセスで数値ライブラリの各スレッドプールが1スレッドに制限されていることを確認します．Worker 数を2と1にして起動すると，それぞれ1件の JSON が保存されます．0を指定したときは，保存せずにエラーになることも確認します．

**人工データの通し試験** では，候補の選択から採点，台帳への登録までを確認します．

1. CI 専用の Docker イメージで，2状態・各3候補から予測値だけで選択します．実測報酬の表は採点時にだけ使います．
2. ホストで状態別の全項目と平均を検算し，選択と採点の記録を試験用の PostgreSQL に登録します．DB 接続情報は Worker に渡しません．
3. 親子の実行記録2件，出力3件，指標5件を原本と照合し，試験用の登録をロールバックします．

### いつ実行されるか

`main` 向けの PR で，下記のファイルやディレクトリを変更すると自動実行されます．`research_tools/` 配下の `.md` は除外され，ルートの README だけを変更した場合も起動しません．

- **両方**　`research_tools/infra/`・`research_tools/loops/` 配下，`research_tools/tests/test_infra*.py`，`compose.yaml`，`.dockerignore`
- **Worker のみ**　[Worker のワークフロー](.github/workflows/research-ci.yml)
- **実験基盤のみ**　`research_tools/harness/`・`research_tools/database/` 配下，`research_tools/tests/` 直下のその他の Python ファイル，`compose.db.yaml`，[実験基盤のワークフロー](.github/workflows/phase2-ci.yml)

手動実行する場合は，実行履歴の **Run workflow** から対象ブランチを選びます．実験基盤の `require_e2e` は，通し試験に必要な機能が揃っていない場合に失敗させる設定です（既定はオン）．機能が揃っていれば，オフでも通し試験を実行します．

### 結果の読み方

- 必須試験は，規定件数の成功とスキップ0件が合格条件です．通し試験は，実行概要に「人工データの通し試験成功」と表示されたことを確認します．
- 必要な試験がスキップされた場合は「未実施」です．変更内容から不要な試験は理由を添えて「対象外」とします．
- [共通の試験方針](research_tools/AGENTS.md#共通の試験方針) に沿って，CI の結果は自己点検として扱います．PR 本文には対象の版，結果とログへのリンク，追加検証，未確認の範囲を記します．

## 手元で再確認する場合

リポジトリ直下で Python 3.12 を使います．依存パッケージは仮想環境にインストールしてください．

<details>
<summary>Docker や DB サーバーを使わない単体試験</summary>

実験記録の試験には，ハードリンクとシンボリックリンクを作成できる一時領域が必要です．

```bash
python -B -m unittest -v research_tools.tests.test_infra_checks
python -B -m research_tools.tests.ci_phase2 record
python -B -m research_tools.tests.ci_phase2 sqlite
```

</details>

<details>
<summary>CPU Worker の Docker 結合試験</summary>

Docker Compose と cgroup v2 が使える Linux 環境で，一般ユーザーとして実行します．`unittest discover` ではスキップされるため，試験ファイルを直接実行します．

```bash
export COMPOSE_DISABLE_ENV_FILE=1
export WORKER_USER="$(id -u):$(id -g)"
docker compose -f compose.yaml config --quiet
docker compose -f compose.yaml build worker
python -B research_tools/tests/test_infra.py
```

起動確認の結果は `.local/phase1b/test-*/check-*.json` に保存されます．実験記録の `run.json` とは別のファイルです．

</details>

<details>
<summary>選択・採点のホスト試験</summary>

Linux で `libseccomp.so.2` とハードリンクを使えることを確認します．

```bash
python -m pip install --only-binary=:all: -r research_tools/infra/requirements.lock
python -B -m research_tools.tests.ci_phase2 selection
```

</details>

<details>
<summary>PostgreSQL 17 の結合試験</summary>

[台帳の設定手順](research_tools/database/README.md#初期設定) に沿って，ローカルに試験専用の PostgreSQL 17 を用意します．[DB 用の Compose 設定](compose.db.yaml) も使えます．スキーマ作成権限のある試験用の接続先を，ホスト側の `TEST_DATABASE_URL` に `postgresql+psycopg://` 形式で指定します．共有 DB や実験用 DB は使いません．

```bash
python -m pip install --only-binary=:all: -r research_tools/database/requirements-db.txt
python -B -m research_tools.tests.ci_phase2 postgres
```

このコマンドは接続先が未設定なら失敗します．[台帳の単体試験](research_tools/database/README.md#試験) を通常の `unittest` で実行した場合は，接続先が未設定なら PostgreSQL の4件をスキップします．

</details>

## プロジェクトメンバー向けの手順

共同作業では Google Drive と Google Colab を使います．連絡や質問は Slack の gr41 のスレッドにまとめます．

### Google Drive のアクセス申請

1. 初回相談用PDFの2ページ目にある「実験用フォルダを開く」を選びます．
2. 実験に使うGoogleアカウントでアクセス権をリクエストします．申請すると，アカウントの名前とメールアドレスがフォルダの所有者に通知されます．

専用フォルダの「一般的なアクセス」は「制限付き」に設定し，共同作業に必要なファイルだけを置きます．フォルダのリンクはGitHubに掲載しません．

### Google Colab での実行

学習・シミュレーション用のノートブックは版ごとに動作を検証してから，Google Drive の「02_実験用ノートブック」に追加します．共有後，各自の都合のよい時間に次の手順で実行します．

1. 同じ版のノートブックをColabで開き，各自のマイドライブに作業用のコピーを保存します．
2. CPUランタイムを選び，Pythonとライブラリの版を確認します．必要な設定はノートブック冒頭の手順に従います．
3. 実験条件と乱数シードを確認し，先頭から順にセルを実行します．

予備実験の基準環境は Python 3.12.16，NumPy 2.3.5，SciPy 1.17.0，scikit-learn 1.8.0 です．

### 実験の記録と確認

1. 実行した人は，ランタイムを終了する前に結果をダウンロードします．「04_実行結果」に実行IDごとのフォルダを作り，共有するファイルを保存します．
2. 実行IDをgr41のスレッドで共有します．記録担当者が「03_実験記録」の「世界モデル実験結果管理表.xlsx」に実行ID，日時，実行者，コードの版，シード，実行環境，実験条件，結果の保存先を記入します．
3. 実行者とは別のメンバーが同じ条件で再実行し，結果を照合します．再実行には新しいIDを付け，元の実行IDと一緒に管理表に記録します．各回の結果を残し，差があれば条件や集計方法を同じスレッドで確認します．
