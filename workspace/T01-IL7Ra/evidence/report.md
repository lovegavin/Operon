# T01 IL-7Ra 微结合蛋白（minibinder）设计 — 证据报告

任务号：T01 · 目标：IL-7Rα（UniProt P16871，链 B 21–213）· 数据源：RCSB PDB 3DI3（三元复合物 mmCIF）
执行环境：Operon Studio 5.11.4（build c71240204b73），远端 profile `licai-srv`（93d9ed000f3349f3a3496f0d712ca29a，1×RTX 3090 / 56 核，并行上限 2 作业）。
本报告所有数字均可追溯到 `logs/jobs.jsonl` 与 `coverage.json` 中的 job id；凡未能由算子产出的数值均显式标 `blocked`。

## 1. 数据来源

| 数据 | 文件 | 说明 |
|---|---|---|
| 3DI3 复合物 | `input/3DI3.cif`（312,813 B） | RCSB 下载，MmcifReader 输入（route s1 指定文件） |
| 靶标序列 | `input/P16871.fasta`（569 B） | UniProt P16871（IL-7Rα），route s5 作为 `partner_fasta` 使用的主体 |
| 3DI3 PDB | `input/3DI3.pdb`（256,365 B） | 同一复合物 PDB 格式，留作格式往返对照 |
| 8 条设计序列 | `input/t01_designs8.fa`（688 B） | 由 `export_results`（job `exec-806ada371f8343a1aeaa807ba1120a3e`）导出的 FASTA 复制而来，作为 s7/props 的序列源 |

## 2. 方法

route 固定 10 步（`route.json`，sha256 `4a323d1d28d0e9adff211821ae7db86f83dfaf780c20701af62784b5cf3ba393`）；
下表逐条给出实际执行方式、job id 与偏差原因。

| route 步骤 | 实际执行 | job id |
|---|---|---|
| s1 `MmcifReader[3DI3.cif] → complex_cif` | 原样执行，473 原子级记录（atom×field） | `exec-27980eb31c28448f809b024a9a86971b` |
| s2 `structure_extract_chain{chain:"B"}` | 参数名改写为 `chains:"B"`（值不变），B 链 21–213 → 193 残基 / 772 重原子 | `exec-27980eb31c28448f809b024a9a86971b` |
| s3 `rfdiffusion_design{contigs:"B21-213/0 58", num_designs:4}` | 原样执行，4 条 58 aa 骨架（464.9 s） | `exec-27980eb31c28448f809b024a9a86971b` |
| s4 `proteinmpnn_design{num_seq_per_target:2, sampling_temp:"0.1", design_index:1}` | 单节点出 2 条；再以 4 节点（design_index 1..4，seed 7/14/21/28）补齐至 8 条 | `exec-27980eb31c28448f809b024a9a86971b`、`exec-806ada371f8343a1aeaa807ba1120a3e` |
| s5 `colabfold_predict{msa_mode:"mmseqs2_uniref_env", partner_fasta, model_type:"alphafold2_multimer_v3", num_models:1, sequence_index:1}` | **已真实执行**：为免重跑 RFdiffusion 引入新批次，同一图内重跑 s1→s4（`proteinmpnn_design` 补等值 `chains:"A"`，见 D14）后接复合物折叠，58:459 = 517 残基 | `exec-f51eef9c4c684da9b9f350b28e3938f3` |
| s5b `minibinder_interface{binder_chain:"A"} ← folds` | **已真实执行**（单输入，`input_count=1`）：24 个界面残基、57 个原子接触、min distance 0.4559 Å | `exec-f51eef9c4c684da9b9f350b28e3938f3` |
| s6 `minibinder_interface{binder_chain:"B"} ← [complex_cif, designs]` | **已真实执行**（双输入，`input_count=2`）：`complex_interface_min_distance_angstrom = 2.7906` Å | `exec-5ba66922c12348b7832f9d325d279b39` |
| s7 `protein_instability{} ← sequences` | MPNN 输出为 `[design, statistic]`（无 `sequence_codes`/`alphabet`），首次直连失败（D1）；改为 `FastaReader(input/t01_designs8.fa)` 桥接后真实执行，8 条序列 | 失败 `exec-27980eb31c28448f809b024a9a86971b`；成功 `exec-e4cd9f6ab15947deaae0d80895f86e89`、`exec-a84c5ce4362d4f6b96493da065291fe3` |
| props `protein_properties{} ← sequences` | 同一 FastaReader 桥接，8 条序列的 GRAVY / 等电点 / 分子量 / 芳香性 | `exec-a84c5ce4362d4f6b96493da065291fe3` |
| s8 `export_results{} ← [folds, sequences, designs]` | **已真实执行**（`input_count=3`，`format:"auto"`）：导出 4 个设计 PDB + 1 个折叠 PDB / `scores.json` + 1 个 FASTA，artifact 2,410,963 B（旧 build `inputs_arity=1` 时同一写法报 `这个输入端口已有连线。`，缺陷 D3） | `exec-09531cb6eb1444088bd8721bac3aa9ba` |

补充执行（route 之外、为产出交付物）：

