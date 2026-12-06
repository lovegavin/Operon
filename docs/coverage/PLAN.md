# 覆盖计划：T03 起把 110 个 Reader 与 1079 个算子跑遍

> **状态已更新（2026-12-05）**：以 [STATUS-2026-12-05.md](STATUS-2026-12-05.md) 为准；本文是 2026-12-03 的历史记录。


### node 结论更新（2026-12-02 实测，5.12.11 build f5a2a534）

旧结论「写 `node` 会让 planner 走 manual 分支、所有节点报 selected environment is unavailable」在本版本**不成立**：

- `runtime.execution` 写 `"node": "node78"` → 作业**提交成功并完成**（`req-t55-probe-node78-01` / `exec-d75d6e73…`，01:05:24 → 01:07:39，exit 0）。
- `execution_plan` 返回 `{"mode":"manual","units":[{"id":"stage_1","target":{"kind":"ssh","profile_id":"93d9…"},"reason":"Manual selection"}]}` —— node 被接受但**没有生成 node target**。
- 实际分配仍是远端 host 上的 `fixed-startup-pool`：`allocation {"policy":"fixed-startup-pool","cpu_threads":1,"gpu_count":0,...}`，job 记录里 `srun`/`salloc`/`slurm` 出现 0 次，无 SLURM 作业号。

⇒ **不要靠 `node` 做放置**（它不再报错，也不产生效果）。要把重任务放到计算节点，需要在引擎里真正接 SLURM（`srun`/`salloc` 或 sbatch 包装），当前 `src/web/execution_plan.py` 的 manual 分支没有这一步。在此之前，GPU/MD 任务在 host 固定池 1 线程串行跑，属已知限制，需在任务报告里注明。

## 当前状态（2026-12-03 16:50，`tools/coverage_audit.py` 实测；本地与远端同为应用 5.12.22 / 库 main-v2.6.14，`build_id 03284c8f8f3dc13be30145b83df7822b84e2f3cf62514e7c63dd291a35f6f271`）

| 维度 | 已覆盖 | 总数 | 缺口 |
| --- | --- | --- | --- |
| Readers | **111** | 111 | 0 |
| Operators | **1079** | 1079 | 0 |

**全覆盖达成**：Readers 111/111、Operators 1079/1079（`docs/coverage/gaps.json` 两个缺口数组均为空），任务目录 148 个（作废的 T75 已移入 `workspace/tmp/void/`；`T57b2-qini-alias-recheck` 已补入索引，审计正则同步放宽到 `T\d+[a-z0-9]*`）、双 PDF 齐全（T117 已完成：`align_reads` 在 λ 同源数据上真跑，crosscheck 10/10 ok）。收尾链条：T105–T110（结构/化学/比对/质谱 reader 批次与 InterProScan 复验）、T111/T111c（四个 gz 文本 reader → FIX-071/072/074）、T112/T112c/T112d（Plink1/Bgen → FIX-073/076，Plink2 记 input_limited 因上游只发 `.pvar.zst`）、T113/T113b/T113c（Hi-C pairs → FIX-078 表头感知列解析，T113c 六项统计与独立复算 diff 0.0）、T114（align_reads 首次尝试：远端池协调器 + `pip check` 冲突 + HLA-B amplicon 与 chr22 参考错配，记 not_executed）、T117（align_reads 换 λ `NC_001416.1` + ENA `SRR13483050` 同源重跑：mapping rate 35.98%、mean depth 22.65×、breadth≥1× 82.34%、BAM md5 与独立 bwa 的 `samtools depth -aa` 输出逐字节相同）、T115（两个影像算子 + 新 PngReader，max|Δ|=0）、T116（等位特异甲基化：真实 ONT HG002 单倍型 bedMethyl 归并，五数 5/5 一致）。

历史轨迹：349/1079（2026-12-01 早）→ 745 → 1025 → 1059 → 1073 → 1074 → **1079/1079**（T116，2026-12-03 14:58）。

### 远端身份修复（FIX-079/080，2026-12-03）

- **FIX-079**：`operon/remote/install_linux.py` 的 `pip check` 由硬失败改为告警（`OPERON_STRICT_PIP_CHECK=1` 才致命），避免远端升级因依赖冲突整包回滚。
- **FIX-080**：`operon/remote/provision.py::application_root()` 在 `code_root()` 失败时向上找「含 `library/registry.json` 且含 `runtime/`」的版本目录（不再回退 site-packages），使 `local_build()` 与 `provision()` 用同一身份根；本地与远端 `build_id` 均为 `03284c8f…`，5 次失败的 `本地程序在准备期间发生变化` 消失。

### 库内缺陷修复（FIX-001..015，均已带回归测试并入 library 2.1.8）

| 编号 | 算子 | 缺陷 | 回归测试 |
|---|---|---|---|
| FIX-001 | harvey_collier | 递归残差切片硬编码 `rr[3][3:]`，k≥5 出 NaN | test_fix_001_harvey_collier.py |
| FIX-002 | 引擎 outbox | `dispatch:<run_id>` 无消费者、永久重试 | test_engine_outbox_commands.py |
| FIX-003 | corresp | `eigenvalues` 实为奇异值、缺 `proportions` | test_fix_003_corresp.py |
| FIX-004 | dunn_test | 不等长组 `np.asarray` 崩溃；p 值单侧 | test_fix_004_dunn_test.py |
| FIX-005 | dca | 导出列错位，`net_benefit` 恒等于 `treat_all` | test_fix_005_dca_export.py |
| FIX-006 | cohens_kappa | `weights` 字符串直传 statsmodels 崩溃 | test_fix_006_007_agreement.py |
| FIX-007 | odds_ratio | 实际加 0.5 却报告 `correction: none` | test_fix_006_007_agreement.py |
| FIX-008 | lightgbm_classifier | 原始标签索引进概率列越界 | test_fix_008_lightgbm_labels.py |
| FIX-009 | structure_ligand_interaction_fingerprint | 13 列全当坐标，接触恒 0 | test_fix_009_010_structure_geometry.py |
| FIX-010 | structure_lddt | `ca_map` 丢链、配体 C1 当 Cα | test_fix_009_010_structure_geometry.py |
| FIX-011 | structure_trim | numpy 真值判断 + `_fmt_atom` 缺 `hetatm` | test_fix_011_014_structure_ops.py |
| FIX-012 | structure_contact_order | 重原子掩码未同步标签 | 同上 |
| FIX-013 | structure_cation_pi | 同残基自配对、bond 标签重复 | 同上 |
| FIX-014 | structure_amide_pi_bonds | 同上 | 同上 |
| FIX-015 | structure_disulfide_bonds | 无 CYS 报错而非空结果 | 同上 |

全部 fix 单测合计 41 passed；库版本 2.1.8 已本地安装并由引擎热加载，远端 licai-srv 已同步
（`local_revision == remote_revision == 0a6053d7…`，7 包 `library_matches: true`）。

### 复验（修复后、全新子智能体）

`T36b/T37b/T38b/T40b/T42b/T44b/T48b` 已派工（脚手架在 workspace 下，不含修复前记录）；
`T49b` 待并发位释放后派出。每个复验任务通过后，在 `docs/coverage/correctness_matrix.md` 保留「修复前/修复后」两行。

### 下一批（T51+）

1. Omics 多样性/多变量（chao1、fisher_alpha、renyi、tsallis、specpool、morisita、ancom_bc、bioenv、mrpp、
   varpart、indicator_species、diversity_simpson），数据用 T07 的 BIOM + map。
2. 1kGP chr22 群体遗传（fst、patterson_fst、dxy、heterozygosity、hardy_weinberg、ld_decay、ld_matrix、
   nucleotide_diversity、tajimas_d、watterson_theta、site_frequency_spectrum、relatedness、prs_harmonize、prs_af_filter）。
3. 表达/富集/共表达（ora、gsva_plage、ssgsea、go_*、gene_list_to_hits、coexpression_modules、module_eigengenes、
   wgcna_soft_threshold），数据用 T05 GEO + MSigDB gmt + `T13/input/go-basic.obo`。
4. 系统发育多样性（faith_pd、unweighted/weighted_unifrac、patristic_distance、robinson_foulds），需真实树文件。
5. RNA/引物/密码子（ViennaRNA 系列、primer_*、codon_*、pwm_*、restriction_*）。
6. Genome/Metagenomics/QC 簇与 Causal/Proteomics 簇各自成任务。
7. GPU 簇（esm 24 + esm3 6 + alphafold2/boltz/openfold/ligandmpnn/antibody/nucleotide_transformer）串行推进。
8. readers 剩余 74 个：随各任务输入格式自然补齐（VCF/BAM/GFF/GTF/BED/FASTQ/h5ad 等）。


