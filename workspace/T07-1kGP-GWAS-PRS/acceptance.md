# T07 千人基因组 chr22 与身高 GWAS：QC、LD 与 PRS 验收标准（本任务专用）

> 主智能体提示词只给指引；真正判定本任务是否完成，用本文件与同目录 `route.json`。路由是**固定**的：reader、算子、参数、输入文件、断言都不得替换、删减或换数据；任一步做不到就记 blocked 并贴原始错误，不许换数据集或算子绕过去。

## 0. 数据门槛
- 输入必须来自 `datasets.json` 列出的真实数据源，由 `python fetch_data.py` 下载到 `input/`；禁止合成、随机或占位数据。
- 本任务路由只读下列文件，文件名必须逐字一致：

| 文件 | reader |
| --- | --- |
| `ALL.chr22.phase3_shapeit2_mvncall_integrated_v5b.20130502.genotypes.vcf.gz` | `VcfReader` |
| `GCST90245994_buildGRCh37.chr22.tsv` | `TsvReader` |
| `integrated_call_samples_v3.20250704.ALL.ped` | `PedReader` |

- `input/` 里每个被路由引用的文件都要能被对应 reader 打开；打开失败贴原文错误。
- 记录下载后文件大小；与 `datasets.json` 声明的量级不符时在报告里写明原因。

## 1. 固定线路（不得改动）

1. 读入 `ALL.chr22.phase3_shapeit2_mvncall_integrated_v5b.20130502.genotypes.vcf.gz` → `VcfReader` → 变量 `vcf`（文件必须来自 `input/`，不得替换）
2. 读入 `GCST90245994_buildGRCh37.chr22.tsv` → `TsvReader` → 变量 `sumstats`（文件必须来自 `input/`，不得替换）
3. 读入 `integrated_call_samples_v3.20250704.ALL.ped` → `PedReader` → 变量 `ped`（文件必须来自 `input/`，不得替换）
4. `genotype_call_rate_qc` 输入 `vcf`，参数 `{"min_call_rate": 0.99}`，输出 `qc`；断言：保留 SNP 数 > 10000，样本数 2504
5. `maf` 输入 `vcf`，参数 `{"min_maf": 0.01}`，输出 `maf`；断言：过滤后最小 MAF ≥ 0.01
6. `ld_prune` 输入 `vcf`，参数 `{"r2": 0.2, "window": 50}`，输出 `pruned`；断言：剪枝后 SNP 数 < 剪枝前，且 > 1000
7. `genotype_pca` 输入 `pruned`，参数 `{"n_components": 10}`，输出 `pcs`；断言：10 个 PC，PC1 方差占比 > 5%
8. `gwas_association` 输入 `vcf`、`phenotype`，参数 `{"covariates": "pcs[:5]"}`，输出 `assoc`；断言：每个 SNP 给出 beta/se/p
9. `gwas_inflation` 输入 `assoc`，参数 `{}`，输出 `lambda`；断言：lambda_GC 在 0.8–1.3 之间
10. `prs_ld_clump` 输入 `sumstats`，参数 `{"kb": 250, "r2": 0.1}`，输出 `clumped`；断言：clump 后 SNP 数 > 100
11. `prs` 输入 `clumped`、`vcf`、`ped`，参数 `{"thresholds": [1e-05, 0.001, 0.01, 1.0]}`，输出 `prs`；断言：每个阈值给出 PRS 与解释方差 R²
12. `roc_comparison` 输入 `prs`，参数 `{}`，输出 `roc`；断言：给出各阈值 AUC 与置信区间

允许的偏差只有两种：①同一算子的可选参数按 `route.json` 给出值使用；②某步在远端环境缺少依赖时，记为 `blocked` 并贴原始错误，等主控修复后重跑同一线路。**不得**换算子、换文件、换阈值、跳过步骤。

判定指标（必须逐条给出数值与来源 job id）：

- `snp_after_qc`：`n_snps_qc >= 10000`
- `lambda_gc`：`0.8 <= lambda_gc <= 1.3`
- `prs_r2`：`max(prs_r2) > 0.0`

## 2. 交付门槛
图（3 张，缺一不可）：
- MAF/缺失率与保留数
- LD 衰减
- PRS 十分位

表（2 张）：
- 质控表
- PRS 系数与 R²

报告与论文：
- `evidence/report.md`：数据来源、方法、结果、限制，每个数字可追溯到 job id。
- Methods（数据/QC/LD/PRS）· Results（保留率/LD/PRS）· Discussion（分层与样本量）

## 3. 覆盖门槛
- 主链算子 9 个必须全部真实调用（见上表）；本任务共分配 52 个算子，其余算子可在覆盖时登记，但**不得替换主链算子**。
- 在 `coverage.json` 的 `executed` 段登记每个实际调用（算子/reader、job id、用途、成功或失败）。

## 4. 任务特异门槛
- chr22 基因型与身高表型必须真实（千人基因组 + 公开身高 GWAS 汇总统计）。
- QC：样本/位点缺失率、HWE、MAF 过滤前后数量都要报。
- 关联分析给出 Manhattan/QQ 图，λ_GC 值，以及至少 1 个显著位点的效应量。

## 5. 回报格式
1. 结论（3 句内回答科学问题）
2. 数据与方法（来源、样本量、关键参数）
3. 结果（关键数字 → 图表编号 → job id）
4. 未完成项与原因（只列真实原因）

## 6. 已知缺口（写报告时必须照抄进限制一节）
- 无
