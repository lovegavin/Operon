# T25 空间转录组与多组学：真实 10x Visium 验收标准（本任务专用）

> 主智能体提示词只给指引；真正判定本任务是否完成，用本文件与同目录 `route.json`。路由是**固定**的：reader、算子、参数、输入文件、断言都不得替换、删减或换数据；任一步做不到就记 blocked 并贴原始错误，不许换数据集或算子绕过去。

## 0. 数据门槛
- 输入必须来自 `datasets.json` 列出的真实数据源，由 `python fetch_data.py` 下载到 `input/`；禁止合成、随机或占位数据。
- 本任务路由只读下列文件，文件名必须逐字一致：

| 文件 | reader |
| --- | --- |
| `visium_filtered_feature_bc_matrix.h5` | `TenxH5Reader` |
| `visium_tissue_positions_list.csv` | `CsvReader` |
| `visium_scalefactors_json.json` | `JsonTableReader` |

- `input/` 里每个被路由引用的文件都要能被对应 reader 打开；打开失败贴原文错误。
- 记录下载后文件大小；与 `datasets.json` 声明的量级不符时在报告里写明原因。

## 1. 固定线路（不得改动）

1. 读入 `visium_filtered_feature_bc_matrix.h5` → `TenxH5Reader` → 变量 `counts`（文件必须来自 `input/`，不得替换）
2. 读入 `visium_tissue_positions_list.csv` → `CsvReader` → 变量 `positions`（文件必须来自 `input/`，不得替换）
3. 读入 `visium_scalefactors_json.json` → `JsonTableReader` → 变量 `scalefactors`（文件必须来自 `input/`，不得替换）
4. `qc_metrics` 输入 `counts`，参数 `{"min_genes": 200}`，输出 `qc`；断言：保留 spot 数 > 1000
5. `counts_normalize` 输入 `counts`，参数 `{"target_sum": 10000}`，输出 `norm`；断言：归一化矩阵非负
6. `sc_spatial_neighbors` 输入 `positions`，参数 `{"n_neighbors": 6}`，输出 `graph`；断言：每个 spot 6 个近邻，图连通
7. `sc_spatial_domains` 输入 `norm`、`graph`，参数 `{"n_domains": 8}`，输出 `domains`；断言：得到 8 个空间域，最小域 ≥ 20 spots
8. `moran` 输入 `norm`、`graph`，参数 `{}`，输出 `moran`；断言：给出每个基因的 Moran's I 与 p，显著基因数 > 50
9. `sc_spatial_variable_genes` 输入 `norm`、`positions`，参数 `{"n_top": 200}`，输出 `svg`；断言：选出 200 个空间可变基因
10. `image_otsu_threshold` 输入 `hires_image`，参数 `{}`，输出 `tissue_mask`；断言：组织掩膜覆盖 30%–90% 图像

允许的偏差只有两种：①同一算子的可选参数按 `route.json` 给出值使用；②某步在远端环境缺少依赖时，记为 `blocked` 并贴原始错误，等主控修复后重跑同一线路。**不得**换算子、换文件、换阈值、跳过步骤。

判定指标（必须逐条给出数值与来源 job id）：

- `spot_count`：`n_spots > 1000`
- `domain_count`：`n_domains == 8`
- `moran_significant`：`n_sig_moran > 50`

## 2. 交付门槛
图（3 张，缺一不可）：
- 空间聚类图
- 区域 marker 热图
- 共定位网络

表（2 张）：
- 区域统计表
- marker 表

报告与论文：
- `evidence/report.md`：数据来源、方法、结果、限制，每个数字可追溯到 job id。
- Methods（Visium/聚类）· Results（区域/互作）· Discussion（分辨率）

## 3. 覆盖门槛
- 主链算子 7 个必须全部真实调用（见上表）；本任务共分配 52 个算子，其余算子可在覆盖时登记，但**不得替换主链算子**。
- 在 `coverage.json` 的 `executed` 段登记每个实际调用（算子/reader、job id、用途、成功或失败）。

## 4. 任务特异门槛
- 真实 10x Visium 数据（h5 + 图像）至少 1 个切片，报 spot 数与基因数。
- 空间分析：空间可变基因（≥ 50 个）、空间域（≥ 2 个），以及至少 1 个邻域富集结果。
- 至少 2 张空间图（基因表达叠加、域分割）。

## 5. 回报格式
1. 结论（3 句内回答科学问题）
2. 数据与方法（来源、样本量、关键参数）
3. 结果（关键数字 → 图表编号 → job id）
4. 未完成项与原因（只列真实原因）

## 6. 已知缺口（写报告时必须照抄进限制一节）
- catalog 中没有 Visium 专用 reader/算子：用 TenxH5Reader + CsvReader + 通用空间算子（sc_spatial_*、moran）实现，不声称复现 SpaceRanger 的完整流程。