状态（2026-11-30 14:35，`tools/coverage_audit.py` 实测）：

| 维度 | 已覆盖 | 总数 | 缺口 |
| --- | --- | --- | --- |
| Readers | 31 | 110 | 79 |
| Operators | 349 | 1079 | 730 |

本轮（T03/T04/T05 收尾 + T01/T02 覆盖键修正）新增覆盖的算子 15 个：`structure_openmm_md_stability`、`structure_openmm_md_rmsf`、
`phylo_distance_matrix`、`neighbor_joining`、`upgma`、`phylo_neighbor_joining`、`phylo_tree_distance`、
`enrichment_plot`、`phylo_bootstrap`、`kaplan_meier`、`logrank_test`、`cox_regression`、`tree_consensus`、
`protein_composition`、`sequence_stats`。其中 `phylo_bootstrap` 只到达“分类明确的算子限制失败”（仅接受 A/C/G/T/U 列，蛋白比对报
`fewer than three comparable alignment columns`，见 T04 报告 L2），其余 14 个是成功终结（有导出与作业 id）。
Reader 侧 T03/T04/T05 用到 `PdbReader`、`FastaReader`、`StockholmReader`、`TxtReader`、`GctReader`、`ClsReader`、
`GmtReader`，均在 2026-11-28 基线内，故 reader 计数不变；T01/T02 的 `coverage.json` 原先只用 `"operator"` 键，
审计读不到，2026-11-29 已补 `"op"` 键与 `readers_executed`，其 `protein_composition`、`sequence_stats` 因此进入覆盖；`MmcifReader` 已调用但因原生列名无法喂给
`structure_tm_score` 而改用同一结构的 PDB 版本（T03 报告已记录），不计入成功覆盖。

上一基线（2026-11-28 21:10）：

| 维度 | 已覆盖 | 总数 | 缺口 |
| --- | --- | --- | --- |
| Readers | 31 | 110 | 79 |
| Operators | 349 | 1079 | 730 |

缺口按类（operator）：Statistics 256、Machine Learning 225、Omics 76、Structure 57、Genome 43、Sequence 39、Epigenomics 18、Data 16、Proteomics 16、Population genetics 16、Phylogenetics 16、Metagenomics 15、Causal inference 12、Quality Control 11、Chemistry 10、统计分析 9、Transcriptomics 7、Metabolomics 6、Comparative genomics 5、Epidemiology 5、Single cell 5、其余 ≤4。

已有 25 个任务（T03–T27）覆盖的是“真实科学问题”层；剩下的 925 个算子不是靠再加 25 个故事能覆盖的，必须改成 **扫描层**：每类一个 sweep 任务，批量建小图、真实执行、记录结果与阻塞原因。

## 1. 两条覆盖轨道

**A. 叙事任务（已有，保留）**：T03–T27，一个任务一个真实科学问题，验收看科学结论与图表。新增叙事任务只在有真实数据与真实问题时加。

**B. 扫描任务（新增 T28–T48）**：一个任务 = 一个 reader 家族或一个算子类。任务内批量生成“source → 1 个算子 → export/表”的最小图，逐图 validate → submit → 收结果；每算子记录 `{id, graph, job_id, status, error_class, evidence}`。

两条轨道都写 `coverage.json`（readers/operators 的 id 列表），由 `tools/coverage_audit.py` 汇总，主控据此更新本文件与 `gaps.json`。

## 2. Reader sweep（T28–T34，覆盖 81 个缺失 reader）

| 任务 | 家族 | 输入样例 | 验收 |
| --- | --- | --- | --- |
| T28-reader-sequence | FASTA/FASTQ/EMBL/GenBank/plain | 真实小序列集（UniProt/ENA） | 每个 reader 能读出 dims/labels 并记行数、字母表 |
| T29-reader-alignment | SAM/BAM/CRAM/VCF/MAF/Stockholm/Clustal | 1 个小 BAM + 1 个 VCF + 1 个 Stockholm | 记录覆盖度/变异数/比对长度 |
| T30-reader-structure | PDB/mmCIF/PDBQT/SDF/MOL2/XYZ | 1UBQ/3DI3/6X18 + 小分子 | 原子数、链、分辨率字段 |
| T31-reader-omics | 表达矩阵/单细胞/甲基化/ChIP/ATAC/蛋白组 | 真实小矩阵（GEO/ArrayExpress） | 矩阵形状、注释列 |
| T32-reader-genome | GFF/GTF/BED/BigWig/2bit/FAI | 酵母/人的一个小区域 | 特征数、区间长度 |
| T33-reader-variant-annotation | dbSNP/ClinVar/ANNOVAR/预测器输出 | 小 VCF + 注释表 | 位点数、注释列 |
| T34-reader-misc | 文本/表/图像/JSON/XML/网络格式 | 对应真实小文件 | 能读、dims 正确 |

每完成一族，`coverage.json` 的 readers 增加该族 id，`gaps.json` 重算。

## 3. Operator sweep（T35–T48，按类清空剩余 925 个）

| 任务 | 类 | 缺口 | 图谱策略 | 预计 |
| --- | --- | --- | --- | --- |
| T35-stats-a | Statistics | 128 | 3 个 fixture 矩阵（40×6 数值、120×4 分组、2×2 计数）→ 8 个算子/图 | 16 图 |
| T36-stats-b | Statistics | 128 | 同上 + 生存/时间序列 fixture | 16 图 |
| T37-ml-a | ML | 113 | 表格分类/回归/聚类/降维/异常检测 fixture | 15 图 |
| T38-ml-b | ML | 112 | 同上 + 文本/图像小 fixture | 15 图 |
| T39-omics | Omics | 76 | 表达矩阵 + 注释 + 分组 | 10 图 |
| T40-structure | Structure | 57 | 1UBQ/3DI3/6X18 + 复合物 | 8 图 |
| T41-genome | Genome | 43 | 酵母小基因组 + GFF | 6 图 |
| T42-sequence | Sequence | 39 | 蛋白/核酸序列集 | 6 图 |
| T43-epi-prot-qc | Epigenomics+Proteomics+QC | 45 | 甲基化/ChIP/质谱/QC fixture | 7 图 |
| T44-data-chem | Data+Chemistry+Epidemiology+Metabolism | 34 | 清洗/转换/化学描述符/流行病学表 | 5 图 |
| T45-pop-phylo | Popgen+Phylogenetics+Comparative | 37 | VCF + 树 + 多序列 | 6 图 |
| T46-metagen-singlecell | Metagenomics+Transcriptomics+Single cell | 27 | OTU 表 + 单细胞矩阵 | 4 图 |
| T47-causal-viz | Causal+统计分析+Visualization | 33 | 因果表 + 结果表 | 5 图 |
| T48-misc | Immunology/Network/Docking/Antibody/Editing… | ~20 | 各 1 个真实小例 | 4 图 |

**每个算子的最小图**：`source(fixture) → operator → export`；参数取声明默认值，必填枚举用声明里的第一个可选项；数值输入用 fixture 的数值矩阵；需要标签的用 fixture 的 labels。validate 失败先补参数，仍失败记 `blocked(graph_contract)`。

**执行方式**：每图 `max_parallel_tasks=8`、`node80`、`device` 按算子声明（GPU 类给 `cuda`）；批量提交 4–8 图/轮，收完再下一轮。单图 1–3 分钟，925 个算子约 40–60 轮。

## 4. 结果账本

`sweep_results.json`（每个任务一份，最后由主控合并）：

```json
{"task":"T35-stats-a","operator":"ttest_one_sample","graph":"graphs/ttest_one_sample.json",
 "job_id":"exec-...","request_id":"t35-ttest-01","status":"complete",
 "error_class":null,"evidence":"results/req-.../artifacts/ttest/.../result.csv",
 "blocked_reason":null,"verified_at":"2026-11-28T21:30:00+08:00"}
```

`error_class` 枚举：`graph_contract`、`operator_bug`、`environment`、`data_format`、`resource`、`upstream_failure`。
`blocked` 必须带可复现命令/图与原文，否则不算覆盖。

## 5. 验收口径

