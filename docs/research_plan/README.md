# 世界モデルの予測精度と行動選択の信頼性

研究計画書　短縮版　2026年12月19日

本計画書では，研究の背景，仮説，実験条件及び判定基準を示す．予備実験については方法のみを掲載する．

## 読み方

- **初めて読むとき**　[第1章](./01_introduction.md)から[第4章](./04_hypotheses.md)までを読み，[結言](./08_conclusion.md)で全体を振り返る．
- **比較方法を知りたいとき**　[予備実験の方法](./05_pilot_study.md)で比較する条件を確認し，[リグレットと累積報酬の変化](./07_research_plan.md#sec-7-3)で評価指標の定義を読む．
- **本実験を始めるとき**　[仮説別の比較表](./07_research_plan.md#table-1)，[分担と工程](./07_research_plan.md#sec-7-8)，[記録する項目](./appendix.md#appendix-c)を確認する．

## 目次

| 章 | 掲載内容 |
| :--- | :--- |
| [第1章　緒言](./01_introduction.md) | 研究の背景，モデル悪用，基数的評価と順序的評価 |
| [第2章　目的](./02_objective.md) | 研究の目的と本文の構成 |
| [第3章　実験方法](./03_methods.md) | 倒立振子の開ループ評価，計画長，探索量，評価指標 |
| [第4章　仮説](./04_hypotheses.md) | [仮説1a〜1c](./04_hypotheses.md#sec-4-1)，[仮説2a〜2c](./04_hypotheses.md#sec-4-2)，[仮説3a・3b](./04_hypotheses.md#sec-4-3) |
| [第5章　予備実験の方法](./05_pilot_study.md) | 予測誤差の評価，候補の追加，学習データの分布，順位の変化と人工摂動 |
| [第6章　本研究の位置付け](./06_positioning.md) | 先行研究の到達点と本研究で検証する点 |
| [第7章　研究計画](./07_research_plan.md) | 本実験の条件，数式，判定基準，工程（式1〜20，Table 1〜6） |
| [第8章　結言](./08_conclusion.md) | 検証する問いのまとめ |
| [付録](./appendix.md) | データ生成，人工摂動，誤差の上限，感度分析（式21・22，Table 7） |
| [参考文献](./references.md) | 引用順の文献一覧と謝辞 |

## 実験時の参照先

| 確認する事項 | 本文 | 補足 |
| :--- | :--- | :--- |
| 学習と評価 | [7.1　データの構成](./07_research_plan.md#sec-7-1)，[7.2　予測精度](./07_research_plan.md#sec-7-2) | [付録A　乱数と学習手順](./appendix.md#appendix-a) |
| 候補の順位と報酬 | [7.3　行動選択の評価](./07_research_plan.md#sec-7-3)，[7.4　順位が変わる過程](./07_research_plan.md#sec-7-4) | [付録B　順位の変化と人工摂動](./appendix.md#appendix-b) |
| 介入と記録 | [7.5　学習例の配分と補正方向](./07_research_plan.md#sec-7-5) | [付録C　誤差の上限と実験記録](./appendix.md#appendix-c) |
| 統計解析 | [7.6　仮説の判定](./07_research_plan.md#sec-7-6)，[7.7　集計と区間推定](./07_research_plan.md#sec-7-7) | [付録D　対象状態とシードに関する感度分析](./appendix.md#appendix-d) |

[リポジトリのREADMEに戻る](../../README.md)