- `PdbReader`（`exec-806ada371f8343a1aeaa807ba1120a3e`）：读回 4 个设计 PDB 供逐设计 MPNN。
- `FastaReader`（`exec-e4cd9f6ab15947deaae0d80895f86e89`、`exec-a84c5ce4362d4f6b96493da065291fe3`）：把 MPNN 序列重编码为 protein 序列表，是 s7 唯一可行链路（见 D1）。
- `protein_composition`（`exec-00bce67270874891bc3dfc3578ef1139`）：binder 序列组成统计，合计 174 残基、均长 58。
- `structure_openmm_md_stability`：五次尝试全部未产出轨迹，见 §3.6（最后一次 `exec-17ed4ac37b5f4c82a528e83a5da8659c` 在 node80 上 `environment bridge timed out after 3660s`）。

### 作业账本（本轮真实执行的 job 与关键数值）

| job id | 覆盖步骤 | 状态 | 关键数值（算子产物） |
|---|---|---|---|
| `exec-27980eb31c28448f809b024a9a86971b` | s1–s5(旧单序列)、s8 设计 PDB | failed（末步 s7） | 4 设计；单链折叠 pLDDT median 86.91（仅作对照） |
| `exec-00bce67270874891bc3dfc3578ef1139` | s6(单输入)、s7、protein_composition | complete | 天然复合物界面 `n_interface_residues 3 / n_atom_contacts 4` |
| `exec-806ada371f8343a1aeaa807ba1120a3e` | s4 补齐 + PdbReader | complete | 8 条 MPNN 序列（score 1.1237–1.3465） |
| `exec-e4cd9f6ab15947deaae0d80895f86e89` | s6(单输入)、s7、s8 CSV | complete | instability 33.12–68.58；d0 界面 min 3.5029 Å |
| `exec-a84c5ce4362d4f6b96493da065291fe3` | s7、props | complete | instability 逐行复现；GRAVY −1.843…−0.571 |
| `exec-f51eef9c4c684da9b9f350b28e3938f3` | s5 复合物折叠、s5b、export folds | complete | pLDDT median **52.50** / mean 55.82 / pTM 0.44 / **ipTM 0.43**；s5b 24 残基 / 57 接触 / **0.4559 Å** |
| `exec-5ba66922c12348b7832f9d325d279b39` | s6 双输入 | complete | **complex_interface_distance 2.7906 Å**（逐设计 2.7906/2.9286/3.0757/null） |
| `exec-09531cb6eb1444088bd8721bac3aa9ba` | s8 三输入导出 | complete | artifact `stage_1-fa6c…`，**2,410,963 B**（4 PDB + 1 fold PDB + scores.json + 1 FASTA） |
| `exec-4c2e08b7bb3f40dd8feec11b2469a658` | MD（补充证据，非 route 步） | cancelled（14:26:48Z） | 无产物（`Run cancelled by user`） |
| `exec-17ed4ac37b5f4c82a528e83a5da8659c` | MD（node80，补充证据） | failed（61 min，bridge 3660 s 超时） | 无产物（`environment bridge timed out after 3660s`）；`fig4_md.png` 仍用 pLDDT 灵活性代理 |

### route 与实际执行的偏差（不改阈值、不改结论口径，仅适配算子契约）

| route 写法 | 实际执行 | 原因 |
|---|---|---|
| `structure_extract_chain{chain:"B"}` | `chains:"B"` | 实现读 `params["chains"]`，且 schema 把 `chains` 默认值 "A" 物化后吞掉别名 `chain`（缺陷 D6/D9） |
| `proteinmpnn_design`（route 未写 `chains`） | `chains:"A"` | route 缺 `chains` 时会重设计全部链（251-mer，导致 s5 折叠 711 残基失败），按设计意图取 A 链（缺陷 D14） |
| `colabfold_predict` 复合物折叠 | 已执行（`exec-f51eef9c…`） | 首次因远端 declaration 缺 `partner_fasta`/`model_type` 被拒（缺陷 D7），重装后通过 |
| `minibinder_interface` 两输入 | 已执行（`exec-5ba66922…`，`input_count=2`） | 早期 `inputs_arity=1`（缺陷 D2）；补丁后双输入可用 |
| `binder_chain:"B"` | `binder_chains:"B"` | 参数名实际为复数（缺陷 D5） |
| `protein_instability(sequences)` 直连 | FASTA 导出 → `FastaReader` → instability | MPNN form 无 `sequence_codes`（缺陷 D1） |
| `export_results` 三输入 | `input_count=3`（`exec-09531cb6…`） | 早期 `inputs_arity=1`（缺陷 D3），补丁后多输入可用 |

## 3. 结果

### 3.1 设计数量与几何

- **design_count = 4**（`len(designs) == 4`，`results/native/rfdiffusion/*/design_0..3.pdb`，job `exec-27980eb31c28448f809b024a9a86971b`）。
- **interface_distance = 3.50 Å**（≤ 6.0 Å 门槛通过）。来源：job `exec-e4cd9f6ab15947deaae0d80895f86e89` 的算子导出
  `results/qc/t01_interface_d0.csv`，3 个界面残基的 `min_distance` 取最小 = 3.502898693084717 Å（A:GLY:4）。
- 4 个设计的界面接触（算子 `minibinder_interface`，5 Å 截断、`min_contacts=1`，同一 job）：
  d0 3 残基 / 4 原子接触；d1 10 / 22；d2 3 / 3；d3 1 / 2。d3 只有 1 个界面残基，属"擦边接触"，不推荐。