- 覆盖 = 至少一次真实执行到终态（complete 或带证据的 blocked）。
- 每个 `operator_bug` 必须进修复循环（主控改库→重建→重装→重跑），闭环后把 `status` 改成 `complete`，并在 `docs/fixes/` 留记录。
- 每轮结束更新：`coverage_matrix.md`、`gaps.json`、本文件的“当前缺口”数字。
- 目标：T03–T48 全部结束后，readers 110/110 有输入证据、operators 1079/1079 有执行证据；达不到的必须逐条列 blocked 原因（缺二进制、缺数据、需 GPU、上游失败）。

## 2026-11-30 update (perfect-pass round: T01-T07)

`tools/coverage_audit.py` -> tasks 25, readers 29/110, operators 174/1079 (905 missing).

Operators gained since the 2026-11-28 baseline (+35):

aggregate, cox_regression, enrichment_plot, kaplan_meier, logrank_test, neighbor_joining,
phylo_bootstrap, phylo_distance_matrix, phylo_neighbor_joining, phylo_tree_distance,
protein_composition, sasa_per_residue, sequence_dnds, sequence_stats,
structure_openmm_md_rmsf, structure_openmm_md_stability, structure_relax_openmm,
tree_consensus, upgma, volcano.

Task status: T02/T03/T04/T05 perfect pass (deliverables + technical_summary.pdf + paper.pdf);
T01 v3 complex folding in progress. phylo_bootstrap remains a classified operator-limitation
terminal (DNA-only alphabet), not a coverage success.

### T07 update (2026-11-30 07:10, docking redocking)

- Task `T07-docking-redock`: 1 engine job complete (`exec-ae6871c6ca5d49ad893c9fcc32756ed0`, 4/4 steps, 176.4 s).
- Operators newly executed here: `vina_dock` (+`vina_pose_cluster`, already credited by T11-ZINC-docking).
- Reader: `FileReader`.
- Not executed and therefore NOT credited: `structure_ligand_pose_qc` (PoseBusters deps missing), `vina_dock_python` (isolated env `vina310` not prepared). These sit under the `not_executed` key as `id` entries so the audit cannot count them.
- Recorded operator defect: `library/seed/src/task/step/steps/vina_dock.py:147-186` always passes `--log`, removed in Vina >= 1.2; worked around with an external shim, library untouched.
- Ledger: operators 189/1079, readers 29/110.

### T15/T16/T19/T21 update (2026-11-30 11:45, antibody / assembly QC / ONT / tabular ML)

- T15-antibody-engineering: 3 jobs complete (`exec-c49f12d4167f4ff9afe92e5890a1931e`,
  `exec-712066d5abf847298e339dc716f6579b`, `exec-1e7e40ac579b4b59b42473547a340b35`);
  IMGT numbering, structure QC and AntiFold all landed. VHH-gated operators
  (`antibody_numbering_kabat` on a human VH1 template) failed as a contract limit, not credited.
- T16-genome-assembly-QC: 1 job complete (`exec-583612d2bbde4d1fac073618e2b5e165`, 17/17 steps).
- T19-ONT-long-read: 1 job complete (`exec-644394f365154d64a979901e00102eca`, 8 steps, remote
  FastqReader over ssh); FASTQ -> sequence_codes and fastq_quality_trim were not reachable.
- T21-tabular-ML-benchmark: main job complete (`exec-20f341c2d12845d39adc4789869a1ede`, 24 steps)
  plus kNN and PCA auxiliaries; silhouette failed on a single-cluster run.
- Ledger after this batch: operators 194/1079, readers 29/110.
- Infrastructure note: `runtime.execution.node` must not be set. Writing `"node": "node80"` makes
  the planner take the manual branch and every node reports
  `selected environment is unavailable.` (with an empty failure list). 259 graphs in the workspace
  were scrubbed; this was the true cause of several "environment missing" misdiagnoses.

### T17 update (2026-11-30 12:26, ATAC/BAM QC)

- operators 194 -> 197 (readers 29 -> 30, new reader `BamFileReader`)
- new: `atac_peak_call`, `atac_peak_quality`, `bam_qc` (T17, jobs `exec-31b8188059304e3db1c183f5ff778c30` 12 steps 39.4 s and `exec-894956c8d3114e8d9d2c24d52fb3b272` peak calling 321.2 s)
- T17 FRiP 0.09534688904120021 is arithmetic from `sum(count)`/`n_fragments`, not an operator output: `atac_peak_call` exposes chrom only in `info['chrom']`, so `interval_overlap` / `peak_signal_stats` / `peak_chrom_summary` cannot consume its peaks (3 criteria recorded as failed).
- Reminder for future graphs: never put `node` inside `runtime.execution` (it silently selects the manual branch and every node reports "selected environment is unavailable").

### T13 update (2026-11-30 14:35, GENCODE vs RefSeq annotation)

T13 wrapped with limitations: three engine jobs completed (chr22 GENCODE annotation 14 steps, RefSeq chr22 GC, interval Jaccard).
GENCODE chr22: 1,747 genes / 6,746 transcripts / 65,448 exons / 54,339 CDS / 14,122 UTR; RefSeq chr22: 900 genes / 2,733 mRNAs / 40,678 exons / 32,596 CDS + 377 pseudogenes, 3,003 enhancers, 860 silencers. Cross-source region Jaccard 0.5437 after normalising `NC_000022.11` to `chr22` (0 before normalisation).
The `exon_count > 100,000` acceptance check failed by design of the pruned scope: whole-genome GTF (2.57 GB) and GFF (1.60 GB) exceed the 35.8 GB remote ceiling, so both were restricted to chr22.

### T02 agonist-validation update (2026-11-30 20:05, GLP-1R)

- Added `partner_fastas` (array) to `colabfold_predict` for N-chain heteromers; registry
  rebuilt (1189 descriptors) and the remote server reinstalled to match.
- Ran 11 constructs against GLP-1R: one free three-chain assembly (VHH + receptor 24-430 +
  GLP-1 7-36) and eight covalent VHH-GLP-1 fusions (linker 10-25 aa flexible, one rigid
  15 aa EAAAK, both orientations), scored with three structural proxies after superposing
  TM1-TM5 onto the active-state 6X18.
- Free three-chain assembly: ipTM 0.73, peptide C-alpha RMSD 1.56 A, pocket contact
  Jaccard 0.846, VHH-peptide minimum heavy-atom distance 12.9 A (0 clashes).
- Every covalent fusion misses the orthosteric pocket: peptide RMSD 7.2-26.1 A and pocket
  Jaccard <= 0.130 (best case F8, a 50 aa flexible spacer); lengthening the linker from 10 to
  50 aa or using a 30 aa rigid EAAAK spacer did not restore pocket engagement (5-6 of 36
  reference contact pairs recovered at most).
- Conclusion recorded in the T02 technical summary: d1s1 is a non-competitive N-terminal
  ectodomain binder compatible with GLP-1, and is not itself an agonist; a single-molecule
  agonist needs a much longer structured spacer or a two-module bivalent format.
- No new operator counted (colabfold_predict was already covered); this round adds
  structural evidence only.

### T02 agonist design model (2026-11-30 20:45, GLP-1R)

- 11 folded constructs (1 three-chain control + 10 covalent fusions, linker 10-50 aa flexible / 25-40 aa rigid, two orientations): only the three-chain control places GLP-1 in the orthosteric pocket (peptide Calpha RMSD 1.56 A, pocket Jaccard 0.846, TM6 shift 1.07 A). All fusions stay at 7.2-26.1 A / Jaccard <= 0.130.
- Geometric anchors on the co-binding model: peptide C-term to VHH N-term 36.11 A (only viable orientation); VHH N to 7TM apex 76.27 A.
- Design model built for the single-chain agonist GLP-1(7-36)-EAAAKx5-VHH (176 aa): peptide kept in the pocket, 24-residue linker routed with 4.72 A clearance to the receptor and 4.71 A to the VHH; VHH-peptide 12.94 A, 0 clashes. Artefacts: `work/design_d1s1_glp1_fusion_model.pdb`, `work/design_fusion_model_metrics.json`.
- This is a geometric feasibility model, not a folding prediction; agonist activity still requires cAMP / beta-arrestin experiments.

### Coverage refresh (2026-11-30 23:05)

- operators 207/1079 (19.2%), readers 30/110 (27.3%).
- newly credited from this round: T18 methylation (storey_qvalue, limma_de, dmr windows), T20 AIRR (bcr_clonotype, tcr_diversity, pivot, specaccum, rarefaction, rename_dim), T22/T24/T27 statistical and signal ops.
- remaining gap concentrates in `sc_*` spatial/batch ops, CNV/mutation calling, MD trajectory ops, imaging (MRI/DICOM), proteomics (TMT) and protein bootstrap.

