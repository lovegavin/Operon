# T06 10x PBMC 单细胞图谱：分群、标记与轨迹 验收标准（本任务专用）

> 主智能体提示词只给指引；真正判定本任务是否完成，用本文件。每一条都要有证据（文件路径、job id、数字）。

## 0. 数据门槛
- 输入必须来自 `datasets.json` 列出的真实数据源，由 `python fetch_data.py` 下载到 `input/`；禁止合成、随机或占位数据。
- `input/` 里的每个文件都要能被对应的 reader 打开；打开失败要贴原文错误。
- 记录下载后文件大小；与 `datasets.json` 声明的量级不符时在报告里写明原因。

## 1. 分析门槛
分析路线（来自本任务规格）：
- 1. H5adReader/TenxH5Reader
- 2. cell_qc_metrics/doublet_detection/filter_cells
- 3. normalize/highly_variable_genes
- 4. pca/umap_embedding
- 5. graph_clustering/leiden
- 6. marker_gene_detection/cell_type_annotation
- 7. trajectory/pseudotime

- 每一段路线都要落到真实的算子或 reader 调用上，参数写进报告；跳过某段必须写明理由。
- 所有 job 用 MCP（`operon_submit` / `operon_job`）提交，作业 id 必须写进 `evidence/report.md`。
- 失败只记录原始错误（算子名、步骤、错误文本），不要用别的数据绕过。

## 2. 交付门槛
图（4 张，缺一不可）：
- QC 小提琴与双细胞得分
- UMAP 与 marker 点图
- 细胞比例与 marker 热图
- 伪时间轨迹

表（2 张）：
- 分群统计表
- QC 汇总

报告与论文：
- `evidence/report.md`：数据来源、方法、结果、限制，每个数字可追溯到 job id。
- Methods（10x/QC/聚类）· Results（分群/marker/轨迹）· Discussion（文献对照）

## 3. 覆盖门槛
- 在 `coverage.json` 的 `executed` 段登记本任务实际调用的算子与 reader（含未成功的调用），并写一句用途。
- 本任务规格列出的算子共 26 个；至少覆盖其中 13 个，或在报告里说明为什么用不到。

## 4. 任务特异门槛
- 10x PBMC 数据必须读出真实 barcode × gene 矩阵（细胞数 ≥ 2000，基因数 ≥ 15000）。
- 质控：每细胞 UMI/基因数分布、线粒体比例；过滤后细胞数要报告。
- 分群 ≥ 6 个簇，每簇给 marker 基因（top 5）与注释；轨迹分析至少 1 条。

## 5. 回报格式
1. 结论（3 句内回答科学问题）
2. 数据与方法（来源、样本量、关键参数）
3. 结果（关键数字 → 图表编号 → job id）
4. 未完成项与原因（只列真实原因）
