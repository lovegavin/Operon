# 脚手架固定线路 vs 真实算子契约：静态审计

生成时间：2026-11-30 · 数据源：25 个任务目录的 `route.json` + `library/registry.json`（1189 个描述符）

## 结论

- 25 条固定线路中，**6 条零冲突**（T01-IL7Ra, T02-GLP1R-ACTIVATE-VHH, T03-AlphaFold2-pLDDT-confidence, T13-GENCODE-RefSeq-annotation, T15-antibody-engineering, T17-sequencing-QC-BAM-ATAC），其余均有参数名/必填项与真实 `parameters_schema` 不符的问题，共 **146 处**。
- 典型形态：①参数名是生成器臆造的（如 `min_maf`、`test_size`、`normalize`、`permutations`）；②漏填 schema 必填项（如 `dim`、`group_label`、`target_label`、`output`）；③把多输入算子当单输入用（如 `build_contacts` 需 `chromsizes` 字符串参数）。
- 因此这些线路**按字面不可提交**；正确做法是保留原始报错作为 `graph_contract` 证据，再用契约合法的最小替代链完成同一科学问题。

## 逐任务

| 任务 | 步数 | 算子步 | reader | 唯一算子 | 冲突数 | 零冲突 |
|---|---|---|---|---|---|---|
| T01-IL7Ra | 10 | 9 | 1 | 8 | 0 | ✅ |
| T02-GLP1R-ACTIVATE-VHH | 11 | 10 | 1 | 10 | 0 | ✅ |
| T03-AlphaFold2-pLDDT-confidence | 9 | 7 | 2 | 6 | 0 | ✅ |
| T04-protein-family-conservation | 8 | 6 | 2 | 6 | 1 | ❌ |
| T05-GEO-differential-expression | 9 | 5 | 4 | 5 | 7 | ❌ |
| T06-10x-PBMC-single-cell | 11 | 8 | 3 | 8 | 8 | ❌ |
| T07-1kGP-GWAS-PRS | 12 | 9 | 3 | 9 | 24 | ❌ |
| T08-GM12878-HiC | 9 | 6 | 3 | 6 | 4 | ❌ |
| T09-MicrobiomeHD | 9 | 7 | 2 | 7 | 9 | ❌ |
| T10-TMT-proteomics | 10 | 7 | 3 | 7 | 6 | ❌ |
| T11-ZINC-docking | 10 | 7 | 3 | 7 | 12 | ❌ |
| T12-brain-MRI-volumetry | 9 | 6 | 2 | 6 | 4 | ❌ |
| T13-GENCODE-RefSeq-annotation | 10 | 6 | 4 | 6 | 0 | ✅ |
| T15-antibody-engineering | 11 | 8 | 3 | 8 | 0 | ✅ |
| T16-genome-assembly-QC | 12 | 8 | 3 | 8 | 2 | ❌ |
| T17-sequencing-QC-BAM-ATAC | 12 | 9 | 3 | 9 | 0 | ✅ |
| T18-methylation-epigenetics | 10 | 6 | 3 | 6 | 5 | ❌ |
| T19-ONT-long-read | 11 | 8 | 3 | 8 | 4 | ❌ |
| T20-AIRR-repertoire | 9 | 6 | 3 | 6 | 4 | ❌ |
| T21-tabular-ML-benchmark | 12 | 10 | 2 | 10 | 11 | ❌ |
| T22-clinical-statistics | 10 | 8 | 2 | 8 | 11 | ❌ |
| T23-QM9-MD-energetics | 9 | 6 | 3 | 6 | 3 | ❌ |
| T24-FCS-EDF-signals | 9 | 6 | 3 | 6 | 13 | ❌ |
| T25-Visium-spatial | 10 | 7 | 3 | 7 | 11 | ❌ |
| T27-NHANES-XPT-workflow | 10 | 9 | 1 | 9 | 7 | ❌ |

## 明细

### T04-protein-family-conservation（1 处）
- `s3` `msa_trim` 不认参数 `gap_threshold` — graph_contract

### T05-GEO-differential-expression（7 处）
- `s6` `limma_de` 不认参数 `fdr` — graph_contract
- `s6` `limma_de` 缺必填 `group_a` — graph_contract
- `s6` `limma_de` 缺必填 `group_b` — graph_contract
- `s6` `limma_de` 缺必填 `group_label` — graph_contract
- `s7` `gsea` 不认参数 `permutations` — graph_contract
- `s8` `ma_plot` 缺必填 `filename` — graph_contract
- `s9` `heatmap` 缺必填 `filename` — graph_contract

