# T23 量子化学与分子动力学：真实 QM9 与蛋白配体能量 验收标准（本任务专用）

> 主智能体提示词只给指引；真正判定本任务是否完成，用本文件与同目录 `route.json`。路由是**固定**的：reader、算子、参数、输入文件、断言都不得替换、删减或换数据；任一步做不到就记 blocked 并贴原始错误，不许换数据集或算子绕过去。

## 0. 数据门槛
- 输入必须来自 `datasets.json` 列出的真实数据源，由 `python fetch_data.py` 下载到 `input/`；禁止合成、随机或占位数据。
- 本任务路由只读下列文件，文件名必须逐字一致：

| 文件 | reader |
| --- | --- |
| `qm9_subset.csv` | `CsvReader` |
| `1IEP.pdb` | `PdbReader` |
| `STI_ideal.sdf` | `SdfReader` |

- `input/` 里每个被路由引用的文件都要能被对应 reader 打开；打开失败贴原文错误。
- 记录下载后文件大小；与 `datasets.json` 声明的量级不符时在报告里写明原因。

## 1. 固定线路（不得改动）

1. 读入 `qm9_subset.csv` → `CsvReader` → 变量 `qm9`（文件必须来自 `input/`，不得替换）
2. 读入 `1IEP.pdb` → `PdbReader` → 变量 `complex`（文件必须来自 `input/`，不得替换）
3. 读入 `STI_ideal.sdf` → `SdfReader` → 变量 `ligand`（文件必须来自 `input/`，不得替换）
4. `rdkit_descriptors` 输入 `qm9`，参数 `{"smiles_col": "smiles"}`，输出 `descriptors`；断言：每个分子 ≥ 20 个描述符，无全空列
5. `rdkit_conformer_energy` 输入 `qm9`，参数 `{"n_conformers": 10}`，输出 `conformer`；断言：每个分子给出最低构象能（kcal/mol）
6. `rdkit_admet_rules` 输入 `qm9`，参数 `{}`，输出 `admet`；断言：输出 Lipinski/Veber 违规计数
7. `correlation` 输入 `descriptor_mw`、`reference_energy`，参数 `{}`，输出 `corr`；断言：给出 r 与 p，并说明相关不等于因果
8. `interface_mmgbsa_delta` 输入 `complex`，参数 `{"ligand_resname": "STI"}`，输出 `mmgbsa`；断言：给出 ΔG 近似值（kcal/mol）
9. `structure_ligand_pose_rmsd` 输入 `complex`、`ligand`，参数 `{}`，输出 `pose_rmsd`；断言：RMSD ≤ 2 Å 说明构象与晶体一致

允许的偏差只有两种：①同一算子的可选参数按 `route.json` 给出值使用；②某步在远端环境缺少依赖时，记为 `blocked` 并贴原始错误，等主控修复后重跑同一线路。**不得**换算子、换文件、换阈值、跳过步骤。

判定指标（必须逐条给出数值与来源 job id）：

- `descriptor_count`：`n_descriptors >= 20`
- `energy_corr`：`abs(r_descriptor_energy) >= 0.3`
- `pose_rmsd`：`pose_rmsd <= 2.0`

## 2. 交付门槛
图（3 张，缺一不可）：
- 能量误差分布
- 轨道能级与描述符相关
- 自由能收敛

表（2 张）：
- QM 结果表
- 自由能汇总

报告与论文：
- `evidence/report.md`：数据来源、方法、结果、限制，每个数字可追溯到 job id。
- Methods（方法/基组/力场）· Results（误差）· Discussion（适用边界）

## 3. 覆盖门槛
- 主链算子 6 个必须全部真实调用（见上表）；本任务共分配 28 个算子，其余算子可在覆盖时登记，但**不得替换主链算子**。
- 在 `coverage.json` 的 `executed` 段登记每个实际调用（算子/reader、job id、用途、成功或失败）。

## 4. 任务特异门槛
- 真实 QM9 子集 ≥ 100 个分子，计算至少 1 个量子化学描述符并与参考值对照（给 MAE）。
- MD：至少 1 条蛋白–配体轨迹（≥ 50 帧），报 RMSD 与能量项。
- 至少 1 张能量-构象图。

## 5. 回报格式
1. 结论（3 句内回答科学问题）
2. 数据与方法（来源、样本量、关键参数）
3. 结果（关键数字 → 图表编号 → job id）
4. 未完成项与原因（只列真实原因）

## 6. 已知缺口（写报告时必须照抄进限制一节）
- catalog 中没有 DFT/xtb 量化计算算子：本线路用 RDKit 描述符/构象能与 MM-GBSA 近似，明确不声称给 DFT 级别单点能。
