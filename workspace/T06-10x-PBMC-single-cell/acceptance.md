# T06 10x PBMC 单细胞图谱：分群、标记与轨迹 验收标准（本任务专用）

> 主智能体提示词只给指引；真正判定本任务是否完成，用本文件与同目录 `route.json`。路由是**固定**的：reader、算子、参数、输入文件、断言都不得替换、删减或换数据；任一步做不到就记 blocked 并贴原始错误，不许换数据集或算子绕过去。

## 0. 数据门槛
- 输入必须来自 `datasets.json` 列出的真实数据源，由 `python fetch_data.py` 下载到 `input/`；禁止合成、随机或占位数据。
- 本任务路由只读下列文件，文件名必须逐字一致：

| 文件 | reader |
| --- | --- |
| `pbmc_10k_v3_filtered_feature_bc_matrix.h5` | `TenxH5Reader` |
| `matrix.mtx` | `MtxReader` |
| `genes.tsv` | `MtxReader` |
| `barcodes.tsv` | `MtxReader` |
| `PanglaoDB_markers_27_Mar_2020.tsv.gz` | `TsvReader` |

- `input/` 里每个被路由引用的文件都要能被对应 reader 打开；打开失败贴原文错误。
- 记录下载后文件大小；与 `datasets.json` 声明的量级不符时在报告里写明原因。

## 1. 固定线路（不得改动）

1. 读入 `pbmc_10k_v3_filtered_feature_bc_matrix.h5` → `TenxH5Reader` → 变量 `h5`（文件必须来自 `input/`，不得替换）
2. 读入 `matrix.mtx`、`genes.tsv`、`barcodes.tsv` → `MtxReader` → 变量 `mex`（文件必须来自 `input/`，不得替换）
3. 读入 `PanglaoDB_markers_27_Mar_2020.tsv.gz` → `TsvReader` → 变量 `markers`（文件必须来自 `input/`，不得替换）
4. `qc_metrics` 输入 `h5`，参数 `{"max_mito": 0.2, "min_genes": 200}`，输出 `qc`；断言：给出每细胞基因数、UMI、线粒体比例，过滤后细胞数 4000–10000
5. `counts_normalize` 输入 `h5`，参数 `{"log1p": true, "target_sum": 10000}`，输出 `norm`；断言：归一化矩阵非负、最大值 ≤ 10
6. `hvg` 输入 `norm`，参数 `{"n_top": 2000}`，输出 `hvg`；断言：选出 2000 个高变基因
7. `pca` 输入 `hvg`，参数 `{"n_components": 30}`，输出 `pcs`；断言：30 个主成分，PC1 方差占比最大
8. `sc_knn_graph` 输入 `pcs`，参数 `{"n_neighbors": 15}`，输出 `graph`；断言：图节点数 = 细胞数
9. `sc_leiden_cluster` 输入 `graph`，参数 `{"resolution": 1.0}`，输出 `clusters`；断言：簇数 8–12，最小簇 ≥ 50 细胞
10. `marker_score` 输入 `clusters`、`markers`，参数 `{}`，输出 `marker_scores`；断言：每个簇给出前 5 个标记基因与评分
11. `graph_pseudotime` 输入 `graph`，参数 `{"root_cluster": "CD4 T"}`，输出 `pseudotime`；断言：每个细胞一个 pseudotime ∈ [0,1]

允许的偏差只有两种：①同一算子的可选参数按 `route.json` 给出值使用；②某步在远端环境缺少依赖时，记为 `blocked` 并贴原始错误，等主控修复后重跑同一线路。**不得**换算子、换文件、换阈值、跳过步骤。

判定指标（必须逐条给出数值与来源 job id）：

- `cell_count`：`4000 <= n_cells <= 10000`
- `cluster_count`：`8 <= n_clusters <= 12`
- `marker_hit`：`IL7R in top markers of a T-cell cluster`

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
- 主链算子 8 个必须全部真实调用（见上表）；本任务共分配 52 个算子，其余算子可在覆盖时登记，但**不得替换主链算子**。
- 在 `coverage.json` 的 `executed` 段登记每个实际调用（算子/reader、job id、用途、成功或失败）。

## 4. 任务特异门槛
- 10x PBMC 数据必须读出真实 barcode × gene 矩阵（细胞数 ≥ 2000，基因数 ≥ 15000）。
- 质控：每细胞 UMI/基因数分布、线粒体比例；过滤后细胞数要报告。
- 分群 ≥ 6 个簇，每簇给 marker 基因（top 5）与注释；轨迹分析至少 1 条。

## 5. 回报格式
1. 结论（3 句内回答科学问题）
2. 数据与方法（来源、样本量、关键参数）
3. 结果（关键数字 → 图表编号 → job id）
4. 未完成项与原因（只列真实原因）

## 6. 已知缺口（写报告时必须照抄进限制一节）
- 无