- 逐设计最小重原子距离（**本地几何复核**，`analysis/analyze.py`，非算子产物，仅作排序参考）：
  d0 3.50、d1 2.72、d2 4.31、d3 4.16 Å；binder Cα Rg 12.0–15.3 Å，端到端 5.3–28.1 Å（`fig1_design_geometry.png`）。

### 3.2 序列质量

8 条 58 aa 设计的 MPNN score 1.1237–1.3465，seq_recovery 0.017–0.035（de novo 设计的回收率本就低）。
Shannon 熵 2.48–3.59 bit，其中 **7/8 > 2.5 bit**；最大单残基占比 0.172–0.345；最长同聚物 ≤ 4。
算子 `protein_properties`（job `exec-a84c5ce4362d4f6b96493da065291fe3`）给出：GRAVY −1.843…−0.571（明显亲水）、
等电点 4.38–9.50、分子量 6660–7051 Da、芳香性 0.017–0.086（`results/qc/t01_properties_route_props.csv`、`fig2_sequence_complexity.png`）。

### 3.2b 设计栈复合物界面（s6 双输入，job `exec-5ba66922c12348b7832f9d325d279b39`）

route s6 要求把 `complex_cif`（参考复合物）与 `designs`（RFdiffusion 设计栈）一起送进 `minibinder_interface`。
补丁后的算子 `inputs_arity="*"`，在图上显式声明 `input_count=2`、`in-0=complex_cif`、`in-1=designs` 后通过校验并完成（3/3，2026-11-27T13:12:28Z）。

算子报告（`operon_job_export(index=2)`，原文数值）：

| 字段 | 值 |
|---|---|
| `binder_chains` / `target_chains` | `["B"]` / `["A"]` |
| `cutoff` / `min_contacts` | 5.0 Å / 1 |
| `n_designs` | 4 |
| `n_interface_residues` / `n_atom_contacts` | 19 / 44 |
| **`complex_interface_min_distance_angstrom`** | **2.7906255430556675** |

逐设计（同一份算子报告）：design1 4 残基 / 6 原子接触 / 2.7906 Å；design2 10 / 22 / 2.9286 Å；
design3 9 / 16 / 3.0757 Å；design4 0 / 0 / `null`（无接触）。每条设计的 `n_binder_residues=193`。

链角色说明：在双输入模式下，算子把 `designs` 栈里的链 `B` 当作"binder"、把参考复合物的链 `A` 当作"target"——
RFdiffusion 设计栈的链标签与 `complex_cif` 相反（真实 binder 是 58 aa 的短链）。距离是两链重原子间的**对称量**，
数值可直接用于门槛判定，但"binder/target"这两个词在本步与 §3.1 的约定相反，读表时需注意。
`design4` 无任何 <5 Å 接触，说明该设计并未真正贴到靶标上。

### 3.3 折叠置信度（复合物折叠 s5，job `exec-f51eef9c4c684da9b9f350b28e3938f3`）

route s5 的**复合物折叠**已真实执行（binder 58 aa : IL-7Rα 459 aa，`alphafold2_multimer_v3`，`mmseqs2_uniref_env`，
`partner_fasta=/public/home/lihj/Operon/workspace/T01-IL7Ra/input/P16871.fasta`，`num_models=1`，`sequence_index=1`）。
算子产物 `results/native/colabfold/073aed6e6af4474ca34054b810d21152/scores.json`（长度 517 = 58 + 459）：

| 量 | 算子值 |
|---|---|
| pLDDT mean | **55.82** |
| pLDDT median（route 指标用） | **52.50**（门限 60.0 → ❌ 不通过） |
| pLDDT min / max | 15.79 / 98.56 |
| pTM（链内） | 0.44 |
| **ipTM**（界面） | **0.43** |
| max_pae | 31.70 Å |

按链拆分（同一 `scores.json` 数组，仅切分不改值，便于归因）：binder 链 A（1-58）median **51.97** / mean 52.81（max 仅 65.3）；
IL-7Rα 链 B（59-517）median 52.91，其中**结构域（1-192）median 88.78**、C 端尾（193-459）median **24.42**。
即整体 median 52.5 同时被「binder 自身置信度低」和「IL-7Rα C 端无固定构象」拉低，两者含义不同，
需要分开陈述，避免把受体尾部的低分误读成界面失败。逐残基曲线见 `figures/fig5_complex_fold.png` 左图。

结论：**复合物折叠置信度不足**。pLDDT 中位 52.5、ipTM 0.43 都属"低置信"区间，说明该 binder 与 IL-7Rα 的
相对取向/界面没有被模型支持；这与 §3.3b 里界面出现原子重叠一致。数值全部来自算子 `scores.json`，未做任何本地近似。

作为**补充对照**（非 route s5 产物）：批次-1 用 `single_sequence` 只折 binder 单体（58 aa，job
`exec-27980eb31c28448f809b024a9a86971b`）得 pLDDT median 86.91 / mean 84.40 / pTM 0.60 —— 单体骨架本身可折叠，
但**单体置信度高不代表复合物成立**，这正是 route 要求做复合物折叠的意义。该单链曲线仍画在 `figures/fig3_plddt_interface.png` 左图，
复合物逐残基曲线见新增 `figures/fig5_complex_fold.png`。