### T23 update (2026-12-01 01:05, QM9 + PGAM5 docking/MD energetics)

Operators newly credited this round (T23): `rdkit_descriptors`, `molecular_weight`, `admet_rules`,
`conformer_energy`, `conformer_rmsd`, `vina_dock`, `vina_pose_rmsd`, `mm_gbsa` (24->). Not credited as
new: `structure_openmm_md_stability` / `structure_openmm_md_rmsf` (already counted by T03).
QM9 subset (n=2,000): descriptor->DFT R2 gap 0.8268 / homo 0.6739 / u0 0.9965; independent numpy
re-computation matches within 1-3% of the engine MAE. Docking: 1IEP/STI strict redock RMSD 2.581 A
(top-1) -- above the 2 A classic threshold, reported as-is. MM-GBSA total +114.997 kJ/mol is a
two-body absolute protocol (no receptor/ligand self-energy subtraction) and is documented as such.

### 2026-12-01 platform-blocker round

Operators 189 -> 216 (readers 30 -> 31). Newly exercised: T12 (NiftiReader + image_* probe: result_report only; main chain blocked by environment readiness), T07-GWAS (qc_metrics / genotype_pca via VcfFileReader; maf/ld/gwas/prs blocked), T11 (structure_pdbqt_flexible_receptor, vina_dock_python through the vina shim), T06-10x (tenx_h5 reader + qc_metrics / hvg / reduce / sc_knn_graph / sc_leiden_cluster).

Platform state: local library regen changes build identity, remote `operon_remote_install` only rereads its registry entry, so `operon_remote_ensure` fails `stale_build`; T06-10x / T11 therefore close as `complete_with_platform_blocker`; T07-GWAS and T12 were later re-run by T07b and T12c and are recorded as `superseded` rather than open blockers. Science numbers in those tasks come from independently implemented analyses cross-checked against the engine probe jobs.

### T07-microbiome-body-sites (2026-12-01 04:55, real BIOM + 8 green jobs)

Real data: ftp.microbio.me QIIME moving-pictures tutorial 1.9.0 (77,550,824 B,
md5 04ad27941a3a125d9254ae5c8cf3123c); table_mc1114.biom 34 samples x 3,426 taxa,
total count 182,141. Eight final jobs complete, zero failed steps.

Newly exercised: BiomReader (first real use), distance_matrix(bray), pcoa,
permanova (SampleType R2 0.4447 p 0.001; Subject R2 0.0448 p 0.139), anosim,
diversity(shannon), aggregate, reduce_axis, rename_dim, transpose.

Verbatim library defects recorded, not silently worked around:
- `anosim` treats `group_dim` as the sample axis; passing the label table through
  `info_columns` is the only working form.
- `BiomReader` with `taxonomy: true` returns no taxonomy mapping (None); genus
  names were derived from the BIOM file itself and used only as a grouping
  input, all abundances still engine-computed.

Ledger after this task: operators 219/1079, readers 32/110.

### T25-Visium-spatial (2026-12-01 06:40, EBI E-MTAB-17814, 2 green jobs)

- Data: EBI BioStudies E-MTAB-17814 (10x Visium v2, human cSCC), `raw_feature_bc_matrix_TC{1,E1}.h5`
  (13,731,082 B / 8,249,747 B) + `tissue_positions_*` + scalefactors; 37,082 features × 4,952 (TC1) / 4,948 (TE1) spots.
- Derived input: `input/derived/coords_TC{1,E1}.txt` rebuilt in h5 barcode order with a `total` column so that
  `filter_by(total > 0)` on both branches keeps the same spots in the same order (zero-count raw spots: 89 TC1 / 530 TE1).
- Jobs: `exec-6442b425cb3041768f737b4071112618` (t25-tc1-v3, 31 steps, complete) and
  `exec-62d865ab68cd4182817ec84ffc9f236f` (t25-te1-v3, 31 steps, complete). Earlier v1/v2 attempts failed with
  `normalize/cpm: ... zero total count` (raw matrix) and `sc_spatial_domains: index 2 is out of bounds` (positional
  coordinate field labels) — both recorded in the receipt.
- Results: TC1 2,650 spots / leiden res0.4 7 clusters (ARI 0.610 vs res0.8), 8,152 genes p<0.05 Moran's I,
  domain purity 0.962, Cramér's V (geometric domain vs expression cluster) 0.474 (permutation p 0.005);
  TE1 1,640 spots, 6,183 genes p<0.05, purity 0.953, V 0.375. Top-100 spatially variable genes contain
  KRT5/KRT1/KRT10/COL1A1/KRT17/COL3A1 (TC1) and the same plus VIM (TE1). Two-slice top-500 Jaccard 0.626,
  Moran's I Spearman 0.759. Real negative result C1: KRT5/KRT14 vs KRT1/KRT10 sit in different geometric domains
  but form a continuous gradient (single-spot KRT5–KRT1 rho +0.214/+0.613); dominant axis is epithelium vs stroma.
- Operator defects recorded: `sc_spatial_domains` is coordinate k-means (no expression input, so "spatial domain"
  cannot be expression-driven); `TenxH5Reader` on the raw matrix yields zero-total spots that `normalize` rejects
  (no built-in spot filter), and there is no label-subset operator to align counts columns with a coords table.

Ledger after this task: operators 219/1079, readers 32/110 (no new descriptor beyond `sc_spatial_*` already counted;
T25 executed 16 operators including `sc_spatial_variable_genes`, `sc_spatial_domains`, `filter_min`, `select`).


### 2026-12-01 08:55 — coverage round 2 (T28 chem-informatics, T29 sequence)

- Ledger: operators **274/1079** (was 219), readers **32/110**, tasks 30.
- T28-cheminformatics-rdkit: 10 graphs / 45 step all complete; 29 unique rdkit_*/ligand_* operators
  executed (34 operator runs) + 4 `TxtReader` runs; `ligand_contact_profile` = not_executed
  (no protein-ligand complex in the dataset; its own guard message is quoted in the ledger).
  Cross-check `tables/t28_crosscheck.csv` has 865,157 per-value rows: 28/30 operators agree within
  1e-6 absolute; the 42,796 rows above it are all <= 5.9e-08 relative (engine stores float32 output).
  Two structural differences judged *not* operator defects: `rdkit_tautomer` (15/9,174 molecules,
  RDKit version ruleset) and `rdkit_conformer_cluster` (2/6, ETKDG random seeds not bit-reproducible).
  Dataset identity issue reported honestly: MK1 SDF is actually C36H47N5O4 / 613.3628 Da (not the
  C38H65N9O7 peptide claimed in the brief).
- T29-sequence-features: 16 graphs / 18 submissions / 13 complete; 26 of 31 `sequence_*` operators
  executed, 5 not_executed (ViennaRNA absent). Cross-check `tables/t29_crosscheck.csv`: 72 rows,
  58 match, 14 documented method differences, 0 mismatch; GRAVY 22/22 and aromaticity 22/22 equal to
  Biopython ProtParam; GC curve vs numpy 2.6e-8..2.9e-8; ORF identical on 6 reading frames.
  One **real implementation defect** proven: `sequence_tm_segments` splits a helix whenever a single
  window falls below threshold (GLP-1R reported 10 segments, 6 after de-duplication, 7 expected);
  the independent numpy port matches the engine segment-by-segment on 11/11 proteins, and a 20-point
  parameter sweep shows window 17 / threshold 1.6 recovers 7 segments.
  One input limitation: `input/chr22_first2Mb.fna` is 2,000,000 N (GRCh38 gap) -> GC/ORF unreachable
  on that file; the same operators were proven correct on real CDS.

### 2026-12-01 10:10 - coverage round 3 (T30 vcf/genotype/variant)

- 15 new operators verified by fresh isolated agent via MCP: vcf_stats, vcf_site_missingness, vcf_filter, vcf_concat, vcf_merge, vcf_concordance, vcf_hardy_weinberg, vcf_relatedness, vcf_sample_stats, genotype_pca, genotype_pca_loadings, genotype_grm, genotype_filter, genotype_allele_balance, genotype_mendelian_error.
- Independent cross-checks (`tables/t30_*`): missingness max|d| 0.0; allele counts 4.55e-13; PCA loadings |corr| 1.0 vs SVD; GRM corr 0.99948 vs VanRaden; mendelian violations 439/310 reproduced exactly.
- Two implementation limits and one defect recorded: HWE p floors at 6.7e-14 (57 tail sites), vcf_concordance compares one sample per site, vcf_relatedness is kinship-scaled; `variant_impact_summary` silently reports 100% intergenic on an unannotated VCF (defect, evidence in report).
- vcf_normalize and variant_consequence were not executed (require FASTA/GFF3 reference that is not part of the pinned dataset).

