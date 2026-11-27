# T21 真实表格数据上的机器学习基准 验收标准（本任务专用）

> 主智能体提示词只给指引；真正判定本任务是否完成，用本文件与同目录 `route.json`。路由是**固定**的：reader、算子、参数、输入文件、断言都不得替换、删减或换数据；任一步做不到就记 blocked 并贴原始错误，不许换数据集或算子绕过去。

## 0. 数据门槛
- 输入必须来自 `datasets.json` 列出的真实数据源，由 `python fetch_data.py` 下载到 `input/`；禁止合成、随机或占位数据。
- 本任务路由只读下列文件，文件名必须逐字一致：

| 文件 | reader |
| --- | --- |
| `adult.data` | `CsvReader` |
| `wine.data` | `CsvReader` |
| `iris.data` | `CsvReader` |
| `SMSSpamCollection` | `TsvReader` |

- `input/` 里每个被路由引用的文件都要能被对应 reader 打开；打开失败贴原文错误。
- 记录下载后文件大小；与 `datasets.json` 声明的量级不符时在报告里写明原因。

## 1. 固定线路（不得改动）

1. 读入 `adult.data`、`wine.data`、`iris.data` → `CsvReader` → 变量 `csv`（文件必须来自 `input/`，不得替换）
2. 读入 `SMSSpamCollection` → `TsvReader` → 变量 `sms`（文件必须来自 `input/`，不得替换）
3. `ml_train_test_split` 输入 `csv`，参数 `{"stratify": true, "test_size": 0.2}`，输出 `split`；断言：训练/测试不重叠，标签比例近似
4. `decision_tree_classifier` 输入 `split`，参数 `{"max_depth": 5}`，输出 `dt`；断言：测试集准确率 ≥ 0.6
5. `random_forest_classifier` 输入 `split`，参数 `{"n_estimators": 200}`，输出 `rf`；断言：测试集准确率 ≥ 0.6
6. `ada_boost_classifier` 输入 `split`，参数 `{"n_estimators": 100}`，输出 `ada`；断言：测试集准确率 ≥ 0.6
7. `knn` 输入 `split`，参数 `{"k": 5}`，输出 `knn`；断言：测试集准确率 ≥ 0.5
8. `classification_metrics` 输入 `predictions`、`labels`，参数 `{}`，输出 `metrics`；断言：给出 accuracy/precision/recall/F1/AUC
9. `ml_learning_curve` 输入 `split`，参数 `{"steps": 5}`，输出 `curve`；断言：给出训练/验证分数随样本数变化
10. `pca` 输入 `features`，参数 `{"n_components": 2}`，输出 `pcs`；断言：两个主成分解释方差合计 > 40%
11. `dbscan` 输入 `features`，参数 `{"eps": 0.5, "min_samples": 5}`，输出 `clusters`；断言：给出簇数与噪声比例
12. `silhouette` 输入 `features`、`clusters`，参数 `{}`，输出 `silhouette`；断言：轮廓系数 ∈ [-1,1]

允许的偏差只有两种：①同一算子的可选参数按 `route.json` 给出值使用；②某步在远端环境缺少依赖时，记为 `blocked` 并贴原始错误，等主控修复后重跑同一线路。**不得**换算子、换文件、换阈值、跳过步骤。

判定指标（必须逐条给出数值与来源 job id）：

- `best_accuracy`：`max(accuracy) >= 0.6`
- `metrics_present`：`all of accuracy/precision/recall/F1/AUC computed`
- `learning_curve_points`：`n_points >= 5`

## 2. 交付门槛
图（4 张，缺一不可）：
- 模型准确率/耗时对比
- ROC/PR 曲线
- 聚类轮廓与 ARI
- 降维可视化

表（2 张）：
- 基准结果表
- 超参数与复现命令

报告与论文：
- `evidence/report.md`：数据来源、方法、结果、限制，每个数字可追溯到 job id。
- Methods（数据/模型/交叉验证）· Results（排序）· Discussion（偏差与稳健性）

## 3. 覆盖门槛
- 主链算子 10 个必须全部真实调用（见上表）；本任务共分配 52 个算子，其余算子可在覆盖时登记，但**不得替换主链算子**。
- 在 `coverage.json` 的 `executed` 段登记每个实际调用（算子/reader、job id、用途、成功或失败）。

## 4. 任务特异门槛
- 真实表格数据至少 1000 行、10 列；完成 3 种模型（线性、树模型、提升）对比。
- 交叉验证：至少 5 折，报 mean±sd 的 AUC/准确率。
- 特征重要性或部分依赖至少 1 张图；训练/测试切分必须固定随机种子。

## 5. 回报格式
1. 结论（3 句内回答科学问题）
2. 数据与方法（来源、样本量、关键参数）
3. 结果（关键数字 → 图表编号 → job id）
4. 未完成项与原因（只列真实原因）

## 6. 已知缺口（写报告时必须照抄进限制一节）
- 无