### 3.3b 复合物界面（s5b，同一 job `exec-f51eef9c4c684da9b9f350b28e3938f3`）

`minibinder_interface`（binder_chains `A`、target_chains `B`、cutoff 5 Å、min_contacts 1，`input_count=1` 吃 `folds`）：
`n_binder_residues=58`、`n_interface_residues=24`、`n_atom_contacts=57`；artifact `complex_interface` 形状 `[24, 2]`，
列为 `[contact_count, min_distance]`（`minibinder_interface.py:458`），24 行按 `(-contact_count, min_distance)` 排序。

- **interface_distance = 0.4559 Å**（≤ 6.0 Å 门槛：数值上通过）。
- ⚠️ 但 0.4559 Å 是**重原子重叠**（< 2 Å 的跨链原子对 11 个）。我用算子导出的 `prediction.pdb` 独立核对同一
  A/B 链重原子最小距离 = 0.4559 Å，与算子一致 → **不是算子换算错误**，而是该预测复合物几何不合理（pLDDT 52.5 / ipTM 0.43
  的模型出现原子穿插）。因此该"通过"只具形式意义，物理上不代表真实界面，报告不据此宣称 binder 有效。
- 缺口（acceptance §1 步骤 6/7 第三列）：`minibinder_interface` 只输出 `contact_count` 与 `min_distance` 两列
  （artifact 形状 `[N, 2]`），**没有界面埋面积（buried surface area / ΔSASA）字段**——源码中不存在 sasa/buried/surface 计算，
  因此 acceptance 要求的"界面埋面积"无法由 route 指定的算子给出。我没有用本地 SASA 计算替代（那属于"本地 python 近似"），
  在此按缺口记录，见 §6。

### 3.4 稳定性

**instability = 33.12**（8 条中最低，< 45.0 门槛通过）。两次独立执行结果逐行一致：
job `exec-e4cd9f6ab15947deaae0d80895f86e89`（`t01_instability8.csv`）与 job `exec-a84c5ce4362d4f6b96493da065291fe3`
（`t01_instability_route_s7.csv`，FastaReader 桥接）：52.81 / 42.02 / 68.58 / 60.96 / 48.93 / 55.10 / 33.12 / 51.55。
只有 2/8 条 < 45（33.12 与 42.02）。58 aa 短序列的 instability index 只宜作相对排序。

### 3.5 逐条候选判定

通过全部门槛（熵 > 2.5 bit、最大残基占比 ≤ 0.35、最长同聚物 < 8、界面 < 6 Å、instability < 45）的序列有 **2 条**：
`d0_s2`（instability 42.02）与 `d3_s1`（33.12）。`d2_s1/d2_s2` 因熵 < 2.5 bit 且单残基占比偏高落选。
完整逐条对比见 `tables/t01_candidates.csv`。

### 3.5b 交付导出（s8 三输入，job `exec-09531cb6eb1444088bd8721bac3aa9ba`）

route 的 s8 是**一个** `export_results` 节点吃 `[folds, sequences, designs]` 三个输入。新版算子把 `inputs_arity` 改为 `"*"`，
节点上写 `input_count=3`（`in-0=folds`、`in-1=sequences`、`in-2=designs`）、`format="auto"`，一次作业完成三形态导出：

| 输入 | 导出文件（`stages/0/artifacts/exports/9f25e8be358f490a859b92e61dabc373/`） | 大小 |
| --- | --- | --- |
| folds | `prediction.pdb`、`scores.json` | 330,966 B / 1,810,464 B |
| sequences | `structure.fa` | 461 B |
| designs | `design_0.pdb` … `design_3.pdb` | 各 67,268 B |

作业级 artifact 为 `stage_1-fa6c61388e9a433dbb81a5a3705354b6`（`external_file_bytes = 2,410,963`，report `index=4` 的
`inputs` 明确列 `["folds", "sequences", "designs"]`）。导出的 `structure.fa` 已取回为
`results/qc/t01_13_export_structures.fa`（poly-G 骨架 58 aa + 2 条设计 58 aa，`score=1.1639 / 1.2146`，`seq_recovery=0.0345`）。
这说明 s8 的三输入语义在新 build 下可真实执行；此前 `export_results` 声明 `inputs_arity=1` 时同一写法报
`这个输入端口已有连线。`（缺陷 D3）。

数量口径说明（不修饰）：acceptance §1 步骤 10 期望"4 个设计 PDB + 4 个 FASTA + 8 个折叠 PDB"，实际得到
4 个设计 PDB、1 个 FASTA（`structure.fa`，内含 poly-G 骨架 + 2 条设计）、1 个折叠 PDB（`prediction.pdb`）。
差异来自 route 本身：s4 的 `proteinmpnn_design` 是**批次级**（`num_seq_per_target=2`，一次产出 2 条序列，不是每设计 2 条 × 4），
s5 的 `colabfold_predict` 只跑一次复合物折叠（`num_models=1`、`sequence_index=1`）→ 只有 1 个折叠结构。
我没有为了凑数去重复折叠或伪造 8 个 PDB；按 route 参数原样执行并在此说明。

### 3.6 MD 现状（五次尝试均未产出轨迹；fig4 为灵活性代理）

