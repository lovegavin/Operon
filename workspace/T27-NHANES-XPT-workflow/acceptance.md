# T27 NHANES 调查数据的完整统计工作流：从原始 XPT 到可发表表格 验收标准（本任务专用）

> 主智能体提示词只给指引；真正判定本任务是否完成，用本文件与同目录 `route.json`。路由是**固定**的：reader、算子、参数、输入文件、断言都不得替换、删减或换数据；任一步做不到就记 blocked 并贴原始错误，不许换数据集或算子绕过去。

## 0. 数据门槛
- 输入必须来自 `datasets.json` 列出的真实数据源，由 `python fetch_data.py` 下载到 `input/`；禁止合成、随机或占位数据。
- 本任务路由只读下列文件，文件名必须逐字一致：

| 文件 | reader |
| --- | --- |
| `DEMO_J.csv` | `CsvReader` |
| `BMX_J.csv` | `CsvReader` |
| `PAQ_J.csv` | `CsvReader` |

- `input/` 里每个被路由引用的文件都要能被对应 reader 打开；打开失败贴原文错误。
- 记录下载后文件大小；与 `datasets.json` 声明的量级不符时在报告里写明原因。

## 1. 固定线路（不得改动）

1. 读入 `DEMO_J.csv`、`BMX_J.csv`、`PAQ_J.csv` → `CsvReader` → 变量 `csv_tables`（文件必须来自 `input/`，不得替换）
2. `join` 输入 `csv_tables`，参数 `{"how": "inner", "on": "SEQN"}`，输出 `merged`；断言：合并后行数 = 三表 SEQN 交集，且 > 1000
3. `select` 输入 `merged`，参数 `{"columns": ["SEQN", "RIAGENDR", "RIDAGEYR", "BMXBMI", "PAQ605"]}`，输出 `selected`；断言：选定列全部存在且无全空列
4. `describe` 输入 `selected`，参数 `{"group_by": "RIAGENDR"}`，输出 `desc`；断言：给出 n、均值、SD、中位数、缺失数
5. `missing` 输入 `merged`，参数 `{}`，输出 `missing`；断言：给出每列缺失比例，BMI 缺失 < 20%
6. `normaltest` 输入 `bmi`，参数 `{}`，输出 `normality`；断言：给出统计量与 p，并据此选择检验
7. `weighted_kappa` 输入 `paq_categories`、`activity_categories`，参数 `{}`，输出 `kappa`；断言：kappa ∈ [0,1]
8. `linear_regression` 输入 `bmi`、`age`、`sex`，参数 `{}`，输出 `ols`；断言：给出系数、SE、p、R²
9. `logistic_regression` 输入 `obesity`、`age`、`sex`，参数 `{}`，输出 `logit`；断言：给出 OR 与 95% CI
10. `export_results` 输入 `desc`、`ols`、`logit`，参数 `{}`，输出 `tables`；断言：导出描述表与回归表 CSV

允许的偏差只有两种：①同一算子的可选参数按 `route.json` 给出值使用；②某步在远端环境缺少依赖时，记为 `blocked` 并贴原始错误，等主控修复后重跑同一线路。**不得**换算子、换文件、换阈值、跳过步骤。

判定指标（必须逐条给出数值与来源 job id）：

- `merged_rows`：`n_rows >= 1000`
- `bmi_missing`：`bmi_missing_fraction < 0.2`
- `regression_r2`：`r2 >= 0.0`

## 2. 交付门槛
图（3 张，缺一不可）：
- 样本流程图
- 关键变量分布
- Table 1

表（2 张）：
- Table 1
- 关联检验表

报告与论文：
- `evidence/report.md`：数据来源、方法、结果、限制，每个数字可追溯到 job id。
- Methods（权重/合并）· Results（基线/关联）· Discussion（调查数据特殊性）

## 3. 覆盖门槛
- 主链算子 9 个必须全部真实调用（见上表）；本任务共分配 52 个算子，其余算子可在覆盖时登记，但**不得替换主链算子**。
- 在 `coverage.json` 的 `executed` 段登记每个实际调用（算子/reader、job id、用途、成功或失败）。

## 4. 任务特异门槛
- 真实 NHANES XPT 文件 ≥ 3 份，报样本量与变量数；完成合并与加权。
- 描述性统计 + 至少 1 个加权回归，报系数与 95% CI。
- 至少 1 张可发表表格（Table 1）与 1 张图。

## 5. 回报格式
1. 结论（3 句内回答科学问题）
2. 数据与方法（来源、样本量、关键参数）
3. 结果（关键数字 → 图表编号 → job id）
4. 未完成项与原因（只列真实原因）

## 6. 已知缺口（写报告时必须照抄进限制一节）
- 无
