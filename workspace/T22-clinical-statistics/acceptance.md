# T22 统计检验与回归在真实临床数据上的适用性 验收标准（本任务专用）

> 主智能体提示词只给指引；真正判定本任务是否完成，用本文件与同目录 `route.json`。路由是**固定**的：reader、算子、参数、输入文件、断言都不得替换、删减或换数据；任一步做不到就记 blocked 并贴原始错误，不许换数据集或算子绕过去。

## 0. 数据门槛
- 输入必须来自 `datasets.json` 列出的真实数据源，由 `python fetch_data.py` 下载到 `input/`；禁止合成、随机或占位数据。
- 本任务路由只读下列文件，文件名必须逐字一致：

| 文件 | reader |
| --- | --- |
| `DEMO_J.csv` | `CsvReader` |
| `BMX_J.csv` | `CsvReader` |
| `PAQ_J.csv` | `CsvReader` |
| `who_bmi_china.json` | `JsonTableReader` |

- `input/` 里每个被路由引用的文件都要能被对应 reader 打开；打开失败贴原文错误。
- 记录下载后文件大小；与 `datasets.json` 声明的量级不符时在报告里写明原因。

## 1. 固定线路（不得改动）

1. 读入 `DEMO_J.csv`、`BMX_J.csv`、`PAQ_J.csv` → `CsvReader` → 变量 `nhanes`（文件必须来自 `input/`，不得替换）
2. 读入 `who_bmi_china.json` → `JsonTableReader` → 变量 `who`（文件必须来自 `input/`，不得替换）
3. `shapiro_wilk` 输入 `bmi_by_group`，参数 `{}`，输出 `shapiro`；断言：每组给出 W 与 p
4. `levene` 输入 `bmi_by_group`，参数 `{"center": "median"}`，输出 `levene`；断言：给出 W 与 p，判断方差齐性
5. `mann_whitney` 输入 `bmi_by_group`，参数 `{}`，输出 `mw`；断言：给出 U 与 p
6. `brunner_munzel` 输入 `bmi_by_group`，参数 `{}`，输出 `bm`；断言：给出效应量与 p
7. `linear_regression` 输入 `bmi`、`covariates`，参数 `{"covariates": ["age", "sex", "income"]}`，输出 `ols`；断言：每个系数给出 beta/se/t/p
8. `logistic_regression` 输入 `obesity`、`covariates`，参数 `{}`，输出 `logit`；断言：给出 OR 与 95% CI
9. `compare_groups` 输入 `bmi_by_group`，参数 `{"tests": ["t", "mw", "bm"]}`，输出 `compare`；断言：三种检验 p 值并列成表
10. `correlation` 输入 `bmi`、`paq_minutes`，参数 `{}`，输出 `corr`；断言：给出 r 与 p

允许的偏差只有两种：①同一算子的可选参数按 `route.json` 给出值使用；②某步在远端环境缺少依赖时，记为 `blocked` 并贴原始错误，等主控修复后重跑同一线路。**不得**换算子、换文件、换阈值、跳过步骤。

判定指标（必须逐条给出数值与来源 job id）：

- `tests_reported`：`shapiro, levene, mann_whitney, brunner_munzel all reported`
- `pvalue_shift_table`：`table of p-values across test choices present`
- `regression_ci`：`OR with 95% CI reported`

## 2. 交付门槛
图（3 张，缺一不可）：
- 分布诊断图
- 检验 p 值矩阵对比
- 回归系数森林图

表（2 张）：
- 检验结果表
- 方法选择决策表

报告与论文：
- `evidence/report.md`：数据来源、方法、结果、限制，每个数字可追溯到 job id。
- Methods（数据/检验族）· Results（选择敏感性）· Discussion（报告规范）

## 3. 覆盖门槛
- 主链算子 8 个必须全部真实调用（见上表）；本任务共分配 52 个算子，其余算子可在覆盖时登记，但**不得替换主链算子**。
- 在 `coverage.json` 的 `executed` 段登记每个实际调用（算子/reader、job id、用途、成功或失败）。

## 4. 任务特异门槛
- 真实临床数据至少 500 行；至少 3 种统计检验并检查假设（正态性、方差齐）。
- 回归：至少 1 个多变量模型，报系数、95% CI、p 值、模型拟合指标。
- 必须指出至少 1 个不满足假设的例子及替代方法。

## 5. 回报格式
1. 结论（3 句内回答科学问题）
2. 数据与方法（来源、样本量、关键参数）
3. 结果（关键数字 → 图表编号 → job id）
4. 未完成项与原因（只列真实原因）

## 6. 已知缺口（写报告时必须照抄进限制一节）
- 无