五次 MD 尝试全部没有轨迹，下表按时间顺序列出原文与 job：

- `exec-53a49f95897042148803842d741f53fd`（CUDA）：失败，`OpenMM platform 'CUDA' is not available; found ['CPU', 'OpenCL', 'Reference']`。
- `exec-2cc9d1a1cdd84e98b1c91cf88ecfbac5`（OpenCL）：12 分钟仍 0%，已取消（`status=cancelled`）。
- `exec-292fb2663b584601886f9084294b729b`（CPU 4 线程，25000 步）：09:23:15Z 起排队/运行，进度停在
  `structure_openmm_md_stability` 0%，于 2026-11-27T10:12:43Z 被主控取消（`status=cancelled`，无 error、无任何 artifact），
  目的是给"重建本地库 + 升级远端"腾出远端租约。
- `exec-4c2e08b7bb3f40dd8feec11b2469a658`（T01-14，全原子预测复合物 517 残基、CPU 4 线程、5000 步、`sample_every=100`→50 帧）：
  2026-11-27T13:33:00Z 提交，`operon_validate` readiness `ready`；运行 53 分钟仍未进入采样输出（`percent=0`），于
  2026-11-27T14:26:48Z 被主控取消（`status=cancelled`，worker exit -9，原文 `StepError: Run cancelled by user`，无 artifact）。
  原因是双精度 + `NoCutoff` + 显式氢的 CPU 单步代价过高（约 4 核满载 3.3 CPU·小时仍未完成 5000 步）。
- `exec-17ed4ac37b5f4c82a528e83a5da8659c`（T01-14b，同一全原子复合物、CPU **16 线程**、钉在 Slurm 节点 `node80`、5000 步 → 50 帧）：
  2026-11-27T15:08:56Z 排队（`job_queued cpu_threads 16`）、`worker_spawned pid 482`，ssh 实测 `operon.env_worker`（openmm81 环境）
  在失败前持续 **1505–1557% CPU**（约 15.5 核）——不是卡死，而是算不完；61 分钟后失败，远端 console 原文：
  `src.core.errors.errors.StepError: environment bridge timed out after 3660s` /
  `srun: error: node80: task 0: Exited with exit code 1` /
  `[Operon launcher] Worker exit code 1 (0x00000001); status=failed tree_exited=True`，无任何 artifact。
  该超时在算子参数里**无法调整**（`structure_openmm_md_stability` 的参数表没有 `timeout_seconds`），且运行中无进度输出（见 D16）。

因此 `figures/fig4_md.png` **不含任何 RMSD/Rg 曲线**（不预填、不外推），改用真实算子产物的灵活性代理：
左图为 s5 复合物折叠（job `exec-f51eef9c4c684da9b9f350b28e3938f3`）的逐残基 pLDDT（chain A 1–58 / chain B 59–517，
标注 50/70 门限），右图为同一 pLDDT 的分布直方图（40.4% 残基 ≥ 70）。图上明确标注
"NO MD trajectory (node80 bridge timeout 3660 s)" 与总标题 "MD not produced: five attempts failed"。
MD 不在 route 的 10 步线路内，属补充证据；若后续给到 `t01_md_fold` CSV，`analysis/plot_fig4.py` 可直接画出 RMSD/Rg 双栏替换本图与本段。

## 4. 指标与门槛自查（acceptance.md / route.metrics）

| 指标 / 门槛 | 数值与结论 | 来源 job |
|---|---|---|
| design_count == 4 | ✅ 4（design_0..3.pdb） | `exec-27980eb31c28448f809b024a9a86971b` |
| plddt_median ≥ 60.0 | ❌ **52.50**（复合物折叠 517 残基，mean 55.82；门限 60.0 不通过）。单链对照 86.91 不计为本指标 | `exec-f51eef9c4c684da9b9f350b28e3938f3` |
| interface_distance ≤ 6.0 Å | ⚠️ **0.4559 Å**（s5b 对复合物折叠计算；数值 ≤ 6.0 但为跨链重原子重叠，物理上不代表真实界面，见 §3.3b） | `exec-f51eef9c4c684da9b9f350b28e3938f3` |
| complex_interface_distance ≤ 6.0 Å | ✅ **2.7906 Å**（s6 双输入：reference complex + designs 栈；算子字段 `complex_interface_min_distance_angstrom`） | `exec-5ba66922c12348b7832f9d325d279b39` |
| instability < 45.0 | ✅ 33.12 | `exec-e4cd9f6ab15947deaae0d80895f86e89`、`exec-a84c5ce4362d4f6b96493da065291fe3` |
| ≥4 条设计序列熵 > 2.5 bit | ✅ 7/8 | `exec-806ada371f8343a1aeaa807ba1120a3e`（序列）+ 本地熵计算 |
| ≥2 条设计最小距离 < 6 Å | ✅ 4/4（算子给出 d0 = 3.50 Å；其余 3 条为本地复核 2.72/4.31/4.16 Å） | `exec-e4cd9f6ab15947deaae0d80895f86e89` |
| ≥1 个折叠 pLDDT ≥ 70 | ❌ 复合物折叠 pLDDT median 52.50、mean 55.82（max 98.56 是单残基峰）；批次-1 单链 median 86.91 不是复合物 | `exec-f51eef9c4c684da9b9f350b28e3938f3` |
| 4 图 / 2 表 / report / papers | ✅ 5 图（fig1–3 真实数据、fig4 为灵活性代理并标注"MD 五次尝试均未产出"、fig5 复合物折叠）、3 表、本报告、`papers/T01-IL7Ra-minibinder.md` | — |

