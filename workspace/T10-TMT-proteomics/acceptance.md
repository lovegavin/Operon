# T10 真实 TMT 蛋白质组：谱图质控与鉴定率 验收标准（本任务专用）

> 主智能体提示词只给指引；真正判定本任务是否完成，用本文件与同目录 `route.json`。路由是**固定**的：reader、算子、参数、输入文件、断言都不得替换、删减或换数据；任一步做不到就记 blocked 并贴原始错误，不许换数据集或算子绕过去。

## 0. 数据门槛
- 输入必须来自 `datasets.json` 列出的真实数据源，由 `python fetch_data.py` 下载到 `input/`；禁止合成、随机或占位数据。
- 本任务路由只读下列文件，文件名必须逐字一致：

| 文件 | reader |
| --- | --- |
| `PRIDE_Exp_Complete_Ac_22134.pride.mgf.gz` | `MgfReader` |
| `F063721.dat-mztab.txt` | `TxtReader` |
| `erwinia_carotovora.fasta` | `FastaReader` |

- `input/` 里每个被路由引用的文件都要能被对应 reader 打开；打开失败贴原文错误。
- 记录下载后文件大小；与 `datasets.json` 声明的量级不符时在报告里写明原因。

## 1. 固定线路（不得改动）

1. 读入 `PRIDE_Exp_Complete_Ac_22134.pride.mgf.gz` → `MgfReader` → 变量 `mgf`（文件必须来自 `input/`，不得替换）
2. 读入 `F063721.dat-mztab.txt` → `TxtReader` → 变量 `mztab`（文件必须来自 `input/`，不得替换）
3. 读入 `erwinia_carotovora.fasta` → `FastaReader` → 变量 `db`（文件必须来自 `input/`，不得替换）
4. `peptide_mass` 输入 `mgf`，参数 `{"tolerance_ppm": 10}`，输出 `masses`；断言：每条谱一个理论质量
5. `psm_match` 输入 `mgf`、`db`，参数 `{"fdr": 0.01}`，输出 `psms`；断言：1% FDR 下 PSM 数 > 100
6. `peptide_qvalue` 输入 `psms`，参数 `{"method": "percolator-like"}`，输出 `qvalues`；断言：q 值单调，最小 q ≤ 0.01
7. `protein_inference` 输入 `psms`、`db`，参数 `{}`，输出 `proteins`；断言：推断蛋白数 > 50，且每个蛋白至少 2 条 unique 肽
8. `protein_rollup` 输入 `proteins`，参数 `{"method": "sum"}`，输出 `protein_table`；断言：蛋白 × 样本定量表，无全零行
9. `ptm_occupancy` 输入 `psms`，参数 `{"site": "S/T/Y"}`，输出 `occupancy`；断言：每个磷酸化位点给出占用率 ∈ [0,1]
10. `proteomics_ibaq` 输入 `protein_table`，参数 `{}`，输出 `ibaq`；断言：每个蛋白 iBAQ 值 > 0

允许的偏差只有两种：①同一算子的可选参数按 `route.json` 给出值使用；②某步在远端环境缺少依赖时，记为 `blocked` 并贴原始错误，等主控修复后重跑同一线路。**不得**换算子、换文件、换阈值、跳过步骤。

判定指标（必须逐条给出数值与来源 job id）：

- `psm_fdr`：`n_psm_at_1pct >= 100`
- `protein_count`：`n_proteins >= 50`
- `mztab_agreement`：`|n_proteins - n_mztab_proteins| / n_mztab_proteins <= 0.5`

## 2. 交付门槛
图（3 张，缺一不可）：
- TIC/峰数/质量误差
- 鉴定率与 FDR
- TMT reporter 分布

表（2 张）：
- 谱图 QC 表
- 鉴定/定量汇总

报告与论文：
- `evidence/report.md`：数据来源、方法、结果、限制，每个数字可追溯到 job id。
- Methods（数据/预处理/FDR）· Results（QC/鉴定率）· Discussion（对照）

## 3. 覆盖门槛
- 主链算子 7 个必须全部真实调用（见上表）；本任务共分配 52 个算子，其余算子可在覆盖时登记，但**不得替换主链算子**。
- 在 `coverage.json` 的 `executed` 段登记每个实际调用（算子/reader、job id、用途、成功或失败）。

## 4. 任务特异门槛
- 真实 TMT 数据必须含谱图或 PSM 表；报总谱图数、鉴定率、FDR 控制。
- 蛋白定量：报定量蛋白数与缺失值比例，至少 1 种归一化。
- 差异蛋白：给出显著蛋白数与 fold change 分布。

## 5. 回报格式
1. 结论（3 句内回答科学问题）
2. 数据与方法（来源、样本量、关键参数）
3. 结果（关键数字 → 图表编号 → job id）
4. 未完成项与原因（只列真实原因）

## 6. 已知缺口（写报告时必须照抄进限制一节）
- 无
