# T19 长读长数据：真实 ONT 读段的组装与注释 验收标准（本任务专用）

> 主智能体提示词只给指引；真正判定本任务是否完成，用本文件与同目录 `route.json`。路由是**固定**的：reader、算子、参数、输入文件、断言都不得替换、删减或换数据；任一步做不到就记 blocked 并贴原始错误，不许换数据集或算子绕过去。

## 0. 数据门槛
- 输入必须来自 `datasets.json` 列出的真实数据源，由 `python fetch_data.py` 下载到 `input/`；禁止合成、随机或占位数据。
- 本任务路由只读下列文件，文件名必须逐字一致：

| 文件 | reader |
| --- | --- |
| `DRR1104068_1.fastq.gz` | `FastqReader` |
| `chr21.fna.gz` | `FastaReader` |
| `fungi.paf` | `PafReader` |

- `input/` 里每个被路由引用的文件都要能被对应 reader 打开；打开失败贴原文错误。
- 记录下载后文件大小；与 `datasets.json` 声明的量级不符时在报告里写明原因。

## 1. 固定线路（不得改动）

1. 读入 `DRR1104068_1.fastq.gz` → `FastqReader` → 变量 `fastq`（文件必须来自 `input/`，不得替换）
2. 读入 `chr21.fna.gz` → `FastaReader` → 变量 `ref`（文件必须来自 `input/`，不得替换）
3. 读入 `fungi.paf` → `PafReader` → 变量 `paf`（文件必须来自 `input/`，不得替换）
4. `fastq_stats` 输入 `fastq`，参数 `{}`，输出 `stats`；断言：读段数 == 4000，N50 与中位长度 > 5 kb
5. `fastq_quality_profile` 输入 `fastq`，参数 `{}`，输出 `quality`；断言：给出逐位质量分布，Q 中位数 > 8
6. `fastq_adapter_scan` 输入 `fastq`，参数 `{"adapters": ["ONT"]}`，输出 `adapters`；断言：给出 adapter 命中率
7. `fastq_quality_trim` 输入 `fastq`，参数 `{"min_len": 1000, "min_q": 8}`，输出 `trimmed`；断言：修剪后保留读段比例 50%–100%
8. `fastq_gc_distribution` 输入 `trimmed`，参数 `{}`，输出 `gc`；断言：GC 分布峰值 30%–70%
9. `flye_assemble` 输入 `trimmed`，参数 `{"genome_size": "200m", "min_overlap": 1000, "mode": "nano-raw", "threads": 16, "timeout_seconds": 14400}`，输出 `asm`；断言：组装 contig 数 > 0；若 4 小时内未完成记为 blocked，不得换数据
10. `assembly_ngx_metrics` 输入 `asm`，参数 `{}`，输出 `ngx`；断言：给出 N50/NG50/NG90
11. `reverse_complement` 输入 `ref`，参数 `{}`，输出 `ref_rc`；断言：长度与原序列一致

允许的偏差只有两种：①同一算子的可选参数按 `route.json` 给出值使用；②某步在远端环境缺少依赖时，记为 `blocked` 并贴原始错误，等主控修复后重跑同一线路。**不得**换算子、换文件、换阈值、跳过步骤。

判定指标（必须逐条给出数值与来源 job id）：

- `read_n50`：`read_n50 >= 5000`
- `read_count`：`n_reads == 4000`
- `kept_reads`：`0.5 <= kept_fraction <= 1.0`

## 2. 交付门槛
图（3 张，缺一不可）：
- 读段长度/质量分布
- 组装 N50 与累计长度
- 注释基因密度

表（2 张）：
- 读段 QC 表
- 组装/注释统计

报告与论文：
- `evidence/report.md`：数据来源、方法、结果、限制，每个数字可追溯到 job id。
- Methods（读段/组装/注释）· Results（连续性/注释）· Discussion（长读长误差）

## 3. 覆盖门槛
- 主链算子 8 个必须全部真实调用（见上表）；本任务共分配 29 个算子，其余算子可在覆盖时登记，但**不得替换主链算子**。
- 在 `coverage.json` 的 `executed` 段登记每个实际调用（算子/reader、job id、用途、成功或失败）。

## 4. 任务特异门槛
- 真实 ONT 读段（`DRR1104068_1.fastq.gz`，PromethION）必须解压可读，报 reads 数与 N50（期望读长中位数 > 5 kb）。
- 组装：用 flye 或等价算子得到 contig，报总长、N50、contig 数。
- 与参考或注释对照至少 1 项；报告里说明是否下采样及下采样规则。

## 5. 回报格式
1. 结论（3 句内回答科学问题）
2. 数据与方法（来源、样本量、关键参数）
3. 结果（关键数字 → 图表编号 → job id）
4. 未完成项与原因（只列真实原因）

## 6. 已知缺口（写报告时必须照抄进限制一节）
- fungi.paf 是 pafr 的真实格式样本，与 DRR1104068 无对应关系：只用于格式解析与统计，不做比对一致性断言。
- DRR1104068 是 PromethION 真实读段但无参考组装，flye 组装按 200 Mb 基因组规模配置；若 4 小时超时按 blocked 上报，不得替换数据集或偷偷降采样。