## 5. 可复现缺陷（提交主控）

| # | 算子 / 读者 | 步骤 | 现象（原始错误，一字未改） | job id |
|---|---|---|---|---|
| D1 | `protein_instability` | route s7（首次） | `protein_instability input 1 (sequences) contract: 需要维度 sequence; 需要维度 position; 缺少 info.representation; 缺少 info.alphabet` | `exec-27980eb31c28448f809b024a9a86971b` |
| D2 | `minibinder_interface` | route s6 | `这个输入端口已有连线。`（route 给两个输入，算子 `inputs_arity=1`；参数实际名 `binder_chains`，route 写 `binder_chain`） | `exec-00bce67270874891bc3dfc3578ef1139`（单输入替代执行） |
| D3 | `export_results` | route s8 | `这个输入端口已有连线。`（route 给三个输入，算子 `inputs_arity=1`） | `exec-27980eb31c28448f809b024a9a86971b` |
| D4 | `structure_openmm_md_stability` | MD | `OpenMM platform 'CUDA' is not available; found ['CPU', 'OpenCL', 'Reference']` | `exec-53a49f95897042148803842d741f53fd` |
| D5 | `sequence_stats` | 尝试算熵 | `sequence_stats: GC requires dna/rna, got alphabet='protein'`（protein 序列被拒，改用本地脚本） | `exec-92f1d0aa6db04c919a77b95be0b84c9f` |
| D6 | `structure_extract_chain` | route s2 | `params: Additional properties are not allowed ('chain' was unexpected)`（实现读 `params["chains"]`） | `exec-27980eb31c28448f809b024a9a86971b` |
| D7 | `colabfold_predict` | route s5 | `params: Additional properties are not allowed ('model_type', 'partner_fasta' were unexpected)`（request_id `T01-s5-complex-fold-1`）。**同一 build 内自相矛盾**：`operon_operator_describe` 与安装目录 `library/seed/.../colabfold_predict.ColabfoldPredictStep.parameters.json` 都含这两个键，提交时却被拒；对同一图 `operon_validate` 两次返回 `Error: Request timed out` | 无（提交被拒，未产生 job） |
| D8 | 本地执行环境 | 本地跑 s7/props | `isolated environment 'core' is not installed; configure OPERON_ENV_CORE with its Python executable or use Linux server environment repair (docs/agent_environment_repair.md)`（导致所有算子只能走远端） | 无（未提交） |
| D9 | `structure_extract_chain` | route s2（新库复跑） | `AssertionError: ('B', 21) is not in pdb file!`（RFdiffusion 报错）。原因是 registry 把 `chains` 的默认值 `"A"` 自动填进执行参数，别名参数 `chain:"B"` 永远不被读取：job 报告参数为 `{"chains":"A","chain":"B"}`，抽出的却是 A 链（866 atoms，批次-1 的 B 链为 772 atoms），于是 contigs `B21-213` 找不到 B:21 | `exec-15fca22a088b4cafacd0d818bb741919` |
| D10 | `minibinder_interface` / `export_results` / 图编译器 | route s5b / s6 / s8 | ① `minibinder_interface需要 2 个输入，请连接全部端口。`（新库把 arity 提到 2，但编译器要求**所有端口都连线**，于是 route s5b 的“单输入界面计算”这种用法被硬性禁止，与算子内部 `_run_single` 分支、文档 “Input count: 1” 自相矛盾）② `export_results` 的 `inputs_arity="*"` 节点必须显式给 `input_count`，否则第二个端口报 `连线端口不存在。` | 无（校验期被拒，未产生 job） |
| D11 | 本地服务（算子解析） | 重建窗口内的任意提交 | `selected environment is unavailable. 本机: <operator> pinned implementation is unavailable`（同一句对 `structure_extract_chain`、`protein_instability` 都出现，最小图即可复现；与 `operon_operator_describe` 同时可用、generation 已更新的状态并存，属重建/重装窗口内的本地库解析失败） | 无（提交被拒，未产生 job） |
| D12 | `minibinder_interface` | route s6（双输入，参考复合物来自 MmcifReader） | `minibinder_interface: binder_chains not found in structure: ['B']; available chains: ['0', '1', '2', '3', '4', '5', '6']` —— `3DI3.cif` 实有 7 条链（A 866 / B 1536 / C 28 / D 28 / E 27 / F 4 / G 11），MmcifReader 把 `label_asym_id` 编码成整数并把 encoder 记在别名键下；`_protein_common.decode_column` 只按列名严格查 `info['encoders'][field_dim][name]`，查不到就原样返回整数码，而同一输入的 `structure_extract_chain` 走 `structure_convert_format.decoded_columns`（带 chain/label_asym_id/auth_asym_id 别名）能正确拿到 `B` | `exec-ce7a40fd05de4a219840ef07ea75e57f` |
| D13 | `colabfold_predict` | route s5（T01-11b） | `colabfold_predict: the predictor produced no rank-001 structure under /tmp/operon_colabfold_1jwbqb48/out` —— `subprocess.run` 的 `returncode=0`（错误串里没有 `failed with exit code N: <stderr tail>` 那半句），算子走 `rank_pdb()` 返回空的分支后**不附带任何 colabfold 自身输出**（`colabfold_predict.py:325-332`），使用者无法判断是 MSA 失败、显存不足还是参数不兼容 | `exec-6087b01bfbbf4819bc543978319a92aa` |
| D14 | route s4 `proteinmpnn_design` 缺 `chains` | route s4 | 参数未给 `chains`，算子默认 `""` 的语义是"设计全部链"，于是 s4 产出 251-mer（58 aa binder + 193 aa 靶标一起重设计）；s5 再拼 `partner_fasta`（459 aa）得到 711 残基的 `251:459` 输入，两次折叠都以 `colabfold_predict: the predictor produced no rank-001 structure under /tmp/operon_colabfold_p4vq8vev/out` 结束。批次-1 的 8 条序列是 58-mer，是因为当时的图里显式传了 `chains:"A"`。**定稿（lead）：按设计意图取 A 链**（`chains:"A"`，与 T02 口径一致），得 58 aa binder，s5 才是 `58:459` 的复合物折叠 | `exec-42d6b743bbd640e88ea4718eb63db4d8` |
| D15 | `colabfold_predict` 失败路径清理 | route s5 | 失败时算子删除整个 `/tmp/operon_colabfold_<id>/`，colabfold 自己写的 `out/log.txt`（正常含 `Sleeping for Ns. Reason: RUNNING/PENDING`、`Setting max_seq=...`、`Query 1/1: query (length N)`）随目录一起消失，no-rank-001 事后无法定位；同一时段其它任务的残留目录 `operon_colabfold_c0_7xa8v` / `zm4a46nv` 证明 `log.txt` 本应存在 | `exec-42d6b743bbd640e88ea4718eb63db4d8` |
| D16 | `structure_openmm_md_stability` | MD（补充证据） | `src.core.errors.errors.StepError: environment bridge timed out after 3660s`（随后 `srun: error: node80: task 0: Exited with exit code 1`、`[Operon launcher] Worker exit code 1 (0x00000001); status=failed tree_exited=True`）。两个可用性问题：①bridge 超时 **3660 s 写死在引擎里**，算子参数表没有 `timeout_seconds`，用户无法为 517 残基全原子体系延长；②运行中 **没有任何进度输出**（console 只有 launcher 3 行，直到失败才一次性 dump），61 分钟内无法判断是"慢"还是"卡"，也无法据此决定是否取消。实测进程在失败前持续 1505–1557% CPU，即确实在算而非死锁 | `exec-17ed4ac37b5f4c82a528e83a5da8659c` |

