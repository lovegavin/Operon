# T09 MicrobiomeHD：跨研究肠道菌群复现 验收标准（本任务专用）

> 主智能体提示词只给指引；真正判定本任务是否完成，用本文件。每一条都要有证据（文件路径、job id、数字）。

## 0. 数据门槛
- 输入必须来自 `datasets.json` 列出的真实数据源，由 `python fetch_data.py` 下载到 `input/`；禁止合成、随机或占位数据。
- `input/` 里的每个文件都要能被对应的 reader 打开；打开失败要贴原文错误。
- 记录下载后文件大小；与 `datasets.json` 声明的量级不符时在报告里写明原因。

## 1. 分析门槛
分析路线（来自本任务规格）：
- 1. BiomReader/TsvReader
- 2. alpha_diversity/rarefaction
- 3. beta_diversity/pcoa/permanova
- 4. differential_abundance/lefse/ancom
- 5. taxonomic_profiling

- 每一段路线都要落到真实的算子或 reader 调用上，参数写进报告；跳过某段必须写明理由。
- 所有 job 用 MCP（`operon_submit` / `operon_job`）提交，作业 id 必须写进 `evidence/report.md`。
- 失败只记录原始错误（算子名、步骤、错误文本），不要用别的数据绕过。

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
- 在 `coverage.json` 的 `executed` 段登记本任务实际调用的算子与 reader（含未成功的调用），并写一句用途。
- 本任务规格列出的算子共 30 个；至少覆盖其中 15 个，或在报告里说明为什么用不到。

## 4. 任务特异门槛
- 至少 5 个研究的真实 OTU/物种表（来自 MicrobiomeHD 论文数据），每表报样本数与类群数。
- 跨研究复现：每个研究给病例/对照的差异类群（FDR < 0.1），并做跨研究一致性统计。
- 至少 1 个机器学习分类器（如随机森林）给 AUC，且做留一研究交叉验证。

## 5. 回报格式
1. 结论（3 句内回答科学问题）
2. 数据与方法（来源、样本量、关键参数）
3. 结果（关键数字 → 图表编号 → job id）
4. 未完成项与原因（只列真实原因）