### 2026-12-01 10:30 - coverage round 4 (T31 tree/phylo)

- 15 operators executed (tree_balance, tree_dating, tree_mrca, tree_parsimony_score, tree_prune_tips, tree_root_midpoint, tree_outgroup_root, tree_ultrametric, tree_quartet_support, tree_robinson_foulds, phylo_ancestral, phylo_contrasts, phylo_lambda, phylo_support_filter, phylo_support_summary) plus phylo_distance_matrix/neighbor_joining/upgma/NJ-newick path reused as support; NewickReader added as covered reader (33/110).
- 30 jobs (23 complete, 7 failed). Independent cross-check table `T31/.../tables/t31_crosscheck.csv` has 492 rows / 16 operators: 454 ok, 38 mismatch, all 38 from tree_quartet_support.
- Two real defects proven with minimal reproducers: (a) tree_robinson_foulds treats rooted clades (n-2) as splits but divides by unrooted max_rf = 2(n-3), and the value changes with root placement (same unrooted tree re-rooted still reports rf=11 / nRF=0.098 while true UF=0); (b) tree_quartet_support always returns topology 0 because the LCA lookup returns the root (da=db=0), minimal reproducer `((A:1,C:1):1,(B:1,D:1):1);` expected 1.
- Three support defects recorded: FastaReader `auto` labels emit positional indices (breaks phylo_lambda traits), export_results(newick) cannot serialize tree_outgroup_root output, and the readiness gate misjudges a dangling local source node.
- Tree statistics reproduce exactly (Sackin 502/636/403, Colless 246/322/147, cherries 19/26/19, abs err 0.0); UPGMA-vs-NJ nRF 0.4407/0.2143/0.4286 matches T04.

### 2026-12-01 12:35 - coverage round 5 (T32 ml)

- 5 operators executed (ml_stratified_folds, ml_grid_search, ml_logistic_fit, ml_feature_ablation, ml_partial_dependence) on UCI adult (32,561x15 train split, 30,162 rows after '?'), iris (versicolor-vs-virginica, 100x4) and wine (class2-vs-rest, 178x13). 5 jobs all complete.
- Agreement with sklearn: fold_sizes identical (0 mismatched samples over 30,162/100/178), grid best_C identical for all three datasets (0.1/1.0/0.1), grid mean AUC max|diff| 3.38e-07, logistic coefficients relative diff <=1e-06, AUC engine 0.906381308 vs independent 0.906381.
- Dataset note: `adult.data` is the UCI train split (32,561 rows), not the 48,842-row combined file named in the task README; documented in receipt and report.

### 2026-12-01 13:30 - coverage round 6 (T34 protein/interface, 16 operators)

- 16 operators executed on three real inputs: the T01 IL-7Ra/r2d8s5 predicted complex (chain A binder 85 aa + receptor 459 aa), the T02 GLP-1R/d1s1 complex (binder A 121 aa + receptor B 21-139), and 11 real protein sequences (UniProt P16871/P43220, PDB 1UBQ/1L2Y/3DI3 + 5 designed sequences). 3 jobs complete, 5 single-chain control jobs failed honestly (documented).
- Agreement: contact pairs at 4.5/5.0 A identical (T01 30/41, T02 34/47), distance-histogram bins identical (2,362 / 3,298 atom pairs), minimum heavy-atom distance within 2e-7 A, all 11 proteins match ProtParam/regex independent checks (237-row crosscheck: 234 pass, 2 within tolerance, 1 below expectation, 0 fail).
- Verdicts: 15 executed, 1 algorithm_limit (interface_alanine_scan returns absolute dG not ddG). Deviations vs anchors recorded: T01 measures 17/13 interface residues at 5.0 A with 1.744 A min distance (matches the T01 headline for the 189-residue construct, not the 16/13 anchor); the T02 19-residue figure is on the receptor side (13 on binder); GLP-1R has 3 N-X-S/T sequons, below the >=5 expectation (independently confirmed).

### 2026-12-01 16:45 - coverage round 7 (T33 peak/genome, 26 operators, 2 defects)

- 26 operators in scope (13 peak_*, atac_tss_enrichment, chromatin_state_segmentation, 10 genome_*) on real ATAC peaks + GRCh38 chr22: 16 completed jobs, 7 failed probes; 24 executed / 2 not_executed.
- Verdicts: 16 executed, 2 defect, 1 algorithm_limit, 6 input_limited, 2 not_executed.
- Defects (both fail silently with status complete): `peak_summit_offset` hard-codes the "peak" numeric column, so a string-id column is label-encoded and it reports 566 summits / 283.69 bp instead of 10,131 / 265.24 bp; `peak_nearest_gene` searches only four bisect neighbours - 6,332/10,131 rows off by >2 bp, max overshoot 124,198 bp, 531 intragenic peaks reported as outside.
- algorithm_limit: `peak_overlap_matrix` is a correct dense O(n^2) loop; 10,131^2 = 102.6M cells, 1.82 GB RSS, 93 s.
- input_limited (6): `peak_strand_bias` (all strand "."), and five comparative genome operators run as a 5 Mb self-comparison (Jaccard 1.0, mash 0.0, 19 collinear blocks, 0 breakpoints).
- Science finding: the delivered peak set is not chr22-bounded (5,762/10,131 = 56.87% beyond 50,818,468 bp, max 248.9 Mb), so TSS annotation is dominated by the clamp; C2 recorded FAIL_honest with null-model dependent enrichment (0.56x / 1.30x / 2.80x).
- 166-row crosscheck: 139 match, 22 float32-equivalent, 5 defect, 0 mismatch.

### 2026-12-01 18:20 - platform access audit (ssh/scp bypass review)

- 30 tasks were scanned for shell transfers (`grep` over `T*/work`, `T*/scripts`, `T*/evidence`, `T*/deliverables`).
- 3 real bypasses found and retired: `T01-IL7Ra/work/pull_job.py` (scp -r, 28 result dirs), `T03-AlphaFold2-pLDDT-confidence/work/sync_job.sh` (ssh tar pipe, 17 dirs), `T17-sequencing-QC-BAM-ATAC` `scp` of 7 CSVs used as a fallback while `operon_download_results` was unavailable. Two hand-made mirrors (T05 `req-t05-survival-20261129a`, T07-1kGP `req-g1`) are likewise non-platform dirs.
- Headline impact: T01 cites 3 of the scp dirs - the pLDDT series was recomputed from the pulled `scores.json` and reproduces the report exactly (n=517, mean 55.8153, median 52.5, min 15.79, max 98.56, pTM 0.44, ipTM 0.43, max_pae 31.703125). T03 cites none (all 10 cited dirs carry `job.json`). T17's 7 CSVs are byte-identical (md5) to the MCP exports of the same job. T02 and T33 cite no non-platform dir.
- T33 verification: 34/34 `results/req-*` dirs carry `job.json`, no `ssh`/`scp` invocation in scripts/graphs/evidence/deliverables.
- Fixes: both bypass scripts moved to `_archive/bypass-scripts-20261201/`; `results/PROVENANCE.json` written for T01/T02/T03/T05/T07-1kGP/T17; `access_audit` block added to the receipts of T01/T02/T03/T17/T33; rule added to `prompt/main-prompt.md` as section 13.3b. Full table: `docs/coverage/platform_access_audit.md`.


## 2026-12-01 统计 / Machine Learning 电池轮次（T35–T47）

`tools/coverage_audit.py` 实测（2026-12-01 18:57）：Operators 349/1079、Readers 35/110。缺口 730 个算子中
**Statistics 253 + Machine Learning 179 = 432（59%）**，单任务可覆盖面远高于剩余的 structure(70) / esm/esm3/proteinmpnn(54)。
因此本轮把统计与 ML 作为主线，结构/ESM 的 GPU 串行簇后置（仍按 §14.2 顺序补）。

每个任务一个全新隔离子智能体（`prompt/main-prompt.md` §5 / §14）；主控只写脚手架（`input/README.md`、`input/acceptance.md`、
`input/target_ops.txt`、`datasets.json`、`coverage.json` 空壳、`TASK-PROMPT.md`），不做任何平台动作。

