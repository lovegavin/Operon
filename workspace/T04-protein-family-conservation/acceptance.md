# T04 球蛋白与 GPCR 家族的保守性与选择压力 验收标准（本任务专用）

> 主智能体提示词只给指引；真正判定本任务是否完成，用本文件与同目录 `route.json`。路由是**固定**的：reader、算子、参数、输入文件、断言都不得替换、删减或换数据；任一步做不到就记 blocked 并贴原始错误，不许换数据集或算子绕过去。

## 0. 数据门槛
- 输入必须来自 `datasets.json` 列出的真实数据源，由 `python fetch_data.py` 下载到 `input/`；禁止合成、随机或占位数据。
- 本任务路由只读下列文件，文件名必须逐字一致：

| 文件 | reader |
| --- | --- |
| `Pfam_PF00001_seed.sto` | `StockholmReader` |
| `Pfam_PF00042_seed.sto` | `StockholmReader` |
| `Pfam_PF00240_seed.sto` | `StockholmReader` |
| `1UBQ.pdb` | `PdbReader` |

- `input/` 里每个被路由引用的文件都要能被对应 reader 打开；打开失败贴原文错误。
- 记录下载后文件大小；与 `datasets.json` 声明的量级不符时在报告里写明原因。

## 1. 固定线路（不得改动）

1. 读入 `Pfam_PF00001_seed.sto`、`Pfam_PF00042_seed.sto`、`Pfam_PF00240_seed.sto` → `StockholmReader` → 变量 `msas`（文件必须来自 `input/`，不得替换）
2. 读入 `1UBQ.pdb` → `PdbReader` → 变量 `ubq`（文件必须来自 `input/`，不得替换）
3. `msa_trim` 输入 `msas`，参数 `{"gap_threshold": 0.5}`，输出 `trimmed`；断言：三个 MSA 修剪后仍 ≥ 20 列
4. `msa_column_stats` 输入 `trimmed`，参数 `{}`，输出 `column_stats`；断言：每列给出守恒度、gap 比例、信息量
5. `msa_consensus` 输入 `trimmed`，参数 `{}`，输出 `consensus`；断言：每个家族一条 consensus 序列
6. `hmmer_domains` 输入 `consensus`，参数 `{}`，输出 `domains`；断言：每个 consensus 至少 1 个 domain hit
7. `structure_ca_distance_matrix` 输入 `ubq`，参数 `{}`，输出 `ca_matrix`；断言：76×76 距离矩阵，对角为 0
8. `correlation` 输入 `conservation_score`、`burial_score`，参数 `{}`，输出 `corr`；断言：给出保守性–埋藏度相关 r 与 p

允许的偏差只有两种：①同一算子的可选参数按 `route.json` 给出值使用；②某步在远端环境缺少依赖时，记为 `blocked` 并贴原始错误，等主控修复后重跑同一线路。**不得**换算子、换文件、换阈值、跳过步骤。

判定指标（必须逐条给出数值与来源 job id）：

- `msa_depth`：`min(n_seqs) >= 20`
- `conservation_burial_r`：`r_conservation_burial >= 0.2`
- `domains_found`：`count(domains) >= 3`

## 2. 交付门槛
图（3 张，缺一不可）：
- 比对覆盖度与保守性曲线
- 系统发育树与支持度
- 正选择/保守位点结构映射

表（2 张）：
- 家族统计表
- dN/dS 位点表

报告与论文：
- `evidence/report.md`：数据来源、方法、结果、限制，每个数字可追溯到 job id。
- Methods（Pfam、建树、dN/dS）· Results（保守性/树/位点）· Discussion（注释可复现性）

## 3. 覆盖门槛
- 主链算子 6 个必须全部真实调用（见上表）；本任务共分配 52 个算子，其余算子可在覆盖时登记，但**不得替换主链算子**。
- 在 `coverage.json` 的 `executed` 段登记每个实际调用（算子/reader、job id、用途、成功或失败）。

## 4. 任务特异门槛
- 至少 2 个蛋白家族、总计 ≥ 20 条序列的真实比对（MSA），报每个家族的保守位点数。
- 选择压力：每个家族至少 1 组 dN/dS 或 codon 统计，给出估计值与所用方法。
- 系统发育：为每个家族出树，报 bootstrap 支持率分布。

## 5. 回报格式
1. 结论（3 句内回答科学问题）
2. 数据与方法（来源、样本量、关键参数）
3. 结果（关键数字 → 图表编号 → job id）
4. 未完成项与原因（只列真实原因）

## 6. 已知缺口（写报告时必须照抄进限制一节）
- 无
