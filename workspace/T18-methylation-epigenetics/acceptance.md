# T18 表观遗传学：甲基化芯片与差异甲基化 验收标准（本任务专用）

> 主智能体提示词只给指引；真正判定本任务是否完成，用本文件与同目录 `route.json`。路由是**固定**的：reader、算子、参数、输入文件、断言都不得替换、删减或换数据；任一步做不到就记 blocked 并贴原始错误，不许换数据集或算子绕过去。

## 0. 数据门槛
- 输入必须来自 `datasets.json` 列出的真实数据源，由 `python fetch_data.py` 下载到 `input/`；禁止合成、随机或占位数据。
- 本任务路由只读下列文件，文件名必须逐字一致：

| 文件 | reader |
| --- | --- |
| `GSE32148_matrix_processed_peripheralBlood.txt.gz` | `TxtReader` |
| `cpgIslandExt.txt.gz` | `TxtReader` |
| `hg19.ncbiRefSeq.gtf.gz` | `GtfReader` |
| `humanmethylation450_15017482_v1-2.csv` | `CsvReader` |

- `input/` 里每个被路由引用的文件都要能被对应 reader 打开；打开失败贴原文错误。
- 记录下载后文件大小；与 `datasets.json` 声明的量级不符时在报告里写明原因。

## 1. 固定线路（不得改动）

1. 读入 `GSE32148_matrix_processed_peripheralBlood.txt.gz` → `TxtReader` → 变量 `beta_raw`（文件必须来自 `input/`，不得替换）
2. 读入 `cpgIslandExt.txt.gz` → `TxtReader` → 变量 `cpg`（文件必须来自 `input/`，不得替换）
3. 读入 `hg19.ncbiRefSeq.gtf.gz` → `GtfReader` → 变量 `gtf`（文件必须来自 `input/`，不得替换）
4. 读入 `humanmethylation450_15017482_v1-2.csv` → `CsvReader` → 变量 `manifest`（文件必须来自 `input/`，不得替换）
5. `methylation_beta_value` 输入 `beta_raw`，参数 `{"na_threshold": 0.2}`，输出 `beta`；断言：β ∈ [0,1]，缺失探针比例 < 20%
6. `methylation_m_value` 输入 `beta`，参数 `{"offset": 0.001}`，输出 `m`；断言：M 值有限且与 β 单调
7. `dmr_window_scan` 输入 `m`、`groups`，参数 `{"fdr": 0.05, "window": 1000}`，输出 `dmr`；断言：DMR 数 > 0，给出方向（hyper/hypo）
8. `sequence_cpg_island` 输入 `cpg`，参数 `{}`，输出 `island_annotation`；断言：每条 DMR 关联到至少一个 CpG 岛或 shore
9. `bisulfite_conversion_rate` 输入 `beta`，参数 `{"lambda_genome": 0.8}`，输出 `conversion`；断言：转换率 ≥ 0.95
10. `storey_qvalue` 输入 `dmr_pvalues`，参数 `{}`，输出 `qvalues`；断言：q 值单调，最小 q < 0.05

允许的偏差只有两种：①同一算子的可选参数按 `route.json` 给出值使用；②某步在远端环境缺少依赖时，记为 `blocked` 并贴原始错误，等主控修复后重跑同一线路。**不得**换算子、换文件、换阈值、跳过步骤。

判定指标（必须逐条给出数值与来源 job id）：

- `beta_range`：`all(0 <= beta <= 1)`
- `dmr_count`：`n_dmr > 0`
- `conversion_rate`：`conversion_rate >= 0.95`

## 2. 交付门槛
图（3 张，缺一不可）：
- β 分布
- 差异甲基化火山图
- CpG 岛注释

表（2 张）：
- 差异甲基化表
- 注释汇总

报告与论文：
- `evidence/report.md`：数据来源、方法、结果、限制，每个数字可追溯到 job id。
- Methods（芯片/归一化）· Results（DMP/DMR）· Discussion（细胞组成）

## 3. 覆盖门槛
- 主链算子 6 个必须全部真实调用（见上表）；本任务共分配 52 个算子，其余算子可在覆盖时登记，但**不得替换主链算子**。
- 在 `coverage.json` 的 `executed` 段登记每个实际调用（算子/reader、job id、用途、成功或失败）。

## 4. 任务特异门槛
- 真实甲基化数据（450K/EPIC 或 WGBS）至少 1 个数据集，报探针/位点数。
- 质量控制：检出率、β 值分布；差异甲基化位点（FDR < 0.05）数量与 Δβ 分布。
- 至少 1 张甲基化热图或火山图。

## 5. 回报格式
1. 结论（3 句内回答科学问题）
2. 数据与方法（来源、样本量、关键参数）
3. 结果（关键数字 → 图表编号 → job id）
4. 未完成项与原因（只列真实原因）

## 6. 已知缺口（写报告时必须照抄进限制一节）
- 无
