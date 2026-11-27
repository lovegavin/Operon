# T13 GENCODE vs RefSeq：真实注释一致性 验收标准（本任务专用）

> 主智能体提示词只给指引；真正判定本任务是否完成，用本文件。每一条都要有证据（文件路径、job id、数字）。

## 0. 数据门槛
- 输入必须来自 `datasets.json` 列出的真实数据源，由 `python fetch_data.py` 下载到 `input/`；禁止合成、随机或占位数据。
- `input/` 里的每个文件都要能被对应的 reader 打开；打开失败要贴原文错误。
- 记录下载后文件大小；与 `datasets.json` 声明的量级不符时在报告里写明原因。

## 1. 分析门槛
分析路线（来自本任务规格）：
- 1. GtfReader/GffReader/OboReader
- 2. interval_merge/overlap
- 3. gene_structure_stats/exon_intron/utr
- 4. annotation_compare
- 5. go_enrichment

- 每一段路线都要落到真实的算子或 reader 调用上，参数写进报告；跳过某段必须写明理由。
- 所有 job 用 MCP（`operon_submit` / `operon_job`）提交，作业 id 必须写进 `evidence/report.md`。
- 失败只记录原始错误（算子名、步骤、错误文本），不要用别的数据绕过。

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
- 在 `coverage.json` 的 `executed` 段登记本任务实际调用的算子与 reader（含未成功的调用），并写一句用途。
- 本任务规格列出的算子共 29 个；至少覆盖其中 14 个，或在报告里说明为什么用不到。

## 4. 任务特异门槛
- GENCODE 与 RefSeq 注释必须真实下载，报基因/转录本/外显子数量。
- 一致性：至少 1 种比较（基因区间 Jaccard 或转录本结构一致率），并报差异来源（版本、假基因）。
- 至少 2 张图（长度分布、重叠统计）。

## 5. 回报格式
1. 结论（3 句内回答科学问题）
2. 数据与方法（来源、样本量、关键参数）
3. 结果（关键数字 → 图表编号 → job id）
4. 未完成项与原因（只列真实原因）
