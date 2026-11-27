# T11 ABL 激酶虚拟筛选：ZINC 到对接 验收标准（本任务专用）

> 主智能体提示词只给指引；真正判定本任务是否完成，用本文件与同目录 `route.json`。路由是**固定**的：reader、算子、参数、输入文件、断言都不得替换、删减或换数据；任一步做不到就记 blocked 并贴原始错误，不许换数据集或算子绕过去。

## 0. 数据门槛
- 输入必须来自 `datasets.json` 列出的真实数据源，由 `python fetch_data.py` 下载到 `input/`；禁止合成、随机或占位数据。
- 本任务路由只读下列文件，文件名必须逐字一致：

| 文件 | reader |
| --- | --- |
| `1IEP.pdb` | `PdbReader` |
| `STI_ideal.sdf` | `SdfReader` |
| `first_5K.smi` | `SmiReader` |

- `input/` 里每个被路由引用的文件都要能被对应 reader 打开；打开失败贴原文错误。
- 记录下载后文件大小；与 `datasets.json` 声明的量级不符时在报告里写明原因。

## 1. 固定线路（不得改动）

1. 读入 `1IEP.pdb` → `PdbReader` → 变量 `receptor_pdb`（文件必须来自 `input/`，不得替换）
2. 读入 `STI_ideal.sdf` → `SdfReader` → 变量 `ligand_sdf`（文件必须来自 `input/`，不得替换）
3. 读入 `first_5K.smi` → `SmiReader` → 变量 `ligands_smi`（文件必须来自 `input/`，不得替换）
4. `structure_pdbqt_flexible_receptor` 输入 `receptor_pdb`，参数 `{"ligand": "STI"}`，输出 `receptor_pdbqt`；断言：生成受体 pdbqt，原子数与原 PDB 重原子数一致
5. `ligand_pdbqt_prepare` 输入 `ligands_smi`，参数 `{"ph": 7.4}`，输出 `ligand_pdbqt`；断言：每个分子生成 pdbqt，失败率 < 5%
6. `vina_dock_batch` 输入 `receptor_pdbqt`、`ligand_pdbqt`，参数 `{"box_center": [16.0, 24.0, 36.0], "box_size": [22, 22, 22], "exhaustiveness": 8}`，输出 `poses`；断言：每个配体给出 best affinity（kcal/mol）
7. `structure_ligand_redock_qc` 输入 `poses`、`ligand_sdf`，参数 `{}`，输出 `redock`；断言：STI 重对接 RMSD ≤ 2.0 Å
8. `vina_pose_cluster` 输入 `poses`，参数 `{"rmsd": 2.0}`，输出 `clusters`；断言：给出 cluster 数与代表构象
9. `prioritize` 输入 `poses`、`ligand_props`，参数 `{"top": 100}`，输出 `ranked`；断言：排名表含 affinity、QED、SA、MW 四列
10. `roc_comparison` 输入 `ranked`、`labels`，参数 `{}`，输出 `enrichment`；断言：给出 ROC/AUC 或富集曲线

允许的偏差只有两种：①同一算子的可选参数按 `route.json` 给出值使用；②某步在远端环境缺少依赖时，记为 `blocked` 并贴原始错误，等主控修复后重跑同一线路。**不得**换算子、换文件、换阈值、跳过步骤。

判定指标（必须逐条给出数值与来源 job id）：

- `redock_rmsd`：`sti_redock_rmsd <= 2.0`
- `docked_ligands`：`n_docked >= 100`
- `top_affinity`：`min(affinity) <= -7.0`

## 2. 交付门槛
图（3 张，缺一不可）：
- 描述符与 RO5 通过率
- 相似性/骨架聚类
- 对接打分分布

表（2 张）：
- 类药性表
- 对接 top 命中

报告与论文：
- `evidence/report.md`：数据来源、方法、结果、限制，每个数字可追溯到 job id。
- Methods（分子库/描述符/对接）· Results（类药性/多样性/对接）· Discussion（局限）

## 3. 覆盖门槛
- 主链算子 7 个必须全部真实调用（见上表）；本任务共分配 52 个算子，其余算子可在覆盖时登记，但**不得替换主链算子**。
- 在 `coverage.json` 的 `executed` 段登记每个实际调用（算子/reader、job id、用途、成功或失败）。

## 4. 任务特异门槛
- ZINC 子集必须真实（≥ 1000 个配体），并对接 ABL 激酶结构（真实 PDB）。
- 对接：至少 100 个配体完成打分，报分数分布与 top 10；给出至少 1 个 pose 的相互作用残基。
- 虚拟筛选富集：若给了活性配体，报 enrichment factor 或 ROC。

## 5. 回报格式
1. 结论（3 句内回答科学问题）
2. 数据与方法（来源、样本量、关键参数）
3. 结果（关键数字 → 图表编号 → job id）
4. 未完成项与原因（只列真实原因）

## 6. 已知缺口（写报告时必须照抄进限制一节）
- 无