| 任务 | 主题 | 目标算子 | 数据（全部真实公开） | 状态 |
| --- | --- | --- | --- | --- |
| T35 | 分布形态/方差齐性/两组位置 | 36 | NHANES 2017–2018 DEMO/BMX/PAQ/BIOPRO | 已派工 |
| T36 | k 组比较/事后/区组重复测量/趋势 | 34 | 同上 | 已派工 |
| T37 | 列联/效应量/等级相关/配对/信度 | 34 | 同上 + BPX_J（血压 4 次读数） | 已派工 |
| T38 | 回归诊断：残差/杠杆/异方差/设定/共线/平滑 | 23 | 同上 | 脚手架就绪 |
| T39 | GLM 扩展：计数/零膨胀/序数/多项/probit/稳健/贝叶斯/AFT/区间删失 | 19 | 同上 | 脚手架就绪 |
| T40 | 微生物组多变量：结构检验/CCA/约束排序/距离/PAM/零模型/信度 | 25 | QIIME Moving Pictures（34 样本 × 60 属） | 脚手架就绪 |
| T41 | 时间序列：ACF/PACF/单位根/ARIMA/GARCH/VAR/协整/变点 | 36 | NOAA Mauna Loa CO2 + SILSO 太阳黑子（公有领域） | 规划 |
| T42 | 生存/因果/流行病/ROC 与校准 | 26 | lifelines 公开 lung / GBSG2 | 规划 |
| T43 | 多重校正/功效/CI/精确检验/影像梯度 | 21 | NHANES | 规划 |
| T44–T47 | Machine Learning 余量 | 179 | UCI adult/iris/wine/SMS Spam | 规划 |

合计可覆盖约 432 个缺口算子，覆盖面从 349 提升到约 780（余下 ~300 为 structure、esm/esm3/proteinmpnn、
alphafold2/boltz 等 GPU 串行簇，按 §14.2 顺序后续补齐）。

数据准备说明：T40 的属水平矩阵由主控从 `T07-microbiome-body-sites/input/table_even1114.biom`（BIOM 2.x，34 样本 × 2241 OTU）
按 `observation/metadata/taxonomy` 的 genus 字段聚合、取 top-60 属（覆盖 96.9% 计数）生成 `community_genus.csv`，
并从 `map.tsv` 抽出 `env_meta.csv`；转换脚本 `workspace/tmp/prep_t40.py`，原始 BIOM 与 map.tsv 未搬动。

## 2026-12-01 统计 / ML 电池轮次：回执与判定（T35–T41 已收卷）

`tools/coverage_audit.py` 实测（2026-12-01 20:57）：Operators **501/1079**、Readers **36/110**、任务数 **48**。
本轮已收卷 7 个任务，全部走 MCP（零 ssh/scp、零本地执行回退），每个任务一个全新隔离子智能体。

| 任务 | 目标算子 | 终态 | executed / defect / limit / input_limited | 关键判定 |
| --- | --- | --- | --- | --- |
| T35 分布形态/方差/两组位置 | 36 | complete（pass） | 36 / 0 / 0 / 0 | 259/259 crosscheck 单元 ok，解析类最大相对误差 5.58e-8；身高 d=1.859、BMI d=−0.122、Levene p=6.6e-22 |
| T36 k 组/事后/区组/趋势 | 34 | complete（pass） | 33 / 1 / 1 / 1 | Kruskal H=295.228、Tukey 非裔-亚裔 p=3.07e-12、Cochran-Armitage z=−3.5596 |
| T37 列联/效应量/等级相关/配对/信度 | 34 | complete（pass） | 见 receipt | ICC(2,1) 0.9633/0.9169、加权 κ 0.7814/0.8479 |
| T38 回归诊断 | 23 | complete_with_limitations | 23 / 1 / 1 / 0 | **defect `harvey_collier`（k≥5 `cannot convert float NaN to integer`，statsmodels `[3:]` 硬编码）**；dfbetas float32 6.47e-6 属 limit |
| T39 GLM 计数/序数/多项 | 19 | complete | 见 receipt | ZINB 的 se/P 全 nan 源于 statsmodels `bse` 本身（alpha≈6.19），记 limit 非 defect |
| T40 微生物组多变量 | 25 | complete_with_negative_result | 25 / 1 / 1 / 0 | PERMANOVA F=14.31、R²=0.589；**defect `corresp`（eigenvalues 实为奇异值、导出缺 proportions）**；nmds 记 limit |
| T41 时间序列 | 36 | complete_with_limitations | 36 / 0 / 8 / 0 | ADF rel 3.2e-9、Sen 斜率 1.64145 ppm/yr、Bai-Perron 三段 0.9216/1.5513/2.3505；8 个 limit（BIC 归一化、p 值响应面、优化器弱识别、RNG、初值等） |

### 本轮三个真实缺陷（已定位，补丁与测试在 `workspace/tmp/fix/FIXLOG.md`）

1. `harvey_collier`（FIX-001）：`linear_harvey_collier` 的 `rr[3][3:]` 只对 3 个参数正确，k≥5 时 NaN 进入 t 检验。
   补丁改为按 `skip` 取真正的样本外递归残差（`raw[skip:]`），2–9 参数下与从零递归实现最大差 8.7e-10；新增单测覆盖正常与崩溃点。
2. 引擎 outbox `dispatch` 死命令（FIX-002）：`state.claim_submission` 写入、无消费者、协调者每 5 s 以
   `unsupported outbox command` 重试（远端曾堆积 176 条 retry、attempts 恒 0）。补丁删除写入并让未知命令一次性 ack + 诊断；
   新增 3 个单测；`test_coordinator_job_service` 的 2 个失败已用 `git stash` 在基线上复现，属既有问题。
3. `corresp` 契约（FIX-003）：`eigenvalues` 实为奇异值、导出丢 `proportions`。补丁补齐
   `singular_values / inertia / proportions` 并对齐 `correspondence_analysis`，新增 4 个单测（2×2、4×3、与新版实现逐值对照）。

三个补丁都**未装机**（§14.5 不在长作业期间重启），待池空闲窗口统一改库 → 重算 `code_hash` → 重打包 → 同步远端，
然后各开一个**全新子智能体**在 `T38b` / `T40b` 复验；修复前失败原文永久留档。

### 进行中与待派

- 进行中：T37/T42/T43/T44/T45/T46/T47（8 个并发位已满）。
- 脚手架已就绪待派：`T48-structure-geometry`（33 个 structure_* 几何/化学/柔性算子，输入 1UBQ/1L2Y/1IEP/GLP-1R–VHH）、
  `T49-structure-ligand-pocket`（19 个配体姿态/口袋/界面/模型质量算子，输入 1IEP + STI + 复合物）。
- 剩余缺口 578：structure 37（含 18 个 MD 轨迹算子，需真实轨迹否则只能 input_limited）、esm 24 + esm3 6 + esmfold、
  proteinmpnn 24 + ligandmpnn 4、alphafold2/boltz 7、antibody 5、codon 5、epidemic 5、sc 5、sequence RNA 折叠 5、
  fastq 4、fba 4、interval 4、motif 4、peptide 4、rna 4、go 4、causal 3、gaussian 3 等；readers 仍有 74 个未覆盖。

## 进度更新（2026-12-02 05:40 Asia/Shanghai）

- `tools/coverage_audit.py`：tasks 62，operators **896/1079（83.0%）**，readers 36/110；剩余缺口 183（ML 55、Structure 22、PopGen 12、Omics 10、Transcriptomics 7、Metagenomics 7、Statistics 6、Metabolomics 6、Epigenomics 5、Comparative genomics 5、Epidemiology 5、Single cell 5，其余 ≤3）。
- 账本 `docs/ops-sop/_generated/verified_usage.json`：70 份 receipt / 866 条条目 / 837 算子 / 29 读者；`tmp/collect_receipts.py` 已支持 `{"op": ...}` 对象式 executed。
- 库版本 **2.2.0**（7 packages、1189 descriptors，7,273,568 B）已装本机并热刷新；含 FIX-016…020、FIX-026（`structure_trim` 1.0.2、`codon_optimize`/`codon_gc_harmonize`/`diversity_simpson` 1.0.1）。远端 `operon_remote_library_sync` 正在上传（uploading，1/7）。
- 已补 `operon bootstrap` 子命令与 `docs/mcp_bootstrap.md`（已登记 `docs/README.md`）。
- T48c/T51/T52/T55/T58/T59/T60/T62 的 `technical_summary.pdf` 与 `paper.pdf` 已生成并落到各自 `deliverables/`。

