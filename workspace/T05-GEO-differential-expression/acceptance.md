# T05 乳腺癌复发与肺腺癌的差异表达：真实 GEO 复现 验收标准（本任务专用）

> 主智能体提示词只给指引；真正判定本任务是否完成，用本文件与同目录 `route.json`。路由是**固定**的：reader、算子、参数、输入文件、断言都不得替换、删减或换数据；任一步做不到就记 blocked 并贴原始错误，不许换数据集或算子绕过去。

## 0. 数据门槛
- 输入必须来自 `datasets.json` 列出的真实数据源，由 `python fetch_data.py` 下载到 `input/`；禁止合成、随机或占位数据。
- 本任务路由只读下列文件，文件名必须逐字一致：

| 文件 | reader |
| --- | --- |
| `GSE10072_series_matrix.txt.gz` | `TxtReader` |
| `Leukemia_hgu95av2.trim.gct` | `GctReader` |
| `Leukemia.cls` | `ClsReader` |
| `h.all.v2024.1.Hs.symbols.gmt` | `GmtReader` |

- `input/` 里每个被路由引用的文件都要能被对应 reader 打开；打开失败贴原文错误。
- 记录下载后文件大小；与 `datasets.json` 声明的量级不符时在报告里写明原因。

## 1. 固定线路（不得改动）

1. 读入 `GSE10072_series_matrix.txt.gz` → `TxtReader` → 变量 `gse10072`（文件必须来自 `input/`，不得替换）
2. 读入 `Leukemia_hgu95av2.trim.gct` → `GctReader` → 变量 `golub`（文件必须来自 `input/`，不得替换）
3. 读入 `Leukemia.cls` → `ClsReader` → 变量 `labels`（文件必须来自 `input/`，不得替换）
4. 读入 `h.all.v2024.1.Hs.symbols.gmt` → `GmtReader` → 变量 `hallmark`（文件必须来自 `input/`，不得替换）
5. `log_transform` 输入 `gse10072`，参数 `{"pseudocount": 1.0}`，输出 `log_expr`；断言：表达矩阵非负且量级 ≤ 20
6. `limma_de` 输入 `log_expr`、`groups`，参数 `{"fdr": 0.05}`，输出 `de_table`；断言：输出 logFC、t、P.Value、adj.P.Val 四列，显著基因数 > 0
7. `gsea` 输入 `de_table`、`hallmark`，参数 `{"permutations": 1000}`，输出 `gsea_table`；断言：每条通路给出 ES、NES、p、padj
8. `ma_plot` 输入 `de_table`，参数 `{}`，输出 `ma_figure`；断言：生成 M–A 图文件
9. `heatmap` 输入 `top_genes`，参数 `{}`，输出 `heatmap_figure`；断言：生成 top 50 基因热图

允许的偏差只有两种：①同一算子的可选参数按 `route.json` 给出值使用；②某步在远端环境缺少依赖时，记为 `blocked` 并贴原始错误，等主控修复后重跑同一线路。**不得**换算子、换文件、换阈值、跳过步骤。

判定指标（必须逐条给出数值与来源 job id）：

- `de_significant`：`count(adj.P.Val < 0.05) >= 100`
- `direction_check`：`logFC of known marker genes has expected sign for >= 3 genes`
- `gsea_hits`：`count(padj < 0.25) >= 3`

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
- 主链算子 5 个必须全部真实调用（见上表）；本任务共分配 52 个算子，其余算子可在覆盖时登记，但**不得替换主链算子**。
- 在 `coverage.json` 的 `executed` 段登记每个实际调用（算子/reader、job id、用途、成功或失败）。

## 4. 任务特异门槛
- 两个 GEO 数据集必须真实下载并完成 QC（样本数、缺失值、批次）。
- 差异表达：报每个数据集的显著基因数（FDR < 0.05，|log2FC| > 1），并与原文报道方向对照。
- 富集分析至少 1 个通路数据库；给出 top 10 通路与校正后 p 值。

## 5. 回报格式
1. 结论（3 句内回答科学问题）
2. 数据与方法（来源、样本量、关键参数）
3. 结果（关键数字 → 图表编号 → job id）
4. 未完成项与原因（只列真实原因）

## 6. 已知缺口（写报告时必须照抄进限制一节）
- 无
