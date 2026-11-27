# T20 免疫组库：真实 AIRR 数据的克隆型与多样性 验收标准（本任务专用）

> 主智能体提示词只给指引；真正判定本任务是否完成，用本文件与同目录 `route.json`。路由是**固定**的：reader、算子、参数、输入文件、断言都不得替换、删减或换数据；任一步做不到就记 blocked 并贴原始错误，不许换数据集或算子绕过去。

## 0. 数据门槛
- 输入必须来自 `datasets.json` 列出的真实数据源，由 `python fetch_data.py` 下载到 `input/`；禁止合成、随机或占位数据。
- 本任务路由只读下列文件，文件名必须逐字一致：

| 文件 | reader |
| --- | --- |
| `rearrangement-example.tsv.gz` | `TsvReader` |
| `issue_625.tsv` | `TsvReader` |
| `germline-example.json` | `JsonTableReader` |
| `IMGTGENEDB-ReferenceSequences.fasta-nt-WithGaps-F+ORF+inframeP` | `FastaReader` |

- `input/` 里每个被路由引用的文件都要能被对应 reader 打开；打开失败贴原文错误。
- 记录下载后文件大小；与 `datasets.json` 声明的量级不符时在报告里写明原因。

## 1. 固定线路（不得改动）

1. 读入 `rearrangement-example.tsv.gz`、`issue_625.tsv` → `TsvReader` → 变量 `airr`（文件必须来自 `input/`，不得替换）
2. 读入 `germline-example.json` → `JsonTableReader` → 变量 `germline`（文件必须来自 `input/`，不得替换）
3. 读入 `IMGTGENEDB-ReferenceSequences.fasta-nt-WithGaps-F+ORF+inframeP` → `FastaReader` → 变量 `imgt`（文件必须来自 `input/`，不得替换）
4. `bcr_clonotype` 输入 `airr`，参数 `{"cdr3_col": "junction_aa"}`，输出 `clonotypes`；断言：克隆型数 > 10，每个克隆型给出细胞数
5. `cdr3_properties` 输入 `airr`，参数 `{}`，输出 `cdr3`；断言：给出长度、疏水性、净电荷
6. `tcr_diversity` 输入 `clonotypes`，参数 `{"metrics": ["shannon", "simpson"]}`，输出 `diversity`；断言：给出 Shannon 与 Simpson 指数
7. `codon_usage` 输入 `airr`，参数 `{}`，输出 `codon`；断言：给出密码子使用频率表
8. `rarefaction` 输入 `clonotypes`，参数 `{"depths": [100, 500, 1000]}`，输出 `rarefaction`；断言：三个深度下多样性单调不降
9. `correlation` 输入 `v_usage_depth`、`diversity_depth`，参数 `{}`，输出 `depth_effect`；断言：给出深度–多样性相关 r

允许的偏差只有两种：①同一算子的可选参数按 `route.json` 给出值使用；②某步在远端环境缺少依赖时，记为 `blocked` 并贴原始错误，等主控修复后重跑同一线路。**不得**换算子、换文件、换阈值、跳过步骤。

判定指标（必须逐条给出数值与来源 job id）：

- `clonotype_count`：`n_clonotypes > 10`
- `diversity_positive`：`shannon > 0 and simpson in (0,1)`
- `rarefaction_monotone`：`diversity(d1) <= diversity(d2) <= diversity(d3)`

## 2. 交付门槛
图（3 张，缺一不可）：
- 克隆型大小分布
- 多样性稀释曲线
- V/J 使用热图

表（2 张）：
- 克隆型表
- 多样性汇总

报告与论文：
- `evidence/report.md`：数据来源、方法、结果、限制，每个数字可追溯到 job id。
- Methods（AIRR/克隆型）· Results（多样性/使用）· Discussion（深度偏差）

## 3. 覆盖门槛
- 主链算子 6 个必须全部真实调用（见上表）；本任务共分配 33 个算子，其余算子可在覆盖时登记，但**不得替换主链算子**。
- 在 `coverage.json` 的 `executed` 段登记每个实际调用（算子/reader、job id、用途、成功或失败）。

## 4. 任务特异门槛
- 真实 AIRR 数据（TSV）必须含 V/D/J 与 CDR3，报序列数与克隆型数。
- 多样性：至少 2 个指标（Shannon、Chao1 等），报 top 克隆型占比。
- 至少 1 张克隆型丰度分布图。

## 5. 回报格式
1. 结论（3 句内回答科学问题）
2. 数据与方法（来源、样本量、关键参数）
3. 结果（关键数字 → 图表编号 → job id）
4. 未完成项与原因（只列真实原因）

## 6. 已知缺口（写报告时必须照抄进限制一节）
- 无
