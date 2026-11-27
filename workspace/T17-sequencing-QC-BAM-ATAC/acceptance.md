# T17 测序数据 QC：真实 BAM 与 ATAC/ChIP 峰 验收标准（本任务专用）

> 主智能体提示词只给指引；真正判定本任务是否完成，用本文件与同目录 `route.json`。路由是**固定**的：reader、算子、参数、输入文件、断言都不得替换、删减或换数据；任一步做不到就记 blocked 并贴原始错误，不许换数据集或算子绕过去。

## 0. 数据门槛
- 输入必须来自 `datasets.json` 列出的真实数据源，由 `python fetch_data.py` 下载到 `input/`；禁止合成、随机或占位数据。
- 本任务路由只读下列文件，文件名必须逐字一致：

| 文件 | reader |
| --- | --- |
| `ENCFF198ETH.bam` | `BamReader` |
| `hg38-blacklist.v2.bed.gz` | `BedReader` |
| `chr22.fna.gz` | `FastaReader` |

- `input/` 里每个被路由引用的文件都要能被对应 reader 打开；打开失败贴原文错误。
- 记录下载后文件大小；与 `datasets.json` 声明的量级不符时在报告里写明原因。

## 1. 固定线路（不得改动）

1. 读入 `ENCFF198ETH.bam` → `BamReader` → 变量 `bam`（文件必须来自 `input/`，不得替换）
2. 读入 `hg38-blacklist.v2.bed.gz` → `BedReader` → 变量 `blacklist`（文件必须来自 `input/`，不得替换）
3. 读入 `chr22.fna.gz` → `FastaReader` → 变量 `chr22`（文件必须来自 `input/`，不得替换）
4. `bam_flagstat` 输入 `bam`，参数 `{}`，输出 `flagstat`；断言：给出 total/mapped/duplicate 计数
5. `bam_mapq_distribution` 输入 `bam`，参数 `{}`，输出 `mapq`；断言：MAPQ ≥ 30 的比例 > 0.7
6. `bam_read_length_stats` 输入 `bam`，参数 `{}`，输出 `readlen`；断言：给出长度分布与中位数
7. `bam_alignment_summary` 输入 `bam`，参数 `{}`，输出 `align`；断言：比对率 > 0.9
8. `atac_fragment_size` 输入 `bam`，参数 `{}`，输出 `fragments`；断言：片段长度直方图存在核小体周期峰（~200 bp）
9. `atac_peak_call` 输入 `bam`，参数 `{"qvalue": 0.05}`，输出 `peaks`；断言：peak 数 > 10000
10. `interval_overlap` 输入 `peaks`、`blacklist`，参数 `{}`，输出 `overlap`；断言：peak 与 blacklist 重叠比例 < 10%
11. `peak_signal_stats` 输入 `peaks`，参数 `{}`，输出 `signal`；断言：输出 signalValue/pValue/qValue 的分布摘要
12. `peak_chrom_summary` 输入 `peaks`，参数 `{}`，输出 `chrom_summary`；断言：按染色体统计 peak 数与总长度

允许的偏差只有两种：①同一算子的可选参数按 `route.json` 给出值使用；②某步在远端环境缺少依赖时，记为 `blocked` 并贴原始错误，等主控修复后重跑同一线路。**不得**换算子、换文件、换阈值、跳过步骤。

判定指标（必须逐条给出数值与来源 job id）：

- `mapq_pass`：`frac_mapq30 > 0.7`
- `peak_count`：`n_peaks > 10000`
- `blacklist_overlap`：`blacklist_overlap < 0.1`

## 2. 交付门槛
图（3 张，缺一不可）：
- flagstat 汇总
- 覆盖曲线
- 峰数与 FRiP

表（2 张）：
- QC 指标表
- 峰表

报告与论文：
- `evidence/report.md`：数据来源、方法、结果、限制，每个数字可追溯到 job id。
- Methods（比对/峰识别）· Results（QC/峰）· Discussion（批次）

## 3. 覆盖门槛
- 主链算子 9 个必须全部真实调用（见上表）；本任务共分配 29 个算子，其余算子可在覆盖时登记，但**不得替换主链算子**。
- 在 `coverage.json` 的 `executed` 段登记每个实际调用（算子/reader、job id、用途、成功或失败）。

## 4. 任务特异门槛
- 真实 BAM 必须能读出（比对率、mapQ 分布、插入片段），报总 reads。
- 峰：ATAC/ChIP 至少 1 个样本的 peak calling，报 peak 数与 FRiP。
- TSS 富集或 peak 注释至少 1 项。

## 5. 回报格式
1. 结论（3 句内回答科学问题）
2. 数据与方法（来源、样本量、关键参数）
3. 结果（关键数字 → 图表编号 → job id）
4. 未完成项与原因（只列真实原因）

## 6. 已知缺口（写报告时必须照抄进限制一节）
- 数据集中没有 TSS/基因注释（只有 chr22 FASTA 与 blacklist BED），因此不做 TSS 富集断言；TSS 富集需要 hg38 注释 GTF，本任务不伪造。
