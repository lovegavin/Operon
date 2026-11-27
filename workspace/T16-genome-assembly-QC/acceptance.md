# T16 基因组组装质控：真实组装体的连续性评估 验收标准（本任务专用）

> 主智能体提示词只给指引；真正判定本任务是否完成，用本文件与同目录 `route.json`。路由是**固定**的：reader、算子、参数、输入文件、断言都不得替换、删减或换数据；任一步做不到就记 blocked 并贴原始错误，不许换数据集或算子绕过去。

## 0. 数据门槛
- 输入必须来自 `datasets.json` 列出的真实数据源，由 `python fetch_data.py` 下载到 `input/`；禁止合成、随机或占位数据。
- 本任务路由只读下列文件，文件名必须逐字一致：

| 文件 | reader |
| --- | --- |
| `GCF_000005845.2_ASM584v2_genomic.fna.gz` | `FastaReader` |
| `GCF_000005845.2_ASM584v2_genomic.gff.gz` | `GffReader` |
| `chr21.fna.gz` | `FastaReader` |
| `hg38.chrom.sizes` | `TsvReader` |

- `input/` 里每个被路由引用的文件都要能被对应 reader 打开；打开失败贴原文错误。
- 记录下载后文件大小；与 `datasets.json` 声明的量级不符时在报告里写明原因。

## 1. 固定线路（不得改动）

1. 读入 `GCF_000005845.2_ASM584v2_genomic.fna.gz` → `FastaReader` → 变量 `asm`（文件必须来自 `input/`，不得替换）
2. 读入 `GCF_000005845.2_ASM584v2_genomic.gff.gz` → `GffReader` → 变量 `gff`（文件必须来自 `input/`，不得替换）
3. 读入 `chr21.fna.gz` → `FastaReader` → 变量 `chr21`（文件必须来自 `input/`，不得替换）
4. 读入 `hg38.chrom.sizes` → `TsvReader` → 变量 `chrom_sizes`（文件必须来自 `input/`，不得替换）
5. `assembly_stats` 输入 `asm`，参数 `{}`，输出 `stats`；断言：给出 contig 数、总长、N50、最大 contig
6. `assembly_ngx_curve` 输入 `asm`，参数 `{"step": 5}`，输出 `ngx`；断言：NGx 曲线单调，NG50 存在
7. `assembly_contiguity` 输入 `asm`，参数 `{}`，输出 `contiguity`；断言：给出 L50 与 contig 长度分布
8. `assembly_gap_stats` 输入 `asm`，参数 `{}`，输出 `gaps`；断言：gap 数 ≥ 0，gap 总长占比 < 5%
9. `assembly_length_bins` 输入 `asm`，参数 `{}`，输出 `bins`；断言：长度分箱覆盖 contig 长度分布
10. `gff_feature_stats` 输入 `gff`，参数 `{}`，输出 `features`；断言：按 feature 类型统计数量（gene/CDS 非零）
11. `genome_gene_density` 输入 `asm`、`gff`，参数 `{}`，输出 `density`；断言：基因密度 0.7–1.2 gene/kb
12. `interval_stats` 输入 `chrom_sizes`，参数 `{}`，输出 `chrom`；断言：报告染色体条数与长度分布，chr21 与 4.6 Mb 基因组量级差 > 10×

允许的偏差只有两种：①同一算子的可选参数按 `route.json` 给出值使用；②某步在远端环境缺少依赖时，记为 `blocked` 并贴原始错误，等主控修复后重跑同一线路。**不得**换算子、换文件、换阈值、跳过步骤。

判定指标（必须逐条给出数值与来源 job id）：

- `contig_count`：`contig_count <= 10`
- `n50`：`n50 >= 1000000`
- `gene_density`：`0.7 <= gene_density <= 1.2`

## 2. 交付门槛
图（3 张，缺一不可）：
- NGx 曲线
- contig 长度分布
- gap 密度

表（2 张）：
- 组装指标表
- 完成图 vs 草图对照

报告与论文：
- `evidence/report.md`：数据来源、方法、结果、限制，每个数字可追溯到 job id。
- Methods（组装指标定义）· Results（连续性）· Discussion（对注释影响）

## 3. 覆盖门槛
- 主链算子 8 个必须全部真实调用（见上表）；本任务共分配 32 个算子，其余算子可在覆盖时登记，但**不得替换主链算子**。
- 在 `coverage.json` 的 `executed` 段登记每个实际调用（算子/reader、job id、用途、成功或失败）。

## 4. 任务特异门槛
- 真实组装体（FASTA，≥ 1 个物种）至少 900 MB 级别的一份，报 contig 数、N50、L50、总长。
- 与参考基因组或 BUSCO 对照（至少一种），报完整度。
- 至少 1 张 NGx 曲线。

## 5. 回报格式
1. 结论（3 句内回答科学问题）
2. 数据与方法（来源、样本量、关键参数）
3. 结果（关键数字 → 图表编号 → job id）
4. 未完成项与原因（只列真实原因）

## 6. 已知缺口（写报告时必须照抄进限制一节）
- 数据集只含完成图与 GFF，没有测序读段、GFA 与 CheckM 输出，因此不做 k-mer 谱、组装图与 CheckM 断言；k-mer/CheckM 需要另取读段，本任务不伪造。
