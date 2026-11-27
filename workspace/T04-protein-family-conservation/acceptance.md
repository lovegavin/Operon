# T04 球蛋白与 GPCR 家族的保守性与选择压力 验收标准（本任务专用）

> 主智能体提示词只给指引；真正判定本任务是否完成，用本文件。每一条都要有证据（文件路径、job id、数字）。

## 0. 数据门槛
- 输入必须来自 `datasets.json` 列出的真实数据源，由 `python fetch_data.py` 下载到 `input/`；禁止合成、随机或占位数据。
- `input/` 里的每个文件都要能被对应的 reader 打开；打开失败要贴原文错误。
- 记录下载后文件大小；与 `datasets.json` 声明的量级不符时在报告里写明原因。

## 1. 分析门槛
分析路线（来自本任务规格）：
- 1. StockholmReader 读种子比对
- 2. alignment_stats/conservation/consensus
- 3. distance_matrix + neighbor_joining_tree
- 4. tree_compare/tree_rooting
- 5. motif_discovery/selection_pressure
- 6. 保守位点映射到结构

- 每一段路线都要落到真实的算子或 reader 调用上，参数写进报告；跳过某段必须写明理由。
- 所有 job 用 MCP（`operon_submit` / `operon_job`）提交，作业 id 必须写进 `evidence/report.md`。
- 失败只记录原始错误（算子名、步骤、错误文本），不要用别的数据绕过。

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
- 在 `coverage.json` 的 `executed` 段登记本任务实际调用的算子与 reader（含未成功的调用），并写一句用途。
- 本任务规格列出的算子共 47 个；至少覆盖其中 23 个，或在报告里说明为什么用不到。

## 4. 任务特异门槛
- 至少 2 个蛋白家族、总计 ≥ 20 条序列的真实比对（MSA），报每个家族的保守位点数。
- 选择压力：每个家族至少 1 组 dN/dS 或 codon 统计，给出估计值与所用方法。
- 系统发育：为每个家族出树，报 bootstrap 支持率分布。

## 5. 回报格式
1. 结论（3 句内回答科学问题）
2. 数据与方法（来源、样本量、关键参数）
3. 结果（关键数字 → 图表编号 → job id）
4. 未完成项与原因（只列真实原因）
