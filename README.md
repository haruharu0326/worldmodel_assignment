# worldmodel_assignment

本リポジトリでは，世界モデル（world model）に関する課題を扱う．

## 概要

**課題名**　世界モデルの予測誤差と計画性能の関係

**目的**　世界モデルによる将来状態の予測精度が向上したとき，その予測に基づく行動選択も改善されるか否かを検証する．

## 研究内容

倒立振子（Pendulum-v1）に印加するトルク系列を一つの行動候補とする．同一の初期状態から，共通の行動候補群を世界モデルと物理シミュレータの双方で評価し，状態の予測精度と行動選択の信頼性との関係を検討する．

### 行動選択の信頼性の評価

- **候補の順位**　世界モデルの予測累積報酬に基づく順位と，シミュレータ上の累積報酬に基づく順位との一致度を評価する．
- **選択損失**　世界モデルは予測累積報酬が最大となる候補を選択する．シミュレータ上で最良の候補の累積報酬に対する，選択された候補の累積報酬の低下量を「選択損失」と定義する．両候補の比較には，いずれもシミュレータ上で得られた累積報酬を用いる．

### 学習データ量と探索量の影響

はじめに，予測の先読みステップ数を表す「計画長」を固定し，世界モデルの学習データ量と，一度に評価する候補数（以下，探索量）を変化させる．候補数を増加させる際は，既存の候補をすべて保持したうえで新たな候補を追加する．

各条件において，状態の予測誤差，および予測累積報酬と実現累積報酬との差を測定する．再計画を伴う制御においては，タスク成功率もあわせて評価する．さらに，候補数の増加前後で選択された行動の実現累積報酬を比較し，探索量の増加が有効に働く条件と，予測誤差に起因する選択の誤りによって報酬がかえって低下する条件とを分析する．

## ディレクトリ構成

```
worldmodel_assignment/
└── README.md   # このファイル
```

<!-- TODO: コードやデータを追加したら構成を更新 -->

## 環境構築

<!-- TODO: 使用する言語・ライブラリに合わせて更新 -->
```bash
git clone <このリポジトリのURL>
cd worldmodel_assignment
# 例: pip install -r requirements.txt
```

## 実行方法

<!-- TODO: 学習・評価などの実行コマンドを記述 -->
```bash
# 例: python train.py
```

## 結果

<!-- TODO: 実験結果・考察を記述 -->

## 参考文献

- Abel, D., Whitammer, E. S., Bhamidipaty, L. M., Kochenderfer, M., & Ramamoorthy, S. (2026). Imperfect world models are exploitable. *Advances in Neural Information Processing Systems (NeurIPS 2026)*. arXiv:2605.15960.
  - モデル誤差によって方策の優劣が逆転する現象と，計画の限界
- Parthasarathy, A., Kalra, N., Agrawal, R., LeCun, Y., Bounou, O., Izmailov, P., & Goldblum, M. (2026). Closing the train-test gap in world models for gradient-based planning. *Advances in Neural Information Processing Systems (NeurIPS 2026)*. arXiv:2512.09929.
  - 予測モデルの学習と計画時の利用のずれ，モデルと実環境の差の分析

<!-- TODO: 参照した論文・資料を追記 -->