### T06-10x-PBMC-single-cell（8 处）
- `s4` `qc_metrics` 不认参数 `max_mito` — graph_contract
- `s4` `qc_metrics` 不认参数 `min_genes` — graph_contract
- `s4` `qc_metrics` 缺必填 `metrics` — graph_contract
- `s5` `counts_normalize` 不认参数 `log1p` — graph_contract
- `s5` `counts_normalize` 不认参数 `target_sum` — graph_contract
- `s7` `pca` 缺必填 `dim` — graph_contract
- `s8` `sc_knn_graph` 不认参数 `n_neighbors` — graph_contract
- `s11` `graph_pseudotime` 不认参数 `root_cluster` — graph_contract

### T07-1kGP-GWAS-PRS（24 处）
- `s5` `maf` 不认参数 `min_maf` — graph_contract
- `s5` `maf` 缺必填 `dim` — graph_contract
- `s6` `ld_prune` 缺必填 `dim` — graph_contract
- `s7` `genotype_pca` 缺必填 `maf` — graph_contract
- `s7` `genotype_pca` 缺必填 `max_variants` — graph_contract
- `s7` `genotype_pca` 缺必填 `output` — graph_contract
- `s8` `gwas_association` 不认参数 `covariates` — graph_contract
- `s8` `gwas_association` 缺必填 `field_dim` — graph_contract
- `s8` `gwas_association` 缺必填 `max_variants` — graph_contract
- `s8` `gwas_association` 缺必填 `min_maf` — graph_contract
- `s8` `gwas_association` 缺必填 `model` — graph_contract
- `s8` `gwas_association` 缺必填 `output` — graph_contract
- `s8` `gwas_association` 缺必填 `row_dim` — graph_contract
- `s8` `gwas_association` 缺必填 `value_field` — graph_contract
- `s9` `gwas_inflation` 缺必填 `output` — graph_contract
- `s9` `gwas_inflation` 缺必填 `statistic_dim` — graph_contract
- `s9` `gwas_inflation` 缺必填 `variant_dim` — graph_contract
- `s10` `prs_ld_clump` 不认参数 `kb` — graph_contract
- `s10` `prs_ld_clump` 不认参数 `r2` — graph_contract
- `s11` `prs` 不认参数 `thresholds` — graph_contract
- `s11` `prs` 缺必填 `weight_label` — graph_contract
- `s12` `roc_comparison` 缺必填 `score_a` — graph_contract
- `s12` `roc_comparison` 缺必填 `score_b` — graph_contract
- `s12` `roc_comparison` 缺必填 `target_label` — graph_contract

### T08-GM12878-HiC（4 处）
- `s5` `hic_contact_matrix` 不认参数 `normalize` — graph_contract
- `s7` `build_contacts` 不认参数 `bin` — graph_contract
- `s7` `build_contacts` 缺必填 `chromsizes` — graph_contract
- `s8` `pca` 缺必填 `dim` — graph_contract

### T09-MicrobiomeHD（9 处）
- `s3` `diversity` 缺必填 `dim` — graph_contract
- `s6` `anosim` 不认参数 `permutations` — graph_contract
- `s6` `anosim` 缺必填 `group_label` — graph_contract
- `s7` `aldex2` 不认参数 `fdr` — graph_contract
- `s7` `aldex2` 缺必填 `group_a` — graph_contract
- `s7` `aldex2` 缺必填 `group_b` — graph_contract
- `s7` `aldex2` 缺必填 `group_label` — graph_contract
- `s8` `leave_one_out` 缺必填 `effect_label` — graph_contract
- `s8` `leave_one_out` 缺必填 `variance_label` — graph_contract

### T10-TMT-proteomics（6 处）
- `s4` `peptide_mass` 不认参数 `tolerance_ppm` — graph_contract
- `s5` `psm_match` 不认参数 `fdr` — graph_contract
- `s6` `peptide_qvalue` 不认参数 `method` — graph_contract
- `s6` `peptide_qvalue` 缺必填 `decoy_label` — graph_contract
- `s6` `peptide_qvalue` 缺必填 `score_label` — graph_contract
- `s9` `ptm_occupancy` 不认参数 `site` — graph_contract

### T11-ZINC-docking（12 处）
- `s4` `structure_pdbqt_flexible_receptor` 不认参数 `ligand` — graph_contract
- `s5` `ligand_pdbqt_prepare` 不认参数 `ph` — graph_contract
- `s6` `vina_dock_batch` 不认参数 `box_center` — graph_contract
- `s6` `vina_dock_batch` 不认参数 `box_size` — graph_contract
- `s8` `vina_pose_cluster` 不认参数 `rmsd` — graph_contract
- `s9` `prioritize` 不认参数 `top` — graph_contract
- `s9` `prioritize` 缺必填 `by` — graph_contract
- `s9` `prioritize` 缺必填 `dim` — graph_contract
- `s9` `prioritize` 缺必填 `top_n` — graph_contract
- `s10` `roc_comparison` 缺必填 `score_a` — graph_contract
- `s10` `roc_comparison` 缺必填 `score_b` — graph_contract
- `s10` `roc_comparison` 缺必填 `target_label` — graph_contract

