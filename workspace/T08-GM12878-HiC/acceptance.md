# T08 GM12878 Hi-C：A/B 区室与 TAD 验收标准（本任务专用）

> 主智能体提示词只给指引；真正判定本任务是否完成，用本文件与同目录 `route.json`。路由是**固定**的：reader、算子、参数、输入文件、断言都不得替换、删减或换数据；任一步做不到就记 blocked 并贴原始错误，不许换数据集或算子绕过去。

## 0. 数据门槛
- 输入必须来自 `datasets.json` 列出的真实数据源，由 `python fetch_data.py` 下载到 `input/`；禁止合成、随机或占位数据。
- 本任务路由只读下列文件，文件名必须逐字一致：

| 文件 | reader |
| --- | --- |
| `4DNFI23M4PPX.mcool` | `CoolerReader` |
| `4DNFIVK5JOFU.bed.gz` | `BedReader` |
| `hg38.chrom.sizes` | `TsvReader` |

- `input/` 里每个被路由引用的文件都要能被对应 reader 打开；打开失败贴原文错误。
- 记录下载后文件大小；与 `datasets.json` 声明的量级不符时在报告里写明原因。

## 1. 固定线路（不得改动）

1. 读入 `4DNFI23M4PPX.mcool` → `CoolerReader` → 变量 `cool`（文件必须来自 `input/`，不得替换）
2. 读入 `4DNFIVK5JOFU.bed.gz` → `BedReader` → 变量 `blacklist`（文件必须来自 `input/`，不得替换）
3. 读入 `hg38.chrom.sizes` → `TsvReader` → 变量 `chrom_sizes`（文件必须来自 `input/`，不得替换）
4. `analyze_contacts` 输入 `cool`，参数 `{"resolution": 100000}`，输出 `matrix`；断言：矩阵为对称方阵，对角线为最高计数
5. `hic_contact_matrix` 输入 `matrix`，参数 `{"normalize": "ice"}`，输出 `norm_matrix`；断言：归一化后行和近似相等
6. `hic_distance_decay` 输入 `norm_matrix`，参数 `{"max_distance": 100000000.0}`，输出 `ps`；断言：P(s) 随距离单调下降，拟合幂指数 ∈ [-1.5,-0.5]
7. `build_contacts` 输入 `matrix`、`chrom_sizes`，参数 `{"bin": 100000}`，输出 `bins`；断言：bin 数与矩阵维度一致
8. `pca` 输入 `norm_matrix`，参数 `{"n_components": 2}`，输出 `pc1`；断言：PC1 解释 > 20% 方差，符号可翻转
9. `interval_jaccard` 输入 `pc1_positive_bins`、`blacklist`，参数 `{}`，输出 `jaccard`；断言：给出 Jaccard ∈ [0,1]

允许的偏差只有两种：①同一算子的可选参数按 `route.json` 给出值使用；②某步在远端环境缺少依赖时，记为 `blocked` 并贴原始错误，等主控修复后重跑同一线路。**不得**换算子、换文件、换阈值、跳过步骤。

判定指标（必须逐条给出数值与来源 job id）：

- `matrix_symmetry`：`max|M - M.T| / max(M) < 1e-6`
- `ps_slope`：`-1.5 <= slope <= -0.5`
- `pc1_var`：`var_explained_pc1 >= 0.2`

## 2. 交付门槛
图（4 张，缺一不可）：
- 原始 vs 平衡化矩阵
- PC1 区室轨道
- TAD 与绝缘分数
- 边界-cCRE 富集

表（2 张）：
- 矩阵统计表
- TAD 汇总表

报告与论文：
- `evidence/report.md`：数据来源、方法、结果、限制，每个数字可追溯到 job id。
- Methods（数据/分辨率/算法）· Results（区室/TAD）· Discussion（敏感性）

## 3. 覆盖门槛
- 主链算子 6 个必须全部真实调用（见上表）；本任务共分配 33 个算子，其余算子可在覆盖时登记，但**不得替换主链算子**。
- 在 `coverage.json` 的 `executed` 段登记每个实际调用（算子/reader、job id、用途、成功或失败）。

## 4. 任务特异门槛
- GM12878 Hi-C 矩阵必须真实（cool/mcool 或 hic），分辨率至少 100 kb。
- A/B 区室：给出 PC1 与区室比例；TAD：至少 2 种方法或 1 种方法的绝缘分数结果。
- 至少 1 张矩阵热图与 1 张距离衰减曲线。

## 5. 回报格式
1. 结论（3 句内回答科学问题）
2. 数据与方法（来源、样本量、关键参数）
3. 结果（关键数字 → 图表编号 → job id）
4. 未完成项与原因（只列真实原因）

## 6. 已知缺口（写报告时必须照抄进限制一节）
- 无
