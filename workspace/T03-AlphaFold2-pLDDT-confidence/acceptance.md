# T03 AlphaFold2 置信度到底能信多少：pLDDT 与实验结构 验收标准（本任务专用）

> 主智能体提示词只给指引；真正判定本任务是否完成，用本文件与同目录 `route.json`。路由是**固定**的：reader、算子、参数、输入文件、断言都不得替换、删减或换数据；任一步做不到就记 blocked 并贴原始错误，不许换数据集或算子绕过去。

## 0. 数据门槛
- 输入必须来自 `datasets.json` 列出的真实数据源，由 `python fetch_data.py` 下载到 `input/`；禁止合成、随机或占位数据。
- 本任务路由只读下列文件，文件名必须逐字一致：

| 文件 | reader |
| --- | --- |
| `1UBQ.pdb` | `PdbReader` |
| `1L2Y.pdb` | `PdbReader` |
| `1UBQ.fasta` | `FastaReader` |
| `3DI3.fasta` | `FastaReader` |

- `input/` 里每个被路由引用的文件都要能被对应 reader 打开；打开失败贴原文错误。
- 记录下载后文件大小；与 `datasets.json` 声明的量级不符时在报告里写明原因。

## 1. 固定线路（不得改动）

1. 读入 `1UBQ.pdb`、`1L2Y.pdb` → `PdbReader` → 变量 `exp_pdb`（文件必须来自 `input/`，不得替换）
2. 读入 `1UBQ.fasta`、`3DI3.fasta` → `FastaReader` → 变量 `seqs`（文件必须来自 `input/`，不得替换）
3. `colabfold_predict` 输入 `seqs`，参数 `{"msa_mode": "single_sequence", "num_models": 1, "sequence_index": 1}`，输出 `fold_single`；断言：每个序列 1 个 PDB + pLDDT
4. `colabfold_predict` 输入 `seqs`，参数 `{"msa_host": "https://api.colabfold.com", "msa_mode": "mmseqs2_uniref_env", "num_models": 1, "sequence_index": 1}`，输出 `fold_msa`；断言：MSA 路线取得 a3m 与 PDB，pLDDT 均值可提取
5. `structure_tm_score` 输入 `fold_single`、`exp_pdb`，参数 `{}`，输出 `tm`；断言：每个结构一个 TM-score ∈ [0,1]
6. `structure_rmsd` 输入 `fold_single`、`exp_pdb`，参数 `{}`，输出 `rmsd`；断言：每个结构一个 Cα RMSD（Å）
7. `structure_pae_summary` 输入 `fold_single`，参数 `{}`，输出 `pae`；断言：每个结构给出 PAE 均值/最大值
8. `correlation` 输入 `plddt_per_residue`、`bfactor_per_residue`，参数 `{}`，输出 `plddt_bfactor`；断言：给出 r 与 p；三个结构各一行
9. `ttest_paired` 输入 `plddt_single`、`plddt_msa`，参数 `{}`，输出 `paired`；断言：配对检验给出统计量与 p 值

允许的偏差只有两种：①同一算子的可选参数按 `route.json` 给出值使用；②某步在远端环境缺少依赖时，记为 `blocked` 并贴原始错误，等主控修复后重跑同一线路。**不得**换算子、换文件、换阈值、跳过步骤。

判定指标（必须逐条给出数值与来源 job id）：

- `tm_ubiquitin`：`tm('1UBQ') >= 0.8`
- `plddt_bfactor_r`：`abs(r_plddt_bfactor) >= 0.2 for at least two structures`
- `msa_gain`：`mean(plddt_msa) - mean(plddt_single) > 0`

## 2. 交付门槛
图（4 张，缺一不可）：
- 逐残基 pLDDT vs B-factor
- 预测-实验叠合与 RMSD/TM
- 单序列 vs MSA
- MD RMSD/Rg/RMSF

表（2 张）：
- 结构基准表（RMSD/TM/pLDDT/PAE）
- MD 与柔性残基表

报告与论文：
- `evidence/report.md`：数据来源、方法、结果、限制，每个数字可追溯到 job id。
- Methods（预测/评估/MD）· Results（置信度-精度）· Discussion（pLDDT 不是结合判据）

## 3. 覆盖门槛
- 主链算子 6 个必须全部真实调用（见上表）；本任务共分配 37 个算子，其余算子可在覆盖时登记，但**不得替换主链算子**。
- 在 `coverage.json` 的 `executed` 段登记每个实际调用（算子/reader、job id、用途、成功或失败）。

## 4. 任务特异门槛
- 至少 3 个实验结构（1UBQ/1L2Y/3DI3）与预测结构各做一次 RMSD/TM 比较，RMSD 用 Cα。
- 逐残基 pLDDT 与 B-factor 的相关性必须给出（Spearman ρ 与 p 值、n 残基数），并说明符号与强度。
- 单序列 vs MSA 两种模式的 pLDDT 差值要成表；MD 至少 1 条轨迹（≥ 50 帧）给出 RMSD/Rg/RMSF。

## 5. 回报格式
1. 结论（3 句内回答科学问题）
2. 数据与方法（来源、样本量、关键参数）
3. 结果（关键数字 → 图表编号 → job id）
4. 未完成项与原因（只列真实原因）

## 6. 已知缺口（写报告时必须照抄进限制一节）
- 已知缺口：s4 的 MSA 来自 ColabFold 服务端 MMseqs2（联网）；AF2 原生 MSA 可用 `alphafold2_msa_search` 单独产出 a3m 作对照，但当前 colabfold_predict 的 `msa_a3m` 只接受一个文件、且不能与 `partner_fasta` 同时使用，故本线路不把原生 a3m 注入折叠。