### T12-brain-MRI-volumetry（4 处）
- `s6` `image_connected_components` 不认参数 `connectivity` — graph_contract
- `s7` `variation_of_information` 缺必填 `label_a` — graph_contract
- `s7` `variation_of_information` 缺必填 `label_b` — graph_contract
- `s9` `anova` 缺必填 `group_label` — graph_contract

### T16-genome-assembly-QC（2 处）
- `s6` `assembly_ngx_curve` 缺必填 `output` — graph_contract
- `s9` `assembly_length_bins` 缺必填 `output` — graph_contract

### T18-methylation-epigenetics（5 处）
- `s5` `methylation_beta_value` 不认参数 `na_threshold` — graph_contract
- `s6` `methylation_m_value` 不认参数 `offset` — graph_contract
- `s7` `dmr_window_scan` 不认参数 `fdr` — graph_contract
- `s7` `dmr_window_scan` 不认参数 `window` — graph_contract
- `s9` `bisulfite_conversion_rate` 不认参数 `lambda_genome` — graph_contract

### T19-ONT-long-read（4 处）
- `s7` `fastq_quality_trim` 不认参数 `min_len` — graph_contract
- `s7` `fastq_quality_trim` 不认参数 `min_q` — graph_contract
- `s8` `fastq_gc_distribution` 缺必填 `output` — graph_contract
- `s10` `assembly_ngx_metrics` 缺必填 `output` — graph_contract

### T20-AIRR-repertoire（4 处）
- `s4` `bcr_clonotype` 不认参数 `cdr3_col` — graph_contract
- `s6` `tcr_diversity` 不认参数 `metrics` — graph_contract
- `s8` `rarefaction` 不认参数 `depths` — graph_contract
- `s8` `rarefaction` 缺必填 `depth` — graph_contract

### T21-tabular-ML-benchmark（11 处）
- `s3` `ml_train_test_split` 不认参数 `stratify` — graph_contract
- `s3` `ml_train_test_split` 不认参数 `test_size` — graph_contract
- `s4` `decision_tree_classifier` 缺必填 `target_label` — graph_contract
- `s5` `random_forest_classifier` 缺必填 `target_label` — graph_contract
- `s6` `ada_boost_classifier` 缺必填 `target_label` — graph_contract
- `s7` `knn` 不认参数 `k` — graph_contract
- `s7` `knn` 缺必填 `target_label` — graph_contract
- `s8` `classification_metrics` 缺必填 `target_label` — graph_contract
- `s9` `ml_learning_curve` 不认参数 `steps` — graph_contract
- `s10` `pca` 缺必填 `dim` — graph_contract
- `s12` `silhouette` 缺必填 `target_label` — graph_contract

### T22-clinical-statistics（11 处）
- `s3` `shapiro_wilk` 缺必填 `value_label` — graph_contract
- `s4` `levene` 缺必填 `group_label` — graph_contract
- `s5` `mann_whitney` 缺必填 `group_label` — graph_contract
- `s6` `brunner_munzel` 缺必填 `group_label` — graph_contract
- `s7` `linear_regression` 不认参数 `covariates` — graph_contract
- `s7` `linear_regression` 缺必填 `target_label` — graph_contract
- `s8` `logistic_regression` 缺必填 `target_label` — graph_contract
- `s9` `compare_groups` 不认参数 `tests` — graph_contract
- `s9` `compare_groups` 缺必填 `dim` — graph_contract
- `s9` `compare_groups` 缺必填 `group_dim` — graph_contract
- `s9` `compare_groups` 缺必填 `group_label` — graph_contract

### T23-QM9-MD-energetics（3 处）
- `s4` `rdkit_descriptors` 不认参数 `smiles_col` — graph_contract
- `s5` `rdkit_conformer_energy` 不认参数 `n_conformers` — graph_contract
- `s8` `interface_mmgbsa_delta` 不认参数 `ligand_resname` — graph_contract