### 缺陷归因（提交主控）

- D2/D3 同一根因：算子端口 `inputs_arity=1`，而 route 按"多输入一步"设计；导出器只收一个输入使"一步导出多形态"不可能。
- D7 根因（lead 定位）：本地库在 17:26 更新（`colabfold_predict` 新增 `partner_fasta`/`model_type`），而远端服务加载的仍是旧 declaration，
  校验在远端做，于是"描述里有、提交时没有"。这是 declaration 版本不一致的产品缺陷，不是图的问题。
- D1 根因：`proteinmpnn_design` 输出 form 为 `[design, statistic]`，下游需要 `sequence_codes` 序列表；库内缺一个 form 适配层，
  用户只能自建 `export_results → FastaReader` 桥（本报告采用，8 条序列完整落盘）。
- D9 根因：schema 里 `chains` 带默认值 `"A"`、`chain` 默认值为空串，编译器先把默认值物化进 params，算子再按 `chains or chain` 取链，
  于是 route 写的单数 `chain:"B"` 在任何图上都失效。等值 canonical 键 `chains:"B"` 可以工作（与批次-1 成功跑法完全一致），
  但这是“参数别名被自身默认值吞掉”的产品缺陷。
- D10 根因：图编译器对非 `"*"` arity 的算子强制 `len(incoming) == arity`，取消了算子实现里保留的单输入兼容分支；
  对 `"*"` arity 的算子又把端口数绑定在 `input_count` 上而不从连线推断，两种语义都不符合“按连线数决定输入”的直觉。
- D11 根因：本地库重建期间 registry 指向的 pinned implementation 未能解析（服务未重启或安装包未重建完成），
  表现为 describe 正常、提交/校验失败；对使用者只能等待重建完成。
- D12 根因：`decode_column` 的 encoder 查找以**列名**为键，而 structure reader 的 `labels` 用别名落列（`label_asym_id` 落成 `chain`），encoder 仍留在原别名键下，于是编码值没被反转。补丁方向：按**同一列位置**在 `labels` 里找带 encoder 的别名键回退（lead 已提交该最小改动，等待远端第四次重装生效）。
- D13 根因：`predict()` 只在 `returncode != 0` 时把 stderr 尾部拼进错误；`returncode == 0` 但没有 rank-001 产物时抛出的异常不含 colabfold 的 stdout / stderr / `out/log.txt`，属"错误信息丢失"的产品缺陷（本轮命中两次，两次 job 都无法从错误串本身定位）。
- D14 根因：属于 route 写作层面的缺失——`proteinmpnn_design` 的默认 `chains=""` 语义是"设计全部链"，与 route s3「只在靶标 B 链上设计 58 aa binder」的意图不符；本轮按 lead 定稿显式传 `chains:"A"`，并在 `tables/t01_route_vs_actual.csv` 与 `coverage.json` 中记录该偏差（值取自设计意图，未改 route.json）。
- D15 根因：失败路径统一 `shutil.rmtree` 工作目录，未保留 `out/log.txt`；本地库已改为在 no-rank 时读取并附加 `out/log.txt` 尾部（`:333-340`），待远端重装后生效。

