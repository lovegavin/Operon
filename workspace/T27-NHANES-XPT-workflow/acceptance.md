# T27 NHANES 调查数据的完整统计工作流：从原始 XPT 到可发表表格 验收标准（本任务专用）

> 主智能体提示词只给指引；真正判定本任务是否完成，用本文件。每一条都要有证据（文件路径、job id、数字）。

## 0. 数据门槛
- 输入必须来自 `datasets.json` 列出的真实数据源，由 `python fetch_data.py` 下载到 `input/`；禁止合成、随机或占位数据。
- `input/` 里的每个文件都要能被对应的 reader 打开；打开失败要贴原文错误。
- 记录下载后文件大小；与 `datasets.json` 声明的量级不符时在报告里写明原因。

## 1. 分析门槛
分析路线（来自本任务规格）：
- 1. XptReader 读三个文件
- 2. join/merge/select/derive
- 3. 缺失编码与清洗
- 4. descriptive_stats/groupby/pivot
- 5. normality/variance/两组与多组检验
- 6. weighted regression
- 7. Table 1

- 每一段路线都要落到真实的算子或 reader 调用上，参数写进报告；跳过某段必须写明理由。
- 所有 job 用 MCP（`operon_submit` / `operon_job`）提交，作业 id 必须写进 `evidence/report.md`。
- 失败只记录原始错误（算子名、步骤、错误文本），不要用别的数据绕过。

## 2. 交付门槛
图（3 张，缺一不可）：
- 样本流程图
- 关键变量分布
- Table 1

表（2 张）：
- Table 1
- 关联检验表

报告与论文：
- `evidence/report.md`：数据来源、方法、结果、限制，每个数字可追溯到 job id。
- Methods（权重/合并）· Results（基线/关联）· Discussion（调查数据特殊性）

## 3. 覆盖门槛
- 在 `coverage.json` 的 `executed` 段登记本任务实际调用的算子与 reader（含未成功的调用），并写一句用途。
- 本任务规格列出的算子共 29 个；至少覆盖其中 14 个，或在报告里说明为什么用不到。

## 4. 任务特异门槛
- 真实 NHANES XPT 文件 ≥ 3 份，报样本量与变量数；完成合并与加权。
- 描述性统计 + 至少 1 个加权回归，报系数与 95% CI。
- 至少 1 张可发表表格（Table 1）与 1 张图。

## 5. 回报格式
1. 结论（3 句内回答科学问题）
2. 数据与方法（来源、样本量、关键参数）
3. 结果（关键数字 → 图表编号 → job id）
4. 未完成项与原因（只列真实原因）
