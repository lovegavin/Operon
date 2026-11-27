# T15 抗体工程：真实 IgG 结构的 CDR 编号、可开发性与再设计 验收标准（本任务专用）

> 主智能体提示词只给指引；真正判定本任务是否完成，用本文件与同目录 `route.json`。路由是**固定**的：reader、算子、参数、输入文件、断言都不得替换、删减或换数据；任一步做不到就记 blocked 并贴原始错误，不许换数据集或算子绕过去。

## 0. 数据门槛
- 输入必须来自 `datasets.json` 列出的真实数据源，由 `python fetch_data.py` 下载到 `input/`；禁止合成、随机或占位数据。
- 本任务路由只读下列文件，文件名必须逐字一致：

| 文件 | reader |
| --- | --- |
| `1HZH.cif` | `MmcifReader` |
| `1HZH.pdb` | `PdbReader` |
| `1IGT.pdb` | `PdbReader` |
| `1N8Z.pdb` | `PdbReader` |
| `3HFM.pdb` | `PdbReader` |
| `1HZH.fasta` | `FastaReader` |

- `input/` 里每个被路由引用的文件都要能被对应 reader 打开；打开失败贴原文错误。
- 记录下载后文件大小；与 `datasets.json` 声明的量级不符时在报告里写明原因。

## 1. 固定线路（不得改动）

1. 读入 `1HZH.cif` → `MmcifReader` → 变量 `fab_cif`（文件必须来自 `input/`，不得替换）
2. 读入 `1HZH.pdb`、`1IGT.pdb`、`1N8Z.pdb`、`3HFM.pdb` → `PdbReader` → 变量 `fabs`（文件必须来自 `input/`，不得替换）
3. 读入 `1HZH.fasta` → `FastaReader` → 变量 `seqs`（文件必须来自 `input/`，不得替换）
4. `antibody_numbering_kabat` 输入 `seqs`，参数 `{}`，输出 `kabat`；断言：每条链给出 Kabat 位点编号
5. `antibody_numbering_imgt` 输入 `seqs`，参数 `{}`，输出 `imgt`；断言：每条链给出 IMGT 位点编号
6. `antibody_cdr_length_profile` 输入 `kabat`，参数 `{}`，输出 `cdr_lengths`；断言：CDR-H3 长度落在 5–25
7. `antibody_cdr_hydrophobicity` 输入 `kabat`，参数 `{}`，输出 `cdr_hydro`；断言：每个 CDR 一个疏水性分数
8. `antibody_developability` 输入 `seqs`，参数 `{}`，输出 `developability`；断言：输出净电荷、pI、聚集倾向
9. `structure_extract_chain` 输入 `fab_cif`，参数 `{"chain": "H"}`，输出 `heavy`；断言：重链坐标取出，原子数 1000–3000
10. `structure_missing_residues` 输入 `fabs`，参数 `{}`，输出 `missing`；断言：四个 Fab 各自报缺失残基段，缺失比例 < 10%
11. `structure_bfactor_profile` 输入 `heavy`，参数 `{}`，输出 `bfactor`；断言：给出 CDR 区与框架区的 B-factor 对照

允许的偏差只有两种：①同一算子的可选参数按 `route.json` 给出值使用；②某步在远端环境缺少依赖时，记为 `blocked` 并贴原始错误，等主控修复后重跑同一线路。**不得**换算子、换文件、换阈值、跳过步骤。

判定指标（必须逐条给出数值与来源 job id）：

- `cdr3_length`：`5 <= cdr_h3_length <= 25`
- `numbering_present`：`kabat and imgt numbering both produced`
- `missing_fraction`：`missing_fraction < 0.10`

## 2. 交付门槛
图（3 张，缺一不可）：
- CDR 长度分布
- 可开发性评分排序
- 重设计前后序列/结构差异

表（2 张）：
- 抗体表（编号/长度/评分）
- 重设计候选表

报告与论文：
- `evidence/report.md`：数据来源、方法、结果、限制，每个数字可追溯到 job id。
- Methods（编号方案/评分）· Results（CDR/可开发性）· Discussion（再设计风险）

## 3. 覆盖门槛
- 主链算子 8 个必须全部真实调用（见上表）；本任务共分配 31 个算子，其余算子可在覆盖时登记，但**不得替换主链算子**。
- 在 `coverage.json` 的 `executed` 段登记每个实际调用（算子/reader、job id、用途、成功或失败）。

## 4. 任务特异门槛
- 真实 IgG 结构（PDB）≥ 1 个，完成 CDR 编号（Kabat/IMGT 至少一种）。
- 可开发性：报 CDR 长度、净电荷、疏水位点、糖基化位点。
- 再设计：至少 1 组 CDR 变体并给出打分或稳定性预测。

## 5. 回报格式
1. 结论（3 句内回答科学问题）
2. 数据与方法（来源、样本量、关键参数）
3. 结果（关键数字 → 图表编号 → job id）
4. 未完成项与原因（只列真实原因）

## 6. 已知缺口（写报告时必须照抄进限制一节）
- 无