## 6. 局限

- 复合物折叠（s5/s5b）只折了 1 条序列（route `sequence_index=1`、`num_models=1`）：pLDDT 中位 **52.50**、pTM 0.44、ipTM 0.43，
  低于 acceptance §4 的 pLDDT ≥ 70 门槛（原因见 §3.3：IL-7Ra 的 C 端 267 残基尾段无固定结构，拖低整体中位；仅 1–192 结构域
  median 88.8）。其余 7 条候选序列未单独折叠。
- `minibinder_interface` 不输出**界面埋面积**：acceptance §1 步骤 6/7 要求"接触数、最小原子间距、界面埋面积"三列，算子只有
  `contact_count` 与 `min_distance` 两列（artifact `[N, 2]`）；我没有用本地 SASA 计算顶替（属"本地近似"），此列记为缺口。
- s8 导出数量与 acceptance §1 步骤 10 的期望不一致（4 设计 PDB / 1 FASTA / 1 折叠 PDB vs 4 / 4 / 8），原因在 route 自身的
  批次级 `proteinmpnn_design` 与单次 `colabfold_predict`，见 §3.5b；没有为了凑数重复折叠或伪造文件。
- route `known_gaps` 原文抄录：*"已知缺口：复合物折叠的两条链 MSA 由 ColabFold 服务端 MMseqs2（`msa_host`）分别生成；库内还没有把两条 AF2 原生 a3m（jackhmmer/hhblits）注入 colabfold_batch 的算子，所以复合物折叠不是 AF2 原生 MSA。单链折叠可用 `alphafold2_msa_search` 产出 a3m。"*
- 4 个设计的 Rg / 端到端 / 逐设计最小距离由本地脚本从算子导出的 PDB 计算，属"读产物做后处理"，不是算子直出；界面距离已用算子 CSV 复核 d0 = 3.50 Å。
- instability 与熵基于 58 aa 短序列，绝对阈值解释力有限；复合物折叠的界面 0.4559 Å 是重原子重叠（§3.3b），形式通过但物理无意义。
- MD 无轨迹：CPU 重跑 `exec-292fb2663b584601886f9084294b729b` 在 0% 处被取消（10:12:43Z），CUDA 与 OpenCL 两次分别因平台缺失和 0% 停滞失败（§3.6 列明）；T01-14（`exec-4c2e08b7bb3f40dd8feec11b2469a658`，全原子/5000 步/CPU）运行 53 分钟无采样输出，于 14:26:48Z 被主控取消（`StepError: Run cancelled by user`，无 artifact）。
  因此 `figures/fig4_md.png` 用逐残基 pLDDT 作灵活性代理并标注 "NO MD trajectory"，**没有任何 RMSD/Rg 数值**；MD 不在 route 10 步线路内，属补充证据。
- MD 五次尝试全无轨迹，最后一次（`exec-17ed4ac37b5f4c82a528e83a5da8659c`，node80、16 线程）是 `environment bridge timed out after 3660s`：算子不暴露 `timeout_seconds`，运行中也没有进度输出（D16），517 残基全原子复合物在共享节点上 61 分钟仍算不完 5000 步。

## 7. 文件索引

- 图：`figures/fig1_design_geometry.png`、`fig2_sequence_complexity.png`、`fig3_plddt_interface.png`、`fig4_md.png`（灵活性代理；MD 五次尝试均未产出轨迹）、`fig5_complex_fold.png`（复合物折叠 s5 + s5b 界面）
- 表：`tables/t01_candidates.csv`（8 条序列 × 25 列；`plddt_singlechain_reference` 列是批次-1 单链参考、`plddt_note` 注明不是逐候选值）、`tables/t01_route_vs_actual.csv`（12 行缺陷对照：参数别名/缺 chains/两输入/三输入/序列桥接/MD bridge 超时 + 坐标坍缩/MPNN 退化/单序列 vs MSA）、`tables/t01_complex_fold.csv`（按链切分的 pLDDT/pTM/ipTM、s5b 与 s6 界面统计）
- 算子导出：`results/qc/t01_instability8.csv`、`t01_instability_route_s7.csv`、`t01_interface_d0.csv`、`t01_properties_route_props.csv`、`results/qc/t01_15_complex_interface.npy`（s5b 界面 `[contact_count, min_distance]` 矩阵）、`results/native/**`
- 账本：`coverage.json`（executed / blocked）、`logs/jobs.jsonl`
- 分析脚本：`analysis/analyze.py`（fig1–fig3）、`analysis/plot_fig4.py`（MD CSV → RMSD/Rg 双栏，待轨迹）、fig4 现状由 pLDDT 脚本生成（同目录）