### T24-FCS-EDF-signals（13 处）
- `s4` `flow_compensate` 不认参数 `matrix` — graph_contract
- `s5` `flow_gate` 不认参数 `gate` — graph_contract
- `s5` `flow_gate` 缺必填 `x_channel` — graph_contract
- `s5` `flow_gate` 缺必填 `x_max` — graph_contract
- `s5` `flow_gate` 缺必填 `x_min` — graph_contract
- `s5` `flow_gate` 缺必填 `y_channel` — graph_contract
- `s5` `flow_gate` 缺必填 `y_max` — graph_contract
- `s5` `flow_gate` 缺必填 `y_min` — graph_contract
- `s6` `flow_transform` 不认参数 `method` — graph_contract
- `s8` `seasonal_decompose` 缺必填 `value_label` — graph_contract
- `s9` `granger_causality` 不认参数 `maxlag` — graph_contract
- `s9` `granger_causality` 缺必填 `cause_label` — graph_contract
- `s9` `granger_causality` 缺必填 `effect_label` — graph_contract

### T25-Visium-spatial（11 处）
- `s4` `qc_metrics` 不认参数 `min_genes` — graph_contract
- `s4` `qc_metrics` 缺必填 `metrics` — graph_contract
- `s5` `counts_normalize` 不认参数 `target_sum` — graph_contract
- `s6` `sc_spatial_neighbors` 不认参数 `n_neighbors` — graph_contract
- `s6` `sc_spatial_neighbors` 缺必填 `field_dim` — graph_contract
- `s6` `sc_spatial_neighbors` 缺必填 `row_dim` — graph_contract
- `s7` `sc_spatial_domains` 缺必填 `field_dim` — graph_contract
- `s7` `sc_spatial_domains` 缺必填 `row_dim` — graph_contract
- `s9` `sc_spatial_variable_genes` 不认参数 `n_top` — graph_contract
- `s9` `sc_spatial_variable_genes` 缺必填 `field_dim` — graph_contract
- `s9` `sc_spatial_variable_genes` 缺必填 `row_dim` — graph_contract

### T27-NHANES-XPT-workflow（7 处）
- `s2` `join` 不认参数 `on` — graph_contract
- `s2` `join` 缺必填 `dim` — graph_contract
- `s3` `select` 不认参数 `columns` — graph_contract
- `s4` `describe` 不认参数 `group_by` — graph_contract
- `s5` `missing` 缺必填 `dim` — graph_contract
- `s8` `linear_regression` 缺必填 `target_label` — graph_contract
- `s9` `logistic_regression` 缺必填 `target_label` — graph_contract

## 高频问题参数名

| 参数 | 出现次数 |
|---|---|
| `fdr` | 4 |
| `permutations` | 2 |
| `min_genes` | 2 |
| `target_sum` | 2 |
| `n_neighbors` | 2 |
| `covariates` | 2 |
| `method` | 2 |
| `gap_threshold` | 1 |
| `max_mito` | 1 |
| `log1p` | 1 |
| `root_cluster` | 1 |
| `min_maf` | 1 |
| `kb` | 1 |
| `r2` | 1 |
| `thresholds` | 1 |
| `normalize` | 1 |
| `bin` | 1 |
| `tolerance_ppm` | 1 |
| `site` | 1 |
| `ligand` | 1 |

| 必填项 | 缺失次数 |
|---|---|
| `target_label` | 12 |
| `dim` | 10 |
| `group_label` | 8 |
| `output` | 7 |
| `field_dim` | 4 |
| `row_dim` | 4 |
| `group_a` | 2 |
| `group_b` | 2 |
| `filename` | 2 |
| `metrics` | 2 |
| `max_variants` | 2 |
| `score_a` | 2 |
| `score_b` | 2 |
| `effect_label` | 2 |
| `value_label` | 2 |
| `maf` | 1 |
| `min_maf` | 1 |
| `model` | 1 |
| `value_field` | 1 |
| `statistic_dim` | 1 |

## 4. 可复跑的校核工具（2026-11-30 增补）

`tools/route_lint.py` 把本文的静态审计固化下来，不需要引擎即可复跑：

```
python tools/route_lint.py            # 逐任务打印，写 docs/coverage/route_lint.json
```

它按 `library/registry.json` 的 `parameters_schema` 与 `inputs_arity` 检查每条 `route.json`，
四类判定：`unknown_op`/`unknown_reader`（id 不在 registry）、`unknown_param`（参数名臆造）、
`missing_required`（漏必填）、`arity_mismatch`（`in_` 接线数与描述符 arity 不符）。

最近一次结果：**25 条任务中 5 条零问题（T01/T02/T03/T15/T17），171 处问题**。
与第 1 节手写的 146 处的差别来自 `arity_mismatch`（例如 `T13 s10 annotation_completeness`
接 2 条输入但 arity=1；`T27 s8 linear_regression` 接 3 条但 arity=2），参数类问题与手写统计一致。
