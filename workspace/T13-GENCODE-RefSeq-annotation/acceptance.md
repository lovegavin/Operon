# T13 GENCODE vs RefSeq：真实注释一致性 验收标准（本任务专用）

> 主智能体提示词只给指引；真正判定本任务是否完成，用本文件与同目录 `route.json`。路由是**固定**的：reader、算子、参数、输入文件、断言都不得替换、删减或换数据；任一步做不到就记 blocked 并贴原始错误，不许换数据集或算子绕过去。

## 0. 数据门槛
- 输入必须来自 `datasets.json` 列出的真实数据源，由 `python fetch_data.py` 下载到 `input/`；禁止合成、随机或占位数据。
- 本任务路由只读下列文件，文件名必须逐字一致：

| 文件 | reader |
| --- | --- |
| `gencode.v49.basic.annotation.gtf.gz` | `GtfReader` |
| `GCF_000001405.40_GRCh38.p14_genomic.gff.gz` | `GffReader` |
| `go-basic.obo` | `OboReader` |
| `chr22.fna.gz` | `FastaReader` |

- `input/` 里每个被路由引用的文件都要能被对应 reader 打开；打开失败贴原文错误。
- 记录下载后文件大小；与 `datasets.json` 声明的量级不符时在报告里写明原因。

## 1. 固定线路（不得改动）

1. 读入 `gencode.v49.basic.annotation.gtf.gz` → `GtfReader` → 变量 `gtf`（文件必须来自 `input/`，不得替换）
2. 读入 `GCF_000001405.40_GRCh38.p14_genomic.gff.gz` → `GffReader` → 变量 `gff`（文件必须来自 `input/`，不得替换）
3. 读入 `go-basic.obo` → `OboReader` → 变量 `obo`（文件必须来自 `input/`，不得替换）
4. 读入 `chr22.fna.gz` → `FastaReader` → 变量 `chr22`（文件必须来自 `input/`，不得替换）
5. `gff_feature_stats` 输入 `gff`，参数 `{}`，输出 `feature_stats`；断言：给出 feature 类型计数（gene/mRNA/exon/CDS）
6. `gene_structure` 输入 `gtf`，参数 `{}`，输出 `structure`；断言：每个基因给出外显子数与转录本数
7. `annotation_gene_length` 输入 `gtf`，参数 `{}`，输出 `lengths`；断言：基因长度分布中位数 1–100 kb
8. `annotation_overlap_check` 输入 `gtf`，参数 `{}`，输出 `overlaps`；断言：同一链上外显子重叠比例 < 5%
9. `interval_overlap` 输入 `gencode_genes`、`refseq_genes`，参数 `{}`，输出 `shared`；断言：两注释的交集基因数 > 100
10. `annotation_completeness` 输入 `gtf`、`chr22`，参数 `{}`，输出 `completeness`；断言：给出完整率或覆盖比例 ∈ [0,1]

允许的偏差只有两种：①同一算子的可选参数按 `route.json` 给出值使用；②某步在远端环境缺少依赖时，记为 `blocked` 并贴原始错误，等主控修复后重跑同一线路。**不得**换算子、换文件、换阈值、跳过步骤。

判定指标（必须逐条给出数值与来源 job id）：

- `exon_count`：`n_exons > 100000`
- `overlap_fraction`：`exon_overlap_fraction < 0.05`
- `shared_genes`：`n_shared_genes > 100`

## 2. 交付门槛
图（3 张，缺一不可）：
- 基因/转录本/外显子数量对照
- 外显子数与 UTR 长度分布
- 重叠/独有区间

表（2 张）：
- 注释统计对照
- 重叠与 GO 富集表

报告与论文：
- `evidence/report.md`：数据来源、方法、结果、限制，每个数字可追溯到 job id。
- Methods（版本/区间算法）· Results（结构统计/一致性）· Discussion（注释选择影响）

## 3. 覆盖门槛
- 主链算子 6 个必须全部真实调用（见上表）；本任务共分配 34 个算子，其余算子可在覆盖时登记，但**不得替换主链算子**。
- 在 `coverage.json` 的 `executed` 段登记每个实际调用（算子/reader、job id、用途、成功或失败）。

## 4. 任务特异门槛
- GENCODE 与 RefSeq 注释必须真实下载，报基因/转录本/外显子数量。
- 一致性：至少 1 种比较（基因区间 Jaccard 或转录本结构一致率），并报差异来源（版本、假基因）。
- 至少 2 张图（长度分布、重叠统计）。

## 5. 回报格式
1. 结论（3 句内回答科学问题）
2. 数据与方法（来源、样本量、关键参数）
3. 结果（关键数字 → 图表编号 → job id）
4. 未完成项与原因（只列真实原因）

## 6. 已知缺口（写报告时必须照抄进限制一节）
- 无
