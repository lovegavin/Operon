# T05 乳腺癌复发与肺腺癌的差异表达：真实 GEO 复现 验收标准（本任务专用）

> 主智能体提示词只给指引；真正判定本任务是否完成，用本文件。每一条都要有证据（文件路径、job id、数字）。

## 0. 数据门槛
- 输入必须来自 `datasets.json` 列出的真实数据源，由 `python fetch_data.py` 下载到 `input/`；禁止合成、随机或占位数据。
- `input/` 里的每个文件都要能被对应的 reader 打开；打开失败要贴原文错误。
- 记录下载后文件大小；与 `datasets.json` 声明的量级不符时在报告里写明原因。

## 1. 分析门槛
分析路线（来自本任务规格）：
- 1. TsvReader 读矩阵/GMT
- 2. log_transform/quantile_normalize/filter
- 3. pca_transform/sample_clustering/heatmap
- 4. differential_expression/multiple_testing_correction
- 5. gsea_enrichment/over_representation
- 6. kaplan_meier_plot/cox_regression
- 7. descriptive_stats/normality/effect_size

- 每一段路线都要落到真实的算子或 reader 调用上，参数写进报告；跳过某段必须写明理由。
- 所有 job 用 MCP（`operon_submit` / `operon_job`）提交，作业 id 必须写进 `evidence/report.md`。
- 失败只记录原始错误（算子名、步骤、错误文本），不要用别的数据绕过。

## 2. 交付门槛
图（4 张，缺一不可）：
- PCA 与聚类
- 火山图与 top50 热图
- GSEA 富集
- KM 与 Cox 森林图

表（3 张）：
- DE top 表
- 富集通路表
- Cox 系数表

报告与论文：
- `evidence/report.md`：数据来源、方法、结果、限制，每个数字可追溯到 job id。
- Methods（队列/预处理/统计）· Results（DE/富集/生存）· Discussion（复现性与批次效应）

## 3. 覆盖门槛
- 在 `coverage.json` 的 `executed` 段登记本任务实际调用的算子与 reader（含未成功的调用），并写一句用途。
- 本任务规格列出的算子共 50 个；至少覆盖其中 25 个，或在报告里说明为什么用不到。

## 4. 任务特异门槛
- 两个 GEO 数据集必须真实下载并完成 QC（样本数、缺失值、批次）。
- 差异表达：报每个数据集的显著基因数（FDR < 0.05，|log2FC| > 1），并与原文报道方向对照。
- 富集分析至少 1 个通路数据库；给出 top 10 通路与校正后 p 值。

## 5. 回报格式
1. 结论（3 句内回答科学问题）
2. 数据与方法（来源、样本量、关键参数）
3. 结果（关键数字 → 图表编号 → job id）
4. 未完成项与原因（只列真实原因）
