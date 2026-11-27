# T09 MicrobiomeHD：跨研究肠道菌群复现 验收标准（本任务专用）

> 主智能体提示词只给指引；真正判定本任务是否完成，用本文件与同目录 `route.json`。路由是**固定**的：reader、算子、参数、输入文件、断言都不得替换、删减或换数据；任一步做不到就记 blocked 并贴原始错误，不许换数据集或算子绕过去。

## 0. 数据门槛
- 输入必须来自 `datasets.json` 列出的真实数据源，由 `python fetch_data.py` 下载到 `input/`；禁止合成、随机或占位数据。
- 本任务路由只读下列文件，文件名必须逐字一致：

| 文件 | reader |
| --- | --- |
| `crc_zeller.species.csv` | `CsvReader` |
| `ibd_hut.table_s1.csv` | `CsvReader` |
| `ob_goodrich.table_s2.csv` | `CsvReader` |
| `hiv_dubourg.table_S4.txt` | `TxtReader` |
| `literature_based_meta_analysis.txt` | `TxtReader` |

- `input/` 里每个被路由引用的文件都要能被对应 reader 打开；打开失败贴原文错误。
- 记录下载后文件大小；与 `datasets.json` 声明的量级不符时在报告里写明原因。

## 1. 固定线路（不得改动）

1. 读入 `crc_zeller.species.csv`、`ibd_hut.table_s1.csv`、`ob_goodrich.table_s2.csv` → `CsvReader` → 变量 `tables`（文件必须来自 `input/`，不得替换）
2. 读入 `hiv_dubourg.table_S4.txt`、`literature_based_meta_analysis.txt` → `TxtReader` → 变量 `text_tables`（文件必须来自 `input/`，不得替换）
3. `diversity` 输入 `tables`，参数 `{"metrics": ["shannon", "simpson"]}`，输出 `alpha`；断言：每个研究给出 case/control 的 α 多样性均值
4. `betadiver` 输入 `tables`，参数 `{"method": "bray"}`，输出 `beta`；断言：样本间距离矩阵维度 = 样本数
5. `pcoa` 输入 `beta`，参数 `{"n_components": 3}`，输出 `pcoa`；断言：前两轴解释方差合计 > 30%
6. `anosim` 输入 `beta`、`groups`，参数 `{"permutations": 999}`，输出 `anosim`；断言：给出 R 与 p
7. `aldex2` 输入 `tables`，参数 `{"fdr": 0.1}`，输出 `aldex`；断言：每个研究输出差异类群表，padj 列存在
8. `leave_one_out` 输入 `aldex`，参数 `{}`，输出 `loo`；断言：留一研究后差异类群方向一致率 ≥ 0.5
9. `meta_analysis` 输入 `aldex`，参数 `{"method": "random"}`，输出 `meta`；断言：给出合并效应与 I²

允许的偏差只有两种：①同一算子的可选参数按 `route.json` 给出值使用；②某步在远端环境缺少依赖时，记为 `blocked` 并贴原始错误，等主控修复后重跑同一线路。**不得**换算子、换文件、换阈值、跳过步骤。

判定指标（必须逐条给出数值与来源 job id）：

- `studies_processed`：`count(studies) == 5`
- `alpha_direction`：`same direction of alpha diversity in >= 3 of 4 studies`
- `loo_consistency`：`loo_consistency >= 0.5`

## 2. 交付门槛
图（4 张，缺一不可）：
- α 多样性与稀释曲线
- PCoA
- 差异丰度森林图
- 跨研究一致性

表（2 张）：
- 研究汇总表
- 显著分类单元表

报告与论文：
- `evidence/report.md`：数据来源、方法、结果、限制，每个数字可追溯到 job id。
- Methods（队列/多样性/DA）· Results（多样性/群落）· Discussion（异质性）

## 3. 覆盖门槛
- 主链算子 7 个必须全部真实调用（见上表）；本任务共分配 52 个算子，其余算子可在覆盖时登记，但**不得替换主链算子**。
- 在 `coverage.json` 的 `executed` 段登记每个实际调用（算子/reader、job id、用途、成功或失败）。

## 4. 任务特异门槛
- 至少 5 个研究的真实 OTU/物种表（来自 MicrobiomeHD 论文数据），每表报样本数与类群数。
- 跨研究复现：每个研究给病例/对照的差异类群（FDR < 0.1），并做跨研究一致性统计。
- 至少 1 个机器学习分类器（如随机森林）给 AUC，且做留一研究交叉验证。

## 5. 回报格式
1. 结论（3 句内回答科学问题）
2. 数据与方法（来源、样本量、关键参数）
3. 结果（关键数字 → 图表编号 → job id）
4. 未完成项与原因（只列真实原因）

## 6. 已知缺口（写报告时必须照抄进限制一节）
- 无