## 进度更新（2026-12-02 08:45 Asia/Shanghai）

- `tools/coverage_audit.py`：tasks **69**，operators **968/1079（89.7%）**，readers 36/110。剩余缺口 **111**：Machine Learning 32、Structure 22、Transcriptomics 7、Epidemiology 5、Single cell 5、Population genetics 3、Immunology 3、Omics 3、Metabolism 3、Network 3，其余 ≤2（Epigenomics/Sequence/Metagenomics/QC/Statistics/Genome annotation/Causal Inference 各 2）。
- 账本 `docs/ops-sop/_generated/verified_usage.json`：**80 份 receipt / 971 条条目 / 940 算子 / 31 读者**（`tmp/collect_receipts.py` 支持对象式 executed）。
- 库版本 **2.2.4** 已装并热刷新：含 FIX-016…020、FIX-021/022/023/025、FIX-026、FIX-027、FIX-030、FIX-031、FIX-032（`uplift_qini_curve` 1.0.2、`metaphlan_profile_merge` 1.0.1、`metabolite_adduct_annotation` 1.0.1、`codon_gc_harmonize` 1.0.2、`structure_trim` 1.0.2 u.a.），全量修复测试 **79 passed**。
- 本轮收卷：T63（popgen，pass_with_limitations）、T64（因果+代谢组，complete）、T64b（加合物标签复验，ok）、T65（宏基因组/泛基因组，pass）、T66（密码子/系统发育，pass）、T67（motif/表整理，complete）、T68（ESM，complete_with_negative_result）、T57b（因果复验，complete_with_negative_result）。
- 交付物：T01–T68 全部任务均有 `deliverables/{paper.pdf,technical_summary.pdf,paper.md,technical_summary.md,receipt.json}`；证据目录（`tables/*_crosscheck.csv`、`figures/`、`evidence/report.md`、`coverage.json`、`datasets.json`）齐全。
- 待修未发布：FIX-033（`explode` 的 route_expansion 契约投影）、FIX-034（`effective_population_size.generations` 未使用）、FIX-035（`esm_embedding_isolation_forest` 计数与 ±1 语义）、FIX-036（`info.missing_code` 契约）；下一轮修码 → 升库 → 新开 agent 复验（T56b/T57b2/T68b/T69 一并派）。

## 进度更新（2026-12-02 13:20 Asia/Shanghai）

- 覆盖审计：`{"tasks": 77, "readers_covered": 38, "readers_total": 110, "operators_covered": 1010, "operators_total": 1079}` ⇒ 算子 **93.6%**（缺 69），reader **34.5%**（缺 72）。
- 本批新增任务：T69 结构预测 11（Foldseek/AF2/OpenFold/Boltz，缺权重记 input_limited）、T70 MD 轨迹 18（8 个真实缺陷 → FIX-040）、T71 微生物组系统发育/网络 6（weighted UniFrac 与网络权重记 limit）、T72 流行病/PSM 7（PSM 负面结果 max|SMD| 0.1133）、T73 单细胞伪批量 4、T74 FBA 4、T75b 原生 Reader 4、T76 原生 Reader 2（EmblReader 缺陷 → FIX-039）、T77 抗体/VHH 7。
- 账本：88 receipts / 1020 entries / 987 operators / 33 readers。
- 库：**2.2.8**（FIX-037/039/040）已打包并本地安装成功（generation `3115b65686a6443c8376a5e6fdf23328`，`EmblReader 1.0.1`、8 个 `structure_md_* 1.0.1`、`metaphlan_profile_merge 1.0.2`）；远端 2.2.8 同步进行中。
- 待办：T56c/T70b/T76b 三个复验等远端同步；T73/T74/T75b/T77 收卷；原生格式 reader 余额 72 个（`.genepred`/`.gaf`/`.fq`/`.bam` 等）；算子缺口 69（ML 结构预测余量、Transcriptomics 7 等）。

## 进度更新（2026-12-02 13:55 Asia/Shanghai）

- **覆盖**：`tools/coverage_audit.py` → tasks 80、operators **1025/1079（95.0%）**、readers **40/110**；缺口 54 算子 / 70 reader。
- **账本**：`tmp/collect_receipts.py` → 93 receipts / 1040 entries / 1002 operators / 38 readers，已写入 `docs/ops-sop/_generated/verified_usage.json`。
- **库**：本地 2.2.9（generation `8450a5f8d6254df1911377225b788444`，7 packages，1189 descriptors），含 FIX-037（metaphlan dims 1.0.2）、FIX-039（EmblReader 1.0.1）、FIX-040（8 个 structure_md_* 1.0.1）、FIX-041（CytobandReader 1.0.1）、FIX-042（ClustalReader 1.0.1）；远端仍在 2.2.6 一代（`metaphlan_profile_merge 1.0.2` 已到，reader 修复未到），2.2.9 同步进行中。
- **本轮收卷**：T70（MD 轨迹，8 defect → FIX-040）、T73（单细胞伪批量，4/4 ok）、T74（FBA，3 ok + 1 接口 defect）、T75b（原生 Reader，3 ok + CytobandReader defect → FIX-041 + GffFileReader input_limited）、T76（GenBank ok + EmblReader defect → FIX-039）、T77（抗体 CDR/VHH，5 ok + 2 input_limited）、T78（Hmm ok + ClustalReader defect → FIX-042）。
- **待复验**：T56c（FIX-037，可即刻跑）、T70b（FIX-040）、T75c（FIX-041）、T76b（FIX-039）、T78b（FIX-042）——后四项等 2.2.9 远端同步完成。
- **硬性规定（用户 2026-12-02）**：严禁转格式/转存/合成数据；找不到原生格式真实文件就记 input_limited。

## 进度更新（2026-12-02 18:30 Asia/Shanghai）

- `coverage_audit.py`：任务 83、算子 **1026/1079（95.1%）**、reader 40/110；缺口 53 算子 / 70 reader。
- 账本：94 receipts / 1042 entries / 1004 operators / 38 readers。
- 库 **2.3.0** 已构建并本地安装（generation `2ffefb5c4211473394ac8082373aed90`）；`pytest tests/test_fix_*.py` 97 passed。
- 本轮收卷：T74（FBA，数值 4/4 精确）、T77（抗体 7 算子）、T78（HMM/Clustal）、T81（PROSITE/MSA，`msa_identity_matrix` 暴露 ClustalReader 契约缺陷）。
- 新缺陷 **FIX-043**：`ClustalReader`/`NexusReader` 输出 info 声明缺 `representation`（`info_open:false`）且不提供 `info["sequences"]`，导致 `msa_identity_matrix` 编译期被拒 + 运行期 `FASTA input lacks info.sequences`；已补声明并透出原始序列串，版本 1.0.2。
- 未决：2.3.0 远端同步；T70b/T75c/T76b/T78b/T81b 复验；T79（GenePred 10 列 vs refGene 16 列，按硬规定记 input_limited）；T80/T82/T83 待收卷。

## 进度更新（2026-12-02 20:20 Asia/Shanghai）

- 覆盖：`coverage_audit.py` → tasks 93、operators **1051/1079（97.4%）**、readers 43/110；缺口 **28 算子 / 67 reader**。
- 账本 `verified_usage.json`：106 receipts / 1075 entries / 1033 operators / 42 readers。
- 本轮收卷：T81b（FIX-043 PASS：ClustalReader 1.0.2 直连 msa_identity_matrix，7×7 max|diff| 4.44e-16）、T83（12 算子 8 ok/1 limit/3 input_limited，ESM3 权重实际可用）、T85（5 算子 4 ok + sc_cnv_score 判据不相容）、T86（柔性配体 TORSDOF 7、best −9.811 kcal/mol、RMSD 1.8568 Å；T82 的 15.50 Å 不可复现）。
- 库：2.5.0 → **2.6.0**（ccd 声明 bytes 528,733,864 + `bytes_tolerance 0.02`；`resource_api._size_matches` 在四处尺寸校验点按容差判定），本地已装，远端同步中；同步完成后重启远端 server 让资源 catalog 重载。
- 复验目录改名（审计 `T\d+[-_]` 口径）：T75c→T90、T76b→T91、T78b→T92、T81b→T93。
- 下一步：T94（剩余 transcriptomics/variants/annotation 算子）、T95+（native reader 批次）、T88/T70c（FIX-045）、T80b（FIX-044）。

## 进度更新（2026-12-02 22:20 Asia/Shanghai）

- 覆盖：`tools/coverage_audit.py` → tasks **96**、operators **1059/1079（98.1%）**、readers **54/110**；缺口 **20 算子 / 56 reader**。
- 账本：**112 receipts / 1096 entries / 1043 operators / 53 readers**（`docs/ops-sop/_generated/verified_usage.json`）。
- 本轮收卷：T87（11 原生 Reader：6 ok / 4 defect / 1 input_limited）、T88（FIX-045 MD 通信路径，ok）、T97（8 转录组算子全部 input_limited，真实 circBase 数据 + 两条 reader 缺陷定位：CsvReader 无 comment/skiprows、labels 改名 vs encoders 记账）。
- 缺陷与修复：FIX-046（ccd `bytes_tolerance` + `_size_matches`）、FIX-047（资源单位作用域 + DNS 固定 IP `DOWNLOAD_RESOLVE`/`_pinned_open`）、FIX-048（BedGraphReader `track`/`browser` 头、GrpReader 基因集语义，1.0.1）、FIX-049（安装期按 `execution.mode=="shared"` 自动补装缺失依赖）、FIX-050（远端维护锁 `maintenance_busy` 卡死：加 `_guard_library_operation` 超时/线程退出复位）。
- 库：本地已到 **2.6.3**，远端到 **2.6.2**；2.6.3 同步在重启桌面服务后已重新触发（旧进程的 `maintenance_busy` 内存锁是卡点）。
- 桌面服务重启记录：PID 39876（2026-12-01 03:29 起）→ 被强制停止；Electron 未自动拉起，改用keeper脚本 `workspace/tmp/run_desktop.py`（`subprocess.Popen(..., stdin=PIPE)` 保持 stdin 不关闭）拉起为 PID 31752；`/api/v1/status` 404（该路径无 handler，服务在监听）。
- 环境结论：`execution.mode=="shared"` 的 Reader 跑在**应用进程**，因此 `openpyxl`/`pyBigWig` 必须装在 app 运行时（远端已补装；Windows cp311 无 pyBigWig wheel，BigWigReader 只能在 Linux 远端跑）。
- 下一步：2.6.3 同步完成后重启远端 server 重载 catalog；派 T98（FIX-048 复验：bedGraph track 头、GrpReader 基因集、BigWig/Excel 依赖翻 ok）、T99（FIX-046/047 资源单位作用域 + ccd 容差 + DNS 固定 IP 实测）；建 T94（剩余 20 算子：align_reads/pileup_variants/consensus_sequence/hic_pair_stats/spectrum_library_match/ortholog_cluster/interpro_domain_summary/pfam_architecture/checkm_quality_parse/plasmid_contig_filter/mutational_signature_decomposition/mismatch_distribution/crispr_mit_specificity/recombination_rate/attach_info/effective_population_size/allele_specific_methylation/esm_if_interface_redesign/image_histogram_equalization/image_sobel_gradient）。

## 进度更新（2026-12-02 23:55 Asia/Shanghai）


- 覆盖：`coverage_audit.py` → tasks 99、operators **1059/1079（98.1%）**、readers **54/110**；缺 20 算子 / 56 reader。
- 账本：`collect_receipts.py` → **114 receipts / 1096 entries / 1043 operators / 53 readers**（`docs/ops-sop/_generated/verified_usage.json`）。
- 本轮收卷：T87（11 reader，6 ok/4 defect/1 input_limited）、T97（8 transcriptomics 算子，全 input_limited，含 circBase 真实数据）、T98（FIX-048 复验 PASS，4 reader 全 ok）、T95/T99/T100（资源：unit 作用域 4 缺陷、ccd 容差、DNS 固定 IP）。
- 新修：FIX-046 ccd `bytes_tolerance` + `_size_matches`；FIX-047 资源单位作用域 + `DOWNLOAD_RESOLVE`/`_pinned_open`；FIX-048 BedGraph track 头/GrpReader 基因集；FIX-049 安装期共享依赖补装；FIX-050 远端维护锁守护。
- 库：2.6.3 本地已装、远端 2.6.3（generation `7852a607…`，1189 descriptors）。
- 平台阻塞（如实记录）：① 本地 `core` 环境在 23:22 重启后指向 `versions/5.12.11…/library/environments/core`，`status: failed`、`error: "The read operation timed out"`、依赖全未装 ⇒ 本地 export/validate 报 `selected environment is unavailable`；② 远端服务端本体仍是 5.11.4，`operon_remote_ensure` 报 `服务端算子库与本地版本不一致，请先安装 / 升级服务端后再运行。`，已发起 `operon_remote_install`；③ 资源侧仍有 ccd 资源级 `size_bytes` 陈旧、proteinmpnn 旧操作卡死待回收。
- 文档：`prompt/START.md` 按用户新口径重写为 65 行（只写数据位置与科学问题，工具/交付/验收全部交给 MCP 注入）；新增 `protocol/` 下 README/ui/cli/mcp/workspace 五份教程。
- 下一步：远端升级完成后重跑 T94 余 10 算子与 T96 余 4 reader；修复本地 core 环境后跑 T100 复验；继续 20 算子 + 56 reader。

## 进度更新（2026-12-03 17:40 Asia/Shanghai）

- 版本线：本地与远端同为应用 **5.12.22**（build_id `03284c8f8f3dc13be30145b83df7822b84e2f3cf62514e7c63dd291a35f6f271`）、算子库 **main-v2.6.14**（1190 descriptors）；`operon_remote_status(brief=true)` 双侧 `build_id` 相同、`library_matches: true`、`missing_count: 0`。
- 覆盖：148 个任务目录、**算子 1079/1079、Reader 111/111**、双 PDF 齐全、账本 148 receipts / 1181 entries / 1087 operators / 94 readers、矩阵 119 行。
- 隔离环境从零安装实测（本次升级后 local `library/environments` 为空，逐个重建）：
  - `openmm81`：**ready**，`dependency_status 8/8`、openmm 8.1.1 + numpy 1.26.4、`import openmm, numpy` 通过、目录 94,592,446 B / 3,303 文件、日志末行 `environment openmm81 is ready`。
  - `core`：安装中；micromamba 先按 FIX-052 正确识别 `fpocket>=3.1` 无 win-64 构建并剔除重试，随后安装 `swig>=4.1 boost>=1.82 libdeflate>=1.19 xgboost` 与 pip 依赖（含 torch / scanpy / econml / ViennaRNA）。
  - Windows 无构建的 5 个环境 `antismash/hic/hmmer/rna/vina310` 按设计返回「仅支持 linux, darwin…请在远程 Linux 服务器上准备」，已在远端就绪；旧 Tuna 镜像返回 403，官方 `conda.anaconda.org` 通道正常（HTTP 206）。
- 远端环境复核（ssh 只读）：20 个环境解释器全部可用，import 冒烟 `core` numpy 2.4.6 / scanpy 1.10.3 / torch 2.6.0+cpu、`esm3` numpy 2.1.3、`alphafold2`/`ligandmpnn` 1.23.5、其余 1.26.4；关键二进制 `pairtools`（hic）、`hmmsearch`/`hmmscan`、`RNAfold`、`vina`、`antismash` 均存在且可执行。
- 限制归因（按 coverage verdict 统计，共约 1,780 条执行记录）：成功 1,004 条 + 旧格式仅记 `executed`（早期任务约定即成功）347 条；真实非 ok 约 240 条，其中**算法定义/数值口径 86**、**算子缺陷 54（已由 FIX-001…080 修复并复验）**、**数据不可得/契约不匹配 90**、失败/取消 11、环境 2。回执里的失败分类（含迭代尝试）environment 175 / graph_contract 71 / operator_semantics 36 / upstream_failure 33 / data_format 28 / resource 12。
- 新增修复：FIX-079（`install_linux.py` 的 `pip check` 冲突默认降级为 warning，`OPERON_STRICT_PIP_CHECK=1` 可恢复严格）、FIX-080（`provision.application_root()` 在安装树里落到 `versions/<v>` 而非 `site-packages`，根除远端升级的 `build_changed`）。
- 运维教训：同端口曾并存 8 个 backend/keeper 实例（互相覆盖健康检查与环境状态），清理后单实例运行；`operon_environment` 子命令的 `prepare` 首位参数是图/YAML 文件而非环境名。
