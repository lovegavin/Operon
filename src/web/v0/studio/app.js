/* Operon 1.0.2 shell: one authenticated command surface (v0 HTTP API). */
"use strict";

const state = {
  token: sessionStorage.getItem("operon.token") || "",
  account: null,
  catalog: [],
  selected: null,
  graphs: [],
  capsules: [],
  plans: [],
  accounts: [],
  keys: [],
  graphSelected: null,
  modulePages: [],
  moduleCatalog: [],
  moduleActionNotice: null,
  modulesLoadSeq: 0,
  rootTargets: [],
  targetsLoadSeq: 0,
  targetsError: null,
  assetPlan: null,
  savedAssetLabels: new Map(),
  assetMessages: new Map(),
  fetchRead: null,
  assetSavedNoticeSeq: 0,
  // Last raw server snapshots. Language switches re-render these in place
  // instead of waiting for a refetch (old translated rows must not linger).
  profile: null,
  accountsLoaded: false,
  tokensLoaded: false,
  profileLoadSeq: 0,
  accountsLoadSeq: 0,
  tokensLoadSeq: 0,
  // A session generation invalidates every in-flight authenticated read or
  // mutation after logout/reset. Account/token mutations additionally use a
  // latest request sequence; one-time secret displays have their own epoch.
  sessionEpoch: 0,
  accountOpSeq: 0,
  tokenOpSeq: 0,
  tokenGeneration: 0,
  // Structured, non-secret transient notices. They are rendered from the
  // current language instead of caching a translated string that goes stale.
  profileNotice: null,
  computeUsage: null,
  usageSeq: 0,
  remoteNotice: null,
  remoteExpiryTimer: null,
  accountDetail: null,
  accountListError: null,
  tokenDetail: null,
  tokenListError: null,
  mcpServiceError: null,
  // The last root-status outcome is language-neutral render state. Keep it
  // separate from the last successful snapshot so a language switch can
  // repaint immediately without waiting for another /api/status round trip.
  status: null,
  statusOutcome: { kind: "idle" },
  statusSeq: 0,
};

const $ = (selector) => document.querySelector(selector);

const OPERATOR_CATEGORY_ICONS = {"statistics":["M184,72V56H80.65l53.6,67a8,8,0,0,1,0,10l-53.6,67H184V184a8,8,0,0,1,16,0v24a8,8,0,0,1-8,8H64a8,8,0,0,1-6.25-13l60-75-60-75A8,8,0,0,1,64,40H192a8,8,0,0,1,8,8V72a8,8,0,0,1-16,0Z","M188,72V52H72.32l58.8,73.5a4,4,0,0,1,0,5L72.32,204H188V184a4,4,0,0,1,8,0v24a4,4,0,0,1-4,4H64a4,4,0,0,1-3.12-6.5l62-77.5-62-77.5A4,4,0,0,1,64,44H192a4,4,0,0,1,4,4V72a4,4,0,0,1-8,0Z"],"quality_control":["M173.66,98.34a8,8,0,0,1,0,11.32l-56,56a8,8,0,0,1-11.32,0l-24-24a8,8,0,0,1,11.32-11.32L112,148.69l50.34-50.35A8,8,0,0,1,173.66,98.34ZM224,48V208a16,16,0,0,1-16,16H48a16,16,0,0,1-16-16V48A16,16,0,0,1,48,32H208A16,16,0,0,1,224,48ZM208,208V48H48V208H208Z","M170.83,101.17a4,4,0,0,1,0,5.66l-56,56a4,4,0,0,1-5.66,0l-24-24a4,4,0,0,1,5.66-5.66L112,154.34l53.17-53.17A4,4,0,0,1,170.83,101.17ZM220,48V208a12,12,0,0,1-12,12H48a12,12,0,0,1-12-12V48A12,12,0,0,1,48,36H208A12,12,0,0,1,220,48Zm-8,0a4,4,0,0,0-4-4H48a4,4,0,0,0-4,4V208a4,4,0,0,0,4,4H208a4,4,0,0,0,4-4Z"],"data":["M40,88H73a32,32,0,0,0,62,0h81a8,8,0,0,0,0-16H135a32,32,0,0,0-62,0H40a8,8,0,0,0,0,16Zm64-24A16,16,0,1,1,88,80,16,16,0,0,1,104,64ZM216,168H199a32,32,0,0,0-62,0H40a8,8,0,0,0,0,16h97a32,32,0,0,0,62,0h17a8,8,0,0,0,0-16Zm-48,24a16,16,0,1,1,16-16A16,16,0,0,1,168,192Z","M40,84H76.29a28,28,0,0,0,55.42,0H216a4,4,0,0,0,0-8H131.71a28,28,0,0,0-55.42,0H40a4,4,0,0,0,0,8Zm64-24A20,20,0,1,1,84,80,20,20,0,0,1,104,60ZM216,172H195.71a28,28,0,0,0-55.42,0H40a4,4,0,0,0,0,8H140.29a28,28,0,0,0,55.42,0H216a4,4,0,0,0,0-8Zm-48,24a20,20,0,1,1,20-20A20,20,0,0,1,168,196Z"],"visualization":["M224,200h-8V40a8,8,0,0,0-8-8H152a8,8,0,0,0-8,8V80H96a8,8,0,0,0-8,8v40H48a8,8,0,0,0-8,8v64H32a8,8,0,0,0,0,16H224a8,8,0,0,0,0-16ZM160,48h40V200H160ZM104,96h40V200H104ZM56,144H88v56H56Z","M224,204H212V40a4,4,0,0,0-4-4H152a4,4,0,0,0-4,4V84H96a4,4,0,0,0-4,4v44H48a4,4,0,0,0-4,4v68H32a4,4,0,0,0,0,8H224a4,4,0,0,0,0-8ZM156,44h48V204H156ZM100,92h48V204H100ZM52,140H92v64H52Z"],"omics":["M200,204.5V232a8,8,0,0,1-16,0V204.5a63.67,63.67,0,0,0-35.38-57.25l-48.4-24.19A79.58,79.58,0,0,1,56,51.5V24a8,8,0,0,1,16,0V51.5a63.67,63.67,0,0,0,35.38,57.25l48.4,24.19A79.58,79.58,0,0,1,200,204.5ZM160,200H72.17a63.59,63.59,0,0,1,3.23-16h72.71a8,8,0,0,0,0-16H83.46a63.71,63.71,0,0,1,14.65-15.08A8,8,0,1,0,88.64,140,80.27,80.27,0,0,0,56,204.5V232a8,8,0,0,0,16,0V216h88a8,8,0,0,0,0-16ZM192,16a8,8,0,0,0-8,8V40H96a8,8,0,0,0,0,16h87.83a63.59,63.59,0,0,1-3.23,16H107.89a8,8,0,1,0,0,16h64.65a63.71,63.71,0,0,1-14.65,15.08,8,8,0,0,0,9.47,12.9A80.27,80.27,0,0,0,200,51.5V24A8,8,0,0,0,192,16Z","M196,204.5V232a4,4,0,0,1-8,0V204.5a67.62,67.62,0,0,0-37.59-60.82L102,119.48a75.6,75.6,0,0,1-42-68V24a4,4,0,0,1,8,0V51.5a67.62,67.62,0,0,0,37.59,60.82l48.4,24.2A75.6,75.6,0,0,1,196,204.5Zm-36-.5H68a67.74,67.74,0,0,1,4.59-24h75.51a4,4,0,0,0,0-8H76.3a67.91,67.91,0,0,1,19.45-22.31A4,4,0,0,0,91,143.24,76.26,76.26,0,0,0,60,204.5V232a4,4,0,0,0,8,0V212h92a4,4,0,0,0,0-8ZM192,20a4,4,0,0,0-4,4V44H96a4,4,0,0,0,0,8h92a67.74,67.74,0,0,1-4.59,24H107.89a4,4,0,1,0,0,8H179.7a67.91,67.91,0,0,1-19.45,22.31,4,4,0,0,0,4.74,6.45A76.26,76.26,0,0,0,196,51.5V24A4,4,0,0,0,192,20Z"],"machine_learning":["M160,112h48a16,16,0,0,0,16-16V48a16,16,0,0,0-16-16H160a16,16,0,0,0-16,16V64H128a24,24,0,0,0-24,24v32H72v-8A16,16,0,0,0,56,96H24A16,16,0,0,0,8,112v32a16,16,0,0,0,16,16H56a16,16,0,0,0,16-16v-8h32v32a24,24,0,0,0,24,24h16v16a16,16,0,0,0,16,16h48a16,16,0,0,0,16-16V160a16,16,0,0,0-16-16H160a16,16,0,0,0-16,16v16H128a8,8,0,0,1-8-8V88a8,8,0,0,1,8-8h16V96A16,16,0,0,0,160,112ZM56,144H24V112H56v32Zm104,16h48v48H160Zm0-112h48V96H160Z","M160,108h48a12,12,0,0,0,12-12V48a12,12,0,0,0-12-12H160a12,12,0,0,0-12,12V68H128a20,20,0,0,0-20,20v36H68V112a12,12,0,0,0-12-12H24a12,12,0,0,0-12,12v32a12,12,0,0,0,12,12H56a12,12,0,0,0,12-12V132h40v36a20,20,0,0,0,20,20h20v20a12,12,0,0,0,12,12h48a12,12,0,0,0,12-12V160a12,12,0,0,0-12-12H160a12,12,0,0,0-12,12v20H128a12,12,0,0,1-12-12V88a12,12,0,0,1,12-12h20V96A12,12,0,0,0,160,108ZM60,144a4,4,0,0,1-4,4H24a4,4,0,0,1-4-4V112a4,4,0,0,1,4-4H56a4,4,0,0,1,4,4Zm96,16a4,4,0,0,1,4-4h48a4,4,0,0,1,4,4v48a4,4,0,0,1-4,4H160a4,4,0,0,1-4-4Zm0-112a4,4,0,0,1,4-4h48a4,4,0,0,1,4,4V96a4,4,0,0,1-4,4H160a4,4,0,0,1-4-4Z"],"structure":["M220.27,158.54a8,8,0,0,0-7.7-.46,20,20,0,1,1,0-36.16A8,8,0,0,0,224,114.69V72a16,16,0,0,0-16-16H171.78a35.36,35.36,0,0,0,.22-4,36.11,36.11,0,0,0-11.36-26.24,36,36,0,0,0-60.55,23.62,36.56,36.56,0,0,0,.14,6.62H64A16,16,0,0,0,48,72v32.22a35.36,35.36,0,0,0-4-.22,36.12,36.12,0,0,0-26.24,11.36,35.7,35.7,0,0,0-9.69,27,36.08,36.08,0,0,0,33.31,33.6,35.68,35.68,0,0,0,6.62-.14V208a16,16,0,0,0,16,16H208a16,16,0,0,0,16-16V165.31A8,8,0,0,0,220.27,158.54ZM208,208H64V165.31a8,8,0,0,0-11.43-7.23,20,20,0,1,1,0-36.16A8,8,0,0,0,64,114.69V72h46.69a8,8,0,0,0,7.23-11.43,20,20,0,1,1,36.16,0A8,8,0,0,0,161.31,72H208v32.23a35.68,35.68,0,0,0-6.62-.14A36,36,0,0,0,204,176a35.36,35.36,0,0,0,4-.22Z","M218.14,161.93a4,4,0,0,0-3.86-.24,24,24,0,0,1-34.23-23.25,24,24,0,0,1,34.23-20.13A4,4,0,0,0,220,114.7V72a12,12,0,0,0-12-12H167a32,32,0,1,0-62.91-10.33A32.57,32.57,0,0,0,105,60H64A12,12,0,0,0,52,72v37a32,32,0,1,0-10.33,62.91A32.28,32.28,0,0,0,52,171v37a12,12,0,0,0,12,12H208a12,12,0,0,0,12-12V165.31A4,4,0,0,0,218.14,161.93ZM212,208a4,4,0,0,1-4,4H64a4,4,0,0,1-4-4V165.31a4,4,0,0,0-1.86-3.38,4,4,0,0,0-3.85-.24,24,24,0,0,1-34.24-20.13,24,24,0,0,1,34.24-23.25A4,4,0,0,0,60,114.7V72a4,4,0,0,1,4-4h46.69a4,4,0,0,0,3.62-5.71,24,24,0,0,1,20.13-34.24,24,24,0,0,1,23.25,34.24A4,4,0,0,0,161.31,68H208a4,4,0,0,1,4,4v37a32.57,32.57,0,0,0-10.33-.94A32,32,0,1,0,212,171Z"],"other":["M104,40H56A16,16,0,0,0,40,56v48a16,16,0,0,0,16,16h48a16,16,0,0,0,16-16V56A16,16,0,0,0,104,40Zm0,64H56V56h48v48Zm96-64H152a16,16,0,0,0-16,16v48a16,16,0,0,0,16,16h48a16,16,0,0,0,16-16V56A16,16,0,0,0,200,40Zm0,64H152V56h48v48Zm-96,32H56a16,16,0,0,0-16,16v48a16,16,0,0,0,16,16h48a16,16,0,0,0,16-16V152A16,16,0,0,0,104,136Zm0,64H56V152h48v48Zm96-64H152a16,16,0,0,0-16,16v48a16,16,0,0,0,16,16h48a16,16,0,0,0,16-16V152A16,16,0,0,0,200,136Zm0,64H152V152h48v48Z","M104,44H56A12,12,0,0,0,44,56v48a12,12,0,0,0,12,12h48a12,12,0,0,0,12-12V56A12,12,0,0,0,104,44Zm4,60a4,4,0,0,1-4,4H56a4,4,0,0,1-4-4V56a4,4,0,0,1,4-4h48a4,4,0,0,1,4,4Zm92-60H152a12,12,0,0,0-12,12v48a12,12,0,0,0,12,12h48a12,12,0,0,0,12-12V56A12,12,0,0,0,200,44Zm4,60a4,4,0,0,1-4,4H152a4,4,0,0,1-4-4V56a4,4,0,0,1,4-4h48a4,4,0,0,1,4,4ZM104,140H56a12,12,0,0,0-12,12v48a12,12,0,0,0,12,12h48a12,12,0,0,0,12-12V152A12,12,0,0,0,104,140Zm4,60a4,4,0,0,1-4,4H56a4,4,0,0,1-4-4V152a4,4,0,0,1,4-4h48a4,4,0,0,1,4,4Zm92-60H152a12,12,0,0,0-12,12v48a12,12,0,0,0,12,12h48a12,12,0,0,0,12-12V152A12,12,0,0,0,200,140Zm4,60a4,4,0,0,1-4,4H152a4,4,0,0,1-4-4V152a4,4,0,0,1,4-4h48a4,4,0,0,1,4,4Z"]};
const OPERATOR_CATEGORY_LABELS = {"statistics":["统计分析","Statistics"],"quality_control":["质量控制","Quality control"],"data":["数据整理","Data"],"visualization":["可视化","Visualization"],"omics":["组学分析","Omics"],"machine_learning":["机器学习","Machine learning"],"structure":["结构分析","Structural biology"],"other":["其他","Other"]};
const OPERATOR_CATEGORY_ALIASES = {"statistics":"statistics","statistical analysis":"statistics","statistical":"statistics","统计分析":"statistics","causal inference":"statistics","causal_inference":"statistics","analysis":"statistics","survival":"statistics","epidemiology":"statistics","quality control":"quality_control","质量控制":"quality_control","qc":"quality_control","data":"data","数据整理":"data","data preparation":"data","data processing":"data","visualization":"visualization","visualisation":"visualization","可视化":"visualization","omics":"omics","single cell":"omics","single_cell":"omics","transcriptomics":"omics","proteomics":"omics","proteomics ms":"omics","epigenomics":"omics","metagenomics":"omics","genome":"omics","genomics":"omics","genetics":"omics","genome annotation":"omics","genome editing":"omics","comparative genomics":"omics","population genetics":"omics","phylogenetics":"omics","sequence":"omics","microbiome":"omics","immunology":"omics","metabolomics":"omics","metabolism":"omics","metabolic modelling":"omics","microbial":"omics","epigenetics":"omics","表观遗传学":"omics","微生物组":"omics","machine learning":"machine_learning","机器学习":"machine_learning","ml":"machine_learning","structure":"structure","structural":"structure","chemistry":"structure","docking":"structure","ligand":"structure","antibody":"structure","protein":"structure","molecular":"structure","imaging":"structure","network":"other","other":"other","其他":"other"};
const OPERATOR_CATEGORY_BY_ID = {"acf":"statistics","ada_boost_classifier":"machine_learning","ada_boost_regressor":"machine_learning","additive_glm":"statistics","additive_spline_regression":"statistics","adf_test":"statistics","adjusted_mutual_info":"machine_learning","adjusted_rand":"machine_learning","adjusted_rand_index":"machine_learning","aft":"statistics","agglomerative":"machine_learning","aggregate":"data","agostino_skewness":"statistics","agostino_test":"statistics","aldex2":"omics","align_reads":"data","alignment_coverage":"quality_control","alignment_insert_size":"quality_control","allele_specific_methylation":"omics","alphafold2_batch_predict":"machine_learning","alphafold2_msa_search":"omics","alphafold2_predict":"machine_learning","alphafold2_rank_models":"structure","alternative_polyadenylation":"omics","amrfinder_plus":"omics","analyze_contacts":"statistics","ancom_bc":"omics","anderson_darling":"statistics","ani_from_kmers":"omics","annotate":"data","annotation_completeness":"omics","annotation_gaps":"statistics","annotation_gene_length":"omics","annotation_overlap_check":"omics","anosim":"omics","anova":"statistics","ansari_bradley":"statistics","anscombe_glynn":"statistics","anscombe_test":"statistics","antibody_cdr_graft":"machine_learning","antibody_cdr_hydrophobicity":"machine_learning","antibody_cdr_kabat":"machine_learning","antibody_cdr_length_profile":"machine_learning","antibody_cdr_motifs":"machine_learning","antibody_cdr_physchem":"machine_learning","antibody_cdr_redesign":"machine_learning","antibody_developability":"machine_learning","antibody_numbering_imgt":"machine_learning","antibody_numbering_kabat":"machine_learning","antifold_design":"machine_learning","antifold_score":"machine_learning","antismash_bgc":"omics","approx_entropy":"statistics","arch_lm":"statistics","arch_test":"statistics","arima":"statistics","assembly_contig_stats":"omics","assembly_contiguity":"omics","assembly_gap_stats":"omics","assembly_length_bins":"omics","assembly_ngx_curve":"omics","assembly_ngx_metrics":"omics","assembly_stats":"omics","atac_fragment_size":"quality_control","atac_peak_call":"quality_control","atac_peak_quality":"quality_control","atac_tss_enrichment":"quality_control","attach_info":"data","autoencoder_anomaly":"machine_learning","bai_perron":"statistics","bam_alignment_summary":"quality_control","bam_flagstat":"quality_control","bam_gene_bias":"omics","bam_gene_counts":"omics","bam_mapq_distribution":"quality_control","bam_read_length_stats":"quality_control","barnard_test":"statistics","barplot":"visualization","bartels_rank":"statistics","bartlett":"statistics","bartlett_sphericity":"statistics","bayesian_linear_regression":"statistics","bayesian_ridge_regressor":"machine_learning","bcr_clonotype":"omics","bds_test":"statistics","beta_regression":"statistics","betadisper":"statistics","betadiver":"omics","bh_adjust":"statistics","bhapkar_test":"statistics","bin":"data","binomial_test":"statistics","bioenv":"omics","birch":"machine_learning","bisulfite_conversion_rate":"omics","bland_altman":"statistics","boltz_affinity_summary":"machine_learning","boltz_complex_confidence":"machine_learning","boltz_predict":"machine_learning","bonett_seier":"statistics","bonferroni":"statistics","bootstrap_ci":"statistics","boschloo_exact":"statistics","box_cox":"data","box_m":"statistics","box_pierce":"statistics","boxplot":"visualization","bracken_reestimate":"omics","brennan_prediger":"statistics","breusch_godfrey":"statistics","breusch_pagan":"statistics","brier_score":"statistics","brown_forsythe":"statistics","brunner_munzel":"statistics","build_contacts":"data","by_adjust":"statistics","calibration_curve":"visualization","calibration_slope":"statistics","calinski_harabasz":"machine_learning","canonical_correlation":"statistics","causal_forest_ate":"statistics","causal_forest_cate":"statistics","causal_forest_importance":"statistics","cca":"statistics","cdr3_properties":"omics","cell_communication":"omics","cell_cycle_score":"omics","chacko_test":"statistics","chain_coverage_summary":"omics","changepoint_pelt":"statistics","chao1":"omics","checkm_quality_parse":"omics","chi_square":"statistics","chi_square_gof":"statistics","chisq_gof":"statistics","chisq_out_test":"statistics","chow_test":"statistics","chromatin_state_segmentation":"omics","circrna_detect":"omics","classification_metrics":"statistics","cliffs_delta":"statistics","cluster_axis":"statistics","cnn_image_classifier":"machine_learning","cochran_armitage":"statistics","cochran_c_test":"statistics","cochran_q":"statistics","coding_variant_filter":"omics","codon_adaptation":"omics","codon_design_qc":"omics","codon_gc_harmonize":"omics","codon_optimize":"omics","codon_usage":"omics","codon_usage_bias":"omics","coexpression_modules":"omics","cohens_d":"statistics","cohens_h":"statistics","cohens_kappa":"statistics","colabfold_predict":"machine_learning","combat":"data","compare_groups":"statistics","complement_nb_classifier":"machine_learning","complex_clash_qc":"structure","concat":"data","concordance_correlation":"statistics","concordance_index":"statistics","conditional_logistic":"statistics","conditional_logit":"statistics","conformal_classification_sets":"machine_learning","conformal_split_regression":"machine_learning","confusion_matrix":"statistics","conger_kappa":"statistics","conover_test":"statistics","consensus_sequence":"quality_control","conserved_gene_order":"omics","construct_sequence_qc":"omics","cooks_distance":"statistics","cophenetic_correlation":"statistics","core_genome_size":"omics","correction":"statistics","correlation":"statistics","corresp":"statistics","correspondence_analysis":"statistics","counts_normalize":"omics","covratio":"statistics","cox_regression":"statistics","cox_stuart":"statistics","cox_stuart_test":"statistics","cramer_v":"statistics","cramer_von_mises":"statistics","crispr_array_detect":"omics","crispr_mit_specificity":"omics","cronbach_alpha":"statistics","cross_correlation":"statistics","cumulative_incidence":"statistics","cusum_chart":"statistics","cuzick":"statistics","cuzick_test":"statistics","davies_bouldin":"machine_learning","dbrda":"statistics","dbscan":"machine_learning","dca":"statistics","decision_curve":"statistics","decision_tree_classifier":"machine_learning","decision_tree_regressor":"machine_learning","deep_quantile_regressor":"machine_learning","deep_survival":"machine_learning","delong_auc":"statistics","deming_regression":"statistics","describe":"data","dfbetas":"statistics","dffits":"statistics","dfgls":"statistics","difference_in_differences":"statistics","difference_sign":"statistics","distance_correlation":"statistics","distance_matrix":"statistics","diversity":"statistics","diversity_simpson":"omics","dmr_window_scan":"omics","dotplot":"visualization","doublet_detect":"quality_control","doubly_robust_ate":"statistics","drop":"data","dunn_index":"machine_learning","dunn_test":"statistics","durbin_test":"statistics","durbin_watson":"statistics","dxy":"omics","effective_population_size":"omics","egger_test":"statistics","elastic_net_regressor":"machine_learning","engle_granger":"statistics","enrich_go":"statistics","enrichment_plot":"visualization","envfit":"statistics","epidemic_case_fatality":"statistics","epidemic_growth_rate":"statistics","epidemic_r0":"statistics","epidemic_seir_fit":"statistics","epidemic_sir_fit":"statistics","epitope_conservation":"omics","esm3_embedding":"machine_learning","esm3_fold":"machine_learning","esm3_inverse_folding":"machine_learning","esm3_sasa_prediction":"machine_learning","esm3_secondary_structure":"machine_learning","esm3_sequence_generation":"machine_learning","esm_embedding":"machine_learning","esm_embedding_autoencoder":"machine_learning","esm_embedding_isolation_forest":"machine_learning","esm_embedding_kmeans_silhouette":"machine_learning","esm_embedding_knn_density":"machine_learning","esm_embedding_linear_probe":"machine_learning","esm_embedding_mlp_probe":"machine_learning","esm_embedding_neighbors":"machine_learning","esm_embedding_outlier_scan":"machine_learning","esm_embedding_pca":"machine_learning","esm_embedding_pca_loadings":"machine_learning","esm_embedding_pca_reconstruction":"machine_learning","esm_embedding_ridge_probe":"machine_learning","esm_embedding_umap_projection":"machine_learning","esm_if_design":"machine_learning","esm_if_interface_redesign":"machine_learning","esm_if_masked_region_scan":"machine_learning","esm_if_mutation_scan":"machine_learning","esm_if_position_entropy":"machine_learning","esm_if_redesign":"machine_learning","esm_if_score":"machine_learning","esm_masked_marginal":"machine_learning","esm_pseudo_likelihood":"machine_learning","esm_variant_effect":"machine_learning","esmfold_predict":"machine_learning","eta_squared":"statistics","event_study":"statistics","ewma_chart":"statistics","exon_skipping":"omics","explode":"data","export_results":"data","extra_trees_classifier":"machine_learning","extra_trees_regressor":"machine_learning","factor_analysis":"machine_learning","faith_pd":"omics","fastq_adapter_scan":"quality_control","fastq_adapter_trim":"quality_control","fastq_deduplicate":"quality_control","fastq_duplication_profile":"quality_control","fastq_gc_distribution":"quality_control","fastq_overrepresented":"quality_control","fastq_quality_profile":"quality_control","fastq_quality_trim":"quality_control","fastq_stats":"quality_control","fba_flux_balance":"omics","fba_flux_distribution":"omics","fba_flux_variability":"omics","fba_gene_knockout":"omics","filter_by":"data","filter_min":"data","find_orfs":"statistics","fine_gray":"statistics","fisher_alpha":"omics","fisher_combined":"statistics","fisher_exact":"statistics","fleiss_kappa":"statistics","fligner_killeen":"statistics","fligner_kruskal":"statistics","fligner_wolfe":"statistics","flow_compensate":"quality_control","flow_gate":"quality_control","flow_transform":"data","flye_assemble":"omics","foldseek_align":"structure","foldseek_cluster":"structure","foldseek_search":"structure","forest_plot":"visualization","fowlkes_mallows":"machine_learning","friedman":"statistics","fst":"omics","fst_outlier_scan":"omics","g_test":"statistics","games_howell":"statistics","gamma_regression":"statistics","garch":"statistics","gaussian_mixture":"machine_learning","gaussian_process_regressor":"machine_learning","gaussian_random_projection":"machine_learning","gc_skew_profile":"omics","gcn_node_classifier":"machine_learning","gene_list_to_hits":"omics","gene_structure":"statistics","genome_alignment_stats":"omics","genome_cds_check":"omics","genome_gene_density":"omics","genome_intergenic_regions":"omics","genome_kmer_similarity":"omics","genome_kmer_spectrum":"omics","genome_mash_distance":"omics","genome_promoter_extract":"omics","genome_rearrangement":"omics","genome_rearrangement_summary":"omics","genome_synteny_blocks":"omics","genomic_selection_rrblup":"omics","genotype_allele_balance":"omics","genotype_call_rate_qc":"omics","genotype_filter":"omics","genotype_grm":"omics","genotype_mendelian_error":"omics","genotype_pca":"omics","genotype_pca_loadings":"omics","gff_feature_stats":"statistics","glmm_logistic":"statistics","go_gene_similarity":"omics","go_ic_profile":"omics","go_term_similarity":"omics","goldfeld_quandt":"statistics","goodman_kruskal_gamma":"statistics","gower_distance":"statistics","gradient_boosting_classifier":"machine_learning","gradient_boosting_regressor":"machine_learning","granger_causality":"statistics","graph_pseudotime":"omics","grubbs_test":"statistics","gsea":"omics","gsva_plage":"omics","gtdb_taxonomy_parse":"omics","gwas_association":"statistics","gwas_inflation":"statistics","gwas_top_hits":"statistics","gwet_ac1":"statistics","haplotype_blocks":"omics","haplotype_diversity":"omics","hardy_weinberg":"omics","harvey_collier":"statistics","hdbscan":"machine_learning","hdbscan_cluster":"machine_learning","heatmap":"visualization","heterozygosity":"omics","hic_contact_matrix":"omics","hic_distance_decay":"omics","hic_pair_stats":"omics","hidden_markov_viterbi":"machine_learning","hierarchical_clustering":"machine_learning","histogram":"visualization","hmm_baum_welch":"statistics","hmmer_domains":"omics","holm_adjust":"statistics","homogeneity_completeness_v_measure":"machine_learning","hosmer_lemeshow":"statistics","hotelling_t2":"statistics","huber_regressor":"machine_learning","humann_pathway_abundance":"omics","humann_pathway_collapse":"omics","hurst_exponent":"statistics","hvg":"omics","hwe":"quality_control","ibd_segments":"omics","ica":"machine_learning","ihs_selection":"omics","image_connected_components":"statistics","image_gaussian_blur":"structure","image_histogram_equalization":"statistics","image_otsu_threshold":"statistics","image_sobel_gradient":"statistics","impute":"data","indicator_species":"omics","integrated_brier_score":"statistics","integrated_discrimination_improvement":"statistics","interface_alanine_scan":"structure","interface_bsa":"machine_learning","interface_contact_map":"machine_learning","interface_distance_histogram":"machine_learning","interface_hbond_network":"machine_learning","interface_hotspots":"machine_learning","interface_hydrophobic_patch":"machine_learning","interface_mmgbsa_delta":"structure","interpro_domain_summary":"omics","interval_annotate":"omics","interval_censored_regression":"statistics","interval_coverage":"omics","interval_jaccard":"omics","interval_merge":"statistics","interval_overlap":"statistics","interval_stats":"statistics","intraclass_correlation":"statistics","intron_retention":"omics","inverse_gaussian_regression":"statistics","iptw_effect":"statistics","isoform_quantification_em":"omics","isolation_forest":"machine_learning","isolation_forest_anomaly":"machine_learning","isomap":"machine_learning","isotonic":"statistics","iv_2sls":"statistics","jarque_bera":"statistics","johansen":"statistics","join":"data","jonckheere_terpstra":"statistics","kalman_local_level":"statistics","kalman_smoother":"statistics","kaplan_meier":"visualization","kendall_tau":"statistics","kendall_w":"statistics","kernel_pca":"machine_learning","kernel_shap":"machine_learning","kmer_count":"statistics","kmo_test":"statistics","knn":"machine_learning","kpss_test":"statistics","kraken_kreport_parse":"omics","krippendorff_alpha":"statistics","kruskal":"statistics","ks_2samp":"statistics","lasso_regression":"machine_learning","ld_decay":"omics","ld_matrix":"omics","ld_prune":"quality_control","lda":"machine_learning","lda_classifier":"machine_learning","leave_one_out":"statistics","levene":"statistics","levene_test":"statistics","leverage":"statistics","lfq_median_normalize":"omics","lfq_quantile_normalize":"omics","liftover_intervals":"omics","liftover_variants":"omics","ligand_adduct_mz":"structure","ligand_brics_fragments":"structure","ligand_contact_profile":"machine_learning","ligand_dbe":"structure","ligand_efficiency":"machine_learning","ligand_exact_mass":"structure","ligand_formula_parse":"structure","ligand_isotope_pattern":"structure","ligand_mass_fraction":"structure","ligand_molecular_formula":"structure","ligand_nitrogen_rule":"structure","ligand_pdbqt_flexible":"structure","ligand_pdbqt_prepare":"structure","ligand_rgroup_decomposition":"structure","ligandmpnn_active_site_design":"machine_learning","ligandmpnn_design":"machine_learning","ligandmpnn_score":"machine_learning","ligandmpnn_side_chain_packing":"machine_learning","lightgbm_classifier":"machine_learning","lillie_test":"statistics","lilliefors_test":"statistics","limma_de":"omics","line":"visualization","linear_mixed_model":"statistics","linear_regression":"machine_learning","ljung_box":"statistics","locally_linear_embedding":"machine_learning","lof_outlier_score":"machine_learning","log_transform":"data","logistic_regression":"machine_learning","logrank_test":"statistics","lowess":"statistics","ma_plot":"visualization","mack_wolfe":"statistics","maf":"quality_control","mahalanobis_distance":"statistics","manhattan":"visualization","mann_kendall":"statistics","mann_whitney":"statistics","manova":"statistics","mantel":"statistics","mantel_haenszel":"statistics","mardia_test":"statistics","marker_score":"omics","mauchly_test":"statistics","mcnemar":"statistics","mds":"machine_learning","mediation_analysis":"statistics","meta_analysis":"statistics","meta_regression":"statistics","metabolite_adduct_annotation":"omics","metabolite_mass_match":"omics","metabolite_set_enrichment":"omics","metagenomics_bray_curtis":"omics","metagenomics_clr":"omics","metaphlan_profile_merge":"omics","metaphlan_profile_parse":"omics","methylation_beta_value":"omics","methylation_m_value":"omics","mhc_anchor_score":"omics","mhc_binding_motif":"omics","min_max_scale":"data","minibinder_interface":"machine_learning","mismatch_distribution":"omics","missing":"quality_control","ml_feature_ablation":"machine_learning","ml_grid_search":"machine_learning","ml_learning_curve":"machine_learning","ml_logistic_fit":"machine_learning","ml_partial_dependence":"machine_learning","ml_stratified_folds":"machine_learning","ml_train_test_split":"machine_learning","mlp_classifier":"machine_learning","mlp_regressor":"machine_learning","mlst_typing":"omics","module_eigengenes":"omics","module_trait_correlation":"omics","mood_median":"statistics","mood_median_test":"statistics","mood_scale":"statistics","moran":"statistics","morisita":"omics","moses_test":"statistics","motif_discovery_em":"omics","motif_enrichment":"omics","motif_scan":"statistics","motif_scan_pwm":"omics","mrpp":"omics","ms1_feature_detect":"omics","ms1_isotope_pattern":"omics","ms2_cosine_similarity":"omics","ms2_spectral_angle":"omics","ms_missing_filter":"omics","msa_column_stats":"omics","msa_consensus":"omics","msa_identity_matrix":"omics","msa_trim":"omics","multinomial_logit":"statistics","multinomial_nb_classifier":"machine_learning","mutational_signature_decomposition":"omics","mutual_information":"machine_learning","negative_binomial_regression":"statistics","neighbor_joining":"omics","nelson_aalen":"statistics","nemenyi_test":"statistics","nestedness":"statistics","net_reclassification_improvement":"statistics","network_centrality":"other","network_communities":"other","network_summary":"other","nmds":"statistics","nmf":"machine_learning","normalize":"data","normalized_mutual_info":"machine_learning","normalizing_flow_density":"machine_learning","normaltest":"statistics","nucleosome_positioning":"omics","nucleotide_diversity":"omics","nucleotide_transformer_embedding":"machine_learning","nucleotide_transformer_variant_effect":"machine_learning","numeric_gini_coefficient":"statistics","odds_ratio":"statistics","openfold_predict":"machine_learning","optics":"machine_learning","ora":"omics","order_axis":"data","ordinal_logistic":"statistics","ortholog_cluster":"omics","pacf":"statistics","paga_connectivity":"omics","page_test":"statistics","pains_filter":"machine_learning","pair_confusion_matrix":"machine_learning","pairwise_alignment":"omics","pam":"statistics","pangenome_curve":"omics","pangenome_matrix":"omics","partial_correlation":"statistics","partial_mantel":"statistics","particle_filter_bootstrap":"statistics","passing_bablok":"statistics","patristic_distance":"omics","patterson_fst":"omics","pca":"statistics","pca_loadings":"machine_learning","pcnm":"statistics","pcoa":"statistics","peak_annotate":"omics","peak_chrom_summary":"omics","peak_density_profile":"omics","peak_gap_stats":"omics","peak_merge":"omics","peak_nearest_gene":"statistics","peak_overlap_count":"omics","peak_overlap_matrix":"omics","peak_peak_distance":"omics","peak_signal_stats":"omics","peak_strand_bias":"omics","peak_summit_offset":"omics","peak_tss_distance":"omics","peak_tss_enrichment":"omics","peak_width_signal_correlation":"omics","peak_width_stats":"omics","pearson_test":"statistics","pedigree_inbreeding":"omics","peptide_coverage":"omics","peptide_fragment_ions":"omics","peptide_isotope_envelope":"omics","peptide_mass":"omics","peptide_modified_mass":"omics","peptide_qvalue":"omics","peptide_spectrum_annotation":"omics","periodogram":"statistics","permanova":"statistics","permutation_test":"statistics","pettitt_test":"statistics","pfam_architecture":"omics","phillips_perron":"statistics","phylo_ancestral":"omics","phylo_bootstrap":"omics","phylo_contrasts":"omics","phylo_distance_matrix":"omics","phylo_lambda":"omics","phylo_neighbor_joining":"omics","phylo_support_filter":"omics","phylo_support_summary":"omics","phylo_tree_distance":"omics","phylogenetics_gtr_likelihood":"omics","phylogenetics_jc69_likelihood":"omics","pileup_variants":"quality_control","pivot":"data","plasmid_contig_filter":"omics","pls_regression":"machine_learning","poisson_means_test":"statistics","poisson_regression":"statistics","poisson_test":"statistics","power_anova":"statistics","power_prop_test":"statistics","power_t_test":"statistics","power_transform":"data","precision_recall_curve":"statistics","press":"statistics","primer_design":"omics","primer_specificity":"omics","primer_tm":"omics","prioritize":"data","probit_regression":"statistics","procrustes":"statistics","prodigal_genes":"omics","propensity_score":"statistics","propensity_score_matching":"statistics","proportion_ci":"statistics","prosite_scan":"machine_learning","protein_aliphatic_index":"omics","protein_charge_curve":"omics","protein_composition":"omics","protein_digest":"omics","protein_er_retention":"omics","protein_extinction":"omics","protein_gravy_window":"omics","protein_inference":"omics","protein_instability":"omics","protein_kinase_motifs":"omics","protein_mitochondrial_targeting":"omics","protein_nglyc_sequons":"omics","protein_nls_motifs":"omics","protein_nuclear_export_signal":"omics","protein_properties":"omics","protein_pts1_signal":"omics","protein_rollup":"omics","proteinmpnn_bias_matrix":"machine_learning","proteinmpnn_bias_scan":"machine_learning","proteinmpnn_design":"machine_learning","proteinmpnn_design_cluster":"machine_learning","proteinmpnn_design_diversity":"machine_learning","proteinmpnn_design_profile":"machine_learning","proteinmpnn_ensemble_score":"machine_learning","proteinmpnn_hotspot_masked_design":"machine_learning","proteinmpnn_interface_design":"machine_learning","proteinmpnn_interface_redesign":"machine_learning","proteinmpnn_interface_scan":"machine_learning","proteinmpnn_interface_temperature_scan":"machine_learning","proteinmpnn_masked_design":"machine_learning","proteinmpnn_masked_interface_design":"machine_learning","proteinmpnn_masked_interface_score":"machine_learning","proteinmpnn_multi_model_consensus":"machine_learning","proteinmpnn_native_recovery_scan":"machine_learning","proteinmpnn_noise_robustness":"machine_learning","proteinmpnn_omit_design":"machine_learning","proteinmpnn_perplexity":"machine_learning","proteinmpnn_position_entropy":"machine_learning","proteinmpnn_probability_profile":"machine_learning","proteinmpnn_score":"machine_learning","proteinmpnn_temperature_ladder":"machine_learning","proteinmpnn_tied_design":"machine_learning","proteomics_ibaq":"omics","prs":"omics","prs_af_filter":"omics","prs_harmonize":"omics","prs_ld_clump":"omics","pseudobulk":"data","pseudotime_dpt":"omics","psm_balance":"statistics","psm_effect":"statistics","psm_match":"statistics","ptm_localization_score":"omics","ptm_occupancy":"omics","pwm_from_counts":"omics","pwm_information":"omics","pwm_scan":"omics","qc_metrics":"quality_control","qda":"machine_learning","qtl_interval_mapping":"omics","quade_test":"statistics","quantile_regression":"machine_learning","quantile_transform":"data","rainbow_test":"statistics","random_forest_classifier":"machine_learning","random_forest_regressor":"machine_learning","rank_axis":"data","rank_biserial":"statistics","rank_test":"statistics","rank_transform":"data","rarefaction":"omics","rda":"statistics","rdd":"statistics","rdkit_admet_rules":"machine_learning","rdkit_atom_environment_histogram":"machine_learning","rdkit_charge_profile":"machine_learning","rdkit_conformer_cluster":"machine_learning","rdkit_conformer_energy":"machine_learning","rdkit_descriptors":"machine_learning","rdkit_esol":"machine_learning","rdkit_fragment_overlap":"machine_learning","rdkit_fragment_profile":"machine_learning","rdkit_functional_group_counts":"machine_learning","rdkit_mcs":"machine_learning","rdkit_mcs_cluster":"machine_learning","rdkit_morgan_fingerprint":"machine_learning","rdkit_murcko_fingerprint":"machine_learning","rdkit_oral_bioavailability":"machine_learning","rdkit_pharmacophore_features":"machine_learning","rdkit_qed":"machine_learning","rdkit_reaction_pairwise_enumerate":"machine_learning","rdkit_reaction_smarts_apply":"machine_learning","rdkit_ring_systems":"machine_learning","rdkit_sa_score":"machine_learning","rdkit_scaffold":"machine_learning","rdkit_scaffold_diversity":"machine_learning","rdkit_scaffold_tree":"machine_learning","rdkit_similarity":"machine_learning","rdkit_smarts_matches":"machine_learning","rdkit_smiles_augment":"machine_learning","rdkit_tautomer":"machine_learning","recombination_rate":"omics","reduce":"statistics","reduce_axis":"statistics","redundancy_analysis":"statistics","regress":"statistics","regression_discontinuity":"statistics","relatedness":"omics","remove_batch_effect":"data","rename_dim":"data","renyi":"omics","reset_test":"statistics","resource_fetch":"data","resource_preflight":"data","restriction_digest":"omics","restriction_fragment_stats":"omics","restriction_sites":"omics","result_report":"data","reverse_complement":"omics","rfam_scan":"omics","rfdiffusion_design":"machine_learning","ridge_regression":"machine_learning","risk_ratio":"statistics","rmst":"statistics","rna_editing_detect":"omics","rna_structure_consensus":"omics","rna_structure_distance":"omics","rna_structure_features":"omics","robinson_foulds":"omics","robust_regression":"statistics","robust_scale":"data","roc_comparison":"statistics","roc_curve":"statistics","roh_detect":"omics","rscu_table":"omics","rt_alignment":"omics","runs_test":"statistics","sarima":"statistics","sarimax_forecast":"statistics","sasa_per_residue":"machine_learning","sc_batch_ilisi":"omics","sc_batch_kbet":"omics","sc_cluster_profile":"omics","sc_cnv_score":"omics","sc_deconvolution":"omics","sc_knn_graph":"omics","sc_leiden_cluster":"omics","sc_marker_specificity":"omics","sc_pseudobulk_de":"omics","sc_rank_genes":"omics","sc_spatial_domains":"omics","sc_spatial_neighbors":"omics","sc_spatial_variable_genes":"omics","scale_features":"data","scatter":"visualization","scheffe_test":"statistics","seasonal_decompose":"statistics","select":"data","selection_index":"omics","sen_slope":"statistics","sequence_aggregation_propensity":"omics","sequence_beta_propensity":"omics","sequence_cai":"omics","sequence_codon_adaptation":"machine_learning","sequence_complexity":"machine_learning","sequence_cpg_island":"machine_learning","sequence_cysteine_pairing":"omics","sequence_dinucleotide_frequency":"machine_learning","sequence_disorder_predictor":"omics","sequence_dnds":"omics","sequence_g4_quadruplex_scan":"omics","sequence_gc_profile":"omics","sequence_gc_skew_profile":"machine_learning","sequence_hydrophobic_moment":"omics","sequence_hydrophobicity_profile":"machine_learning","sequence_isoelectric_point":"omics","sequence_kmer_enrichment":"omics","sequence_kmer_profile":"machine_learning","sequence_liability_scan":"omics","sequence_net_charge":"omics","sequence_orf_finder":"omics","sequence_repeat_finder":"machine_learning","sequence_restriction_sites":"omics","sequence_rna_accessibility":"omics","sequence_rna_cofold":"omics","sequence_rna_cofold_ensemble":"omics","sequence_rna_duplex":"omics","sequence_rna_ensemble":"omics","sequence_rna_fold":"omics","sequence_signal_peptide":"omics","sequence_signal_peptide_v2":"omics","sequence_stats":"statistics","sequence_tm_segments":"omics","sequence_transmembrane_topology":"omics","sgd_classifier":"machine_learning","sgd_regressor":"machine_learning","shapiro":"statistics","shapiro_francia":"statistics","shapiro_wilk":"statistics","siegel_tukey":"statistics","sign_test":"statistics","silhouette":"machine_learning","silhouette_samples":"machine_learning","silhouette_score":"machine_learning","simper":"omics","site_frequency_spectrum":"omics","skillings_mack":"statistics","smiles_standardize":"machine_learning","snk_test":"statistics","softmax":"data","somers_d":"statistics","specaccum":"omics","specpool":"omics","spectral_embedding":"machine_learning","spectral_entropy":"omics","spectrum_library_match":"omics","splicing_psi":"omics","spline_regression":"statistics","ssgsea":"omics","standardized_residuals":"statistics","stats_fdr":"statistics","storey_qvalue":"statistics","structure_altloc_inventory":"structure","structure_amide_pi_bonds":"machine_learning","structure_anm_modes":"structure","structure_aromatic_stacking":"machine_learning","structure_bfactor_profile":"machine_learning","structure_ca_distance_matrix":"machine_learning","structure_cation_pi":"machine_learning","structure_cavity_druggability":"structure","structure_cavity_lining":"structure","structure_cavity_scan":"machine_learning","structure_chi_angles":"machine_learning","structure_cis_peptides":"structure","structure_contact_order":"machine_learning","structure_contacts":"machine_learning","structure_convert_format":"structure","structure_disorder_profile":"structure","structure_disulfide_bonds":"machine_learning","structure_dockq":"structure","structure_domain_boundary":"structure","structure_dssp_segments":"structure","structure_extract_chain":"structure","structure_glycosylation_sites":"structure","structure_gnm_flexibility":"structure","structure_halogen_bond_scan":"machine_learning","structure_hbonds":"machine_learning","structure_helix_bend":"machine_learning","structure_helix_geometry":"machine_learning","structure_helix_helix_angle":"machine_learning","structure_interface_core":"structure","structure_interface_residue_energy":"structure","structure_lddt":"structure","structure_ligand_burial":"machine_learning","structure_ligand_clash":"machine_learning","structure_ligand_geometry_qc":"structure","structure_ligand_interaction_fingerprint":"structure","structure_ligand_pose_qc":"structure","structure_ligand_pose_rmsd":"structure","structure_ligand_redock_qc":"structure","structure_ligand_residue_map":"machine_learning","structure_ligand_strain":"structure","structure_md_communication_path":"structure","structure_md_conformational_clusters":"structure","structure_md_contact_occupancy":"structure","structure_md_dihedral_occupancy":"structure","structure_md_dssp_transitions":"structure","structure_md_free_energy_landscape":"structure","structure_md_hbond_lifetime":"structure","structure_md_hbond_occupancy":"structure","structure_md_interface_occupancy":"structure","structure_md_ligand_rmsd":"structure","structure_md_markov_states":"structure","structure_md_pca":"structure","structure_md_quasiharmonic_entropy":"structure","structure_md_rotamer_states":"structure","structure_md_salt_bridge_occupancy":"structure","structure_md_sasa_occupancy":"structure","structure_md_ss_occupancy":"structure","structure_md_tica":"structure","structure_metal_coordination":"machine_learning","structure_missing_residues":"structure","structure_openmm_energy":"structure","structure_openmm_md_rmsf":"structure","structure_openmm_md_stability":"structure","structure_packing_density":"machine_learning","structure_pae_summary":"structure","structure_paratope_predict":"structure","structure_pdbqt_flexible_receptor":"structure","structure_phi_psi":"machine_learning","structure_plddt_profile":"structure","structure_pocket_detect":"structure","structure_protonation_pka":"structure","structure_protonation_sites":"structure","structure_radius_of_gyration":"structure","structure_relax_openmm":"structure","structure_rmsd":"machine_learning","structure_salt_bridges":"machine_learning","structure_secondary_structure":"machine_learning","structure_ss_bridge_network":"machine_learning","structure_stack":"structure","structure_surface_hydrophobicity":"machine_learning","structure_tm_score":"structure","structure_trim":"structure","structure_zinc_sites":"structure","stuart_maxwell":"statistics","stuart_maxwell_test":"statistics","studentized_residuals":"statistics","svm_classifier":"machine_learning","svm_regressor":"machine_learning","synthetic_control":"statistics","tajimas_d":"omics","tamhane_t2":"statistics","taxon_abundance_collapse":"omics","tcr_diversity":"omics","theil_sen_regressor":"machine_learning","theil_u":"statistics","time_dependent_auc":"statistics","tmm_normalize":"data","tobit":"statistics","topic_lda":"machine_learning","tost_equivalence":"statistics","trajectory_gene_trends":"omics","transformer_classifier":"machine_learning","translate":"omics","transpose":"data","tree_balance":"omics","tree_consensus":"omics","tree_dating":"omics","tree_mrca":"omics","tree_outgroup_root":"omics","tree_parsimony_score":"omics","tree_prune_tips":"omics","tree_quartet_support":"omics","tree_robinson_foulds":"omics","tree_root_midpoint":"omics","tree_ultrametric":"omics","trnascan_se":"omics","truncated_svd":"machine_learning","tsallis":"omics","tsne":"machine_learning","ttest_one_sample":"statistics","ttest_paired":"statistics","tukey_hsd":"statistics","tukey_test":"statistics","turning_point":"statistics","turning_point_test":"statistics","umap":"machine_learning","unweighted_unifrac":"omics","upgma":"omics","uplift_qini_curve":"statistics","uplift_t_learner":"statistics","vae_anomaly":"machine_learning","van_waerden":"statistics","var_model":"statistics","var_test":"statistics","variance_ratio":"statistics","variant_consequence":"omics","variant_impact_summary":"omics","variation_of_information":"machine_learning","varimax_rotation":"statistics","varpart":"omics","vcf_concat":"omics","vcf_concordance":"omics","vcf_filter":"omics","vcf_hardy_weinberg":"omics","vcf_merge":"omics","vcf_normalize":"omics","vcf_relatedness":"omics","vcf_sample_stats":"omics","vcf_site_missingness":"omics","vcf_stats":"omics","vecm":"statistics","vhh_humanization_mutations":"machine_learning","vhh_humanization_score":"structure","vif":"statistics","vina_dock":"machine_learning","vina_dock_batch":"machine_learning","vina_dock_python":"structure","vina_pose_cluster":"machine_learning","vina_pose_rmsd":"structure","violin":"visualization","volcano":"visualization","von_neumann":"statistics","watterson_theta":"omics","weighted_kappa":"statistics","weighted_unifrac":"omics","welch_anova":"statistics","wgcna_soft_threshold":"omics","white_test":"statistics","wilcoxon":"statistics","winsorize":"data","woolf_test":"statistics","xgboost_regressor":"machine_learning","xic_extract":"omics","youden_index":"statistics","yuen_test":"statistics","zero_inflated_negative_binomial":"statistics","zero_inflated_poisson":"statistics","zivot_andrews":"statistics","zscore":"data"};
function operatorCategoryKey(category) {
  const text = String(category || "").trim().toLowerCase();
  if (!text) return "";
  const direct = OPERATOR_CATEGORY_ALIASES[text];
  if (direct) return direct;
  for (const [needle, key] of [["stat", "statistics"], ["causal", "statistics"], ["统计", "statistics"], ["quality", "quality_control"], ["control", "quality_control"], ["machine", "machine_learning"], ["learn", "machine_learning"], ["visual", "visualization"], ["plot", "visualization"], ["可视", "visualization"], ["omic", "omics"], ["genom", "omics"], ["transcript", "omics"], ["proteom", "omics"], ["epigen", "omics"], ["metagen", "omics"], ["microb", "omics"], ["sequence", "omics"], ["structure", "structure"], ["protein", "structure"], ["chem", "structure"], ["docking", "structure"], ["ligand", "structure"], ["antibody", "structure"], ["基因", "omics"], ["蛋白", "omics"], ["表观", "omics"]]) {
    if (text.includes(needle)) return key;
  }
  return "other";
}
function operatorCategoryFor(row) {
  const explicit = operatorCategoryKey(row && (row.category || row.group));
  if (explicit) return explicit;
  const id = row && row.id ? String(row.id) : "";
  const short = id.split(".").pop() || "";
  return OPERATOR_CATEGORY_BY_ID[short] || operatorCategoryKey(short);
}
function operatorCategoryIcon(key) {
  const paths = OPERATOR_CATEGORY_ICONS[key] || OPERATOR_CATEGORY_ICONS.other;
  return `<svg viewBox="0 0 256 256" aria-hidden="true" focusable="false">${paths.map((d) => `<path d="${d}"></path>`).join("")}</svg>`;
}
function operatorCategoryLabel(key) {
  const pair = OPERATOR_CATEGORY_LABELS[key] || OPERATOR_CATEGORY_LABELS.other;
  return currentLanguage() === "zh" ? pair[0] : pair[1];
}
function operatorIconHtml(row) {
  const key = operatorCategoryFor(row);
  return `<span class="op-icon op-${key}" title="${esc(operatorCategoryLabel(key))}">${operatorCategoryIcon(key)}</span>`;
}


function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (ch) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[ch]);
}

function pretty(value) {
  return JSON.stringify(value, null, 2);
}

// Preserve the root's number tokens in step comparisons and JSON previews.
function resultNumber(value, source) {
  if (typeof value !== "number" || (Math.abs(value) <= Number.MAX_SAFE_INTEGER && !Object.is(value, -0)))
    return value;
  if (!source || typeof JSON.rawJSON !== "function")
    throw new RangeError(L("请更新浏览器以准确显示结果数值。", "Update your browser to display result numbers exactly."));
  return JSON.rawJSON(source);
}

function parseAnalysisResult(text) {
  return JSON.parse(text, (key, value, context) => resultNumber(value, context?.source));
}

// Leave the original group name intact when copying it from a result.
function groupKeyClass(name) {
  return /^ | {2}| $/.test(name) ? "group-key-spaces" : "";
}

function resultScalar(value) {
  return JSON.isRawJSON?.(value) ? value.rawJSON : value;
}

// Order integer tokens without rounding neighboring means to the same double.
// Keep the original tokens for display and for verifying the frozen result.
function groupNumber(value) {
  if (Number.isFinite(value)) return value;
  if (!JSON.isRawJSON?.(value)) return;
  const token = value.rawJSON;
  if (/^-?\d+$/.test(token)) return BigInt(token);
  if (Number.isFinite(Number(token))) return Number(token);
}

function resultParser(command, args) {
  if (["analysis.draft", "analysis.save", "analysis.show", "analysis.trace", "analysis.import-graph", "analysis.inspect-capsule"].includes(command) ||
      (command === "analysis.preview" && args.expanded)) return parseCanvasReply;
  return ["analysis.run", "analysis.result", "analysis.group"].includes(command) ? parseAnalysisResult : undefined;
}

async function api(path, options = {}, parse) {
  const headers = { "content-type": "application/json", ...(options.headers || {}) };
  if (state.token) headers.authorization = `Bearer ${state.token}`;
  const response = await fetch(path, { ...options, headers });
  let document = null;
  try { document = parse ? parse(await response.text()) : await response.json(); } catch (error) {
    if (response.ok && parse) throw error;
    document = {};
  }
  if (!response.ok) {
    const detail = document.error && typeof document.error === "object" ? document.error : null;
    const code = detail ? detail.code : document.error;
    const message = document.message || (detail && detail.message) || `HTTP ${response.status}`;
    const error = new Error(message);
    error.code = code || "http_error";
    error.status = response.status;
    if (detail && detail.detail) error.detail = detail.detail;
    throw error;
  }
  return document;
}

function setConnection(ok, text) {
  const pill = $("#connection");
  pill.className = `pill ${ok ? "ok" : "bad"}`;
  pill.textContent = text;
}

function canManageAccounts() {
  // Only the owner manages the full roster. Other accounts can see their own row.
  const role = String(state.account && state.account.role || "").toLowerCase();
  return role === "owner";
}

function canUnlockByName() {
  return Boolean(state.token && state.account?.role === "admin" &&
    state.catalog.some(item => item.id === "account.unlock" && item.ticket === "command"));
}

function canAccessAdminPages() {
  return Boolean(state.account);
}

function hasCommand(id) {
  return Boolean(state.token && state.catalog.some(item => item.id === id));
}

function syncAccountNav() {
  assetRequests.sync();
  $("#root-audit-panel").hidden = !hasCommand("root.audit");
  $("#library-installer").hidden = !hasCommand("library-installer.install");
  $("#library-actions").hidden = !hasCommand("library-installer.uninstall");
  const owner = canManageAccounts();
  const menu = $("#menu-accounts");
  $("#topbar-accounts").hidden = !owner;
  menu.hidden = !owner && !canUnlockByName();
  menu.textContent = owner ? L("管理账户", "Manage accounts") : menu.hidden ? "" : L("解锁账户", "Unlock account");
  const adminPages = canAccessAdminPages();
  for (const link of document.querySelectorAll("#nav a")) {
    const href = link.getAttribute("href");
    if (href === "#/libraries") {
      link.hidden = !adminPages;
    }
  }
}

function toggleProfileMenu(open) {
  const menu = $("#profile-menu");
  const toggle = $("#profile-menu-toggle");
  if (!menu || !toggle) return;
  const show = open === undefined ? menu.hidden : Boolean(open);
  menu.hidden = !show;
  toggle.setAttribute("aria-expanded", show ? "true" : "false");
}

function resetSessionView() {
  // Drop every cache and open detail that belongs to the account that was
  // just signed out.  Without this, owner -> analyst kept the owner's root
  // targets (and their capsule dropdown) and old detail panels on screen.
  // The asset editor is a separate form with account-scoped capabilities;
  // clear its DOM and every capability flag before another principal signs in.
  state.sessionEpoch += 1;
  libraryStore.reset();
  assetRequests.reset();
  resetDeployment();
  resetFetchView();
  if ($("#credential-dialog").open) $("#credential-cancel").click();
  analysisPage.reset();
  resetAccountAuthorityView();
  state.tokenOpSeq += 1;
  state.tokenGeneration += 1;
  closeAssetPlanEditor();
  state.assetMessages.clear();
  state.selected = null;
  state.catalog = [];
  $("#root-audit-limit").value = "20";
  $("#root-audit-verify").checked = false;
  $("#library-status").hidden = true;
  $("#command-form").hidden = true;
  $("#command-fields").innerHTML = "";
  $("#command-title").textContent = "";
  $("#command-list").innerHTML = "";
  $("#command-filter").value = "";
  resetOperators();
  state.graphs = [];
  state.capsules = [];
  state.invalidCapsules = [];
  state.plans = [];
  state.accounts = [];
  state.keys = [];
  state.profile = null;
  state.profileNotice = null;
  resetComputeUsage();
  state.remoteNotice = null;
  clearTimeout(state.remoteExpiryTimer);
  $("#remote-add").disabled = false;
  state.accountDetail = null;
  state.accountListError = null;
  state.tokenDetail = null;
  state.tokenListError = null;
  state.accountsLoaded = false;
  state.tokensLoaded = false;
  state.profileLoadSeq += 1;
  state.accountsLoadSeq += 1;
  state.tokensLoadSeq += 1;
  state.graphSelected = null;
  state.modulePages = [];
  state.moduleCatalog = [];
  state.moduleActionNotice = null;
  state.rootTargets = [];
  $("#overview-analysis-hint").textContent = "";
  state.targetsError = null;
  state.assetPlan = null;
  state.assetFiles = null;
  state.assetFileEntries = [];
  state.assetFileEntry = null;
  state.assetLibraries = [];
  state.assetOperators = [];
  state.assetOperatorRead = null;
  state.assetLibraryRead = null;
  resetAssetCheck();
  state.editingAssetPlan = null;
  state.editingAssetPlanTarget = null;
  state.savedAssetPlans = [];
  state.savedAssetLabels.clear();
  state.assetPlansIncomplete = false;
  state.assetListFailed = false;
  renderPlanListWarning();
  state.assetSavedPlansRequestSeq = (state.assetSavedPlansRequestSeq || 0) + 1;
  state.assetResolving = state.assetUploadBusy = state.assetSaveBusy = state.assetPlanRunBusy = false;
  syncAssetActions();
  setExtractLabels();
  $("#asset-upload-submit").disabled = false;
  $("#asset-upload-status").hidden = true;
  $("#asset-plan-capsule").replaceChildren();
  state.assetHistoryUnavailable = 0;
  showHistoryWarning($("#asset-history-warning"), 0);
  $("#asset-plan-library").replaceChildren();
  $("#asset-dep-version-filter").replaceChildren();
  $("#asset-dependencies").replaceChildren();
  state.savedAssetTarget = "local";
  canvasGraphPool.rows = [];
  canvasGraphPool.loaded = false;
  canvasGraphPool.error = "";
  canvasGraphPool.search = "";
  canvasGraphPool.unavailable = 0;
  resetRevisionReview();
  canvasState.nodes = [];
  canvasState.edges = [];
  canvasState.history = [];
  canvasState.future = [];
  canvasState.selected = null;
  resetCanvasSession();
  canvasState.drag = null;
  canvasState.link = null;
  canvasState.graphs = [];
  state.capsuleGraphLoading = false;
  state.capsuleGraphError = "";
  resetCapsulePage();
  resetHistoryView();
  state.mcpService = null;
  state.mcpServiceError = null;
  state.status = null;
  state.statusOutcome = { kind: "idle" };
  state.statusSeq += 1;
  for (const selector of [
    "#account-detail", "#capsule-detail",
    "#operator-detail", "#library-detail", "#plan-detail",
    "#remote-workspace", "#workspace-identity", "#root-audit-detail", "#token-detail", "#modules-status",
  ]) {
    const node = $(selector);
    // Detail renderers use textContent (the secret/client-config receipt is
    // plain text, never HTML). Clear both storage slots: clearing only
    // innerHTML leaves the previous session's plaintext recipient visible in
    // the detached DOM after logout.
    if (node) { node.hidden = true; node.innerHTML = ""; node.textContent = ""; }
  }
  for (const selector of [
    "#account-rows",
    "#capsule-rows", "#library-rows", "#plan-rows", "#token-rows",
    "#profile-rows", "#remote-rows", "#root-audit-rows", "#operator-rows",
    "#asset-saved-rows", "#asset-operators", "#asset-deps-list",
    "#asset-resources-list", "#asset-file-rows", "#canvas-saved-rows", "#modules-root",
  ]) {
    const node = $(selector);
    if (node) node.innerHTML = "";
  }
  for (const selector of [
    "#account-status", "#profile-message", "#asset-status", "#asset-result",
    "#capsule-result", "#run-result", "#run-status", "#command-result", "#remote-status",
    "#root-status", "#library-status", "#asset-saved-status",
    "#asset-upload-status", "#asset-file-status",
    "#asset-saved-count", "#asset-operator-count", "#asset-deps-count",
    "#asset-deps-meta", "#asset-deps-foot", "#asset-deps-empty",
    "#asset-res-count", "#asset-res-empty", "#asset-file-summary",
    "#asset-editor-title", "#asset-plan-edit-summary", "#asset-editor-kind",
    "#asset-editor-note", "#asset-editor-access", "#asset-dep-editor-title",
    "#asset-dep-editor-meta", "#asset-dep-editor-selector",
    "#asset-saved-summary", "#asset-saved-access-note",
    "#token-status", "#mcp-service-state", "#mcp-service-url",
  ]) {
    const node = $(selector);
    if (node) node.textContent = "";
  }
  for (const selector of [
    "#profile-current-password", "#profile-new-password",
    "#profile-new-password-repeat", "#login-password",
    "#remote-name", "#remote-url", "#library-file", "#library-picker",
    "#asset-saved-id", "#asset-operator-filter", "#asset-dep-filter",
    "#asset-file-path",
    "#canvas-saved-search", "#capsule-graph-search", "#asset-upload-file",
    "#token-account", "#token-scope", "#token-expires",
  ]) {
    const node = $(selector);
    if (node) node.value = "";
  }
  syncLocalFile($("#asset-upload-file"));
  $("#token-preset").value = "analysis";
  $("#token-expires").value = "7d";
  syncTokenPreset();
  const tokenStatus = $("#token-status");
  if (tokenStatus) {
    delete tokenStatus.dataset.ownerGate;
    tokenStatus.hidden = true;
  }
  const showRevoked = $("#token-show-revoked");
  if (showRevoked) { showRevoked.checked = false; showRevoked.disabled = true; }
  // Keep owner-only token controls hidden until the next session's profile
  // gate explicitly proves owner access again.
  for (const selector of ["#token-issue-form", "#token-issue"]) {
    const node = $(selector);
    if (node) node.hidden = true;
  }
  const refreshTokens = $("#refresh-tokens");
  if (refreshTokens) refreshTokens.disabled = true;
  const mcpDisable = $("#mcp-service-disable");
  if (mcpDisable) mcpDisable.hidden = true;
  const mcpCard = $("#mcp-service-card");
  if (mcpCard) mcpCard.hidden = true;
  hideMcpClientConfig();
  refreshRootSelectors();
  toggleProfileMenu(false);
  $("#workspace-navigation").open = false;
  paintStatus(state.statusOutcome);
}

function showLogin() {
  resetSessionView();
  document.body.classList.remove("canvas-mode");
  $("#login-view").hidden = false;
  $("#app-view").hidden = true;
  $("#whoami").textContent = "";
  const identity = $("#menu-identity");
  if (identity) identity.textContent = "";
  $("#logout").hidden = true;
  const hideProfileToggle = $("#profile-menu-toggle");
  if (hideProfileToggle) hideProfileToggle.hidden = true;
  const hideProfileMenu = $("#profile-menu");
  if (hideProfileMenu) hideProfileMenu.hidden = true;
  syncAccountNav();
  $("#bootstrap-hint").hidden = true;
  $("#login-error").textContent = "";
  applyPageTitle("login");
}

function showApp() {
  $("#login-view").hidden = true;
  $("#app-view").hidden = false;
  $("#logout").hidden = false;
  const showProfileToggle = $("#profile-menu-toggle");
  if (showProfileToggle) showProfileToggle.hidden = false;
  $("#whoami").textContent = state.account ? state.account.username : "";
  const identity = $("#menu-identity");
  if (identity) identity.textContent = state.account ? state.account.username : "";
  syncAccountNav();
}

async function login(event) {
  event.preventDefault();
  $("#login-error").textContent = "";
  try {
    const request = api("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({
        account: $("#login-account").value.trim(),
        password: $("#login-password").value,
      }),
    });
    $("#login-password").value = "";
    const session = await request;
    // A successful login is a new authorization boundary, even when the
    // previous view did not go through the normal sign-out path.
    state.sessionEpoch += 1;
    resetDeployment();
    resetHistoryView();
    analysisPage.reset();
    state.tokenOpSeq += 1;
    state.tokenGeneration += 1;
    state.tokensLoadSeq += 1;
    state.profileLoadSeq += 1;
    resetAccountAuthorityView();
    state.catalog = [];
    state.token = session.token;
    state.account = session.account;
    sessionStorage.setItem("operon.token", session.token);
    await enterApp();
  } catch (error) {
    $("#login-error").textContent = `${b80ErrorBrief(error)}`;
  }
}

async function enterApp() {
  const epoch = state.sessionEpoch;
  showApp();
  paintStatus(state.statusOutcome);
  // Pages load their local compute-location snapshot on demand.
  await Promise.all([refreshStatus(), refreshCatalog(), refreshReceipts()]);
  if (epoch === state.sessionEpoch) route();
}

async function refreshStatus() {
  const epoch = state.sessionEpoch;
  try {
    const status = await api("/api/status");
    if (epoch !== state.sessionEpoch) return;
    $("#status-json").textContent = pretty(status);
    setConnection(true, "connected");
  } catch (error) {
    if (epoch !== state.sessionEpoch) return;
    if (error.status === 401) return signOutLocal();
    setConnection(false, error.code || "unreachable");
  }
}

async function refreshCatalog() {
  const epoch = state.sessionEpoch;
  try {
    const document = await api("/api/catalog");
    if (epoch !== state.sessionEpoch) return;
    state.catalog = document.commands || [];
    syncAccountNav();
    renderCatalog();
  } catch (_) { /* surface through status pill */ }
}

const COMMAND_LABELS = {
  "analysis.discover": ["查找算子并查看参数和要求", "Find operators and inspect their parameters and requirements"],
  "analysis.assets": ["检查胶囊或表格库所需的本地资产", "Check local assets required by a capsule or the table library"],
  "analysis.verify-assets": ["按资产计划核验本地文件", "Verify local files against an asset plan"],
  "analysis.stage-file": ["保存已核验的 M49 参考文件", "Save the verified M49 reference file"],
  "analysis.link": ["将已核验的文件硬链接到共享资产库", "Hardlink verified files into the shared asset library"],
  "analysis.group": ["在本根按列分组统计 CSV 数据", "Group and summarize CSV data on this root"],
  "analysis.import-csv": ["在本根保存 CSV 副本", "Save a CSV copy on this root"],
  "analysis.files": ["列出本账户保存的 CSV 文件和目录", "List CSV files and folders saved by this account"],
  "analysis.inspect": ["核对已保存 CSV 的大小和摘要", "Check the size and digest of a saved CSV file"],
  "analysis.draft": ["新建待审阅计算图（不覆盖已有图）", "Draft a new graph for review without replacing an existing graph"],
  "analysis.save": ["校验并保存分析图修订", "Validate and save an analysis graph revision"],
  "analysis.export-graph": ["导出计算图，不含本地文件名和输入数据", "Export graph without local filenames or input data"],
  "analysis.import-graph": ["校验计算图，所有输入留待本地绑定", "Validate graph and leave inputs unbound"],
  "analysis.show": ["查看指定的分析图修订", "View a saved analysis graph revision"],
  "analysis.check": ["检查已保存的图、算子及资产声明，不读取原始输入", "Check the saved graph, operators and asset declarations without reading raw inputs"],
  "analysis.build": ["用图修订和输入内容构建胶囊", "Build a capsule from a graph revision and supplied inputs"],
  "analysis.build-files": ["用图修订和已保存的文件构建胶囊", "Build a capsule from a graph revision and saved files"],
  "analysis.preview": ["在本地预览胶囊的输入和算子，不连接远端", "Preview capsule inputs and operators offline"],
  "analysis.review": ["核对远端登录、计算授权和可用额度，不发送胶囊", "Check remote sign-in, compute access and quota without sending the capsule"],
  "analysis.run": ["在本根立即运行胶囊", "Run a capsule now on this root"],
  "analysis.submit": ["将胶囊加入本根的后台队列", "Queue a capsule for background execution on this root"],
  "analysis.jobs": ["查看本机队列，展开详情可同时查看外发任务", "List local jobs and optionally include outgoing jobs in the expanded view"],
  "analysis.status": ["查看本地后台任务状态", "Check a local background job"],
  "analysis.cancel": ["取消本地后台任务", "Cancel a local background job"],
  "analysis.result": ["查看已记录的分析结果和运行步骤", "View recorded analysis results and steps"],
  "analysis.export": ["导出已核验的分析结果", "Export verified analysis results"],
  "analysis.list": ["查找分析图修订、胶囊和运行记录", "Find graph revisions, capsules and analysis runs"],
  "root.targets": ["查看本根和已保存的计算位置，不连接远端", "List this root and saved compute locations without connecting"],
  "graph.list": ["历史图列表（只读）。当前分析请用 analysis.list", "Historical graphs (read-only). Use analysis.list for current analyses"],
  "graph.show": ["历史图修订（只读）。当前分析请用 analysis.show", "Historical graph revision (read-only). Use analysis.show for current analyses"],
  "capsule.list": ["历史胶囊列表（只读）。当前分析请用 analysis.list", "Historical capsules (read-only). Use analysis.list for current analyses"],
  "run.status": ["历史运行状态（只读）。当前后台任务请用 analysis.status", "Historical run status (read-only). Use analysis.status for current background jobs"],
  "run.journal": ["历史运行日志（只读）。当前结果请用 analysis.result", "Historical run journal (read-only). Use analysis.result for current results"],
};
const COMMAND_FAMILY_ZH = {
  account: "账户", auth: "认证", elevated: "提权", "mcp-token": "MCP 令牌", module: "模块",
  mailbox: "邮箱", receipt: "回执", root: "根", operator: "算子", host: "主机", remote: "远端",
  graph: "图", capsule: "胶囊", "slot-installer": "槽位", "slot-build": "槽位构建",
  "library-installer": "算子库", "library-build": "算子库构建", run: "运行", env: "环境", asset: "资产",
  command: "命令", actions: "动作", status: "状态", version: "版本", help: "帮助", doctor: "自检",
};
const COMMAND_VERB_ZH = {
  list: "列出", create: "创建", delete: "删除", disable: "禁用", enable: "启用", reset: "重置",
  unlock: "解锁", password: "修改密码", recover: "恢复", bootstrap: "引导", "bootstrap-token": "生成引导令牌",
  issue: "签发", revoke: "撤销", adopt: "接管", detach: "分离", switch: "切换", show: "查看",
  backup: "备份", restore: "恢复", verify: "校验", install: "安装", uninstall: "卸载", build: "构建",
  "stage-file": "准备 M49 文件", "deploy-assets": "部署资产", "fetch-assets": "下载资产", "verify-assets": "校验资产",
  "fetch-status": "查看下载进度", search: "搜索", save: "保存", open: "打开", run: "运行", serve: "启动服务",
  describe: "查看说明", pages: "查看页面", help: "帮助", status: "查看状态", upgrade: "升级", update: "更新",
  stop: "停止", start: "启动", health: "健康检查", token: "签发令牌", rename: "重命名", export: "导出",
  "remove-capsule": "移除胶囊", "remove-library": "移除算子库",
  "uninstall-library": "卸载算子库", "uninstall-slot": "卸载槽位",
  "set-compute-limits": "设置计算额度", "compute-usage": "查看我的计算额度",
};
const ARG_ZH = {
  expanded: "展开详情", local_only: "仅本机任务",
  user: "用户名", username: "用户名", name: "名称", role: "角色", account: "账户", version: "版本",
  file: "文件", path: "路径", scope: "权限范围", expires: "有效期", json: "JSON 输出", token: "令牌",
  ticket: "一次性票据", source: "来源", out: "输出目录", library: "算子库", graph: "图", capsule: "胶囊",
  mode: "模式", force: "强制", yes: "确认", silent: "静默", host: "主机", port: "端口", week: "周",
  max_plan_bytes: "计划存储量（字节）", max_runs: "累计接收运行数", max_running: "同时运行数", step_budget: "累计算子步数",
};
function commandSummaries(command) {
  const labels = COMMAND_LABELS[command.id];
  if (Array.isArray(labels)) return labels;
  const parts = String(command.id || "").split(".");
  const family = COMMAND_FAMILY_ZH[parts[0]] || parts[0];
  const verb = COMMAND_VERB_ZH[parts[1]] || parts[1];
  return [verb ? family + "：" + verb : family, command.summary];
}
function argLabel(name) {
  if (currentLanguage() !== "zh") return name;
  const zh = ARG_ZH[name];
  return zh ? zh + " (" + name + ")" : name;
}

function renderCatalog() {
  const needle = $("#command-filter").value.trim().toLowerCase();
  const kindLabels = { query: "查询", invoke: "执行" };
  // Mutations use the location and capsule forms, which check the current
  // permissions and ask for confirmation before data leaves this workspace.
  const entries = state.catalog
    .filter(({ id }) => !["analysis.delegate", "analysis.collect", "analysis.cancel-remote", "analysis.request-assets",
      "analysis.asset-requests", "analysis.save-asset-request", "analysis.inspect-capsule",
      "analysis.import-capsule", "analysis.export-capsule", "analysis.compare"].includes(id))
    .filter(({ id }) => !id.startsWith("workspace.") && (!id.startsWith("remote.") || id === "remote.list"))
    .map(command => ({command, labels: commandSummaries(command)}));
  const rows = entries.filter(({command, labels}) => !needle ||
    [command.id, command.summary, ...labels].join(" ").toLowerCase().includes(needle));
  if (state.selected && !rows.some(({ command }) => command.id === state.selected.id)) {
    state.selected = null;
    const form = $("#command-form");
    if (form) form.hidden = true;
    const title = $("#command-title");
    if (title) title.textContent = "";
    const fields = $("#command-fields");
    if (fields) fields.innerHTML = "";
    const result = $("#command-result");
    if (result) result.textContent = "";
  }
  $("#command-list").innerHTML = rows.map(({ command, labels }) => `
    <li data-id="${esc(command.id)}">
      <span class="id">${esc(command.id)}</span>
      <span class="muted">${esc(L(...labels))}</span>
      <span class="badge">${esc(currentLanguage() === "zh" ? (kindLabels[command.kind] || "命令") : (command.kind || "command"))}</span>
    </li>`).join("") || `<li class="muted" role="status">${esc(L("没有匹配的命令。请清空筛选条件查看全部命令。", "No matching commands. Clear the filter to see all commands."))}</li>`;
}

const M49_REFERENCE_SHA256 = "c6ddcd90c728bc0c7a4996df9c3d4ff21242b8666c772f878db39fbe2f624fc1";

function commandObject(text) {
  let members = 0;
  let result;
  try {
    result = JSON.parse(text, (key, value, context) => {
      if (typeof value === "number") return canvasNumber(context?.source);
      if (value && typeof value === "object" && !Array.isArray(value)) members += Object.keys(value).length;
      return value;
    });
  } catch (error) {
    if (error instanceof RangeError && !JSON.rawJSON) throw error;
    throw new Error(L("请填写有效的 JSON 对象，数值必须可无损读取。", "Enter a valid JSON object with lossless numbers."));
  }
  if (!result || typeof result !== "object" || Array.isArray(result) || JSON.isRawJSON?.(result))
    throw new Error(L("请输入 JSON 对象。", "Enter a JSON object."));
  // Each unquoted colon is one member. Parsing merges duplicate keys, including escaped aliases.
  let quoted = false;
  for (let i = 0; i < text.length; i++) {
    if (quoted && text[i] === "\\") i++;
    else if (text[i] === '"') quoted = !quoted;
    else if (!quoted && text[i] === ":") members--;
  }
  if (members !== 0) throw new Error(L("JSON 对象包含重复的键。", "Duplicate key in JSON object."));
  return result;
}

function fieldValue(field) {
  const input = $(`#arg-${field.name}`);
  if (field.type === "boolean") return input.checked;
  const raw = input.tagName === "TEXTAREA" ? input.value : input.value.trim();
  if (field.type === "object") return !field.required && raw === "" ? undefined : commandObject(raw);
  if (input.dataset.jsonText !== undefined) commandObject(raw);
  if (raw === "") return undefined;
  if (field.type === "integer" && /^-?\d+$/.test(raw) && Number.isSafeInteger(Number(raw))) return Number(raw);
  return raw;
}

function openCommand(command) {
  state.selected = command;
  $("#command-form").hidden = false;
  const kindLabels = { query: L("查询", "query"), invoke: L("执行", "invoke") };
  const typeLabels = { string: L("文本", "string"), number: L("数字", "number"), integer: L("整数", "integer"), boolean: L("布尔", "boolean"), object: L("对象", "object"), array: L("列表", "array") };
  const label = currentLanguage() === "zh" || COMMAND_LABELS[command.id] ? L(...commandSummaries(command)) : "";
  $("#command-title").textContent = `${label ? label + " · " : ""}${command.id} — ${kindLabels[command.kind] || L("命令", "command")}`;
  $("#command-result").textContent = "";
  $("#command-fields").innerHTML = command.args.map((field) => {
    const label = `<label>${esc(argLabel(field.name))}${field.required ? " *" : ""} `
      + `<span class="muted">${esc(typeLabels[field.type] || L("值", "value"))}${field.enum ? ` (${esc(field.enum.join(", "))})` : ""}</span>`;
    if (field.type === "boolean") {
      return `${label}<input id="arg-${esc(field.name)}" type="checkbox"></label>`;
    }
    if (field.enum) {
      const options = field.enum.map((value) => `<option value="${esc(value)}">${esc(value)}</option>`).join("");
      return `${label}<select id="arg-${esc(field.name)}"><option value=""></option>${options}</select></label>`;
    }
    const jsonText = (["analysis.draft", "analysis.save", "analysis.export-graph"].includes(command.id) &&
      field.name === "graph") || (command.id === "analysis.import-graph" && field.name === "document") ||
      (command.id === "analysis.build" && field.name === "inputs");
    if (field.type === "object" || jsonText) {
      return `${label} · JSON<textarea id="arg-${esc(field.name)}" spellcheck="false"${jsonText ? " data-json-text" : ""}></textarea></label>`;
    }
    if (field.name === "csv" && ["analysis.group", "analysis.import-csv", "analysis.stage-file"].includes(command.id)) {
      const hint = L("选择 UTF-8 文件保留原换行（≤ 1 MiB），或输入文本（LF）。",
        "Choose a UTF-8 file to preserve line endings (≤ 1 MiB), or enter text (LF).");
      return canvasFileControl('id="arg-csv-file" accept=".csv,text/csv"', hint, hint) +
        `<button id="arg-csv-clear" type="button" hidden>${L("改用文本", "Use text")}</button>` +
        `${label}<textarea id="arg-csv" spellcheck="false"></textarea></label>`;
    }
    if (command.id === "analysis.group" && ["group", "value"].includes(field.name))
      return `<div class="analysis-columns">${label}<textarea id="arg-${field.name}" rows="1" spellcheck="false"></textarea></label></div>`;
    return `${label}<input id="arg-${esc(field.name)}"></label>`;
  }).join("") || `<p class="muted">${esc(L("该命令没有参数。", "This command takes no arguments."))}</p>`;
  if (command.id === "analysis.jobs") {
    const fields = $("#command-form").elements;
    const expanded = fields.namedItem("arg-expanded"), local = fields.namedItem("arg-local_only");
    const sync = () => {
      local.disabled = !expanded.checked;
      if (local.disabled) local.checked = false;
    };
    expanded.addEventListener("change", sync);
    sync();
  }
  const picker = $("#arg-csv-file");
  if (picker) {
    const text = $("#arg-csv"), clear = $("#arg-csv-clear");
    function sync() {
      const file = picker.files[0];
      text.disabled = Boolean(file);
      clear.hidden = !file;
      $("#command-result").textContent = "";
      updateFileStatus(picker, file ? file.name : picker.getAttribute("aria-label"));
    }
    picker.addEventListener("change", sync);
    clear.addEventListener("click", () => { picker.value = ""; sync(); text.focus(); });
  }
}

async function runCommand(event) {
  event.preventDefault();
  const command = state.selected;
  if (!command) return;
  const output = $("#command-result");
  const epoch = state.sessionEpoch;
  const picker = $("#arg-csv-file");
  const file = picker?.files[0];
  if (picker?.dataset.busy) return;
  const current = () => epoch === state.sessionEpoch && command === state.selected &&
    picker === $("#arg-csv-file") && file === picker?.files[0];
  const args = {};
  if (picker) picker.dataset.busy = "true";
  output.textContent = "running…";
  try {
    for (const field of command.args) {
      const value = fieldValue(field);
      if (value !== undefined && value !== "") args[field.name] = value;
    }
    if (file) {
      try { args.csv = await readGraphInput(file, 1024 * 1024); }
      catch { throw new Error(L("请选择 1 MiB 以内的非空 UTF-8 文件。", "Choose a nonempty UTF-8 file up to 1 MiB.")); }
    }
    if (command.id === "analysis.stage-file") {
      const bytes = new TextEncoder().encode(args.csv || "");
      if (bytes.length !== 68 || args.sha256 !== M49_REFERENCE_SHA256 ||
          !crypto.subtle || await contentDigest(bytes) !== M49_REFERENCE_SHA256)
        throw new Error(L("无法核验 M49 对照表，未发送文件。", "Could not verify the M49 lookup. Nothing was sent."));
    }
    if (!current()) return;
    const document = await commandWithTicket(command.id, args);
    if (!current()) return;
    output.textContent = pretty(document);
    await refreshReceipts();
  } catch (error) {
    if (!current()) return;
    output.textContent = `${b80ErrorBrief(error)}`;
  } finally {
    if (picker) delete picker.dataset.busy;
  }
}

async function runQuery(command, args = {}) {
  const document = await api("/api/execute", {
    method: "POST",
    body: JSON.stringify({ command, args }),
  }, resultParser(command, args));
  if (!document.ok) {
    const error = new Error((document.error && document.error.message) || "command failed");
    error.code = (document.error && document.error.code) || "command_failed";
    if (document.error?.detail) error.detail = document.error.detail;
    throw error;
  }
  return document.result || {};
}

async function uploadPlan(document, name) {
  return api("/api/plans", {
    method: "POST",
    body: JSON.stringify(name ? { document, name } : { document }),
  });
}

// Selectable implementations come from the same catalog as the canvas.
// See docs/protocol/operator-library.md and docs/protocol/operator.md.
const OPERATOR_PAGE_SIZE = 40;
const catalogDefaults = () => ({source: "installed", category: "", page: 0});
const operatorView = {catalog: null, notice: null, selected: null, version: "", ...catalogDefaults(), request: 0};

function resetOperators() {
  operatorView.request++;
  operatorView.catalog = operatorView.notice = operatorView.selected = null;
  Object.assign(operatorView, catalogDefaults());
  operatorView.version = $("#operator-search").value = "";
  renderOperatorList();
}

// Operator identity is defined in docs/protocol/operator.md and graph.md.
function validBinding(op) {
  return op && typeof op === "object" && !Array.isArray(op) &&
    !Object.hasOwn(op, "name") && !Object.hasOwn(op, "version") &&
    [op.library_id, op.library_version, op.operator_id].every(s => typeof s === "string" && s.trim() !== "");
}

function operatorBinding({library_id, library_version, operator_id}) {
  return {library_id, library_version, operator_id};
}

function sameBinding(a, b) {
  return validBinding(a) && validBinding(b) && a.library_id === b.library_id &&
    a.library_version === b.library_version && a.operator_id === b.operator_id;
}

function libraryLabel(op) {
  return op.library_id + "@" + op.library_version;
}

function bindingKey(op) {
  return libraryLabel(op) + ":" + op.operator_id;
}

function bindingLabel(op) {
  return op.operator_id + " · " + libraryLabel(op);
}

function catalogName(library, id) {
  const prefix = library + ".";
  return id.startsWith(prefix) && id.length > prefix.length ? id.slice(prefix.length) : id;
}

function officialCatalog(catalog) {
  const index = catalog?.official_catalog;
  const text = v => typeof v === "string" && v.trim();
  const valid = (rows, key) => Array.isArray(rows) && rows.every(row => text(row?.[key]) &&
    typeof row.title === "string" && (row.category == null || typeof row.category === "string"));
  return text(index?.library_id) && text(index.library_version) &&
    valid(index.operators, "operator_id") && valid(index.readers, "id") ? index : null;
}

function catalogPage(view, rows, size) {
  const pages = Math.max(1, Math.ceil(rows.length / size));
  const page = view.page = Math.max(0, Math.min(view.page, pages - 1));
  return {pages, page, visible: rows.slice(page * size, (page + 1) * size)};
}

function catalogSearch(value) {
  const words = value.trim().toLowerCase().split(/\s+/).filter(Boolean);
  return text => words.every(word => text.includes(word));
}

function catalogCategory(category) {
  if (!category) return "";
  const key = category.toLowerCase();
  const exact = Object.values(OPERATOR_CATEGORY_LABELS).find(pair => pair.some(s => s.toLowerCase() === key));
  return exact ? L(...exact) : category;
}

function elementBinding({dataset}) {
  return {library_id: dataset.library, library_version: dataset.version, operator_id: dataset.operator};
}

const TABLE_RELEASE = "1.4.1";
const FORM_TABLE_RELEASES = [TABLE_RELEASE, "1.4.0", "1.3.0", "1.2.0"];

function tableOperator(op, id) {
  return [...FORM_TABLE_RELEASES, "1.1.0", "1.0.2"].some(library_version =>
    sameBinding(op, {library_id:"tables", library_version, operator_id:id}));
}

const groupingOperator = op => tableOperator(op, "table.group") || tableOperator(op, "table.m49_region");

// Read the declaration directly. See docs/protocol/operator.md and graph.md.
function formCounts(op) {
  const count = ports => Object.values(ports || {}).filter(type => type === "form").length;
  return {inputs:count(op?.inputs), outputs:count(op?.outputs)};
}

function catalogRole(op) {
  const {inputs, outputs} = formCounts(op);
  const raw = Object.values(op?.inputs || {});
  const values = Object.values(op?.outputs || {});
  if (!raw.length || raw.some(t => t !== (inputs ? "form" : "text")) ||
      values.some(t => !["form", "json", "text"].includes(t))) return "invalid";
  if (values.includes("text")) return inputs && !outputs ? "writer" : "invalid";
  if (!outputs) return "invalid";
  return inputs ? "compute" : "reader";
}

function formLabel(op) {
  const {inputs, outputs} = formCounts(op);
  return L(`Form 输入 ${inputs} · 输出 ${outputs}`, `Form inputs ${inputs} · outputs ${outputs}`);
}

function fileOutputs(graph, operators) {
  const files = new Map();
  const specs = new Map(graph.nodes.map(node =>
    [node.id, operators.find(op => sameBinding(op, node.operator))?.metadata]));
  for (const node of graph.nodes) {
    const spec = specs.get(node.id);
    if (catalogRole(spec) === "invalid" || Object.keys(node.inputs).length !== Object.keys(spec.inputs).length) return null;
    for (const [name, ref] of Object.entries(node.inputs)) {
      const [source, port, extra] = ref.split(".");
      if (extra !== undefined || !port || (source === "input"
        ? spec.inputs[name] !== "text" || graph.inputs[port]?.type !== "text"
        : spec.inputs[name] !== "form" || specs.get(source)?.outputs[port] !== "form")) return null;
    }
    if (catalogRole(spec) !== "writer") continue;
    for (const [port, type] of Object.entries(spec.outputs)) {
      if (type !== "text") continue;
      const source = node.id + "." + port;
      const aliases = Object.keys(graph.outputs).filter(key => graph.outputs[key] === source);
      for (const name of aliases.length ? aliases : [source]) files.set(name, source);
    }
  }
  return Object.keys(graph.outputs).every(name => files.get(name) === graph.outputs[name]) ? Object.fromEntries(files) : null;
}

function checkedFileOutputs(plan) {
  if (plan.run_supported === false || plan.operators.some(op => {
    const counts = formCounts(op.metadata);
    return counts.inputs !== op.form_counts?.inputs || counts.outputs !== op.form_counts?.outputs;
  })) return null;
  const files = fileOutputs(plan.graph, plan.operators);
  const listed = plan.writer_outputs;
  if (!files || !listed || typeof listed !== "object" || Array.isArray(listed) ||
      Object.keys(files).length !== Object.keys(listed).length ||
      !Object.keys(files).every(key => Object.hasOwn(listed, key) && listed[key] === files[key])) return null;
  return listed;
}

function installedGroup(catalog, op) {
  const role = catalogRole(op);
  if (role !== "invalid" && (!op.python_runtime || missingValidation(catalog, op))) return "historical";
  return role !== "invalid" && operatorUnsupported(catalog, op) ? "build" : role;
}

function inCatalogGroup(catalog, view, op) {
  return view.source === "installed" || view.source === installedGroup(catalog, op);
}

function validOperator(op) {
  return validBinding(op) && op.inputs && op.outputs &&
    op.parameters && Object.values(op.parameters).every(p => typeof p?.type === "string" && typeof p.required === "boolean") &&
    Array.isArray(op.environment) && Array.isArray(op.assets) &&
    (op.python_runtime === undefined || (typeof op.python_runtime?.version === "string" &&
      op.python_runtime.version.trim() && op.environment.includes(op.python_runtime.asset) &&
      op.assets.some(asset => asset?.id === op.python_runtime.asset && asset.required && /\.zip$/i.test(asset.mount)))) &&
    op.assets.every(asset => typeof asset?.mount === "string" && typeof asset.selector?.sha256 === "string");
}

async function loadOperators(selection = null) {
  const epoch = state.sessionEpoch;
  const request = ++operatorView.request;
  operatorView.catalog = operatorView.selected = null;
  operatorView.notice = ["正在加载算子…", "Loading operators…"];
  operatorView.page = 0;
  renderOperatorList();
  try {
    const catalog = await runQuery("analysis.discover");
    if (request !== operatorView.request || epoch !== state.sessionEpoch) return;
    const health = catalog.table_library;
    if (!Array.isArray(catalog.operators) || !catalog.operators.every(validOperator) ||
        !["absent", "incomplete", "invalid", "ready"].includes(health?.state) ||
        ![health.operators, health.missing, health.invalid].every(Array.isArray)) {
      throw new Error("Incomplete operator catalog");
    }
    operatorView.catalog = catalog;
    operatorView.notice = null;
    if (!catalog.operators.some(op => libraryLabel(op) === operatorView.version)) operatorView.version = "";
    if (selection) {
      const row = catalog.operators.find(op => sameBinding(op, selection));
      if (row) operatorView.selected = {row, metadata: row, description: operatorDescription(catalog, row)};
    }
  } catch (error) {
    if (request !== operatorView.request || epoch !== state.sessionEpoch) return;
    if (error.status === 401) return signOutLocal();
    operatorView.notice = ["无法读取算子列表，请刷新重试。", "Could not load operators. Refresh to retry."];
  }
  renderOperatorList();
}

function missingValidation(catalog, op) {
  return Boolean(catalog?.missing_validation?.some(item => sameBinding(item, op)));
}

function operatorUnsupported(catalog, op) {
  return catalog?.unsupported_operators?.some(item => sameBinding(item, op));
}

function operatorDescription(catalog, op) {
  return catalog.operator_descriptions?.find(item => sameBinding(item, op));
}

function formInfoTable(catalog) {
  const entries = Object.entries(catalog?.form_info || {}).filter(([key, item]) =>
    key && (item?.axis === null || typeof item?.axis === "string" && item.axis) &&
    typeof item.zh === "string" && item.zh && typeof item.en === "string" && item.en);
  if (!entries.length) return "";
  const language = currentLanguage();
  const binding = axis => axis === null ? L("整份 Form", "Form") : axis === "sample" ? L("样本轴", "Sample axis") : axis;
  return `<details class="form-info-table" data-no-i18n>
    <summary>${L("Form.info 全局关键字表", "Global Form.info keywords")}</summary>
    <table><thead><tr><th>${L("名称", "Name")}</th><th>${L("绑定位置", "Binding")}</th>
      <th>${L("含义与用法", "Meaning and use")}</th></tr></thead>
    <tbody>${entries.map(([key, item]) => `<tr><th scope="row"><code>${esc(key)}</code></th>
      <td>${esc(binding(item.axis))}</td>
      <td>${esc(item[language])}</td></tr>`).join("")}</tbody></table>
  </details>`;
}

function annotationNameHelp(catalog, op, name) {
  if (name !== "info_columns" || catalogRole(op) !== "reader" || operatorUnsupported(catalog, op)) return "";
  return `<div class="form-info-help" data-no-i18n>${L(
    "注释列不能与整份 Form 的属性完全同名（区分大小写）。数值列不受此限制。使用样本注释时，请核对含义和单位。",
    "Annotation column names must not exactly match Form-wide properties (case-sensitive). Numeric columns are unrestricted. Check the meaning and units of sample annotations."
  )}</div>`;
}

function executionUnavailable() {
  return L("当前根未获准运行这些算子，可查看冻结计划。",
    "Execution unavailable on this root. You can inspect the frozen plan.");
}

function operatorScope(catalog, op) {
  if (catalogRole(op) === "invalid") return L("端口不兼容，仅供查看", "Incompatible ports · View only");
  if (!op.python_runtime) return L("未声明 Python 运行时，仅供查阅", "No declared Python runtime · View only");
  if (missingValidation(catalog, op)) return L("缺少验证证据，仅供查阅", "No validation evidence · View only");
  return operatorUnsupported(catalog, op) ? L("可打包，未获准运行", "Execution unavailable") : "";
}

function operatorConflict(catalog) {
  const items = catalog?.ambiguous_operators;
  if (!items?.length) return "";
  const list = items.map(bindingLabel).join(", ");
  return L("以下实现有冲突，暂不可选。", "Unavailable due to an implementation conflict. ") + list;
}

function operatorBindingIssue(catalog, refs) {
  let warning = null;
  for (const op of refs) {
    const matches = item => sameBinding(item, op);
    const id = bindingLabel(op);
    if (catalog.ambiguous_operators?.some(matches)) {
      return {blocked: true, message: [id + " 存在实现冲突，请先处理算子库。", id + " has conflicting definitions. Check the installed libraries."]};
    }
    const installed = catalog.operators.find(matches);
    if (!installed) {
      return {blocked: true, message: [id + " 未安装，无法打包。", id + " is missing. Install it before building."]};
    }
    if (!installed.python_runtime) {
      return {blocked: true, message: [id + " 未声明 Python 运行时，仅供查阅。",
        id + " has no declared Python runtime and is available for inspection only."]};
    }
    if (missingValidation(catalog, op)) {
      return {blocked: true, message: [id + " 缺少科学验证证据，不能新建胶囊。已保存的胶囊仍可单独核验。",
        id + " lacks validation evidence for new capsules. Existing capsules can still be inspected."]};
    }
    if (operatorUnsupported(catalog, op)) {
      warning ??= {blocked: false, message: [id + " 可以保存和打包，在当前根未获准运行。",
        id + " · Execution unavailable on this root. You can save and build the graph."]};
    }
  }
  return warning;
}

function operatorSearch(value, operators) {
  // A full ID selects that operator across releases even when another operator's notes cite it.
  const id = value.trim().toLowerCase();
  if (id && operators.some(op => op.operator_id.toLowerCase() === id))
    return op => op.operator_id.toLowerCase() === id;
  const matches = catalogSearch(value);
  return (op, description) => matches(operatorSearchText(op, description));
}

function operatorSearchText(op, descriptions) {
  const help = Object.values(descriptions?.parameter_help || {}).flatMap(field =>
    [field.zh, field.en, ...(field.choices || []).flatMap(choice => [choice.value, choice.zh, choice.en])]);
  return [op.operator_id, libraryLabel(op), descriptions?.zh, descriptions?.en,
    descriptions?.form_info?.zh, descriptions?.form_info?.en,
    ...Object.keys(op.inputs), ...Object.keys(op.outputs), ...Object.keys(op.parameters), ...op.environment,
    ...(op.python_runtime ? ["Python", op.python_runtime.version] : []),
    ...op.assets.flatMap(asset => [asset.id, asset.mount, asset.selector.sha256]), ...help].join(" ").toLowerCase();
}

// The original library index is for browsing only. Never merge it into graph bindings.
function catalogSource(prefix, catalog, view, redraw) {
  const box = $("#" + prefix + "-sources"), category = $("#" + prefix + "-category");
  const search = $("#" + prefix + "-search");
  const index = officialCatalog(catalog);
  const installed = (catalog?.operators || []).filter(op => !view.version || libraryLabel(op) === view.version);
  const counts = {reader:0, compute:0, writer:0, build:0, invalid:0, historical:0};
  for (const op of installed) counts[installedGroup(catalog, op)]++;
  if (!catalog || (!index && ["operators","readers"].includes(view.source)) ||
      (["build","invalid","historical"].includes(view.source) && !counts[view.source])) Object.assign(view, catalogDefaults());
  const browsing = view.source === "operators" || view.source === "readers";
  const reader = view.source === "readers";
  box.hidden = !catalog;
  category.hidden = !browsing;
  const name = reader || view.source === "reader" ? L("搜索读取器","Search readers") :
    view.source === "writer" ? L("搜索写出器","Search writers") : L("搜索算子","Search operators");
  if (prefix === "operator") $("#operator-search-label").textContent = name;
  search.setAttribute("aria-label", name);
  search.placeholder = prefix === "canvas" ? name : browsing ?
    L("名称、标识或分类", "Name, ID or category") :
    L("名称、说明、端口或参数", "Name, description, port or parameter");
  if (!catalog) {
    box.onclick = category.onchange = null;
    box.replaceChildren();
    category.replaceChildren();
    return null;
  }
  const choices = browsing
    ? [["operators", L("原库算子","Operators"), index.operators.length],
       ["readers", L("原库读取器","Readers"), index.readers.length]]
    : [["reader", L("读取器","Readers"), counts.reader],
       ["compute", L("算子","Operators"), counts.compute],
       ["writer", L("写出器","Writers"), counts.writer]];
  const action = (key, label) => `<button type="button" class="ghost" data-source="${key}"
    aria-pressed="${view.source === key}">${label}</button>`;
  const tools = [action("installed", browsing ? L("返回已安装","Back to installed") : L("全部已安装","All installed"))];
  if (browsing) tools.push(`<small>${esc(libraryLabel(index))} · ${L("只读","Read only")}</small>`);
  else if (index) tools.push(action("operators", L("原库索引 · 只读","Index · Read only")));
  box.innerHTML = `<div class="catalog-choices">${choices.map(([id, label, count]) =>
    `<button type="button" class="ghost" data-source="${id}" aria-pressed="${view.source === id}">
      ${label} <strong>${count}</strong></button>`).join("")}</div>
    <div class="catalog-actions">${tools.join("")}</div>${!browsing && counts.build ?
      `<div class="catalog-actions">${action("build", L(`仅打包 ${counts.build} · 当前根不可运行`,
        `Build only · ${counts.build} cannot run here`))}</div>` : ""}
      ${!browsing && counts.historical ? `<div class="catalog-actions">${action("historical",
        L(`缺少验证证据 ${counts.historical} · 仅供查阅`, `No evidence · ${counts.historical} view only`))}</div>` : ""}
      ${!browsing && counts.invalid ? `<div class="catalog-actions">${action("invalid",
        L(`端口不兼容 ${counts.invalid} · 仅供查看`, `Incompatible ports · ${counts.invalid} view only`))}</div>` : ""}`;
  box.onclick = event => {
    const btn = event.target.closest("button[data-source]");
    if (!btn || btn.dataset.source === view.source) return;
    if (browsing !== ["operators","readers"].includes(btn.dataset.source)) search.value = "";
    Object.assign(view, {source:btn.dataset.source, category:"", page:0});
    redraw();
    box.querySelector('[aria-pressed="true"]')?.focus();
  };
  if (!browsing) return null;
  const rows = index[view.source], key = reader ? "id" : "operator_id";
  const categories = [...new Set(rows.map(row => row.category).filter(Boolean))].sort();
  if (!categories.includes(view.category)) view.category = "";
  const label = L("全部分类", "All categories");
  category.setAttribute("aria-label", label);
  category.replaceChildren(new Option(label, ""), ...categories.map(c => {
    const title = catalogCategory(c);
    return new Option(title === c ? c : title + " · " + c, c);
  }));
  category.value = view.category;
  category.onchange = () => {
    view.category = category.value;
    view.page = 0;
    redraw();
  };
  const matches = catalogSearch(search.value);
  const filtered = rows.filter(row => (!view.category || row.category === view.category) &&
    matches([row[key], row.title, row.category, catalogCategory(row.category), libraryLabel(index)].join(" ").toLowerCase()));
  const canvas = prefix === "canvas";
  const page = catalogPage(view, filtered, canvas ? 16 : OPERATOR_PAGE_SIZE);
  const tag = canvas ? "div" : "li";
  const html = page.visible.map(row => {
    const id = row[key];
    const title = [id, libraryLabel(index), row.title, row.category].filter(Boolean).join(" · ");
    return `<${tag} class="catalog-reference" data-reference="${esc(id)}" title="${esc(title)}" data-no-i18n>
      <strong>${esc(catalogName(index.library_id, id))}</strong>
      <span>${esc(row.title)}</span><small>${esc(catalogCategory(row.category))}</small></${tag}>`;
  }).join("") || `<${tag} class="muted small">${L("没有匹配的条目。","No matching entries.")}</${tag}>`;
  return {...page, html, total:rows.length, count:filtered.length};
}

function renderOperatorList() {
  const {catalog, notice, version, selected} = operatorView;
  const list = $("#operator-list"), status = $("#operator-status"), picker = $("#operator-version");
  const index = catalogSource("operator", catalog, operatorView, renderOperatorList);
  $("#operator-version-filter").hidden = Boolean(index);
  const all = catalog?.operators || [];
  const versions = [...new Set(all.map(libraryLabel))];
  picker.replaceChildren(new Option(L("全部库版本", "All library versions"), ""), ...versions.map(v => new Option(v, v)));
  picker.value = version;
  picker.disabled = !!index || !all.length;
  const matches = operatorSearch($("#operator-search").value, all);
  const matched = index ? [] : all.filter(op => inCatalogGroup(catalog, operatorView, op) &&
    (!version || libraryLabel(op) === version) &&
    matches(op, operatorDescription(catalog, op)));
  const {page, pages, visible} = index || catalogPage(operatorView, matched, OPERATOR_PAGE_SIZE);
  if (selected && (index || !visible.includes(selected.row))) operatorView.selected = null;
  renderOperatorDetail();
  list.innerHTML = index?.html ?? visible.map(op => `
    <li data-operator="${esc(op.operator_id)}" data-library="${esc(op.library_id)}" data-version="${esc(op.library_version)}" title="${esc(bindingLabel(op))}" role="button" tabindex="0">
      ${operatorIconHtml({id: op.operator_id})}
      <span class="id" data-no-i18n>${esc(op.operator_id)}</span>
      <span class="muted">${esc(operatorDescription(catalog, op)?.[currentLanguage()])}
        <small class="form-counts">${formLabel(op)}</small></span>
      <span class="badge">${esc([libraryLabel(op), operatorScope(catalog, op)].filter(Boolean).join(" · "))}</span>
    </li>`).join("");
  if (!index && all.length && !matched.length) {
    list.innerHTML = `<li class="muted">${L("没有匹配的算子，请调整搜索词或版本。",
      "No matching operators. Try another search or version.")}</li>`;
  }
  status.hidden = !notice && !catalog;
  status.textContent = notice ? L(...notice) : !catalog ? "" : index ?
    L(`仅供查阅，不能加入计算图 · 匹配 ${index.count} / ${index.total}`,
      `Read only, not available for graphs · ${index.count} of ${index.total}`) :
    L(`共 ${all.length} 个算子，匹配 ${matched.length} 个`, `${matched.length} of ${all.length} operators`);
  if (!index && catalog?.ambiguous_operators?.length) status.textContent += " · " + operatorConflict(catalog);
  $("#operator-page-info").textContent = !visible.length ? "" :
    L(`第 ${page + 1} / ${pages} 页`, `Page ${page + 1} of ${pages}`);
  $("#operator-prev").disabled = page === 0;
  $("#operator-next").disabled = page + 1 >= pages;
}

async function showOperator(binding) {
  const row = operatorView.catalog?.operators.find(op => sameBinding(op, binding));
  if (!row) return;
  const epoch = state.sessionEpoch;
  const selected = {row, notice: ["正在读取算子详情…", "Loading operator details…"]};
  operatorView.selected = selected;
  renderOperatorDetail();
  try {
    const result = await runQuery("analysis.discover", binding);
    if (epoch !== state.sessionEpoch || selected !== operatorView.selected) return;
    if (!Array.isArray(result.operators) || !result.table_library) throw new Error("Missing operator details");
    // Another installation may have changed while this page was open.
    if (JSON.stringify(result.table_library) !== JSON.stringify(operatorView.catalog.table_library) ||
        JSON.stringify(result.form_info) !== JSON.stringify(operatorView.catalog.form_info) ||
        missingValidation(result, row) !== missingValidation(operatorView.catalog, row) ||
        Boolean(operatorUnsupported(result, row)) !== Boolean(operatorUnsupported(operatorView.catalog, row)) ||
        JSON.stringify(operatorDescription(result, row)) !== JSON.stringify(operatorDescription(operatorView.catalog, row))) {
      return loadOperators(binding);
    }
    const [op] = result.operators;
    if (!result.operators.length) return loadOperators();
    if (result.operators.length !== 1 || !validOperator(op) || !sameBinding(op, binding)) {
      throw new Error("Mismatched operator details");
    }
    const proof = result.operator_validation;
    if (proof) {
      const raw = new TextEncoder().encode(proof.json);
      const evidence = JSON.parse(proof.json);
      if (!sameBinding(evidence.operator, op) || !Array.isArray(evidence.cases) || !evidence.cases.length ||
          !evidence.cases.every(validFrozenComparison) || raw.length !== proof.bytes || !assetDigest(proof.sha256) ||
          (crypto.subtle && await contentDigest(raw) !== proof.sha256)) throw new Error("Invalid validation evidence");
      if (epoch !== state.sessionEpoch || selected !== operatorView.selected) return;
      selected.validation = proof;
    }
    selected.notice = null;
    selected.metadata = op;
    selected.description = operatorDescription(result, op);
  } catch (error) {
    if (epoch !== state.sessionEpoch || selected !== operatorView.selected) return;
    if (error.status === 401) return signOutLocal();
    if (["library_invalid", "operator_ambiguous"].includes(error.code)) return loadOperators();
    selected.notice = ["无法读取算子详情，请刷新重试。", "Could not read operator details. Refresh to retry."];
  }
  renderOperatorDetail();
}

function renderOperatorDetail() {
  const selected = operatorView.selected;
  const detail = $("#operator-detail");
  detail.hidden = !selected;
  if (!selected || selected.notice) {
    detail.textContent = selected ? L(...selected.notice) : "";
    return;
  }
  const op = selected.metadata;
  const none = L("无", "None");
  const join = lines => lines.join(L("、", ", ")) || none;
  const ports = obj => join(Object.entries(obj).map(([key, kind]) => `${key} · ${kind}`));
  const additional = op.assets.filter(asset => asset.id !== op.python_runtime?.asset);
  const dependencies = additional.filter(asset => asset.mount.endsWith(".whl"));
  const resources = additional.filter(asset => !asset.mount.endsWith(".whl"));
  const formInfo = selected.description?.form_info?.[currentLanguage()];
  const parameterHelp = selected.description?.parameter_help || {};
  const rows = Object.entries(op.parameters).map(([name, spec]) => {
    const hint = parameterHelp[name];
    const help = hint?.[currentLanguage()] || spec.description || none;
    const choices = hint?.choices?.length ? `
      <ul class="operator-param-choices" aria-label="${L("可选值", "Choices")}" data-no-i18n>
        ${hint.choices.map(item => `<li><span>${esc(item[currentLanguage()])}</span>
          <code>${esc(item.value)}</code></li>`).join("")}
      </ul>` : "";
    return `
    <tr><td><code data-no-i18n>${esc(name)}</code></td><td>${esc(spec.type)}</td>
    <td>${spec.required ? L("必填", "Required") : L("可选", "Optional")}</td>
    <td>${esc(help)}${choices}${annotationNameHelp(operatorView.catalog, op, name)}</td></tr>`;
  }).join("");
  const params = rows
    ? `<table class="operator-param-table"><thead><tr><th>${L("参数", "Parameter")}</th>
       <th>${L("类型", "Type")}</th><th>${L("是否必填", "Required")}</th>
       <th>${L("说明", "Description")}</th></tr></thead><tbody>${rows}</tbody></table>`
    : `<p class="muted">${L("此算子没有声明参数。", "This operator declares no parameters.")}</p>`;
  const assets = op.assets.map(asset => `<div><dt>${esc(asset.id)}</dt><dd>${esc(asset.mount)}
    <br>SHA-256 <code>${esc(asset.selector.sha256)}</code></dd></div>`).join("");
  detail.innerHTML = `<div class="operator-detail-view">
    <p class="eyebrow">${L("算子详情", "Operator details")}</p>
    <h3 data-no-i18n>${esc(op.operator_id)} <span class="badge">${esc(libraryLabel(op))}</span></h3>
    <p class="muted">${esc(selected.description?.[currentLanguage()])}</p>
    ${catalogRole(op) === "invalid" ? `<p>${esc(operatorScope(operatorView.catalog, op))}</p>` :
      operatorUnsupported(operatorView.catalog, op) || missingValidation(operatorView.catalog, op) ? `<p>${esc(L(...operatorBindingIssue(operatorView.catalog, [op]).message))}</p>` : ""}
    <dl class="operator-detail-meta">
      <div><dt>Form</dt><dd class="form-counts">${formLabel(op)}</dd></div>
      <div><dt>${L("输入", "Inputs")}</dt><dd>${esc(ports(op.inputs))}</dd></div>
      <div><dt>${L("输出", "Outputs")}</dt><dd>${esc(ports(op.outputs))}</dd></div>
      <div><dt>${L("Python 运行时", "Python runtime")}</dt><dd>${op.python_runtime
        ? `${esc(op.python_runtime.version)} · ${esc(op.python_runtime.asset)}`
        : L("未声明，仅供查阅", "Undeclared, view only")}</dd></div>
      <div><dt>${L("第三方依赖", "Third-party packages")}</dt><dd>${esc(join(dependencies.map(asset => asset.id)))}</dd></div>
      <div><dt>${L("外部资源", "External resources")}</dt><dd>${esc(join(resources.map(asset => asset.id)))}</dd></div>
    </dl>
    ${formInfo ? `<div class="operator-form-info" data-no-i18n><h4>Form.info</h4><p>${esc(formInfo)}</p></div>` : ""}
    ${formInfoTable(operatorView.catalog)}
    <h4>${L("参数定义", "Parameters")}</h4>${params}
    <h4>${L("所需资产", "Required assets")}</h4>
    ${assets ? `<dl class="operator-detail-meta">${assets}</dl>` : `<p class="muted">${none}</p>`}
    ${selected.validation ? frozenValidation(selected, true) : ""}
    <details class="operator-raw-details"><summary>${L("查看技术详情（JSON）", "View technical details (JSON)")}</summary><pre class="operator-raw-json"></pre></details>
  </div>`;
  detail.querySelector(".operator-raw-json").textContent = pretty(op);
}


function assetMessage(el, text) {
  if (Array.isArray(text)) state.assetMessages.set(el, text);
  else state.assetMessages.delete(el);
  el.textContent = Array.isArray(text) ? L(...text) : text || "";
}

function assetStatus(text, error) {
  const el = $("#asset-status");
  el.hidden = !text;
  assetMessage(el, text);
  el.classList.toggle("error", Boolean(error));
}

// Compute placement never selects a different workspace.
function localRootRow() {
  return state.rootTargets.find((row) => row.local === true) || null;
}

// This view belongs only to the loaded account snapshot, including during language changes.
const locationCheck = Symbol("locationCheck");

function canReviewAt(row) {
  return !row.local && !row[locationCheck]?.invalid && currentRemoteSession(row) && (row.channel === "ssh" || row.channel === "loopback" ||
    (row.channel === "https" && row.transport_supported === true && !!serviceAddress(row.service_address)));
}

function canRunAt(row) {
  if (row.local === true) return row.selectable === true && row.state === "local";
  return row.channel === "https" && canReviewAt(row) && !!row[locationCheck]?.runnable &&
    row[locationCheck].runnable === $("#run-capsule").value;
}

function selectedRunTarget() {
  const target = $("#run-target").value;
  return state.rootTargets.find((row) => row.target === target && canRunAt(row));
}

function runTargetLabel(row) {
  return row.local ? L("本地工作空间", "Local workspace")
    : [row.name, row.channel, row.display_target, row.account].filter(Boolean).join(" · ");
}

function refreshRunTargets() {
  const select = $("#run-target");
  const previous = select.selectedOptions[0]?.dataset.identity;
  const local = localRootRow();
  const rows = local && canRunAt(local) ? state.rootTargets.filter(canRunAt) : [];
  const hint = rows.length ? L("选择计算位置", "Choose compute location") : L("没有可用的计算位置", "No compute locations available");
  select.replaceChildren(new Option(hint, ""));
  for (const row of rows) {
    const option = new Option(runTargetLabel(row), row.target);
    // A reused alias or a different account requires a new choice.
    option.dataset.identity = JSON.stringify([local.root_id, local.account, row.target, row.local,
      row.root_id, row.channel, row.service_address || row.display_target, row.account, row.state, row.session_expires_at]);
    select.add(option);
    if (previous === option.dataset.identity) option.selected = true;
  }
  select.disabled = !rows.length;
}

function refreshRunCapsules() {
  const select = $("#run-capsule");
  if (!select) return;
  const previous = select.value;
  // The capsule pool is account-visible and local. No other root's capsule
  // inventory is read or copied into this selector.
  const rows = Array.isArray(state.capsules) ? state.capsules : [];
  select.innerHTML = `<option value="">${esc(rows.length ? L("选择胶囊", "Select a capsule") : L("没有可用的胶囊", "No capsules available"))}</option>` + rows.map((row) => {
    const id = row.capsule_id;
    return `<option value="${esc(id)}">${esc(id)} · ${row.runs.length} ${L("次运行", "runs")}</option>`;
  }).join("");
  if (previous && Array.from(select.options).some((option) => option.value === previous)) select.value = previous;
}

function refreshRunComputeNodes() {
  const root = selectedRunTarget();
  const selected = state.capsules.find(row => row.capsule_id === $("#run-capsule").value);
  $("#run-capsule-start").disabled = runCapsuleInFlight || state.capsuleGraphLoading || !root ||
    !selected || selected.run_supported === false;
  const remote = root && !root.local;
  $("#run-capsule-start").textContent = remote ? L("核对并确认", "Review before sending") : L("运行胶囊", "Run capsule");
  const note = $("#run-hint");
  note.hidden = false;
  note.textContent = selected?.run_supported === false ? executionUnavailable()
    : state.targetsError ? b80ErrorBrief(state.targetsError)
    : !selected ? L("请选择胶囊。", "Choose a capsule.")
    : remote ? L("在本地核对目的根、数据范围和额度后再确认递交。", "Review the destination, data and quota here before confirming.")
    : !root && state.rootTargets.some(row => row[locationCheck]?.busy) ?
      L("正在核对远端账号和可用额度，未发送胶囊。", "Checking remote access and quota. No capsule sent.")
    : !root ? L("请选择计算位置。", "Choose a compute location.")
    : L("在本根运行。结果和后台任务可在分析页查看。", "Run on this root. View results and background jobs in analysis.");
}

function refreshRootSelectors() {
  refreshRunTargets();
  analysisPage.refreshTargets();
  renderLocations();
  if (typeof renderCapsuleGraphPicker === "function") renderCapsuleGraphPicker();
  refreshRunCapsules();
  refreshRunComputeNodes();
}

async function loadRootTargets() {
  const epoch = state.sessionEpoch;
  const seq = ++state.targetsLoadSeq;
  const current = () => epoch === state.sessionEpoch && seq === state.targetsLoadSeq;
  try {
    const document = await runQuery("root.targets");
    if (!current()) return;
    state.rootTargets = Array.isArray(document.targets) ? document.targets : [];
    state.targetsError = null;
  } catch (error) {
    if (!current()) return;
    state.rootTargets = [];
    state.targetsError = error;
  }
  refreshRootSelectors();
  syncAccountNav();
  return state.rootTargets;
}

async function withTicket(command, args, run, selection) {
  const epoch = state.sessionEpoch;
  let outcome = await run(command, args);
  if (!outcome.ok && outcome.error && outcome.error.code === "ticket_required") {
    if (epoch !== state.sessionEpoch) throw new Error("Session changed");
    const who = state.account ? `${state.account.username} (${accountRoleLabel(String(state.account.role || "").toLowerCase())})` : "";
    const compute = command === "account.grant-compute" || command === "account.revoke-compute";
    let detail = compute
      ? L(`确认对本根账户 ${args.name} 执行“${accountActionLabel(command.split(".")[1])}”？不会开启网络服务或改变登录权限。请输入 ${who} 的密码：`,
          `${accountActionLabel(command.split(".")[1])} for ${args.name} on this root? This does not start a service or change login rights. Enter the password for ${who}:`)
      : L(
      `请输入本根所有者/管理员 ${who} 的密码以确认执行 ${command}：`,
      `Enter the password of this root's owner/administrator ${who} to confirm ${command}:`,
    );
    let purpose = compute ? `${command}:${args.name}` : command;
    if (command === "account.unlock") {
      detail = L(`确认解锁本根账户 ${args.name}？密码和启用状态保持不变。请输入 ${who} 的密码。`,
        `Unlock ${args.name} on this root? The password and activation status will stay the same. Enter the password for ${who}.`);
    }
    if (command === "account.create") {
      const role = accountRoleLabel(args.role);
      detail = L(`确认创建账户 ${args.name}（${role}）？请输入 ${who} 的密码。`,
        `Create the account ${args.name} (${role})? Enter the password for ${who}.`);
    }
    if (command === "account.set-compute-limits") {
      const values = limitFields.map(key => args[key]);
      if (!values.every(validLimit)) throw new Error(L("请输入有效的额度。", "Enter valid limits."));
      purpose = [command, args.name, ...values].join(":");
      detail = L(`核对本根账户 ${args.name} 的计算额度。`, `Review compute limits for ${args.name} on this root.`) +
        " " + formatLimits(args) + " " +
        L(`降低额度可能中止运行。请输入 ${who} 的密码。`, `Lower limits may stop active runs. Enter the password for ${who}.`);
    }
    if (command === "library-installer.install" && args.file?.startsWith("https://")) {
      detail = args.file.split("/").pop().replace("#sha256=", "\nSHA-256 ") + "\n" + detail;
    }
    if (command === "library-installer.deploy-assets" && selection) {
      detail = deploymentReview(selection, args["fetched-dir"]) + "\n" + detail;
    }
    const ticket = await requestTicket(purpose, detail, "local", state.account ? state.account.username : "", outcome.deployment_sha256);
    if (epoch !== state.sessionEpoch) throw new Error("Session changed");
    if (!ticket) {
      const cancelled = new Error("cancelled");
      cancelled.code = "cancelled";
      throw cancelled;
    }
    outcome = await run(command, args, ticket);
  }
  return outcome;
}

async function commandWithTicket(command, args) {
  return withTicket(command, args, executeCommand);
}

async function submitTask(command, args, ticket, request = {}) {
  const body = { ...request, command, args };
  if (ticket) body.ticket = ticket;
  return api("/api/tasks", { method: "POST", body: JSON.stringify(body) });
}

async function taskWithTicket(command, args) {
  return withTicket(command, args, submitTask);
}

function currentRemoteSession(row) {
  return row.identity_verified === true && row.state === "saved" && row.logged_in === true &&
    row.root_id && row.account && row.accounts?.[row.account]?.expires_at === row.session_expires_at &&
    Date.parse(row.session_expires_at) > Date.now();
}

function canSwitchAccount(row, user) {
  return user !== row.account && Date.parse(row.accounts?.[user]?.expires_at) > Date.now();
}

function locationStateText(row) {
  const expired = row.state === "saved" && !currentRemoteSession(row);
  switch (expired ? "expired" : row.state) {
    case "unsupported": return L("当前版本不支持此通道，不能委托。", "This transport is unsupported. Delegation is unavailable.");
    case "unverified": return row.next_action === "remote.connect"
      ? L("尚未验证执行方身份，请先验证。", "Verify the executor identity first.")
      : L("尚未验证执行方身份，请联系本地管理员。", "Identity unverified. Ask a local administrator to verify it.");
    case "sign_in_required": return L("需要登录执行方的 Operon 账户。", "Sign in to an Operon account on the executor.");
    case "expired": return L("登录已过期或失效，请重新登录。", "Sign-in expired or invalid. Sign in again.");
    case "saved": {
      const check = row[locationCheck];
      if (check?.message) return L(...check.message);
      if (typeof check?.compute_granted === "boolean") return accessSummary(row.account, check);
      return L("已保存登录。请检查连接和计算授权。", "Sign-in saved. Connectivity not checked. Check access before proceeding.");
    }
    default: return L("状态未知，请刷新。", "Unknown state. Refresh to check again.");
  }
}

function serviceAddress(value) {
  if (typeof value !== "string") return null;
  const match = /^https:\/\/([a-z0-9.-]+|\[[a-f0-9:.]+\])(?::[1-9][0-9]{0,4})?\/?$/i.exec(value);
  if (!match) return null;
  try {
    const url = new URL(value);
    const host = match[1].toLowerCase();
    if (url.hostname === "0.0.0.0" || url.hostname === "[::]") return null;
    // A browser can silently turn a short or hexadecimal IPv4 literal into a different address.
    if (!host.startsWith("[") && (host !== url.hostname || host.length > 253 ||
        !host.split(".").every(label => /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(label)))) return null;
    return url.href;
  } catch (_) { return null; }
}

function renderLocations() {
  clearTimeout(state.remoteExpiryTimer);
  const local = localRootRow();
  const admin = local?.admin === true;
  $("#overview-analysis-hint").textContent = local?.analysis_history === "present"
    ? L("查回已保存的分析或继续编辑", "Reopen saved analyses or continue editing")
    : local?.analysis_history === "unavailable"
      ? L("暂时无法读取分析历史，请检查本地存储", "History unavailable. Check local storage.")
      : L("在本根比较各组均值", "Compare group means on this root");
  $("#remote-management").hidden = !admin;
  for (const selector of ["#workspace-identity", "#remote-workspace"]) {
    const el = $(selector);
    el.hidden = !local && !state.targetsError;
    el.textContent = local ? [L("当前工作空间", "Current workspace"), local.root_id || "—", local.account].join(" · ")
      : state.targetsError ? L("无法读取当前工作空间。", "Could not read the current workspace.") : "";
  }
  const tree = $("#remote-rows");
  if (!local) {
    tree.textContent = state.targetsError
      ? L("无法读取位置，请刷新重试。", "Could not load locations. Refresh to retry.") : "";
    return;
  }
  const peers = state.rootTargets.filter((row) => !row.local);
  tree.innerHTML = `<div class="remote-branch"><div class="remote-root-row"><strong>${esc(runTargetLabel(local))}</strong>
    <span>${esc(canRunAt(local) ? L("本地运行，不委托。", "Run here without delegation.")
      : L("当前工作空间不可用，请检查登录和本地配置。", "Workspace unavailable. Check sign-in and local configuration."))}</span></div></div>`;
  if (local.profile_error) {
    tree.insertAdjacentHTML("beforeend", `<p>${esc(L("无法读取共享位置，请刷新重试。", "Could not load shared locations. Refresh to retry."))}</p>`);
    return;
  }
  if (!peers.length) {
    const hint = admin ? L("尚未添加共享位置。", "No shared locations yet.")
      : L("尚无其他位置，请联系本地管理员添加。", "No other locations yet. Ask a local administrator to add one.");
    tree.insertAdjacentHTML("beforeend", `<p class="muted">${esc(hint)}</p>`);
    return;
  }
  const now = Date.now();
  let nextExpiry = Infinity;
  for (const row of peers) {
    for (const session of Object.values(row.accounts || {})) {
      const expiry = Date.parse(session.expires_at);
      if (expiry > now) nextExpiry = Math.min(nextExpiry, expiry);
    }
  }
  if (Number.isFinite(nextExpiry)) {
    state.remoteExpiryTimer = setTimeout(() => {
      renderLocations();
      refreshRunTargets();
      refreshRunComputeNodes();
      analysisPage.refreshTargets();
    }, Math.min(nextExpiry - now, 2147483647));
  }
  tree.insertAdjacentHTML("beforeend", peers.map((row) => {
    const name = esc(row.name);
    const remove = admin ? `<button class="ghost" type="button" data-remote-remove="${name}">${esc(L("移除配置", "Remove profile"))}</button>` : "";
    const address = row.channel === "https" && serviceAddress(row.service_address);
    if (row.channel === "https" && (!address || row.transport_supported !== true)) {
      return `<div class="remote-branch"><div class="remote-root-row">
        <span class="remote-root-name">${name}</span><span class="remote-channel">HTTPS</span>
        ${address ? `<span class="remote-target">${esc(address)}</span>
          <span>${esc(L("地址已登记，暂不支持检查。", "Address saved. Access checks unavailable."))}</span>`
          : `<span>${esc(L("服务地址无效，请联系管理员重新添加。", "Invalid service address. Ask an administrator to add it again."))}</span>`}
        ${remove}</div></div>`;
    }
    const verified = row.identity_verified === true && !!row.root_id;
    const accounts = verified ? Object.entries(row.accounts || {}) : [];
    const accountRows = accounts.map(([user, session]) => {
      const active = user === row.account;
      const expires = session.expires_at;
      const canSwitch = canSwitchAccount(row, user);
      const signIn = `data-remote-account="${esc(user)}" data-remote-root="${esc(row.root_id)}" data-remote-expiry="${esc(expires)}"`;
      return `<li class="remote-account${active ? " active" : ""}">
        <span class="remote-account-name">${esc(user)}</span>
        ${active ? `<span>${esc(L("当前账户", "Current account"))}</span>` : ""}
        <span class="remote-expiry">${esc(L("到期时间", "Expires"))} ${esc(expires || "—")}</span>
        <span class="remote-account-actions">
          ${canSwitch ? `<button class="ghost" type="button" data-remote-use="${name}" data-remote-account="${esc(user)}">${esc(L("切换到此账户", "Switch account"))}</button>` : ""}
          <button class="ghost" type="button" data-remote-login="${name}" data-remote-account="${esc(user)}">${esc(L("重新登录", "Sign in again"))}</button>
          <button class="ghost" type="button" data-remote-logout="${name}" ${signIn}>${esc(L("退出远端", "Sign out of remote"))}</button>
          <button class="ghost" type="button" data-remote-forget="${name}" ${signIn}>${esc(L("仅在本机移除", "Forget here only"))}</button>
        </span>
      </li>`;
    }).join("");
    return `<div class="remote-branch">
      <div class="remote-root-row">
        <span class="remote-root-name">${name}</span>
        <span class="remote-channel">${esc(row.channel)}</span>
        <span class="remote-target">${esc(address || row.display_target)}</span>
        <span class="remote-meta">${esc(L("执行方标识", "Executor ID"))} ${esc(row.root_id || "—")}</span>
        <span role="status" data-remote-status="${name}">${esc(locationStateText(row))}</span>
        <span class="remote-root-actions">
          ${admin && row.next_action === "remote.connect" ? `<button type="button" data-remote-connect="${name}">${esc(L("验证身份", "Verify identity"))}</button>` : ""}
          ${currentRemoteSession(row) ? `<button type="button" data-remote-check="${name}" ${row[locationCheck]?.busy ? "disabled" : ""}>${esc(L("检查连接", "Check connection"))}</button>` : ""}
          ${verified ? `<button type="button" data-remote-login="${name}">${esc(accounts.length ? L("登录其他账户", "Sign in to another account") : L("登录", "Sign in"))}</button>` : ""}
          ${remove}
        </span>
      </div>
      ${accountRows ? `<ul class="remote-accounts">${accountRows}</ul>` : ""}
    </div>`;
  }).join(""));
}

function setRemoteNotice(spec) {
  state.remoteNotice = spec;
  const status = $("#remote-status");
  status.textContent = noticeText(spec);
  status.hidden = !status.textContent;
}

async function loadRemotes() {
  setRemoteNotice(null);
  // Don't offer actions on the overview snapshot while reloading this page.
  $("#remote-rows").textContent = L("正在读取位置…", "Loading locations…");
  await loadRootTargets();
}

function showLoginAccess(row, selected, args, result) {
  if (!row || !currentRemoteSession(row) || row.channel !== selected.channel ||
      row.service_address !== selected.service_address || row.root_id !== selected.root_id ||
      result?.name !== args.name || result.root_id !== row.root_id || result.account !== args.username ||
      result.account !== row.account || result.expires_at !== row.session_expires_at ||
      !validAccess(row, result)) return;
  setLocationCheck(row, accessSnapshot(result));
}

function setLocationCheck(row, check) {
  row[locationCheck] = check;
  const status = Array.from(document.querySelectorAll("#remote-rows [data-remote-status]"))
    .find(item => item.dataset.remoteStatus === row.name);
  if (status) {
    status.textContent = locationStateText(row);
    const button = status.parentElement.querySelector("[data-remote-check]");
    if (button) button.disabled = !!check.busy;
  }
  refreshRunTargets();
  refreshRunComputeNodes();
  analysisPage.refreshTargets();
}

async function changeLocation(command, args, stdin, selected) {
  const epoch = state.sessionEpoch;
  let verifying = command === "remote.connect" && selected?.channel === "https";
  const address = serviceAddress(args.target || selected?.service_address);
  setRemoteNotice({key: verifying ? "remote.verifying" : "remote.updating"});
  try {
    let outcome = await executeCommand(command, args, undefined, stdin);
    if (epoch !== state.sessionEpoch) return;
    if (!outcome.ok) throw outcome.error || new Error(command);
    if (command === "remote.add") {
      for (const input of document.querySelectorAll("#remote-management input:not([type=checkbox])")) input.value = "";
      if (args.channel === "https" && outcome.result?.transport_supported === true) {
        verifying = true;
        const saved = outcome.result;
        if (saved.channel !== "https" || saved.name !== args.name || saved.next_action !== "remote.connect" ||
            !address || serviceAddress(saved.service_address) !== address) throw new Error("remote_target_changed");
        setRemoteNotice({key:"remote.verifying"});
        outcome = await executeCommand("remote.connect", {name: args.name});
        if (epoch !== state.sessionEpoch) return;
        if (!outcome.ok) throw outcome.error || new Error("remote.connect");
      }
    }
    setRemoteNotice({key: "remote.updated", params: {name: args.name}});
    await loadRootTargets();
    if (epoch !== state.sessionEpoch || $("#page-remotes").hidden) return;
    const row = state.rootTargets.find(item => !item.local && item.name === args.name);
    if (verifying) {
      const verified = outcome.result;
      if (!address || row?.channel !== "https" || serviceAddress(row.service_address) !== address ||
          !row.root_id || row.identity_verified !== true || row.state !== "sign_in_required" ||
          row.next_action !== "remote.login" || row.transport_supported !== true ||
          verified?.name !== row.name || verified.root_id !== row.root_id || verified.identity_verified !== true ||
          verified.channel !== "https" || serviceAddress(verified.service_address) !== address) {
        setRemoteNotice({key:"remote.verifyFailed"});
        return;
      }
      await remoteAction("login", row.name);
    } else if (command === "remote.login") {
      showLoginAccess(row, selected, args, outcome.result);
    }
  } catch (error) {
    if (epoch !== state.sessionEpoch) return;
    if (verifying || command === "remote.login") {
      setRemoteNotice({key: verifying ? "remote.verifyFailed" : "remote.loginFailed"});
      await loadRootTargets();
      return;
    }
    setRemoteNotice(args.channel === "https" && error.code === "invalid_target"
      ? {key: "remote.httpsRequired"} : errorNotice(error));
  }
}

async function addRemote() {
  if (!localRootRow()?.admin || $("#remote-add").disabled) return;
  const args = {name: $("#remote-name").value.trim(), channel:"https", target: $("#remote-url").value.trim()};
  if (!args.name || !serviceAddress(args.target)) {
    setRemoteNotice({key: "remote.httpsRequired"});
    return;
  }
  const epoch = state.sessionEpoch;
  $("#remote-add").disabled = true;
  try { await changeLocation("remote.add", args); }
  finally { if (epoch === state.sessionEpoch) $("#remote-add").disabled = false; }
}

function accessSnapshot({compute_granted, analysis_submission, quota, cost}) {
  return {compute_granted, analysis_submission, quota, cost};
}

function freeCompute(result) {
  const {limits, usage} = result?.quota || {};
  const count = n => Number.isSafeInteger(n) && n >= 0;
  return result?.compute_granted === true && result.cost === 0 &&
    ["max_plan_bytes", "max_runs", "max_running", "step_budget"].every(k => count(limits?.[k])) &&
    ["stored_plan_bytes", "accepted_runs", "running", "queued", "reserved_steps", "recorded_steps",
      "interrupted_steps"].every(k => count(usage?.[k]));
}

function validAccess(row, result) {
  if (typeof result?.compute_granted !== "boolean" || typeof result.analysis_submission !== "boolean") return false;
  if (result.quota == null && result.cost == null) return !result.analysis_submission;
  return row.channel === "https" && freeCompute(result);
}

function accessSummary(account, result) {
  const grant = result.compute_granted ? L("已获计算授权。", "Compute access granted.")
    : L("尚无计算授权，请联系对端所有者。", "No compute grant. Contact the remote owner.");
  const identity = L(`${account} 登录有效。`, `Signed in as ${account}.`);
  if (freeCompute(result)) {
    const {limits: l, usage: u} = result.quota;
    const steps = u.recorded_steps + u.interrupted_steps + u.reserved_steps;
    return [identity, grant, result.analysis_submission ? L("免费。本次核对未发送计划。", "Free. No plan sent by this check.") :
      L("免费，当前无法接收新任务。本次核对未发送计划。", "Free. New submissions unavailable. No plan sent by this check."),
      L(`已用额度 · 计划 ${u.stored_plan_bytes}/${l.max_plan_bytes} B · 运行 ${u.accepted_runs}/${l.max_runs} · 并发 ${u.running}/${l.max_running} · 排队 ${u.queued} · 步数（含预留）${steps}/${l.step_budget}`,
        `Quota used · Plans ${u.stored_plan_bytes}/${l.max_plan_bytes} B · Runs ${u.accepted_runs}/${l.max_runs} · Running ${u.running}/${l.max_running} · Queued ${u.queued} · Steps including reservations ${steps}/${l.step_budget}`)].join(" ");
  }
  return [identity, grant,
    L("暂不支持委托本地分析。额度和费用未知，未发送计划。", "Delegated analysis submission unavailable. Quota and cost unknown. No plan sent.")].join(" ");
}

function locationFailure(code) {
  if (code === "root_identity_mismatch") return {invalid:true,
    message:["根身份已变更，请联系本地管理员重新验证计算位置。", "Root identity changed. Ask a local administrator to verify the compute location again."]};
  if (code === "remote_target_changed") return {invalid:true,
    message:["位置或账户已变更，请刷新后重新检查。", "Location or account changed. Refresh and check again."]};
  if (["remote_session_invalid", "remote_session_expired", "remote_session_revoked", "remote_login_required"].includes(code)) {
    return {invalid:true, message:["登录失效，请重新登录。", "Sign-in no longer valid. Sign in again."]};
  }
  return {message:["无法核实授权，请检查地址、对端身份和服务支持后重试。", "Access not verified. Check the address, peer identity and service support, then retry."]};
}

async function checkLocation(row) {
  const epoch = state.sessionEpoch;
  const pending = {busy:true, invalid:row[locationCheck]?.invalid,
    message:["正在检查登录和计算授权，不发送计划…", "Checking sign-in and compute access without sending a plan…"]};
  const current = () => epoch === state.sessionEpoch && state.rootTargets.includes(row) && row[locationCheck] === pending;
  setLocationCheck(row, pending);
  try {
    const result = await runQuery("remote.check", { name: row.name });
    if (!current()) return;
    if (result.name !== row.name || result.root_id !== row.root_id || result.account !== row.account) {
      setLocationCheck(row, locationFailure("remote_target_changed"));
      return;
    }
    if (result.signed_in !== true || !validAccess(row, result) || result.plan_sent !== false) throw new Error("remote_protocol_error");
    setLocationCheck(row, accessSnapshot(result));
  } catch (error) {
    if (current()) setLocationCheck(row, {invalid:pending.invalid, ...locationFailure(error.code)});
  }
}

async function signOutRemote(button, localOnly) {
  const name = localOnly ? button.dataset.remoteForget : button.dataset.remoteLogout;
  const account = button.dataset.remoteAccount;
  const row = state.rootTargets.find(item => !item.local && item.name === name);
  const expires = row?.accounts?.[account]?.expires_at;
  if (!button.isConnected || button.disabled || !row?.identity_verified || !row.root_id ||
      !account || !expires || row.root_id !== button.dataset.remoteRoot || expires !== button.dataset.remoteExpiry) return;
  const question = localOnly
    ? L(`仅在本机移除 ${name} 的 ${account} 登录记录？远端会话仍可能有效。`,
        `Forget ${account} on ${name} here only? The remote session may still be active.`)
    : row.channel === "https"
      ? L(`退出 ${name} 上的 ${account}？本次登录下正在运行的任务可能在下一步前停止。已完成的结果会保留。`,
          `Sign out of ${account} on ${name}? Jobs running under this session may stop before the next step. Completed results are kept.`)
      : L(`退出 ${name} 上的 ${account} 并撤销这次远端登录？已提交的任务会保留。`,
          `Sign out of ${account} on ${name} and revoke this session? Submitted jobs will be kept.`);
  if (!window.confirm(question) || !state.rootTargets.includes(row)) return;
  const epoch = state.sessionEpoch;
  const args = {name, expected_account:account, expected_root_id:row.root_id, expected_expires_at:expires,
    local_only:localOnly};
  const controls = button.closest(".remote-account-actions");
  controls.inert = true;
  button.disabled = true;
  setRemoteNotice({key:"remote.updating"});
  if (row.account === account) {
    setLocationCheck(row, {busy:true, invalid:true, message:["正在更新位置…", "Updating location…"]});
  }
  try {
    const outcome = await executeCommand("remote.logout", args);
    if (epoch !== state.sessionEpoch) return;
    const result = outcome.result;
    if (!outcome.ok || result?.name !== name || result?.account !== account || result?.root_id !== row.root_id ||
        result?.local_removed !== true || result.remote_revoked !== (localOnly ? null : true)) {
      throw new Error("unconfirmed");
    }
    setRemoteNotice({key:localOnly ? "remote.forgot" : "remote.signedOut", params:{name, account}});
  } catch {
    if (epoch !== state.sessionEpoch) return;
    setRemoteNotice({key:localOnly ? "remote.forgetFailed" : "remote.signOutFailed", params:{name, account}});
  } finally {
    controls.inert = false;
    button.disabled = false;
  }
  await loadRootTargets();
}

async function remoteAction(action, name, account) {
  const row = state.rootTargets.find((item) => !item.local && item.name === name);
  if (!row || !["connect", "login", "use", "remove"].includes(action)) return;
  if (["remove", "connect"].includes(action) && !localRootRow()?.admin) return;
  if (action === "connect" && row.next_action !== "remote.connect") return;
  if (["login", "use"].includes(action) && (!row.identity_verified || !row.root_id)) return;
  if (action !== "remove" && row.channel === "https" &&
      (row.transport_supported !== true || !serviceAddress(row.service_address))) return;
  if (action === "remove" && !window.confirm(L(`确定移除共享位置 ${name} 的配置吗？`, `Remove the shared location profile ${name}?`))) return;
  let stdin;
  const args = { name };
  if (action === "login") {
    const title = `${name} · ${row.display_target} · ${row.root_id}`;
    const username = account || await askCredential(L("执行方的 Operon 账户名：", "Operon account on the executor:"), { secret: false, title });
    if (!username?.trim() || !state.rootTargets.includes(row) || $("#page-remotes").hidden) return;
    const password = await askCredential(L(`执行方账户 ${username} 的密码：`, `Password for executor account ${username}:`), {
      title, label: L("执行方账户密码", "Executor account password"),
    });
    if (!password || !state.rootTargets.includes(row) || $("#page-remotes").hidden) return;
    stdin = password + "\n";
    args.username = username.trim();
    args.password_stdin = true;
    if (row.channel === "https") {
      args.expected_root_id = row.root_id;
      args.expected_service_address = row.service_address;
    }
  }
  if (action === "use") {
    if (!canSwitchAccount(row, account)) {
      renderLocations();
      return;
    }
    args.account = account;
  }
  await changeLocation(`remote.${action}`, args, stdin, row);
}

async function deployAssets() {
  const plan = state.assetPlan;
  const status = $("#asset-status");
  const output = $("#asset-result");
  if (!plan || !plan.path) {
    assetStatus(L("请先生成资产计划。", "Generate an asset plan first."), true);
    return;
  }
  if (!targetRootCanAdmin("local")) {
    assetStatus(L("只有本根所有者/管理员可以部署资产计划；当前账户没有该权限。", "Only a root owner/administrator may deploy an asset plan; this account lacks permission."), true);
    return;
  }
  status.hidden = false;
  status.textContent = L("正在提交本根部署任务…", "Submitting local deploy task…");
  output.hidden = true;
  try {
    const outcome = await taskWithTicket("library-installer.deploy-assets", { plan: plan.path });
    output.hidden = false;
    output.textContent = pretty(outcome);
    if (outcome.ok) {
      const task = outcome.task || {};
      assetStatus(L(`已提交本根后台任务 ${task.task_id || ""}，请在回执页查看进度。`, `Submitted local background task ${task.task_id || ""}; follow progress on the Receipts page.`));
      await refreshReceipts().catch(() => {});
      location.hash = "#/receipts";
    } else {
      const error = outcome.error || { code: "command_failed", message: "deploy failed" };
      assetStatus(`${b80ErrorBrief(error)}`, true);
    }
  } catch (error) {
    assetStatus(`${b80ErrorBrief(error)}`, true);
  }
}

function unavailableHistory(data) {
  if (!Object.hasOwn(data, "unavailable_count")) return 0;
  const count = data.unavailable_count;
  if (!Number.isSafeInteger(count) || count <= 0) {
    throw Object.assign(new Error(L("历史记录数量无效。", "Invalid history count.")), {code: "integrity_error"});
  }
  return count;
}

function historyWarning(count) {
  if (!count) return "";
  return L(`历史记录不完整，有 ${count} 项无法核验。`,
    `History is incomplete. ${count} ${count === 1 ? "entry" : "entries"} could not be verified.`);
}

function showHistoryWarning(element, count) {
  element.hidden = !count;
  element.textContent = historyWarning(count);
}

const capsulePage = {
  unavailable: 0, load: 0, detail: 0, choice: 0, building: false, revision: "", inputs: new Map(), verified: null, binding: null,
};

function resetCapsulePage() {
  capsulePage.load++;
  capsulePage.detail++;
  capsulePage.choice++;
  capsulePage.unavailable = 0;
  capsulePage.building = runCapsuleInFlight = false;
  capsulePage.inputs.clear();
  capsulePage.revision = "";
  setCapsuleBinding(null);
  capsulePage.verified = null;
  for (const id of ["capsule-graph", "capsule-graph-candidates", "capsule-graph-count", "capsule-inputs",
    "run-capsule", "run-target", "capsule-scope-note", "run-hint"]) $("#" + id).textContent = "";
  $("#capsule-inputs").disabled = false;
  $("#capsule-graph-picker").inert = false;
  $("#build-capsule").disabled = $("#run-capsule-start").disabled = true;
}

function setCapsuleBinding(issue) {
  capsulePage.binding = issue;
  const hint = $("#capsule-binding");
  hint.hidden = !issue;
  hint.textContent = issue ? L(...issue.message) : "";
}

function refreshBuildButton() {
  const {revision, inputs, building} = capsulePage;
  $("#build-capsule").disabled = building || state.capsuleGraphLoading || capsulePage.binding?.blocked || !revision ||
    revision !== $("#capsule-graph").value || !inputs.size ||
    Array.from(inputs.values()).some(item => item.read || !validInputText(item.value));
}

function addLocalFile(label, attributes) {
  label.insertAdjacentHTML("beforeend", canvasFileControl(attributes, L("未选择文件", "No file selected"),
    label.firstElementChild.textContent));
  const picker = label.querySelector("input");
  picker.addEventListener("change", () => syncLocalFile(picker));
  return picker;
}

function syncLocalFile(picker) {
  // Keep the same input and FileList when the language changes.
  picker.previousSibling.nodeValue = L("选择文件", "Choose file");
  picker.setAttribute("aria-label", picker.closest("label").firstElementChild.textContent);
  updateFileStatus(picker, picker.files[0]?.name || L("未选择文件", "No file selected"));
}

function renderCapsuleInput(item) {
  item.pickerLabel.textContent = L("选择 UTF-8 文件", "Choose a UTF-8 file");
  syncLocalFile(item.picker);
  item.textLabel.textContent = L("输入文本", "Input text");
  item.error.textContent = item.read ? L("正在读取…", "Reading…") :
    item.failed ? L("请重新选择 1 MiB 以内的非空 UTF-8 文件。", "Choose a nonempty UTF-8 file up to 1 MiB.") : "";
}

async function readCapsuleFile(item, file) {
  if (!file) return;
  const read = item.read = {};
  const current = () => capsulePage.inputs.get(item.key) === item && item.read === read;
  item.value = item.area.value = "";
  item.failed = false;
  renderCapsuleInput(item);
  $("#capsule-result").textContent = "";
  refreshBuildButton();
  try {
    const text = await readGraphInput(file, 1024 * 1024);
    if (!current()) return;
    item.value = item.area.value = text;
  } catch {
    if (current()) item.failed = true;
  } finally {
    if (current()) {
      item.read = null;
      renderCapsuleInput(item);
      refreshBuildButton();
    }
  }
}

function clearCapsuleChoice() {
  capsulePage.choice++;
  capsulePage.inputs.clear();
  capsulePage.revision = "";
  setCapsuleBinding(null);
  $("#capsule-inputs").replaceChildren();
  $("#capsule-result").textContent = "";
  $("#capsule-result").hidden = true;
  refreshBuildButton();
}

async function chooseCapsuleGraph(revision, recheck = false) {
  if (capsulePage.building) return;
  const row = state.graphs.find(row => row.revision === revision);
  if (!row) return;
  const keepInputs = capsulePage.revision === revision;
  if (keepInputs && !recheck && !capsulePage.binding?.blocked) return;
  if (keepInputs) {
    // A library can change between visits. Recheck without discarding edits.
    capsulePage.choice++;
    setCapsuleBinding({blocked: true, message: ["正在核对算子…", "Checking operators…"]});
  } else clearCapsuleChoice();
  $("#capsule-graph").value = revision;
  renderCapsuleGraphPicker();
  const choice = capsulePage.choice;
  const result = $("#capsule-result");
  result.hidden = false;
  result.textContent = L("正在读取修订…", "Loading revision…");
  try {
    const selected = await runQuery("analysis.show", {revision});
    if (choice !== capsulePage.choice) return;
    const graph = selected.graph;
    if (selected.revision !== revision || graph.graph_id !== row.graph_id ||
        Object.keys(graph.inputs).length !== row.input_count) throw new Error("Invalid revision");
    const catalog = await runQuery("analysis.discover");
    if (choice !== capsulePage.choice) return;
    const issue = operatorBindingIssue(catalog, graph.nodes.map(node => node.operator));
    setCapsuleBinding(issue);
    if (keepInputs || issue?.blocked) {
      result.hidden = true;
      result.textContent = "";
      refreshBuildButton();
      return;
    }
    const host = $("#capsule-inputs");
    for (const [key, input] of Object.entries(graph.inputs)) {
      const wrap = document.createElement("div");
      wrap.className = "field";
      wrap.setAttribute("data-no-i18n", "");
      wrap.innerHTML = `<strong data-no-i18n>${esc(key)} · ${esc(input.file)}</strong>
        <label><span></span></label>
        <label><span></span><textarea rows="4" spellcheck="false" autocomplete="off"
          data-capsule-input="${esc(key)}"></textarea></label><small class="error-text" role="status"></small>`;
      const area = wrap.querySelector("textarea");
      const [pickerLabel, textLabel] = wrap.querySelectorAll("label span");
      const picker = addLocalFile(pickerLabel.parentElement, `data-capsule-file="${esc(key)}"`);
      const item = {key, area, picker, pickerLabel, textLabel, error:wrap.querySelector("small"), read:null, value:""};
      renderCapsuleInput(item);
      capsulePage.inputs.set(key, item);
      picker.onchange = () => readCapsuleFile(item, picker.files[0]);
      const readEdit = textEditReader(area);
      area.oninput = event => {
        item.read = null;
        item.failed = false;
        picker.value = item.error.textContent = result.textContent = "";
        syncLocalFile(picker);
        item.value = readEdit(item.value, event);
        refreshBuildButton();
      };
      host.appendChild(wrap);
    }
    capsulePage.revision = revision;
    result.textContent = "";
    result.hidden = true;
    refreshBuildButton();
  } catch (error) {
    if (choice !== capsulePage.choice) return;
    setCapsuleBinding({blocked: true, message: ["无法核对算子，请重新选择修订。", "Cannot verify operators. Select the revision again."]});
    refreshBuildButton();
    result.textContent = b80ErrorBrief(error);
  }
}

async function buildCapsule() {
  const {revision, inputs} = capsulePage;
  if ($("#build-capsule").disabled || capsulePage.building || !revision) return;
  const output = $("#capsule-result");
  const epoch = state.sessionEpoch;
  const active = () => epoch === state.sessionEpoch;
  const lock = value => {
    capsulePage.building = $("#capsule-inputs").disabled = $("#capsule-graph-picker").inert = value;
    refreshBuildButton();
  };
  lock(true);
  output.hidden = false;
  output.textContent = L("正在打包…", "Building…");
  try {
    const raw = Array.from(inputs, ([key, item]) => [key, item.value]);
    const capsule = await freezeStudioGraph(revision, raw);
    if (!active()) return;
    output.textContent = L("已打包，尚未运行。", "Capsule built. No run started.") + " " + capsule;
    await loadCapsules();
    if (!active()) return;
    if (state.capsules.some(row => row.capsule_id === capsule)) {
      $("#run-capsule").value = capsule;
      analysisPage.checkRunTargets();
    }
  } catch (error) {
    if (active()) output.textContent = b80ErrorBrief(error);
  } finally {
    if (active()) lock(false);
  }
}

function renderCapsuleGraphPicker() {
  const select = $("#capsule-graph");
  const input = $("#capsule-graph-search");
  const previous = select.value;
  const graphs = state.graphs;
  select.replaceChildren(new Option("—", ""), ...graphs.map(row => new Option(row.name, row.revision)));
  if (graphs.some(row => row.revision === previous)) select.value = previous;
  const query = input.value.trim().toLowerCase();
  const visible = graphs.filter(row => [row.name, row.graph_id, row.revision].some(text => text.toLowerCase().includes(query)));
  const selected = graphs.find(row => row.revision === select.value);
  $("#capsule-graph-context").textContent = L("本根只列出你保存的修订。切换修订会清空当前输入。",
    "Only your saved revisions on this root appear here. Changing revisions clears your inputs.");
  if (capsulePage.unavailable) $("#capsule-graph-context").textContent += " " + historyWarning(capsulePage.unavailable);
  input.placeholder = L("按图标识、名称或修订筛选…", "Filter by graph id, name or revision…");
  $("#capsule-graph-search-label").textContent = L("搜索本根可见图", "Search visible graphs on this root");
  $("#capsule-graph-clear").textContent = L("清除搜索", "Clear search");
  $("#capsule-graph-clear").hidden = !query;
  $("#capsule-graph-count").textContent = state.capsuleGraphLoading ? L("正在读取…", "Loading…") :
    state.capsuleGraphError || L(`显示 ${visible.length} / ${graphs.length} 条修订`, `Showing ${visible.length} of ${graphs.length} revisions`) +
      (selected ? " · " + selected.graph_id + " · " + selected.revision : "");
  const list = $("#capsule-graph-candidates");
  list.innerHTML = visible.map(row => {
    const active = row.revision === select.value;
    return `<button type="button" class="capsule-graph-choice${active ? " selected" : ""}"
      data-capsule-graph-choice="${esc(row.revision)}" aria-pressed="${active}">
      <span class="capsule-graph-choice-id">${esc(row.graph_id)}</span>
      <span class="capsule-graph-choice-name">${esc(row.name)}</span>
      <span class="capsule-graph-choice-meta" title="${esc(row.revision)}">${row.current ? L("最新", "Current") : L("修订", "Revision")}
        · ${esc(row.revision.slice(0,12))} · ${row.input_count} ${L("个输入", "inputs")}</span></button>`;
  }).join("");
  if (!visible.length && !state.capsuleGraphLoading && !state.capsuleGraphError) {
    list.textContent = capsulePage.unavailable ? L("未找到可核验的修订。", "No verified revisions found.") :
      query ? L("无匹配修订。", "No matching revisions.") :
      L("请先在画布保存图，再刷新。", "Save a graph in Canvas, then refresh.");
  }
  $("#capsule-graph-source-note").textContent = L("选择文件和编辑文本时数据留在浏览器内。点击打包后将发送到本根，合计不超过 1 MiB，含 JSON。",
    "Files and edits stay in the browser until you build on this root. The total limit is 1 MiB including JSON.");
  refreshBuildButton();
}

function renderCapsulePool() {
  const graphs = new Map(state.graphs.map(row => [row.revision, row]));
  $("#capsule-scope-note").textContent = L("只列出当前账户在本根的胶囊和运行。校验不会运行或发送计划。",
    "Only this account’s capsules and runs on this root are listed. Verification does not run or send a plan.");
  if (capsulePage.unavailable) $("#capsule-scope-note").textContent += " " + historyWarning(capsulePage.unavailable);
  const body = $("#capsule-rows");
  body.innerHTML = state.capsules.map(({capsule_id:id, revision, runs}) => {
    const graph = graphs.get(revision);
    return `<tr><td><code>${esc(id)}</code></td><td>${esc(graph?.name ?? "—")}</td>
      <td>${graph?.node_count ?? "—"}</td><td><code title="${esc(revision)}">${esc(revision.slice(0,12))}</code></td>
      <td>${runs.length}</td><td>
      <button type="button" class="ghost" data-capsule="${esc(id)}">${L("校验", "Verify")}</button>
      <button type="button" class="ghost" data-capsule-open="${esc(id)}">${L("打开分析", "Open in analysis")}</button>
      </td></tr>`;
  }).join("") || `<tr><td colspan="6" class="muted">${esc(state.capsuleGraphError ||
    (state.capsuleGraphLoading ? L("正在读取…", "Loading…") : capsulePage.unavailable ?
      L("未找到可核验的胶囊。", "No verified capsules found.") : L("还没有胶囊。", "No capsules yet.")))}</td></tr>`;
}

function validFrozenComparison(row) {
  const text = s => typeof s === "string" && s.trim() && !s.includes("\0");
  return [row?.reference?.implementation, row?.reference?.version, row?.input?.source, row?.scope,
    row?.limitations].every(text) && row.parameters && typeof row.parameters === "object" &&
    !Array.isArray(row.parameters) && Object.hasOwn(row, "expected") && Object.hasOwn(row, "observed") &&
    [row.deviation, row.tolerance].every(n => Number.isFinite(n) && n >= 0) &&
    (row.metric === "max_abs" || (row.metric === "exact" && row.tolerance === 0 && [0,1].includes(row.deviation))) &&
    row.conclusion === (row.deviation <= row.tolerance ? "pass" : "fail");
}

// Check the expanded projection against the frozen inventory. See docs/protocol/capsule.md.
async function verifyFrozenDocumentation(plan) {
  const invalid = () => new Error(L("无法核验胶囊中的算子说明或验证证据。",
    "Could not verify the packaged operator notes or validation evidence."));
  if (!Array.isArray(plan.files) || !Array.isArray(plan.includes)) throw invalid();
  const files = new Map();
  for (const file of plan.files) {
    if (typeof file?.path !== "string" || files.has(file.path) || !assetDigest(file.sha256) ||
        !Number.isSafeInteger(file.bytes) || file.bytes < 0) throw invalid();
    files.set(file.path, file);
  }
  const encoder = new TextEncoder();
  const digest = value => contentDigest(encoder.encode(JSON.stringify(value)));
  const manifest = Object.fromEntries([...files.keys()].sort().map(path => [path,files.get(path).sha256]));
  if (crypto.subtle && "cap_" + await digest(manifest) !== plan.capsule_id) throw invalid();
  const matches = (item, path) => item?.path === path && files.has(path) &&
    item.bytes === files.get(path).bytes && item.sha256 === files.get(path).sha256;
  async function verifyText(file, path, text) {
    if (!matches(file,path) || typeof text !== "string" || !text.trim()) throw invalid();
    const bytes = encoder.encode(text);
    if (bytes.length !== file.bytes || (crypto.subtle && await contentDigest(bytes) !== file.sha256)) throw invalid();
  }
  const notes = plan.includes.includes("operator_documentation"), evidence = plan.includes.includes("operator_validation");
  const count = suffix => plan.files.filter(file => file.path.endsWith(suffix)).length;
  if (count("/operator.md") !== (notes ? plan.operators.length : 0) ||
      count("/validation.json") !== (evidence ? plan.operators.length : 0) || (evidence && !notes)) throw invalid();
  for (const op of plan.operators) {
    const meta = op.metadata_file, doc = op.documentation, validation = op.validation;
    if (!sameBinding(op, op.metadata) || !/^operators\/[0-9a-f]{64}\/operator\.json$/.test(meta?.path) ||
        !matches(meta,meta.path) || notes !== (doc !== undefined) || evidence !== (validation !== undefined)) throw invalid();
    const dir = meta.path.slice(0, meta.path.lastIndexOf("/") + 1);
    if (crypto.subtle && dir !== "operators/" + await digest([op.library_id, op.library_version, op.operator_id]) + "/")
      throw invalid();
    if (notes) await verifyText(doc, dir + "operator.md", doc?.markdown);
    if (!evidence) continue;
    await verifyText(validation, dir + "validation.json", validation?.json);
    let data;
    try { data = JSON.parse(validation.json); } catch { throw invalid(); }
    const sources = op.source_files;
    if (!sameBinding(data?.operator, op) || Object.keys(data.operator).length !== 3 ||
        data.metadata_sha256 !== meta.sha256 || !assetDigest(op.source_sha256) || data.source_sha256 !== op.source_sha256 ||
        !Array.isArray(sources) || !sources.length || (sources.length === 1 && sources[0].sha256 !== op.source_sha256) ||
        !sources.every((src,i) => matches(src, dir + (i ? "modules/" + src.name : "operator.py"))) ||
        !Array.isArray(data.cases) || !data.cases.length || !data.cases.every(validFrozenComparison)) throw invalid();
  }
}

function frozenDocumentation(op) {
  const doc = op.documentation;
  if (!doc) return `<span class="frozen-note-missing muted">${L("未封装说明", "No operator notes packaged")}</span>`;
  return `<details class="frozen-note">
    <summary>${L("冻结算子说明", "Frozen operator notes")}</summary>
    <div data-no-i18n><code>${esc(doc.path)}</code> · ${doc.bytes} B</div>
    <div data-no-i18n>SHA-256 <code>${esc(doc.sha256)}</code></div>
    <div class="frozen-markdown" tabindex="0" data-no-i18n>${esc(doc.markdown).replaceAll("\r", "&#13;")}</div>
  </details>`;
}

function frozenValidation(op, installed = false) {
  const file = op.validation;
  if (!file) return `<span class="frozen-validation-missing muted">${L("未封装验证证据", "No validation evidence packaged")}</span>`;
  const {cases} = JSON.parse(file.json);
  const comparisons = cases.map(row => {
    const metric = row.metric === "exact" ? L("完全一致","Exact match") : L("最大绝对偏差","Maximum absolute deviation");
    const passed = row.conclusion === "pass";
    return `<li class="frozen-comparison">
      <strong data-conclusion="${esc(row.conclusion)}">${passed ? L("通过","Pass") : L("未通过","Fail")}</strong>
      <dl>
        <dt>${L("参照实现","Reference")}</dt><dd>${esc(row.reference.implementation)} · ${esc(row.reference.version)}</dd>
        <dt>${L("输入来源","Input source")}</dt><dd>${esc(row.input.source)}</dd>
        <dt>${L("判据","Metric")}</dt><dd>${metric} (${esc(row.metric)})</dd>
        <dt>${L("容差","Tolerance")}</dt><dd>${esc(row.tolerance)}</dd>
        <dt>${L("实测偏差","Deviation")}</dt><dd>${esc(row.deviation)}</dd>
        <dt>${L("验证范围","Scope")}</dt><dd>${esc(row.scope)}</dd>
        <dt>${L("未覆盖情形","Limitations")}</dt><dd>${esc(row.limitations)}</dd>
      </dl></li>`;
  });
  return `<section class="frozen-validation" data-no-i18n>
    <b>${L("算子科学验证","Scientific validation")} · ${cases.length}</b>
    <ol>${comparisons.join("")}</ol>
    <details><summary>${installed ? L("查看验证原文","View evidence") : L("查看冻结原文","View frozen evidence")} · validation.json</summary>
      <div><code>${esc(file.path || "validation.json")}</code> · ${file.bytes} B</div>
      <div>SHA-256 <code>${esc(file.sha256)}</code></div>
      <div class="frozen-json" tabindex="0">${esc(file.json).replaceAll("\r", "&#13;")}</div>
    </details>
  </section>`;
}

function renderVerifiedCapsule() {
  const data = capsulePage.verified;
  if (!data) return;
  const output = $("#capsule-detail");
  output.hidden = false;
  const {capsule_id:id, revision, inputs, plan_bytes, operators} = data;
  output.innerHTML = `<div class="capsule-detail-head"><strong>${L("冻结计划通过校验", "Frozen plan verified")}</strong></div>
    <div class="capsule-detail-meta"><div>${L("胶囊", "Capsule")}<code>${esc(id)}</code></div>
    <div>${L("修订", "Revision")}<code>${esc(revision)}</code></div>
    <div>${L("计划大小", "Plan size")}<code>${plan_bytes} B</code></div></div>
    <h4>${L("原始输入", "Raw inputs")}</h4>
    ${inputs.map(input => `<p><code data-no-i18n>${esc(input.id)}</code> · ${input.bytes} B</p>`).join("")}
    <h4>${L("冻结算子", "Frozen operators")}</h4>
    ${operators.map(op => `<div class="frozen-operator"><code data-no-i18n>${esc(bindingLabel(op))}</code>
      <small class="form-counts">${formLabel(op.metadata)}</small>
      ${frozenDocumentation(op)}
      ${frozenValidation(op)}</div>`).join("")}
    <p class="muted">${data.unsupported_operators?.length ? executionUnavailable() :
      L("可在分析页检查所需资产和查询运行结果。",
      "Open in analysis to check required assets or look up runs.")}</p>`;
}

async function verifyCapsule(id) {
  const row = state.capsules.find(item => item.capsule_id === id);
  if (!row) return;
  const output = $("#capsule-detail");
  const detail = ++capsulePage.detail;
  capsulePage.verified = null;
  output.hidden = false;
  output.textContent = L("正在校验冻结计划…", "Verifying frozen plan…");
  try {
    const data = await runQuery("analysis.preview", {capsule:id, expanded:true});
    if (detail !== capsulePage.detail) return;
    if (data.capsule_id !== id || data.revision !== row.revision || data.sent !== false ||
        !analysisPage.validPreview(data)) throw new Error("Invalid capsule preview");
    await verifyFrozenDocumentation(data);
    if (detail !== capsulePage.detail) return;
    capsulePage.verified = data;
    renderVerifiedCapsule();
  } catch (error) {
    if (detail === capsulePage.detail) output.textContent = b80ErrorBrief(error);
  }
}

async function loadCapsules() {
  const load = ++capsulePage.load;
  capsulePage.detail++;
  capsulePage.verified = null;
  $("#capsule-detail").textContent = "";
  $("#capsule-detail").hidden = true;
  state.capsuleGraphError = "";
  state.capsuleGraphLoading = true;
  renderCapsuleGraphPicker();
  refreshRunComputeNodes();
  try {
    const listing = await runQuery("analysis.list");
    if (load !== capsulePage.load) return;
    if (!validGraphRows(listing.graphs) || !Array.isArray(listing.capsules) ||
        !listing.capsules.every(row => /^cap_[a-f0-9]{64}$/.test(row.capsule_id) &&
          /^[a-f0-9]{64}$/.test(row.revision) && Array.isArray(row.runs))) throw new Error("Invalid capsule list");
    capsulePage.unavailable = unavailableHistory(listing);
    state.graphs = sortGraphRows(listing.graphs);
    state.capsules = listing.capsules;
    if (capsulePage.revision && !state.graphs.some(row => row.revision === capsulePage.revision)) clearCapsuleChoice();
  } catch (error) {
    if (load !== capsulePage.load) return;
    capsulePage.unavailable = 0;
    state.graphs = [];
    state.capsules = [];
    state.capsuleGraphError = b80ErrorBrief(error);
  } finally {
    if (load === capsulePage.load) {
      state.capsuleGraphLoading = false;
      renderCapsuleGraphPicker();
      renderCapsulePool();
      refreshRunCapsules();
      analysisPage.checkRunTargets();
    }
  }
}

async function loadCapsulesPage() {
  const epoch = state.sessionEpoch;
  await loadRootTargets();
  if (state.sessionEpoch !== epoch) return;
  const {revision, choice} = capsulePage;
  await loadCapsules();
  if (revision && epoch === state.sessionEpoch && choice === capsulePage.choice && !$("#page-capsules").hidden) {
    await chooseCapsuleGraph(revision, true);
  }
}

function openCapsuleAnalysis(id, start = false, destination = null) {
  const status = $("#run-status");
  if (!state.capsules.some(row => row.capsule_id === id)) return;
  status.hidden = analysisPage.useCapsule(id, start, destination);
  status.textContent = status.hidden ? "" : L("请先在分析页处理待确认的请求。", "Resolve the pending request in analysis first.");
}

async function runCapsule() {
  const button = $("#run-capsule-start");
  if (runCapsuleInFlight || button.disabled) return;
  runCapsuleInFlight = true;
  button.disabled = true;
  const status = $("#run-status");
  const epoch = state.sessionEpoch;
  const target = $("#run-target").selectedOptions[0]?.dataset.identity;
  const id = $("#run-capsule").value;
  try {
    const destination = selectedRunTarget();
    if (destination && !destination.local) {
      // The review rechecks the bound root and account. It cannot send a plan.
      if (!state.capsuleGraphLoading && !$("#page-capsules").hidden) openCapsuleAnalysis(id, true, destination);
      return;
    }
    const snapshot = await loadRootTargets();
    if (epoch !== state.sessionEpoch) return;
    if (!snapshot || !target || !selectedRunTarget()?.local || target !== $("#run-target").selectedOptions[0]?.dataset.identity ||
        !id || id !== $("#run-capsule").value || state.capsules.find(row => row.capsule_id === id)?.run_supported === false ||
        state.capsuleGraphLoading || $("#page-capsules").hidden) {
      status.hidden = false;
      status.textContent = L("位置、账号或运行选项已变更或不可用，请重新选择。未提交任务。",
        "Location, account or run options changed or are unavailable. Choose again. No task was submitted.");
      return;
    }
    openCapsuleAnalysis(id, true);
  } finally {
    if (state.sessionEpoch === epoch) {
      runCapsuleInFlight = false;
      refreshRunComputeNodes();
    }
  }
}

async function executeCommand(command, args, ticket, stdin) {
  const body = { command, args };
  if (ticket) body.ticket = ticket;
  if (stdin !== undefined && stdin !== null) body.stdin = stdin;
  return api("/api/execute", { method: "POST", body: JSON.stringify(body) }, resultParser(command, args));
}

async function askCredential(message, options = {}) {
  const dialog = $("#credential-dialog");
  const form = $("#credential-form");
  const input = $("#credential-input");
  const confirm = $("#credential-confirm");
  const cancel = $("#credential-cancel");
  if (!dialog || dialog.open || !form || !input || typeof dialog.showModal !== "function") return null;
  const secret = options.secret !== false;
  $("#credential-title").textContent = options.title || L("需要管理员确认", "Administrator confirmation");
  $("#credential-detail").textContent = message;
  $("#credential-label").textContent = options.label || (secret ? L("管理员密码", "Administrator password") : L("账户名", "Account name"));
  confirm.textContent = options.confirmLabel || L("确认", "Confirm");
  cancel.textContent = L("取消", "Cancel");
  input.type = secret ? "password" : "text";
  input.autocomplete = "off";
  input.value = "";
  return new Promise((resolve) => {
    let settled = false;
    const finish = (value) => {
      if (settled) return;
      settled = true;
      input.value = "";
      $("#credential-detail").textContent = "";
      $("#credential-title").textContent = "";
      $("#credential-label").textContent = "";
      form.removeEventListener("submit", onSubmit);
      cancel.removeEventListener("click", onCancelClick);
      dialog.removeEventListener("cancel", onNativeCancel);
      dialog.removeEventListener("close", onClose);
      if (dialog.open) dialog.close();
      resolve(value || null);
    };
    const onSubmit = (event) => { event.preventDefault(); finish(input.value); };
    const onCancelClick = () => finish(null);
    const onNativeCancel = (event) => { event.preventDefault(); finish(null); };
    // A previous prompt's queued close event can arrive after the password
    // prompt has already reopened the same dialog.
    const onClose = () => { if (!dialog.open) finish(null); };
    form.addEventListener("submit", onSubmit);
    cancel.addEventListener("click", onCancelClick);
    dialog.addEventListener("cancel", onNativeCancel);
    dialog.addEventListener("close", onClose);
    dialog.showModal();
    input.focus();
  });
}

async function requestTicket(purpose, detail, target, username, deploymentDigest) {
  const epoch = state.sessionEpoch;
  const password = await askCredential(detail || `请输入执行「${b80CommandLabel(purpose, purpose)}」所需的管理员密码：`);
  if (!password) return null;
  if (epoch !== state.sessionEpoch) return null;
  const body = { password, purpose };
  if (purpose === "library-installer.deploy-assets" && assetDigest(deploymentDigest)) {
    body.deployment_sha256 = deploymentDigest;
  }
  if (target && target !== "local") {
    body.target = target;
    if (username) body.username = username;
  }
  const issued = await api("/api/elevated", { method: "POST", body: JSON.stringify(body) });
  if (body.deployment_sha256 && (issued?.schema !== "ticket/1" || issued.purpose !== purpose ||
      issued.target !== "local" || typeof issued.ticket !== "string" || !issued.ticket.trim())) {
    throw new Error("Unconfirmed deployment approval");
  }
  return issued.ticket;
}

async function loadLibrariesPage() {
  if (await loadRootTargets()) await refreshInstalledLibraries();
}

function noticeError(error) {
  if (!error) return { code: "error", message: "" };
  return { code: String(error.code || "error"), message: String(error.message || "") };
}
function errorNotice(error) {
  return { key: "error", error: noticeError(error), errorState: true };
}
function accountActionLabel(action) {
  return {
    disable: L("禁用", "Disable"),
    enable: L("启用", "Enable"),
    unlock: L("解锁", "Unlock"),
    "grant-compute": L("授予委托计算权限", "Grant compute access"),
    "revoke-compute": L("撤销委托计算权限", "Revoke compute access"),
    "set-compute-limits": L("设置计算额度", "Set compute limits"),
    delete: L("删除", "Delete"),
  }[action] || String(action || "");
}
function noticeText(spec) {
  if (!spec) return "";
  const p = spec.params || {};
  switch (spec.key) {
    case "error": return `${b80ErrorBrief(spec.error || {})}`;
    case "remote.httpsRequired": return L("请填写名称和 HTTPS 服务地址，只含主机和可选端口，如 https://lab.example:8443。", "Enter a name and HTTPS host with optional port only, e.g. https://lab.example:8443.");
    case "remote.verifying": return L("正在验证目标根身份…", "Verifying the destination…");
    case "remote.verifyFailed": return L("无法验证目标根。请核对服务地址后重新验证，未发送密码。", "Could not verify the destination. Check the address and try again. No password was sent.");
    case "remote.loginFailed": return L("登录失败，请核对目标根和账户后重试。", "Sign-in failed. Check the destination and account, then retry.");
    case "remote.signedOut": return L(`已退出 ${p.name} 的 ${p.account}，远端已撤销这次登录。`, `Signed out of ${p.account} on ${p.name}. The remote session was revoked.`);
    case "remote.forgot": return L(`已在本机移除 ${p.name} 的 ${p.account} 登录记录。远端会话仍可能有效。`, `Forgot ${p.account} on ${p.name} here only. The remote session may still be active.`);
    case "remote.signOutFailed": return L(`未能确认 ${p.name} 的 ${p.account} 已退出。请核对位置与账户后重试。`, `Could not confirm sign-out for ${p.account} on ${p.name}. Check the location and account, then retry.`);
    case "remote.forgetFailed": return L("未能确认本机记录已移除。请刷新并重试。", "Could not confirm local removal. Refresh and retry.");
    case "remote.updating": return L("正在更新位置…", "Updating location…");
    case "remote.updated": return L(`已更新位置 ${p.name}。`, `Updated location ${p.name}.`);
    case "profile.currentRequired": return L("请输入当前密码（初始密码）。", "Enter the current password.");
    case "profile.newRequired": return L("请输入新密码。", "Enter a new password.");
    case "profile.mismatch": return L("两次输入的新密码不一致。", "The new passwords do not match.");
    case "profile.changing": return L("正在修改密码…", "changing password…");
    case "account.actionLoading": return L(`正在${accountActionLabel(p.action)}账户 ${p.name}…`, `${accountActionLabel(p.action)} ${p.name} ...`);
    case "account.actionDone": return p.action === "unlock"
      ? L(`已解锁账户 ${p.name}。`, `Unlocked account ${p.name}.`)
      : L(`已${accountActionLabel(p.action)}账户：${p.name}`, `${accountActionLabel(p.action)} account: ${p.name}`);
    case "account.unlockFailed": return L("无法确认解锁结果。请核对账户名和授权后重试。", "Unlock not confirmed. Check the account name and your access before retrying.");
    case "account.invalidLimits": return L("请输入非负整数。", "Enter nonnegative whole numbers.");
    case "account.limitsUpdated": return L(`已更新 ${p.name} 的额度。`, `Updated limits for ${p.name}. `) + formatLimits(p);
    case "account.creating": return L("正在创建…", "creating…");
    case "account.resetting": return L("正在重置密码…", "resetting password…");
    case "token.incomplete": return L("请填写账户、权限范围和有效期。", "Enter an account, scope and expiry.");
    case "token.issuing": return L("正在签发…", "issuing…");
    case "token.revoking": return L("正在撤销…", "revoking…");
    case "token.configuring": return L("正在配置 MCP 服务…", "configuring MCP service…");
    case "token.disabling": return L("正在停用 MCP 服务…", "disabling MCP service…");
    case "token.revoked": return L(`已撤销 MCP 令牌 ${p.keyId}。`, `Revoked MCP token ${p.keyId}.`);
    case "token.configured": return L(`已将令牌 ${p.keyId} 设为 MCP 服务令牌。`, `Token ${p.keyId} is now the MCP service token.`);
    case "token.disabled": return L("已停用 MCP 服务。", "MCP service disabled.");
    default: return "";
  }
}
function tokenListErrorText(error) {
  return L(`无法读取 MCP 令牌：${b80ErrorBrief(error)}`, `Could not load MCP tokens: ${b80ErrorBrief(error)}`);
}
function mcpServiceErrorText(error) {
  return L(`无法读取 MCP 服务状态：${b80ErrorBrief(error)}`, `Could not load MCP service status: ${b80ErrorBrief(error)}`);
}
function accountListErrorText(error) {
  return L(`无法读取账户：${b80ErrorBrief(error)}`, `Could not load accounts: ${b80ErrorBrief(error)}`);
}
function renderProfileNotice() {
  const element = $("#profile-message");
  if (!element) return;
  const spec = state.profileNotice;
  const text = noticeText(spec);
  element.hidden = !text;
  element.textContent = text;
  element.className = spec && spec.errorState ? "error" : "muted";
}
function setProfileNotice(spec) {
  state.profileNotice = spec;
  renderProfileNotice();
}
function renderAccountDetail() {
  const detail = $("#account-detail");
  if (!detail) return;
  const spec = state.accountDetail;
  if (!spec) { detail.hidden = true; detail.textContent = ""; return; }
  if (spec.ephemeral) {
    // One-time passwords are never cached in state or re-rendered after a
    // language change; the visible receipt is discarded instead.
    state.accountDetail = null;
    detail.hidden = true;
    detail.textContent = "";
    return;
  }
  const text = noticeText(spec);
  detail.hidden = !text;
  detail.textContent = text;
}

function resetAccountAuthorityView() {
  // Fail closed: no account rows/detail or owner-only control may survive a
  // session boundary, login, or role downgrade. Retire both account read and
  // mutation generations so already-issued responses cannot restore any of it.
  state.accountOpSeq += 1;
  state.accountsLoadSeq += 1;
  state.accounts = [];
  state.accountsLoaded = false;
  state.accountListError = null;
  state.accountDetail = null;
  closeLimits();
  renderAccountDetail();
  const rows = $("#account-rows");
  if (rows) rows.innerHTML = "";
  const status = $("#account-status");
  if (status) { status.hidden = true; status.textContent = ""; }
  const createForm = $("#account-create-form");
  if (createForm) createForm.hidden = true;
  const actionHead = $("#page-accounts thead th:last-child");
  if (actionHead) actionHead.hidden = true;
  resetAccountDraft();
  $("#account-unlock-name").value = "";
  $("#account-unlock-form").hidden = true;
  $("#account-unlock-name").disabled = $("#account-unlock").disabled = true;
}

function syncAccountOwnerGate() {
  if (canManageAccounts()) return;
  resetAccountAuthorityView();
  renderAccounts();
}

function accountOperationCurrent(op, epoch, action) {
  return op === state.accountOpSeq && epoch === state.sessionEpoch &&
    (canManageAccounts() || (action === "unlock" && canUnlockByName()));
}

const limitFields = ["max_plan_bytes", "max_runs", "max_running", "step_budget"];
const validLimit = n => Number.isSafeInteger(n) && n >= 0;

function formatLimits(limits, usage = null) {
  const labels = [L("计划存储量（字节）", "Stored plan bytes"), L("累计接收运行数", "Total accepted runs"),
    L("同时运行数", "Concurrent runs"), L("累计算子步数", "Total operator steps")];
  const used = usage && [usage.stored_plan_bytes, usage.accepted_runs, usage.running,
    usage.recorded_steps + usage.interrupted_steps + usage.reserved_steps];
  return limitFields.map((key, i) => `${labels[i]} ${used ? used[i] + " / " : ""}${limits[key]}`).join(used ? "\n" : " · ");
}

function renderComputeUsage() {
  const output = $("#profile-usage-result"), info = state.computeUsage;
  if (!output) return;
  output.hidden = !info;
  output.textContent = "";
  if (!info) return;
  if (info.error) {
    output.textContent = L("暂时无法核实计算额度，请重试。", "Cannot verify compute limits. Try again.");
    return;
  }
  const summary = !info.compute_granted ? L("未获委托计算权限。", "Compute access has not been granted.") :
    !info.limits ? L("已授权，所有者尚未设置额度。", "Access granted. The owner has not allocated limits yet.") :
    [L("已用或预留 / 上限", "Used or reserved / limit"), formatLimits(info.limits, info.usage),
      L(`排队 ${info.usage.queued} 次。步数包含预留和中断的任务。`,
        `Queued runs: ${info.usage.queued}. Steps include reserved and interrupted work.`),
      info.exceeded?.length ? L("已超出额度。", "Limits exceeded.") : ""].filter(Boolean).join("\n");
  output.textContent = summary + "\n" + L("请在发起根的计算位置核对接收状态和费用。", "Check availability and cost under Compute locations on the originating root.");
}

function resetComputeUsage() {
  state.usageSeq += 1;
  state.computeUsage = null;
  const button = $("#profile-usage");
  if (button) button.disabled = false;
  renderComputeUsage();
}

async function checkComputeUsage() {
  if (!state.token) return;
  resetComputeUsage();
  const epoch = state.sessionEpoch, seq = state.usageSeq;
  const current = () => epoch === state.sessionEpoch && seq === state.usageSeq;
  $("#profile-usage").disabled = true;
  try {
    const info = await runQuery("account.compute-usage");
    if (!current()) return;
    const counters = ["recorded_steps", "reserved_steps", "interrupted_steps", "stored_plan_bytes", "accepted_runs", "running", "queued"];
    if (info.username !== state.account?.username || typeof info.compute_granted !== "boolean" ||
        info.analysis_submission !== false || info.cost !== null || (info.limits !== null &&
        (!limitFields.every(key => validLimit(info.limits[key])) ||
         !counters.every(key => validLimit(info.usage?.[key]))))) throw new Error("Invalid compute usage");
    state.computeUsage = info;
  } catch (error) {
    if (!current()) return;
    if (error.status === 401) return signOutLocal();
    state.computeUsage = {error: true};
  } finally {
    if (current()) {
      $("#profile-usage").disabled = false;
      renderComputeUsage();
    }
  }
}

function closeLimits() {
  const form = $("#compute-limits");
  if (!form) return;
  form.hidden = true;
  for (const input of form.querySelectorAll("input")) input.value = "";
  $("#limits-user").textContent = "";
  $("#limits-submit").disabled = false;
}

function grantedUser(name) {
  if (!canManageAccounts() || state.accountListError) return null;
  return state.accounts.find(row => row.username === name && row.compute_granted &&
    row.status === "active" && !row.locked);
}

function editLimits(name) {
  closeLimits();
  const row = grantedUser(name);
  if (!row) return;
  const form = $("#compute-limits");
  $("#limits-user").textContent = name;
  if (row.compute_limits) {
    for (const key of limitFields) form.elements.namedItem(key).value = String(row.compute_limits[key]);
  }
  state.accountDetail = row.compute_limits_error ? errorNotice({code: row.compute_limits_error}) : null;
  renderAccountDetail();
  form.hidden = false;
  form.elements.namedItem("max_plan_bytes").focus();
}

async function setLimits(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const name = $("#limits-user").textContent;
  if (form.hidden || !grantedUser(name)) return closeLimits();
  const args = {name};
  for (const key of limitFields) {
    const input = form.elements.namedItem(key);
    const n = Number(input.value);
    if (!/^\d+$/.test(input.value) || !validLimit(n)) {
      input.focus();
      state.accountDetail = {key: "account.invalidLimits"};
      renderAccountDetail();
      return;
    }
    args[key] = n;
  }
  const op = ++state.accountOpSeq, epoch = state.sessionEpoch;
  $("#limits-submit").disabled = true;
  try {
    const result = await commandWithTicket("account.set-compute-limits", args);
    if (!accountOperationCurrent(op, epoch)) return;
    if (!result.ok) throw result.error;
    if (result.result?.username !== name || !limitFields.every(key => result.result.limits?.[key] === args[key])) {
      throw new Error("Invalid limit receipt");
    }
    state.accountDetail = {key: "account.limitsUpdated", params: args};
    resetComputeUsage();
    await loadAccounts();
  } catch (error) {
    if (!accountOperationCurrent(op, epoch)) return;
    state.accountDetail = error?.code === "cancelled" ? null : errorNotice(error);
  } finally {
    if (accountOperationCurrent(op, epoch)) {
      $("#limits-submit").disabled = false;
      renderAccountDetail();
    }
  }
}

function renderProfileRows() {
  const data = state.profile;
  const table = $("#profile-rows");
  if (!table) return;
  if (!data) {
    table.innerHTML = "";
    return;
  }
  const rows = [
    [L("用户名", "Username"), data.username || "", true],
    [L("角色", "Role"), accountRoleLabel(data.role), false],
    [L("状态", "Status"), accountStatusLabel(data.status), false],
    [L("锁定", "Locked"), data.locked ? L("是", "yes") : L("否", "no"), false],
    [L("创建时间", "Created"), data.created_at || "", true],
    [L("登录到期", "Session expires"), data.expires_at || "", true],
  ];
  table.innerHTML = rows.map(([label, value, raw]) => `
    <tr>
      <th>${esc(label)}</th>
      <td${raw ? " data-no-i18n" : ""}>${esc(value)}</td>
    </tr>`).join("");
}

async function loadProfile(keepUsage = false) {
  if (!keepUsage) resetComputeUsage();
  const seq = ++state.profileLoadSeq;
  const epoch = state.sessionEpoch;
  let data;
  try {
    data = await runQuery("auth.profile");
  } catch (error) {
    if (seq !== state.profileLoadSeq || epoch !== state.sessionEpoch) return;
    resetComputeUsage();
    setProfileNotice(Object.assign(errorNotice(error), { scope: "load" }));
    return;
  }
  if (seq !== state.profileLoadSeq || epoch !== state.sessionEpoch) return;
  if (data?.username !== state.account?.username || data?.role !== state.account?.role) resetComputeUsage();
  state.profile = data;
  const hadOwner = canManageAccounts();
  if (data && (data.username || data.role)) {
    state.account = Object.assign({}, state.account || {}, {
      username: data.username || (state.account && state.account.username) || "",
      role: data.role || (state.account && state.account.role) || "",
    });
    $("#whoami").textContent = state.account.username;
    const identity = $("#menu-identity");
    if (identity) identity.textContent = state.account.username;
    syncAccountNav();
  }
  if (state.profileNotice && state.profileNotice.scope === "load") state.profileNotice = null;
  if (hadOwner && !canManageAccounts()) {
    // A downgrade also makes older profile responses stale, so an owner
    // response already in flight cannot promote this account again.
    state.profileLoadSeq += 1;
  }
  syncAccountOwnerGate();
  syncTokenOwnerGate();
  renderProfileRows();
  renderProfileNotice();
  renderTokenRows();
}

async function changePassword(event) {
  if (event) event.preventDefault();
  const current = $("#profile-current-password").value;
  const next = $("#profile-new-password").value;
  const repeat = $("#profile-new-password-repeat").value;
  if (!current) {
    setProfileNotice(Object.assign({ key: "profile.currentRequired" }, { errorState: true }));
    return;
  }
  if (!next) {
    setProfileNotice(Object.assign({ key: "profile.newRequired" }, { errorState: true }));
    return;
  }
  if (next !== repeat) {
    setProfileNotice(Object.assign({ key: "profile.mismatch" }, { errorState: true }));
    return;
  }
  setProfileNotice({ key: "profile.changing" });
  const epoch = state.sessionEpoch;
  try {
    const outcome = await executeCommand(
      "account.password",
      { old: true, new: true },
      null,
      `${current}\n${next}\n${repeat}\n`,
    );
    if (epoch !== state.sessionEpoch) return;
    if (!outcome.ok) {
      const error = outcome.error || { code: "password_failed", message: "change password failed" };
      setProfileNotice(errorNotice(error));
      return;
    }
    const username = state.account ? state.account.username : "";
    state.token = "";
    state.account = null;
    sessionStorage.removeItem("operon.token");
    showLogin();
    if (username) $("#login-account").value = username;
    $("#login-password").value = "";
    $("#login-error").textContent = L(
      "密码已修改，请使用新密码重新登录。",
      "Password changed; sign in again with the new password.",
    );
  } catch (error) {
    if (epoch !== state.sessionEpoch) return;
    setProfileNotice(errorNotice(error));
  }
}

function generatedPassword(document) {
  const stderr = (document && document.console && document.console.stderr) || "";
  const match = stderr.match(/(?:new one-time password|one-time password) for '[^']+': ([^\r\n]+)/);
  if (match) return match[1].trim();
  const stdout = (document && document.console && document.console.stdout) || "";
  const line = stdout.match(/One-time password: ([^\r\n]+)/);
  return line ? line[1].trim() : "";
}

function accountRoleLabel(role) {
  return { owner: L("所有者", "Owner"), admin: L("管理员", "Admin"), agent: L("普通用户", "Agent") }[role] || L("未知", "Unknown");
}
function accountStatusLabel(status) {
  return { active: L("正常", "Active"), disabled: L("已禁用", "Disabled"), locked: L("已锁定", "Locked") }[status] || L("未知", "Unknown");
}

function resetAccountDraft() {
  $("#account-name").value = "";
  $("#account-role").value = "agent";
  $("#account-role-note").hidden = true;
  $("#account-role-note").textContent = "";
  $("#account-name").disabled = $("#account-role").disabled = $("#account-create").disabled = true;
}

function renderAccountForms() {
  const owner = canManageAccounts();
  const note = $("#account-role-note");
  $("#account-create-form").hidden = !owner;
  const creating = state.accountDetail?.key === "account.creating";
  $("#account-name").disabled = $("#account-role").disabled = $("#account-create").disabled = !owner || creating;
  note.hidden = !owner || $("#account-role").value !== "admin";
  note.textContent = note.hidden ? "" : L(
    "所有者可以自行维护本根。需要请他人安装算子库、部署资产或解锁账户时，再添加管理员。只有所有者能创建账户、重置密码和分配计算额度。",
    "The owner can maintain this root. Add an administrator to let someone else install libraries, deploy assets or unlock accounts. Only the owner can create accounts, reset passwords and set compute limits.");
  const byName = canUnlockByName();
  const busy = state.accountDetail?.key === "account.actionLoading" && state.accountDetail.params.action === "unlock";
  $("#account-unlock-form").hidden = !byName;
  $("#account-unlock-name").disabled = $("#account-unlock").disabled = !byName || busy;
  $("#account-unlock-label").textContent = byName ? L(
    "这里只显示你自己的账户。输入要解锁的账户名。",
    "Only your account is listed. Enter the account name to unlock.") : "";
  $("#account-unlock").textContent = byName ? accountActionLabel("unlock") : "";
}

function renderAccounts() {
  const manager = canManageAccounts();
  const status = $("#account-status");
  renderAccountForms();
  const actionHead = $("#page-accounts thead th:last-child");
  if (actionHead) actionHead.hidden = !manager;
  const listError = state.accountListError;
  if (!state.accountsLoaded) {
    $("#account-rows").innerHTML = "";
    if (status) {
      if (listError) {
        status.hidden = false;
        status.textContent = accountListErrorText(listError);
      } else {
        status.hidden = true;
        status.textContent = "";
      }
    }
    return;
  }
  if (status) {
    if (listError) {
      status.hidden = false;
      status.textContent = accountListErrorText(listError);
    } else {
      status.hidden = state.accounts.length !== 0;
      status.textContent = state.accounts.length ? "" : L("暂无账户。", "No accounts.");
    }
  }
  $("#account-rows").innerHTML = state.accounts.map((row) => {
    const name = esc(row.username || "");
    const role = String(row.role || "").toLowerCase();
    const stateName = String(row.status || "").toLowerCase();
    // account.list exposes a separate locked flag while status stays active.
    // Lock takes precedence until it expires or an authorized account clears it.
    // Keep this outside the manager branch: read-only account rows still render.
    const displayState = row.locked ? "locked" : stateName;
    const buttons = [];
    if (manager) {
      if (stateName === "active" && typeof row.compute_granted === "boolean") {
        const action = row.compute_granted ? "revoke-compute" : "grant-compute";
        buttons.push(`<button class="ghost" type="button" data-account-action="${action}" data-account-name="${name}">${accountActionLabel(action)}</button>`);
        if (row.compute_granted && !row.locked) {
          buttons.push(`<button class="ghost" type="button" data-limits-for="${name}">${accountActionLabel("set-compute-limits")}</button>`);
        }
      }
      buttons.push(`<button class="ghost" type="button" data-reset-password="${name}">${L("改密", "Change password")}</button>`);
      if (row.locked) buttons.push(`<button class="ghost" type="button" data-account-action="unlock" data-account-name="${name}">${L("解锁", "Unlock")}</button>`);
      if (!row.locked && stateName === "disabled") buttons.push(`<button class="ghost" type="button" data-account-action="enable" data-account-name="${name}">${L("启用", "Enable")}</button>`);
      else if (role !== "owner" && !row.locked && stateName === "active") buttons.push(`<button class="ghost" type="button" data-account-action="disable" data-account-name="${name}">${L("禁用", "Disable")}</button>`);
      if (role !== "owner") buttons.push(`<button class="ghost danger" type="button" data-account-action="delete" data-account-name="${name}">${L("删除", "Delete")}</button>`);
    }
    return `
    <tr>
      <td data-no-i18n>${esc(row.username || "")}</td>
      <td>${esc(accountRoleLabel(role))}</td>
      <td>${esc(accountStatusLabel(displayState))}${row.compute_granted === true ? `<br>${L("已授权委托计算", "Compute access granted")}` : ""}</td>
      <td data-no-i18n>${esc(row.created_at || "")}</td>
      ${manager ? `<td><div class="row-actions">${buttons.join(" ")}</div></td>` : ""}
    </tr>`;
  }).join("");
}

async function loadAccounts(keepDraft = false) {
  if (!keepDraft) closeLimits();
  const seq = ++state.accountsLoadSeq;
  const epoch = state.sessionEpoch;
  let result;
  try {
    result = await runQuery("account.list");
  } catch (error) {
    if (seq !== state.accountsLoadSeq || epoch !== state.sessionEpoch) return;
    state.accountListError = noticeError(error);
    closeLimits();
    renderAccounts();
    return;
  }
  if (seq !== state.accountsLoadSeq || epoch !== state.sessionEpoch) return;
  const name = $("#limits-user").textContent;
  const previous = grantedUser(name);
  const rows = result.accounts || [];
  state.accounts = canManageAccounts() ? rows : rows.filter(row => row.username === state.account?.username);
  state.accountsLoaded = true;
  state.accountListError = null;
  if (name) {
    const current = grantedUser(name);
    if (!previous || !current || previous.created_at !== current.created_at ||
        previous.compute_limits_error !== current.compute_limits_error ||
        limitFields.some(key => previous.compute_limits?.[key] !== current.compute_limits?.[key])) closeLimits();
  }
  renderAccounts();
}

async function accountAction(action, name) {
  const unlock = action === "unlock";
  if (!canManageAccounts() && !(unlock && canUnlockByName())) { syncAccountOwnerGate(); return; }
  if (unlock && state.accountDetail?.key === "account.actionLoading") return;
  if (action === "delete" && !window.confirm(L(`确定删除账户 ${name} 吗？`, `Delete account ${name}?`))) return;
  const op = ++state.accountOpSeq;
  const epoch = state.sessionEpoch;
  state.accountDetail = { key: "account.actionLoading", params: { action, name } };
  renderAccountDetail();
  if (unlock) renderAccountForms();
  try {
    const outcome = await commandWithTicket("account." + action, { name });
    if (!accountOperationCurrent(op, epoch, action)) return;
    if (unlock) {
      if (!outcome.ok || outcome.result?.action !== "unlocked" ||
          outcome.result.account?.username !== name || outcome.result.account.locked !== false) {
        throw new Error("Unconfirmed account unlock");
      }
      $("#account-unlock-name").value = "";
    }
    if (!outcome.ok) {
      state.accountDetail = errorNotice(outcome.error || { code: "error", message: "account action failed" });
      renderAccountDetail();
      return;
    }
    state.accountDetail = { key: "account.actionDone", params: { action, name } };
    renderAccountDetail();
    if (action === "delete" && state.account && state.account.username === name) {
      signOutLocal();
      return;
    }
    await loadAccounts();
  } catch (error) {
    if (!accountOperationCurrent(op, epoch, action)) return;
    if (error?.code === "cancelled") state.accountDetail = null;
    else if (unlock) state.accountDetail = {key: "account.unlockFailed"};
    else state.accountDetail = errorNotice(error);
    renderAccountDetail();
  } finally {
    if (unlock && accountOperationCurrent(op, epoch, action)) renderAccountForms();
  }
}

async function createAccount() {
  if (!canManageAccounts()) { syncAccountOwnerGate(); return; }
  if (state.accountDetail?.key === "account.creating") return;
  const name = $("#account-name").value.trim();
  if (!name) return;
  const role = $("#account-role").value;
  const op = ++state.accountOpSeq;
  const epoch = state.sessionEpoch;
  state.accountDetail = { key: "account.creating" };
  renderAccountForms();
  renderAccountDetail();
  try {
    const document = await commandWithTicket("account.create", { name, role });
    if (!accountOperationCurrent(op, epoch)) return;
    if (!document.ok) {
      state.accountDetail = errorNotice(document.error || { code: "error", message: "create failed" });
      renderAccountDetail();
      return;
    }
    const result = document.result || {};
    const account = result.account || {};
    const username = account.username || name;
    const roleValue = account.role || role;
    const roleLabel = accountRoleLabel(String(roleValue).toLowerCase());
    const password = generatedPassword(document);
    const lines = [L(`已创建账户：${username}（${roleLabel}）`, `Created account: ${username} (${roleLabel})`)];
    if (password) lines.push(L(`随机密码：${password}`, `Password: ${password}`));
    lines.push(L("请立即保存，该密码只显示这一次。", "Store it now; it is not shown again."));
    const detail = $("#account-detail");
    state.accountDetail = { ephemeral: true };
    if (detail) {
      detail.hidden = false;
      detail.textContent = lines.join("\n");
    }
    resetAccountDraft();
    await loadAccounts();
  } catch (error) {
    if (!accountOperationCurrent(op, epoch)) return;
    state.accountDetail = error?.code === "cancelled" ? null : errorNotice(error);
    renderAccountDetail();
  } finally {
    if (accountOperationCurrent(op, epoch)) renderAccountForms();
  }
}

async function resetAccount(name) {
  if (!canManageAccounts()) { syncAccountOwnerGate(); return; }
  if (!window.confirm(L(`确定重置账户 ${name} 的密码吗？`, `Reset password for ${name}?`))) return;
  const op = ++state.accountOpSeq;
  const epoch = state.sessionEpoch;
  state.accountDetail = { key: "account.resetting" };
  renderAccountDetail();
  try {
    const document = await commandWithTicket("account.reset", { name });
    if (!accountOperationCurrent(op, epoch)) return;
    if (!document.ok) {
      state.accountDetail = errorNotice(document.error || { code: "error", message: "reset failed" });
      renderAccountDetail();
      return;
    }
    const password = generatedPassword(document);
    const self = state.account && state.account.username === name;
    const lines = [L(`已重置账户：${name}`, `Reset password for: ${name}`)];
    if (password) lines.push(L(`新随机密码：${password}`, `New password: ${password}`));
    lines.push(L("请立即保存，该密码只显示这一次。", "Store it now; it is not shown again."));
    if (self) lines.push(L("当前登录会话已失效，请保存新密码后重新登录。", "The current session was revoked; save the password and sign in again."));
    const detail = $("#account-detail");
    state.accountDetail = { ephemeral: true };
    if (detail) {
      detail.hidden = false;
      detail.textContent = lines.join("\n");
    }
    if (!self && accountOperationCurrent(op, epoch)) await loadAccounts();
  } catch (error) {
    if (!accountOperationCurrent(op, epoch)) return;
    state.accountDetail = errorNotice(error);
    renderAccountDetail();
  }
}

function tokenExpired(row) {
  if (!row || !row.expires_at) return false;
  const when = Date.parse(row.expires_at);
  return Number.isFinite(when) && when <= Date.now();
}

function renderTokenDetail() {
  const detail = $("#token-detail");
  if (!detail) return;
  const spec = state.tokenDetail;
  if (!spec) { detail.hidden = true; detail.textContent = ""; return; }
  if (spec.ephemeral) {
    // Issued secrets (and any one-time client config) exist only in the
    // current DOM rendering, never in state, and disappear on re-render.
    state.tokenDetail = null;
    detail.hidden = true;
    detail.textContent = "";
    return;
  }
  const text = noticeText(spec);
  detail.hidden = !text;
  detail.textContent = text;
}

function syncTokenPreset() {
  const preset = $("#token-preset").value;
  const scope = $("#token-scope");
  scope.hidden = scope.disabled = preset !== "custom";
  $("#token-analysis-note").hidden = preset !== "analysis";
  $("#token-draft-note").hidden = preset !== "draft";
  $("#token-results-note").hidden = preset !== "results";
}

function renderTokenRows() {
  if (!Array.isArray(state.keys)) return;
  const status = $("#token-status");
  const rows = $("#token-rows");
  const listError = state.tokenListError;
  if (!state.tokensLoaded) {
    if (status && status.dataset.ownerGate !== "1") {
      status.hidden = false;
      status.textContent = listError
        ? tokenListErrorText(listError)
        : L("正在读取 MCP 令牌…", "Loading MCP tokens…");
    }
    if (rows) rows.innerHTML = "";
    return;
  }
  if (status && status.dataset.ownerGate !== "1") {
    if (listError) {
      status.hidden = false;
      status.textContent = tokenListErrorText(listError);
    } else {
      status.hidden = state.keys.length !== 0;
      status.textContent = state.keys.length ? "" : L("尚未签发 MCP 令牌。", "No MCP tokens issued.");
    }
  }
  const capability = (state.mcpService && state.mcpService.capability) || {};
  const serviceKeyId = capability.available ? (capability.effective_key_id || "") : "";
  if (!rows) return;
  rows.innerHTML = state.keys.map((row) => {
    const revoked = Boolean(row.revoked);
    const expired = tokenExpired(row);
    const usable = !revoked && !expired;
    const stateLabel = revoked ? L("已撤销", "revoked") : (expired ? L("已过期", "expired") : L("有效", "active"));
    const serving = usable && serviceKeyId && row.key_id === serviceKeyId;
    const stateBadge = serving ? ` <span class="profile-token-badge">${esc(L("当前服务令牌", "service token"))}</span>` : "";
    const expires = row.expires_at
      ? `<td data-no-i18n>${esc(row.expires_at)}</td>`
      : `<td>${esc(L("永久", "never"))}</td>`;
    const actions = [];
    if (usable) {
      actions.push(`<button class="ghost" type="button" data-revoke="${esc(row.key_id)}">${esc(L("撤销", "Revoke"))}</button>`);
      if (!serving && capability.selectable && !state.mcpServiceError) {
        actions.push(`<button class="ghost" type="button" data-use-mcp="${esc(row.key_id)}">${esc(L("设为 MCP 服务令牌", "Use for MCP"))}</button>`);
      }
    }
    return `
    <tr>
      <td data-no-i18n><code>${esc(row.key_id || "")}</code></td>
      <td data-no-i18n>${esc(row.sub || "")}</td>
      <td class="token-scope" data-no-i18n>${esc(row.scope || "*")}</td>
      <td data-no-i18n>${esc(row.created_at || "")}</td>
      ${expires}
      <td>${esc(stateLabel)}${stateBadge}</td>
      <td>${actions.join(" ")}</td>
    </tr>`;
  }).join("");
}

function syncTokenOwnerGate() {
  const allowed = canManageAccounts();
  $("#profile-mcp").hidden = !allowed;
  const issueForm = $("#token-issue-form");
  const issue = $("#token-issue");
  const refresh = $("#refresh-tokens");
  const revoked = $("#token-show-revoked");
  const detail = $("#token-detail");
  const card = $("#mcp-service-card");
  const status = $("#token-status");
  if (issueForm) issueForm.hidden = !allowed;
  if (issue) issue.hidden = !allowed;
  if (refresh) refresh.disabled = !allowed;
  if (revoked) revoked.disabled = !allowed;
  if (card) card.hidden = !allowed;
  if (!allowed) {
    // Fail closed synchronously. Every token read/mutation and every cached
    // token/mcp detail of the previous role or session is now stale.
    state.tokensLoadSeq += 1;
    state.tokenOpSeq += 1;
    state.tokenGeneration += 1;
    state.keys = [];
    state.tokensLoaded = false;
    state.tokenListError = null;
    state.mcpService = null;
    state.mcpServiceError = null;
    state.tokenDetail = null;
    hideMcpClientConfig();
    if (detail) { detail.hidden = true; detail.textContent = ""; }
    const rows = $("#token-rows");
    if (rows) rows.innerHTML = "";
    const url = $("#mcp-service-url");
    if (url) url.textContent = "";
    const serviceState = $("#mcp-service-state");
    if (serviceState) serviceState.textContent = "";
    const disable = $("#mcp-service-disable");
    if (disable) disable.hidden = true;
    if (status) {
      status.hidden = false;
      status.textContent = L(
        "在 Studio 的个人资料页，仅根所有者可以管理 MCP 令牌。",
        "Only the root owner can manage MCP tokens on the Studio profile page."
      );
      status.dataset.ownerGate = "1";
    }
  } else if (status && status.dataset.ownerGate === "1") {
    delete status.dataset.ownerGate;
    status.hidden = true;
    status.textContent = "";
  }
}

async function loadTokens() {
  syncTokenOwnerGate();
  if (!canManageAccounts()) return;
  const seq = ++state.tokensLoadSeq;
  const epoch = state.sessionEpoch;
  state.tokenListError = null;
  renderTokenRows();
  let document;
  try {
    document = await runQuery("mcp-token.list", { all: $("#token-show-revoked").checked });
  } catch (error) {
    if (seq !== state.tokensLoadSeq || epoch !== state.sessionEpoch || !canManageAccounts()) return;
    state.tokenListError = noticeError(error);
    renderTokenRows();
    return;
  }
  if (seq !== state.tokensLoadSeq || epoch !== state.sessionEpoch || !canManageAccounts()) return;
  state.keys = document.keys || [];
  state.tokensLoaded = true;
  state.tokenListError = null;
  renderTokenRows();
  await loadMcpService(seq, epoch);
  if (seq !== state.tokensLoadSeq || epoch !== state.sessionEpoch || !canManageAccounts()) return;
  renderTokenRows();
}

function renderMcpServiceState() {
  const snapshot = state.mcpService;
  const url = $("#mcp-service-url");
  const status = $("#mcp-service-state");
  const disable = $("#mcp-service-disable");
  if (state.mcpServiceError) {
    // A failed request is a real, localizable state: keep it cached in
    // structured form so a language switch re-renders the error, not loading.
    if (url) url.textContent = "";
    if (status) status.textContent = mcpServiceErrorText(state.mcpServiceError);
    if (disable) disable.hidden = true;
    return;
  }
  if (!snapshot) {
    if (url) url.textContent = "";
    if (status) status.textContent = L("正在读取 MCP 服务状态…", "Loading MCP service status…");
    if (disable) disable.hidden = true;
    return;
  }
  const service = snapshot.service || {};
  const capability = snapshot.capability || {};
  const mode = String(capability.mode || "none");
  const available = Boolean(capability.available);
  const selectable = Boolean(capability.selectable);
  const effective = capability.effective_key_id || "";
  if (url) {
    const endpoint = capability.endpoint || "/mcp";
    const address = /^https?:/i.test(endpoint) ? endpoint : `${location.origin}${endpoint}`;
    url.textContent = available ? address : L("不可用（服务未启用 MCP）", "unavailable (MCP is not served)");
  }
  if (status) {
    if (!available) {
      status.textContent = L(
        "当前服务进程未启用 MCP 接口。请通过支持 /mcp 的网关或 operon host serve 启动 Studio 后再选择令牌。",
        "The running process does not serve MCP. Start Studio through an /mcp-capable gateway or operon host serve before selecting a token.",
      );
    } else if (mode === "static" && !effective) {
      status.textContent = L("启动令牌已失效，请使用有效令牌重启服务。", "The startup token is inactive. Restart with a valid token.");
    } else if (mode === "static") {
      status.textContent = L(
        `MCP 服务由启动参数固定使用令牌 ${effective || "（未指定）"}；此页面的令牌选择不会生效。`,
        `MCP service uses the startup token ${effective || "(none)"}; the selection here is not active.`,
      );
    } else if (effective) {
      status.textContent = L(`MCP 服务已启用，正在使用令牌 ${effective}。`, `MCP service is enabled and using token ${effective}.`);
    } else {
      status.textContent = service.enabled && service.key_id
        ? L("所选令牌已失效。请选择有效令牌或停用服务。", "Selected token inactive. Choose a valid token or disable the service.")
        : L("尚未选择令牌。", "No token selected yet.");
    }
  }
  if (disable) disable.hidden = !(selectable && service.enabled);
}

function renderMcpService(document) {
  const source = document || {};
  const service = source.service || {};
  const capability = source.capability || {};
  state.mcpServiceError = null;
  state.mcpService = { service, capability };
  renderMcpServiceState();
}

async function loadMcpService(seq, epochValue) {
  const epoch = epochValue === undefined ? state.sessionEpoch : epochValue;
  const current = () =>
    (seq === undefined || seq === state.tokensLoadSeq) &&
    epoch === state.sessionEpoch && canManageAccounts();
  if (!current()) return;
  state.mcpServiceError = null;
  renderMcpServiceState();
  let document;
  try {
    document = await api("/api/mcp-service");
  } catch (error) {
    if (!current()) return;
    state.mcpServiceError = noticeError(error);
    renderMcpServiceState();
    return;
  }
  if (!current()) return;
  state.mcpServiceError = null;
  renderMcpService(document);
}

function tokenOperationCurrent(op, epoch) {
  return op === state.tokenOpSeq && epoch === state.sessionEpoch && canManageAccounts();
}

async function configureMcpService(keyId) {
  if (!canManageAccounts()) { syncTokenOwnerGate(); return; }
  const previous = state.mcpService?.capability?.effective_key_id;
  if (previous && previous !== keyId && !window.confirm(L(
    `改用 ${keyId} 后，使用 ${previous} 的客户端将断开。继续吗？`,
    `Switch to ${keyId}? Clients using ${previous} will lose access.`))) return;
  const op = ++state.tokenOpSeq;
  const epoch = state.sessionEpoch;
  state.tokenGeneration += 1;
  const activate = $("#token-activate");
  if (activate.dataset.keyId !== keyId) hideMcpClientConfig();
  else activate.disabled = true;
  state.tokenDetail = { key: "token.configuring" };
  renderTokenDetail();
  try {
    const outcome = await api("/api/mcp-service", {
      method: "POST",
      body: JSON.stringify({ key_id: keyId }),
    });
    if (!tokenOperationCurrent(op, epoch)) return;
    state.tokensLoadSeq += 1;
    renderMcpService(outcome);
    renderTokenRows();
    if (outcome.capability?.effective_key_id !== keyId) {
      throw new Error(L("令牌未启用，请核对服务状态。", "Token not enabled. Check the service status."));
    }
    activate.hidden = true;
    state.tokenDetail = { key: "token.configured", params: { keyId } };
    renderTokenDetail();
  } catch (error) {
    if (!tokenOperationCurrent(op, epoch)) return;
    activate.disabled = false;
    state.tokenDetail = errorNotice(error);
    renderTokenDetail();
  }
}

async function disableMcpService() {
  if (!canManageAccounts()) { syncTokenOwnerGate(); return; }
  const op = ++state.tokenOpSeq;
  const epoch = state.sessionEpoch;
  state.tokenGeneration += 1;
  hideMcpClientConfig();
  state.tokenDetail = { key: "token.disabling" };
  renderTokenDetail();
  try {
    const outcome = await api("/api/mcp-service", {
      method: "POST",
      body: JSON.stringify({ key_id: null }),
    });
    if (!tokenOperationCurrent(op, epoch)) return;
    state.tokensLoadSeq += 1;
    renderMcpService(outcome);
    renderTokenRows();
    state.tokenDetail = { key: "token.disabled" };
    renderTokenDetail();
  } catch (error) {
    if (!tokenOperationCurrent(op, epoch)) return;
    state.tokenDetail = errorNotice(error);
    renderTokenDetail();
  }
}

function hideMcpClientConfig() {
  const activate = $("#token-activate");
  activate.hidden = true;
  delete activate.dataset.keyId;
  const card = $("#token-client-config");
  const text = $("#token-client-config-text");
  const copy = $("#token-copy-config");
  if (card) card.hidden = true;
  if (text) text.textContent = "";
  if (copy) { copy.disabled = true; copy.textContent = L("复制配置", "Copy config"); }
}

function renderMcpClientConfig(token, serverConfig) {
  const card = $("#token-client-config");
  const text = $("#token-client-config-text");
  const copy = $("#token-copy-config");
  if (!card || !text || !token) { hideMcpClientConfig(); return; }
  let config = serverConfig;
  if (!config || typeof config !== "object") {
    const capability = (state.mcpService && state.mcpService.capability) || {};
    const endpoint = capability.endpoint || "/mcp";
    const url = /^https?:/i.test(endpoint) ? endpoint : `${location.origin}${endpoint}`;
    config = { mcpServers: { operon: { type: "http", url, headers: { Authorization: `Bearer ${token}` } } } };
  }
  text.textContent = JSON.stringify(config, null, 2);
  card.hidden = false;
  if (copy) { copy.disabled = false; copy.textContent = L("复制配置", "Copy config"); }
}

async function copyMcpClientConfig() {
  const text = $("#token-client-config-text");
  const copy = $("#token-copy-config");
  const value = text ? text.textContent || "" : "";
  if (!value) return;
  let copied = false;
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(value);
      copied = true;
    }
  } catch (_) { copied = false; }
  if (!copied) {
    const area = document.createElement("textarea");
    area.value = value;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    try { copied = document.execCommand("copy"); } catch (_) { copied = false; }
    area.remove();
  }
  if (copy) copy.textContent = copied ? L("已复制", "Copied") : L("复制失败，请手动选择配置文本", "Copy failed; select the configuration text manually");
}

async function issueToken() {
  if (!canManageAccounts()) { syncTokenOwnerGate(); return; }
  const account = $("#token-account").value.trim();
  const preset = $("#token-preset").value;
  const scope = preset === "custom" ? $("#token-scope").value.trim() : `@${preset}`;
  const expires = $("#token-expires").value;
  if (!account || !scope || !expires) {
    state.tokenDetail = { key: "token.incomplete" };
    renderTokenDetail();
    return;
  }
  const op = ++state.tokenOpSeq;
  const epoch = state.sessionEpoch;
  const generation = ++state.tokenGeneration;
  hideMcpClientConfig();
  state.tokenDetail = { key: "token.issuing" };
  renderTokenDetail();
  try {
    const document = await executeCommand("mcp-token.issue", { account, scope, expires });
    if (!tokenOperationCurrent(op, epoch) || generation !== state.tokenGeneration) return;
    if (!document || !document.ok) {
      state.tokenDetail = errorNotice((document && document.error) || { code: "error", message: "token issue failed" });
      renderTokenDetail();
      return;
    }
    const issued = document.result;
    state.tokenDetail = { key: "token.issuedSecret", ephemeral: true };
    const detail = $("#token-detail");
    if (detail) {
      detail.hidden = false;
      detail.textContent = L(`已为 ${account} 签发 ${issued.key_id}。请立即复制此令牌的配置；它只显示这一次。`,
        `Issued ${issued.key_id} for ${account}. Copy the configuration now; it is shown only once.`);
    }
    await loadTokens();
    if (!tokenOperationCurrent(op, epoch) || generation !== state.tokenGeneration) return;
    renderMcpClientConfig(issued.key, issued.mcp_config);
    const activate = $("#token-activate");
    if (issued.key_id && state.mcpService?.capability?.selectable && !state.mcpServiceError) {
      activate.dataset.keyId = issued.key_id;
      activate.disabled = activate.hidden = false;
    }
  } catch (error) {
    if (!tokenOperationCurrent(op, epoch)) return;
    hideMcpClientConfig();
    state.tokenDetail = errorNotice(error);
    renderTokenDetail();
  }
}

async function revokeToken(keyId) {
  if (!canManageAccounts()) { syncTokenOwnerGate(); return; }
  if (!window.confirm(L(`确定撤销 MCP 令牌 ${keyId} 吗？`, `Revoke MCP token ${keyId}?`))) return;
  const op = ++state.tokenOpSeq;
  const epoch = state.sessionEpoch;
  state.tokenGeneration += 1;
  hideMcpClientConfig();
  state.tokenDetail = { key: "token.revoking" };
  renderTokenDetail();
  try {
    const document = await executeCommand("mcp-token.revoke", { key_id: keyId });
    if (!tokenOperationCurrent(op, epoch)) return;
    if (!document || !document.ok) {
      state.tokenDetail = errorNotice((document && document.error) || { code: "error", message: "token revoke failed" });
      renderTokenDetail();
      return;
    }
    state.tokenDetail = { key: "token.revoked", params: { keyId } };
    renderTokenDetail();
    await loadTokens();
  } catch (error) {
    if (!tokenOperationCurrent(op, epoch)) return;
    state.tokenDetail = errorNotice(error);
    renderTokenDetail();
  }
}

async function refreshRoot() {
  const epoch = state.sessionEpoch;
  try {
    const data = await runQuery("root.status");
    if (epoch === state.sessionEpoch) renderRootStatus(data);
  } catch (error) {
    if (epoch === state.sessionEpoch) $("#root-status").textContent = b80ErrorBrief(error);
  }
}

async function loadRootAudit() {
  if (!hasCommand("root.audit")) return;
  const epoch = state.sessionEpoch;
  const detail = $("#root-audit-detail");
  detail.hidden = false;
  detail.textContent = L("正在读取审计链…", "reading audit chain…");
  const args = { limit: Number($("#root-audit-limit").value) || 20 };
  if ($("#root-audit-verify").checked) args.verify = true;
  try {
    const document = await runQuery("root.audit", args);
    if (epoch !== state.sessionEpoch) return;
    detail.textContent = pretty(document);
    const entries = document.entries || [];
    $("#root-audit-rows").innerHTML = entries.slice(-Math.max(1, args.limit)).map((row) => `
      <tr>
        <td>${esc(String(row.seq ?? ""))}</td>
        <td>${esc(row.action || row.event || "")}</td>
        <td>${esc(row.account || row.actor || "")}</td>
        <td>${esc(row.created_at || row.at || "")}</td>
      </tr>`).join("");
  } catch (error) {
    if (epoch === state.sessionEpoch) detail.textContent = b80ErrorBrief(error);
  }
}


function firstCollection(result) {
  for (const value of Object.values(result || {})) {
    if (Array.isArray(value) && value.length && typeof value[0] === "object" && value[0] !== null && !Array.isArray(value[0])) {
      return value;
    }
  }
  return [];
}

function fillTemplate(template, row) {
  return String(template ?? "").replace(/\{\{row\.([A-Za-z0-9_]+)\}\}/g, (_, field) => (
    row[field] === undefined || row[field] === null ? "" : String(row[field])
  ));
}

const MODULE_TAG_LABELS = {
  "asset": ["资产", "Assets"],
  "capsule": ["胶囊", "Capsule"],
  "env": ["环境", "Environment"],
  "graph": ["图", "Graph"],
  "library-build": ["算子库构建", "Library build"],
  "library-installer": ["算子库", "Operator libraries"],
  "run": ["运行", "Runs"],
  "slot-build": ["槽位构建", "Slot build"],
  "slot-installer": ["槽位", "Slots"],
};

function moduleTagLabel(name) {
  const pair = MODULE_TAG_LABELS[String(name || "")];
  return pair ? L(pair[0], pair[1]) : String(name || "");
}

function moduleInventory(catalog, pageRows) {
  const byKey = new Map();
  for (const item of pageRows || []) {
    if (!item || typeof item !== "object") continue;
    byKey.set(`${item.module}@${item.version ?? ""}`, item);
  }
  const rows = [];
  const seen = new Set();
  for (const item of catalog || []) {
    if (!item || typeof item !== "object" || !item.module) continue;
    const key = `${item.module}@${item.version ?? ""}`;
    if (seen.has(key)) continue;
    seen.add(key);
    rows.push({
      module: item.module,
      version: item.version ?? "",
      description: item.description || "",
      pageItem: byKey.get(key) || null,
    });
  }
  for (const item of pageRows || []) {
    if (!item || typeof item !== "object" || !item.module) continue;
    const key = `${item.module}@${item.version ?? ""}`;
    if (seen.has(key)) continue;
    seen.add(key);
    rows.push({
      module: item.module,
      version: item.version ?? "",
      description: "",
      pageItem: item,
    });
  }
  return rows;
}

function moduleAvailability(pageItem) {
  if (pageItem && pageItem.error) return "error";
  if (pageItem && pageItem.page) return "ready";
  return "missing";
}

function moduleStatusText(pageItem) {
  const availability = moduleAvailability(pageItem);
  if (availability === "ready") return L("状态：声明式页面可用", "Status: declarative page available");
  if (availability === "error") return L("状态：页面不可用", "Status: page unavailable");
  return L("状态：无声明式页面", "Status: no declarative page");
}

function renderModuleInventory(rows) {
  const box = document.createElement("section");
  box.id = "module-inventory";
  box.className = "module-inventory";
  const header = document.createElement("div");
  header.className = "module-inventory-head";
  const title = document.createElement("h3");
  title.textContent = L("已发现的模块", "Discovered modules");
  const count = document.createElement("span");
  count.className = "muted module-inventory-count";
  const ready = rows.filter((row) => moduleAvailability(row.pageItem) === "ready").length;
  count.textContent = L(
    `${rows.length} 个模块，${ready} 个声明式页面可用`,
    `${rows.length} modules, ${ready} declarative pages available`,
  );
  header.append(title, count);
  const list = document.createElement("ul");
  list.className = "module-inventory-list";
  for (const entry of rows) {
    const availability = moduleAvailability(entry.pageItem);
    const item = document.createElement("li");
    item.className = "module-inventory-row";
    item.dataset.module = entry.module;
    item.dataset.version = String(entry.version ?? "");
    item.dataset.status = availability;
    const name = document.createElement("code");
    name.className = "module-name";
    name.textContent = entry.module;
    const version = document.createElement("span");
    version.className = "module-version";
    version.textContent = `v${entry.version}`;
    const status = document.createElement("span");
    status.className = `module-status module-status-${availability}`;
    status.textContent = moduleStatusText(entry.pageItem);
    item.append(name, version, status);
    if (entry.description) {
      const description = document.createElement("span");
      description.className = "muted module-description";
      description.textContent = entry.description;
      item.append(description);
    }
    list.appendChild(item);
  }
  box.append(header, list);
  return box;
}

function renderModulePending(outcome) {
  const line = document.createElement("p");
  line.id = "module-pending-state";
  line.className = "module-pending";
  if (!outcome || outcome.status !== "fulfilled") {
    const error = (outcome && outcome.reason) || {};
    line.classList.add("error");
    line.textContent = L(
      `待处理模块状态不可用：${error.code || "error"}: ${error.message || ""}`,
      `Pending-module status unavailable: ${error.code || "error"}: ${error.message || ""}`,
    );
    return line;
  }
  const rootStatus = outcome.value || {};
  if (!Object.prototype.hasOwnProperty.call(rootStatus, "pending_modules") || rootStatus.pending_modules === null || rootStatus.pending_modules === undefined) {
    line.classList.add("muted");
    line.textContent = L("当前根未提供待处理模块状态。", "This root did not provide pending-module status.");
    return line;
  }
  const pending = Number(rootStatus.pending_modules);
  if (!Number.isFinite(pending)) {
    line.classList.add("muted");
    line.textContent = L("待处理模块状态不可用。", "Pending-module status is unavailable.");
    return line;
  }
  if (pending === 0) {
    line.classList.add("muted");
    line.textContent = L("没有待处理的模块操作。", "No pending module actions.");
    return line;
  }
  let text = L(`待处理模块：${pending} 个`, `Pending modules: ${pending}`);
  const backlog = Number(rootStatus.mailbox_backlog);
  const hasBacklog = Object.prototype.hasOwnProperty.call(rootStatus, "mailbox_backlog")
    && rootStatus.mailbox_backlog !== null && rootStatus.mailbox_backlog !== undefined && Number.isFinite(backlog);
  if (hasBacklog) {
    text += L(`；待处理邮箱条目：${backlog} 条。`, `; pending mailbox items: ${backlog}.`);
  } else {
    text += ".";
  }
  line.classList.add("has-pending");
  line.dataset.pending = String(pending);
  line.textContent = text;
  return line;
}

function renderModuleActionNotice() {
  const notice = state.moduleActionNotice;
  if (!notice) return null;
  const box = document.createElement("section");
  box.id = "module-action-result";
  box.className = `module-action-result ${notice.ok ? "is-ok" : "is-error"}`;
  box.setAttribute("role", "status");
  box.setAttribute("aria-live", "polite");
  box.dataset.ok = notice.ok ? "true" : "false";
  box.dataset.command = notice.command;
  const title = document.createElement("h3");
  title.textContent = L("最近一次模块操作", "Last module action");
  const meta = document.createElement("p");
  meta.className = "module-action-meta";
  const command = document.createElement("code");
  command.textContent = notice.command;
  const outcome = document.createElement("strong");
  outcome.className = "module-action-mark";
  outcome.textContent = `${notice.ok ? "ok: true" : "ok: false"} · ${notice.ok ? L("成功", "success") : L("失败", "failure")}`;
  meta.append(command, document.createTextNode(" · "), outcome);
  const output = document.createElement("pre");
  const failure = notice.error || (notice.outcome && notice.outcome.ok === false ? notice.outcome.error : null);
  if (failure) {
    output.textContent = `${failure.code || "error"}: ${failure.message || ""}`;
  } else {
    output.textContent = pretty(notice.outcome && notice.outcome.result !== undefined ? notice.outcome.result : notice.outcome);
  }
  box.append(title, meta, output);
  return box;
}

function renderPanel(body, panel, result) {
  const epoch = state.sessionEpoch;
  body.innerHTML = "";
  if (panel.kind === "table") {
    const rows = firstCollection(result);
    if (!rows.length) {
      const empty = document.createElement("p");
      empty.className = "muted";
      empty.textContent = L("暂无记录。", "no rows");
      body.appendChild(empty);
      return;
    }
    const columns = panel.columns && panel.columns.length
      ? panel.columns
      : Object.keys(rows[0]).slice(0, 6).map((field) => ({ field }));
    const table = document.createElement("table");
    const head = document.createElement("thead");
    const headRow = document.createElement("tr");
    for (const column of columns) {
      const th = document.createElement("th");
      th.textContent = column.label || column.field;
      headRow.appendChild(th);
    }
    const actions = panel.actions || [];
    if (actions.length) {
      const th = document.createElement("th");
      th.textContent = L("操作", "actions");
      headRow.appendChild(th);
    }
    head.appendChild(headRow);
    table.appendChild(head);
    const tbody = document.createElement("tbody");
    for (const row of rows) {
      const tr = document.createElement("tr");
      for (const column of columns) {
        const td = document.createElement("td");
        const value = row[column.field];
        td.textContent = value === undefined || value === null ? "" : String(value);
        tr.appendChild(td);
      }
      if (actions.length) {
        const td = document.createElement("td");
        for (const action of actions) {
          const button = document.createElement("button");
          button.type = "button";
          button.className = "ghost";
          button.textContent = action.label || action.command;
          button.addEventListener("click", async () => {
            if (epoch !== state.sessionEpoch || !button.isConnected) return;
            if (action.confirm) {
              const translated = currentLanguage() === "zh" ? I18N_ZH[normalizeText(action.confirm)] : null;
              if (!window.confirm(translated || action.confirm)) return;
            }
            const args = {};
            for (const [key, value] of Object.entries(action.args || {})) {
              args[key] = fillTemplate(value, row);
            }
            try {
              let ticket = null;
              if (action.ticket && action.ticket !== "none") {
                ticket = await requestTicket(action.command);
                if (!ticket || epoch !== state.sessionEpoch) return;
              }
              const outcome = await executeCommand(action.command, args, ticket);
              if (epoch !== state.sessionEpoch) return;
              const outcomeError = outcome && outcome.ok !== true ? outcome.error : null;
              state.moduleActionNotice = {
                command: action.command,
                args,
                ok: Boolean(outcome && outcome.ok === true),
                outcome,
                error: outcomeError
                  ? { code: outcomeError.code || "error", message: outcomeError.message || String(outcomeError) }
                  : null,
              };
            } catch (error) {
              if (epoch !== state.sessionEpoch) return;
              state.moduleActionNotice = {
                command: action.command,
                args,
                ok: false,
                error: { code: error.code || "error", message: error.message || String(error) },
              };
            }
            try {
              await loadModules();
            } catch (error) {
              if (epoch !== state.sessionEpoch) return;
              const status = $("#modules-status");
              status.hidden = false;
              status.textContent = `${b80ErrorBrief(error)}`;
            }
          });
          td.appendChild(button);
        }
        tr.appendChild(td);
      }
      tbody.appendChild(tr);
    }
    table.appendChild(tbody);
    body.appendChild(table);
    return;
  }
  if (panel.kind === "key-value" || panel.kind === "status") {
    const dl = document.createElement("dl");
    for (const [key, value] of Object.entries(result || {})) {
      if (value !== null && typeof value === "object") continue;
      const dt = document.createElement("dt");
      dt.textContent = key;
      const dd = document.createElement("dd");
      dd.textContent = String(value);
      dl.append(dt, dd);
    }
    if (!dl.children.length) {
      const empty = document.createElement("p");
      empty.className = "muted";
      empty.textContent = L("暂无数据。", "no data");
      body.appendChild(empty);
    } else {
      body.appendChild(dl);
    }
    return;
  }
  const pre = document.createElement("pre");
  pre.textContent = pretty(result);
  body.appendChild(pre);
}

async function renderModule(item, current) {
  const section = document.createElement("section");
  section.className = "module-page";
  const heading = document.createElement("h3");
  if (!item.page) {
    heading.textContent = item.module;
    const note = document.createElement("p");
    note.className = item.error ? "error" : "muted";
    note.textContent = item.error
      ? L(`页面暂不可用：${item.error.code}: ${item.error.message}`, `Page unavailable: ${item.error.code}: ${item.error.message}`)
      : L("该模块没有提供声明式页面", "This module provides no declarative page");
    section.append(heading, note);
    return section;
  }
  const page = item.page.page;
  heading.textContent = page.title || item.module;
  const pageHead = document.createElement("div");
  pageHead.className = "module-page-head";
  const badge = document.createElement("span");
  badge.className = "module-tag";
  badge.dataset.noI18n = "";
  badge.textContent = moduleTagLabel(item.module);
  const meta = document.createElement("span");
  meta.className = "muted module-page-meta";
  meta.dataset.noI18n = "";
  meta.textContent = `${item.module} · v${item.version ?? ""}`;
  pageHead.append(heading, badge, meta);
  const grid = document.createElement("div");
  grid.className = "module-grid";
  const layout = page.layout && page.layout.length
    ? page.layout
    : Object.keys(page.panels).map((panel) => ({ panel, span: 12 }));
  for (const slot of layout) {
    const panel = page.panels[slot.panel];
    const box = document.createElement("div");
    box.className = "module-panel";
    box.style.gridColumn = `span ${Number(slot.span) || 12}`;
    const title = document.createElement("h4");
    title.dataset.noI18n = "";
    title.textContent = panel.title || (slot.panel === "list" ? L("列表", "list") : slot.panel);
    box.appendChild(title);
    const body = document.createElement("div");
    box.appendChild(body);
    grid.appendChild(box);
    try {
      const result = await runQuery(panel.source.command);
      if (!current()) return null;
      renderPanel(body, panel, result);
    } catch (error) {
      if (!current()) return null;
      const failure = document.createElement("p");
      failure.className = "error";
      failure.textContent = `${b80ErrorBrief(error)}`;
      body.appendChild(failure);
    }
  }
  section.append(pageHead, grid);
  return section;
}

async function loadModules() {
  const epoch = state.sessionEpoch, seq = ++state.modulesLoadSeq;
  const current = () => epoch === state.sessionEpoch && seq === state.modulesLoadSeq;
  const status = $("#modules-status");
  const root = $("#modules-root");
  status.hidden = true;
  status.textContent = "";
  const outcomes = await Promise.allSettled([
    runQuery("module.list"),
    runQuery("module.pages"),
    runQuery("root.status"),
  ]);
  if (!current()) return;
  if (outcomes[1].status === "rejected") throw outcomes[1].reason;
  const pagesDocument = outcomes[1].value || {};
  const allPages = Array.isArray(pagesDocument.pages) ? pagesDocument.pages : [];
  const pages = allPages.filter((item) => item && (item.page || item.error));
  state.modulePages = pages;
  const catalogDocument = outcomes[0].status === "fulfilled" ? (outcomes[0].value || {}) : {};
  state.moduleCatalog = Array.isArray(catalogDocument.modules) ? catalogDocument.modules : [];
  const inventory = moduleInventory(state.moduleCatalog, allPages);
  root.innerHTML = "";
  if (outcomes[0].status === "rejected") {
    const error = outcomes[0].reason || {};
    const warning = document.createElement("p");
    warning.className = "error module-inventory-warning";
    warning.textContent = L(
      `模块目录不可用：${error.code || "error"}: ${error.message || ""}`,
      `Module catalog unavailable: ${error.code || "error"}: ${error.message || ""}`,
    );
    root.appendChild(warning);
  }
  if (!inventory.length) {
    const empty = document.createElement("p");
    empty.className = "muted module-empty";
    empty.textContent = L("未发现模块。", "No modules discovered.");
    root.appendChild(empty);
  } else {
    root.appendChild(renderModuleInventory(inventory));
  }
  root.appendChild(renderModulePending(outcomes[2]));
  const notice = renderModuleActionNotice();
  if (notice) root.appendChild(notice);
  if (!pages.length) {
    if (inventory.length) {
      const none = document.createElement("p");
      none.className = "muted module-pages-empty";
      none.textContent = L(
        "当前身份没有可查看的声明式模块页面。",
        "No declarative module pages are visible to this identity.",
      );
      root.appendChild(none);
    }
    return;
  }
  for (const item of pages) {
    const section = await renderModule(item, current);
    if (!current()) return;
    root.appendChild(section);
  }
}


// ---------------------------------------------------------------- canvas (node editor)
const checkpointErrors = new Set([
  "step_failed", "step_timeout", "worker_interrupted", "cancelled", "compute_node_unavailable",
  "checkpoint_failed", "cancellation_check_failed", "cancellation_cleanup_failed", "cleanup_failed",
]);
const canvasState = {
  originalName: null,
  nodes: [], edges: [], seq: 1, drag: null, link: null, selected: null,
  palette: catalogDefaults(),
  operators: [], catalog: null, catalogFailed: false, catalogRequest: 0, graphs: [], history: [], future: [],
  values: new WeakMap(), filenames: new WeakMap(), reads: new Map(), saved: null, conflict: null, capsule: null, busy: false, request: 0,
  view: { x: 0, y: 0, zoom: 1 }, pan: null,
};

// Canvas view/node coordinates are unscaled layout pixels. getBoundingClientRect
// includes CSS zoom, so pointer/rect geometry must be normalised with these ratios.
function canvasViewportMetrics() {
  const canvas = $("#canvas");
  if (!canvas) return null;
  const rect = canvas.getBoundingClientRect();
  const scaleX = canvas.offsetWidth ? rect.width / canvas.offsetWidth : 1;
  const scaleY = canvas.offsetHeight ? rect.height / canvas.offsetHeight : 1;
  return {
    left: rect.left + (canvas.clientLeft || 0) * scaleX,
    top: rect.top + (canvas.clientTop || 0) * scaleY,
    width: canvas.clientWidth || rect.width / (scaleX || 1),
    height: canvas.clientHeight || rect.height / (scaleY || 1),
    scaleX: scaleX || 1,
    scaleY: scaleY || 1,
  };
}

function canvasSnapshot() {
  // Preserve a raw input's identity across undo, without copying its content into history.
  return {
    // Parameter scalars include immutable JSON number tokens that cannot be structured-cloned.
    nodes: canvasState.nodes.map(node => node.raw ? {...node} :
      {...node, params:{...node.params}, finals:{__proto__:null, ...node.finals}, invalidFields:{...node.invalidFields}}),
    edges: canvasState.edges.map((edge) => ({ ...edge })),
    seq: canvasState.seq,
    view: { x: canvasState.view.x, y: canvasState.view.y, zoom: canvasState.view.zoom },
  };
}

function canvasPushHistory() {
  canvasState.history.push(canvasSnapshot());
  if (canvasState.history.length > 80) canvasState.history.shift();
  canvasState.future = [];
  canvasSyncHistoryButtons();
}

function canvasSyncHistoryButtons() {
  const undo = $("#canvas-undo");
  const redo = $("#canvas-redo");
  if (undo) undo.disabled = canvasState.history.length === 0;
  if (redo) redo.disabled = canvasState.future.length === 0;
}

function canvasRestore(parsed) {
  canvasState.reads.clear();
  canvasState.drag = null;
  canvasState.nodes = parsed.nodes || [];
  canvasState.edges = parsed.edges || [];
  canvasState.seq = parsed.seq || canvasState.nodes.length + 1;
  if (parsed.view && Number.isFinite(parsed.view.x) && Number.isFinite(parsed.view.y) && Number.isFinite(parsed.view.zoom)) {
    canvasState.view = { x: parsed.view.x, y: parsed.view.y, zoom: canvasClampZoom(parsed.view.zoom) };
  }
  canvasState.selected = null;
  canvasState.link = null;
  renderCanvas();
  renderCanvasInspector();
}

function canvasUndo() {
  if (!canvasState.history.length) return canvasStatus("没有可撤销的操作", "Nothing to undo");
  canvasState.future.push(canvasSnapshot());
  canvasRestore(canvasState.history.pop());
  canvasSyncHistoryButtons();
  canvasStatus("已撤销", "Undone");
}

function canvasRedo() {
  if (!canvasState.future.length) return canvasStatus("没有可重做的操作", "Nothing to redo");
  canvasState.history.push(canvasSnapshot());
  canvasRestore(canvasState.future.pop());
  canvasSyncHistoryButtons();
  canvasStatus("已重做", "Redone");
}

let canvasStatusPair = null;
function canvasStatus(zhMessage, enMessage) {
  const el = $("#canvas-status");
  if (!el) return;
  canvasStatusPair = {
    zh: zhMessage || "",
    en: enMessage === undefined ? (zhMessage || "") : (enMessage || ""),
  };
  el.hidden = false;
  el.textContent = currentLanguage() === "zh" ? canvasStatusPair.zh : canvasStatusPair.en;
}

function refreshCanvasStatus() {
  const el = $("#canvas-status");
  if (!el || !canvasStatusPair) return;
  el.hidden = false;
  el.textContent = currentLanguage() === "zh" ? canvasStatusPair.zh : canvasStatusPair.en;
}

function canvasResult(message) {
  const el = $("#canvas-result");
  if (!el) return;
  el.hidden = !message;
  el.textContent = message || "";
}

// Only declared graph bindings and raw input names are saved. See docs/protocol/graph.md.
const canvasGraphPool = { rows: [], loaded: false, error: "", search: "", unavailable: 0 };

function resetCanvasSession() {
  canvasRuns.reset();
  canvasState.request++;
  canvasState.catalogRequest++;
  canvasState.catalog = null;
  canvasState.palette = catalogDefaults();
  for (const id of ["sources","category","pages"]) {
    const box = $("#canvas-" + id);
    box.onclick = box.onchange = null;
    box.replaceChildren();
    box.hidden = true;
  }
  canvasState.values = new WeakMap();
  canvasState.filenames = new WeakMap();
  canvasState.reads.clear();
  canvasState.saved = canvasState.conflict = canvasState.capsule = canvasState.pan = null;
  canvasState.operators = [];
  canvasState.seq = 1;
  canvasState.view = {x: 0, y: 0, zoom: 1};
  canvasState.busy = false;
  $("#canvas-graph-id").value = "canvas_graph";
  canvasState.originalName = null;
  $("#canvas-name").value = $("#canvas-search").value = "";
  $("#page-canvas").inert = false;
  for (const name of ["nodes", "edges", "inspector", "palette", "saved-summary", "binding"]) $("#canvas-" + name).textContent = "";
  canvasStatus("", "");
  canvasResult("");
  canvasSyncHistoryButtons();
  canvasUpdateMeta();
}

const revisionReview = {base: "", selected: "", changes: null, error: "", request: 0};

function resetRevisionReview(base = "") {
  Object.assign(revisionReview, {base, selected: "", changes: null, error: ""});
  revisionReview.request++;
  renderRevisionReview();
}

function renderRevisionReview() {
  const panel = $("#canvas-revision-review");
  const {base, selected, changes, error} = revisionReview;
  panel.hidden = !base;
  if (!base) return panel.replaceChildren();
  const digest = id => `<code title="${esc(id)}">${esc(id.slice(0, 12))}</code>`;
  const pair = `${L("基准", "Baseline")} ${digest(base)}` +
    (selected ? ` → ${L("对照", "Selected")} ${digest(selected)}` : "");
  const status = error || (!selected ? L("选择另一条修订进行对照，画布与输入保持不变。",
    "Choose another revision. Your canvas and inputs stay unchanged.") :
    !changes ? L("正在读取修订…", "Loading revisions…") :
    changes.length ? L(`共 ${changes.length} 处改动`, `${changes.length} changes`) : L("内容一致", "No changes"));
  const heading = `<div class="revision-review-head"><strong>${pair}</strong><span role="status">${esc(status)}</span>
    <button type="button" class="ghost" data-review-clear>${L("清除基准", "Clear baseline")}</button></div>`;
  if (!changes?.length) {
    panel.innerHTML = heading;
    return;
  }
  const labels = {
    graph: L("图属性", "Graph"), input: L("原始输入", "Input"), operator: L("算子", "Operator"),
    parameter: L("参数", "Parameter"), connection: L("连接", "Connection"), output: L("写出文件", "Output"),
  };
  const value = (item, side) => {
    if (!Object.hasOwn(item, side)) return '<span class="muted">—</span>';
    const v = item[side];
    if (item.kind === "operator")
      return `<code>${esc(v.operator_id)}</code><br>${esc(v.library_id)}@${esc(v.library_version)}`;
    return `<code>${esc(JSON.stringify(v))}</code>`;
  };
  panel.innerHTML = heading + `<div class="revision-review-scroll">
    <table><thead><tr><th>${L("位置", "Field")}</th><th>${L("基准值", "Before")}</th><th>${L("对照值", "After")}</th></tr></thead>
    <tbody>${changes.map(row => `<tr data-review-kind="${esc(row.kind)}">
      <th scope="row"><span>${esc(labels[row.kind])}</span><code>${row.node ? esc(row.node) + "." : ""}${esc(row.key)}</code></th>
      <td>${value(row, "before")}</td><td>${value(row, "after")}</td></tr>`).join("")}</tbody></table></div>`;
}

async function compareSavedRevisions(revision) {
  const base = revisionReview.base;
  if (!base || base === revision) return;
  const epoch = state.sessionEpoch;
  const request = ++revisionReview.request;
  const current = () => request === revisionReview.request && epoch === state.sessionEpoch;
  Object.assign(revisionReview, {selected: revision, changes: null, error: ""});
  renderRevisionReview();
  try {
    const reply = await runQuery("analysis.show", {revision, base_revision: base});
    if (!current()) return;
    if (reply.revision !== revision || reply.base_revision !== base || !Array.isArray(reply.changes))
      throw new Error(L("修订对照结果不完整。", "Incomplete revision comparison."));
    revisionReview.changes = reply.changes;
  } catch (error) {
    if (!current()) return;
    revisionReview.error = b80ErrorBrief(error);
  }
  renderRevisionReview();
  $("#canvas-revision-review").scrollIntoView({block: "nearest"});
}

function renderCanvasSavedGraphs() {
  const base = revisionReview.base;
  renderRevisionReview();
  const body = $("#canvas-saved-rows");
  const summary = $("#canvas-saved-summary");
  const query = canvasGraphPool.search.toLowerCase().trim();
  const exact = /^[0-9a-f]{64}$/.test(query);
  const shown = canvasGraphPool.rows.filter(row => exact ? row.revision === query :
    [row.name, row.graph_id, row.revision].some(text => text.toLowerCase().includes(query)));
  summary.textContent = canvasGraphPool.error || L(
    `显示 ${shown.length} 条修订。载入会替换画布及当前输入，请先保存草稿。`,
    `Showing ${shown.length} revisions. Loading replaces the canvas and its inputs. Save your draft first.`);
  if (canvasGraphPool.unavailable) summary.textContent += " " + historyWarning(canvasGraphPool.unavailable);
  body.innerHTML = shown.map(row => `<tr data-canvas-graph-id="${esc(row.graph_id)}">
    <td data-no-i18n><strong>${esc(row.name)}</strong> · <code>${esc(row.graph_id)}</code></td>
    <td><code title="${esc(row.revision)}">${esc(row.revision.slice(0,12))}</code> ${row.current ? L("最新","Current") : ""}</td>
    <td>${esc(row.input_count)}</td><td>${esc(row.node_count)} / ${esc(row.edge_count)}</td><td>${esc(row.output_count)}</td>
    <td class="canvas-saved-actions"><button type="button" class="ghost" data-canvas-graph-load="${esc(row.revision)}">${L("载入","Load")}</button>
      ${!base || base === row.revision ?
        `<button type="button" class="ghost" data-canvas-graph-base="${esc(row.revision)}" aria-pressed="${!!base}">${base ? L("已设基准","Baseline") : L("设为基准","Set baseline")}</button>` :
        `<button type="button" class="ghost" data-canvas-graph-compare="${esc(row.revision)}">${L("对照","Compare")}</button>`}</td>
  </tr>`).join("");
}

function validGraphRows(rows) {
  return Array.isArray(rows) && rows.every(row =>
    typeof row.name === "string" && typeof row.graph_id === "string" && /^[0-9a-f]{64}$/.test(row.revision) &&
    Number.isInteger(row.node_count) && Number.isInteger(row.edge_count) &&
    Number.isInteger(row.input_count) && Number.isInteger(row.output_count));
}

function sortGraphRows(rows) {
  return rows.sort((a,b) => a.graph_id.localeCompare(b.graph_id) || Number(b.current) - Number(a.current));
}

async function refreshCanvasGraphPool() {
  const epoch = state.sessionEpoch;
  const request = ++canvasState.request;
  const active = () => epoch === state.sessionEpoch && request === canvasState.request;
  try {
    const listing = await runQuery("analysis.list");
    if (!active()) return;
    if (!validGraphRows(listing.graphs)) {
      throw new Error(L("修订列表不完整。", "Incomplete revision list."));
    }
    canvasGraphPool.unavailable = unavailableHistory(listing);
    canvasGraphPool.rows = sortGraphRows(listing.graphs);
    canvasGraphPool.loaded = true;
    canvasGraphPool.error = "";
  } catch (error) {
    if (!active()) return;
    canvasGraphPool.rows = [];
    canvasGraphPool.unavailable = 0;
    canvasGraphPool.loaded = false;
    canvasGraphPool.error = b80ErrorBrief(error);
  }
  if (revisionReview.base && !canvasGraphPool.rows.some(r => r.revision === revisionReview.base)) resetRevisionReview();
  renderCanvasSavedGraphs();
}

async function initCanvas() {
  const request = ++canvasState.catalogRequest;
  const chooser = $("#canvas-inspector [data-choose-columns]");
  if (chooser) chooser.disabled = true;
  canvasRuns.restore();
  canvasState.catalog = null;
  canvasState.catalogFailed = false;
  canvasState.operators = [];
  renderCanvasPalette();
  canvasSyncActions();
  await refreshCanvasGraphPool();
  if (request !== canvasState.catalogRequest) return;
  try {
    const catalog = await runQuery("analysis.discover");
    if (request !== canvasState.catalogRequest) return;
    if (!Array.isArray(catalog.operators) || !catalog.operators.every(validOperator)) throw new Error("Invalid operator catalog");
    canvasState.operators = catalog.operators.map(op => ({
      ...op, id: op.operator_id, description: operatorDescription(catalog, op),
    }));
    canvasState.catalog = catalog;
    canvasState.inputLimit = catalog.max_inputs_json_bytes;
  } catch (error) {
    if (request !== canvasState.catalogRequest) return;
    canvasState.catalogFailed = true;
    canvasResult(b80ErrorBrief(error));
  }
  renderCanvasPalette();
  renderCanvas();
  renderCanvasInspector();
}

function renderCanvasPalette() {
  const host = $("#canvas-palette");
  const {palette, catalog} = canvasState;
  const index = catalogSource("canvas", catalog, palette, renderCanvasPalette);
  const matches = operatorSearch($("#canvas-search").value, canvasState.operators);
  const rows = index ? [] : canvasState.operators.filter(op => inCatalogGroup(catalog, palette, op) &&
    matches(op, op.description));
  const {page, pages, visible} = index || catalogPage(palette, rows, 16);
  const pager = $("#canvas-pages");
  pager.hidden = pages < 2;
  pager.innerHTML = pages < 2 ? "" : `
    <button type="button" class="ghost" data-page="-1" aria-label="${L("上一页","Previous page")}" ${!page ? "disabled" : ""}>‹</button>
    <span>${page + 1} / ${pages}</span>
    <button type="button" class="ghost" data-page="1" aria-label="${L("下一页","Next page")}" ${page === pages - 1 ? "disabled" : ""}>›</button>`;
  pager.onclick = event => {
    const move = event.target.closest("button[data-page]");
    if (!move) return;
    palette.page += Number(move.dataset.page);
    renderCanvasPalette();
  };
  host.scrollTop = 0;
  if (index) {
    host.innerHTML = index.html;
    return;
  }
  const empty = canvasState.catalogFailed ? L("算子目录加载失败。","Could not load the operator catalog.")
    : !canvasState.catalog ? L("正在加载算子…","Loading operators…")
    : canvasState.operators.length ? L("未找到匹配的算子。","No matching operators.")
    : L("暂无可选算子。可安装算子库开始编排，或打开已有胶囊复算。",
        "No operators available. Install a library to build graphs, or open a capsule to rerun it.");
  host.innerHTML = `<button type="button" class="ghost" data-add-input>${L("添加原始输入", "Add raw input")}</button>
    <p class="muted small">${L("保存仅记录图。打包才会将所有输入发送到当前工作空间。", "Save stores the graph only. Building sends all inputs to this workspace.")}</p>
    ${canvasState.catalog?.ambiguous_operators?.length ? `<p class="error-text small">${esc(operatorConflict(canvasState.catalog))}</p>` : ""}
    ${visible.map(op => `<button type="button" class="palette-item" ${catalogRole(op) === "invalid" || !op.python_runtime || missingValidation(catalog, op) ? "disabled" : 'draggable="true"'} data-operator="${esc(op.operator_id)}"
      data-library="${esc(op.library_id)}" data-version="${esc(op.library_version)}"
      title="${esc([bindingLabel(op),op.description?.[currentLanguage()]].filter(Boolean).join(" · "))}">
      <span class="palette-head">${operatorIconHtml(op)}<span class="palette-name" data-no-i18n>${esc(catalogName(op.library_id, op.operator_id))}</span></span>
      <span class="palette-id">${esc([libraryLabel(op), operatorScope(canvasState.catalog, op)].filter(Boolean).join(" · "))}</span>
      <small class="form-counts">${formLabel(op)}</small></button>`).join("") ||
      `<p class="muted small">${empty}</p>`}`;
  host.querySelector("[data-add-input]").onclick = canvasAddInput;
  for (const button of host.querySelectorAll("[data-operator]")) {
    button.onclick = () => canvasAddNode(elementBinding(button));
    button.ondragstart = event => {
      event.dataTransfer.setData("text/operator", button.dataset.operator);
      event.dataTransfer.setData("text/library", button.dataset.library);
      event.dataTransfer.setData("text/library-version", button.dataset.version);
      event.dataTransfer.effectAllowed = "copy";
    };
  }
}

function canvasSpec(node) {
  return canvasState.operators.find(op => sameBinding(op, node.operator));
}

function canvasAddInput() {
  let i = 1;
  while (canvasState.nodes.some(node => node.key === "input.csv" + i)) i++;
  const id = "csv" + i;
  canvasPushHistory();
  const key = "input." + id;
  canvasState.nodes.push({raw: true, inputRef: {}, key, title: id, file: id + ".csv", ...canvasNextPoint()});
  canvasSelect({key});
}

function canvasDefaults(spec) {
  const params = Object.create(null);
  for (const [name, field] of Object.entries(spec.parameters)) {
    if (field && Object.prototype.hasOwnProperty.call(field, "default")) params[name] = field.default;
  }
  return params;
}

function canvasNextPoint() {
  const index = canvasState.nodes.length;
  return { x: 48 + (index % 3) * 250, y: 36 + Math.floor(index / 3) * 190 };
}

async function canvasAddNode(operator, point) {
  const spec = canvasSpec({operator});
  if (!spec) return canvasStatus("请先选择已安装的算子。", "Choose an installed operator.");
  if (!spec.python_runtime) return canvasStatus("未声明 Python 运行时，仅供查阅。", "No declared Python runtime. View only.");
  if (missingValidation(canvasState.catalog, spec)) return canvasStatus("缺少验证证据，仅供查阅。", "Missing validation evidence. View only.");
  if (catalogRole(spec) === "invalid") return canvasStatus("端口不兼容，仅供查看。", "Incompatible ports. View only.");
  canvasPushHistory();
  let key;
  do { key = "n" + canvasState.seq++; } while (canvasState.nodes.some(n => n.key === key));
  const node = {
    key, operator: operatorBinding(spec), title: spec.operator_id,
    params: canvasDefaults(spec), finals: Object.create(null), ...(point || canvasNextPoint()),
  };
  canvasState.nodes.push(node);
  canvasSelect(node);
}

function canvasSource(node, port) {
  return node.raw ? node.key : node.key + "." + port;
}

function canvasSources(node, input) {
  const spec = canvasSpec(node), kind = spec?.inputs[input];
  const role = catalogRole(spec);
  if (role === "invalid" || (role === "reader" ? kind !== "text" : kind !== "form")) return new Map();
  const descendants = new Set([node.key]);
  const queue = [node.key];
  for (const key of queue) {
    for (const edge of canvasState.edges) {
      if (edge.from === key && !descendants.has(edge.to)) {
        descendants.add(edge.to);
        queue.push(edge.to);
      }
    }
  }
  const choices = new Map();
  for (const other of canvasState.nodes) {
    if (descendants.has(other.key) || !!other.raw !== (kind === "text")) continue;
    const source = canvasSpec(other);
    if (!other.raw && catalogRole(source) === "invalid") continue;
    const outputs = other.raw ? {"": "text"} : source?.outputs;
    for (const [output, type] of Object.entries(outputs || {})) {
      if (type === kind) choices.set(canvasSource(other, output), {from: other.key, output});
    }
  }
  return choices;
}

function canvasConnect(node, input, source) {
  const choice = canvasSources(node, input).get(source);
  if (source && !choice) {
    canvasStatus("连接会形成环路或类型不匹配。", "The connection creates a cycle or the types do not match.");
    return;
  }
  canvasPushHistory();
  canvasState.edges = canvasState.edges.filter(edge => edge.to !== node.key || edge.to_input !== input);
  if (choice) canvasState.edges.push({...choice, to: node.key, to_input: input});
  canvasSelect(node);
}

function canvasBindings(node) {
  return Object.fromEntries(canvasState.edges.filter(edge => edge.to === node.key)
    .map(edge => [edge.to_input, edge.output ? edge.from + "." + edge.output : edge.from]));
}

function canvasUpdateMeta() {
  canvasSyncActions();
  const nodes = $("#canvas-meta-nodes");
  const edges = $("#canvas-meta-edges");
  if (nodes) nodes.textContent = `${canvasState.nodes.length} ${L("个节点", "nodes")}`;
  if (edges) edges.textContent = `${canvasState.edges.length} ${L("条连接", "edges")}`;
}

function renderCanvas() {
  const host = $("#canvas-nodes");
  const svg = $("#canvas-edges");
  if (!host || !svg) return;
  const empty = $("#canvas-empty");
  if (empty) empty.hidden = canvasState.nodes.length > 0;
  const view = canvasState.view;
  const viewport = $("#canvas-viewport");
  if (viewport) viewport.style.transform = `translate(${view.x}px, ${view.y}px) scale(${view.zoom})`;
  const zoomLabel = $("#canvas-zoom-label");
  if (zoomLabel) zoomLabel.textContent = `${Math.round(view.zoom * 100)}%`;
  host.innerHTML = canvasState.nodes.map((node, index) => {
    const spec = canvasSpec(node);
    const inputs = Object.keys(spec?.inputs || {});
    const outputs = node.raw ? [""] : Object.keys(spec?.outputs || {});
    const name = node.raw ? node.title : catalogName(node.operator.library_id, node.title);
    const paramCount = Object.keys(node.params || {}).length;
    const subtitle = node.raw ? node.file : [node.key, libraryLabel(node.operator),
      paramCount && L(`参数 ${paramCount}`, `${paramCount} params`)].filter(Boolean).join(" · ");
    return `<div class="workflow-node${canvasState.selected === node.key ? " is-selected selected" : ""}" data-node="${esc(node.key)}"${node.idDraft === undefined ? "" : ' aria-invalid="true"'} style="left:${node.x}px;top:${node.y}px">
      <div class="input-row">
        ${inputs.length ? inputs.map(port => `<div class="node-port-row">
          <span class="port-label" data-no-i18n>${esc(port)}</span>
          <span class="canvas-handle target port-in" data-node="${esc(node.key)}" data-input="${esc(port)}" title="${esc(port)}"></span>
        </div>`).join("") : `<div class="node-port-row">${node.raw ? L("原始输入","Raw input") : "—"}</div>`}
        <button type="button" class="node-remove" data-remove="${esc(node.key)}" title="移除节点">&times;</button>
      </div>
      <div class="node-body" role="button" tabindex="0" aria-label="${esc(name + ' · ' + subtitle)}">
        <div class="node-icon">${operatorIconHtml({ id: node.raw ? "input" : node.operator.operator_id })}</div>
        <div class="node-copy" data-no-i18n>
          <strong data-no-i18n title="${esc(node.raw ? node.file : bindingLabel(node.operator))}">${esc(name)}</strong>
          <p title="${esc(subtitle)}">${esc(subtitle)}</p>
        </div>
        <span class="node-state">${String(index + 1).padStart(2, "0")}</span>
      </div>
      <div class="output-row">
        ${outputs.length ? outputs.map(port => `<div class="node-port-row">
          <span class="port-label" data-no-i18n>${esc(port || "text")}</span>
          ${node.raw || spec.outputs[port] === "form" ? `<span class="canvas-handle source port-out" data-out="${esc(node.key)}"
            data-port="${esc(port)}" title="${esc(port || node.key)}"></span>` :
            `<small class="terminal-port">${spec.outputs[port] === "json" ? L("日志","Log") : L("文件","File")}</small>`}
        </div>`).join("") : `<div class="node-port-row">${L("算子不可用","Unavailable")}</div>`}
      </div>
    </div>`;
  }).join("");
  // Use layout pixels for connectable handles, independent of canvas zoom.
  const anchors = new Map();
  for (const port of host.querySelectorAll(".canvas-handle")) {
    const {node, input, out, port: output} = port.dataset;
    const row = port.parentElement;
    anchors.set(JSON.stringify([node || out, input, output]), row.offsetTop + row.offsetHeight / 2 + 1);
  }
  const edgePaths = canvasState.edges.map((edge, index) => {
    const from = canvasState.nodes.find((row) => row.key === edge.from);
    const to = canvasState.nodes.find((row) => row.key === edge.to);
    if (!from || !to) return "";
    const x1 = from.x + 232;
    const y1 = from.y + (anchors.get(JSON.stringify([edge.from, null, edge.output || ""])) ?? 114);
    const x2 = to.x - 8;
    const y2 = to.y + (anchors.get(JSON.stringify([edge.to, edge.to_input, null])) ?? 14);
    const curve = Math.max(48, Math.abs(x2 - x1) * 0.5);
    return `<path class="canvas-edge" data-edge="${index}" d="M ${x1} ${y1} C ${x1 + curve} ${y1}, ${x2 - curve} ${y2}, ${x2} ${y2}" marker-end="url(#canvas-arrow)" />`;
  }).join("");
  svg.innerHTML = `<defs><marker id="canvas-arrow" viewBox="-1 -5 10 10" refX="0" refY="0" markerWidth="10" markerHeight="10" markerUnits="userSpaceOnUse" orient="auto" overflow="visible"><path d="M 0 -3.5 L 8 0 L 0 3.5 Z" class="canvas-arrow-head"/></marker></defs>${edgePaths}`;
  wireCanvas();
  canvasUpdateMeta();
}

function wireCanvas() {
  for (const holder of document.querySelectorAll("#canvas-nodes .workflow-node")) {
    holder.querySelector(".node-body").onkeydown = event => {
      if (event.key !== "Enter" && event.key !== " ") return;
      event.preventDefault();
      canvasSelect({key:holder.dataset.node});
      $("#canvas-inspector [data-node-id]").focus();
    };
    holder.addEventListener("mousedown", (event) => {
      if (event.target.closest(".canvas-handle") || event.target.closest("button")) return;
      const node = canvasState.nodes.find((row) => row.key === holder.dataset.node);
      if (!node) return;
      event.preventDefault();
      const metrics = canvasViewportMetrics();
      canvasState.drag = {
        key: node.key, sx: event.clientX, sy: event.clientY, ox: node.x, oy: node.y,
        scaleX: metrics ? metrics.scaleX : 1, scaleY: metrics ? metrics.scaleY : 1,
      };
    });
    holder.addEventListener("click", (event) => {
      if (event.target.closest("button")) return;
      const node = canvasState.nodes.find((row) => row.key === holder.dataset.node);
      canvasSelect(node || null);
    });
  }
  for (const button of document.querySelectorAll("#canvas-nodes [data-remove]")) {
    button.addEventListener("click", (event) => {
      event.stopPropagation();
      canvasRemove(button.dataset.remove);
    });
  }
  for (const output of document.querySelectorAll("#canvas-nodes .port-out")) {
    output.addEventListener("mousedown", (event) => {
      event.preventDefault();
      event.stopPropagation();
      canvasState.link = { node: output.dataset.out, output: output.dataset.port };
      canvasStatus("拖到输入端口后松开以连接", "Release on an input port to connect");
    });
  }
  for (const input of document.querySelectorAll("#canvas-nodes .port-in")) {
    input.addEventListener("mouseup", (event) => {
      event.stopPropagation();
      const link = canvasState.link;
      canvasState.link = null;
      if (!link) return;
      const target = canvasState.nodes.find(row => row.key === input.dataset.node);
      if (target) canvasConnect(target, input.dataset.input, link.output ? link.node + "." + link.output : link.node);
    });
  }
  for (const path of document.querySelectorAll("#canvas-edges path.canvas-edge")) {
    path.addEventListener("click", (event) => {
      event.stopPropagation();
      const index = Number(path.dataset.edge);
      if (Number.isInteger(index)) {
        canvasPushHistory();
        canvasState.edges.splice(index, 1);
        canvasStatus("连接已删除", "Edge removed");
        renderCanvas();
        renderCanvasInspector();
      }
    });
  }
}

function canvasSelect(node) {
  canvasState.selected = node ? node.key : null;
  renderCanvas();
  renderCanvasInspector();
}

function canvasDiscardBuild() {
  canvasState.checked = null;
  if (!canvasState.capsule) return;
  canvasState.capsule = null;
  canvasRuns.close();
  canvasResult("");
  canvasStatus("内容已更改，请重新打包。", "Content changed. Build the capsule again.");
}

// A textarea exposes CR, LF and CRLF as LF. Splice only the edit back into
// the original file so unrelated quoted fields retain their exact contents.
function textEditReader(area) {
  let selection;
  area.onbeforeinput = () => {
    selection = {start:area.selectionStart, end:area.selectionEnd};
  };
  return (previous, event) => {
    const bounds = selection;
    selection = null;
    const after = area.value;
    if (!previous?.includes("\r") || (!bounds && !event.inputType)) return after;
    const before = previous.replace(/\r\n?/g, "\n");
    if (before === after) return previous;
    // Limit both matches to the unselected text, even among identical lines.
    let start = 0, end = before.length, next = after.length;
    const left = bounds ? Math.min(bounds.start, area.selectionStart) : before.length;
    while (start < left && start < next && before[start] === after[start]) start++;
    const right = Math.max(start, bounds?.end ?? 0);
    while (end > right && next > start && before[end - 1] === after[next - 1]) {
      end--;
      next--;
    }
    const inserted = after.slice(start, next);
    // Each CRLF occupies one more UTF-16 unit than its textarea representation.
    for (let i = previous.indexOf("\r\n"); i >= 0 && i < end; i = previous.indexOf("\r\n", i + 2)) {
      if (i < start) start++;
      end++;
    }
    return previous.slice(0, start) + inserted + previous.slice(end);
  };
}

function validInputText(text) {
  // Include the extra whitespace recognized by Python; preserve the original text.
  return typeof text === "string" && !text.includes("\0") && /[^\s\x1c-\x1f\x85]/u.test(text);
}

async function readGraphInput(file, limit) {
  if (file.size > limit) throw new Error("File too large");
  const text = new TextDecoder("utf-8", {fatal:true, ignoreBOM:true}).decode(await file.arrayBuffer());
  if (!validInputText(text)) throw new Error("Invalid input");
  return text;
}

function canvasFileControl(attributes, status, hint) {
  return `<span class="canvas-file-control">
    <span class="canvas-file-action"><svg viewBox="0 0 24 24" class="ui-icon" aria-hidden="true"><path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9zM14 3v6h6M8 14h8M8 17h5"/></svg>
      ${L("选择文件","Choose file")}<input type="file" ${attributes} aria-label="${esc(hint)}"></span>
    <span class="canvas-file-status" data-no-i18n aria-live="polite" title="${esc(status)}">${esc(status)}</span></span>`;
}

function updateFileStatus(field, text) {
  const label = field.closest(".canvas-file-control").querySelector(".canvas-file-status");
  label.textContent = label.title = text;
}

function fileStatus(node) {
  if (canvasState.reads.has(node.inputRef)) return L("正在读取…","Reading…");
  const name = canvasState.filenames.get(node.inputRef);
  if (name) return L("已载入 · ","Loaded · ") + name;
  return validInputText(canvasState.values.get(node.inputRef)) ? L("使用输入文本","Using entered text") : L("未选择文件","No file selected");
}

async function canvasReadFile(node, file) {
  if (!file) return;
  const {reads, values} = canvasState;
  const token = {};
  reads.set(node.inputRef, token);
  values.delete(node.inputRef);
  canvasState.filenames.delete(node.inputRef);
  updateFileStatus($("#canvas-inspector [data-input-file]"), fileStatus(node));
  $("#canvas-inspector [data-input-text]").value = "";
  canvasDiscardBuild();
  canvasSyncActions();
  try {
    const value = await readGraphInput(file, canvasState.inputLimit);
    if (reads.get(node.inputRef) !== token) return;
    values.set(node.inputRef, value);
    canvasState.filenames.set(node.inputRef, file.name);
    canvasStatus("已在浏览器读取，打包时才会发送。", "Read locally. Building sends this input.");
  } catch {
    if (reads.get(node.inputRef) === token) {
      canvasStatus("请重新选择 1 MiB 以内的非空 UTF-8 文件。", "Choose a nonempty UTF-8 file up to 1 MiB.");
    }
  } finally {
    if (reads.get(node.inputRef) === token) {
      reads.delete(node.inputRef);
      if (canvasState.selected === node.key) renderCanvasInspector();
      else {
        const selected = canvasState.nodes.find(n => n.key === canvasState.selected);
        if (selected && !selected.raw && canvasBindings(selected).text === node.key)
          syncTableColumns($("#canvas-inspector"), selected);
      }
      canvasSyncActions();
    }
  }
}

// The graph-local ID is independent of the library binding and the chosen file.
function canvasEditIdentifier(host, node) {
  const field = host.querySelector("[data-node-id]");
  const hint = host.querySelector("[data-id-error]");
  field.value = node.idDraft ?? (node.raw ? node.title : node.key);
  let editing = false;
  const validate = () => {
    const key = node.raw ? "input." + field.value : field.value;
    const error = !/^[A-Za-z0-9_][A-Za-z0-9_-]*$/.test(field.value)
      ? L("使用英文字母、数字、下划线或短横线，不能以短横线开头。",
          "Use letters A–Z, numbers, underscores or hyphens. Do not start with a hyphen.")
      : key === "input" || canvasState.nodes.some(other => other !== node && other.key === key)
        ? L("此 ID 已占用或保留。","This ID is taken or reserved.") : "";
    field.setCustomValidity(error);
    hint.textContent = error;
    hint.hidden = !error;
    return error ? null : key;
  };
  if (validate() && node.idDraft !== undefined) {
    hint.textContent = L("此 ID 现在可用。按 Enter 应用。", "This ID is now available. Press Enter to apply.");
    hint.hidden = false;
  }
  field.onkeydown = event => {
    if (event.isComposing || node.idDraft === undefined) return;
    if (event.key === "Escape") field.value = node.raw ? node.title : node.key;
    else if (event.key !== "Enter") return;
    event.preventDefault();
    field.oninput();
  };
  field.onblur = () => { editing = false; };
  field.oninput = () => {
    const key = validate();
    if (!editing) canvasPushHistory();
    editing = true;
    if (!key) {
      node.idDraft = field.value;
      renderCanvas();
      return;
    }
    delete node.idDraft;
    for (const edge of canvasState.edges) {
      if (edge.from === node.key) edge.from = key;
      if (edge.to === node.key) edge.to = key;
    }
    if (node.raw) {
      node.title = field.value;
      host.querySelector(".inspector-head strong").textContent = node.title;
    }
    canvasState.link = canvasState.drag = null;
    canvasState.selected = node.key = key;
    renderCanvas();
  };
}

function renderCanvasInspector() {
  const host = $("#canvas-inspector");
  const node = canvasState.nodes.find(row => row.key === canvasState.selected);
  if (!node) {
    host.innerHTML = `<p class="muted small">${L("原始文件接读取器，算子之间只传 Form。添加写出器生成结果文件。没有写出器时，可查看 JSON 计算日志。",
      "Connect raw files to readers. Only Forms flow between operators. Add writers for result files. Without a writer, inspect the JSON computation log.")}</p>`;
    return;
  }
  const header = `<div class="inspector-head"><strong data-no-i18n>${esc(node.title)}</strong>
    <button type="button" id="canvas-remove-node" class="ghost">${L("移除", "Remove")}</button></div>
    ${node.raw ? "" : `<div class="muted small mono" data-no-i18n>${esc(libraryLabel(node.operator))}</div>`}
    <label class="field">${node.raw ? L("输入 ID","Input ID") : L("节点 ID","Node ID")}
      <input data-node-id spellcheck="false" autocomplete="off">
      <small class="error-text" data-id-error role="alert" hidden></small></label>`;
  host.innerHTML = header;
  canvasEditIdentifier(host, node);
  $("#canvas-remove-node").onclick = () => canvasRemove(node.key);
  if (node.raw) {
    host.insertAdjacentHTML("beforeend", `<label class="field">${L("图内文件名", "Filename in graph")}
      <input data-input-name value="${esc(node.file)}" autocomplete="off"></label>
      <label class="field">${L("本地文件 · UTF-8", "Local file · UTF-8")}
        ${canvasFileControl("data-input-file", fileStatus(node), L("选择 UTF-8 文件","Choose a UTF-8 file"))}</label>
      <label class="field">${L("输入文本", "Input text")}<textarea data-input-text spellcheck="false" autocomplete="off"></textarea></label>
      <p class="muted small">${L("保存图不含文本。打包时所有输入合计不超过 1 MiB，含 JSON。", "Saving excludes the text. Building accepts at most 1 MiB for all inputs including JSON.")}</p>`);
    const area = host.querySelector("[data-input-text]");
    area.value = canvasState.values.get(node.inputRef) ?? "";
    const readEdit = textEditReader(area);
    area.oninput = event => {
      canvasState.reads.delete(node.inputRef);
      canvasState.values.set(node.inputRef, readEdit(canvasState.values.get(node.inputRef), event));
      canvasState.filenames.delete(node.inputRef);
      const picker = host.querySelector("[data-input-file]");
      picker.value = "";
      updateFileStatus(picker, fileStatus(node));
      canvasDiscardBuild();
      canvasSyncActions();
    };
    host.querySelector("[data-input-name]").oninput = event => {
      canvasPushHistory();
      node.file = event.target.value;
      renderCanvas();
    };
    host.querySelector("[data-input-file]").onchange = event => canvasReadFile(node, event.target.files[0]);
    return;
  }
  const spec = canvasSpec(node);
  if (!spec) {
    const text = document.createElement("p");
    text.textContent = L("此实现不可用，请检查算子库。", "This implementation is unavailable. Check the library.");
    host.appendChild(text);
    return;
  }
  const canChooseColumns = ["2.7.0", "2.7.1"].some(library_version => sameBinding(spec, {
    library_id:"operon-seed", library_version, operator_id:"operon-seed.read_table",
  })) && !!canvasState.catalog.form_info && !operatorBindingIssue(canvasState.catalog, [spec]);
  const columnTitles = canChooseColumns ? {
    format:L("文件格式", "File format"), column_names:L("无表头列名", "Headerless column names"),
    columns:L("数值测量列", "Numeric columns"), info_columns:L("文本注释列", "Text annotations"),
    representation:L("数据表示", "Value type"),
  } : null;
  const bindings = canvasBindings(node);
  const inputs = Object.entries(spec.inputs).map(([name,type]) => {
    const bound = Object.hasOwn(bindings, name) ? bindings[name] : undefined;
    const choices = canvasSources(node, name);
    if (bound && !choices.has(bound)) choices.set(bound, null);
    return `<label class="field">${canChooseColumns ? L("原始输入", "Raw input") : esc(name)} · ${esc(type)}
      <select data-connection="${esc(name)}"><option value="">${L("选择来源", "Choose source")}</option>
      ${Array.from(choices.keys(), key => `<option data-no-i18n value="${esc(key)}" ${bound === key ? "selected" : ""}>${esc(key)}</option>`).join("")}
      </select></label>`;
  });
  const parameters = Object.entries(spec.parameters);
  if (canChooseColumns) parameters.sort(([a], [b]) => Number(b === "format") - Number(a === "format"));
  const fields = parameters.map(([name, field]) =>
    canvasFieldHtml(node, name, field, field.required, spec.description?.parameter_help?.[name], columnTitles?.[name]));
  if (canChooseColumns) fields.splice(1, 0, `<div class="column-action" data-no-i18n>
    <button type="button" data-choose-columns aria-haspopup="dialog" aria-describedby="table-columns-note">
      ${L("从输入选择列", "Choose columns from input")}</button>
    <small id="table-columns-note" data-columns-note role="status"></small></div>`);
  const outputs = Object.entries(spec.outputs).map(([name,type]) => {
    if (type !== "text" || catalogRole(spec) !== "writer") {
      const purpose = type === "json" ? L("仅写入日志","Log only") : L("供下游连接","Connect to later steps");
      return `<div class="field">${esc(name)} · ${esc(type)} · ${purpose}</div>`;
    }
    return `<label class="field">${esc(name)} · ${L("文件别名","File alias")}
      <input data-final="${esc(name)}" value="${esc(node.finals[name] || "")}" autocomplete="off"
        placeholder="${esc(canvasSource(node, name))}"></label>`;
  });
  host.insertAdjacentHTML("beforeend", `<p class="muted small">${esc(spec.description?.[currentLanguage()])}</p>
    <p class="form-counts">${formLabel(spec)}</p>
    <p class="muted small" data-runtime>${spec.python_runtime
      ? `Python ${esc(spec.python_runtime.version)} · ${esc(spec.python_runtime.asset)}`
      : L("未声明 Python 运行时，仅供查阅。", "No declared Python runtime. View only.")}</p>
    ${catalogRole(spec) === "invalid" ? `<p class="small">${esc(operatorScope(canvasState.catalog, spec))}</p>` :
      operatorUnsupported(canvasState.catalog, spec) || missingValidation(canvasState.catalog, spec) ? `<p class="small">${esc(L(...operatorBindingIssue(canvasState.catalog, [spec]).message))}</p>` : ""}
    <div class="fields">${inputs.join("")}${fields.join("")}
    ${fields.length ? `<details class="canvas-advanced"><summary>${L("用 JSON 编辑参数", "Edit parameters as JSON")}</summary>
      <textarea data-params-json rows="6" spellcheck="false"></textarea>
      <button type="button" data-discard-params class="ghost" hidden>${L("放弃 JSON 草稿", "Discard JSON draft")}</button></details>` : ""}
    <strong>${L("输出端口", "Output ports")}</strong>
    ${catalogRole(spec) === "writer" ? `<p class="small muted">${L("自动保留所有写出文件。留空使用节点和端口名，多个别名用逗号分隔。",
      "All writer files are kept. Leave blank to use the node and port name. Separate aliases with commas.")}</p>` : ""}
    ${outputs.join("")}</div>`);
  for (const input of host.querySelectorAll("[data-connection]")) {
    input.onchange = () => canvasConnect(node, input.dataset.connection, input.value);
  }
  for (const input of host.querySelectorAll("[data-final]")) {
    input.oninput = () => {
      canvasPushHistory();
      node.finals[input.dataset.final] = input.value;
      canvasSyncActions();
    };
  }
  for (const input of host.querySelectorAll("[data-param]")) {
    const name = input.dataset.param;
    const reset = input.closest(".canvas-parameter").querySelector("[data-unset]");
    if (reset) {
      canvasShowUnset(reset, node, name);
      reset.onclick = () => {
        canvasSetParam(node, name, undefined);
        renderCanvasInspector();
        host.querySelector(`[data-param="${name}"]`).focus();
      };
    }
    if (input.hasAttribute("data-string")) {
      const raw = canvasParam(node, name, spec.parameters[name]) ?? "";
      const isColumn = (canChooseColumns && ["column_names", "columns", "info_columns"].includes(name)) ||
        (tableOperator(node.operator, "table.group") && (name === "group" || name === "value")) ||
        (tableOperator(node.operator, "table.m49_region") && (name === "column" || name === "value"));
      input.value = raw;
      showStringHint(input, raw, isColumn);
      const readEdit = textEditReader(input);
      input.oninput = event => {
        const value = isColumn ? readEdit(node.params[name], event) : input.value;
        showStringHint(input, value, isColumn);
        canvasSetParam(node, name, value);
      };
    } else if (input.dataset.numeric) {
      const showError = invalid => {
        const warning = input.nextElementSibling;
        warning.hidden = !invalid;
        input.setCustomValidity(invalid ? warning.textContent : "");
      };
      showError(Object.hasOwn(node.invalidFields || {}, name));
      input.oninput = () => {
        let number;
        try {
          if (input.value !== "") {
            if (input.dataset.numeric === "integer" && /[.Ee]/.test(input.value)) throw new Error();
            number = canvasNumber(input.value);
          }
        } catch {
          canvasPushHistory();
          node.invalidFields = {...node.invalidFields, [name]:input.value};
          showError(true);
          if (reset) canvasShowUnset(reset, node, name);
          syncCanvasEditor(host, node);
          canvasSyncActions();
          return;
        }
        showError(false);
        canvasSetParam(node, name, number);
      };
    } else input.oninput = () => canvasSetParam(node, name, canvasReadField(input));
  }
  const editor = host.querySelector("[data-params-json]");
  if (editor) {
    syncCanvasEditor(host, node);
    if (node.draft !== undefined) editor.closest("details").open = true;
    host.querySelector("[data-discard-params]").onclick = () => {
      delete node.draft;
      renderCanvasInspector();
      canvasSyncActions();
    };
    editor.oninput = () => {
      node.draft = editor.value;
      syncCanvasEditor(host, node);
      canvasSyncActions();
    };
    editor.onchange = () => {
      try {
        const parsed = parseCanvasParams(editor.value, spec.parameters);
        delete node.draft;
        delete node.invalidFields;
        canvasPushHistory();
        node.params = parsed;
        renderCanvas();
        renderCanvasInspector();
      } catch (error) {
        if (error instanceof RangeError) canvasStatus(error.message, error.message);
        else canvasStatus("请使用 JSON 对象，参数名不能重复，值须符合声明的类型。",
          "Use a JSON object with unique parameter names and values of the declared types.");
      }
    };
  }
}

function syncCanvasEditor(host, node) {
  const editor = host.querySelector("[data-params-json]");
  if (!editor) return;
  const drafting = node.draft !== undefined;
  syncTableColumns(host, node);
  for (const field of host.querySelectorAll("[data-param]")) field.disabled = drafting;
  for (const reset of host.querySelectorAll("[data-unset]")) canvasShowUnset(reset, node, reset.dataset.unset);
  host.querySelector("[data-discard-params]").hidden = !drafting;
  editor.disabled = Boolean(Object.keys(node.invalidFields || {}).length);
  editor.placeholder = editor.disabled ? L("请先修正数值参数。", "Correct numeric parameters first.") : "";
  const content = node.draft ?? (editor.disabled ? "" : pretty(node.params));
  if (editor.value !== content) editor.value = content;
}

// Textareas display CR, LF and CRLF alike. Distinguish invisible U+FEFF from a literal escape in columns.
function showStringHint(input, text, isColumn) {
  const multiline = /[\r\n]/.test(text);
  input.rows = multiline ? 2 : 1;
  const hint = input.nextElementSibling;
  const escaped = isColumn && /\ufeff|\\ufeff/i.test(text);
  const json = multiline || escaped ? JSON.stringify(text) : "";
  hint.hidden = !json;
  hint.textContent = escaped ? json.replaceAll("\ufeff", "\\ufeff") : json;
}

// Compare significant decimal digits and scale, ignoring differences like 5.0 vs 50e-1.
function canvasDecimal(source) {
  const [mantissa, exponent = "0"] = source.split(/[Ee]/);
  const [whole, fraction = ""] = mantissa.split(".");
  const digits = (whole + fraction).replace(/^0+/, "");
  if (!digits) return "0";
  let end = digits.length;
  while (digits[end - 1] === "0") end--;
  return digits.slice(0, end) + "e" + (Number(exponent) - fraction.length + digits.length - end);
}

function canvasNumberHint(type) {
  if (typeof JSON.rawJSON !== "function" || typeof JSON.isRawJSON !== "function")
    return L("此浏览器不能无损保存数值，请更新浏览器。", "Update your browser to preserve numeric parameters.");
  return type === "integer" ? L("请输入整数。", "Enter an integer.") :
    L("请输入有限数值，如精度过高请减少有效位数。", "Enter a finite number. Reduce significant digits if needed.");
}

// Matching a saved revision (docs/protocol/graph.md) requires keeping 5, 5.0 and
// large integer literals distinct. Only parameter values use exact number tokens.
function canvasNumber(source) {
  if (typeof source !== "string" || typeof JSON.rawJSON !== "function" || typeof JSON.isRawJSON !== "function")
    throw new RangeError(L("此浏览器不能无损读取数值，请更新浏览器。", "Update your browser to preserve numeric parameters."));
  if (!/^-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[Ee][+-]?\d+)?$/.test(source)) throw new Error("Invalid number");
  if (/[.Ee]/.test(source)) {
    const magnitude = source.replace(/^-/, "");
    const value = Number(magnitude);
    if (!Number.isFinite(value) || canvasDecimal(magnitude) !== canvasDecimal(String(value)))
      throw new RangeError(canvasNumberHint("number"));
  }
  return JSON.rawJSON(source === "-0" ? "0" : source);
}

function parseCanvasReply(text, graphOnly = false) {
  const sources = new WeakMap();
  const reply = JSON.parse(text, function(key, value, context) {
    if (typeof value === "number") {
      if (!sources.has(this)) sources.set(this, new Map());
      sources.get(this).set(key, context?.source);
    }
    return value;
  });
  const graph = graphOnly ? reply : reply.result?.graph;
  for (const {params} of graph?.nodes || []) {
    for (const [key, token] of sources.get(params) || []) params[key] = canvasNumber(token);
  }
  if (!graphOnly && Array.isArray(reply.result?.changes)) {
    for (const change of reply.result.changes) {
      if (change.kind !== "parameter") continue;
      for (const [key, token] of sources.get(change) || []) change[key] = canvasNumber(token);
    }
    for (const step of reply.result.steps || []) {
      for (const {audit} of step.ports || []) {
        if (audit?.state !== "aligned" || audit.partition) continue;
        for (const key of ["max_abs", "max_relative_nonzero_base"]) {
          if (typeof audit[key] === "number") audit[key] = resultNumber(audit[key], sources.get(audit)?.get(key));
        }
      }
    }
  }
  return reply;
}

function parseCanvasParams(text, fields) {
  const params = JSON.parse(text, (key, value, context) =>
    typeof value === "number" ? canvasNumber(context?.source) : value);
  if (!params || typeof params !== "object" || Array.isArray(params) || JSON.isRawJSON?.(params) ||
      Object.values(params).some(v => typeof v !== "boolean" && typeof v !== "string" && !JSON.isRawJSON?.(v)))
    throw new Error("Expected scalar parameters");
  // After JSON syntax and scalar validation, every unquoted colon denotes one
  // member. JSON.parse merges duplicate keys, including escaped equivalents.
  const members = text.replace(/"(?:[^"\\]|\\.)*"/g, "").split(":").length - 1;
  if (members !== Object.keys(params).length) throw new Error("Duplicate parameter");
  for (const [name, value] of Object.entries(params)) {
    const type = JSON.isRawJSON?.(value) ? (/[.Ee]/.test(value.rawJSON) ? "number" : "integer") : typeof value;
    const expected = fields[name]?.type;
    if (expected !== type && !(expected === "number" && type === "integer")) throw new Error("Invalid parameter type");
  }
  return params;
}

function canvasParam(node, name, field) {
  const value = Object.hasOwn(node.params, name) ? node.params[name] : field.default;
  return JSON.isRawJSON?.(value) ? value.rawJSON : value;
}

function canvasShowUnset(button, node, name) {
  const assigned = Object.hasOwn(node.params, name) || Object.hasOwn(node.invalidFields || {}, name);
  button.disabled = !assigned || node.draft !== undefined;
  button.textContent = assigned
    ? L("取消指定", "Unset") : L("未指定", "Not set");
}

function canvasTableLayout(node, key) {
  return key === "format" && catalogRole(canvasSpec(node)) === "reader";
}

// Read only the header and one example locally. Keep spellings and line endings
// intact. The reader in the frozen graph still validates the entire input.
function tablePreviewRecords(text, delimiter, limit, selection = false) {
  const rows = [];
  let i = 0;
  while (i < text.length && rows.length < limit) {
    const row = [];
    for (;;) {
      if (row.length === 256) throw Error(L("超过 256 列，请手动填写列名。",
        "For more than 256 columns, enter the names manually."));
      if (selection) while (text[i] === " ") i++;
      let start = i, field;
      if (text[i] === '"') {
        start = ++i;
        for (;;) {
          i = text.indexOf('"', i);
          if (i === -1) throw Error(L("双引号未闭合，请检查输入。", "Check the input for an unclosed quote."));
          if (text[i + 1] !== '"') break;
          i += 2;
        }
        field = text.slice(start, i++).replaceAll('""', '"');
        if (i < text.length && ![delimiter, "\r", "\n"].includes(text[i]))
          throw Error(L("请检查引号后的分隔符。", "Check the separator after a closing quote."));
      } else {
        while (i < text.length && text[i] !== delimiter && text[i] !== "\r" && text[i] !== "\n") i++;
        field = text.slice(start, i);
      }
      if (!row.length && start === i && text[i] !== delimiter)
        throw Error(L("预览中有空行，请检查输入。", "Check the blank line in the preview."));
      row.push(field);
      if (text[i] !== delimiter) break;
      i++;
    }
    rows.push(row);
    if (text[i] === "\r") i++;
    if (text[i] === "\n") i++;
  }
  return rows;
}

function tablePreview(text, params, catalog) {
  // Python str.strip treats U+FEFF as a literal and U+001C..1F as whitespace.
  const space = /[\p{White_Space}\x1c-\x1f]/u;
  function strip(s) {
    let start = 0, end = s.length;
    while (start < end && space.test(s[start])) start++;
    while (end > start && space.test(s[end - 1])) end--;
    return s.slice(start, end);
  }
  function selection(value) {
    const rows = tablePreviewRecords(strip(value), ",", 2, true);
    if (rows.length !== 1) throw Error(L("请检查手填的列名列表，或取消指定。", "Check or unset the manual column list."));
    return rows[0].map(strip);
  }
  const {format, column_names, columns, info_columns} = params;
  const header = !format.endsWith("_no_header");
  if (header && column_names !== undefined)
    throw Error(L("有表头时请先取消指定 column_names。", "Unset column_names for a file with a header."));
  const rows = tablePreviewRecords(text.replace(/^\ufeff/, ""), format.startsWith("csv") ? "," : "\t", header ? 2 : 1);
  const sample = rows[header ? 1 : 0];
  if (!sample) throw Error(L("未找到第一行数据，请检查表头设置。", "No data row found. Check the header setting."));
  const names = header ? rows[0] : column_names === undefined
    ? sample.map((_, i) => "column_" + (i + 1)) : selection(column_names);
  if (names.length !== sample.length)
    throw Error(L("列名与第一行数据的列数不同，请检查格式和列名。", "Column count differs from the first data row. Check format and names."));
  if (names.some(name => name.length > 512))
    throw Error(L("列名过长，无法预览。请手动填写。", "A column name is too long to preview. Enter names manually."));
  const available = new Set(names);
  if (available.size !== names.length || names.some(name => !name || name !== strip(name)))
    throw Error(L("列名须唯一、非空且首尾无空白。", "Use distinct, nonempty names without surrounding whitespace."));
  const numeric = columns === undefined ? [] : selection(columns);
  const info = info_columns === undefined ? [] : selection(info_columns);
  const used = [...numeric, ...info];
  const reserved = new Set(Object.entries(catalog.form_info).filter(([, item]) => item.axis === null).map(([name]) => name));
  if (new Set(used).size !== used.length || used.some(name => !available.has(name)) || info.some(name => reserved.has(name)))
    throw Error(L("已填的列名缺失、重复或与整份 Form 的属性冲突。请先修改或取消指定。",
      "A selected name is missing, repeated or reserved for the Form. Edit or unset the selection first."));
  return {names, sample, numeric, info, reserved};
}

function syncTableColumns(host, node) {
  const button = host.querySelector("[data-choose-columns]");
  if (!button) return;
  const bound = canvasBindings(node).text;
  const input = canvasState.nodes.find(n => n.raw && n.key === bound);
  const text = canvasState.values.get(input?.inputRef);
  const format = node.params.format;
  // Keep an existing assignment visible so it can still be edited or unset.
  host.querySelector('[data-param="column_names"]').closest(".canvas-parameter").hidden =
    !["csv_no_header", "tsv_no_header"].includes(format) && node.params.column_names === undefined;
  const note = node.draft !== undefined ? L("请先完成或放弃 JSON 草稿。", "Finish or discard your JSON draft first.")
    : !input ? L("请先连接原始输入。", "Connect a raw input first.")
    : canvasState.reads.has(input.inputRef) ? L("正在读取文件…", "Reading file…")
    : !text ? L("请先选择本地文件或输入文本。", "Choose a local file or enter text first.")
    : text.length > canvasState.inputLimit ? L("输入超出打包限制。", "Input exceeds the capsule limit.")
    : format === "json" ? L("JSON 请在下方填写列名。", "For JSON, enter column names below.")
    : !["csv_header", "csv_no_header", "tsv_header", "tsv_no_header"].includes(format)
      ? L("请先选择 CSV 或 TSV 的表头格式。", "Choose the CSV or TSV header layout first.") : "";
  button.disabled = !!note;
  host.querySelector("[data-columns-note]").textContent = note;
  button.onclick = () => openTableColumns(button, node);
}

function openTableColumns(button, node) {
  const host = button.parentElement;
  const bound = canvasBindings(node).text;
  const input = canvasState.nodes.find(n => n.raw && n.key === bound);
  const text = canvasState.values.get(input?.inputRef);
  const note = host.querySelector("[data-columns-note]");
  const params = node.params;
  let preview;
  try {
    preview = tablePreview(text, params, canvasState.catalog);
  } catch (error) {
    note.textContent = error.message;
    return;
  }
  note.textContent = "";
  const {names, sample, numeric, info, reserved} = preview;
  const dialog = document.createElement("dialog");
  dialog.className = "canvas-review-dialog table-columns";
  dialog.setAttribute("aria-labelledby", "table-columns-title");
  dialog.innerHTML = `<header><h2 id="table-columns-title">${L("选择导入列", "Choose columns")}</h2>
    <button type="button" class="ghost" data-cancel>${L("取消", "Cancel")}</button></header>
    <div class="canvas-review-content">
      <div class="column-guide">${L("仅在本机预览第一行数据。编号和分组请选择文本注释，保留 001 等原文。仅将测量值设为数值。",
        "Preview the first data row locally. Use text annotations for IDs and groups to keep values like 001. Choose numeric only for measurements.")}</div>
      <div class="column-tools"><code>${esc(input.key)} · ${esc(params.format)}</code>
        <button type="button" data-fill>${L("未选列全部设为数值", "Set unassigned to numeric")}</button></div>
      <table><thead><tr><th>${L("列名", "Column")}</th><th>${L("首行原值", "First value")}</th>
        <th>${L("用途", "Use as")}</th></tr></thead><tbody></tbody></table>
    </div>
    <footer><span role="status"></span><button type="button" class="primary-button" data-apply>${L("应用", "Apply")}</button></footer>`;
  const body = dialog.querySelector("tbody");
  const literal = value => !value || /[\r\n\t\\\ufeff]/.test(value) ?
    JSON.stringify(value).replaceAll("\ufeff", "\\ufeff") : value;
  const fields = names.map((name, index) => {
    const row = body.insertRow(), label = document.createElement("th");
    label.scope = "row";
    label.textContent = literal(name);
    row.append(label);
    const example = sample[index];
    row.insertCell().textContent = example.length > 100 ? literal(example.slice(0, 100)) + "…" : literal(example);
    const choice = document.createElement("select");
    choice.setAttribute("aria-label", label.textContent);
    choice.add(new Option(L("请选择", "Choose"), ""));
    choice.add(new Option(L("数值测量", "Numeric"), "numeric"));
    const annotation = new Option(L("文本注释", "Text annotation"), "info");
    annotation.disabled = reserved.has(name);
    choice.add(annotation);
    choice.add(new Option(L("跳过", "Skip"), "skip"));
    choice.value = info.includes(name) ? "info" : numeric.includes(name) ? "numeric" : params.columns === undefined ? "" : "skip";
    row.insertCell().append(choice);
    if (annotation.disabled) {
      const hint = document.createElement("small");
      hint.textContent = L("整份 Form 的属性名，不能用作注释。", "Form-wide name. Text annotation unavailable.");
      label.append(hint);
    }
    return choice;
  });
  const apply = dialog.querySelector("[data-apply]"), fill = dialog.querySelector("[data-fill]");
  function refresh() {
    const count = value => fields.filter(field => field.value === value).length;
    const blank = count(""), numbers = count("numeric"), annotations = count("info"), skipped = count("skip");
    fill.disabled = !blank;
    apply.disabled = !!blank || !numbers;
    dialog.querySelector('[role="status"]').textContent = blank ? L(`还有 ${blank} 列待选择`, `${blank} unassigned`)
      : !numbers ? L("请至少选择一列数值测量。", "Choose at least one numeric column.")
      : L(`数值 ${numbers} · 注释 ${annotations} · 跳过 ${skipped}`, `${numbers} numeric · ${annotations} text · ${skipped} skipped`);
  }
  fill.onclick = () => {
    for (const field of fields) if (!field.value) field.value = "numeric";
    refresh();
  };
  dialog.onchange = refresh;
  dialog.onclose = () => dialog.remove();
  dialog.querySelector("[data-cancel]").onclick = () => dialog.close();
  apply.onclick = () => {
    if (!dialog.open || !dialog.isConnected || button.disabled || node.params !== params ||
        canvasState.values.get(input.inputRef) !== text || canvasBindings(node).text !== input.key) return;
    const next = {...params};
    function setColumns(key, existing, role) {
      const selected = new Set(names.filter((_, i) => fields[i].value === role));
      // Keep the order and spelling of unchanged lists. Append new names in file order.
      const kept = existing.filter(name => selected.has(name));
      if (kept.length === existing.length && kept.length === selected.size) return;
      const ordered = kept.concat([...selected].filter(name => !existing.includes(name)));
      if (ordered.length) next[key] = ordered.map(name =>
        /[",\r\n]/.test(name) ? '"' + name.replaceAll('"', '""') + '"' : name).join(",");
      else delete next[key];
    }
    setColumns("columns", numeric, "numeric");
    setColumns("info_columns", info, "info");
    dialog.close();
    if (next.columns === params.columns && next.info_columns === params.info_columns) return;
    canvasPushHistory();
    node.params = next;
    renderCanvas();
    renderCanvasInspector();
    $("#canvas-inspector [data-choose-columns]")?.focus();
  };
  host.append(dialog);
  refresh();
  dialog.showModal();
}

function canvasFieldHtml(node, name, field, required, help, title) {
  const value = canvasParam(node, name, field);
  const label = `${title ? esc(title) + " · " : ""}${esc(field.title || name)}${required ? " *" : ""}`;
  const type = field.type;
  let control;
  if (help?.choices?.length) {
    const choices = help.choices.map(item =>
      `<option value="${esc(item.value)}"${item.value === value ? " selected" : ""}>${esc(item[currentLanguage()])}</option>`);
    if (value !== undefined && !help.choices.some(item => item.value === value))
      choices.unshift(`<option selected disabled>${esc(L("无效选项", "Invalid choice"))} · ${esc(value)}</option>`);
    let prompt = L("请选择", "Choose an option");
    if (canvasTableLayout(node, name)) prompt = L("请选择", "Choose a format");
    if (name === "representation" && catalogRole(canvasSpec(node)) === "reader")
      prompt = L("未指定（未知）", "Not set (unknown)");
    control = `<select data-param="${esc(name)}"${required ? " required" : ""}><option value="" disabled${value === undefined ? " selected" : ""}>${prompt}</option>${choices.join("")}</select>`;
  } else if (Array.isArray(field.enum) && field.enum.length) {
    control = `<select data-param="${esc(name)}">${field.enum.map((option) => `<option value="${esc(String(option))}"${String(option) === String(value) ? " selected" : ""}>${esc(String(option))}</option>`).join("")}</select>`;
  } else if (type === "boolean") {
    control = `<input type="checkbox" data-param="${esc(name)}"${value ? " checked" : ""}>`;
  } else if (type === "integer" || type === "number") {
    const raw = Object.hasOwn(node.invalidFields || {}, name) ? node.invalidFields[name] : value;
    const hint = canvasNumberHint(type);
    control = `<input type="text" inputmode="${type === "integer" ? "numeric" : "decimal"}"
      autocomplete="off" data-numeric="${type}" data-param="${esc(name)}" value="${esc(raw)}">
      <small class="error-text" role="alert" hidden>${hint}</small>`;
  } else if (type === "string") {
    control = `<textarea data-param="${esc(name)}" data-string rows="1" spellcheck="false"></textarea><code data-no-i18n hidden></code>`;
  } else {
    control = `<textarea data-param="${esc(name)}" rows="3" spellcheck="false">${esc(value === undefined ? "" : JSON.stringify(value, null, 2))}</textarea>`;
  }
  const reset = required ? "" : `<button type="button" class="ghost" data-unset="${esc(name)}"
    aria-label="${esc(L("取消指定 " + name, "Unset " + name))}"></button>`;
  const hint = help?.[currentLanguage()] || field.description;
  const annotation = annotationNameHelp(canvasState.catalog, canvasSpec(node), name);
  return `<div class="canvas-parameter"><label class="field"><span class="field-label">${label}</span>${control}${hint ? `<small class="muted">${esc(hint)}</small>` : ""}</label>${reset}
    ${annotation}${annotation ? formInfoTable(canvasState.catalog) : ""}</div>`;
}

function canvasReadField(input) {
  if (input.type === "checkbox") return input.checked;
  if (input.tagName === "TEXTAREA") {
    if (!input.value.trim()) return undefined;
    try {
      return JSON.parse(input.value);
    } catch (_) {
      return input.value;
    }
  }
  return input.value;
}

function canvasSetParam(node, name, value) {
  canvasPushHistory();
  if (node.invalidFields) delete node.invalidFields[name];
  delete node.draft;
  if (value === undefined) delete node.params[name];
  else node.params = {...node.params, [name]:value};
  renderCanvas();
  syncCanvasEditor($("#canvas-inspector"), node);
}

function canvasRemove(nodeKey) {
  canvasPushHistory();
  const removed = canvasState.nodes.find(row => row.key === nodeKey);
  if (removed?.raw) canvasState.reads.delete(removed.inputRef);
  canvasState.nodes = canvasState.nodes.filter((row) => row.key !== nodeKey);
  canvasState.edges = canvasState.edges.filter((edge) => edge.from !== nodeKey && edge.to !== nodeKey);
  if (canvasState.selected === nodeKey) canvasState.selected = null;
  renderCanvasInspector();
  renderCanvas();
}

function canvasDocument() {
  if (canvasState.nodes.some(node => node.idDraft !== undefined))
    throw new Error(L("请先修正输入或节点 ID。", "Correct the input or node ID first."));
  const name = canvasState.originalName ?? $("#canvas-name").value;
  const inputs = canvasState.nodes.filter(node => node.raw);
  const nodes = canvasState.nodes.filter(node => !node.raw);
  const outputs = new Map();
  for (const node of nodes) {
    if (Object.keys(node.invalidFields || {}).length) throw new Error(L("请先修正数值参数。", "Correct numeric parameters first."));
    if (node.draft !== undefined) throw new Error(L("请先修正参数 JSON。", "Correct the parameter JSON first."));
    const spec = canvasSpec(node);
    for (const [key, help] of Object.entries(spec?.description?.parameter_help || {})) {
      if (!help.choices?.length || (!spec.parameters[key]?.required && !Object.hasOwn(node.params, key))) continue;
      if (help.choices.some(item => item.value === node.params[key])) continue;
      if (canvasTableLayout(node, key))
        throw new Error(L(`${node.key} 请确认表格格式及是否有表头。`, `${node.key} Choose the table format and header layout.`));
      throw new Error(L(`${node.key} 请为 ${key} 选择有效选项。`, `${node.key} Choose a valid option for ${key}.`));
    }
    for (const [port, text] of Object.entries(node.finals)) {
      if (!text.trim()) continue;
      for (const label of text.split(",").map(item => item.trim())) {
        if (!label || outputs.has(label)) throw new Error(L("输出名称应非空且唯一。", "Use distinct, nonempty output names."));
        outputs.set(label, canvasSource(node, port));
      }
    }
  }
  return {
    graph_id: $("#canvas-graph-id").value.trim(),
    ...(name ? {name} : {}),
    inputs: Object.fromEntries(inputs.map(node => [node.title, {file: node.file, type: "text"}])),
    nodes: nodes.map(node => ({
      id: node.key, operator: operatorBinding(node.operator),
      inputs: canvasBindings(node), params: node.params,
    })),
    outputs: Object.fromEntries(outputs),
  };
}

function canvasSyncActions() {
  const {busy, saved, nodes, reads, values, conflict} = canvasState;
  const incompatible = nodes.some(node => {
    const spec = !node.raw && canvasSpec(node);
    return spec && (catalogRole(spec) === "invalid" || Object.keys(node.finals).some(port =>
      node.finals[port] && spec.outputs[port] !== "text"));
  }) || canvasState.edges.some(edge => {
    const from = nodes.find(n => n.key === edge.from), to = nodes.find(n => n.key === edge.to);
    const target = to && canvasSpec(to);
    if (!from || !target) return false;
    return from.raw ? target.inputs[edge.to_input] !== "text" :
      target.inputs[edge.to_input] !== "form" || canvasSpec(from)?.outputs[edge.output] !== "form";
  });
  const valid = nodes.some(node => !node.raw) &&
    nodes.every(node => node.idDraft === undefined && node.draft === undefined && !Object.keys(node.invalidFields || {}).length &&
      (node.raw || canvasSpec(node)));
  let pristine = false;
  if (saved) {
    try { pristine = saved.snapshot === JSON.stringify(canvasDocument()); } catch { /* invalid draft */ }
  }
  if (!pristine) canvasDiscardBuild();
  const revision = pristine ? saved.revision : "";
  $("#canvas-revision").textContent = $("#canvas-revision").title = revision;
  $("#canvas-save").disabled = busy || !valid || incompatible || Boolean(conflict);
  $("#canvas-export-graph").disabled = busy || !valid || incompatible;
  $("#canvas-import-graph").disabled = busy;
  $("#canvas-compare").hidden = !conflict;
  $("#canvas-compare").disabled = busy;
  $("#canvas-keep").hidden = !conflict?.reviewed;
  $("#canvas-keep").disabled = busy || !valid || incompatible || !conflict?.reviewed;
  const refs = nodes.filter(node => !node.raw).map(node => node.operator);
  const issue = canvasState.catalog && operatorBindingIssue(canvasState.catalog, refs);
  const binding = $("#canvas-binding");
  binding.hidden = !issue && !incompatible;
  binding.textContent = incompatible ? L("此修订包含旧端口、连线或输出，仅供查看。", "This revision has legacy ports, connections or outputs. View only.") :
    issue ? L(...issue.message) : "";
  $("#canvas-build").disabled = busy || !valid || incompatible || !pristine || Boolean(issue?.blocked) || Boolean(conflict) || reads.size > 0 ||
    nodes.some(node => node.raw && !validInputText(values.get(node.inputRef)));
  $("#canvas-use").disabled = busy || !canvasState.capsule;
  $("#canvas-check").disabled = busy || !pristine || incompatible || Boolean(issue?.blocked) || Boolean(conflict) || reads.size > 0;
  $("#canvas-submit").disabled = busy || !canvasState.capsule || canvasRuns.pending();
  $("#canvas-document-state").textContent = canvasState.capsule ? L("已打包", "Frozen") :
    canvasState.checked ? L("已检查", "Checked") : pristine ? L("已保存", "Saved") : L("草稿", "Draft");
}

function canvasBindingHint(d) {
  if (typeof d?.field !== "string") return "";
  if (Array.isArray(d.source_formats))
    return L(`${d.field} 请使用 ${d.source_formats.join(" 或 ")}，中间只写一个点号。`,
      `${d.field} must use ${d.source_formats.join(" or ")} with exactly one period.`);
  if (d.field.startsWith("graph.outputs.") && Array.isArray(d.writer_outputs)) {
    return d.writer_outputs.length ?
      L(`${d.field} 只能命名最终文件。请改用写出器产生的文件 ${d.writer_outputs.join("、")}。`,
        `${d.field} must name a writer output. Available files include ${d.writer_outputs.join(", ")}.`) :
      L(`${d.field} 只能命名最终文件。请添加写出器，或将 graph.outputs 留空。`,
        `${d.field} must name a file. Add a writer or leave graph.outputs empty.`);
  }
  if (!d.node || !validBinding(d.operator)) return "";
  const where = `${d.node}.${d.field}`;
  if (d.field === "operator")
    return L(`${where} 找不到 ${bindingLabel(d.operator)}。请核对已安装的算子库、库版本和算子 ID。`,
      `${where} could not find ${bindingLabel(d.operator)}. Check the library, version and operator ID.`);
  if (d.field === "params") {
    if (Array.isArray(d.misplaced_inputs) && d.misplaced_inputs.length)
      return L(`${where} 中的 ${d.misplaced_inputs.join("、")} 是输入端口，请在 ${d.node}.inputs 中连接。`,
        `${where} contains input ports. Bind ${d.misplaced_inputs.join(", ")} under ${d.node}.inputs.`);
    const keys = Object.keys(d.parameters || {}).sort();
    return keys.length ?
      L(`${where} 参数有误，请检查名称、类型和必填项。可用参数有 ${keys.join("、")}。`,
        `Check parameter names, types and required fields in ${where}. Available parameters are ${keys.join(", ")}.`) :
      L(`${where} 应为空对象，此算子没有参数。`, `${where} must be empty. This operator has no parameters.`);
  }
  if (d.field === "inputs" && d.inputs) {
    const ports = Object.keys(d.inputs).sort();
    return L(`${where} 需要连接 ${ports.join("、")}。`, `Connect ${where} to all required ports (${ports.join(", ")}).`);
  }
  if (d.field.startsWith("inputs.") && Array.isArray(d.sources)) {
    const hint = d.expected === "text" ?
      L("请按 input.<ID> 的格式连接原始文件。", "Use input.<ID> for a raw file.") :
      L("请连接上游节点的 Form 输出，注意大小写。", "Connect to a Form output using the exact port name, including case.");
    const sources = d.sources.length ?
      L(`已声明的来源有 ${d.sources.join("、")}。`, ` Declared sources include ${d.sources.join(", ")}.`) : "";
    return L(`${where} 的来源无效。`, `Invalid source for ${where}. `) + hint + sources;
  }
  return "";
}

function canvasGraphError(error) {
  if (error?.code !== "invalid_graph") return b80ErrorBrief(error);
  const d = error.detail;
  const first = (currentLanguage() === "zh" && canvasBindingHint(d)) || b80ErrorBrief(error);
  if (!Array.isArray(d?.additional_errors)) return first;
  const hints = [first, ...d.additional_errors.map(canvasBindingHint).filter(Boolean)];
  const lines = hints.map((hint, i) => `${i + 1}. ${hint}`);
  if (d.truncated) lines.push(L("还有其他错误，请修正后再检查。", "More errors remain. Check again after editing."));
  return lines.join("\n");
}

async function canvasOperation(work) {
  if (canvasState.busy || !state.token) return;
  const epoch = state.sessionEpoch;
  const current = () => epoch === state.sessionEpoch;
  const lock = value => {
    canvasState.busy = value;
    $("#page-canvas").inert = value;
    canvasSyncActions();
  };
  lock(true);
  try {
    await work(current);
  } catch (error) {
    if (current()) {
      if (error.status === 401) return signOutLocal();
      canvasResult(canvasGraphError(error));
      canvasStatus("操作失败，草稿已保留。", "Operation failed. Your draft is still here.");
    }
  } finally {
    if (current()) lock(false);
  }
}

function canvasConflict(id, revision) {
  canvasState.conflict = {id, revision};
  canvasResult("");
  canvasStatus("已存在更新的修订，请先查看。", "Review the newer revision before saving.");
}

function compareCanvas() {
  return canvasOperation(async current => {
    const conflict = canvasState.conflict;
    const other = await runQuery("analysis.show", {revision: conflict.revision});
    if (!current()) return;
    if (other.graph?.graph_id !== conflict.id || other.revision !== conflict.revision) throw new Error("Invalid revision");
    canvasResult(pretty(other.graph));
    conflict.reviewed = true;
  });
}

// The root sorts nodes by dependency and may reformat floats in its response.
// Compare the actual bindings and values before using the local ordering as a snapshot.
function canvasGraphKey(graph) {
  const nodes = [...graph.nodes].sort((a,b) => a.id < b.id ? -1 : a.id > b.id ? 1 : 0);
  return JSON.stringify({...graph, nodes}, (_, value) => {
    if (JSON.isRawJSON?.(value)) {
      if (!/[.Ee]/.test(value.rawJSON)) return value;
      const number = Number(value.rawJSON);
      return JSON.rawJSON(Object.is(number, -0) ? "-0.0" : number.toExponential());
    }
    if (!value || typeof value !== "object" || Array.isArray(value)) return value;
    return Object.fromEntries(Object.keys(value).sort().map(key => [key, value[key]]));
  });
}

function saveCanvas(keep = false) {
  return canvasOperation(async current => {
    const doc = canvasDocument();
    const graph = JSON.stringify(doc);
    const id = doc.graph_id;
    const base = keep ? canvasState.conflict.revision :
      canvasState.saved?.id === id ? canvasState.saved.revision : null;
    const outcome = await executeCommand("analysis.save", {graph, ...(base ? {base_revision: base} : {create_only:true})});
    if (!current()) return;
    if (!outcome.ok) {
      const error = outcome.error;
      const detail = error?.detail;
      if (error?.code === "revision_conflict" && detail?.graph_id === id && detail.base_revision === base &&
          /^[a-f0-9]{64}$/.test(detail.current_revision)) return canvasConflict(id, detail.current_revision);
      throw error || new Error("Incomplete save response");
    }
    const {revision, graph: stored} = outcome.result;
    if (!/^[a-f0-9]{64}$/.test(revision) || stored?.graph_id !== id) throw new Error("Invalid revision");
    if (canvasGraphKey(stored) !== canvasGraphKey(doc))
      throw new Error(L("保存回执与草稿不一致，请重新核对修订。", "The saved graph differs from your draft. Review the revision."));
    canvasState.saved = {id, revision, snapshot: graph};
    canvasState.checked = null;
    canvasState.conflict = canvasState.capsule = null;
    canvasResult("");
    canvasStatus("已保存图，未发送输入文件。", "Graph saved without sending input files.");
    await refreshCanvasGraphPool();
  });
}

function loadCanvasSavedGraph(revision) {
  return canvasOperation(async current => {
    const shown = await runQuery("analysis.show", {revision});
    if (!current()) return;
    const doc = shown.graph;
    if (shown.revision !== revision || !Array.isArray(doc?.nodes) || !doc.nodes.length ||
        !canvasGraphPool.rows.some(row => row.revision === revision && row.graph_id === doc.graph_id)) {
      throw new Error("Invalid graph revision");
    }
    openCanvasDocument(doc, revision);
  });
}

function openCanvasDocument(doc, revision = null) {
  const nodes = Object.entries(doc.inputs).map(([title, input]) =>
    ({raw:true, inputRef:{}, title, key: "input." + title, file:input.file}));
  const edges = [];
  for (const item of doc.nodes) {
    const finals = Object.create(null);
    for (const [label, source] of Object.entries(doc.outputs)) {
      const [owner, port] = source.split(".");
      if (owner === item.id) finals[port] = Object.hasOwn(finals, port) ? finals[port] + ", " + label : label;
    }
    if (!validBinding(item.operator)) throw new Error("Invalid saved operator binding");
    nodes.push({key:item.id, operator:operatorBinding(item.operator),
      title:item.operator.operator_id, params:item.params, finals});
    for (const [to_input, source] of Object.entries(item.inputs)) {
      const [owner, port] = source.split(".");
      edges.push({from:owner === "input" ? source : owner, output:owner === "input" ? "" : port,
        to:item.id, to_input});
    }
  }
  canvasRuns.close();
  if (!revision) canvasRuns.clearSelection();
  canvasState.reads.clear();
  canvasState.values = new WeakMap();
  canvasState.filenames = new WeakMap();
  Object.assign(canvasState, {nodes, edges, seq:1, history:[], future:[], selected:null, link:null, drag:null,
    capsule:null, conflict:null, saved:null, checked:null});
  const pool = $("#canvas-saved-pool");
  if (pool.matches(":popover-open")) pool.hidePopover();
  $("#canvas-graph-id").value = doc.graph_id;
  // A single-line input strips CR/LF. Keep the exact saved name until the user renames the graph.
  canvasState.originalName = /[\r\n]/.test(doc.name) ? doc.name : null;
  $("#canvas-name").value = (doc.name || "").replace(/\r\n?|\n/g, " ");
  if (revision) canvasState.saved = {id:doc.graph_id, revision, snapshot:JSON.stringify(canvasDocument())};
  canvasAutoLayout(false);
  canvasSyncHistoryButtons();
  canvasResult("");
  if (!revision) {
    canvasStatus("已导入为草稿，请为每个输入重新选择本地文件。", "Imported as a draft. Choose a local file for each input.");
  } else if (Object.keys(doc.inputs).length) {
    canvasStatus("已载入图，请重新选择输入。", "Graph loaded. Reselect inputs.");
  } else {
    canvasStatus("已载入修订。", "Revision loaded.");
  }
}

// Compare the logical graph only. No workspace filename belongs in an exchange file.
function portableCanvasDocument(graph) {
  const inputs = Object.fromEntries(Object.entries(graph.inputs).map(([id, input]) => [id, {type:input.type}]));
  return {...graph, inputs};
}

function exportCanvasGraph() {
  return canvasOperation(async current => {
    const doc = canvasDocument();
    const expected = portableCanvasDocument(doc);
    // Use inert names for the root's workspace-graph validator, even for a remote Studio.
    for (const [i, input] of Object.values(doc.inputs).entries()) input.file = "unbound-" + (i + 1) + ".txt";
    const file = await runQuery("analysis.export-graph", {graph:JSON.stringify(doc)});
    if (!current() || $("#page-canvas").hidden) return;
    if (typeof file.document !== "string" || typeof file.filename !== "string" ||
        !/^[A-Za-z0-9_-]+\.opgraph$/.test(file.filename) ||
        canvasGraphKey(parseCanvasReply(file.document, true)) !== canvasGraphKey(expected))
      throw new Error(L("导出的图与画布不一致。","The exported graph differs from the canvas."));
    const link = document.createElement("a");
    link.download = file.filename;
    link.href = URL.createObjectURL(new Blob([file.document], {type:"application/json;charset=utf-8"}));
    try { link.click(); } finally { setTimeout(() => URL.revokeObjectURL(link.href), 30000); }
    canvasStatus("已导出计算图，不含输入文件名和数据。", "Graph exported without input filenames or data.");
  });
}

function importCanvasGraph(file) {
  if (!file) return;
  return canvasOperation(async current => {
    if (!/\.opgraph$/i.test(file.name) || !file.size || file.size > 65536)
      throw new Error(L("请选择 64 KiB 以内的 .opgraph 文件。","Choose an .opgraph file up to 64 KiB."));
    const bytes = await file.arrayBuffer();
    if (!current()) return;
    const text = new TextDecoder("utf-8", {fatal:true, ignoreBOM:true}).decode(bytes);
    const imported = await runQuery("analysis.import-graph", {document:text});
    if (!current() || $("#page-canvas").hidden) return;
    const doc = imported.graph;
    if (!doc?.nodes?.length || !imported.inputs || Object.keys(imported.inputs).length ||
        canvasGraphKey(portableCanvasDocument(doc)) !== canvasGraphKey(parseCanvasReply(text.replace(/^\ufeff/, ""), true)))
      throw new Error(L("收到的图与文件不一致。","The received graph differs from the selected file."));
    if (canvasState.nodes.length && !window.confirm(L(
      "导入会替换当前画布并清空本地输入。已保存的修订和运行记录会保留。继续吗？",
      "Replace this canvas and clear local inputs? Saved revisions and run records will be kept."))) return;
    if (current()) openCanvasDocument(doc);
  });
}

async function freezeStudioGraph(revision, entries, limit = 1024 * 1024) {
  const inputs = JSON.stringify(Object.fromEntries(entries));
  if (new TextEncoder().encode(inputs).length > limit) {
    throw new Error(L("所有输入合计超过 1 MiB，含 JSON。", "Total input exceeds 1 MiB including JSON."));
  }
  const plan = await runQuery("analysis.build", {revision, inputs});
  if (plan.revision !== revision || !/^cap_[a-f0-9]{64}$/.test(plan.capsule_id)) throw new Error("Invalid capsule");
  return plan.capsule_id;
}

function spatialOutput(step, source, value) {
  if (step.operator.library_id !== "operon-spatial" ||
      !["1.0.0","1.0.1","1.0.2","1.1.0","1.2.0","1.3.0","1.4.0","1.4.1"].includes(step.operator.library_version)) return;
  const op = step.operator.operator_id;
  const index = (n, end) => Number.isInteger(n) && n >= 0 && n < end;
  const coord = n => index(n, 10000001);
  const title = L("空间分区", "Spatial domains");
  if (op === "spatial.partition" && source === step.id + ".assignments") {
    const {data, info} = value || {};
    if (!Array.isArray(data) || !data.length || data.length > 10000 ||
        !["x","y","spot"].every(key => Array.isArray(info?.[key]) && info[key].length === data.length) ||
        data.some((r,i) => !index(r?.[0], 10) || !coord(info.x[i]) || !coord(info.y[i]))) return;
    const points = data.map((row,i) => [info.spot[i], info.x[i], info.y[i], row[0]]);
    const sizes = Array(Math.max(...points.map(p => p[3])) + 1).fill(0);
    for (const point of points) sizes[point[3]]++;
    return {kind:"domains", title, total:points.length, points, sizes};
  }
  if (op !== "spatial.agreement" || !value) return;
  if (["1.2.0","1.3.0","1.4.0","1.4.1"].includes(step.operator.library_version) && source === step.id + ".comparison") {
    const {data, info} = value, summary = step.outputs.summary;
    if (!Array.isArray(data) || data.length !== summary?.total || data.length > 10000 ||
        !["x","y","spot"].every(key => Array.isArray(info?.[key]) && info[key].length === data.length) ||
        !data.every(row => Array.isArray(row) && row.length === 2)) return;
    value = {...summary, points:data.map(([cluster, label], i) => [info.spot[i], info.x[i], info.y[i], cluster, label])};
  }
  const {ari, total, evaluated, unlabeled, matched, labels, contingency, mapping, points} = value;
  if (!(index(total,10001) && index(evaluated,total+1) && evaluated > 0 && unlabeled === total-evaluated &&
      index(matched,evaluated+1) && Number.isFinite(ari) && ari >= -1 && ari <= 1 &&
      Array.isArray(labels) && labels.length && labels.length <= 10 && labels.every(s => typeof s === "string" && s) &&
      Array.isArray(mapping) && mapping.length && mapping.length <= 10 &&
      mapping.every(n => n === null || index(n,labels.length)) &&
      Array.isArray(contingency) && contingency.length === mapping.length &&
      contingency.every(row => Array.isArray(row) && row.length === labels.length &&
        row.every(n => index(n,evaluated+1))) &&
      contingency.flat().reduce((sum,n) => sum+n,0) === evaluated)) return;
  if (source === step.id + ".summary")
    return {...value, kind:"metrics", title:L("分区一致性", "Partition agreement")};
  if (source === step.id + ".comparison" && Array.isArray(points) && points.length === total &&
      points.every(p => Array.isArray(p) && p.length === 5 && coord(p[1]) && coord(p[2]) &&
        index(p[3],mapping.length) && (p[4] === null || index(p[4],labels.length))))
    return {...value, kind:"comparison", title:L("空间分区对照", "Spatial comparison")};
}

const spatialColors = ["#5351ac","#2781c2","#0a9586","#a7b952","#ecae3c","#d9564d","#964477","#6c8199","#854f35","#167187"];
const spatialNA = "#c9d1dc";

function spatialMap(points, label, colorAt, compact) {
  const canvas = document.createElement("canvas");
  canvas.setAttribute("role", "img");
  canvas.setAttribute("aria-label", label);
  canvas.dataset.spots = points.length;
  const size = canvas.width = canvas.height = compact ? 240 : 1000;
  const draw = canvas.getContext("2d");
  const x = points.map(p => p[1]), y = points.map(p => p[2]);
  const left = Math.min(...x), top = Math.min(...y);
  const w = Math.max(...x)-left, h = Math.max(...y)-top;
  const scale = size * .94 / Math.max(w,h,1);
  const radius = size * Math.min(.023, .39 / Math.sqrt(points.length));
  for (const p of points) {
    draw.beginPath();
    draw.arc(size/2 + (p[1]-left-w/2)*scale, size/2 + (p[2]-top-h/2)*scale, radius, 0, 2*Math.PI);
    draw.fillStyle = colorAt(p);
    draw.fill();
  }
  return canvas;
}

function renderSpatial(host, view, compact) {
  const panel = document.createElement("div");
  panel.className = "spatial-view spatial-" + view.kind;
  host.append(panel);
  const number = n => n.toLocaleString(L("zh-CN","en-US"));
  const paired = view.kind !== "domains";
  const matched = "#318581", differs = "#d65e46";
  const cluster = n => "C" + (n+1);
  const legend = items => '<div class="spatial-legend">' + items.map(([color,text]) =>
    '<span><i style="background:' + color + '"></i>' + esc(text) + '</span>').join("") + '</div>';
  if (!compact || view.kind === "metrics") {
    const fields = paired ? [
      [L("调整兰德指数","Adjusted Rand index"), view.ari.toFixed(4)],
      [L("有参考标注","Labeled"), number(view.evaluated) + " / " + number(view.total)],
      [L("未标注","Unlabeled"), number(view.unlabeled)]
    ] : [[L("采样点","Spots"), number(view.total)], [L("聚类数","Clusters"),view.sizes.length]];
    panel.innerHTML = '<div class="spatial-stats">' + fields.map(([key, val]) =>
      '<div><span>' + key + '</span><b>' + val + '</b></div>').join("") + '</div>';
  }
  if (view.kind === "metrics") {
    if (compact) return;
    const largest = Math.max(1, ...view.contingency.flat());
    panel.insertAdjacentHTML("beforeend",
      '<table><caption>' + L("原始簇与参考标注 · 采样点计数","Raw clusters × reference labels · spot counts") +
      '</caption><thead><tr><th scope="col">' + L("簇","Cluster") + '</th>' +
      view.labels.map(s => '<th scope="col">' + esc(s) + '</th>').join("") + '</tr></thead><tbody>' +
      view.contingency.map((row,i) => '<tr><th scope="row">' + cluster(i) + '</th>' +
        row.map(n => '<td style="background-color:rgba(81,99,200,' + (.4*Math.sqrt(n/largest)) +
          ')">' + number(n) + '</td>').join("") + '</tr>').join("") + '</tbody></table>');
  } else {
    const panels = paired ? [
      [L("推断分区","Inferred domains"), p => spatialColors[view.mapping[p[3]]] || "#687186"],
      [L("参考标注","Reference labels"), p => spatialColors[p[4]] || spatialNA],
      [L("配色对齐后的差异","Differences after alignment"),
        p => p[4] === null ? spatialNA : view.mapping[p[3]] === p[4] ? matched : differs],
    ] : [[L("聚类编号","Cluster IDs"), p => spatialColors[p[3]]]];
    const grid = document.createElement("div");
    grid.className = "spatial-maps";
    for (const [label, color] of panels) {
      const figure = document.createElement("figure");
      if (!compact) figure.innerHTML = "<figcaption>" + label + "</figcaption>";
      figure.append(spatialMap(view.points, label, color, compact));
      grid.append(figure);
    }
    panel.append(grid);
    if (compact) return;
    const chips = paired ? view.labels.map((s,i) => {
      const index = view.mapping.indexOf(i);
      return [spatialColors[i], (index < 0 ? "" : cluster(index) + " · ") + s];
    }) : view.sizes.map((n,i) => [spatialColors[i], cluster(i) + " · " + number(n)]);
    if (paired) {
      if (view.mapping.includes(null)) chips.push(["#687186", L("未配对簇","Unpaired cluster")]);
      if (view.unlabeled) chips.push([spatialNA,L("未标注","Unlabeled")]);
    }
    panel.insertAdjacentHTML("beforeend",legend(chips));
    if (paired) panel.insertAdjacentHTML("beforeend", legend([
      [matched,L("一致","Match") + " · " + number(view.matched)],
      [differs,L("差异","Difference") + " · " + number(view.evaluated-view.matched)]
    ]));
  }
  const note = paired ? L(
    "按采样点 ID 对照。簇与标注按最大重叠一一配色，不改变聚类或 ARI。未标注点不计入对照。",
    "Aligned by spot ID. Colors use maximum one-to-one overlap; clusters and ARI are unchanged. Unlabeled spots are excluded from scoring."
  ) : L("按原始像素位置显示，颜色区分簇，不代表已知类别。",
    "Original pixel coordinates. Colors distinguish clusters, not known classes.");
  panel.insertAdjacentHTML("beforeend", '<p class="spatial-note">' + note + '</p>');
}

function canvasReviewShell(view, title, content, actions = "") {
  const dialog = $("#canvas-review-dialog");
  dialog.dataset.view = view;
  dialog.innerHTML = `<header><h2 id="canvas-review-title">${esc(title)}</h2>
    <button type="button" class="ghost" id="canvas-close-review" aria-label="${L("关闭","Close")}">×</button></header>
    <div class="canvas-review-content">${content}</div>
    <footer><span role="status" id="canvas-review-note"></span>${actions}</footer>`;
  $("#canvas-close-review").onclick = canvasRuns.close;
  dialog.scrollTop = 0;
  if (!dialog.open) dialog.showModal();
}

async function inspectCanvas(current) {
  const {saved, nodes, values, inputLimit} = canvasState;
  const inputs = nodes.filter(node => node.raw).map(node => [node.title, values.get(node.inputRef)]);
  const notes = inputs.filter(([,text]) => !validInputText(text))
    .map(([name]) => L(`请补充输入 ${name} 的有效内容。`, `Provide valid content for ${name}.`));
  const filled = inputs.length - notes.length;
  const size = new TextEncoder().encode(JSON.stringify(Object.fromEntries(inputs))).length;
  if (size > (inputLimit || 1024 * 1024)) {
    notes.push(L("所有输入合计超过 1 MiB，含 JSON。","Total input exceeds 1 MiB including JSON."));
  }
  const item = await runQuery("analysis.check", {revision:saved.revision});
  if (!current()) return;
  if (item?.revision !== saved.revision || item.valid !== true || item.inputs_checked !== false ||
      item.node_count !== nodes.filter(node => !node.raw).length) throw new Error("Invalid graph check");
  canvasState.checked = notes.length ? null : saved.revision;
  return {inputs, filled, size, notes, item};
}

function checkCanvas() {
  if ($("#canvas-check").disabled) return;
  return canvasOperation(async current => {
    canvasState.checked = null;
    const report = await inspectCanvas(current);
    if (!current() || $("#page-canvas").hidden) return;
    const {inputs, filled, notes, size, item} = report;
    canvasResult("");
    canvasReviewShell("check", notes.length ? L("输入待补全","Inputs needed") : L("检查通过","Checks passed"),
      `<p>${esc(canvasState.saved.id)} · <code>${esc(item.revision)}</code></p>
      <ul class="canvas-checks">
        <li>${L("已核对保存的修订、连接与算子参数","Verified saved revision, connections and parameters")}</li>
        <li>${item.node_count} ${L("个计算步骤","steps")} · ${item.asset_count} ${L("项资产需求","asset requirements")}</li>
        <li>${filled === inputs.length
          ? `${inputs.length} ${L("份原始输入","inputs")} · ${size} B ${L("（含 JSON，仅在本机检查）","including JSON, checked locally")}`
          : L(`已填写 ${filled} / ${inputs.length} 份原始输入`, `${filled} / ${inputs.length} inputs provided`)}</li>
      </ul>${notes.map(note => `<p class="error-text">${esc(note)}</p>`).join("")}
      <p>${L("打包会将全部输入发送到当前工作空间，不会提交运行。","Building sends all inputs to this workspace without submitting a run.")}</p>`,
      `<button id="canvas-confirm-build" type="button" ${notes.length ? "disabled" : ""}>${L("打包并预览","Build and preview")}</button>`);
    $("#canvas-confirm-build").onclick = buildCanvas;
  });
}

function buildCanvas() {
  if ($("#canvas-build").disabled) return;
  return canvasOperation(async current => {
    const revision = canvasState.saved.revision;
    canvasRuns.close();
    if (canvasState.checked !== revision) {
      const report = await inspectCanvas(current);
      if (!current()) return;
      if (report.notes.length) return canvasResult(report.notes.join(" "));
    }
    if ($("#page-canvas").hidden) return;
    const inputs = canvasState.nodes.filter(node => node.raw).map(node => [node.title, canvasState.values.get(node.inputRef)]);
    const id = await freezeStudioGraph(revision, inputs, canvasState.inputLimit);
    if (!current()) return;
    canvasState.capsule = id;
    canvasResult(id);
    canvasStatus("已打包，请核对冻结计划。", "Capsule built. Review the frozen plan.");
    await canvasRuns.open(current, id, revision);
  });
}

function displayRunLog(element, record) {
  const text = pretty(record);
  element.textContent = text;
  // Avoid laying out a multi-megabyte audit log on every interaction with the receipt.
  element.closest("details").open = record.status === "succeeded" && !Object.keys(record.result).length &&
    text.length <= 65536;
}

function retentionControl(prefix) {
  return `<div class="form-retention" data-no-i18n>
    <label><input type="checkbox" autocomplete="off" id="${prefix}-retain-forms" aria-describedby="${prefix}-retention-note">
      <span>${retentionLabel()}</span></label>
    <p id="${prefix}-retention-note">${retentionNote()}</p></div>`;
}

const retentionLabel = () => L("保留每步 Form","Keep every step’s Forms");

function retentionNote() {
  return L("仅本次生效。开启审计会保留每步全部输出，额外占用空间。普通运行成功后会清理中间值。要补全审计，需从头复算，原记录不变。",
    "This run only. Auditing saves every step’s outputs and uses extra space. A normal run clears intermediate values on success. For a complete audit, run from the start. The original record stays unchanged.");
}

const retentionArgs = enabled => enabled ? {retain_forms:true} : {};
const retentionMatches = (data, enabled) => data?.retain_forms === (enabled ? true : undefined);

// Match writer files and aliases to the frozen graph. Legacy records use their original graph outputs.
function finalPortNames(record, refs) {
  if (!refs || Object.keys(refs).length !== Object.keys(record.result).length) return null;
  const finals = new Map();
  for (const [name, ref] of Object.entries(refs)) {
    const [owner, port, extra] = ref.split(".");
    const step = extra === undefined && record.steps.find(s => s.id === owner);
    if (!step || !Object.hasOwn(step.outputs, port) || !Object.hasOwn(record.result, name) ||
        JSON.stringify(step.outputs[port]) !== JSON.stringify(record.result[name]) ||
        (finals.has(ref) && JSON.stringify(record.result[finals.get(ref)]) !== JSON.stringify(record.result[name]))) return null;
    finals.set(ref, name);
  }
  return finals;
}

const canvasRuns = (() => {
  const entries = new Set();
  let selected, plan, selection, reviewToken, replay, refreshToken, standalone, resumePlan;
  const downloads = new Set();
  const pending = (id = canvasState.capsule) => [...entries].some(item => item.capsule === id && !item.job && (item.busy || item.retry));
  const currentRun = item => (entries.has(item) || (item.historical && item === selected)) &&
    item.epoch === state.sessionEpoch && state.token;
  const runId = item => item?.job?.run_id ?? item?.record?.run_id;
  const recordState = record => record?.status === "failed" && record.error?.code === "cancelled" ? "cancelled" : record?.status;
  const terminal = job => ["succeeded","failed","cancelled"].includes(job?.state);
  const stepsDone = item => item.completed?.length ?? (item.job?.state === "succeeded" ? item.total :
    item.job?.completed ?? item.progress?.completed ?? (item.job?.target ? null : 0));
  // A retry clears the error text before a new receipt arrives, not the missed-poll count.
  const stale = item => item.paused || item.job?.state === "unconfirmed" ||
    (item.job && !terminal(item.job) && item.misses > 0);
  const signedOut = error => (error.status === 401 && !error.code?.startsWith("remote_")) ||
    ["unauthorized","not_logged_in","invalid_token"].includes(error.code);
  const sameAccount = (row, peer) => !row.local && !peer.local && row.root_id === peer.root_id &&
    row.account === peer.account;
  const samePeer = (row, peer) => sameAccount(row, peer) && row.name === peer.name;
  const targetArgs = row => ({target:row.name, expected_root_id:row.root_id, expected_account:row.account});
  const isVisible = () => $("#canvas-review-dialog").open && !$("#page-canvas").hidden;
  const jsonDetail = (label, data) => `<details><summary>${esc(label)}</summary><pre>${esc(pretty(data))}</pre></details>`;

  function close() {
    const dialog = $("#canvas-review-dialog");
    if (dialog.open) dialog.close();
    dialog.replaceChildren();
    for (const url of downloads) URL.revokeObjectURL(url);
    downloads.clear();
    plan = selection = reviewToken = replay = standalone = resumePlan = null;
  }

  function reset() {
    close();
    for (const item of entries) clearTimeout(item.timer);
    entries.clear();
    selected = refreshToken = null;
    $("#canvas-job-list").replaceChildren();
    $("#canvas-queue").hidden = true;
    $("#canvas-queue-note").hidden = true;
    clearDetails();
  }

  function clearSelection() {
    selected?.button?.setAttribute("aria-pressed", "false");
    selected = null;
    clearDetails();
    renderCount();
  }

  function clearDetails() {
    const card = $("#canvas-receipt");
    card.replaceChildren();
    for (const key of ["state","capsule","run"]) delete card.dataset[key];
  }

  function addEntry(item, graphId, name, total, revision) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "canvas-job";
    button.setAttribute("aria-controls","canvas-receipt");
    button.onclick = () => choose(item);
    Object.assign(item, {button, graphId, name:name || graphId, total, revision});
    entries.add(item);
    $("#canvas-job-list").prepend(button);
    $("#canvas-queue").hidden = false;
  }

  function choose(item) {
    if (!item.historical && !currentRun(item)) return;
    selected?.button?.setAttribute("aria-pressed","false");
    selected = item;
    $("#canvas-receipt").scrollTop = 0;
    paint(item);
    if (item.job && !item.busy && !item.record && !item.paused && !item.error) read(item);
  }

  function validSummary(job) {
    return validJob(job?.state === "unconfirmed" && job.target ? {...job,state:"queued"} : job) &&
      (job.retain_forms === undefined || job.retain_forms === true) &&
      /^[a-f0-9]{64}$/.test(job.revision) && typeof job.graph_id === "string" && job.graph_id &&
      Number.isSafeInteger(job.total) && job.total > 0 &&
      ((job.resume_from === undefined && job.planned_reuse === undefined) ||
        (typeof job.resume_from === "string" && /^run_[0-9a-f]{32}$/.test(job.resume_from) &&
         job.resume_from !== job.run_id && Number.isSafeInteger(job.planned_reuse) &&
         job.planned_reuse > 0 && job.planned_reuse <= job.total)) &&
      (job.completed === null || (Number.isSafeInteger(job.completed) && job.completed >= 0 && job.completed <= job.total)) &&
      (job.progress === undefined || (analysisPage.validProgress(job.progress) &&
        job.progress.total === job.total && job.progress.completed === job.completed &&
        job.progress.reused === Math.min(job.completed, job.planned_reuse ?? 0))) &&
      (!job.target || (typeof job.target.root_id === "string" && typeof job.target.account === "string" &&
        job.collected === terminal(job)));
  }

  async function jobSummaries() {
    const data = await runQuery("analysis.jobs", {expanded:true});
    if (!Array.isArray(data.jobs) || !data.jobs.every(validSummary) ||
        new Set(data.jobs.map(job => job.run_id)).size !== data.jobs.length) throw new Error("Invalid job list");
    unavailableHistory(data);
    return data;
  }

  async function restore() {
    if (!state.token) return;
    const token = refreshToken = {};
    const epoch = state.sessionEpoch;
    const current = () => token === refreshToken && state.sessionEpoch === epoch && state.token;
    const note = $("#canvas-queue-note"), reload = $("#canvas-reload-jobs");
    reload.disabled = true;
    reload.onclick = restore;
    reload.textContent = L("刷新","Refresh");
    $("#canvas-queue-title").textContent = L("运行队列","Run queue");
    try {
      const data = await jobSummaries();
      if (!current()) return;
      const existing = new Map([...entries].filter(i => i.job).map(i => [i.job.run_id, i]));
      const submitting = new Set([...entries].filter(i => !i.job && i.busy).map(i => i.capsule));
      for (const job of data.jobs) {
        if (submitting.has(job.capsule_id)) continue;
        const old = existing.get(job.run_id);
        if (old) {
          if (old.capsule !== job.capsule_id || old.revision !== job.revision || old.total !== job.total ||
              !retentionMatches(job, old.retainForms) ||
              old.source?.run !== job.resume_from || old.source?.completed !== job.planned_reuse ||
              old.row.local !== !job.target || (job.target && (old.row.root_id !== job.target.root_id ||
              old.row.account !== job.target.account))) throw new Error("Invalid job identity");
          old.submitted = job.submitted_ms;
          if (!old.busy && !old.record && (terminal(job) || (!terminal(old.job) &&
              (old.paused || old.row.local) && (job.completed ?? 0) >= (stepsDone(old) ?? 0)))) {
            old.job = job;
            old.progress = job.progress;
            if (terminal(job)) {
              clearTimeout(old.timer);
              old.paused = old.canRetryRemote = false;
              old.error = "";
              if (selected === old) read(old);
            }
            if (selected === old) paint(old);
          }
          renderRow(old);
          continue;
        }
        const row = job.target ? {local:false, ...job.target, name:job.target.name || job.target.root_id} : {local:true};
        const source = job.resume_from ? {run:job.resume_from, completed:job.planned_reuse, total:job.total} : null;
        const item = {job, source, epoch, capsule:job.capsule_id, row, submitted:job.submitted_ms, retainForms:job.retain_forms === true,
          paused:!row.local && !job.collected, progress:job.progress, misses:0};
        addEntry(item, job.graph_id, job.name, job.total, job.revision);
        renderRow(item);
        if (row.local && !terminal(job)) read(item);
      }
      note.hidden = !data.unavailable_count;
      note.textContent = data.unavailable_count ? historyWarning(data.unavailable_count) : "";
    } catch (error) {
      if (!current()) return;
      if (signedOut(error)) return signOutLocal();
      note.hidden = false;
      note.textContent = b80ErrorBrief(error);
    } finally {
      if (current()) {
        reload.disabled = false;
        renderCount();
      }
    }
  }

  function review() {
    if (!canvasState.capsule || pending()) return;
    return canvasOperation(current => open(current, canvasState.capsule, canvasState.saved.revision));
  }

  async function checkedPreview(frozen, id, revision, graphId) {
    const archive = frozen.run_supported === false && !frozen.asset_plan;
    if (frozen.capsule_id !== id || frozen.revision !== revision || !analysisPage.validPreview(frozen) ||
        !frozen.graph?.graph_id || (graphId !== null && frozen.graph.graph_id !== graphId) ||
        !Array.isArray(frozen.graph.nodes) || !frozen.graph.nodes.length ||
        !Array.isArray(frozen.files) || !frozen.files.length ||
        (!archive && (frozen.asset_plan?.source?.type !== "capsule" || !validAssetBindings(frozen.asset_plan) ||
          Object.keys(frozen.asset_plan.operators).length !== frozen.operators.length)) ||
        !frozen.graph.nodes.every(node => frozen.operators.some(op => sameBinding(op, node.operator))) ||
        !frozen.operators.every(op => sameBinding(op, op.metadata) && op.source_files?.length &&
          (archive || sameBinding(op, frozen.asset_plan.source.implementations[bindingKey(op)])) &&
          frozen.graph.nodes.some(node => sameBinding(op, node.operator)))) throw new Error("Invalid frozen plan");
    await verifyFrozenDocumentation(frozen);
    return frozen;
  }

  async function loadPlan(id, revision, graphId) {
    return checkedPreview(await runQuery("analysis.preview", {capsule:id, expanded:true}), id, revision, graphId);
  }

  async function open(current, id, revision, prior = null, detached = false, resume = false) {
    const relevant = () => current() && !$("#page-canvas").hidden &&
      (prior ? currentRun(prior) && prior === selected : detached || id === canvasState.capsule);
    const frozen = await loadPlan(id, revision, prior ? prior.graphId : detached ? null : canvasState.saved.id);
    if (!relevant()) return;
    const roots = await loadRootTargets();
    if (!relevant()) return;
    const local = localRootRow();
    const checkpoint = prior?.record?.checkpoint;
    if (resume && (!checkpoint || !prior.finished || prior.capsule !== id ||
        checkpoint.total !== frozen.graph.nodes.length || checkpoint.remote !== !prior.row.local)) return;
    const source = resume ? {run:runId(prior), completed:checkpoint.completed, total:checkpoint.total} :
      prior?.canRetryRemote ? prior.source : null;
    const locked = !!source || !!prior?.canRetryRemote;
    const original = row => prior.row.local ? row.local :
      prior.canRetryRemote ? samePeer(row, prior.row) : sameAccount(row, prior.row);
    const available = (roots || []).filter(row =>
      row.local ? canRunAt(row) : row.channel === "https" && canReviewAt(row));
    const matches = prior ? available.filter(original) : [];
    const locations = locked ? matches : available;
    plan = frozen;
    replay = prior;
    resumePlan = source;
    standalone = detached ? {id, revision, epoch:state.sessionEpoch} : null;
    renderPreview(frozen, id, revision);
    const target = $("#canvas-target");
    target.disabled = locked && matches.length <= 1;
    for (const row of locations) target.add(new Option(runTargetLabel(row),row.local ? "local" : row.target));
    if (prior && !prior.row.local) {
      target.selectedIndex = matches.length === 1 ? locations.indexOf(matches[0]) : -1;
    } else if (locations.includes(local)) target.value = "local";
    target.onchange = () => selectTarget(locations[target.selectedIndex]);
    const retain = $("#canvas-retain-forms");
    retain.checked = !!prior?.canRetryRemote && prior.retainForms;
    retain.disabled = !!prior?.canRetryRemote;
    if (retain.disabled) $("#canvas-retention-note").textContent =
      L("按原运行号重试时沿用原审计设置。","A retry keeps the original run’s audit setting.");
    retain.onchange = () => {
      if (target.selectedIndex >= 0) target.onchange();
    };
    $("#canvas-confirm-submit").onclick = submit;
    if (locked && matches.length > 1) {
      $("#canvas-review-note").textContent = L("请选择原计算根和账号的已验证地址。", "Choose a verified address for the original root and account.");
    } else target.onchange();
  }

  function declaredOutputs(frozen) {
    const files = checkedFileOutputs(frozen);
    const entries = Object.entries(files || frozen.graph.outputs);
    if (files && !entries.length) return `<p>${L("没有写出器。本次仅生成 JSON 计算日志。", "No writer. This run will produce a JSON computation log only.")}</p>`;
    const count = files ? new Set(Object.values(files)).size : entries.length;
    return `<div class="canvas-sources"><b>${files ? L("结果文件","Result files") : L("历史输出","Historical outputs")} · ${count}</b>
      ${entries.map(([name,ref]) => `<span data-no-i18n><strong>${esc(name)}</strong> ← ${esc(ref)}</span>`).join("")}</div>`;
  }

  function frozenDetails(frozen) {
    const names = frozen.operators.map(op => `<li class="frozen-operator"><strong data-no-i18n>${esc(op.operator_id)}</strong> · ${esc(libraryLabel(op))}
      <small class="form-counts">${formLabel(op.metadata)}</small>
      ${frozenDocumentation(op)}
      ${frozenValidation(op)}
      ${jsonDetail(L("源码与元数据", "Source files and metadata"), {source_files:op.source_files,metadata:op.metadata})}</li>`);
    return `
      <div class="canvas-review-key"><b>${esc(frozen.graph.name || frozen.graph.graph_id)}</b>
        <span>${frozen.plan_bytes} B</span></div><code>${esc(frozen.capsule_id)}</code>
      <p>${L("修订","Revision")} · <code>${esc(frozen.revision)}</code></p>
      ${declaredOutputs(frozen)}
      <h3>${L("冻结计划", "Frozen plan")}</h3>
      ${jsonDetail(L(`输入 · ${frozen.inputs.length} 份 / ${frozen.input_bytes} B`, `Inputs · ${frozen.inputs.length} / ${frozen.input_bytes} B`), frozen.inputs)}
      ${jsonDetail(L(`计算图 · ${frozen.graph.nodes.length} 步`, `Graph · ${frozen.graph.nodes.length} steps`), frozen.graph)}
      <details><summary>${L("引用算子", "Referenced operators")} · ${names.length}</summary><ul>${names.join("")}</ul></details>
      ${frozen.missing_python_runtime?.length ? `<p class="muted">${L("历史胶囊缺少 Python 运行时声明，仅供查阅。", "This historical capsule lacks Python runtime declarations and is read-only.")}</p>` : ""}
      ${jsonDetail(L("环境需求","Environment requirements"), frozen.operators.map(op => ({...operatorBinding(op),environment:op.metadata.environment,python_runtime:op.metadata.python_runtime ?? null})))}
      ${jsonDetail(L("组合资产计划","Combined asset plan"), frozen.asset_plan)}
      ${jsonDetail(L("文件与摘要","Files and digests"), frozen.files)}`;
  }

  function renderPreview(frozen, id, revision) {
    const next = resumePlan && frozen.graph.nodes[resumePlan.completed];
    const retry = replay?.canRetryRemote ? replay.job.run_id : null;
    const heading = retry ? L("核对原运行号重试","Review retry with original run ID") :
      resumePlan ? L("确认断点续算", "Review checkpoint resume") : L("胶囊预览", "Capsule preview");
    canvasReviewShell("preview", heading, `
      ${resumePlan ? `<div id="canvas-resume-plan"><b>${L("续算来源", "Source run")}</b> · <code>${esc(resumePlan.run)}</code>
        <p>${L(`重新组装全部环境，核验并复用前 ${resumePlan.completed} / ${resumePlan.total} 步。若断点失效，停止续算。`,
               `Rebuild all environments and verify the first ${resumePlan.completed} of ${resumePlan.total} steps for reuse. Stop if the checkpoint is invalid.`)}</p>
        ${next ? `<p>${L("下一步","Next step")} · <code>${esc(next.id)} · ${esc(next.operator.operator_id)}</code></p>` : ""}
        ${retry ? `<p>${L("待重试运行号","Pending run")} · <code>${esc(retry)}</code><br>
          ${L("先查询该运行号。仅在远端仍无记录时按原号重发，续算来源保持不变。",
            "Check this run first. Resend with the same ID and checkpoint only if the remote record is still missing.")}</p>` :
          `<p>${L("将创建新的运行记录，原记录和结果保持不变。","This creates a new run and preserves the original record and results.")}</p>`}</div>` : ""}
      ${retentionControl("canvas")}
      ${frozenDetails(frozen)}
      <div class="canvas-transfer"><button type="button" id="canvas-download-plan">${L("准备下载 .opcapsule","Prepare .opcapsule download")}</button>
        <span>${L("包含原始输入和算子源码，不含运行结果。","Includes raw inputs and operator source, without results.")}</span></div>
      <div id="canvas-downloads" role="status"></div>
      <label for="canvas-target">${L("执行根","Execution root")}</label><select id="canvas-target"></select>
      <p id="canvas-target-summary"></p>`,
      `<button id="canvas-confirm-submit" type="button" disabled>${L("确认提交","Confirm submission")}</button>`);
    $("#canvas-download-plan").onclick = () => prepareExport(id, revision);
  }

  // Bind asynchronous file and network work to this particular dialog and account.
  async function transfer(control, work, output = $("#canvas-review-note")) {
    const epoch = state.sessionEpoch;
    const current = () => epoch === state.sessionEpoch && state.token && isVisible() && output.isConnected;
    if (!current() || control.disabled || output.hasAttribute("aria-busy")) return;
    output.setAttribute("aria-busy","true");
    const list = $("#canvas-available-plans");
    const field = $("#canvas-transfer-file");
    const fileAction = $("#canvas-read-file");
    const fileReady = fileAction && !fileAction.disabled;
    if (list) list.inert = true;
    if (field) field.disabled = true;
    if (fileAction) fileAction.disabled = true;
    control.disabled = true;
    output.textContent = L("正在核验…", "Verifying…");
    try {
      await work(current, output);
    } catch (error) {
      if (!current()) return;
      if (signedOut(error)) return signOutLocal();
      const messages = {
        invalid_plan:L("胶囊、算子实现或参数未通过校验。","Capsule, operator implementation or parameters did not pass verification."),
        invalid_reference:L("请选择同一胶囊的另一份完整成功记录。","Choose another intact successful record for this exact capsule."),
        capsule_changed:L("胶囊已变化，请重新核对。","Capsule changed. Review it again."),
      };
      output.textContent = messages[error.code] || b80ErrorBrief(error);
    } finally {
      if (current()) {
        output.removeAttribute("aria-busy");
        control.disabled = false;
        if (list) list.inert = false;
        if (field) field.disabled = false;
        if (fileAction) fileAction.disabled = !fileReady;
      }
    }
  }

  function readArchive(file) {
    // Use the capsule media type even when the OS reports a generic ZIP type.
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result);
      reader.onerror = reader.onabort = () => reject(reader.error);
      reader.readAsDataURL(file.slice(0, file.size, CAPSULE_MEDIA_TYPE));
    });
  }

  function filePicker(kind, onRead) {
    const capsule = kind === "capsule";
    const field = $("#canvas-transfer-file"), button = $("#canvas-read-file");
    const label = capsule
      ? L("选择或拖入 .opcapsule 胶囊（≤ 9 MiB）或旧版计划 JSON（≤ 8 MiB）",
          "Choose or drop an .opcapsule capsule (≤ 9 MiB) or a legacy JSON plan (≤ 8 MiB)")
      : L("参考记录 · JSON ≤ 32 MiB","Reference record · JSON ≤ 32 MiB");
    $("label[for=canvas-transfer-file]").textContent = label;
    field.setAttribute("aria-label", label);
    field.accept = (capsule ? ".opcapsule," + CAPSULE_MEDIA_TYPE + "," : "") + ".json,application/json";
    button.textContent = capsule ? L("核验并预览","Verify and preview") : L("逐步核对","Compare step by step");
    const archive = file => capsule && /\.opcapsule$/i.test(file.name);
    field.onchange = () => {
      const file = field.files[0], note = $("#canvas-review-note");
      updateFileStatus(field, file?.name || L("未选择文件","No file selected"));
      note.textContent = "";
      button.disabled = true;
      if (!file) return;
      if (!archive(file) && !/\.json$/i.test(file.name)) {
        note.textContent = capsule ? L("请选择 .opcapsule 或 .json 文件。","Choose an .opcapsule or .json file.") :
          L("请选择 .json 运行记录。","Choose a .json run record.");
        return;
      }
      const limit = archive(file) ? CAPSULE_ARCHIVE_LIMIT : (capsule ? 8 : 32) * 1024 * 1024;
      if (!file.size || file.size > limit) {
        note.textContent = L("请选择大小符合限制的非空文件。","Choose a nonempty file within the size limit.");
        return;
      }
      button.disabled = false;
    };
    button.onclick = () => transfer(button, async (current, output) => {
      const file = field.files[0];
      let content;
      try {
        content = archive(file) ? await readArchive(file) : await readGraphInput(file, (capsule ? 8 : 32) * 1024 * 1024);
      } catch {
        if (current()) output.textContent = archive(file) ? L("无法读取胶囊文件。","Cannot read the capsule file.") :
          L("请选择非空的 UTF-8 JSON 文件。","Choose a nonempty UTF-8 JSON file.");
        return;
      }
      if (current() && file === field.files[0]) await onRead(content, current);
    });
  }

  const picker = () => '<label for="canvas-transfer-file"></label>' +
    canvasFileControl('id="canvas-transfer-file"', L("未选择文件","No file selected"), L("选择文件","Choose file"));
  const readButton = '<button type="button" id="canvas-read-file" disabled></button>';

  function browse() {
    if (canvasState.busy || !state.token) return;
    close();
    canvasReviewShell("browse", L("打开胶囊","Open capsule"), `
      <p>${L("预览会把文件发送到当前工作空间核验。确认导入只保存胶囊，不改动画布，也不启动运行。",
        "Preview sends the file to this workspace for verification. Import saves only the capsule. It does not change your graph or start a run.")}</p>
      <div id="canvas-capsule-drop">${picker()}</div>
      <h3>${L("工作空间中的胶囊","Workspace capsules")}</h3>
      <div id="canvas-available-plans" role="status"></div>`, readButton);
    filePicker("capsule", async (content, current) => {
      const frozen = await runQuery("analysis.inspect-capsule", {plan:content});
      if (!current()) return;
      const {capsule_id:id, revision} = frozen;
      await checkedPreview(frozen,id,revision,null);
      if (!current()) return;
      if (frozen.run_supported === false) {
        canvasReviewShell("inspect", L("历史胶囊 · 只读","Historical capsule · Read only"), frozenDetails(frozen));
        $("#canvas-review-note").textContent = L("已核验旧版胶囊。仅供查看，无法导入或运行。",
          "Historical capsule verified. Read only. Import and execution are unavailable.");
        return;
      }
      canvasReviewShell("inspect", L("导入前核对","Review before import"), frozenDetails(frozen),
        `<button id="canvas-import-plan" type="button">${L("确认导入","Confirm import")}</button>`);
      $("#canvas-review-note").textContent = L("仅保存胶囊。提交前还需选择执行根。","Saves only this capsule. Choose an execution root before submission.");
      $("#canvas-import-plan").onclick = event => transfer(event.currentTarget, async active => {
        const saved = await runQuery("analysis.import-capsule", {plan:content, capsule:id});
        if (!active()) return;
        if (saved.capsule_id !== id || saved.revision !== revision) throw new Error("Unexpected import");
        await open(active, id, revision, null, true);
      });
    });
    listCapsules($("#canvas-available-plans"));
  }

  function dropCapsule(event) {
    event.preventDefault();
    if (event.type === "drop" && !isVisible() && event.currentTarget === $("#canvas")) {
      if (!Array.from(event.dataTransfer.files).some(file => /\.(opcapsule|json)$/i.test(file.name))) return;
      browse();
    }
    const zone = $("#canvas-capsule-drop");
    if (!zone) return;
    const field = $("#canvas-transfer-file");
    if (event.type === "dragleave") {
      if (!event.currentTarget.contains(event.relatedTarget)) zone.classList.remove("dragging");
      return;
    }
    const data = event.dataTransfer;
    if (event.type === "dragover") {
      data.dropEffect = field.disabled ? "none" : "copy";
      zone.classList.toggle("dragging", !field.disabled);
      return;
    }
    zone.classList.remove("dragging");
    if (field.disabled) return;
    const files = Array.from(data.items || []).filter(item => item.kind === "file");
    if (data.files.length !== 1 || files.length > 1 || files[0]?.webkitGetAsEntry?.()?.isDirectory) {
      field.value = "";
      field.onchange();
      $("#canvas-review-note").textContent = L("请每次拖入一个胶囊文件。","Drop one capsule file at a time.");
      return;
    }
    field.files = data.files;
    field.onchange();
  }

  // A stored record may come from a direct run with no queue ticket, or from a collected job.
  async function inspectRun(current, row, run) {
    const {capsule_id:capsule, revision} = row;
    const queue = await jobSummaries();
    if (!current()) return;
    const job = queue.jobs.find(entry => entry.run_id === run);
    if (job && (job.capsule_id !== capsule || job.revision !== revision || !terminal(job))) {
      throw new Error(L("无法核对原运行回执。","Cannot verify the original receipt."));
    }
    const frozen = await loadPlan(capsule, revision, job?.graph_id ?? null);
    if (!current()) return;
    const {graph} = frozen, total = graph.nodes.length;
    if (job && job.total !== total) throw new Error("Unexpected task length");
    const {record} = await runQuery("analysis.result", {capsule,run,include_failed:true});
    if (!current()) return;
    // A synchronous run has no queue ticket. Validate the selected record against its plan.
    const origin = job?.target ? {local:false, ...job.target, name:job.target.name || job.target.root_id} : {local:true};
    const parent = job ? job.resume_from : record?.resume_from;
    const reused = job ? job.planned_reuse : record?.reused_steps;
    if (parent !== undefined && (typeof parent !== "string" || !/^run_[a-f0-9]{32}$/.test(parent) ||
        parent === run || !Number.isSafeInteger(reused) || reused < 0 || reused > total)) {
      throw new Error(L("无法核对续算来源。","Cannot verify the source run."));
    }
    const item = {historical:true, epoch:state.sessionEpoch, job, capsule, revision, plan:frozen, total,
      retainForms:(job || record)?.retain_forms === true,
      graphId:graph.graph_id, name:graph.name || graph.graph_id, row:origin,
      source:parent ? {run:parent, completed:reused, total} : null};
    await verifyResult(item, run, record, current);
    if (!current()) return;
    item.finished = true;
    close();
    choose(item);
    $("#canvas-close-job").focus();
  }

  function runHistoryLabel(item) {
    const cp = item.checkpoint;
    const failed = item.status === "failed";
    if ((!failed && item.status !== "succeeded") ||
        (cp !== undefined && (!failed || !checkpointErrors.has(item.error_code) ||
          !Number.isSafeInteger(cp?.completed) || !Number.isSafeInteger(cp.total) ||
          cp.completed < 1 || cp.completed > cp.total || typeof cp.remote !== "boolean"))) {
      throw new Error(L("运行记录无效。","Invalid run summary."));
    }
    if (!failed) return L(...jobLabels.succeeded);
    const state = item.error_code === "worker_interrupted" ? L("已中断","Interrupted") :
      L(...jobLabels[item.error_code === "cancelled" ? "cancelled" : "failed"]);
    if (!cp) return state + " · " + L("无可用断点","No checkpoint");
    const where = cp.remote ? L("远端续算","Resume remotely") : L("本机续算","Resume locally");
    return `${state} · ${where} · ${cp.completed} / ${cp.total}`;
  }

  function historyChoices(row) {
    const group = document.createElement("details");
    const title = document.createElement("summary");
    const note = document.createElement("div");
    note.className = "run-history-note";
    title.textContent = L("运行记录与断点续算","Run records and checkpoints") + " · " + row.runs.length;
    group.append(title, note);
    const rows = new Map();
    for (const run of row.runs) {
      const button = document.createElement("button");
      button.type = "button";
      button.dataset.capsuleRun = run;
      const id = document.createElement("code");
      id.textContent = run;
      const label = document.createElement("span");
      button.append(id, label);
      button.onclick = () => transfer(button, current => inspectRun(current, row, run));
      rows.set(run, {button,label});
      group.append(button);
    }
    // The default list grants no result access. Check just the expanded capsule,
    // then verify the selected record again before offering any resume action.
    const epoch = state.sessionEpoch;
    let pending = false, loaded = false;
    group.ontoggle = async () => {
      const current = () => group.isConnected && isVisible() && epoch === state.sessionEpoch;
      if (!group.open || pending || loaded || !current()) return;
      pending = true;
      note.textContent = L("正在核验断点…","Checking checkpoints…");
      try {
        const data = await runQuery("analysis.list", {capsule:row.capsule_id});
        if (!current()) return;
        if (data.capsule_id !== row.capsule_id || data.revision !== row.revision ||
            !Array.isArray(data.runs) || new Set(data.runs.map(r => r.run_id)).size !== data.runs.length) {
          throw new Error(L("运行记录与胶囊不符。","Run records do not match this capsule."));
        }
        const summaries = new Map(data.runs.map(item => [item.run_id, {item, text:runHistoryLabel(item)}]));
        const unavailable = unavailableHistory(data);
        let resumable = 0, unseen = 0;
        for (const [run,{button,label}] of rows) {
          const entry = summaries.get(run);
          if (!entry) {
            label.textContent = L("无法核验","Unverified");
            unseen++;
            continue;
          }
          const count = entry.item.checkpoint?.completed ?? 0;
          button.dataset.checkpoint = String(count);
          label.textContent = entry.text;
          if (count) resumable++;
        }
        note.textContent = [resumable ? L(`${resumable} 次运行可续算。请选择运行记录核对断点。`,
          `${resumable} resumable. Select a run to review its checkpoint.`) : "",
          historyWarning(Math.max(unavailable, unseen))].filter(Boolean).join(" ");
        loaded = true;
      } catch (error) {
        if (!current()) return;
        if (signedOut(error)) return signOutLocal();
        note.textContent = L("无法核验断点列表，可单独查看运行记录。","Could not check checkpoints. Open a run to verify it individually.");
      } finally {
        pending = false;
      }
    };
    return group;
  }

  async function listCapsules(box) {
    const active = () => box.isConnected && isVisible();
    box.textContent = L("正在读取…","Loading…");
    try {
      const listing = await runQuery("analysis.list");
      if (!active()) return;
      box.replaceChildren();
      const unavailable = unavailableHistory(listing);
      if (unavailable) {
        const warning = document.createElement("span");
        warning.className = "error-text";
        warning.textContent = historyWarning(unavailable);
        box.append(warning);
      }
      for (const row of listing.capsules) {
        if (!/^cap_[a-f0-9]{64}$/.test(row.capsule_id) ||
            !/^[a-f0-9]{64}$/.test(row.revision)) continue;
        if (!Array.isArray(row.runs) || new Set(row.runs).size !== row.runs.length ||
            !row.runs.every(run => typeof run === "string" && /^run_[a-f0-9]{32}$/.test(run))) {
          throw new Error(L("运行列表无效。","Invalid run list."));
        }
        const btn = document.createElement("button");
        btn.type = "button";
        btn.dataset.frozen = row.capsule_id;
        btn.textContent = row.capsule_id.slice(0,16) + " · " + L("修订 ","Revision ") + row.revision.slice(0,12) +
          L(` · ${row.runs.length} 次运行`, ` · ${row.runs.length} runs`);
        btn.disabled = row.run_supported === false;
        if (btn.disabled) btn.textContent += L(" · 仅查看记录"," · History only");
        btn.title = row.capsule_id;
        btn.onclick = () => transfer(btn, current => open(current,row.capsule_id,row.revision,null,true));
        box.append(btn);
        if (row.runs.length) box.append(historyChoices(row));
      }
      if (!box.childElementCount) box.textContent = L("暂无胶囊。","No capsules yet.");
    } catch (error) {
      if (!active()) return;
      if (signedOut(error)) return signOutLocal();
      box.textContent = b80ErrorBrief(error);
    }
  }

  function exportRun(item) {
    if (item !== selected || !currentRun(item)) return;
    close();
    canvasReviewShell("export", L("下载胶囊和运行记录","Download capsule and run record"), `
      <p>${L("两份文件请分开保存。胶囊包含原始输入和算子源码。运行记录包含最终结果、校验值及已保留的步骤输出。请确认接收方有权查看这些内容。",
        "Save both files separately. The capsule includes raw inputs and operator source. The record includes final results, digests and retained step outputs. Share only with authorized recipients.")}</p>
      ${item.retainForms ? `<p>${L("本次审计记录包含每步 Form 和其他全部输出。","This audit record contains every step’s Forms and all other outputs.")}</p>` : ""}
      <div id="canvas-downloads" role="status"></div>`,
      `<button type="button" id="canvas-download-plan">${L("重新准备","Prepare again")}</button>`);
    const button = $("#canvas-download-plan");
    button.onclick = () => prepareExport(item.capsule,item.revision,item);
    button.click();
  }

  function prepareExport(capsule, revision, item) {
    const run = item && runId(item);
    const control = $("#canvas-download-plan");
    return transfer(control, async (current, box) => {
      const doc = await runQuery("analysis.export-capsule", {capsule, run, format:"operon"});
      if (!current()) return;
      if (doc.capsule_id !== capsule || doc.revision !== revision || doc.run_id !== run) throw new Error("Unexpected export");
      const archive = doc.files?.["capsule.opcapsule"], reference = doc.files?.["record.json"];
      if (!archive || Object.keys(doc.files).length !== (run ? 2 : 1)) throw new Error("Unexpected export files");
      const binary = await verifiedContent(archive, CAPSULE_MEDIA_TYPE);
      let text;
      if (run) {
        text = await verifiedContent(reference, "application/json");
        const {record} = parseAnalysisResult(text);
        if (record?.capsule_id !== capsule || record.run_id !== run ||
            record.revision !== revision || record.status !== "succeeded" ||
            record.result_sha256 !== item.record.result_sha256 ||
            !await validFileDigests(record, null, item.legacy)) throw new Error("Unexpected record");
      }
      if (!current()) return;
      box.replaceChildren();
      appendDownload(box, archive, binary, capsule + ".opcapsule", L("下载胶囊","Download capsule"));
      if (run) appendDownload(box, reference, text, run + ".json", L("下载 JSON 计算日志","Download JSON log"));
      control.hidden = true;
    }, $("#canvas-downloads"));
  }

  function appendDownload(box, file, content, filename, label) {
    const link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob([content], {type:file.media_type}));
    downloads.add(link.href);
    link.textContent = label + " · " + file.bytes + " B";
    link.download = filename;
    const info = document.createElement("code");
    info.textContent = filename + "\nSHA-256  " + file.sha256;
    box.append(link, info);
  }

  // Scan the CRLF dialect of operon-seed.to_csv. Quoted line breaks belong to the cell.
  function scanWriterCsv(text, start, end, visit) {
    let column = 0, quoted = false, closed = false;
    for (let i = start; i < end; i++) {
      const c = text[i];
      if (quoted) {
        if (c === '"' && text[i+1] === '"') i++;
        else if (c === '"') { quoted = false; closed = true; }
        continue;
      }
      if (c === '"' && i === start) { quoted = true; continue; }
      if (c !== "," && c !== "\r") {
        if (closed || c === '"' || c === "\n") return false;
        continue;
      }
      const last = c === "\r";
      if (last && text[i+1] !== "\n") return false;
      if (visit(column, start, i, closed, last) === false) return false;
      column = last ? 0 : column + 1;
      if (last) i++;
      closed = false;
      start = i + 1;
    }
    return start === end && !column && !quoted;
  }

  function csvPageControl(host, axis, total, change) {
    if (total <= 1) return;
    const rows = axis === "rows";
    const group = document.createElement("div");
    group.dataset.csvAxis = axis;
    const label = rows ? L("行", "Rows") : L("列", "Columns");
    const name = rows ? L("行页码", "Row page") : L("列页码", "Column page");
    const input = document.createElement("input");
    input.type = "number";
    input.min = "1";
    input.max = String(total);
    input.setAttribute("aria-label", name);
    const button = (direction, title) => {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = direction < 0 ? "‹" : "›";
      b.title = title;
      b.setAttribute("aria-label", title);
      b.onclick = () => go(page + direction);
      return b;
    };
    let page = 1;
    const prev = button(-1, rows ? L("查看前一页数据行", "Previous rows") : L("查看前一页数据列", "Previous columns"));
    const next = button(1, rows ? L("查看下一页数据行", "Next rows") : L("查看下一页数据列", "Next columns"));
    function go(value, notify = true) {
      const valid = Number.isInteger(value) && value >= 1 && value <= total;
      input.value = String(valid ? value : page);
      if (!valid || value === page) return;
      page = value;
      prev.disabled = page === 1;
      next.disabled = page === total;
      if (notify) change(page - 1);
    }
    input.value = "1";
    prev.disabled = true;
    input.onchange = () => go(input.valueAsNumber);
    input.onkeydown = event => {
      if (event.key === "Enter") {
        event.preventDefault();
        go(input.valueAsNumber);
      }
    };
    group.append(label, prev, input, " / " + total, next);
    host.append(group);
    return pageIndex => go(pageIndex + 1, false);
  }

  function csvCellText(text, start, end, quoted) {
    return quoted ? text.slice(start + 1, end - 1).replaceAll('""', '"') : text.slice(start, end);
  }

  function csvFind(host, text, table, reveal) {
    const bar = document.createElement("div");
    bar.className = "csv-find";
    bar.setAttribute("role", "search");
    const query = document.createElement("input");
    query.type = "search";
    query.placeholder = L("查找列名或值", "Find a column or value");
    query.setAttribute("aria-label", query.placeholder);
    query.autocomplete = "off";
    query.spellcheck = false;
    const exact = document.createElement("input");
    exact.type = "checkbox";
    const label = document.createElement("label");
    label.append(exact, L("整格匹配", "Whole cell"));
    const status = document.createElement("span");
    status.setAttribute("role", "status");
    function button(text, title, direction) {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = text;
      b.title = title;
      b.setAttribute("aria-label", title);
      b.onclick = () => find(direction);
      return b;
    }
    const prev = button("↑", L("上一个匹配项", "Previous match"), -1);
    const next = button("↓", L("下一个匹配项", "Next match"), 1);
    bar.append(query, prev, next, label, status);
    host.append(bar);
    let current = 0;
    function reset() {
      current = 0;
      table.querySelector("[aria-current]")?.removeAttribute("aria-current");
      prev.disabled = next.disabled = !query.value;
      status.textContent = "";
    }
    function find(direction) {
      const term = query.value, whole = exact.checked;
      if (!term) return reset();
      // One pass per explicit search. Keep only the requested position and wraparound candidates.
      let row = 0, total = 0, first, last, match;
      const target = current + direction;
      scanWriterCsv(text, 0, text.length, (column, start, end, quoted, final) => {
        const value = csvCellText(text, start, end, quoted);
        if (whole ? value === term : value.includes(term)) {
          last = {row, column, index: ++total};
          first ??= last;
          if (total === target) match = last;
        }
        if (final) row++;
      });
      if (!total) {
        reset();
        status.textContent = L("未找到匹配项", "No matches");
        return;
      }
      match ??= direction > 0 ? first : last;
      current = match.index;
      const r = match.row, c = match.column + 1;
      const where = r ? L(`第 ${r} 行，第 ${c} 列`, `Row ${r}, column ${c}`) :
        L(`表头，第 ${c} 列`, `Header, column ${c}`);
      status.textContent = `${current} / ${total} · ${where}`;
      const cell = reveal(r, match.column);
      cell.setAttribute("aria-current", "true");
      cell.scrollIntoView({block:"nearest", inline:"nearest"});
    }
    query.oninput = reset;
    exact.onchange = reset;
    query.onkeydown = event => {
      if (event.key === "Enter" && !event.isComposing) {
        event.preventDefault();
        find(event.shiftKey ? -1 : 1);
      }
    };
    reset();
    return reset;
  }

  function renderCsvPreview(host, text) {
    // Index page boundaries only. Decode visible cells locally, never modify the writer file.
    const maxRows = 50, maxColumns = 12, offsets = [];
    let height = 0, width = 0;
    const valid = scanWriterCsv(text, 0, text.length, (column, start, end, quoted, last) => {
      if (!last) return;
      if (width && column + 1 !== width) return false;
      width = column + 1;
      // The header and every full data page end at the next page start.
      if (height % maxRows === 0) offsets.push(end + 2);
      height++;
    });
    if (!valid || height < 2) return;
    const count = height - 1;
    const controls = document.createElement("div");
    controls.className = "csv-pages";
    const panel = document.createElement("div");
    panel.className = "csv-preview";
    panel.tabIndex = 0;
    const table = document.createElement("table");
    const caption = table.createCaption();
    caption.setAttribute("aria-live", "polite");
    panel.append(table);
    let rowPage = 0, columnPage = 0;

    function draw() {
      const rowStart = rowPage * maxRows, colStart = columnPage * maxColumns;
      const rowEnd = Math.min(count, rowStart + maxRows), colEnd = Math.min(width, colStart + maxColumns);
      const rowLabel = count === 1 ? L("1 行", "1 row") : count <= maxRows ? L(`${count} 行`, `${count} rows`) : !rowStart ?
        L(`前 ${rowEnd} 行，共 ${count} 行`, `First ${rowEnd} of ${count} rows`) :
        rowStart + 1 === rowEnd ? L(`第 ${rowEnd} 行，共 ${count} 行`, `Row ${rowEnd} of ${count}`) :
        L(`第 ${rowStart + 1}–${rowEnd} 行，共 ${count} 行`, `Rows ${rowStart + 1}–${rowEnd} of ${count}`);
      const colLabel = width === 1 ? L("1 列", "1 column") : width <= maxColumns ? L(`${width} 列`, `${width} columns`) : !colStart ?
        L(`前 ${colEnd} 列，共 ${width} 列`, `First ${colEnd} of ${width} columns`) :
        colStart + 1 === colEnd ? L(`第 ${colEnd} 列，共 ${width} 列`, `Column ${colEnd} of ${width}`) :
        L(`第 ${colStart + 1}–${colEnd} 列，共 ${width} 列`, `Columns ${colStart + 1}–${colEnd} of ${width}`);
      caption.textContent = [L("CSV 预览", "CSV preview"), rowLabel, colLabel].join(" · ");
      function fill(section, first, end, header) {
        let row;
        scanWriterCsv(text, first, end, (column, start, stop, quoted) => {
          if (column < colStart || column >= colEnd) return;
          if (column === colStart) row = section.insertRow();
          const cell = document.createElement(header ? "th" : "td");
          if (header) cell.scope = "col";
          cell.textContent = csvCellText(text, start, stop, quoted);
          row.append(cell);
        });
      }
      table.tHead?.remove();
      table.tBodies[0]?.remove();
      fill(table.createTHead(), 0, offsets[0], true);
      fill(table.createTBody(), offsets[rowPage], offsets[rowPage + 1] ?? text.length, false);
      panel.scrollTop = panel.scrollLeft = 0;
    }

    let clearSearch;
    const setRows = csvPageControl(controls, "rows", Math.ceil(count / maxRows), page => {
      clearSearch();
      rowPage = page;
      draw();
    });
    const setColumns = csvPageControl(controls, "columns", Math.ceil(width / maxColumns), page => {
      clearSearch();
      columnPage = page;
      draw();
    });
    if (controls.childElementCount) {
      host.append(controls);
      clearSearch = csvFind(controls, text, table, (row, column) => {
        rowPage = row ? Math.floor((row - 1) / maxRows) : 0;
        columnPage = Math.floor(column / maxColumns);
        setRows?.(rowPage);
        setColumns?.(columnPage);
        draw();
        return table.rows[row - rowPage * maxRows].cells[column % maxColumns];
      });
    }
    host.append(panel);
    draw();
  }

  const writerFiles = new Map([
    ["csv", ["result.csv", "text/csv", "CSV"]],
    ["chart", ["result.svg", "image/svg+xml", "SVG"]],
    ["report", ["result.txt", "text/plain", "TXT"]],
    ["mtx.matrix", ["matrix.mtx", "text/plain", "matrix.mtx"]],
    ["mtx.features", ["features.tsv", "text/tab-separated-values", "features.tsv"]],
    ["mtx.barcodes", ["barcodes.tsv", "text/tab-separated-values", "barcodes.tsv"]],
  ]);

  function prepareWriterOutput(item, output, kind) {
    const button = $("#canvas-prepare-output");
    const capsule = item.capsule, run = runId(item);
    button.onclick = () => transfer(button, async (current, box) => {
      const doc = await runQuery("analysis.export", {capsule, run, output});
      if (!current()) return;
      const [filename, media, format] = writerFiles.get(kind);
      const file = doc.files?.[filename];
      const content = await verifiedContent(file, media);
      if (!current() || !currentRun(item) || selected !== item) return;
      if (doc.status !== "succeeded" || doc.capsule_id !== capsule || doc.run_id !== run ||
          doc.revision !== item.revision || doc.result_sha256 !== item.record.result_sha256 ||
          doc.output !== output || Object.keys(doc.files).length !== 1 || content !== item.record.result[output] ||
          (!item.legacy && file.sha256 !== item.record.file_sha256[output]))
        throw new Error(L("下载文件核验失败。", "Download verification failed."));
      box.replaceChildren();
      if (kind === "chart") staticChart(content);
      appendDownload(box, file, content, filename, L("下载 ", "Download ") + format);
      button.hidden = true;
    }, $("#canvas-downloads"));
    button.click();
  }

  async function matchesComparedResult(record, sources, digest, stored, compatible) {
    if (Object.keys(sources).length === Object.keys(record.result).length)
      return stored === undefined && digest === record.result_sha256;
    // An older run may expose only aliases. Verify the additional files against its retained steps.
    if (!compatible || stored !== record.result_sha256 || !assetDigest(stored) ||
        record.steps[0]?.port_sha256 !== undefined ||
        !Object.keys(record.result).every(key => Object.hasOwn(sources, key))) return false;
    const files = Object.create(null);
    for (const [key, ref] of Object.entries(sources)) {
      const [id, port] = ref.split(".");
      const value = record.steps.find(step => step.id === id)?.outputs[port];
      if (typeof value !== "string" || (Object.hasOwn(record.result, key) && value !== record.result[key])) return false;
      files[key] = value;
    }
    return digest === await contentDigest(new TextEncoder().encode(writerResultText(files)));
  }

  async function traceRun(item) {
    if (item !== selected || !currentRun(item)) return;
    close();
    const capsule = item.capsule, run = runId(item);
    canvasReviewShell("trace", L("追溯运行差异", "Trace run differences"), `
      <p>${L("本次运行","Selected run")} · <code>${esc(run)}</code></p>
      <p>${L("请选择当前工作区的另一次成功运行作为基准。可跨胶囊核对，不会执行计算。",
        "Choose another successful run from this workspace. You can compare across capsules without running either plan.")}</p>
      <label>${L("基准运行","Baseline run")} <select id="canvas-trace-base" disabled>
        <option value="">${L("选择运行号","Choose a run")}</option></select></label>
      <label>${L("样本标识列（可选）","Sample ID column (optional)")}
        <input id="canvas-trace-key" type="text" autocomplete="off" spellcheck="false"></label>
      <p>${L("空间数据优先使用 spot。其他数据留空时使用样本轴标签，可能只是行号。指定的列须包含唯一非空文本，否则不作逐项比较。",
        "Spatial data uses spot IDs. A blank field uses sample labels for other data, which may be row numbers. The specified column must contain unique, nonempty text IDs for cell comparisons.")}</p>
      <p id="canvas-trace-summary" role="status"></p>`,
      `<button type="button" id="canvas-trace-submit" disabled>${L("逐步对照","Compare runs")}</button>`);
    const field = $("#canvas-trace-base"), start = $("#canvas-trace-submit");
    const note = $("#canvas-trace-summary"), key = $("#canvas-trace-key");
    const active = () => field.isConnected && isVisible() && item === selected && currentRun(item);
    try {
      const listing = await runQuery("analysis.list");
      if (!active()) return;
      const choices = [];
      for (const row of listing.capsules) {
        if (!/^cap_[a-f0-9]{64}$/.test(row.capsule_id) || !assetDigest(row.revision) ||
            !Array.isArray(row.runs)) throw new Error(L("无法读取胶囊列表。", "Invalid capsule listing."));
        for (const id of row.runs) {
          if (id === run && capsule === row.capsule_id) continue;
          if (!/^run_[a-f0-9]{32}$/.test(id)) throw new Error(L("运行号无效。", "Invalid run ID."));
          const title = id + " · " + row.capsule_id.slice(0,16) + " · " + row.revision.slice(0,12);
          field.add(new Option(title, String(choices.length)));
          choices.push({id, row});
        }
      }
      field.disabled = !choices.length;
      const warning = historyWarning(unavailableHistory(listing));
      note.textContent = [choices.length ? "" : L("没有其他运行记录。","No other runs available."), warning].filter(Boolean).join(" ");
      field.onchange = () => {
        start.disabled = !field.value;
        $("#canvas-review-note").textContent = "";
      };
      start.onclick = () => transfer(start, async current => {
        const {id, row} = choices[field.selectedIndex - 1];
        const sampleKey = key.value || null;
        field.disabled = key.disabled = true;
        try {
          const args = {capsule, run, base_capsule:row.capsule_id, base_run:id};
          if (sampleKey !== null) args.sample_key = sampleKey;
          const report = await runQuery("analysis.trace", args);
          if (!current() || !active()) return;
          if (report?.sample_key !== sampleKey || report?.selected?.run_id !== run || report.selected.capsule_id !== capsule ||
              report.selected.revision !== item.revision || report.selected.result_sha256 !== item.record.result_sha256 ||
              report.base?.run_id !== id || report.base.capsule_id !== row.capsule_id ||
              report.base.revision !== row.revision || !assetDigest(report.base.result_sha256) ||
              report.result_match !== (report.base.result_sha256 === report.selected.result_sha256) ||
              !Array.isArray(report.steps) || !Array.isArray(report.first_steps) ||
              !Array.isArray(report.changed_results) || !Array.isArray(report.raw_input_changes) ||
              !Array.isArray(report.changes)) throw new Error(L("运行对照结果不完整。","Incomplete run comparison."));
          renderTrace(item, report);
        } finally {
          if (active()) field.disabled = key.disabled = false;
        }
      });
    } catch (error) {
      if (!active()) return;
      if (signedOut(error)) return signOutLocal();
      note.textContent = b80ErrorBrief(error);
    }
  }

  function renderTrace(item, report) {
    const list = values => values.length ? values.map(esc).join(", ") : "—";
    const identity = row => `<code>${esc(row.run_id)}</code> · ${L("复用步数","Reused steps")} ${esc(row.reused_steps)}
      <br><code>${esc(row.capsule_id)}</code>`;
    const audit = detail => {
      if (!detail) return "";
      if (detail.state === "not_retained") return L("原记录未完整保留 Form，仅可核对摘要。",
        "Forms were not retained in both records. Only digests can be compared.");
      if (detail.state === "unaligned") return L("标识缺失、重复或轴不适用，无法对齐。","Cannot align missing or duplicate IDs or incompatible axes.");
      if (detail.state === "different_axes") return L("样本或特征范围改变，未作逐项比较。","Sample or feature sets differ. No cell comparison.");
      if (detail.state !== "aligned") return L("未作逐项数值比较。","No cell comparison.");
      const part = detail.partition;
      const rowKey = detail.row_key === "spot" ? L("点位 ID","Spot ID") :
        detail.row_key === "annotation" ? esc(detail.annotation) : L("样本轴标签","Sample axis labels");
      const flags = [rowKey];
      if (detail.transposed) flags.push(L("维度已转置","Transposed"));
      if (detail.samples_reordered) flags.push(L("样本已重排","Samples reordered"));
      if (detail.features_reordered) flags.push(L("特征已重排","Features reordered"));
      if (detail.binding_changes) flags.push(L("轴绑定已变更","Axis bindings changed"));
      if (detail.metadata_changes.length) flags.push(L("元信息变化","Changed metadata") + " " + list(detail.metadata_changes));
      const relative = detail.max_relative_nonzero_base == null ?
        L("无可比较的非零基准值","No comparable nonzero baseline values") :
        L("最大相对差（非零基准）","Max relative difference (nonzero baseline)") + " " + esc(resultScalar(detail.max_relative_nonzero_base));
      return flags.join(" · ") + " · " + (part ?
        `ARI ${esc(part.adjusted_rand_index)} · ${L("编号变化","Changed labels")} ${esc(part.changed_labels)} · ${L("归属关系变化的点位对","Changed co-memberships")} ${esc(part.changed_pairs)} / ${esc(part.total_pairs)}` :
        `${L("数值变化","Changed values")} ${esc(detail.different_values)} · ${L("缺失状态变化","Missingness changes")} ${esc(detail.missingness_changes)} · ${L("最大绝对差","Max absolute difference")} ${esc(resultScalar(detail.max_abs))} · ${relative}`);
    };
    const row = s => `<details data-trace-step="${esc(s.id)}" ${s.ports.length ? "open" : ""}>
      <summary><code>${esc(s.id)}</code> · ${s.ports.length ? list(s.ports.map(p => p.port)) : L("输出一致","Outputs match")}</summary>
      <p>${L("变化的原始输入","Changed raw inputs")} · ${list(s.raw_inputs)}<br>
      ${L("变化的上游端口","Changed upstream ports")} · ${list(s.upstream)}</p>
      ${s.ports.map(p => `<div><code>${esc(p.port)}</code> · ${audit(p.audit)}</div>`).join("")}</details>`;
    canvasReviewShell("trace-result", L("运行差异", "Run differences"), `
      <div data-no-i18n class="canvas-trace-result">
      <p>${L("基准","Baseline")} · ${identity(report.base)}</p><p>${L("本次","Selected")} · ${identity(report.selected)}</p>
      <h3>${L("首次出现输出差异的步骤","First differing steps")} · <span id="canvas-trace-first">${list(report.first_steps)}</span></h3>
      <p>${L("原始输入变化","Changed raw inputs")} · ${list(report.raw_input_changes)}<br>
      ${L("结果变化","Changed results")} · ${list(report.changed_results)}</p>
      ${jsonDetail(L("冻结图改动","Frozen graph changes") + " · " + report.changes.length, report.changes)}
      ${report.steps.map(row).join("")}
      ${jsonDetail(L("逐端口校验值与审计明细","Port digests and audit details"), report.steps)}
      </div>`, `<button type="button" id="canvas-trace-again">${L("更换基准","Change baseline")}</button>`);
    $("#canvas-review-note").textContent = report.result_match ?
      L("最终结果一致，仍可展开核对各步输出。","Final results match. Review individual steps for differences.") :
      L("最终结果有差异。","Final results differ.");
    $("#canvas-trace-again").onclick = () => traceRun(item);
  }

  function compareRun(item) {
    if (item !== selected || !currentRun(item)) return;
    close();
    const capsule = item.capsule, run = runId(item);
    canvasReviewShell("compare", L("核对原记录","Compare with reference"), `
      <b>${esc(item.name)} · ${esc(runTargetLabel(item.row))}</b>
      <p><code>${esc(capsule)}</code><br><code>${esc(run)}</code></p>
      <p>${L("选择同一胶囊的另一份成功记录。文件会发送到当前工作空间进行比对，不写入运行队列，也不会用于续算。",
        "Choose another successful record for this capsule. The workspace compares this file without adding it to your queue or using it to resume a run.")}</p>
      ${picker()}`, readButton);
    filePicker("record", async (reference, current) => {
      const data = await runQuery("analysis.compare", {capsule,run,reference});
      if (!current() || selected !== item || !currentRun(item)) return;
      const other = data.reference_run_id;
      const compatible = item.plan.run_supported !== false && item.plan.accepts_legacy_records === true;
      const sources = compatible ? checkedFileOutputs(item.plan) : item.sources;
      const prior = JSON.parse(reference).record;
      if (!sources || prior?.run_id !== other || prior.capsule_id !== capsule || prior.revision !== item.revision ||
          !await matchesComparedResult(item.record, sources, data.result_sha256, data.stored_result_sha256, compatible) ||
          !await matchesComparedResult(prior, sources, data.reference_result_sha256,
            data.reference_stored_result_sha256, compatible)) throw new Error("Invalid result digests");
      if (!current() || selected !== item || !currentRun(item)) return;
      const digest = value => typeof value === "string" && /^[a-f0-9]{64}$/.test(value);
      const count = n => Number.isSafeInteger(n) && n >= 0 && n <= item.total;
      if (data.capsule_id !== capsule || data.run_id !== run || data.revision !== item.revision ||
          data.remote !== !item.row.local || data.reference_authenticated !== false ||
          !/^run_[a-f0-9]{32}$/.test(other) || other === run ||
          !count(data.reference_reused_steps) || data.reused_steps !== (item.record.reused_steps ?? 0) ||
          !digest(data.result_sha256) || !digest(data.reference_result_sha256) ||
          data.result_match !== (data.result_sha256 === data.reference_result_sha256) ||
          !Array.isArray(data.outputs) || data.outputs.length !== Object.keys(sources).length ||
          new Set(data.outputs.map(o => o.name)).size !== data.outputs.length ||
          !data.outputs.every(o => Object.hasOwn(sources, o.name) && sources[o.name] === o.source &&
            digest(o.sha256) && digest(o.reference_sha256) && o.match === (o.sha256 === o.reference_sha256)) ||
          data.result_match !== data.outputs.every(o => o.match) ||
          !Array.isArray(data.steps) || data.steps.length !== item.total ||
          !data.steps.every((s,i) => {
            const local = item.completed[i];
            return s.id === local.id && sameBinding(s.operator, local.operator) && s.outputs_sha256 === local.outputs_sha256 &&
              digest(s.reference_sha256) && s.match === (s.outputs_sha256 === s.reference_sha256);
          }) || data.match !== (data.result_match && data.steps.every(s => s.match))) throw new Error("Invalid comparison");
      const changed = new Map();
      if (!Array.isArray(data.port_differences)) throw new Error("Missing port comparison");
      for (const row of data.port_differences) {
        const [id,port,extra] = row.source.split(".");
        const step = data.steps.find(s => s.id === id);
        const types = item.plan.operators.find(op => sameBinding(op,step?.operator))?.metadata.outputs;
        const ports = changed.get(id) || new Map();
        if (!types || step.match || extra !== undefined || !Object.hasOwn(types,port) || types[port] !== row.type ||
            ports.has(port) || !digest(row.sha256) || !digest(row.reference_sha256) ||
            row.sha256 === row.reference_sha256) throw new Error("Invalid port comparison");
        ports.set(port, row);
        changed.set(id, ports);
      }
      if (data.steps.some(s => s.match === changed.has(s.id)) || data.outputs.some(o => {
        const [id,port] = o.source.split(".");
        const diff = changed.get(id)?.get(port);
        return o.match ? !!diff : !diff || o.sha256 !== diff.sha256 || o.reference_sha256 !== diff.reference_sha256;
      })) throw new Error("Inconsistent port comparison");
      showComparison(item, data, changed);
    });
  }

  function showComparison(item, data, changed) {
    const pair = (actual, expected) => `<pre>${L("本次","Selected")} SHA-256: ${esc(actual)}\n${L("参考","Reference")} SHA-256: ${esc(expected)}</pre>`;
    const line = (label, match, actual, expected, ports) => `
      <details data-match="${match}"><summary>${esc(label)}
        <b>${match ? L("一致","Match") : L("有差异","Different")}</b>
        ${ports ? `<span class="changed-ports">${L("差异端口","Changed ports")} · ${esc([...ports.keys()].join(", "))}</span>` : ""}</summary>
        ${pair(actual, expected)}
        ${ports ? [...ports.values()].map(p => `<div data-port-difference="${esc(p.source)}"><code>${esc(p.source)} · ${esc(p.type)}</code>
          ${pair(p.sha256, p.reference_sha256)}</div>`).join("") : ""}</details>`;
    const reused = n => L(`复用 ${n} 步`,`${n} steps reused`);
    const expanded = data.stored_result_sha256 || data.reference_stored_result_sha256;
    canvasReviewShell("comparison", L("逐步核对","Step comparison"), `
      <b>${esc(item.name)} · ${esc(runTargetLabel(item.row))}</b><br><code>${esc(item.capsule)}</code>
      <p>${L("本次","Selected")} · <code>${esc(data.run_id)}</code> · ${reused(data.reused_steps)}<br>
        ${L("参考","Reference")} · <code>${esc(data.reference_run_id)}</code> · ${reused(data.reference_reused_steps)}</p>
      ${data.reused_steps || data.reference_reused_steps ?
        `<p>${L("有运行复用了断点，结果一致也不能证明两次都从头复算。","A run reused a checkpoint. Matching results do not establish two independent runs.")}</p>` : ""}
      ${item.row.local ? "" : `<p>${L("执行根","Execution root")} · <code>${esc(item.row.root_id)}</code></p>`}
      ${expanded ? `<p id="canvas-comparison-history">${L("本次核对包含从历史步骤中读取的未命名文件。原记录保持不变。",
        "This comparison includes unnamed files from historical steps. The original records are unchanged.")}</p>
        ${jsonDetail(L("原记录中的结果摘要","Stored result digests"), {
          sha256:data.stored_result_sha256 || data.result_sha256,
          reference_sha256:data.reference_stored_result_sha256 || data.reference_result_sha256})}` : ""}
      <div id="canvas-comparison" data-match="${data.match}"><h3>${L("逐步输出","Step outputs")}</h3>
      ${data.steps.map(s => line(s.id + " · " + bindingLabel(s.operator), s.match,s.outputs_sha256,s.reference_sha256,changed.get(s.id))).join("")}
      <h3>${item.legacy && !expanded ? L("历史输出","Historical outputs") : L("结果文件","Result files")} · ${data.outputs.length}</h3>
      ${data.outputs.map(o => line(o.name + " ← " + o.source,o.match,o.sha256,o.reference_sha256)).join("")}</div>
      ${jsonDetail(L("全部图输出的摘要","Combined output digests"), {sha256:data.result_sha256, reference_sha256:data.reference_result_sha256})}
      <p>${L("外部记录的来源未经认证。此处仅核对两份记录中的输出，不证明执行来源或过程。",
        "Reference origin is not authenticated. This compares recorded outputs only and does not certify how or where they were produced.")}</p>`,
      `<button type="button" id="canvas-compare-again">${L("更换参考记录","Change reference")}</button>`);
    $("#canvas-review-note").textContent = data.match ? L("所有步骤与最终结果一致。","All steps and final result match.") :
      data.result_match ? L("最终结果一致，部分步骤的输出有差异。","Final results match. Some step outputs differ.") :
        L("最终结果有差异。展开对应条目查看摘要。","Final results differ. Open a row for digests.");
    $("#canvas-compare-again").onclick = () => compareRun(item);
  }

  function eligible(choice) {
    const {row, identity} = choice;
    return state.rootTargets.includes(row) && identity === analysisPage.locationIdentity(row) &&
      (row.local ? canRunAt(row) : row.channel === "https" && canReviewAt(row));
  }

  async function selectTarget(row) {
    const note = $("#canvas-review-note"), button = $("#canvas-confirm-submit");
    button.disabled = true;
    button.textContent = resumePlan ? L("确认续算","Confirm resume") : L("确认提交","Confirm submission");
    selection = null;
    const token = reviewToken = {};
    const summary = $("#canvas-target-summary");
    const retry = replay?.canRetryRemote ? replay.job.run_id : null;
    if (!row || !localRootRow() || !canRunAt(localRootRow()) || (retry && !samePeer(row,replay.row))) {
      note.textContent = L("未找到可用的执行根，请重新检查。","No execution root is available. Review again.");
      return;
    }
    const retainForms = $("#canvas-retain-forms").checked;
    if (retry && retainForms !== replay.retainForms) return;
    const choice = {row,identity:analysisPage.locationIdentity(row),source:resumePlan,retainForms};
    summary.textContent = [row.root_id, row.account, row.service_address].filter(Boolean).join(" · ");
    if (plan.run_supported === false || !checkedFileOutputs(plan)) {
      note.textContent = L("无法核对写出端口。旧版计划仅供查看。",
        "Cannot verify the writer ports. Legacy plans are available for viewing only.");
      return;
    }
    if (retainForms && resumePlan && !retry && replay.completed.slice(0, resumePlan.completed).some(step =>
        Object.keys(step.port_sha256 || {}).some(port => !Object.hasOwn(step.outputs, port)))) {
      note.textContent = L("断点缺少部分中间值。完整审计需关闭此窗口，选择“从头复算”并勾选“保留每步 Form”。",
        "Some checkpoint values were discarded. To audit all steps, close this dialog, run from the start and choose to keep every step’s Forms.");
      return;
    }
    if (row.local && plan.unsupported_operators?.length) {
      note.textContent = executionUnavailable();
      return;
    }
    if (!row.local) {
      note.textContent = L("正在核对计算授权，尚未发送胶囊…","Checking access without sending the capsule…");
      try {
        const data = await runQuery("analysis.review", {capsule:plan.capsule_id, ...targetArgs(row), ...retentionArgs(retainForms),
          ...(resumePlan ? {resume_from:resumePlan.run} : {})});
        if (reviewToken !== token || !isVisible()) return;
        if (!analysisPage.validReview(data, row, plan.capsule_id, resumePlan, retainForms) || data.revision !== plan.revision ||
            data.plan_bytes !== plan.plan_bytes || !analysisPage.fitsQuota(data)) {
          note.textContent = L("远端身份、授权或额度未通过核验。","Remote identity, compute access or quota could not be verified.");
          return;
        }
        summary.textContent += " · " + accessSummary(row.account, data);
        if (retry) {
          if (!data.pending_runs?.includes(retry) || !replay.canRetryRemote || replay.busy) {
            note.textContent = L("原任务已变化，请刷新队列再核对。","Run changed. Refresh the queue and review again.");
            return;
          }
          choice.run = retry;
          summary.textContent += " · " + retry;
          button.textContent = L("确认按原运行号重试","Confirm retry with original run ID");
        } else if (data.pending_runs?.length) {
          summary.textContent += L(" · 待查收："," · Pending: ") + data.pending_runs.join(", ");
          button.textContent = resumePlan ? L("确认另发一次续算","Confirm a separate resume") :
            L("确认另发一次","Confirm a separate run");
        }
        choice.confirmation = data.confirmation;
      } catch (error) {
        if (token === reviewToken && signedOut(error)) return signOutLocal();
        if (token === reviewToken && isVisible()) note.textContent = b80ErrorBrief(error);
        return;
      }
    }
    if (pending(plan.capsule_id) || !eligible(choice) || plan.run_supported === false) {
      note.textContent = L("请核对目标，若上次提交未确认，请在队列中按原请求号重试。","Check the destination; retry any unconfirmed submission in the queue with its original ID.");
      return;
    }
    note.textContent = retry ? L("将先查询原运行号，仅在远端仍无记录时重新发送全部输入、图、算子源码和资产计划。",
      "Checks the original run first. Sends all inputs, graph, operator source and asset plan again only if the remote root still has no record.") :
      row.local ? L("若有多个开放节点，自动选择合格且评分最高的节点。","The highest-scoring eligible open node is chosen automatically.") :
      L("将发送全部输入、图、算子源码和含来源的资产计划。","Sends all inputs, graph, operator source and asset plan including its sources.");
    selection = choice;
    button.disabled = false;
  }

  function submit() {
    if (!selection || !isVisible() || pending(plan.capsule_id) || !eligible(selection) ||
        (replay ? replay !== selected || !currentRun(replay) :
          standalone ? standalone.epoch !== state.sessionEpoch || standalone.id !== plan.capsule_id ||
            standalone.revision !== plan.revision : plan.capsule_id !== canvasState.capsule)) return;
    const {row,confirmation,run,source,retainForms} = selection;
    if (retainForms !== $("#canvas-retain-forms").checked || (run && replay?.retainForms !== retainForms)) return;
    if (source !== resumePlan || (source && source.run !==
        (run ? replay?.source?.run : runId(replay)))) return;
    const continuation = {...retentionArgs(retainForms), ...(source ? {resume_from:source.run} : {})};
    const capsule = plan.capsule_id;
    if (run) {
      if (!replay?.canRetryRemote || replay.busy || replay.job.run_id !== run || !samePeer(row,replay.row)) return;
      const item = replay;
      Object.assign(item, {row, plan, choice:selection, args:{capsule, ...targetArgs(row), ...continuation, confirmation, run}});
      close();
      read(item,true);
      return;
    }
    if (replay && !replay.finished) return;
    const extra = row.local ? {} : {...targetArgs(row), confirmation};
    const item = {capsule, plan, row, source, retainForms, choice:selection, epoch:state.sessionEpoch,
      args:{capsule,...extra,...continuation,request_id:newRequestId()}, misses:0};
    addEntry(item, plan.graph.graph_id, plan.graph.name, plan.graph.nodes.length, plan.revision);
    selected?.button?.setAttribute("aria-pressed","false");
    selected = item;
    $("#canvas-job-list").scrollTop = 0;
    $("#canvas-receipt").scrollTop = 0;
    close();
    canvasResult("");
    canvasStatus("请在运行队列查看回执。","See the run queue for receipts.");
    read(item, true);
    canvasSyncActions();
  }

  function checkReply(item, reply, sending) {
    const p = reply?.progress;
    const terminal = ["succeeded","failed","cancelled"].includes(reply?.state);
    if (!validJob(reply) || reply.capsule_id !== item.capsule || (item.job && reply.run_id !== item.job.run_id) ||
        !retentionMatches(reply, item.retainForms) ||
        (p !== undefined && (!analysisPage.validProgress(p) || p.total !== item.total ||
          p.reused !== Math.min(p.completed, item.source?.completed ?? 0) ||
          p.completed < (item.progress?.completed || 0) || (p.current !== null &&
            (terminal || (item.plan && !sameBinding(p.operator, item.plan.graph.nodes[p.completed]?.operator)))))) ||
        (!item.row.local && (reply.target?.name !== item.row.name || reply.target?.root_id !== item.row.root_id ||
          reply.target?.account !== item.row.account || (!sending && reply.collected !== terminal)))) {
      throw new Error(L("回执与本次运行不匹配。","Receipt does not match this run."));
    }
    // A manual queue refresh can recover the run before a lost submit reply is retried.
    const known = sending && [...entries].find(i => i !== item && i.job?.run_id === reply.run_id);
    if (known) {
      if (known.capsule !== item.capsule || known.revision !== item.revision || known.row.local !== item.row.local ||
          known.retainForms !== item.retainForms ||
          known.source?.run !== item.source?.run || known.source?.completed !== item.source?.completed ||
          (!item.row.local && (known.row.root_id !== item.row.root_id || known.row.account !== item.row.account))) {
        throw new Error(L("运行身份不符。","Run identity mismatch."));
      }
      entries.delete(item);
      item.button.remove();
      if (selected === item) choose(known);
      else renderCount();
      canvasSyncActions();
      return false;
    }
    item.job = reply;
    item.paused = item.canRetryRemote = false;
    item.progress = p || (item.progress && {...item.progress, current:null, operator:null});
    item.misses = 0;
    // The expanded queue holds this root's submission time for local and delegated jobs.
    if (sending && reply.submitted_ms == null) restore();
    return terminal && (item.row.local || !sending);
  }

  async function fetchResult(item) {
    const capsule = item.capsule, run = runId(item);
    const failed = item.job.state !== "succeeded";
    const reply = await runQuery("analysis.result", failed ? {capsule,run,include_failed:true} : {capsule,run});
    if (!currentRun(item)) return;
    await verifyResult(item, run, failed ? reply?.record : reply, () => currentRun(item));
  }

  async function verifyResult(item, run, record, current) {
    const {capsule} = item;
    const failed = record?.status !== "succeeded";
    const {nodes} = item.plan.graph;
    const mismatch = () => new Error(L("结果与冻结计划或回执不符。","Result does not match the frozen plan and receipt."));
    if (record?.capsule_id !== capsule || record.run_id !== run || record.revision !== item.plan.revision ||
        !retentionMatches(record, item.retainForms) ||
        (item.job && item.job.state !== recordState(record)) ||
        !Array.isArray(record.steps) || record.steps.length > nodes.length) throw mismatch();
    const frozenStep = (step, index) => {
      const node = nodes[index];
      if (!node) throw mismatch();
      const op = item.plan.operators.find(o => sameBinding(o, node.operator));
      if (!op || step?.id !== node.id || !sameBinding(step.operator, op) ||
          step.metadata_sha256 !== op.metadata_file?.sha256 || step.source_sha256 !== op.source_files[0].sha256) {
        throw mismatch();
      }
      return op;
    };
    const completed = [];
    for (const [index, step] of record.steps.entries()) {
      const op = frozenStep(step, index);
      if (step.status === "succeeded") {
        if (!analysisPage.validStepOutputs(step, item.retainForms, op.metadata.outputs) ||
            (step.port_sha256 && !failed && Object.entries(op.metadata.outputs).some(([port, type]) =>
              Object.hasOwn(step.outputs, port) !== (item.retainForms || type !== "form"))) ||
            (index && Boolean(step.port_sha256) !== Boolean(completed[0].port_sha256))) throw mismatch();
        completed.push(step);
      } else if (!failed || step.status !== "failed" || index !== record.steps.length - 1 ||
          "outputs" in step || "outputs_sha256" in step || "port_sha256" in step) throw mismatch();
    }
    const dispatched = record.error?.code === "compute_node_unavailable" && record.compute_node !== undefined;
    if (dispatched && (typeof record.compute_node !== "string" || !record.compute_node ||
        (record.interrupted_step === undefined &&
          (!allowsLegacyRecords(item.plan) || item.retainForms || completed[0]?.port_sha256)))) throw mismatch();
    if (record.interrupted_step !== undefined) {
      const step = record.interrupted_step;
      frozenStep(step, completed.length);
      if (!failed || (record.error?.code !== "worker_interrupted" && !dispatched) || step.status !== "interrupted" ||
          completed.length !== record.steps.length || Object.keys(step).length !== 5 ||
          Object.keys(step.operator).length !== 3) throw mismatch();
    }
    // A compatible frozen graph can have both old runs and fresh runs with port digests.
    const legacy = completed.length > 0 && !completed[0].port_sha256;
    if ((legacy && !allowsLegacyRecords(item.plan)) ||
        (completed.length && !legacy && item.plan.run_supported === false) ||
        completed.length < (item.progress?.completed || 0) ||
        (item.job?.completed != null && completed.length !== item.job.completed) ||
        record.resume_from !== item.source?.run ||
        record.reused_steps !== (item.source ? Math.min(item.source.completed, completed.length) : undefined)) {
      throw mismatch();
    }
    if (record.checkpoint !== undefined) {
      // A failed atomic replacement may have logged one step beyond the durable prefix.
      const boundary = record.checkpoint?.completed;
      const previous = record.error?.code === "checkpoint_failed" && boundary === completed.length - 1;
      if (!failed || !checkpointErrors.has(record.error?.code) || !Number.isSafeInteger(boundary) || boundary < 1 ||
          (boundary !== completed.length && !previous) || record.checkpoint.total !== nodes.length ||
          record.checkpoint.remote !== !item.row.local) throw mismatch();
    }
    if (failed) {
      if (record.status !== "failed" || "result" in record || "result_sha256" in record || "file_sha256" in record ||
          typeof record.error?.code !== "string" || !record.error.code || typeof record.error.message !== "string") throw mismatch();
      item.record = record;
      item.completed = completed;
      return;
    }
    const out = await runQuery("analysis.export", {capsule,run,format:"json"});
    if (!current()) return;
    const file = out.files?.["outputs.json"];
    const content = await verifiedContent(file, "application/json");
    const outputs = parseAnalysisResult(content);
    if (!current()) return;
    if (out.status !== "succeeded" || out.capsule_id !== capsule || out.run_id !== run ||
        out.revision !== item.plan.revision || file.sha256 !== out.result_sha256 ||
        !analysisPage.matchingSteps(record, {capsule,run,revision:out.revision,result_sha256:file.sha256,outputs}) ||
        completed.length !== nodes.length) throw mismatch();
    if (!await validFileDigests(record, null, legacy)) throw mismatch();
    if (!current()) return;
    item.legacy = legacy;
    item.sources = item.legacy ? item.plan.graph.outputs : checkedFileOutputs(item.plan);
    item.finals = finalPortNames(record, item.sources);
    if (!item.finals) throw mismatch();
    item.content = content;
    item.record = record;
    item.completed = completed;
  }

  async function read(item, sending = false, cancel = false, route = null) {
    if (!currentRun(item) || item.busy || item.finished) return;
    if (sending ? item.job && !(item.canRetryRemote && item.args?.run === item.job.run_id) : !item.job) return;
    if (cancel && (sending || item !== selected || !item.row.local || !["queued","started"].includes(item.job.state) ||
        !window.confirm(L("取消这条本机任务？已开始的步骤会在结束后停止后续执行。","Cancel this local run after the current step?") +
          "\n" + item.name + " · " + item.job.run_id))) return;
    if (sending && !eligible(item.choice)) {
      const row = state.rootTargets.find(r => analysisPage.locationIdentity(r) === item.choice.identity);
      if (!row || !eligible({...item.choice,row})) {
        item.error = L("执行身份已变化，请刷新队列核对原任务。","Destination changed. Refresh the queue to check the original request.");
        item.retry = false;
        paint(item);
        canvasSyncActions();
        return;
      }
      item.row = item.choice.row = row;
    }
    clearTimeout(item.timer);
    item.error = "";
    item.retry = item.canRetryRemote = false;
    item.busy = true;
    let collecting = false;
    paint(item);
    try {
      const remote = !item.row.local;
      if (item.paused && !sending) {
        const roots = await loadRootTargets();
        if (!currentRun(item)) return;
        if (state.targetsError && signedOut(state.targetsError)) return signOutLocal();
        const aliases = (roots || []).filter(r => r.channel === "https" && canReviewAt(r) &&
          sameAccount(r, item.job.target));
        const matches = route ? aliases.filter(r => analysisPage.locationIdentity(r) === route) : aliases;
        item.routes = aliases.length > 1 ? aliases : null;
        if (!route && item.routes) return;
        if (matches.length !== 1) throw new Error(L("请先核对执行根与账号。","Verify the execution root and account first."));
        item.routes = null;
        item.row = matches[0];
      }
      if (!terminal(item.job) || (remote && !item.job.collected)) {
        const command = cancel ? "cancel" : sending ? (remote ? "delegate" : "submit") : (remote ? "collect" : "status");
        const args = sending ? item.args : {run:item.job.run_id, ...(remote ? targetArgs(item.row) : {})};
        collecting = command === "collect";
        const reply = await runQuery("analysis." + command, args);
        collecting = false;
        if (!currentRun(item) || !checkReply(item, reply, sending)) return;
      }
      if (!item.plan) {
        if (item !== selected && item.job.completed !== undefined) return;
        item.plan = await loadPlan(item.capsule, item.revision, item.graphId);
        if (!currentRun(item)) return;
        if (item.total !== item.plan.graph.nodes.length) throw new Error("Unexpected task length");
      }
      if (!item.record) {
        await fetchResult(item);
        item.finished = true;
      }
    } catch (error) {
      if (!currentRun(item)) return;
      if (signedOut(error)) return signOutLocal();
      item.error = b80ErrorBrief(error);
      item.misses++;
      item.retry = analysisPage.interrupted(error);
      if (sending && item.row.local && item.source && !item.job && error.code === "resume_unavailable") {
        // Local admission rejected the checkpoint before creating a run. Keep the error, not a pending job.
        entries.delete(item);
        item.button.remove();
        item.historical = item.rejected = true;
        item.retry = false;
        item.error = L("断点已失效，未开始续算。请重新查看该胶囊的运行记录。",
          "Checkpoint unavailable. Resume did not start. Reopen the run history for this capsule.");
        renderCount();
        canvasSyncActions();
      } else if (collecting && !item.job.collected && error.code === "not_found") {
        item.paused = item.canRetryRemote = true;
        item.retry = false;
        item.error = L("远端没有这条运行记录。请核对原胶囊和目标，再决定是否按原号重试。",
          "The remote root has no record of this run. Review the original capsule and destination before retrying.");
      }
    } finally {
      item.busy = false;
      if (currentRun(item)) {
        paint(item);
        canvasSyncActions();
        const waiting = !terminal(item.job) || (!item.row.local && !item.job?.collected);
        if (!item.paused && !item.finished && item.job && (waiting || item.retry) && (!item.error || item.retry)) {
          item.timer = setTimeout(() => read(item), Math.min(30000, 1000 * 2 ** Math.min(item.misses,5)));
        }
      }
    }
  }

  function outputImage(name, data) {
    try {
      const svg = staticChart(data);
      const labels = [...svg.querySelectorAll("g > title")].map(node => node.textContent);
      if (!labels.length || !svg.querySelector("g > rect")) return;
      const image = new Image();
      image.alt = name + " · " + labels.join(" · ");
      image.className = "canvas-result-chart";
      const url = URL.createObjectURL(new Blob([data], {type:"image/svg+xml;charset=utf-8"}));
      image.onload = image.onerror = () => URL.revokeObjectURL(url);
      image.src = url;
      return {image, labels};
    } catch {
      return null;
    }
  }

  function displayMean(value) {
    if (!Number.isFinite(value) || Number.isInteger(value)) return esc(resultScalar(value));
    const rounded = Number(value.toPrecision(15));
    return esc(Number.isFinite(rounded) ? rounded : value);
  }

  function groupCaption(item, step, kind) {
    if (kind !== "groups" && kind !== "chart") return "";
    const nodes = item.plan.graph.nodes;
    const node = nodes.find(n => n.id === step.id);
    const source = kind === "groups" ? node : nodes.find(n =>
      node?.inputs.groups === n.id + ".form" || node?.inputs.groups === n.id + ".groups");
    if (!source || !groupingOperator(source.operator)) return "";
    const {group = source.params.column, value} = source.params;
    const metric = L(`${value} 均值 · 按 ${group} 分组`, `Mean of ${value} by ${group}`);
    if (kind === "groups") return metric;
    // Follow this frozen edge even when the graph has several branches or the editor has changed.
    const rows = item.completed.find(s => s.id === source.id)?.outputs.groups;
    if (!Array.isArray(rows) || !rows.length) return metric;
    let low = 0, high = 0;
    for (const row of rows) {
      const mean = groupNumber(row?.mean);
      if (mean === undefined) return metric;
      if (mean < groupNumber(low)) low = row.mean;
      if (mean > groupNumber(high)) high = row.mean;
    }
    const range = low === high ? L("全部为 0", "All zero")
      : L(`${displayMean(low)} 至 ${displayMean(high)}`, `${displayMean(low)} to ${displayMean(high)}`);
    return metric + " · " + L(`独立刻度 ${range}`, `Independent scale ${range}`);
  }

  function showOutput(item, name, source, step, kind, spatial, caption, value, file) {
    if (selected !== item || !currentRun(item)) return;
    const origin = [source, bindingLabel(step.operator)].join(" · ");
    const csv = kind === "csv";
    const download = file && writerFiles.has(kind) && (csv || !item.legacy);
    canvasReviewShell("output", spatial ? spatial.title + " · " + name : name,
      `<p><b>${file ? L("来源","Source") : L("计算日志","Computation log")}</b> · ${esc(origin)}</p>
       ${file && !item.legacy ? `<p>${L("文件字节","File bytes")} · <code id="canvas-file-digest">SHA-256 ${esc(item.record.file_sha256[name])}</code></p>` : ""}
       ${download ? '<div id="canvas-downloads" role="status"></div>' : ""}
       <div id="canvas-output-view" data-no-i18n></div>
       <p><code>${esc(runId(item))}</code></p>`,
      download ? `<button type="button" id="canvas-prepare-output">${L("重新准备","Prepare again")}</button>` : "");
    if (download) prepareWriterOutput(item, name, kind);
    const host = $("#canvas-output-view");
    if (csv) {
      renderCsvPreview(host, value);
    } else if (spatial) {
      renderSpatial(host, spatial, false);
    } else if (kind === "groups") {
      const headers = [L("分组","Group"),L("数量","Count"),L("合计","Sum"),L("均值","Mean")];
      host.innerHTML = `<table><thead><tr>${headers.map(h => `<th>${h}</th>`).join("")}</tr></thead>
        <tbody>${value.map(row => `<tr><td class="${groupKeyClass(row.group)}">${esc(row.group)}</td>${[row.count,row.sum].map(v =>
          `<td>${esc(resultScalar(v))}</td>`).join("")}<td title="${esc(resultScalar(row.mean))}">${displayMean(row.mean)}</td></tr>`).join("")}</tbody></table>`;
    } else if (kind === "chart") {
      const chart = outputImage(name, value);
      if (chart) {
        const {image, labels} = chart;
        if (caption) image.alt = caption + " · " + image.alt;
        const legend = document.createElement("ol");
        legend.className = "canvas-chart-legend";
        legend.setAttribute("aria-label", L("按图中顺序列出的完整分组与均值","Full group names and means in chart order"));
        for (const label of labels) {
          const row = document.createElement("li");
          row.textContent = label;
          legend.append(row);
        }
        host.append(image, legend);
        image.onerror = () => {
          URL.revokeObjectURL(image.src);
          image.remove();
        };
      }
    }
    if (caption && host.childElementCount) {
      const label = document.createElement("p");
      label.className = "canvas-metric";
      label.textContent = caption;
      host.prepend(label);
    }
    const sourceText = document.createElement("pre");
    sourceText.textContent = typeof value === "string" ? value : pretty(value);
    if (!host.childElementCount) host.append(sourceText);
    else {
      const more = document.createElement("details");
      const summary = document.createElement("summary");
      summary.textContent = csv ? L("查看 CSV 原文","View CSV source") :
        kind === "chart" ? L("查看 SVG","View SVG") : L("查看 JSON","View JSON");
      more.append(summary,sourceText);
      host.append(more);
    }
  }

  const outputHint = () => L("摘要 · 查看完整输出","Summary · View full output");

  function previewOutputs(item) {
    const raw = $("#canvas-outputs");
    if (raw) raw.textContent = item.content;
    const files = $("#canvas-output-cards"), log = $("#canvas-log-cards");
    const entries = Object.entries(item.sources).map(([name,source]) => ({name,source,data:item.record.result[name],file:true}));
    for (const step of item.completed) {
      for (const [name,data] of Object.entries(step.outputs)) {
        const source = step.id + "." + name;
        if (!item.finals.has(source)) entries.push({name,source,data,file:false});
      }
    }
    let hasImage = false;
    for (const {name, source, data, file} of entries) {
      const owner = source.split(".")[0];
      const step = item.completed.find(s => s.id === owner);
      const spatial = spatialOutput(step, source, data);
      const chart = tableOperator(step.operator, "chart.bar") && source === step.id + ".svg" && outputImage(name, data);
      const groups = groupingOperator(step.operator) && source === step.id + ".groups" &&
        Array.isArray(data) && data.length && data.every(row => typeof row?.group === "string" &&
          Number.isInteger(row.count) && groupNumber(row.sum) !== undefined && groupNumber(row.mean) !== undefined);
      const csv = file && step.operator.library_id === "operon-seed" && step.operator.operator_id === "operon-seed.to_csv" &&
        source === step.id + ".csv" && typeof data === "string";
      const report = file && tableOperator(step.operator, "report.summary") && source === step.id + ".report";
      const matrix = file && step.operator.library_id === "operon-matrix" && ["1.2.0","1.3.0"].includes(step.operator.library_version) &&
        step.operator.operator_id === "matrix.to_mtx" && typeof data === "string";
      const matrixKind = matrix && "mtx." + source.slice(owner.length + 1);
      const kind = chart ? "chart" : groups ? "groups" : csv ? "csv" : report ? "report" :
        writerFiles.has(matrixKind) ? matrixKind : "value";
      const caption = groupCaption(item, step, kind);
      const card = document.createElement("button");
      card.type = "button";
      if (file) card.dataset.output = name;
      card.dataset.source = source;
      card.title = file ? L("查看输出","View output") + " · " + name + " ← " + source :
        L("查看日志","View log") + " · " + source;
      card.innerHTML = `<span class="canvas-output-label"><b>${esc(name)}</b><small>← ${esc(source)}</small>
        <svg viewBox="0 0 24 24" class="ui-icon" aria-hidden="true"><path d="M14 4h6v6M20 4l-8 8M10 4H4v16h16v-6"/></svg></span>`;
      if (caption) {
        const label = document.createElement("span");
        label.className = "canvas-metric";
        label.dataset.noI18n = "";
        label.textContent = caption;
        card.append(label);
        card.title += " · " + caption;
        if (chart) chart.image.alt = caption + " · " + chart.image.alt;
      }
      if (csv) {
        card.insertAdjacentHTML("beforeend", `<span class="canvas-output-file">result.csv</span>
          <span class="canvas-metric">${L("预览并下载 CSV", "Preview and download CSV")}</span>`);
        card.title = L("预览并下载 CSV","Preview and download CSV") + " · " + name;
      } else if (matrix && writerFiles.has(kind)) {
        const [filename] = writerFiles.get(kind);
        card.insertAdjacentHTML("beforeend", `<span class="canvas-output-file">${filename}</span>
          <span class="canvas-metric">${L("预览并下载", "Preview and download")}</span>`);
      } else if (spatial) {
        hasImage = true;
        renderSpatial(card, spatial, true);
      } else if (chart) {
        hasImage = true;
        card.append(chart.image);
      } else if (groups) {
        const rows = data.slice(0,3);
        card.insertAdjacentHTML("beforeend", `<span class="canvas-output-groups"><span>${L("分组","Group")}</span>
          <span>${L("均值","Mean")}</span>${rows.map(row => `<span class="${groupKeyClass(row.group)}">${esc(row.group)}</span><span title="${esc(resultScalar(row.mean))}">${displayMean(row.mean)}</span>`).join("")}</span>`);
      } else {
        const text = typeof data === "string" ? data : pretty(data);
        const summary = document.createElement("span");
        summary.className = "canvas-output-text";
        summary.textContent = text.slice(0,350);
        card.append(summary);
        const hint = document.createElement("span");
        hint.className = "canvas-output-hint";
        hint.textContent = outputHint();
        card.append(hint);
      }
      card.onclick = () => showOutput(item,name,source,step,kind,spatial,caption,data,file);
      (file ? files : log).append(card);
    }
    if (raw) raw.closest("details").open = item.legacy && !hasImage;
  }

  function renderCount() {
    const active = [...entries].filter(i => !terminal(i.job)).length;
    const queue = $("#canvas-queue");
    const empty = !entries.size && $("#canvas-queue-note").hidden;
    queue.hidden = empty && !selected;
    queue.classList.toggle("record-only", empty && !!selected);
    queue.classList.toggle("has-detail", !!selected);
    $("#canvas-job-count").textContent = L(`${active} 待完成 · 共 ${entries.size} 条`, `${active} pending · ${entries.size} total`);
  }

  function jobLabel(item) {
    if (item.rejected) return L("未受理","Not accepted");
    if (item.record?.error?.code === "worker_interrupted") return L("已中断","Interrupted");
    if (item.paused || item.job?.state === "unconfirmed") return L("待查收","To collect");
    if (stale(item)) return L("待更新","Last known");
    if (item.job || item.record) return L(...jobLabels[item.job?.state ?? recordState(item.record)]);
    return item.error ? L("提交未确认","Unconfirmed") : L("提交中","Submitting");
  }

  function renderRow(item) {
    if (item.historical) return;
    const {button,job} = item, run = job?.run_id || "";
    const id = run ? run.slice(4,12) : item.args.request_id.slice(0,8);
    const place = item.row.local ? L("本机","Local") : item.row.name;
    const step = stale(item) || terminal(job) || !item.progress?.operator ? "" : bindingLabel(item.progress.operator);
    const submitted = item.submitted ?? job?.submitted_ms;
    const date = Number.isSafeInteger(submitted) && submitted > 0 && submitted <= 8640000000000000
      ? new Date(submitted) : null;
    const time = date ? date.toLocaleString(L("zh-CN","en-US")) : "—";
    const capsuleLabel = L("胶囊 ","Capsule ") + item.capsule.slice(4,12);
    const revisionLabel = L("修订 ","Revision ") + item.revision.slice(0,8);
    button.dataset.run = run;
    button.dataset.capsule = item.capsule;
    button.dataset.state = job?.state || "submitting";
    button.setAttribute("aria-pressed",String(selected === item));
    button.title = [item.name, run, item.capsule, time, item.error].filter(Boolean).join(" · ");
    button.innerHTML = `<span class="job-dot"></span><span class="job-summary"><b>${esc(item.name)}</b>
      <small>${esc([id,place,step].filter(Boolean).join(" · "))}${step ? "" :
        `<span class="job-compact"> · ${esc(capsuleLabel)}</span>`}</small></span>
      <span class="job-context">${esc(capsuleLabel)}<small>${esc(revisionLabel)}</small></span>
      <time class="job-time"${date ? ` datetime="${date.toISOString()}"` : ""}>${esc(time)}</time>
      <span class="job-status">${esc(jobLabel(item))}<small>${stepsDone(item) ?? "—"} / ${item.total}</small></span>`;
  }

  function stepPorts(item, step) {
    if (!step.port_sha256) return "";
    return Object.entries(step.port_sha256).map(([port, sha]) => {
      const final = item.finals?.get(step.id + "." + port);
      const kept = Object.hasOwn(step.outputs, port);
      const status = final ? `<button type="button" data-file="${esc(final)}">${L("查看结果","View result")} · ${esc(final)}</button>` :
        kept ? L("已保留","Retained") : L("实值未保留","Value not retained");
      return `<div class="step-port" data-port="${esc(port)}" data-retained="${kept || !!final}">
        <b>${esc(port)}</b> · ${status}<code>SHA-256 ${esc(sha)}</code></div>`;
    }).join("");
  }

  function paint(item) {
    renderRow(item);
    renderCount();
    if (item !== selected) return;
    const card = $("#canvas-receipt");
    const {job,record,progress:p,total,completed} = item;
    const done = stepsDone(item);
    const success = record?.status === "succeeded";
    const files = success ? (item.legacy ? Object.keys(item.sources).length : item.finals.size) : 0;
    const runnable = item.finished && item.plan && item.plan.run_supported !== false && checkedFileOutputs(item.plan);
    const label = job?.state === "succeeded" && !record ? L("正在核验结果","Verifying result") : jobLabel(item);
    const location = [runTargetLabel(item.row),job?.compute_node || record?.compute_node].filter(Boolean).join(" · ");
    const interrupted = record?.interrupted_step;
    const failure = interrupted || record?.steps.find(step => step.status === "failed");
    const reason = item.error || (record?.error ? [failure?.id, record.error.code, record.error.message].filter(Boolean).join(" · ") : job?.reason);
    card.dataset.capsule = item.capsule;
    card.dataset.run = runId(item) || "";
    card.dataset.state = item.rejected ? "rejected" :
      !record && job?.state === "succeeded" ? "verifying" : job?.state ?? recordState(record) ?? "submitting";
    card.innerHTML = `<div class="canvas-run-head"><strong>${esc(label)}</strong>
      <span>${esc(location)}</span><progress id="canvas-progress" max="${total}" ${done === null ? "" : `value="${done}"`}></progress>
      <b>${done ?? "—"} / ${total}</b><span>${esc(stale(item) && done !== null ? L("上次已知","Last known") :
        terminal(job) || stale(item) || !p?.operator ? "" : bindingLabel(p.operator))}</span>
      ${item.row.local && ["queued","started"].includes(job?.state) ?
        `<button type="button" id="canvas-cancel-job" ${item.busy ? "disabled":""}>${L("取消运行","Cancel run")}</button>` : ""}
      ${runnable && record?.checkpoint ?
        `<button id="canvas-resume" type="button">${L("断点续算","Resume")}</button>` : ""}
      ${runnable ? `<button id="canvas-rerun" type="button">${record?.checkpoint ?
        L("从头复算","Run from start") : L("复算","Recompute")}</button>` :
        !item.finished && !item.rejected && (job || item.error) ? `<button class="ghost" id="canvas-refresh" type="button" ${item.busy ? "disabled":""}>
        ${item.paused ? L("继续查收","Collect") : job ? L("刷新回执","Refresh") : L("按原请求号重试","Retry with same ID")}</button>` : ""}
      ${success ? `<button type="button" id="canvas-export">${L("下载胶囊和计算日志","Download capsule and log")}</button>
        <button type="button" id="canvas-trace-run">${L("追溯运行差异","Trace run differences")}</button>
        <button type="button" id="canvas-compare-record">${L("核对原记录","Compare record")}</button>` : ""}
      ${item.canRetryRemote ? `<button type="button" id="canvas-retry-remote">${L("核对原号重试","Review retry")}</button>` : ""}
      <button type="button" id="canvas-close-job" aria-label="${L("关闭详情","Close details")}">×</button></div>
      <div class="canvas-run-id"><code>${esc(runId(item) || item.args.request_id)}</code> · <code>${esc(item.capsule)}</code></div>
      <div id="canvas-run-retention" class="canvas-run-id" data-audit="${item.retainForms}">${item.retainForms ?
        L("审计 · 保留每步 Form 和其他输出","Audit · Keep every step’s Forms and other outputs") :
        record?.steps[0]?.status === "succeeded" && !record.steps[0].port_sha256 ?
          L("历史记录 · 已保留逐步输出","Historical record · Step outputs retained") :
          L("普通运行 · 保留写出文件、日志和端口校验值","Normal run · Keep writer files, log entries and port digests")}</div>
      ${item.source ? `<div id="canvas-run-source" class="canvas-run-id">${L("续算来源","Source run")} · <code>${esc(item.source.run)}</code>
        · ${item.rejected ? L("未复用","Nothing reused") : record ? L(`已复用 ${record.reused_steps} 步`, `Reused ${record.reused_steps} steps`) :
          L(`计划复用 ${item.source.completed} 步`, `Planned reuse: ${item.source.completed} steps`)}</div>` : ""}
      ${reason ? `<p class="error-text">${esc(reason)}</p>` : ""}
      ${interrupted ? `<details id="canvas-interrupted-step">
        <summary>${L("中断步骤","Interrupted step")} · ${esc(interrupted.id)} · ${esc(bindingLabel(interrupted.operator))}</summary>
        <p>${L("此步骤未完成，不计入断点。","This step did not finish and is excluded from the checkpoint.")}</p>
        <pre>${esc(pretty(interrupted))}</pre></details>` : ""}
      ${job ? jsonDetail(L("运行回执","Run receipt"),job) : ""}
      ${record ? `<div class="canvas-run-body">
         <div id="canvas-steps"><b>${L("逐步输出","Step outputs")}</b>
         ${completed.map((step,i) => `<details data-step="${esc(step.id)}" data-reused="${i < (record.reused_steps ?? 0)}"><summary>${esc(step.id)} · ${esc(step.operator.operator_id)}
            ${item.source ? `<small>${i < record.reused_steps ? L("已复用","Reused") : L("本次执行","Executed now")}</small>` : ""}
            <small>${esc(libraryLabel(step.operator))}</small></summary>${stepPorts(item,step)}
            <pre ${Object.keys(step.outputs).length ? "" : "hidden"} data-no-i18n>${esc(pretty(step.outputs))}</pre></details>`).join("")}</div>
         <div class="canvas-record">
          ${files ? `<div id="canvas-final-outputs"><b>${item.legacy ? L("历史输出","Historical outputs") : L("结果文件","Result files")} · ${files}</b>
            <div id="canvas-output-cards" data-no-i18n></div>
            <details><summary>${L("查看全部结果 · JSON", "All results · JSON")}</summary><pre id="canvas-outputs" data-no-i18n></pre></details></div>`
            : success ? `<p>${L("没有写出器。此次运行已完成，未生成结果文件。","No writer. The run completed without result files.")}</p>` : ""}
          <b>${L("计算日志","Computation log")}</b>
          <div id="canvas-log-cards" data-no-i18n></div>
          <details><summary>${L("查看 JSON 计算日志","View JSON computation log")}</summary>
            <pre id="canvas-log-json" data-no-i18n></pre></details>
         </div>
       </div>` : ""}`;
    if (record) displayRunLog($("#canvas-log-json"), record);
    if (success) {
      previewOutputs(item);
      for (const button of card.querySelectorAll("#canvas-steps [data-file]")) {
        button.onclick = () => [...card.querySelectorAll("#canvas-output-cards [data-output]")]
          .find(output => output.dataset.output === button.dataset.file)?.click();
      }
      $("#canvas-export").onclick = () => exportRun(item);
      $("#canvas-compare-record").onclick = () => compareRun(item);
      $("#canvas-trace-run").onclick = () => traceRun(item);
    }
    $("#canvas-close-job").onclick = () => {
      clearSelection();
      (item.button?.isConnected ? item.button : $("#canvas-open-capsule")).focus();
    };
    if ($("#canvas-cancel-job")) $("#canvas-cancel-job").onclick = () => read(item,false,true);
    const refresh = $("#canvas-refresh");
    if (refresh && item.paused && item.routes && !item.busy) {
      const routes = document.createElement("select");
      routes.id = "canvas-collect-route";
      const label = L("选择原计算根和账号的已验证地址", "Choose a verified address for this root and account");
      routes.setAttribute("aria-label", label);
      routes.add(new Option(label, ""));
      const identities = item.routes.map(row => analysisPage.locationIdentity(row));
      for (const row of item.routes) routes.add(new Option(runTargetLabel(row), row.name));
      refresh.before(routes);
      refresh.disabled = true;
      routes.onchange = () => { refresh.disabled = !routes.value; };
      refresh.onclick = () => read(item, false, false, identities[routes.selectedIndex - 1]);
    } else if (refresh) refresh.onclick = () => read(item,!job);
    if ($("#canvas-resume")) $("#canvas-resume").onclick = () =>
      canvasOperation(current => open(current, item.capsule, item.revision, item, false, true));
    const again = $("#canvas-rerun") || $("#canvas-retry-remote");
    if (again) again.onclick = () =>
      canvasOperation(current => open(current, item.capsule, item.revision, item));
  }

  function localize() {
    for (const hint of document.querySelectorAll("#canvas-receipt .canvas-output-hint")) hint.textContent = outputHint();
  }

  return {open, close, reset, clearSelection, review, pending, restore, browse, dropCapsule, localize};
})();

async function openCanvas() {
  await refreshCanvasGraphPool();
  $("#canvas-saved-search").focus();
}

function canvasNodeHeight(node) {
  const spec = canvasSpec(node);
  const extra = ports => Math.max(0, Object.keys(ports || {}).length - 2);
  return 130 + 18 * (extra(spec?.inputs) + extra(spec?.outputs));
}

function canvasAutoLayout(remember = true) {
  if (!canvasState.nodes.length) return canvasStatus("请先添加节点再进行自动布局", "Add a node before auto-layout");
  if (remember) canvasPushHistory();
  const incoming = new Map(canvasState.nodes.map((node) => [node.key, []]));
  for (const edge of canvasState.edges) {
    if (incoming.has(edge.to) && incoming.has(edge.from)) incoming.get(edge.to).push(edge.from);
  }
  const depth = new Map();
  const visit = (key, stack) => {
    if (depth.has(key)) return depth.get(key);
    if (stack.has(key)) return 0;
    stack.add(key);
    const parents = incoming.get(key) || [];
    const value = parents.length ? Math.max(...parents.map((parent) => visit(parent, stack))) + 1 : 0;
    stack.delete(key);
    depth.set(key, value);
    return value;
  };
  for (const node of canvasState.nodes) visit(node.key, new Set());
  // Keep late-bound raw inputs close to their first consumer, after the analysis branch.
  for (const node of canvasState.nodes.filter(n => n.raw)) {
    const targets = canvasState.edges.filter(e => e.from === node.key && depth.has(e.to));
    if (targets.length) depth.set(node.key, Math.max(0, Math.min(...targets.map(e => depth.get(e.to))) - 1));
  }
  const layers = new Map();
  for (const node of canvasState.nodes) {
    const level = depth.get(node.key) || 0;
    const row = layers.get(level) || [];
    row.push(node);
    layers.set(level, row);
  }
  for (const [level, row] of layers) {
    row.sort((a,b) => Number(!!a.raw) - Number(!!b.raw));
    let top = 50;
    row.forEach((node, index) => {
      node.x = 60 + level * 270;
      node.y = top;
      top += canvasNodeHeight(node) + 40;
    });
  }
  canvasFitView();
  renderCanvasInspector();
  canvasStatus("已按依赖深度自动布局并适配视图", "Auto-laid out and fitted the view");
}

function canvasClampZoom(value) {
  return Math.min(1.6, Math.max(0.2, value));
}

function canvasZoomAround(factor, clientX, clientY) {
  const metrics = canvasViewportMetrics();
  if (!metrics) return;
  const view = canvasState.view;
  // Toolbar buttons have no pointer position: zoom around the part of the
  // workspace the user can actually see (not the centre of a scrolled card).
  // Convert those viewport pixels into unscaled canvas coordinates first.
  const viewportWidth = window.innerWidth || document.documentElement.clientWidth || metrics.left + metrics.width * metrics.scaleX;
  const viewportHeight = window.innerHeight || document.documentElement.clientHeight || metrics.top + metrics.height * metrics.scaleY;
  const visibleLeft = Math.max(metrics.left, 0);
  const visibleRight = Math.min(metrics.left + metrics.width * metrics.scaleX, viewportWidth);
  const visibleTop = Math.max(metrics.top, 0);
  const visibleBottom = Math.min(metrics.top + metrics.height * metrics.scaleY, viewportHeight);
  const hasVisibleArea = visibleRight > visibleLeft && visibleBottom > visibleTop;
  const px = clientX === undefined
    ? (hasVisibleArea ? (visibleLeft + visibleRight) / 2 - metrics.left : (metrics.width * metrics.scaleX) / 2) / metrics.scaleX
    : (clientX - metrics.left) / metrics.scaleX;
  const py = clientY === undefined
    ? (hasVisibleArea ? (visibleTop + visibleBottom) / 2 - metrics.top : (metrics.height * metrics.scaleY) / 2) / metrics.scaleY
    : (clientY - metrics.top) / metrics.scaleY;
  const next = canvasClampZoom(view.zoom * factor);
  const ratio = next / view.zoom;
  view.x = px - (px - view.x) * ratio;
  view.y = py - (py - view.y) * ratio;
  view.zoom = next;
  renderCanvas();
}

function canvasFitView() {
  const metrics = canvasViewportMetrics();
  if (!metrics || !metrics.width || !metrics.height) return;
  const nodes = canvasState.nodes;
  const view = canvasState.view;
  if (!nodes.length) {
    view.x = 0;
    view.y = 0;
    view.zoom = 1;
    renderCanvas();
    return;
  }
  const minX = Math.min(...nodes.map((node) => node.x));
  const minY = Math.min(...nodes.map((node) => node.y));
  const maxX = Math.max(...nodes.map((node) => node.x + 232));
  const maxY = Math.max(...nodes.map((node) => node.y + canvasNodeHeight(node)));
  const padding = 64;
  const width = Math.max(1, maxX - minX);
  const height = Math.max(1, maxY - minY);
  const zoom = canvasClampZoom(Math.min((metrics.width - padding * 2) / width, (metrics.height - padding * 2) / height, 1));
  view.zoom = zoom;
  view.x = (metrics.width - width * zoom) / 2 - minX * zoom;
  view.y = (metrics.height - height * zoom) / 2 - minY * zoom;
  renderCanvas();
}

function canvasClear() {
  if (canvasState.nodes.length || canvasState.edges.length) canvasPushHistory();
  canvasState.reads.clear();
  canvasState.values = new WeakMap();
  canvasState.filenames = new WeakMap();
  canvasState.checked = canvasState.conflict = canvasState.capsule = null;
  canvasState.nodes = [];
  canvasState.edges = [];
  canvasState.seq = 1;
  canvasState.selected = null;
  canvasState.link = null;
  canvasResult("");
  canvasStatus("画布已清空", "Canvas cleared");
  renderCanvas();
  renderCanvasInspector();
}


// -- bilingual shell -------------------------------------------------
const I18N_ZH = {"Historical graphs": "历史图", "View revision": "查看修订", "Profile": "个人", "Personal data": "个人数据", "Manage your own account information and password.": "管理个人账户信息和密码。", "Change password": "修改密码", "Username": "用户名", "Current password": "当前密码（初始密码）", "New password": "新密码", "Confirm new password": "确认新密码", "Password changed. Please sign in again with the new password.": "密码已修改，请使用新密码重新登录。", "Sign out": "退出", "Sign in": "登录", "Account": "账号", "Password": "密码", "Overview": "总览", "Commands": "命令", "Modules": "模块", "Plans": "计划", "Operators": "算子", "Libraries": "库", "Accounts": "账户", "Tokens": "令牌", "Root": "根", "Canvas": "画布", "Graphs": "图", "Capsules": "胶囊", "Assets": "资产", "Receipts": "回执", "Run command": "运行命令", "Declarative": "声明式", "ui/1 pages installed with modules. Actions that need a ticket stay in the CLI until a ticket field is provisioned.": "随模块安装的 ui/1 页面。需要票据的动作目前只在 CLI 中使用，直到票据字段可用。", "Refresh": "刷新", "plan": "计划", "bytes": "字节", "actions": "动作", "size": "大小", "file": "文件", "kind": "类型", "digest": "摘要", "Library": "库", "No library": "无库", "Build": "构建", "name": "名称", "version": "版本", "protocol": "协议", "path": "路径", "capabilities": "能力", "Uninstall": "卸载", "account": "账号", "role": "角色", "status": "状态", "created": "创建时间", "agent": "代理", "admin": "管理员", "Create": "创建", "MCP tokens": "MCP 令牌", "show revoked": "显示已撤销", "key": "密钥", "expires": "过期时间", "state": "状态", "Issue": "签发", "Refresh status": "刷新状态", "verify chain": "校验链", "Audit": "审计", "seq": "序号", "action": "操作", "actor": "执行者", "Graph": "图", "Save revision": "保存版本", "Open saved": "打开已保存", "Undo": "撤销", "Redo": "重做", "Auto layout": "自动布局", "Clear": "清空", "Drag an operator from the palette, or click it.": "从左侧拖入算子，或单击添加。", "Select a node to edit its parameters.": "选中节点后可编辑参数。", "No graph": "无图", "Build capsule": "构建胶囊", "capsule": "胶囊", "graph": "图", "steps": "步骤", "Library assets": "库资产", "Deploy an installed library's asset plan into this root's store.": "把已安装库的资产计划部署到本根的资产仓库。", "Version": "版本", "Mode": "模式", "auto": "自动", "link": "链接", "copy": "复制", "Store": "仓库", "Budget bytes": "预算字节", "Max bytes/asset": "单项最大字节", "dry run": "试运行", "Deploy assets": "部署资产", "Fetched files": "已获取文件", "Read a fetch loop's durable state and check downloaded files offline.": "读取抓取循环的持久状态，并离线校验已下载文件。", "Fetch dir": "抓取目录", "Fetch status": "抓取状态", "Verify files": "校验文件", "id": "ID", "command": "命令", "Installed libraries": "已安装的库", "Install": "安装", "Choose file": "选择文件", "No operator library installed.": "尚未安装算子库。", "Language": "语言", "connected": "已连接", "disconnected": "未连接", "unreachable": "无法连接", "no rows": "暂无数据", "no data": "暂无数据", "this module ships no declarative page": "该模块没有声明式页面", "No declarative module pages are installed.": "尚未安装声明式模块页面。", "No operator matches.": "没有匹配的算子。", "This command takes no arguments.": "该命令没有参数。", "No plans yet. Upload one from Graphs (Save revision) or POST /api/plans.": "暂无计划。请在“图”页保存版本，或调用 POST /api/plans。", "No accounts.": "暂无账户。", "No MCP tokens issued.": "尚未签发 MCP 令牌。", "No library installed": "未安装算子库", "no library installed": "未安装算子库", "install a library first": "请先安装算子库", "This library has no operators.": "该库没有算子。", "no saved graph yet — save one first": "尚未保存图，请先保存。", "Revision": "修订", "Updated": "更新时间", "Capsule": "胶囊", "Steps": "步骤", "Protocol": "协议", "Digest": "摘要", "Verify": "校验", "Delete": "删除", "Delete this graph?": "确定删除该图吗？", "Delete this capsule?": "确定删除该胶囊吗？", "List": "列表", "list": "列表", "Declarative ui/1 pages installed with modules. Actions that need a ticket prompt for an administrator password.": "随模块安装的声明式 ui/1 页面；需要票据的动作会在执行时提示输入管理员密码。", "Install an operator library package (.whl) from a file path, or uninstall an installed version.": "从文件路径安装算子库包（.whl），或卸载已安装的版本。", "Install operator library package": "安装算子库包", "Drag or click": "拖拽或单击", "Fit": "适配", "Add operator": "添加算子", "Advanced: edit all parameters as JSON": "高级模式：以 JSON 编辑全部参数", "Copy config": "复制配置", "Copied": "已复制", "Copy failed; select the configuration text manually": "复制失败，请手动选择并复制配置文本", "MCP client configuration": "MCP 客户端配置", "Copy this configuration into your MCP client. The configuration contains the new token and is shown only this time.": "把下方配置复制到 MCP 客户端即可。配置包含新令牌，只显示这一次。", "Zoom in": "放大", "Zoom out": "缩小", "Fit view": "适配画布", "System": "跟随系统", "Light": "浅色", "Dark": "深色", "Theme": "主题", "Readers": "读取器", "No reader matches.": "没有匹配的读取器。", "Remotes": "远端", "Add remote": "添加远端", "SSH host": "SSH 主机", "SSH user": "SSH 用户", "Identity": "身份文件", "Target": "目标地址", "Exec (loopback)": "执行命令（loopback）", "Capsule asset plan": "胶囊提取资产计划", "Extract an asset plan from an installed capsule's declared requirements.": "从已安装胶囊声明的需求中提取资产计划。", "Extract asset plan": "提取资产计划", "Operator library asset plan": "算子库合并资产计划", "Choose an installed library and merge asset plans for selected operators.": "选择已安装的算子库并合并所选算子的资产计划。", "Operator filter": "算子筛选", "Select visible": "全选可见", "Clear selection": "清空选择", "Merge asset plan": "合并资产计划", "Deploy library asset plan": "部署算子库资产计划", "Operon 1.0.2": "Operon 1.0.2", "connecting…": "正在连接…", "package": "包", "This root": "本根", "sdk": "SDK", "Bundled operator library packages": "随安装包附带的算子库包", "Install an operator library package from file": "从文件安装算子库包", "Installed libraries on this root": "本根已安装的库", "Saved graph": "已保存的图", "Match roots": "匹配根", "Build capsules": "打包胶囊", "Build on": "打包目标", "Local capsules": "本地胶囊", "Run a capsule": "运行胶囊", "Pick capsule": "选择胶囊", "Choose root / node": "选择根 / 节点", "Run": "运行", "No capsule available": "没有可用胶囊", "Run on": "运行目标", "Best available root": "最佳可用根", "Compute node": "计算节点", "Auto — best node": "自动 — 最佳节点", "Run capsule": "运行胶囊", "Name": "名称", "Channel": "通道", "channel": "通道", "target": "目标", "root id": "根 ID", "last connected": "上次连接", "Pick operators": "选择算子", "Generate asset plan": "生成资产计划", "Deploy to root": "部署到根", "Choose a library and the operators you need, generate an asset plan, then deploy that plan to a root. No dry runs and no extra modes.": "选择算子库和需要的算子，生成资产计划，再将计划部署到根。不需要干运行或额外模式。", "Deploy the plan to a root": "将计划部署到根", "Deploy to": "部署目标", "Deploy plan": "部署计划"};
Object.assign(I18N_ZH, {"Follow asset plans, capsule builds and capsule runs submitted from this root. Administrators see every account; other accounts see their own submissions.": "跟踪本根提交的资产计划、胶囊打包和胶囊运行。管理员可查看全部账户，其他账户只看到自己的提交。", "All accounts": "全部账户", "submitted": "提交时间", "task": "任务", "finished": "完成时间", "Receipts ledger": "回执记录", "Command receipts": "命令回执", "No background tasks yet.": "暂无后台任务。"});
Object.assign(I18N_ZH, {"Manage accounts": "管理账户", "Endpoint: ·": "端点：·", "Undo (Ctrl+Z)": "撤销（Ctrl+Z）", "Redo (Ctrl+Shift+Z)": "重做（Ctrl+Shift+Z）", "Lay out nodes by dependency": "按依赖关系自动布局节点", "saved graph pool": "已保存的图库", "Build flow": "构建流程", "Run flow": "运行流程", "Remote connections and signed-in accounts": "远端连接与已登录账户", "Current identity": "当前身份", "Manage your account, preferences, and MCP access in one place.": "集中管理你的账户、偏好设置与 MCP 访问。", "Preferences": "偏好设置", "Saved in this browser only.": "仅保存在此浏览器中。", "Issue a scoped token for an MCP client. Choose permanent access only when the client should keep working without re-issuing a key.": "为 MCP 客户端签发限定范围的令牌。仅当客户端需要在不重新签发密钥的情况下持续工作时，才选择永久有效。", "Expiry": "有效期", "7 days": "7 天", "30 days": "30 天", "90 days": "90 天", "1 year": "1 年", "Permanent (never)": "永久（不过期）", "MCP service": "MCP 服务", "Select an active token in the list with": "在列表中选择一个有效令牌，点击", "Use for MCP": "用于 MCP", ". The built-in MCP endpoint then accepts that token (Bearer).": "。内置 MCP 端点随后即可接受该令牌（Bearer）。", "Endpoint:": "端点：", "Disable MCP service": "停用 MCP 服务", "0 nodes": "0 个节点", "0 edges": "0 条连接"});
const I18N_PLACEHOLDERS = {"remote root": "远端根目录", "Current password": "当前密码（初始密码）", "New password": "新密码", "Confirm new password": "确认新密码", "filter catalog": "筛选命令", "version (empty = all)": "版本（空 = 全部）", "one-shot ticket": "一次性票据", "account name": "账号名", "one-shot ticket for account.create": "account.create 的一次性票据", "scope (e.g. root.read)": "范围（如 root.read）", "expires (7d or ISO date)": "有效期（7d 或 ISO 日期）", "Search operators": "搜索算子", "Select a graph, or paste a graph/1 document here.": "选择图，或粘贴 graph/1 文档。", "latest": "最新", "default": "默认", "unlimited": "不限", "account": "账号", "name": "名称", "data/asset-files": "data/asset-files", "D:\\path\\to\\library.whl": "算子库包完整路径（.whl）", "Search readers and operators": "搜索读取器或算子", "filter operators": "筛选算子", "peer": "对端名称", "Environment lock file (optional)": "环境锁文件（可选）", "host": "主机", "user": "用户", "path": "路径", "local command": "本地命令"};
/* build80 v3 — English translations for the Chinese-primary Studio chrome. */
const I18N_EN = {
  "资源与管理": "Resources and management",
  "计算图": "Compute graphs",
  "资产库": "Asset library",
  "计算胶囊": "Compute capsules",
  "运行回执": "Run receipts",
  "执行位置": "Execution locations",
  "账户与连接": "Account and connections",
  "管理账户": "Manage accounts",
  "从算子库或胶囊提取资产计划，也可以上传已有计划。保存后可核验本根已安装的文件。": "Extract an asset plan from a library or capsule, or upload an existing plan. Once saved, check the files installed on this root.",
  "选择已安装的算子库，勾选需要的算子。提取时只保存计划。": "Choose an installed library and select its operators. Extraction saves the plan without deploying it.",
  "提取后可下载胶囊中的计划原件。编辑和部署使用本根的副本。": "Extract to download the original plan from the capsule. Edit and deploy the copy on this root.",
  "“清单完整”表示已列出全部资源。打开计划，核验本根已安装的资产。": "“All entries listed” means the plan names every resource. Open the plan to verify the assets installed on this root.",
  "上传 JSON 文件即可创建自己的计划。更新已有计划需要原作者、所有者或管理员权限，作者和计划编号保持不变。": "Upload a JSON file to create a plan under your account. Only the original author, root owner or an administrator can update it. The author and plan ID stay the same.",
  "下载记录与文件核验": "Download history and file checks",
  "选择算子库版本，查看下载记录或离线核对目录中的文件。已部署的资产可在上方已保存的计划中核验。": "Choose a library version to view its download history or check files offline. To check installed assets, open a saved plan above.",
  "算子库与版本": "Library and version",
  "下载目录": "Download folder",
  "查看下载记录": "View download history",
  "核验全部文件": "Verify all files",
  "查看原始报告（JSON）": "View original report (JSON)",
  "逐件核验明细": "File verification details",
  "按文件名或资源编号筛选": "Filter by file name or resource ID",
  "仅显示未核实的文件": "Show unverified files only",
  "显示更多文件": "Show more files",
  "运行次数": "Runs", "步骤": "Steps",
  "CSV 分组分析": "CSV analysis","计算位置": "Compute locations", "上一级": "Parent folder", "上一页": "Previous", "上段": "Dependencies", "下一页": "Next", "下段": "Resources", "从上方选择一个算子库查看算子；若列表为空，请先安装算子库。": "Choose an operator library above to view its operators. If the list is empty, install an operator library first.", "从算子库提取资产计划": "Extract asset plan from library", "从胶囊提取资产计划": "Extract asset plan from capsule", "从这里开始": "Start here", "任务与实时步骤": "Tasks and live steps", "使用此路径": "Use this path", "依赖": "Dependencies", "保存并部署": "Save and deploy", "保存计划": "Save plan", "修订": "Revision", "全部可见账户": "All visible accounts", "全部回执 →": "All receipts →", "全部版本": "All versions", "关闭": "Close", "关闭编辑": "Close editor", "创建时间": "Created", "刷新列表": "Refresh list", "刷新图列表": "Refresh graph list", "刷新记录": "Refresh records", "取消": "Cancel", "确认": "Confirm", "可见性": "Visibility", "名称 / 图 ID": "Name / Graph ID", "后台任务": "Background tasks", "命令": "Commands", "命令回执": "Command receipts", "回执": "Receipts", "图池 · 普通账户仅本人；本根所有者/管理员可见全部账户": "Graph pool · ordinary accounts see their own only; this root's owners/admins see all accounts", "在统一命令目录中查找操作": "Find operations in the unified command catalog", "可按名称搜索或按算子库版本筛选。点击查看按钮可核对该算子所需的资产，资源来源可在下方编辑。": "Search by name or filter by library version. Select View to inspect the assets for each operator. Edit sources in the resources section below.", "已保存的图": "Saved graphs", "已保存的资产计划": "Saved asset plans", "已签发的回执": "Issued receipts", "关闭详情": "Close details", "当前账户可见": "visible to this account", "总览": "Overview", "所有者": "Owner", "所有者 / 执行端": "Owner / executor", "所有者 / 权限": "Owner / permissions", "打包与运行胶囊": "Build and run capsules", "打开路径": "Open path", "执行记录": "Execution records", "把工作交给另一台机器": "Hand work to another machine", "折叠依赖": "Collapse dependencies", "折叠清单": "Collapse list", "按本根算子库提取": "Extract from this root's libraries", "按本根胶囊提取": "Extract from this root's capsules", "按编号载入": "Load by ID", "按计划编号载入": "Load by plan ID", "提交时间": "Submitted", "搜索依赖": "Search dependencies", "搜索算子": "Search operators", "操作": "Actions", "文件 / 文件夹条目": "File / folder entries", "时间": "Time", "最近任务": "Recent tasks", "最近运行": "Last run", "本根": "This root", "构建图": "Build a graph", "查看根": "View root", "根": "Root", "模块": "Modules", "正在读取…": "Loading…", "正在读取已保存的图…": "Loading saved graphs…", "正在读取已安装算子库…": "Loading installed libraries…", "正在读取本根胶囊…": "Loading this root's capsules…", "步骤 / 未解析资源": "Steps / unresolved resources", "每页": "Per page", "清空选择": "Clear selection", "点击一行查看结构化详情": "Click a row to view structured details", "版本": "Version", "状态": "Status", "画布": "Canvas", "第 0 / 0 页": "Page 0 / 0", "筛选算子": "Filter operators", "筛选结果全选": "Select all filtered", "简体中文": "Simplified Chinese", "算子": "Operators", "算子库": "Operator libraries", "类型": "Type", "继续工作": "Continue working", "胶囊": "Capsules", "节点 / 连接": "Nodes / edges", "计划文件（.json）": "Plan file (.json)", "计划编辑": "Plan editor", "让计算在正确的位置发生。这里是当前根的状态、入口和最近活动。": "Let computation happen in the right place. Here is the current root's status, entry points, and recent activity.", "账户": "Accounts", "资产": "Assets", "资产工作台": "Asset workbench", "资源": "Resources", "运行命令": "Run commands", "这里显示当前账户可见的执行记录。普通账户只看到自己的任务与回执；本根所有者/管理员可查看本根全部账户的记录。打开任务即可查看实际执行到哪一步。": "This page shows execution records visible to the current account. Ordinary accounts only see their own tasks and receipts; this root's owners/admins can view records for all accounts on this root. Open a task to see how far execution actually got.", "远端": "Remotes", "连接算子，保存可复用的计算图": "Connect operators to save reusable computation graphs", "选择已有实体资源": "Choose an existing resource", "＋ 添加资源条目": "＋ Add resource entry", "回执类型": "Receipt type", "搜索已保存的图": "Search saved graphs", "胶囊列表筛选": "Capsule list filters", "按标识、名称或类别筛选": "Filter by ID, name, or category", "搜索依赖名称、库名或标题": "Search dependency names, library names, or titles", "搜索图名、图 ID、所有者": "Search graph name, graph ID, or owner", "筛选算子名称或标题": "Filter operator names or titles", "输入计划编号": "Enter plan ID", "查询与执行只表示命令类别（只读查询或会改变状态的执行），不是安全等级；危险操作仍需相应权限和一次性票据。": "Query and invoke only indicate whether a command reads or changes state; they are not security levels. Dangerous operations still require the appropriate permission and a one-time ticket.", "03 · 按本根查询计划": "03 · Query plans on this root", "连接远端根": "Connect remote root", "选择匹配的根，查看实时进度": "Choose a matching root and view live progress", "每条资源右侧的“编辑”可在下载源与本根已有路径之间切换；链接可手填本机绝对路径。保存仍以服务端的路径校验与权限检查为准。": "The “Edit” button beside each resource switches between a download source and a path already on this root; a link may be a manually entered absolute path on this machine. Saving remains subject to server-side path validation and permission checks.", "上传资产计划到本根": "Upload asset plan to this root", "上传计划到本根": "Upload plan to this root", "普通用户": "Standard user", "管理员": "Administrator"};
Object.assign(I18N_ZH, {
  "Access": "权限",
  "Scope": "权限范围",
  "CSV analysis assistant": "CSV 分析助手",
  "Graph drafting assistant": "计算图起草助手",
  "Can discover operators, create new graphs, inspect revisions by ID, build capsules from supplied inputs and preview them. Cannot edit existing graphs, run jobs or read results.": "可检索算子、新建计算图、按修订号查看和检查图，使用提供的输入打包并预览胶囊。不能修改已有图、运行任务或读取结果。",
  "Read-only results assistant": "只读结果助手",
  "Can search this account’s entire analysis history, read results and export them. Cannot run analyses or use remote or admin tools.": "可查询此账户的全部分析历史，读取并导出结果。不能运行分析，也不能使用远程或管理工具。",
  "Custom scope": "自定义权限",
  "Enable this token for MCP": "启用此令牌作为 MCP 服务令牌",
  "Allows CSV grouping in this workspace and access to this account’s analysis history, results and exports. No remote or admin tools. Use a dedicated account for separate history.": "允许在当前工作空间按组统计 CSV，查看此账户的分析历史、读取和导出结果。不能使用远程或管理工具。若需隔离历史，请使用专用账户。",
  "Compute locations": "计算位置",
  "Create graphs, build capsules and view results in this workspace.": "在当前工作空间编图、构建胶囊和查看结果。",
  "Choose where to run and track progress": "选择计算位置并查看进度",
  "Manage connections and check compute access": "管理连接并检查计算授权",
  "Choose compute location": "选择计算位置",
  "Choose a capsule to check which signed-in locations can run it. Nothing is sent until you confirm.": "选择胶囊后，将核对哪些已登录的计算位置可以运行它。确认前不会发送胶囊。",
  "Sign in with your account on the computing root. Choose where to run on the Capsules page.": "请使用计算根的账号登录。在胶囊页选择运行位置。",
  "Enter an HTTPS host and optional port. Studio verifies the destination before asking you to sign in.": "请填写 HTTPS 主机名和可选端口。验证目标根后，再登录该根的 Operon 账户。",
  "Refresh files": "刷新文件", "Folder": "文件夹",
  "Folders and CSV files": "文件夹与 CSV 文件", "Up one folder": "上一级", "Check CSV": "核验 CSV",
  "Add a shared location": "添加共享位置",
  "To create the owner account for this root, run these commands on the machine hosting the workspace. The owner can also manage libraries and assets.": "请在运行此工作空间服务的机器上依次执行以下命令，创建本根的所有者账户。所有者也能管理算子库和资产。",
  "For a custom root, add --root and the same quoted path after the program name in both commands.": "如使用自定义根目录，请在两条命令的程序名后都加上 --root 和同一个用引号括起的路径。",
  "Store the recovery secret securely. Sign in as admin with the one-time password. Here admin is the owner’s default username.": "请妥善保存恢复密钥，用一次性初始密码登录。admin 是所有者的默认账户名。",
  "For the portable version, open another terminal in the Operon folder you started Studio from. In both commands, replace operon with .\\operon.cmd in PowerShell or ./operon on Linux, even if operon is on PATH.": "使用解压版时，请在启动 Studio 的 Operon 文件夹中另开终端。即使 PATH 中已有 operon，两条命令也都要把开头的 operon 换成 PowerShell 中的 .\\operon.cmd 或 Linux 中的 ./operon。",
  "Service address": "服务地址",
  "Add and connect": "添加并连接",
  "Run on": "计算位置",
  "Build a capsule from a saved graph in this workspace.": "从本工作空间已保存的图构建胶囊。"
});
const LANGUAGE_KEY = "operon.language";
function normalizeText(value) {
  return String(value || "").replace(/\s+/g, " ").trim();
}
function currentLanguage() {
  let stored = null;
  try { stored = localStorage.getItem(LANGUAGE_KEY); } catch (_) { stored = null; }
  return stored === "en" ? "en" : "zh";
}
function L(zh, en) {
  return currentLanguage() === "zh" ? zh : en;
}
const THEME_KEY = "operon.theme";
function currentTheme() {
  try {
    const stored = localStorage.getItem(THEME_KEY);
    return stored === "light" || stored === "dark" ? stored : "auto";
  } catch (_) {
    return "auto";
  }
}
function applyTheme() {
  const theme = currentTheme();
  if (theme === "auto") delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = theme;
  const picker = $("#theme");
  if (picker) picker.value = theme;
}
Object.assign(I18N_ZH, {
  "CSV analysis": "CSV 分组分析", "Compare group means on this root": "在本根比较各组均值",
  "Refresh history": "刷新历史记录",
  "Import a local file": "从本地导入",
  "Operator library store": "算子库商店",
  "Official release page": "官方发行页",
  "Find a library or version": "搜索算子库或版本",
  "Installed workspace libraries": "工作空间已安装的算子库",
  "Graph outputs": "图的最终输出", "Output name": "输出名称",
  "Result revision": "结果修订",
  "View SVG source": "查看 SVG 原文",
  "Chart preview unavailable. Values are shown below.": "图表暂时无法显示，下方列出了各组数值。",
  "These nonzero means have bars of zero width.": "这些均值非零，但图中柱宽为零。",
  "Chart labels differ from these recorded means.": "图上标注与以下记录的均值不同。",
  "See the table above for more groups.": "更多分组请查看上表。",
  "Check the recorded means in the table above.": "请核对上表中记录的均值。",
  "Report values may be rounded. Check the sums and means in the table above.": "报告中的数字可能经过舍入。请用上表核对合计和均值。",
  "Chart preview unavailable. See the table above or download the SVG.": "图表暂时无法显示。请查看上方表格或下载 SVG。",
  "Run steps": "运行步骤", "Execution step": "执行步骤", "Output port": "输出端口",
  "View each operator's library, version and outputs for this run. Intermediate outputs may include input data.": "可查看本次运行使用的算子、所属库及库版本、校验值和已保留的输出。中间输出可能包含输入数据。",
  "Recorded SHA-256 digests": "记录中的 SHA-256 摘要", "All step outputs": "本步全部输出",
  "Operator source": "算子源码", "Operator metadata": "算子元数据",
  "Build with these inputs": "用当前输入打包", "Open capsule in analysis": "在分析页打开胶囊",
  "My saved revisions": "我的图修订", "Graph name, ID or revision": "图名、图 ID 或修订",
  "Graph ID": "图标识", "Graph name": "图名称", "Open capsule": "打开胶囊",
  "Computation graph": "计算图", "Operators & inputs": "算子与输入", "Add operator": "添加算子",
  "More graph actions": "更多图操作", "Arrange graph": "自动布局", "Clear graph": "清空画布",
  "Import .opgraph": "导入 .opgraph", "Export .opgraph": "导出 .opgraph",
  "Check graph": "检查", "Submit run": "提交运行", "Save graph": "保存修订", "Build capsule": "打包胶囊",
  "Library and version": "库与版本", "Name, description, port or parameter": "算子名称、说明、端口或参数",
  "Inputs": "输入", "Nodes / connections": "节点 / 连接", "Outputs": "输出",
  "Download all outputs (JSON)": "下载全部输出（JSON）",
  "Request ID": "请求号", "Retry with the same ID": "用原请求号重试", "Dismiss retry": "放弃重试",
  "Queue on this root": "在本根排队运行", "My background runs": "我的后台运行",
  "The service runs queued capsules even after you sign out. Cancellation takes effect before the next step.": "退出登录后，本根服务仍会执行排队的胶囊。取消将在下一步开始前生效。",
  "Background run": "后台运行", "Refresh runs": "刷新运行状态", "Use these IDs": "填入这组编号",
  "Cancel selected run": "取消选中的运行",
  "Inputs changed. Restore the original inputs to retry with this ID.": "输入已变更。恢复原来的输入后，才能用原请求号重试。",
  "Dismissing does not cancel the request. Starting another run uses a new ID and may repeat the work.": "放弃重试不会取消原请求。再次运行会使用新请求号，可能重复计算。",
  "Find runs by the two columns in step 1": "按第 1 步的两个列名查找运行", "Matching runs": "匹配的运行",
  "Saving stores the graph only. Building freezes the CSV with the saved revision. Runs stay on this root.": "保存时只记录图。打包时将 CSV 和已保存的图修订一起冻结。运行仅在当前根执行。",
  "1 · Group data": "1 · 数据分组",
  "Grouping method": "分组方式", "Original column values": "按列原值分组", "UN M49 regions": "按联合国 M49 大区分组",
  "Check my compute limits": "查看我的计算额度", "Compute limits": "计算额度",
  "Stored plan bytes": "计划存储量（字节）", "Total accepted runs": "累计接收运行数",
  "Concurrent runs": "同时运行数", "Total operator steps": "累计算子步数",
  "Review and set limits": "核对并设置额度",
  "Enter whole numbers. Zero blocks new work. Reducing limits can stop active work after the current step. This does not enable network submissions.": "请填写非负整数。设为零会阻止新任务。降低额度可能使运行中的任务在当前步骤结束后停止。设置额度不会开放网络提交。",
  "Use three-digit region codes, not country codes. Save and build in step 2, then check the capsule files before running.": "请使用三位大区代码，不支持国家代码。在第 2 步保存并打包，运行前先检查胶囊所需文件。",
  "Find table operators": "查找表格算子", "Search terms": "搜索关键词", "Exact operator ID": "完整算子 ID", "Exact library ID": "完整库 ID",
  "Exact library version": "准确库版本号", "Search operators": "搜索算子", "Installed operators": "已安装的算子",
  "Ports, parameters and requirements": "端口、参数及依赖", "Open matching graph": "打开匹配的图",
  "Check library files": "检查算子库所需文件", "Check capsule files": "检查胶囊所需文件",
  "Enter paths relative to your account workspace on this server. Use / between folders. Hard links share file contents. Editing a source changes the shared file for everyone.": "请输入相对于你在本机账户工作区的文件路径，目录间用 / 分隔。硬链接共享文件内容，修改源文件会影响所有使用者。",
  "Hard link files to the shared library": "将文件硬链接到共享资产库",
  "A different revision was saved. Your draft and CSV are still here.": "这张图已有不同的修订。你的草稿和 CSV 已保留。",
  "Review saved graph": "查看最新保存的图",
  "Replace draft with saved graph": "用已保存的图替换草稿",
  "Save my draft as another revision": "将我的草稿另存为新修订",
  "Choose or drop one UTF-8 CSV file here": "选择一个 UTF-8 编码的 CSV 文件，或将它拖到这里",
  "CSV source": "CSV 来源", "Choose a file or paste text": "选择文件或粘贴文本",
  "My saved CSV files on this root": "我在本根保存的 CSV",
  "Your browser reads the file locally. Saving a copy, building or analyzing sends it to this workspace. Limit: 1 MiB including JSON.": "浏览器在本机读取文件。保存副本、打包或分析时才会将 CSV 发送到当前工作空间。含 JSON 在内最多 1 MiB。",
  "Keep a CSV copy for later": "保存一份 CSV 供以后使用",
  "A copy stays in this account on this root. Use a new name for different contents.": "副本保存在本根的当前账户中。若同名文件内容不同，请换个文件名。",
  "Relative CSV path": "CSV 相对路径", "monthly/sales.csv": "月报/销售.csv",
  "Save and use this copy": "保存并使用副本",
  "Check a CSV, enter its column names, then save and build in step 2. The file stays on this root.": "请核验 CSV 并填写列名，再到第 2 步保存图并打包。文件保留在本根。",
  "Paste CSV with headers": "粘贴带表头的 CSV", "Group column": "分组列", "Value column": "数值列",
  "Enter two different column names. Blank values are skipped.": "请输入两个不同的列名，空白数值不参与统计。",
  "Analyze this CSV": "一键分析当前 CSV",
  "Saves the standard graph, freezes this CSV and runs it here. For a saved graph, use steps 2 and 3.": "保存标准分组图，将当前 CSV 打包并在本根运行。如要使用已保存的图，请走第 2、3 步。",
  "Graph preview": "预览图内容", "2 · Save and build": "2 · 保存与打包", "Saved revisions": "已保存的图修订",
  "Click “Open graph” before building the selected revision. Your CSV will stay unchanged.": "请先点击“打开图”再打包所选修订。当前 CSV 会保留。",
  "Open graph": "打开图", "Current revision": "当前修订", "Build with this CSV": "用当前 CSV 打包",
  "3 · Run or look up results": "3 · 运行或查询结果", "Capsule ID": "胶囊号", "Run ID": "运行号",
  "Remote compute · Review and run": "远端计算 · 核对与运行",
  "Location and account to check": "待核对的位置与账户", "Check plan and access": "核对计划和授权",
  "Check access without sending the plan. Only send a capsule after reviewing the inputs and destination.": "核对授权不会发送计划。请先核对输入与目的地，再确认是否发送胶囊。",
  "Collect remote run": "查收远端运行", "Cancel remote run": "取消远端运行",
  "Preview transfer": "预览外发内容", "Run locally": "在本根运行", "Look up result": "查询结果", "Group statistics": "分组统计",
  "Download table (JSON)": "下载表格（JSON）", "Group label": "组名", "Count": "有效值个数", "Sum": "合计",
  "Mean": "均值", "Group means": "各组均值", "Download SVG": "下载 SVG",
  "Summary report": "汇总报告", "Download report": "下载报告"
});
const PAGE_TITLES = {
  analysis: ["CSV 分组分析", "CSV analysis"],
  overview: ["总览", "Overview"], commands: ["命令", "Commands"], modules: ["模块", "Modules"],
  plans: ["计划", "Plans"], operators: ["算子", "Operators"],
  libraries: ["算子库", "Libraries"], profile: ["我的", "Profile"], accounts: ["账户", "Accounts"],
  tokens: ["令牌", "Tokens"], root: ["根", "Root"], canvas: ["画布", "Canvas"],
  capsules: ["胶囊", "Capsules"], assets: ["资产", "Assets"], receipts: ["回执", "Receipts"],
  remotes: ["计算位置", "Compute locations"],
};
function applyPageTitle(name) {
  let page = name;
  if (!page) {
    const appVisible = $("#app-view") && !$("#app-view").hidden;
    page = appVisible ? ((location.hash || "#/canvas").slice(2) || "canvas") : "login";
  }
  if (page === "login") {
    document.title = `${L("登录", "Sign in")} · Operon 1.0.2`;
    return;
  }
  if (!PAGE_TITLES[page]) page = "overview";
  const labels = PAGE_TITLES[page];
  document.title = `${currentLanguage() === "zh" ? labels[0] : labels[1]} · Operon 1.0.2`;
}
function applyLanguage() {
  const language = currentLanguage();
  document.documentElement.lang = language === "zh" ? "zh-CN" : "en";
  const picker = $("#lang");
  if (picker) picker.value = language;
  const loginPicker = $("#login-lang");
  if (loginPicker) loginPicker.value = language;
  const themePicker = $("#theme");
  if (themePicker) themePicker.value = currentTheme();
  applyPageTitle();
  for (const element of document.querySelectorAll("[placeholder]")) {
    if (element.dataset.originalPlaceholder === undefined) element.dataset.originalPlaceholder = element.placeholder;
    let source = element.dataset.originalPlaceholder;
    if (element.placeholder !== source && element.placeholder !== element.dataset.renderedPlaceholder) {
      source = element.placeholder;
      element.dataset.originalPlaceholder = source;
    }
    const key = normalizeText(source);
    const target = language === "zh"
      ? (I18N_PLACEHOLDERS[key] || I18N_ZH[key] || source)
      : (I18N_EN[key] || source);
    if (element.placeholder !== target) element.placeholder = target;
    element.dataset.renderedPlaceholder = target;
  }
  for (const element of document.querySelectorAll("[title], [aria-label]")) {
    for (const [attr, key] of [["title", "originalTitle"], ["aria-label", "originalAriaLabel"]]) {
      if (attr === "title" && element.hasAttribute("data-no-i18n")) continue;
      const value = element.getAttribute(attr);
      if (value === null) continue;
      if (element.dataset[key] === undefined) element.dataset[key] = value;
      let original = element.dataset[key];
      const renderedKey = key + "Rendered";
      if (value !== original && value !== element.dataset[renderedKey]) {
        original = value;
        element.dataset[key] = original;
      }
      const normalized = normalizeText(original);
      const target = language === "zh"
        ? (I18N_ZH[normalized] || I18N_PLACEHOLDERS[normalized] || original)
        : (I18N_EN[normalized] || original);
      if (element.getAttribute(attr) !== target) element.setAttribute(attr, target);
      element.dataset[renderedKey] = target;
    }
  }
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT, {
    acceptNode(node) {
      const parent = node.parentElement;
      if (!parent) return NodeFilter.FILTER_REJECT;
      if (parent.closest("pre, code, script, style, textarea, [data-no-i18n]")) return NodeFilter.FILTER_REJECT;
      return NodeFilter.FILTER_ACCEPT;
    },
  });
  const nodes = [];
  while (walker.nextNode()) nodes.push(walker.currentNode);
  for (const node of nodes) {
    if (node.originalText === undefined) node.originalText = node.nodeValue;
    else if (node.nodeValue !== node.originalText && node.nodeValue !== node.originalRendered) node.originalText = node.nodeValue;
    const source = node.originalText;
    const key = normalizeText(source);
    const target = language === "zh"
      ? (I18N_ZH[key] || source)
      : (I18N_EN[key] || source);
    if (node.nodeValue !== target) node.nodeValue = target;
    node.originalRendered = target;
  }
}
let languageWatcher = null;
function watchLanguageChanges() {
  if (languageWatcher || typeof MutationObserver === "undefined") return;
  let busy = false;
  languageWatcher = new MutationObserver(() => {
    if (busy) return;
    busy = true;
    try { applyLanguage(); } finally { busy = false; }
  });
  languageWatcher.observe(document.body, { childList: true, subtree: true, characterData: true });
}

// -- operator libraries page ----------------------------------------
const libraryStore = (() => {
  let tree, busy, notice;
  const node = id => document.getElementById("library-store-" + id);
  const label = pair => L(pair.zh, pair.en);
  const local = () => localRootRow()?.libraries || [];
  function reset() {
    tree = busy = notice = null;
    const panel = node("panel");
    if (!panel) return;
    panel.hidden = true;
    node("toggle").setAttribute("aria-expanded", "false");
    node("filter").value = "";
    node("tree").innerHTML = "";
    node("status").textContent = "";
    node("refresh").disabled = false;
  }
  function render() {
    const host = node("tree");
    if (!host || !tree && !busy && !notice) return;
    node("refresh").disabled = !!busy;
    node("status").textContent = busy === true ? L("正在读取发行页…", "Loading release…") :
      busy ? L("正在下载、校验和安装 ", "Downloading, verifying and installing ") + busy :
      notice ? label(notice) : "";
    if (!tree) return;
    const open = new Set([...host.querySelectorAll("details[open]")].map(d => d.dataset.folder));
    const first = !host.childElementCount;
    const query = node("filter").value.trim().toLowerCase();
    const canInstall = hasCommand("library-installer.install");
    const folder = (key, title, body, expand = false) =>
      '<details data-folder="' + esc(key) + '"' + (open.has(key) || expand ? " open" : "") +
      '><summary>' + title + '</summary>' + body + '</details>';
    function leaf(file, library, version) {
      const installed = local().find(row => row.name === library.id && row.version === version.version);
      const status = !file.install || !file.name.endsWith(".whl") ? (file.preview ? L("预发行存档", "Preview archive") : L("历史存档", "Archive")) :
        installed ? (installed.digest === file.sha256 ? L("已安装", "Installed") : L("同版本内容不同", "Version conflict")) :
        !canInstall ? L("只读", "Read only") : "";
      const action = status ? '<span class="muted small">' + esc(status) + '</span>' :
        '<button type="button" data-official-install="' + esc(file.name) + '"' + (busy ? " disabled" : "") +
        '>' + esc(L("安装", "Install")) + '</button>';
      return '<div class="store-file"><div><a target="_blank" rel="noopener noreferrer" href="' +
        esc(file.url) + '" title="SHA-256 ' + esc(file.sha256) + '">' + esc(file.name) +
        '</a><small>' + esc(file.date + " · " + Math.ceil(file.size / 1024) + " KiB · " + file.sha256.slice(0,12)) +
        '</small></div>' + action + '</div>';
    }
    const logLink = (url, name) => '<a target="_blank" rel="noopener noreferrer" href="' +
      esc(url) + '">' + esc(name + ".md") + '</a>';
    const groups = tree.groups.map((group, index) => {
      const children = group.libraries.map(library => {
        const title = label(library.title);
        const versions = library.versions.filter(v => !query ||
          [label(group.title), library.id, title, v.version, ...v.files.map(f => f.name)]
            .join(" ").toLowerCase().includes(query));
        if (!versions.length) return "";
        const history = library.versions.map(v =>
          '<li>' + esc(v.date + " · " + v.version + " · " + label(v.change)) + '</li>').join("");
        const log = folder(library.id + "-log", esc(L("更新日志", "Change log")),
          (library.changelog ? logLink(library.changelog, "CHANGELOG") : "") + "<ul>" + history + "</ul>");
        const entries = versions.map(v => folder(library.id + "/" + v.version, esc(v.version),
          v.files.map(f => leaf(f, library, v)).join(""), !!query || v === versions[0] && !group.archive)).join("");
        return folder(library.id, esc(title) + ' <code>' + esc(library.id) + '</code>', entries + log, !!query);
      }).join("");
      return children ? folder("g" + index, esc(label(group.title)), children,
        !!query || first && !group.archive) : "";
    }).join("");
    const current = tree.history[0]?.logs;
    const documents = current ? logLink(current.CHANGELOG, "CHANGELOG") + " · " + logLink(current["form-info"], "form-info") : "";
    const log = tree.history.concat(tree.archive_history).map(h => '<li>' + esc(h.date + " · " + label(h.change) + " · " +
      h.added.join(", ")) + (h.logs ? "<br>" + logLink(h.logs.release, "CHANGELOG") +
        " · " + logLink(h.logs["form-info"], "form-info") : "") + '</li>').join("");
    host.innerHTML = groups ? folder("history", esc(L("全库更新日志", "All changes")), documents + "<ul>" + log + "</ul>") +
      groups : '<p class="muted">' + esc(L("没有匹配的文件", "No matching files")) + '</p>';
  }
  async function load() {
    if (busy || !hasCommand("library-installer.list")) return;
    const epoch = state.sessionEpoch;
    busy = true;
    notice = null;
    render();
    try {
      const listing = await runQuery("library-installer.list", {official:true});
      if (epoch !== state.sessionEpoch) return;
      tree = listing.official;
      if (!Array.isArray(tree?.groups)) throw new Error("Missing library tree");
    } catch (_) {
      if (epoch !== state.sessionEpoch) return;
      tree = null;
      node("tree").innerHTML = "";
      notice = {zh:"无法读取或核验发行目录，请重试。仍可从本地导入。", en:"Could not verify the release tree. Retry or import a local file."};
    } finally {
      if (epoch === state.sessionEpoch) { busy = null; render(); }
    }
  }
  async function install(name) {
    if (!name?.endsWith(".whl") || busy || !tree || !hasCommand("library-installer.install")) return;
    const file = tree.groups.flatMap(g => g.libraries).flatMap(l => l.versions)
      .flatMap(v => v.files).find(f => f.name === name && f.install);
    if (!file) return;
    const epoch = state.sessionEpoch;
    busy = name;
    notice = null;
    render();
    try {
      const outcome = await commandWithTicket("library-installer.install", {file:file.install});
      if (epoch !== state.sessionEpoch) return;
      if (!outcome.ok) throw outcome.error;
      notice = {zh:"已安装 " + name, en:"Installed " + name};
      await loadLibrariesPage();
    } catch (error) {
      if (epoch !== state.sessionEpoch) return;
      const reason = b80ErrorBrief(error);
      notice = {zh:"未安装 · " + reason, en:"Not installed · " + reason};
    } finally {
      if (epoch === state.sessionEpoch) { busy = null; render(); }
    }
  }
  function bind() {
    node("toggle").addEventListener("click", () => {
      const panel = node("panel");
      panel.hidden = !panel.hidden;
      node("toggle").setAttribute("aria-expanded", String(!panel.hidden));
      if (!panel.hidden && !tree) load();
    });
    node("refresh").addEventListener("click", load);
    node("filter").addEventListener("input", render);
    node("tree").addEventListener("click", event => install(event.target.closest("[data-official-install]")?.dataset.officialInstall));
  }
  return {bind, reset, render};
})();

async function refreshInstalledLibraries() {
  libraryStore.render();
  const root = localRootRow();
  const rows = (root && Array.isArray(root.libraries)) ? root.libraries : [];
  const canRemove = hasCommand("library-installer.uninstall");
  const tbody = $("#library-rows");
  if (!tbody) return;
  tbody.innerHTML = rows.length ? rows.map((row) => {
    return `
    <tr>
      <td>${esc(row.name || "")}</td>
      <td>${esc(row.version || "")}</td>
      <td>${esc(String(row.digest || "").slice(0, 24))}…</td>
      ${canRemove ? `<td><button class="ghost" type="button" data-uninstall="${esc(row.name || "")}" data-version="${esc(row.version || "")}">${esc(L("卸载", "Uninstall"))}</button></td>` : ""}
    </tr>`;
  }).join("") : `<tr><td colspan="${canRemove ? 4 : 3}" class="muted">${esc(L("暂无工作空间算子库。", "No workspace libraries installed."))}</td></tr>`;
}

async function elevate(password, purpose) {
  const issued = await api("/api/elevated", { method: "POST", body: JSON.stringify({ password, purpose }) });
  return issued.ticket;
}

function packageTarget() {
  return {
    input: $("#library-file"), picker: $("#library-picker"),
    status: $("#library-status"), detail: $("#library-detail"), accept: ".whl",
  };
}

let packagePickerEpoch;
function browsePackage(kind) {
  if (!hasCommand("library-installer.install")) return;
  const target = packageTarget();
  if (window.chrome && window.chrome.webview && typeof window.chrome.webview.postMessage === "function") {
    packagePickerEpoch = state.sessionEpoch;
    window.chrome.webview.postMessage({ action: "pick-package", kind, accept: target.accept });
    return;
  }
  target.picker.click();
}

function validLibraryFile(target, path) {
  if (path.endsWith(target.accept)) return true;
  target.input.value = "";
  target.status.hidden = false;
  target.status.textContent = L("请选择 .whl 算子库文件。", "Select a .whl operator library.");
  return false;
}

function applyPickedPackage(kind, path) {
  const target = packageTarget();
  if (!path || !validLibraryFile(target, path)) return;
  target.input.value = path;
  target.input.dispatchEvent(new Event("input", { bubbles: true }));
  target.status.hidden = false;
  target.status.textContent = L(`已选择 ${path}`, `selected ${path}`);
}

async function handlePickedPackage(kind, file) {
  if (!hasCommand("library-installer.install")) return;
  const epoch = state.sessionEpoch;
  const target = packageTarget();
  if (!file || !validLibraryFile(target, file.name)) return;
  target.status.hidden = false;
  target.status.textContent = L(`正在读取 ${file.name} …`, `reading ${file.name} ...`);
  try {
    const body = await file.arrayBuffer();
    if (epoch !== state.sessionEpoch) return;
    const staged = await api(`/api/packages/stage?name=${encodeURIComponent(file.name)}`, {
      method: "POST",
      headers: { "content-type": "application/octet-stream" },
      body,
    });
    if (epoch === state.sessionEpoch) applyPickedPackage(kind, staged.path || "");
  } catch (error) {
    if (epoch === state.sessionEpoch) target.status.textContent = b80ErrorBrief(error);
  }
}

async function installExternalPackage(kind) {
  if (!hasCommand("library-installer.install")) return;
  const epoch = state.sessionEpoch;
  const {input, status, detail} = packageTarget();
  const file = input.value.trim();
  status.hidden = false;
  if (!file) {
    status.textContent = L("请指定包文件路径。", "Specify a package file path.");
    return;
  }
  if (!validLibraryFile(packageTarget(), file)) return;
  status.textContent = L(`正在安装 ${file} 到本根…`, `installing ${file} on this root…`);
  try {
    const outcome = await commandWithTicket("library-installer.install", { file });
    if (epoch !== state.sessionEpoch) return;
    detail.hidden = false;
    detail.textContent = pretty(outcome);
    if (outcome.ok) {
      status.textContent = L(`已安装到本根：${file}`, `installed on this root: ${file}`);
      await loadLibrariesPage();
    } else {
      const error = outcome.error || { code: "command_failed", message: "install failed" };
      status.textContent = `${b80ErrorBrief(error)}`;
    }
  } catch (error) {
    if (epoch === state.sessionEpoch) status.textContent = b80ErrorBrief(error);
  }
}

async function uninstallLibrary(name, version) {
  if (!hasCommand("library-installer.uninstall")) return;
  const epoch = state.sessionEpoch;
  const status = $("#library-status");
  status.hidden = false;
  status.textContent = L(`正在卸载本根算子库 ${name} ${version} …`, `uninstalling local operator library ${name} ${version} …`);
  try {
    let outcome = await api("/api/libraries/uninstall", { method: "POST", body: JSON.stringify({ name, version }) });
    if (epoch !== state.sessionEpoch) return;
    if (!outcome.ok && outcome.error && outcome.error.code === "ticket_required") {
      const ticket = await requestTicket("library-installer.uninstall");
      if (epoch !== state.sessionEpoch) return;
      if (!ticket) throw Object.assign(new Error("cancelled"), { code: "cancelled" });
      outcome = await api("/api/libraries/uninstall", { method: "POST", body: JSON.stringify({ name, version, ticket }) });
      if (epoch !== state.sessionEpoch) return;
    }
    $("#library-detail").hidden = false;
    $("#library-detail").textContent = pretty(outcome);
    status.textContent = outcome.ok ? L(`已从本根卸载 ${name} ${version}`, `uninstalled ${name} ${version} from this root`) : `${b80ErrorBrief(outcome.error)}`;
    if (outcome.ok) await loadLibrariesPage();
  } catch (error) {
    if (epoch !== state.sessionEpoch) return;
    if ($("#library-detail") && error.code) { $("#library-detail").hidden = false; $("#library-detail").textContent = b80FailureText(error); }
    status.textContent = b80FailureText(error);
  }
}

const jobLabels = {
  queued: ["排队中", "Queued"], started: ["运行中", "Running"],
  cancel_requested: ["已请求取消", "Cancellation requested"], cancelled: ["已取消", "Cancelled"],
  succeeded: ["成功", "Succeeded"], failed: ["失败", "Failed"],
};

function validJob(item) {
  return typeof item?.capsule_id === "string" && /^cap_[0-9a-f]{64}$/.test(item.capsule_id) &&
    typeof item.run_id === "string" && /^run_[0-9a-f]{32}$/.test(item.run_id) &&
    typeof item.state === "string" && Object.hasOwn(jobLabels, item.state);
}

// Validate the standalone file too: a downloaded SVG may be opened outside
// the image sandbox. Accept only the static geometry emitted by chart.bar.
function staticChart(text) {
  const invalid = () => new Error(L("图表格式无效。", "Invalid chart format."));
  if (text.includes("<?") || text.includes("<!")) throw invalid();
  const doc = new DOMParser().parseFromString(text, "image/svg+xml");
  const tags = ["svg", "title", "g", "rect", "text", "line"];
  const attrs = ["xmlns", "width", "height", "viewBox", "role", "fill", "font-family", "font-size",
    "x", "y", "rx", "x1", "x2", "y1", "y2", "stroke", "text-anchor"];
  if (doc.documentElement.tagName !== "svg" || doc.doctype ||
      [...doc.querySelectorAll("*")].some(el => el.namespaceURI !== "http://www.w3.org/2000/svg" || !tags.includes(el.tagName) ||
        [...el.attributes].some(a => !attrs.includes(a.name) ||
          (["fill", "stroke"].includes(a.name) && !/^(white|#[\da-f]{6})$/i.test(a.value))))) {
    throw invalid();
  }
  return doc;
}

async function contentDigest(bytes) {
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
  return Array.from(digest, n => n.toString(16).padStart(2, "0")).join("");
}

function allowsLegacyRecords(plan) {
  return plan.run_supported === false || plan.accepts_legacy_records === true;
}

// File digests cover raw UTF-8 bytes. Port digests cover JSON-encoded values.
async function validFileDigests(record, verified = null, legacy = false) {
  const hashes = record.file_sha256;
  if (!Array.isArray(record.steps) || !record.steps.length ||
      !record.steps.every(step => step?.status === "succeeded" && (step.port_sha256 === undefined) === legacy)) return false;
  if (legacy) return hashes === undefined && record.retain_forms === undefined && !verified;
  if (!hashes || typeof hashes !== "object" || Array.isArray(hashes) ||
      !record.result || Object.keys(hashes).length !== Object.keys(record.result).length) return false;
  const encoder = new TextEncoder();
  for (const [name, text] of Object.entries(record.result)) {
    if (typeof text !== "string" || !Object.hasOwn(hashes, name) || !assetDigest(hashes[name]) ||
        hashes[name] !== (verified ? verified[name] : await contentDigest(encoder.encode(text)))) return false;
  }
  return true;
}

const CAPSULE_MEDIA_TYPE = "application/vnd.operon.capsule";
const MAX_ANALYSIS_NODES = 64;
const CAPSULE_ARCHIVE_LIMIT = 9 * 1024 * 1024;

async function verifiedContent(file, type) {
  const invalid = () => new Error(L("下载文件核验失败。", "Download verification failed."));
  if (file?.media_type !== type || typeof file.content !== "string") throw invalid();
  let bytes;
  if (type === CAPSULE_MEDIA_TYPE) {
    if (file.encoding !== "base64" || !Number.isSafeInteger(file.bytes) ||
        file.bytes < 1 || file.bytes > CAPSULE_ARCHIVE_LIMIT || file.content.length !== 4 * Math.ceil(file.bytes / 3))
      throw invalid();
    let binary;
    try { binary = atob(file.content); } catch { throw invalid(); }
    if (binary.length !== file.bytes || btoa(binary) !== file.content) throw invalid();
    bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  } else {
    if (file.encoding !== undefined) throw invalid();
    bytes = new TextEncoder().encode(file.content);
  }
  if (bytes.length !== file.bytes || !crypto.subtle) throw invalid();
  if (await contentDigest(bytes) !== file.sha256) throw invalid();
  return type === CAPSULE_MEDIA_TYPE ? bytes : file.content;
}

function newRequestId() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, "0")).join("");
}

function clearGroupedFiles(field) {
  field("result").hidden = true;
  field("download-groups").hidden = true;
  field("groups-log").hidden = true;
  field("groups-log").textContent = "";
  field("chart-notes").replaceChildren();
  field("rows").replaceChildren();
  field("report").textContent = "";
  const image = field("chart");
  image.onerror = null;
  image.removeAttribute("src");
  image.hidden = field("chart-error").hidden = true;
  for (const link of field("result").querySelectorAll("a[href]")) {
    URL.revokeObjectURL(link.href);
    link.removeAttribute("href");
  }
}

function showChartNotes(box, chart, groups) {
  box.replaceChildren();
  // Match the full titles from this export. The labels drawn on the bars can be truncated.
  const bars = [...chart.documentElement.children].filter(child => child.localName === "g");
  const fallback = () => { box.textContent = "Check the recorded means in the table above."; };
  if (bars.length !== groups.length) return fallback();
  const invisible = [], different = [];
  for (const [i, bar] of bars.entries()) {
    const [title, label, rect, value] = bar.children;
    const width = rect?.getAttribute("width") || "";
    const text = value?.textContent || "";
    const row = groups[i];
    const mean = groupNumber(row.mean);
    if (bar.childElementCount !== 4 || [...bar.children].some(node => node.childElementCount) ||
        title.localName !== "title" || label.localName !== "text" ||
        rect.localName !== "rect" || value.localName !== "text" || title.textContent !== row.group + ": " + text ||
        !/^\d+(?:\.\d+)?$/.test(width) || !Number.isFinite(Number(width)) ||
        !/^-?\d+(?:\.\d+)?(?:e[+-]?\d+)?$/i.test(text) || !Number.isFinite(Number(text)) ||
        mean === undefined) return fallback();
    if (mean && /^0+(?:\.0+)?$/.test(width)) invisible.push(row);
    const magnitude = token => canvasDecimal(token.replace(/^-/, ""));
    if (Number(text) !== Number(mean) || (JSON.isRawJSON?.(row.mean) &&
        magnitude(text) !== magnitude(row.mean.rawJSON))) different.push(row);
  }
  for (const [rows, message] of [[invisible, "These nonzero means have bars of zero width."],
                                 [different, "Chart labels differ from these recorded means."]]) {
    if (!rows.length) continue;
    const line = document.createElement("div");
    line.append(message);
    for (const [index, row] of rows.slice(0, 3).entries()) {
      const name = document.createElement("bdi");
      name.dataset.noI18n = "";
      name.textContent = row.group;
      name.className = groupKeyClass(row.group);
      const mean = document.createElement("bdi");
      mean.textContent = resultScalar(row.mean);
      line.append(index ? " · " : " ", name, " = ", mean);
    }
    if (rows.length > 3) line.append(" ", "See the table above for more groups.");
    box.append(line);
  }
}

function writerResultText(files) {
  return "{" + Object.keys(files).sort().map(key => JSON.stringify(key) + ":" + JSON.stringify(files[key])).join(",") + "}";
}

function groupedWriterOutputs(record, chart, report, legacy) {
  const {writer_names:names = {chart:"chart", report:"report"}, writer_aliases:aliases = {}} = record;
  const invalid = () => new Error("Invalid writer names");
  if ((legacy && ("writer_names" in record || "writer_aliases" in record)) ||
      !names || typeof names !== "object" || Object.keys(names).length !== 2 ||
      !aliases || typeof aliases !== "object" || Array.isArray(aliases) ||
      ("writer_aliases" in record && !Object.keys(aliases).length) ||
      Object.keys(aliases).some(key => key !== "chart" && key !== "report")) throw invalid();
  const outputs = Object.create(null), hashes = Object.create(null);
  for (const [role, value, file] of [["chart",chart,"chart.svg"], ["report",report,"report.txt"]]) {
    const first = names[role], extra = aliases[role];
    if (typeof first !== "string" || !/^[A-Za-z0-9_][A-Za-z0-9_-]*(?:\.[A-Za-z0-9_][A-Za-z0-9_-]*)?$/.test(first) ||
        (extra !== undefined && (!Array.isArray(extra) || !extra.length || first.includes(".")))) throw invalid();
    let previous;
    for (const name of [first, ...(extra ?? [])]) {
      if (Object.hasOwn(outputs, name) || (previous !== undefined &&
          (typeof name !== "string" || !/^[A-Za-z0-9_][A-Za-z0-9_-]*$/.test(name) || name <= previous))) throw invalid();
      outputs[name] = value;
      hashes[name] = record.files[file].sha256;
      previous = name;
    }
  }
  return {outputs, hashes};
}

async function showGroupedFiles(record, field, current, log) {
  const legacy = !log;
  const [table, chart, report] = await Promise.all([
    legacy ? verifiedContent(record.files?.["groups.json"], "application/json") : undefined,
    verifiedContent(record.files?.["chart.svg"], "image/svg+xml"),
    verifiedContent(record.files?.["report.txt"], "text/plain"),
  ]);
  if (!current()) return;
  const {outputs:files, hashes} = groupedWriterOutputs(record, chart, report, legacy);
  // Preserve historical JSON number tokens in the three-output digest.
  const payload = legacy
    ? '{"chart":' + JSON.stringify(chart) + ',"groups":' + table + ',"report":' + JSON.stringify(report) + '}'
    : writerResultText(files);
  const digest = await contentDigest(new TextEncoder().encode(payload));
  if (!current()) return;
  const outputs = legacy ? {groups:parseAnalysisResult(table), chart, report} : files;
  const entry = log?.steps?.find(step => groupingOperator(step.operator) &&
    record.groups_source === step.id + ".groups");
  const groups = legacy ? outputs.groups : entry?.outputs.groups;
  if (digest !== record.result_sha256 || Object.keys(record.files).length !== (legacy ? 3 : 2) ||
      !Array.isArray(groups) || !groups.length ||
      (!legacy && (!assetDigest(entry.port_sha256?.groups) || !analysisPage.matchingSteps(log, {
        capsule:record.capsule_id, run:record.run_id, revision:record.revision, result_sha256:digest, outputs
      }) || !await validFileDigests(log, hashes)))) {
    throw new Error(L("未收到匹配的完整成功记录。", "No matching complete success record."));
  }
  if (!current()) return;
  field("download-groups").hidden = !legacy;
  field("groups-log").hidden = legacy;
  field("groups-log").textContent = legacy ? "" : record.groups_source + " · SHA-256 " + entry.port_sha256.groups;
  showChartNotes(field("chart-notes"), staticChart(chart), groups);
  for (const row of groups) {
    const tr = field("rows").insertRow();
    for (const key of ["group", "count", "sum", "mean"])
      tr.insertCell().textContent = resultScalar(row[key]);
    tr.cells[0].className = groupKeyClass(row.group);
  }
  field("report").textContent = report;
  for (const [name, content, type] of [["groups", table, "application/json"],
    ["report", report, "text/plain"], ["chart", chart, "image/svg+xml"]]) {
    if (content === undefined) continue;
    field(`download-${name}`).href = URL.createObjectURL(new Blob([content], {type: `${type};charset=utf-8`}));
  }
  const image = field("chart"), url = field("download-chart").href;
  const error = field("chart-error");
  error.hidden = true;
  image.onerror = () => {
    if (image.src !== url || field("download-chart").href !== url) return;
    // The verified download still owns this URL until the result is cleared.
    image.onerror = null;
    image.removeAttribute("src");
    image.hidden = true;
    error.hidden = false;
  };
  image.src = url;
  image.hidden = false;
  field("result").hidden = false;
  return legacy ? {outputs} : {outputs, cached:log};
}

// A plan may have been uploaded by another user. Only offer the published
// M49 bytes, and check the file in this browser before sending a request.
function addReferencePicker(host, file, {path, current, saved, sync, plan = false}) {
  const sha256 = M49_REFERENCE_SHA256;
  if (!host || file?.id !== "m49_regions" || file.mount !== "m49-regions.csv" ||
      file.selector?.sha256 !== sha256 || file.selector.min_bytes !== 68 || file.selector.max_bytes !== 68 ||
      !state.token || !["owner", "admin"].includes(state.account?.role) || !current()) return;
  const epoch = state.sessionEpoch, account = state.account.username;
  const panel = document.createElement("fieldset");
  panel.className = "reference-picker";
  panel.setAttribute("data-no-i18n", "");
  panel.innerHTML = '<label><span></span></label>' +
    '<p class="small muted"></p><code></code><div class="row"><button type="button"></button>' +
    '<button type="button" class="ghost"></button></div><p role="status" class="small"></p>';
  const input = addLocalFile(panel.querySelector("label"), 'accept=".csv,text/csv"');
  const [prepare, clear] = panel.querySelectorAll("button");
  const [target, status] = panel.querySelectorAll("p");
  let generation = 0, reading = false, sending = false, selection, message, error;
  const active = () => epoch === state.sessionEpoch && panel.isConnected && state.token &&
    state.account?.username === account && ["owner", "admin"].includes(state.account.role) && current();
  function render() {
    const dest = path();
    panel.querySelector("span").textContent = L("从此设备选择 M49 大区对照表", "Choose the M49 lookup from this device");
    syncLocalFile(input);
    const root = localRootRow()?.root_id || location.host;
    target.textContent = L("保存位置", "Save to") + " · " + root + " / " + account + " / " + dest;
    panel.querySelector("code").textContent = "68 B · SHA-256 " + sha256;
    prepare.textContent = sending ? L("正在保存…", "Saving…") : L("保存到我的工作区", "Save to my workspace");
    prepare.disabled = !selection || sending || reading || dest !== selection.path;
    clear.textContent = L("清除选择", "Clear selection");
    clear.hidden = !input.files.length && !selection && !error;
    clear.disabled = input.disabled = sending;
    status.textContent = message ? L(...message) : L(
      "选择后先在此设备核验。点击保存才会发送文件，不会覆盖已有文件或自动部署。",
      "Checked on this device first. Save to send the file. Existing files are preserved. Deployment is separate.");
    status.classList.toggle("error", Boolean(error));
    panel.dataset.blocking = String(Boolean(reading || sending || selection || error));
    panel.dataset.sending = String(sending);
    sync(sending);
  }
  function reset() {
    if (sending) return;
    generation++;
    input.value = "";
    reading = error = false;
    message = selection = null;
    render();
  }
  clear.onclick = reset;
  input.onchange = async () => {
    if (!active() || sending || panel.disabled) return;
    const chosen = input.files[0];
    if (!chosen) return reset();
    const attempt = ++generation;
    const dest = path();
    selection = null;
    error = false;
    reading = true;
    message = ["正在本机核验…", "Checking on this device…"];
    render();
    try {
      if (!crypto.subtle) {
        error = true;
        message = ["请用 HTTPS 或本机地址打开此页面。", "Use HTTPS or localhost to check this file."];
        return;
      }
      if (!dest || !/\.csv$/i.test(dest) || dest.split("/").some(part =>
          !part || part !== part.trim() || part.endsWith(".") || /[<>:"\\|?*\x00-\x1f\x7f]/.test(part))) {
        error = true;
        message = ["请先填写工作区内的相对 CSV 路径。", "Enter a relative workspace CSV path first."];
        return;
      }
      if (chosen.size !== 68) throw new Error();
      const bytes = await chosen.arrayBuffer();
      if (bytes.byteLength !== 68 || await contentDigest(bytes) !== sha256) throw new Error();
      if (!active() || generation !== attempt || path() !== dest) return;
      selection = {path: dest, csv: new TextDecoder("utf-8", {fatal:true}).decode(bytes), sha256};
      message = ["已在本机核验。确认上方账户和保存位置后再发送。",
                 "Checked locally. Confirm the account and destination above before sending."];
    } catch (_) {
      if (!active() || generation !== attempt) return;
      error = true;
      message = ["无法核验这份文件。请重新选择原始 M49 对照表。未发送文件。",
                 "Could not verify the file. Choose the original M49 lookup. Nothing was sent."];
    } finally {
      if (active() && generation === attempt) { reading = false; render(); }
    }
  };
  prepare.onclick = async () => {
    if (!active() || sending || panel.disabled || !selection || selection.path !== path()) return;
    const request = selection;
    sending = true;
    error = false;
    message = ["正在保存到你的工作区…", "Saving to your workspace…"];
    render();
    try {
      const reply = await executeCommand("analysis.stage-file", request);
      if (!active() || path() !== request.path) return;
      const result = reply?.result;
      if (!reply?.ok || result?.sha256 !== sha256 || result.path !== request.path ||
          result.bytes !== 68 || typeof result.created !== "boolean") throw reply?.error;
      saved(result.path);
      selection = null;
      input.value = "";
      const prefix = result.created ? ["已保存并核验工作区源文件。", "Workspace source saved and verified. "] :
        ["已核验并复用工作区源文件。", "Workspace source verified and reused. "];
      message = plan ? [prefix[0] + "请另行确认部署。", prefix[1] + "Confirm deployment separately."] :
        [prefix[0] + "请另行确认硬链接。", prefix[1] + "Confirm the hard link separately."];
    } catch (failure) {
      if (!active()) return;
      error = true;
      message = failure?.code === "asset_disk_full" ?
        ["工作区空间不足，释放空间后请重试。", "Free space in your workspace and retry."] :
        failure?.code === "asset_source_conflict" ?
        ["文件未被覆盖。请核对路径和权限，或换一个工作区路径。",
         "No file was overwritten. Check permissions or choose another workspace path."] :
        ["保存结果未确认。请用同一文件和路径重试。", "Save unconfirmed. Retry with the same file and path."];
    } finally {
      if (active()) {
        sending = false;
        if (path() !== request.path) reset();
        else render();
      }
    }
  };
  panel.refreshLabels = render;
  host.appendChild(panel);
  render();
  return reset;
}

// Keep the M49 input column aligned with grouping without replacing the CSV.
const analysisPage = (() => {
  const field = name => $(`#analysis-${name}`);
  let example, graph, revision, capsules, notice, busy, preview;
  // Keep the exact saved column until the user edits that field.
  const groupParams = () => graph?.nodes.find(node => groupingOperator(node.operator))?.params;
  const column = name => groupParams()?.[name === "group" && regionNode(graph) ? "column" : name] ?? field(name).value;
  // Match the table operators' Python str.strip(). U+FEFF inside a CSV is part of the column name.
  const columnSpace = /[\p{White_Space}\u001c-\u001f]/u;
  function trimColumn(text) {
    let start = 0, end = text.length;
    while (start < end && columnSpace.test(text[start])) start++;
    while (end > start && columnSpace.test(text[end - 1])) end--;
    return text.slice(start, end);
  }
  const value = name => name === "group" || name === "value" ? trimColumn(column(name)) : field(name).value.trim();
  let baseRevision, conflict;
  let reviewed, retryRemote, receipt, pendingRun;
  let assetVisit = 0;
  let checkpoint, stepReuse, watch, polling;
  const regionOperator = "table.m49_region";
  const regionNode = source => Array.isArray(source?.nodes) && source.nodes.find(n => tableOperator(n.operator, regionOperator));
  const graphNames = new Map();
  let catalog, regionBinding, checkedFiles, savedPlanId, savedPlanEdited, libraryInfo, namedOutputs;
  let stepTarget, stepRows, stepError, readingSteps;
  // Keep the exact file text and subsequent edits separately from the textarea.
  let importedCSV, inputLimit, activeRead;
  const csvText = () => importedCSV ?? field("csv").value;
  const tooLarge = ["含 JSON 在内超过 1 MiB，请缩小文件。", "Over 1 MiB including JSON. Choose a smaller file."];

  function csvKey(source = graph) {
    const inputs = source?.inputs;
    if (!inputs || Array.isArray(inputs)) return null;
    const keys = Object.keys(inputs);
    const key = keys[0];
    return keys.length === 1 && /^[A-Za-z0-9_][A-Za-z0-9_-]*$/.test(key) &&
      inputs[key]?.type === "text" && typeof inputs[key].file === "string" ? key : null;
  }

  function csvJSON(key, csv) {
    const inputs = JSON.stringify({[key]: csv});
    return new TextEncoder().encode(inputs).length > inputLimit ? null : inputs;
  }

  // A retry belongs to this signed-in page. Keep the exact payload (including CRLF)
  // only in memory until a definitive response, explicit dismissal or sign-out.
  let pending, jobs = [], unreadableJobs, jobNotice;
  let unavailableSaves = 0, unavailableMatches = 0;

  const fromStorage = () => field("source").value === "saved";
  let selectedCSV, inputMessage;

  function clearInput() {
    selectedCSV = inputMessage = null;
    field("folder").textContent = "";
    field("input").replaceChildren();
  }

  function renderInput() {
    syncLocalFile(field("file"));
    const saved = fromStorage();
    const select = field("input");
    field("browser").hidden = saved;
    field("storage").hidden = !saved;
    field("import-csv").disabled = !value("copy-path") || !value("csv") || !inputLimit || saved;
    field("up").disabled = !field("folder").textContent;
    field("inspect").disabled = !select.value;
    field("inspect").textContent = select.selectedOptions[0]?.dataset.folder
      ? L("打开文件夹", "Open folder") : L("核验 CSV", "Check CSV");
    select.disabled = select.length < 2;
    if (select.length) select.options[0].text = select.disabled
      ? L("此处没有文件夹或 CSV", "No folders or CSV files here")
      : L("选择文件夹或 CSV", "Choose a folder or CSV");
    field("metadata").hidden = !selectedCSV;
    field("metadata").textContent = selectedCSV ?
      [selectedCSV.path + " · " + selectedCSV.bytes + " B", "SHA-256 " + selectedCSV.sha256].join("\n") : "";
    field("input-status").hidden = !inputMessage;
    field("input-status").textContent = inputMessage ? L(...inputMessage) : "";
  }

  async function browseInputs(folder, epoch) {
    const listing = await request("files", folder ? {path: folder} : {});
    if (epoch !== state.sessionEpoch) return;
    if (!Array.isArray(listing?.files) || !Array.isArray(listing.directories)) throw new Error("Invalid folder");
    const {directories, files} = listing;
    const options = [new Option("", "")];
    const prefix = folder ? folder + "/" : "";
    function name(path) {
      const leaf = path.slice(prefix.length);
      if (!path.startsWith(prefix) || !leaf || /[/\\]/.test(leaf) || [".", ".."].includes(leaf)) {
        throw new Error("Invalid directory entry");
      }
      return leaf;
    }
    for (const path of directories) {
      const item = new Option(name(path) + "/", path);
      item.dataset.folder = "true";
      options.push(item);
    }
    for (const {path, bytes} of files) {
      if (!Number.isSafeInteger(bytes) || bytes < 0 || !/\.csv$/i.test(path)) throw new Error("Invalid CSV");
      options.push(new Option(name(path) + " · " + bytes + " B", path));
    }
    field("folder").textContent = folder;
    field("input").replaceChildren(...options);
    return files;
  }

  async function prepareInput(action, epoch) {
    const select = field("input");
    const copy = action === "import-csv";
    const path = copy ? field("copy-path").value : select.value;
    selectedCSV = null;
    selectCapsule("");
    inputMessage = ["正在核对…", "Checking…"];
    renderInput();
    if (!copy && (action !== "inspect" || select.selectedOptions[0]?.dataset.folder)) {
      const current = field("folder").textContent;
      const folder = action === "inspect" ? path : action === "up" ? current.split("/").slice(0, -1).join("/") : current;
      await browseInputs(folder, epoch);
      if (epoch === state.sessionEpoch) inputMessage = null;
      return;
    }
    let bytes, sha256;
    const args = {path};
    if (copy) {
      if (!/\.csv$/i.test(path) || path.split("/").some(part => !part || part !== part.trim() ||
          part.endsWith(".") || /[<>:"\\|?*\x00-\x1f\x7f]/.test(part))) {
        inputMessage = ["请输入相对路径，例如 月报/销售.csv。", "Enter a relative CSV path such as monthly/sales.csv."];
        return;
      }
      args.csv = csvText();
      bytes = new TextEncoder().encode(args.csv);
      if (!validInputText(args.csv) || bytes.length > inputLimit) {
        inputMessage = ["请提供 1 MiB 以内的非空 CSV。", "Supply a nonempty CSV up to 1 MiB."];
        return;
      }
      if (!crypto.subtle) {
        inputMessage = ["请通过本机地址或 HTTPS 核验副本。", "Use localhost or HTTPS to verify a copy."];
        return;
      }
      sha256 = await contentDigest(bytes);
      if (epoch !== state.sessionEpoch) return;
    }
    const info = await request(action, args);
    if (epoch !== state.sessionEpoch) return;
    if (info?.path !== path || !Number.isSafeInteger(info.bytes) || info.bytes <= 0 ||
        typeof info.sha256 !== "string" || !/^[a-f0-9]{64}$/.test(info.sha256) ||
        (copy && (info.sha256 !== sha256 || info.bytes !== bytes.length))) throw new Error("Invalid file metadata");
    if (copy) {
      const folder = path.split("/").slice(0, -1).join("/");
      let files;
      try {
        files = await browseInputs(folder, epoch);
      } catch (error) {
        if (error.status === 401) throw error;
        if (epoch === state.sessionEpoch) {
          inputMessage = ["副本已保存。请切换到已保存的 CSV，刷新后核验。", "Copy saved. Open your saved files, refresh and check the CSV."];
        }
        return;
      }
      if (epoch !== state.sessionEpoch) return;
      field("source").value = "saved";
      if (!files.some(item => item.path === path && item.bytes === info.bytes)) {
        inputMessage = inputFailure(action, "input_changed");
        return;
      }
      select.value = path;
    } else {
      select.selectedOptions[0].text = path.split("/").pop() + " · " + info.bytes + " B";
    }
    selectedCSV = {path, bytes: info.bytes, sha256: info.sha256};
    inputMessage = copy ? ["已保存并核验副本。可用它打包。", "Copy saved and checked. Ready to build."] :
      ["已核验。打包时会再次检查。", "Checked. The file will be verified again when building."];
  }

  function inputFailure(action, code) {
    if (["permission_denied", "forbidden", "scope_denied"].includes(code)) {
      return ["当前账户无权执行此操作。", "This account cannot perform this action."];
    }
    if (code === "input_conflict") {
      return ["同名文件内容不同，未覆盖。请换个文件名。", "Different contents already exist. Use a new filename."];
    }
    if (code === "invalid_argument") return ["请核对 CSV 相对路径。", "Check the relative CSV path."];
    if (code === "invalid_inputs") return ["请核对 UTF-8 文件和大小限制，打包含 JSON 最多 1 MiB。",
      "Check the UTF-8 file and size. Building allows 1 MiB including JSON."];
    if (["input_changed", "not_found", "input_unavailable"].includes(code)) {
      return ["文件已更改或不可用。请刷新并重新核验。", "File changed or unavailable. Refresh and check again."];
    }
    if (action === "import-csv") return ["未确认副本是否保存。可用原路径和相同内容重试。",
      "Save unconfirmed. Retry the same path and contents."];
    if (action === "build" && code && !["http_error", "internal_error", "command_failed"].includes(code)) {
      return ["无法打包，请检查所选图修订和算子库。 · " + code, "Could not build. Check the revision and operator library. · " + code];
    }
    if (action === "build") return ["打包尚未确认。请刷新历史，或用同一文件和修订重试。",
      "Build unconfirmed. Refresh history or retry with the same file and revision."];
    return ["无法核验文件信息。请刷新后重试。", "Could not verify file information. Refresh and try again."];
  }

  function canRetry() {
    if (!pending) return false;
    const {action, args} = pending;
    if (action === "run" || action === "submit") return args.capsule === value("capsule");
    return !fromStorage() && !regionNode(graph) && args.group === value("group") && args.value === value("value") && args.csv === csvText();
  }

  function renderRecovery() {
    field("recovery").hidden = !pending;
    field("request-id").textContent = pending?.args.request_id || "";
    field("retry").disabled = !canRetry();
    field("changed").hidden = !pending || !field("retry").disabled;
    field("pending").textContent = !pending ? "" : pending.action === "submit"
      ? L("排队请求尚未确认。请刷新后台运行，或用原请求号重试。",
          "Queue request unconfirmed. Refresh background runs or retry with the same ID.")
      : pending.active
      ? L("请求仍在处理中。稍后可刷新历史记录，或用原请求号重试。",
          "This request is still processing. Refresh history later or retry with the same ID.")
      : L("运行结果尚未确认。请刷新历史记录，或用原请求号重试。",
          "Run outcome unconfirmed. Refresh history or retry with the same ID.");
  }

  const resultLabels = {...jobLabels, unverified: ["无法核验", "Unverified"]};

  function validProgress(p) {
    return p && [p.completed, p.total, p.reused].every(Number.isSafeInteger) &&
      0 <= p.reused && p.reused <= p.completed && p.completed <= p.total && p.total > 0 &&
      (p.current === null ? p.completed > 0 && p.operator === null :
        p.completed < p.total && p.current === p.completed + 1 &&
        validBinding(p.operator));
  }

  function watching(item) {
    if (watch !== item || item.epoch !== state.sessionEpoch || !state.token ||
        item.capsule !== value("capsule") || item.selection !== value("run-id")) return false;
    if (item.row) return item.row === selectedLocation() && item.identity === locationIdentity(item.row) &&
      canCollect(item.row) && receipt?.run_id === item.run;
    return item.run === value("jobs") && jobs.some(job => job.run_id === item.run &&
      job.capsule_id === item.capsule && ["queued", "started", "cancel_requested"].includes(job.state));
  }

  function stopWatch() {
    clearTimeout(watch?.timer);
    watch = null;
    field("watch").hidden = true;
    field("progress-text").textContent = "";
    field("progress").removeAttribute("value");
    field("progress").removeAttribute("max");
  }

  function follow(job, row = null) {
    if (!job || (row ? job.collected : !["queued", "started", "cancel_requested"].includes(job.state))) {
      stopWatch();
      return;
    }
    // Supersede any stale status read when a manual refresh or cancellation wins.
    const same = watch?.run === job.run_id && watch.row === row;
    if (same) clearTimeout(watch.timer);
    else stopWatch();
    watch = {epoch:state.sessionEpoch, run:job.run_id, capsule:job.capsule_id, row,
      identity:row && locationIdentity(row), selection:value("run-id"), state:job.state, misses:0,
      progress:validProgress(job.progress) ? job.progress : same && watch.progress};
    renderWatch();
  }

  function renderWatch() {
    if (!watch) return;
    if (!watching(watch)) return stopWatch();
    const p = watch.progress, bar = field("progress");
    const lines = [L(...jobLabels[watch.state]) + " · " + watch.run];
    if (p) {
      bar.max = p.total;
      bar.value = p.completed;
      lines.push(L("已完成 ", "Completed ") + p.completed + "/" + p.total + L(" · 复用 ", " · Reused ") + p.reused);
      if (p.completed === p.total) lines.push(L("等待最终回执", "Waiting for final receipt"));
      else if (p.current !== null) {
        lines.push(L("第 " + p.current + " 个算子", "Operator " + p.current) + " · " + bindingLabel(p.operator));
      }
    }
    if (watch.misses) lines.push(L("连接中断，保留上次进度。将自动重查，也可手动刷新。",
      "Connection lost. Showing last known progress. Retrying automatically. You can also refresh manually."));
    field("watch").hidden = false;
    const text = lines.join("\n");
    if (field("progress-text").textContent !== text) field("progress-text").textContent = text;
    if (!watch.timer && !polling) {
      const item = watch;
      item.timer = setTimeout(() => poll(item), Math.min(30000, 1500 * 2 ** item.misses));
    }
  }

  function interrupted(error) {
    return error instanceof TypeError || error.status === 408 || error.status >= 500 ||
      ["remote_timeout", "remote_unreachable", "request_in_progress"].includes(error.code);
  }

  async function poll(item) {
    if (watch !== item) return;
    item.timer = null;
    if (!watching(item)) return stopWatch();
    if (busy || polling) return renderWatch();
    polling = item;
    if (item.row) field("collect").disabled = true;
    try {
      if (item.row) return await remoteRun("collect", item.epoch, item);
      const job = await request("status", {run:item.run});
      if (!watching(item) || busy) return;
      if (!validJob(job) || job.run_id !== item.run || job.capsule_id !== item.capsule ||
          (job.progress !== undefined && !validProgress(job.progress))) throw new Error("Invalid background run");
      acceptJob(job);
    } catch (error) {
      if (!watching(item) || busy) return;
      if (error.status === 401 || ["not_logged_in", "invalid_token", "unauthorized"].includes(error.code)) return signOutLocal();
      if (interrupted(error)) item.misses++;
      else {
        stopWatch();
        jobNotice = ["无法核验后台运行，请刷新重试。", "Cannot verify background runs. Refresh to retry."];
      }
    } finally {
      if (polling === item) {
        polling = null;
        update();
      }
    }
  }

  function resumeDetails(run, count) {
    return L("来源运行号 ", "Source run ") + run + L(" · 复用步骤 ", " · Reused steps ") + count;
  }

  function renderCheckpoint() {
    const row = selectedLocation(), identity = row && locationIdentity(row);
    if (checkpoint && (checkpoint.capsule !== value("capsule") || checkpoint.run !== value("run-id") ||
        (checkpoint.identity && checkpoint.identity !== identity))) checkpoint = null;
    if (checkpoint?.remote && identity) checkpoint.identity = identity;
    const button = field("resume");
    field("checkpoint").hidden = !checkpoint;
    button.disabled = !checkpoint || Boolean(pending) || cannotRun(value("capsule")) ||
      (checkpoint.remote && row?.channel !== "https");
    button.textContent = checkpoint?.remote ? L("核对远端断点并继续", "Review remote checkpoint") :
      L("从断点继续（在本根排队）", "Resume from checkpoint on this root");
    field("resume-note").textContent = !checkpoint ? "" :
      resumeDetails(checkpoint.run, checkpoint.completed) + "/" + checkpoint.total +
      (checkpoint.remote ? L("。请在下方选择原计算位置和账户。常规核对会从头运行。",
        ". Choose the original location and account below. Regular review starts from the beginning.") :
        L("。常规运行或排队将从头计算。", ". Regular runs and queue submissions start from the beginning."));
  }

  function syncResultStatus(capsule, run, status) {
    for (const option of field("matches").options) {
      if (option.value === run && option.dataset.capsule === capsule) option.dataset.status = status;
    }
    const job = jobs.find(item => item.run_id === run && item.capsule_id === capsule);
    if (!job || job.state === status) return;
    if (status === "unverified" && ["queued", "started", "cancel_requested"].includes(job.state)) return;
    if (job.run_id === value("jobs")) jobNotice = null;
    setJobs(jobs.map(item => item === job ? {...item, state: status} : item), value("jobs"), unreadableJobs);
  }

  function renderJobs() {
    const select = field("jobs");
    const selected = jobs.find(item => item.run_id === select.value);
    for (const option of select.querySelectorAll("option")) {
      option.text = option.value ? L(...resultLabels[option.dataset.state]) + " · " + option.value
        : L("选择后台运行", "Choose a background run");
    }
    select.disabled = !jobs.length;
    field("job-open").disabled = !selected;
    field("job-cancel").disabled = !["queued", "started"].includes(selected?.state) ||
      Boolean(watch?.cancelPending && watch.run === selected?.run_id);
    const lines = [];
    if (jobNotice) lines.push(L(...jobNotice));
    if (selected) lines.push(L(...resultLabels[selected.state]) + " · " + selected.run_id, selected.capsule_id);
    if (unreadableJobs) lines.push(L(`另有 ${unreadableJobs} 项无法核验。`, `${unreadableJobs} other runs could not be verified.`));
    field("job-status").textContent = lines.join("\n");
  }

  function setJobs(rows, selected, unavailable = 0) {
    jobs = rows;
    unreadableJobs = unavailable;
    const select = field("jobs");
    select.replaceChildren(new Option("", ""), ...rows.map(item => {
      const option = new Option("", item.run_id);
      option.dataset.state = item.state;
      option.dataset.capsule = item.capsule_id;
      return option;
    }));
    if (selected && rows.some(item => item.run_id === selected)) select.value = selected;
    renderJobs();
  }

  function acceptJob(item) {
    jobNotice = null;
    const next = jobs.filter(row => row.run_id !== item.run_id);
    setJobs([item, ...next], item.run_id, unreadableJobs);
    follow(item);
  }

  async function queueAction(action, epoch) {
    const run = value("jobs");
    const selected = jobs.find(item => item.run_id === run);
    jobNotice = null;
    if (action === "job-open") {
      if (!selected) return;
      notice = null;
      selectCapsule(selected.capsule_id);
      field("run-id").value = run;
      follow(selected);
      jobNotice = ["已填入编号。运行结束后可查询结果。", "IDs filled in. Look up the result when the run finishes."];
      return;
    }
    if (action === "job-cancel") {
      if (!selected || field("job-cancel").disabled || !["queued", "started"].includes(selected.state)) return;
      const reply = await request("cancel", {run});
      if (epoch !== state.sessionEpoch) return;
      if (!validJob(reply) || reply.run_id !== run || reply.capsule_id !== selected.capsule_id) throw new Error("Invalid job");
      acceptJob(reply);
      return;
    }
    const data = await request("jobs");
    if (epoch !== state.sessionEpoch) return;
    const unavailable = data?.unavailable_count ?? 0;
    if (!Array.isArray(data?.jobs) || !data.jobs.every(validJob) || !Number.isSafeInteger(unavailable) || unavailable < 0 ||
        new Set(data.jobs.map(item => item.run_id)).size !== data.jobs.length) throw new Error("Invalid jobs");
    if (!data.jobs.length && !unavailable) jobNotice = ["暂无后台运行。", "No background runs yet."];
    setJobs([...data.jobs].reverse(), run, unavailable);
    if (watch && !watch.row) follow(jobs.find(job => job.run_id === run));
  }

  function refreshTargets() {
    const select = field("target");
    const previous = select.selectedOptions[0]?.dataset.identity;
    const rows = state.rootTargets.filter(canReviewAt);
    const hint = state.targetsError ? L("位置加载失败，请刷新", "Locations unavailable. Refresh to retry.")
      : rows.length ? L("选择已登录的远端账户", "Choose a signed-in remote account")
      : L("请先到计算位置登录", "Sign in at Compute locations first");
    select.replaceChildren(new Option(hint, ""));
    for (const row of rows) {
      const option = new Option(`${runTargetLabel(row)} · ${row.root_id}`, row.name);
      option.dataset.identity = locationIdentity(row);
      select.add(option);
      if (previous === option.dataset.identity) option.selected = true;
    }
    select.disabled = !rows.length;
    if (previous && !select.value) preview = null;
    update();
  }

  function validPreview(data) {
    const count = n => Number.isSafeInteger(n) && n >= 0;
    if (data.pending_runs !== undefined && (!data.target || !freeCompute(data) ||
        !Array.isArray(data.pending_runs) || !data.pending_runs.every(run => typeof run === "string" && /^run_[0-9a-f]{32}$/.test(run)) ||
        new Set(data.pending_runs).size !== data.pending_runs.length)) return false;
    return /^cap_[0-9a-f]{64}$/.test(data.capsule_id) && /^[0-9a-f]{64}$/.test(data.revision) &&
      count(data.plan_bytes) && data.plan_bytes > 0 && count(data.input_bytes) &&
      Array.isArray(data.inputs) && data.inputs.every(item => typeof item?.id === "string" && count(item.bytes)) &&
      data.inputs.reduce((sum, item) => sum + item.bytes, 0) === data.input_bytes &&
      Array.isArray(data.operators) && data.operators.length > 0 && data.operators.every(validBinding) &&
      new Set(data.operators.map(op => JSON.stringify(operatorBinding(op)))).size === data.operators.length;
  }

  function locationIdentity(row) {
    return JSON.stringify([row.name, row.root_id, row.account, row.channel,
      row.service_address || row.display_target, row.session_expires_at, state.sessionEpoch,
      state.account?.username, localRootRow()?.root_id, localRootRow()?.account]);
  }

  function selectedLocation() {
    if (!state.token || !localRootRow()) return null;
    const identity = field("target").selectedOptions[0]?.dataset.identity;
    return state.rootTargets.find(row => row.name === value("target") && canReviewAt(row) &&
      !row[locationCheck]?.busy && identity === locationIdentity(row));
  }

  function currentReview(row) {
    return row && preview?.target && row === reviewed?.row && row[locationCheck] === reviewed.check &&
      retentionMatches(preview, field("retain-forms").checked) &&
      preview?.capsule_id === value("capsule") && reviewed.identity === locationIdentity(row) &&
      (!preview.resume_from || preview.resume_from === value("run-id") ||
        preview.pending_runs?.some(run => run.startsWith(value("run-id"))));
  }

  function validReview(data, row, capsule, source = null, retainForms = false) {
    if (!retentionMatches(data, retainForms)) return false;
    if (source) {
      if (data?.resume_from !== source.run || data.reused_steps !== source.completed ||
          data.steps !== source.total - source.completed || data.pending_runs?.includes(source.run)) return false;
    } else if (data?.resume_from !== undefined || data?.reused_steps !== undefined) return false;
    return data?.capsule_id === capsule && data.sent === false && data.target?.name === row.name &&
      data.target.root_id === row.root_id && data.target.account === row.account && data.signed_in === true &&
      validAccess(row, data) && Array.isArray(data.inputs) && Array.isArray(data.operators) && validPreview(data);
  }

  function fitsQuota(data) {
    if (data.analysis_submission !== true || !freeCompute(data) || data.unsupported_operators?.length ||
        !Number.isSafeInteger(data.steps) || data.steps < (data.resume_from ? 0 : 1) ||
        typeof data.confirmation !== "string" || !/^[0-9a-f]{64}$/.test(data.confirmation)) return false;
    const {limits, usage} = data.quota;
    const stored = usage.stored_plan_bytes;
    const additional = data.previously_collected === true && stored >= data.plan_bytes ? 0 : data.plan_bytes;
    return stored + additional <= limits.max_plan_bytes &&
      usage.accepted_runs < limits.max_runs && usage.running + usage.queued < limits.max_running &&
      usage.reserved_steps + usage.interrupted_steps + usage.recorded_steps + data.steps <= limits.step_budget;
  }

  function canDelegate(row) {
    return currentReview(row) && row.channel === "https" && !cannotRun(value("capsule")) && fitsQuota(preview) &&
      (!preview.resume_from || !preview.pending_runs?.length || preview.pending_runs.includes(value("run-id")));
  }

  function checkRunTargets() {
    const capsule = $("#run-capsule").value;
    const local = localRootRow();
    const ready = state.token && local && canRunAt(local) && !$("#page-capsules").hidden &&
      state.capsules.some(item => item.capsule_id === capsule && item.run_supported !== false);
    for (const row of state.rootTargets) {
      if (row.channel !== "https" || !canReviewAt(row)) continue;
      if (ready) checkRunTarget(row, capsule);
      else delete row[locationCheck];
    }
    refreshRunTargets();
    refreshRunComputeNodes();
  }

  async function checkRunTarget(row, capsule) {
    const check = {busy:true};
    row[locationCheck] = check;
    const current = () => state.rootTargets.includes(row) && row[locationCheck] === check &&
      $("#run-capsule").value === capsule && !$("#page-capsules").hidden && currentRemoteSession(row);
    try {
      const data = await request("review", {capsule, target:row.name, expected_root_id:row.root_id, expected_account:row.account});
      if (!current()) return;
      if (!validReview(data, row, capsule)) throw new Error("Invalid review");
      row[locationCheck] = {...accessSnapshot(data), runnable:fitsQuota(data) ? capsule : null};
    } catch (error) {
      if (!current()) return;
      row[locationCheck] = locationFailure(error.code);
    }
    refreshRunTargets();
    refreshRunComputeNodes();
  }

  function canCollect(row) {
    if (row?.channel !== "https" || !/^run_[0-9a-f]{32}$/.test(value("run-id"))) return false;
    if (receipt) return receipt.row === row && receipt.check === row[locationCheck] &&
      receipt.capsule_id === value("capsule") && receipt.run_id === value("run-id") && !receipt.collected;
    // A saved run can still be collected when the last submission used up the allocation.
    return currentReview(row) && preview.pending_runs?.includes(value("run-id")) === true;
  }

  function syncPendingRun(row) {
    const run = value("run-id");
    if (canCollect(row)) {
      pendingRun = {run, name:row.name, root:row.root_id, account:row.account};
    } else if (pendingRun) {
      // Remember an uncollected ID across an outage, but never show it for a different account.
      const peer = row || state.rootTargets.find(item => item.name === pendingRun.name);
      if (run !== pendingRun.run || receipt?.collected ||
          capsules.some(item => item.capsule_id === value("capsule") && item.runs.includes(run))) {
        pendingRun = null;
      } else if (peer?.account && (peer.account !== pendingRun.account || peer.root_id !== pendingRun.root)) {
        field("run-id").value = "";
        pendingRun = null;
      }
    }
  }

  function leaveAssetRequest() {
    assetVisit++;
    if (receipt) receipt.assetRequest = null;
    field("request-assets").hidden = field("request-assets").disabled = true;
  }

  // A local result lookup may restore a missing-assets action after sign-in.
  // It never contacts the peer. The explicit request rechecks both records and access.
  function historyAssetRequest(capsule, run) {
    const row = selectedLocation(), previous = receipt;
    const submitted = previous?.assetRequest === "submitted";
    if (previous) previous.assetRequest = null;
    if (row?.channel !== "https" || $("#page-analysis").hidden || preview?.pending_runs?.includes(run) ||
        !validJob({capsule_id:capsule, run_id:run, state:"failed"})) return;
    const identity = locationIdentity(row), check = row[locationCheck], visit = assetVisit;
    return ({code, detail}) => {
      if (visit !== assetVisit || $("#page-analysis").hidden || selectedLocation() !== row ||
          identity !== locationIdentity(row) || row[locationCheck] !== check || receipt !== previous ||
          value("capsule") !== capsule || value("run-id") !== run ||
          code !== "environment_failed" || detail?.remote !== true || detail.status !== "failed" ||
          detail.run_id !== run || detail.capsule_id !== capsule || detail.root_id !== row.root_id ||
          detail.account !== row.account || detail.reason !== "asset_not_found" || !assetDigest(detail.asset_plan_sha256)) return;
      if (previous && (!previous.collected || previous.state !== detail.status || previous.reason !== detail.reason ||
          previous.asset_plan_sha256 !== detail.asset_plan_sha256)) return;
      receipt = {row, identity, check, target:{name:row.name, account:row.account, root_id:row.root_id},
        capsule_id:capsule, run_id:run, state:detail.status, reason:detail.reason, collected:true,
        asset_plan_sha256:detail.asset_plan_sha256, assetRequest:submitted ? "submitted" : "ready"};
      field("transfer").open = true;
    };
  }

  function canRequestAssets(row) {
    return row?.channel === "https" && !$("#page-analysis").hidden && receipt?.assetRequest === "ready" &&
      receipt.row === row && receipt.check === row[locationCheck] && receipt.identity === locationIdentity(row) &&
      receipt.capsule_id === value("capsule") && receipt.run_id === value("run-id");
  }

  async function requestAssets() {
    const row = selectedLocation(), collected = receipt;
    const current = () => receipt === collected && row === selectedLocation() && canRequestAssets(row);
    if (!current()) return;
    const {capsule_id, run_id, asset_plan_sha256} = collected;
    const question = L("向执行根管理员提交缺件请求？管理员可查看资产计划原件。不会重新发送胶囊或启动运行。",
      "Ask the administrator of the executing root for the missing assets? They can view the original asset plan. This will neither resend the capsule nor start a run.");
    if (!window.confirm([question, row.name + " · " + row.service_address, row.root_id + " · " + row.account,
        capsule_id, run_id, "SHA-256 " + asset_plan_sha256].join("\n")) || !current()) return;
    try {
      const reply = await request("request-assets", {run:run_id, target:row.name,
        expected_root_id:row.root_id, expected_account:row.account});
      if (!current()) return;
      if (reply?.submitted !== true || reply.target?.name !== row.name || reply.target.root_id !== row.root_id ||
          reply.target.account !== row.account || reply.run_id !== run_id || reply.capsule_id !== capsule_id ||
          reply.asset_plan_sha256 !== asset_plan_sha256) throw new Error("Unverified request");
      collected.assetRequest = "submitted";
    } catch (error) {
      if (!current()) return;
      if ((error.status === 401 && !error.code?.startsWith("remote_")) ||
          ["not_logged_in", "unauthorized", "invalid_token"].includes(error.code)) return signOutLocal();
      const failure = locationFailure(error.code === "target_changed" ? "remote_target_changed" : error.code);
      if (failure.invalid) {
        setLocationCheck(row, failure);
        notice = failure.message;
      } else if (["permission_denied", "forbidden", "asset_request_unavailable", "not_found"].includes(error.code)) {
        collected.assetRequest = null;
        notice = ["此运行现在无法提交缺件请求。请向执行根管理员核对资产和权限。",
          "A request is unavailable for this run. Check assets and access with the administrator of the executing root."];
      } else {
        notice = ["缺件请求尚未确认。可用原运行号手动重试。",
          "Asset request unconfirmed. You can retry manually with the same run ID."];
      }
    }
  }

  function renderDelegation() {
    const row = selectedLocation();
    if (preview?.target && !currentReview(row)) preview = null;
    if (!row || (receipt && (receipt.row !== row || receipt.check !== row[locationCheck] ||
        receipt.capsule_id !== value("capsule") || receipt.run_id !== value("run-id")))) receipt = null;
    if (receipt && receipt.identity !== locationIdentity(row)) receipt = null;
    if (retryRemote && (retryRemote.identity !== field("target").selectedOptions[0]?.dataset.identity ||
        retryRemote.capsule !== value("capsule"))) retryRemote = null;
    const waiting = preview?.pending_runs;
    updateRuns();
    const send = field("delegate"), collect = field("collect"), cancel = field("cancel-remote");
    send.hidden = send.disabled = !canDelegate(row) || Boolean(pending);
    send.textContent = waiting?.includes(value("run-id")) ? L("按原运行号重试", "Retry this pending run") :
      retryRemote ? L("用原请求号重试", "Retry with the same ID") :
      preview?.resume_from ? L("确认从远端断点继续", "Confirm remote resume") :
      waiting?.length ? L("确认并另发一次", "Confirm a new run") : L("确认并发送到远端", "Confirm and send to remote");
    collect.hidden = !canCollect(row);
    collect.disabled = collect.hidden || Boolean(polling && watch?.row);
    const ask = field("request-assets");
    ask.hidden = !canRequestAssets(row);
    ask.disabled = ask.hidden || busy;
    ask.textContent = L("向执行根管理员请求补齐资产", "Request assets from the executing root");
    cancel.hidden = cancel.disabled = collect.hidden || Boolean(receipt && !["queued", "started"].includes(receipt.state));
    const lines = [];
    if (receipt) {
      lines.push(`${receipt.target.name} · ${receipt.target.account} · ${L(...jobLabels[receipt.state])} · ${receipt.run_id}`);
      if (receipt.collected) lines.push(receipt.state === "succeeded"
        ? L("已查收，可点击“查询结果”。", "Collected. Select Look up result.")
        : L("已收回运行记录，没有成功结果。", "Run record collected. No successful result."));
    }
    if (receipt?.assetRequest) {
      lines.push(L("运行时执行根缺少所需资产。", "The executing root lacked required assets at run time."));
      if (receipt.assetRequest === "submitted") lines.push(L("已提交缺件请求。补齐后请手动发起新运行。",
        "Asset request submitted. Start a new run manually once the assets are available."));
    }
    if (waiting?.length) {
      lines.push(waiting.length === 1 ? L("已填入待查收运行号。", "Pending run selected.") :
        L("有多条待查收记录，请在运行号中选择。", "Choose a pending run under Run ID."));
      lines.push(L("请手动查收以核实是否送达。", "Collect manually to check delivery."));
    }
    if (retryRemote && !busy && !send.hidden) lines.push(L("尚未确认递交。请核对后用原请求号重试。",
      "Submission unconfirmed. Review and retry with the same ID."));
    field("remote-status").textContent = lines.join("\n");
    field("remote-status").hidden = !lines.length;
  }

  async function remoteRun(action, epoch, pollItem = null) {
    const row = selectedLocation(), capsule = value("capsule"), run = value("run-id");
    const visit = assetVisit;
    const send = action === "delegate", cancel = action === "cancel-remote";
    if (!state.token || (send ? !canDelegate(row) || pending : !canCollect(row)) ||
        (cancel && receipt && !["queued", "started"].includes(receipt.state))) return;
    const identity = locationIdentity(row), check = row[locationCheck];
    const current = () => (!pollItem || (!busy && watching(pollItem))) && epoch === state.sessionEpoch && row === selectedLocation() &&
      identity === locationIdentity(row) && check === row[locationCheck] &&
      capsule === value("capsule") && run === value("run-id");
    const target = {target:row.name, expected_root_id:row.root_id, expected_account:row.account};
    const who = `${row.name} · ${row.service_address}\n${row.root_id} · ${row.account}`;
    let args = {...target, run};
    if (send) {
      const resume = preview.pending_runs?.includes(run);
      let detail = resume ? "\n" + L("按原运行号重试 ", "Retry pending run ") + run : "";
      if (preview.retain_forms) detail += "\n" + retentionLabel() + " · " + retentionNote();
      if (preview.resume_from) detail += "\n" + resumeDetails(preview.resume_from, preview.reused_steps) +
        L(" · 剩余步骤 ", " · Remaining steps ") + preview.steps;
      const question = L("确认免费发送以下冻结胶囊并运行？将发送全部原始输入、图、算子源码、资产计划及其来源信息，不含资产文件。",
        "Send this frozen capsule and run it for free? This sends all raw inputs, the graph, operator source and the asset plan with its sources. Asset files are excluded.");
      if (!window.confirm(`${question}\n${who}\n${capsule}\n${preview.plan_bytes} B` + detail) || !current() || !canDelegate(row)) return;
      args = {...target, capsule, confirmation:preview.confirmation, ...retentionArgs(preview.retain_forms)};
      if (preview.resume_from) args.resume_from = preview.resume_from;
      if (resume) args.run = run;
      else {
        const source = preview.resume_from;
        const same = retryRemote && retryRemote.source === source && retentionMatches(retryRemote, preview.retain_forms);
        retryRemote = {identity, capsule, source, ...retentionArgs(preview.retain_forms), id:same ? retryRemote.id : newRequestId()};
        args.request_id = retryRemote.id;
      }
    } else if (cancel && (!window.confirm(L("请求取消这次远端运行？", "Request cancellation of this remote run?") +
        "\n" + who + "\n" + run) || !current())) return;
    try {
      const reply = await request(action, args);
      if (!current()) return;
      const terminal = ["succeeded", "failed", "cancelled"].includes(reply?.state);
      if (!validJob(reply) || reply.target?.name !== row.name || reply.target.root_id !== row.root_id ||
          reply.target.account !== row.account || reply.capsule_id !== capsule || (args.run && reply.run_id !== args.run) ||
          (send && !retentionMatches(reply, args.retain_forms)) ||
          (reply.progress !== undefined && !validProgress(reply.progress)) ||
          (action === "collect" && reply.collected !== terminal)) throw new Error("Invalid run receipt");
      if (send) {
        retryRemote = null;
        field("retain-forms").checked = false;
        clearResult();
        field("run-id").value = reply.run_id;
      }
      preview = null;
      if (!pollItem && (send || !receipt)) setLocationCheck(row, {
        message:["已收到远端运行回执。可重新核对剩余额度。", "Run receipt received. Check access for remaining quota."]});
      const collected = action === "collect" && terminal;
      const missing = collected && reply.state === "failed" && reply.reason === "asset_not_found" &&
        assetDigest(reply.asset_plan_sha256) && visit === assetVisit && !$("#page-analysis").hidden;
      receipt = {...reply, row, check:row[locationCheck], identity, collected, assetRequest:missing ? "ready" : null};
      follow(receipt, row);
      if (receipt.collected) {
        const saved = capsules.find(item => item.capsule_id === capsule);
        if (saved && !saved.runs.includes(run)) saved.runs.push(run);
        updateRuns();
      }
    } catch (error) {
      if (!current()) return;
      if ((error.status === 401 && !error.code?.startsWith("remote_")) ||
          ["not_logged_in", "unauthorized", "invalid_token"].includes(error.code)) return signOutLocal();
      if (send && (error instanceof TypeError || error.code === "request_in_progress" ||
          ["remote_timeout", "remote_unreachable", "analysis_io_error", "storage_error"].includes(error.code) ||
          error.status === 408 || error.status >= 500)) return;
      if (!send && watch?.row === row && watch.run === run && interrupted(error)) {
        watch.misses++;
        if (cancel) notice = ["未确认取消，正在查询原运行号。", "Cancellation unconfirmed. Checking the same run ID."];
        return;
      }
      if (!send && error.code === "not_found" && preview?.pending_runs?.includes(run)) {
        notice = canDelegate(row)
          ? ["远端没有这条运行记录。确认后可按原运行号重试。", "No record on the remote root. Confirm to retry this pending run."]
          : ["远端没有这条运行记录。请重新核对计算授权和额度。", "No record on the remote root. Check access and quota again."];
        return;
      }
      preview = null;
      const failure = locationFailure(error.code === "target_changed" ? "remote_target_changed" : error.code);
      setLocationCheck(row, failure);
      if (failure.invalid || ["permission_denied", "forbidden", "request_conflict"].includes(error.code)) {
        receipt = retryRemote = null;
      }
      notice = failure.invalid ? failure.message :
        error.code === "permission_denied" ? ["无法确认计算授权，请重新核对。", "Check compute access again."] :
        ["未核实远端回执。请重新核对计划和授权。", "Remote receipt unverified. Check plan and access again."];
    }
  }

  function renderPreview() {
    renderDelegation();
    const scope = field("scope");
    scope.hidden = !preview;
    scope.textContent = "";
    if (!preview) return;
    const inputs = preview.inputs.map(item => `${item.id}: ${item.bytes} B`).join(", ");
    const operators = preview.operators.map(bindingLabel).join(", ");
    scope.textContent = [
      ...(preview.unsupported_operators?.length ? [executionUnavailable()] : []),
      ...(preview.retain_forms ? [retentionLabel()] : []),
      preview.capsule_id,
      ...(preview.target && reviewed?.row.channel === "https" ? [reviewed.row.service_address] : []),
      ...(preview.resume_from ? [resumeDetails(preview.resume_from, preview.reused_steps),
        L("剩余步骤 ", "Remaining steps ") + preview.steps] :
        preview.steps ? [L("算子步数 ", "Operator steps ") + preview.steps] : []),
      preview.target ? `${preview.target.name} · ${preview.target.root_id}\n${accessSummary(preview.target.account, preview)}`
        : L("仅在本根核验，未联系远端，费用未知。", "Verified here only. No peer contacted; cost unknown."),
      L(`冻结计划：${preview.plan_bytes} 字节（不含传输开销）`,
        `Frozen plan: ${preview.plan_bytes} bytes before transport overhead`),
      L(`全部原始输入：${preview.input_bytes} 字节`, `All raw inputs: ${preview.input_bytes} bytes`), inputs,
      L("包括图、参数、文件清单及以下算子的源码与元数据：",
        "Includes graph, parameters, manifest and source and metadata for:"), operators,
      L("包含资产计划及其来源信息。", "Includes the asset plan with its sources."),
      L("不含运行结果、资产文件、运行环境或解释器。",
        "Excludes results, asset files, environments and interpreter."),
      L("冻结修订：", "Frozen revision: ") + preview.revision,
    ].join("\n");
  }

  function setOperators(data) {
    catalog = data;
    const options = (data?.operators || []).map(op => new Option(bindingLabel(op), JSON.stringify(operatorBinding(op))));
    field("operator").replaceChildren(...options);
    field("operator").disabled = !options.length;
    renderOperator();
  }

  function renderOperator() {
    const op = catalog?.operators?.[field("operator").selectedIndex];
    const description = op && operatorDescription(catalog, op);
    field("description").textContent = !catalog ? "" : op ?
      [description?.[currentLanguage()] || op.operator_id, operatorScope(catalog, op)].filter(Boolean).join(" · ") :
      operatorConflict(catalog) || L("未找到匹配的算子。", "No matching operators.");
    field("operator-meta").textContent = op ? pretty(op) : "";
  }

  function canLinkFiles() {
    return Boolean(state.token && ["admin", "owner"].includes(state.account?.role) &&
      (!state.account.status || state.account.status === "active"));
  }

  function setFiles(data) {
    checkedFiles = data;
    savedPlanId = "";
    savedPlanEdited = false;
    const sources = field("sources");
    sources.replaceChildren();
    if (canLinkFiles() && data?.files.some(item => !item.verified)) {
      const seen = new Set();
      for (const item of data.files) {
        const digest = item.selector.sha256;
        if (seen.has(digest)) continue;
        seen.add(digest);
        const label = document.createElement("label");
        label.textContent = item.mount + " · " + digest;
        const source = document.createElement("input");
        source.dataset.digest = digest;
        source.autocomplete = "off";
        source.spellcheck = false;
        source.placeholder = item.mount;
        label.appendChild(source);
        sources.appendChild(label);
        const clear = !item.verified && addReferencePicker(sources, item, {
          path: () => source.value || item.mount,
          current: () => checkedFiles === data && canLinkFiles(),
          saved: path => { source.value = path; },
          sync: sending => { source.readOnly = sending; syncLinkButton(); },
        });
        source.oninput = () => {
          if (clear) clear();
          syncLinkButton();
        };
      }
    }
    renderFiles();
  }

  function syncLinkButton() {
    const inputs = field("sources").querySelectorAll("input[data-digest]");
    const eligible = canLinkFiles() && inputs.length > 0;
    field("link-controls").hidden = !eligible;
    field("link").disabled = !eligible || Array.from(inputs).some(input => !input.value.trim()) ||
      Boolean(field("sources").querySelector('.reference-picker[data-blocking="true"]'));
  }

  function canSaveCapsulePlan() {
    return Boolean(state.token && checkedFiles?.capsule_id && checkedFiles.capsule_id === value("capsule") &&
      checkedFiles.files.some(item => !item.verified));
  }

  async function saveCapsulePlan(epoch) {
    const checked = checkedFiles;
    const capsule = checked.capsule_id;
    const outcome = await executeCommand("asset.resolve", {capsule, save: true});
    if (epoch !== state.sessionEpoch || checked !== checkedFiles || capsule !== value("capsule")) return;
    if (outcome?.ok === false && outcome.error) throw outcome.error;
    const result = outcome?.result, plan = result?.plan;
    const verified = outcome?.ok === true && await checkedCapsuleAssetPlan(result, capsule);
    if (epoch !== state.sessionEpoch || checked !== checkedFiles || capsule !== value("capsule")) return;
    const files = plan?.source?.files;
    if (!verified || files.length !== checked.files.length ||
        !checked.files.every(item => files.some(file => file.id === item.id && file.mount === item.mount &&
          file.selector?.sha256 === item.selector.sha256) &&
          plan.entries.some(entry => entry.id === item.id && entry.sha256 === item.selector.sha256))) {
      notice = ["无法确认已保存的计划。请在资产页核对胶囊号和文件。",
        "Could not confirm the saved plan. Check the capsule ID and files on the Assets page."];
      return;
    }
    savedPlanId = plan.plan_id;
    savedPlanEdited = result.local_edits;
    notice = null;
  }

  function renderFiles() {
    syncLinkButton();
    const offer = canSaveCapsulePlan();
    field("plan-help").hidden = !offer;
    field("save-plan").disabled = !offer || busy || Boolean(savedPlanId);
    field("save-plan").textContent = savedPlanId ? L("已保存资产计划", "Asset plan saved") :
      L("保存胶囊资产计划", "Save capsule asset plan");
    field("plan-note").textContent = !offer ? "" : savedPlanId ?
      L("请将下方计划编号交给本根管理员核对和部署。部署后请再点“检查胶囊所需文件”，确认已核验后重新运行。",
        "Give this plan ID to the administrator of this root to review and deploy on the Assets page. After deployment, check the capsule files again and start a new run.") :
      L("保存后，本根管理员可以在资产页查看文件需求。计划不含输入数据或运行结果，保存不会部署文件。",
        "An administrator on this root can review the saved plan on the Assets page. Saving excludes input data and results and does not deploy files.");
    if (offer && savedPlanEdited) field("plan-note").textContent = L(
      "已保留本地副本的修改。", "Your edits to the local copy were kept. ") + field("plan-note").textContent;
    field("plan-id").hidden = !offer || !savedPlanId;
    field("plan-id").textContent = offer ? savedPlanId : "";
    const panel = field("file-list");
    panel.hidden = !checkedFiles;
    panel.textContent = "";
    if (!checkedFiles) return;
    const scope = checkedFiles.capsule_id || L("本地表格算子库", "Local table library");
    const rows = checkedFiles.files.map(item => {
      const status = item.verified ? L("已核验", "Verified") : L("未通过核验", "Unverified") + " · " + item.error;
      return `${item.mount} · ${status}\nSHA-256 ${item.selector.sha256}`;
    });
    if (!rows.length) rows.push(L("无需额外文件。", "No additional files required."));
    if (!checkedFiles.capsule_id && canLinkFiles()) {
      rows.push(L("这里仅核验当前算子库。为其他账户补齐胶囊文件，请在资产页按对方提供的计划编号查找。",
        "This check covers the current library only. For another account’s capsule, find their plan ID on the Assets page."));
    } else if (!offer && !canLinkFiles() && checkedFiles.files.some(item => !item.verified)) {
      rows.push(L("请联系本根管理员补齐文件，再重新核验。", "Ask an administrator to supply the files, then check again."));
    }
    panel.textContent = [scope, ...rows].join("\n");
  }

  function renderStatus() {
    const retain = field("retain-forms");
    retain.nextElementSibling.textContent = retentionLabel();
    field("retention-note").textContent = retentionNote();
    retain.disabled = !!pending;
    if (pending) retain.checked = !!pending.args.retain_forms;
    renderInput();
    renderStepStatus();
    renderRecovery();
    renderJobs();
    renderOperator();
    renderFiles();
    renderPreview();
    renderWatch();
    renderCheckpoint();
    showHistoryWarning(field("saved-warning"), unavailableSaves);
    showHistoryWarning(field("matches-warning"), unavailableMatches);
    for (const option of field("saved").querySelectorAll("option[disabled]")) {
      option.text = L("修订暂时无法核验，请刷新或重新选择", "Revision unavailable. Refresh or choose another revision.") + " · " + option.value;
    }
    for (const option of field("saved").querySelectorAll("option[data-current]")) {
      option.text = L("最新保存", "Latest save") + " · " + graphNames.get(option.value) + " · " + option.value;
    }
    for (const option of field("matches").querySelectorAll("option")) {
      const name = graphNames.get(option.dataset.revision) || option.dataset.revision;
      option.text = option.value ? `${L(...resultLabels[option.dataset.status])} · ${name} · ${option.value}` :
        L("选择一条运行记录", "Choose a run");
    }
    field("chart").alt = L("各组均值", "Group means");
    field("step-chart").alt = field("output-chart").alt = field("chart").alt;
    field("status").textContent = [notice && L(...notice), cannotRun(value("capsule")) && executionUnavailable()]
      .filter(Boolean).join("\n");
  }

  function cannotRun(id) {
    return Boolean(id && ((preview?.capsule_id === id && preview.unsupported_operators?.length) ||
      capsules.some(row => row.capsule_id === id && row.run_supported === false) ||
      state.capsules.some(row => row.capsule_id === id && row.run_supported === false)));
  }

  function update() {
    const group = value("group"), measure = value("value");
    const regional = Boolean(regionNode(graph));
    for (const name of ["group", "value"]) showStringHint(field(name), column(name), true);
    field("conflict").hidden = !conflict;
    field("newer").textContent = conflict?.revision || "";
    field("comparison").hidden = !conflict?.graph;
    field("comparison").textContent = conflict?.graph ? pretty(conflict.graph) : "";
    field("adopt").disabled = !conflict?.graph;
    field("controls").disabled = field("refresh").disabled = busy;
    field("file").disabled = !inputLimit;
    field("mode").disabled = !example;
    field("m49").disabled = !regionBinding;
    field("region-hint").hidden = !regional;
    field("quick").hidden = field("quick-hint").hidden = regional || fromStorage();
    const selected = value("saved");
    const needsOpen = Boolean(selected && selected !== (revision || baseRevision));
    const missingRevision = selected && !graphNames.has(selected);
    field("open").disabled = !selected || missingRevision;
    field("open-hint").hidden = !needsOpen || missingRevision;
    field("open-match").disabled = !value("matches") || Boolean(field("matches").selectedOptions[0]?.dataset.steps);
    field("find").disabled = !group || !measure || group === measure;
    const canBuild = Boolean(example && (!regional || regionBinding));
    field("save").disabled = !canBuild || !graph || field("find").disabled || Boolean(conflict);
    field("keep").disabled = !canBuild || !conflict?.graph || field("find").disabled;
    field("quick").disabled = Boolean(pending) || field("quick").hidden || !example || field("save").disabled || !value("csv");
    field("build").disabled = !canBuild || needsOpen || missingRevision || !revision || !(fromStorage() ? selectedCSV : value("csv"));
    const unavailable = !value("capsule") || cannotRun(value("capsule"));
    field("preview").disabled = !value("capsule");
    field("capsule-files").disabled = unavailable;
    field("queue").disabled = field("run").disabled = Boolean(pending) || unavailable;
    const location = selectedLocation();
    syncPendingRun(location);
    field("review").disabled = unavailable || !location;
    field("lookup").disabled = !value("capsule") || !value("run-id");
    field("revision").textContent = revision || "—";
    field("graph").textContent = graph ? pretty(graph) : "";
    renderStatus();
  }

  function offerChoice(picker) {
    const prompt = new Option("", "", true, true);
    prompt.disabled = true;
    picker.prepend(prompt);
    picker.selectedIndex = 0;
  }

  function renderStepStatus() {
    const button = field("load-steps");
    field("log-json").previousElementSibling.textContent = L("查看 JSON 计算日志","View JSON computation log");
    button.disabled = !stepTarget || readingSteps || busy;
    button.setAttribute("aria-expanded", String(Boolean(stepRows)));
    button.textContent = readingSteps ? L("正在读取…", "Loading…") :
      stepRows ? L("收起步骤", "Hide steps") : L("查看运行步骤", "View steps");
    const matches = stepTarget?.matches?.join(", ");
    const output = field("output-names").options[0], step = field("step").options[0];
    field("step-status").textContent = stepError ? L(...stepError) : matches ? L(
      `按列匹配的分组节点为 ${matches}。可在画布中核对原修订的连线。`,
      `Your columns match ${matches}. Check the original revision on the canvas.`) : step?.value === "" ? L(
      "有多个分组节点。请在画布中核对结果修订的连线，确认最终结果来自哪个节点。",
      "Several steps group data. Check the connections in the result revision on the canvas to identify the source.") : "";
    if (output?.value === "") output.text = L("选择本次运行的输出", "Choose a run output");
    if (step?.value === "") step.text = matches ? L("有多个匹配，请选择步骤", "Multiple matches. Choose a step") :
      L("请选择步骤", "Choose a step");
    field("step-resume").hidden = !stepReuse;
    field("step-resume").textContent = stepReuse ? resumeDetails(stepReuse.run, stepReuse.count) : "";
    if (stepReuse) for (const option of field("step").options) {
      const index = stepRows.findIndex(row => row.id === option.value);
      if (index >= 0 && index < stepReuse.count) {
        option.text = (index + 1) + " · " + option.value + L(" · 复用", " · Reused");
      }
    }
  }

  function resetSteps(target = null) {
    stepTarget = target;
    stepRows = stepError = stepReuse = null;
    field("log-json").textContent = "";
    field("log-json").closest("details").open = false;
    readingSteps = false;
    for (const key of ["revision", "capsule", "run"]) {
      field("result-" + key).textContent = target?.[key] || "";
    }
    field("steps").hidden = !target;
    field("step-detail").hidden = true;
    clearChartPreview("step");
    field("step-digests").open = false;
    field("step-port-digest").textContent = "";
    field("step").replaceChildren();
    field("step-output").replaceChildren();
    for (const name of ["value", "operator", "version", "source-sha256", "metadata-sha256", "outputs-sha256"]) {
      field("step-" + name).textContent = "";
    }
    renderStepStatus();
  }

  function clearChartPreview(prefix) {
    const image = field(prefix + "-chart"), source = field(prefix + "-source");
    image.onerror = null;
    if (image.hasAttribute("src")) URL.revokeObjectURL(image.src);
    image.removeAttribute("src");
    image.hidden = source.hidden = field(prefix + "-chart-error").hidden = true;
    source.open = false;
    field(prefix + "-labels").textContent = "";
    const raw = field(prefix + "-value");
    if (source.contains(raw)) source.before(raw);
  }

  function renderOutputValue(prefix, data, allowChart) {
    clearChartPreview(prefix);
    const raw = field(prefix + "-value");
    raw.textContent = typeof data === "string" ? data : pretty(data);
    if (!allowChart || typeof data !== "string" || !data.startsWith("<svg ")) return;

    // Named exports carry values without port types. Only preview a verified static bar chart.
    let svg;
    try {
      svg = staticChart(data);
    } catch {
      return;
    }
    const labels = Array.from(svg.querySelectorAll("g > title"), item => item.textContent);
    if (!labels.length || !svg.querySelector("g > rect")) return;
    const image = field(prefix + "-chart"), source = field(prefix + "-source");
    const error = field(prefix + "-chart-error");
    field(prefix + "-labels").textContent = labels.join(" · ");
    source.append(raw);
    source.hidden = false;
    try {
      const url = URL.createObjectURL(new Blob([data], {type: "image/svg+xml;charset=utf-8"}));
      // The browser can display an SVG even when the optional decode() API rejects.
      image.onerror = () => {
        if (image.src !== url) return;
        URL.revokeObjectURL(url);
        image.removeAttribute("src");
        image.hidden = true;
        error.hidden = false;
      };
      image.src = url;
      image.hidden = false;
    } catch {
      error.hidden = false;
    }
  }

  function renderStepOutput() {
    const step = stepRows.find(row => row.id === value("step")), port = field("step-output").value;
    if (!step) return;
    const kept = Object.hasOwn(step.outputs, port);
    const hash = step.port_sha256?.[port];
    field("step-port-digest").textContent = hash ? "SHA-256 " + hash : "";
    const data = kept ? step.outputs[port] :
      L("实值未保留。若需完整审计，请从头复算并勾选“保留每步 Form”。",
        "Value not retained. For a complete audit, run from the start and choose to keep every step’s Forms.");
    renderOutputValue("step", data, tableOperator(step.operator, "chart.bar") && port === "svg");
  }

  function renderStep() {
    const step = stepRows.find(row => row.id === value("step"));
    if (!step) return;
    field("step-operator").textContent = step.operator.operator_id;
    field("step-version").textContent = libraryLabel(step.operator);
    for (const name of ["source", "metadata", "outputs"]) {
      field("step-" + name + "-sha256").textContent = step[name + "_sha256"];
    }
    field("step-output").replaceChildren(...Object.keys(step.port_sha256 || step.outputs).map(port => new Option(port, port)));
    if (groupingOperator(step.operator) && Object.hasOwn(step.outputs, "groups")) field("step-output").value = "groups";
    else if (Object.keys(step.outputs).length) field("step-output").value = Object.keys(step.outputs)[0];
    renderStepOutput();
  }

  function validStepOutputs(step, audit, declared) {
    const map = obj => obj && typeof obj === "object" && !Array.isArray(obj);
    if (![step.outputs_sha256, step.source_sha256, step.metadata_sha256].every(assetDigest) ||
        !map(step.outputs)) return false;
    const hashes = step.port_sha256;
    if (hashes === undefined ? audit : !map(hashes) || !Object.values(hashes).every(assetDigest)) return false;
    const ports = Object.keys(hashes || step.outputs);
    if (!ports.length || (declared && (Object.keys(declared).length !== ports.length ||
        !ports.every(port => Object.hasOwn(declared, port))))) return false;
    return (!audit || Object.keys(step.outputs).length === ports.length) &&
      Object.keys(step.outputs).every(port => ports.includes(port));
  }

  // The root verifies the steps against the frozen plan. Bind the reply to the verified export.
  function matchingSteps(record, selected) {
    if (record?.status !== "succeeded" || record.capsule_id !== selected.capsule || record.run_id !== selected.run ||
        (record.retain_forms !== undefined && record.retain_forms !== true) ||
        record.revision !== selected.revision || record.result_sha256 !== selected.result_sha256 ||
        !record.result || typeof record.result !== "object" || Array.isArray(record.result) ||
        Object.keys(record.result).length !== Object.keys(selected.outputs).length ||
        !Array.isArray(record.steps) || !record.steps.length) return false;
    if ((record.resume_from !== undefined || record.reused_steps !== undefined) &&
        (typeof record.resume_from !== "string" || !/^run_[0-9a-f]{32}$/.test(record.resume_from) ||
          record.resume_from === selected.run || !Number.isSafeInteger(record.reused_steps) ||
          record.reused_steps < 1 || record.reused_steps > record.steps.length)) return false;
    for (const [key, output] of Object.entries(selected.outputs)) {
      if (!Object.hasOwn(record.result, key) || JSON.stringify(record.result[key]) !== JSON.stringify(output)) return false;
    }
    const ids = new Set();
    const text = s => typeof s === "string" && s.length > 0;
    for (const step of record.steps) {
      if (!text(step?.id) || ids.has(step.id) || step.status !== "succeeded" ||
          !validBinding(step.operator) || !validStepOutputs(step, record.retain_forms) ||
          Boolean(step.port_sha256) !== Boolean(record.steps[0].port_sha256)) return false;
      ids.add(step.id);
    }
    return !selected.matches || selected.matches.every(id => record.steps.some(step =>
      step.id === id && groupingOperator(step.operator) && Array.isArray(step.outputs.groups)));
  }

  function showSteps(record, selected) {
    stepRows = record.steps;
    if (record.resume_from) stepReuse = {run:record.resume_from, count:record.reused_steps};
    field("step").replaceChildren(...stepRows.map((step, index) =>
      new Option(`${index + 1} · ${step.id}`, step.id)));
    const multipleGroups = selected.grouped && !selected.matches &&
      stepRows.filter(step => groupingOperator(step.operator)).length > 1;
    if (selected.matches?.length > 1 || multipleGroups) offerChoice(field("step"));
    else {
      if (selected.matches?.length === 1) field("step").value = selected.matches[0];
      renderStep();
    }
    displayRunLog(field("log-json"), record);
    field("step-detail").hidden = false;
    renderStepStatus();
  }

  async function toggleSteps() {
    if (!stepTarget || busy || readingSteps || !state.token) return;
    if (stepRows) return resetSteps(stepTarget);
    if (stepTarget.cached) {
      const {cached} = stepTarget;
      delete stepTarget.cached;
      return showSteps(cached, stepTarget);
    }
    const selected = stepTarget, epoch = state.sessionEpoch;
    const {capsule, run} = selected;
    const current = () => epoch === state.sessionEpoch && selected === stepTarget &&
      capsule === value("capsule") && run === value("run-id");
    stepError = null;
    readingSteps = true;
    renderStepStatus();
    try {
      const record = await request("result", {capsule, run});
      if (!current()) return;
      let matched = matchingSteps(record, selected);
      const legacy = matched && record.steps[0].port_sha256 === undefined;
      if (legacy) {
        const plan = await request("preview", {capsule, expanded:true});
        if (!current()) return;
        matched = plan.capsule_id === capsule && plan.revision === selected.revision &&
          validPreview(plan) && allowsLegacyRecords(plan);
      }
      matched = matched && await validFileDigests(record, null, legacy);
      if (!current()) return;
      if (!matched) {
        stepError = ["步骤记录与这次运行不匹配，请重新查询结果。",
          "The steps do not match this run. Look up the result again."];
        return;
      }
      showSteps(record, selected);
    } catch (error) {
      if (!current()) return;
      if (error.status === 401 || ["not_logged_in", "unauthorized", "invalid_token"].includes(error.code)) return signOutLocal();
      stepError = error.status === 403 || ["forbidden", "permission_denied"].includes(error.code) ?
        ["当前账户无法查看运行步骤。", "This account cannot view run steps."] :
        ["无法读取运行步骤，请重试。", "Could not load run steps. Try again."];
    } finally {
      if (current()) {
        readingSteps = false;
        renderStepStatus();
      }
    }
  }

  function clearResult() {
    resetSteps();
    clearGroupedFiles(field);
    namedOutputs = null;
    field("named").hidden = true;
    field("output-names").replaceChildren();
    clearChartPreview("output");
    field("output-value").textContent = "";
    for (const link of field("named").querySelectorAll("a[href]")) {
      URL.revokeObjectURL(link.href);
      link.removeAttribute("href");
    }
  }

  function reset() {
    example = graph = notice = preview = conflict = pending = null;
    field("retain-forms").checked = false;
    reviewed = retryRemote = receipt = pendingRun = checkpoint = polling = null;
    stopWatch();
    jobNotice = null;
    field("queue-panel").open = false;
    field("transfer").open = false;
    unavailableSaves = 0;
    setJobs([], "");
    baseRevision = "";
    libraryInfo = regionBinding = null;
    graphNames.clear();
    field("mode").value = "standard";
    field("library").open = false;
    setOperators(null);
    setFiles(null);
    importedCSV = inputLimit = activeRead = null;
    field("source").value = "browser";
    field("copy").open = false;
    clearInput();
    field("drop").classList.remove("dragging");
    revision = "";
    capsules = [];
    clearMatches();
    busy = false;
    for (const el of field("controls").querySelectorAll("input,textarea")) el.value = "";
    field("target").disabled = true;
    for (const name of ["saved", "capsules", "runs", "target"]) field(name).replaceChildren();
    clearResult();
    update();
  }

  function clearMatches() {
    unavailableMatches = 0;
    field("history").hidden = true;
    field("matches").replaceChildren();
  }

  function selectCapsule(id) {
    stopWatch();
    field("retain-forms").checked = false;
    checkpoint = preview = null;
    setFiles(null);
    clearResult();
    field("capsule").value = id;
    field("run-id").value = "";
    updateRuns();
  }

  function updateRuns() {
    const runs = capsules.find(row => row.capsule_id === value("capsule"))?.runs || [];
    const waiting = preview?.pending_runs || [];
    field("runs").replaceChildren(
      ...waiting.map(run => new Option(L("待查收", "Pending collection"), run)),
      ...runs.filter(run => !waiting.includes(run)).map(run => new Option(run, run)));
  }

  function openGraph(source, saved = "", columns = null) {
    const nodes = source?.nodes;
    const find = name => Array.isArray(nodes) && nodes.find(n => tableOperator(n.operator, name));
    const region = regionNode(source);
    const group = region || find("table.group"), plot = find("chart.bar"), report = find("report.summary");
    const groups = `${group?.id}.form`;
    const key = csvKey(source);
    if (!key || !group || !plot || !report || nodes.length !== 3 ||
        !nodes.every(n => FORM_TABLE_RELEASES.includes(n.operator.library_version)) ||
        group.inputs?.csv !== `input.${key}` || plot.inputs?.groups !== groups || report.inputs?.groups !== groups ||
        source.outputs?.chart !== `${plot.id}.svg` || source.outputs.report !== `${report.id}.report` ||
        Object.keys(source.outputs).length !== 2 ||
        typeof group.params?.[region ? "column" : "group"] !== "string" || typeof group.params.value !== "string") {
      throw new Error(L("这里只能编辑 CSV 分组分析图。", "Only CSV group analysis graphs can be edited here."));
    }
    graph = structuredClone(source);
    if (columns) syncColumns(columns);
    revision = baseRevision = saved;
    conflict = null;
    field("mode").value = region ? "m49" : "standard";
    for (const name of ["group", "value"]) field(name).value = column(name);
    selectCapsule("");
  }

  function syncColumns(changes) {
    const params = groupParams();
    const region = regionNode(graph);
    for (const [name, value] of Object.entries(changes)) {
      params[region && name === "group" ? "column" : name] = value;
    }
    revision = "";
  }

  function canImportCSV() {
    return Boolean(state.token && inputLimit && !fromStorage() && !$("#page-analysis").hidden && (!busy || activeRead));
  }

  async function importCSV(transfer = null) {
    const picker = field("file");
    if (!canImportCSV() || (!transfer && !picker.files.length)) return;
    const epoch = state.sessionEpoch;
    // A newer drop may supersede a pending disk read even while the form is disabled.
    const read = {};
    activeRead = read;
    const current = () => epoch === state.sessionEpoch && activeRead === read;
    busy = true;
    importedCSV = null;
    field("copy-path").value = "";
    inputMessage = null;
    field("csv").value = "";
    clearMatches();
    selectCapsule("");
    notice = ["正在本机读取…", "Reading locally…"];
    update();
    try {
      const files = transfer ? transfer.files : picker.files;
      const items = Array.from(transfer?.items || []).filter(item => item.kind === "file");
      if (files.length !== 1 || items.length > 1 || items[0]?.webkitGetAsEntry?.()?.isDirectory) {
        notice = ["请一次选择一个 CSV 文件。无法读取文件夹或链接。",
          "Choose one CSV file at a time. Folders and links are not supported."];
        return;
      }
      const file = files[0];
      if (file.size > inputLimit) { notice = tooLarge; return; }
      if (transfer) {
        picker.files = files;
        syncLocalFile(picker);
      }
      const bytes = await file.arrayBuffer();
      if (!current()) return;
      const csv = new TextDecoder("utf-8", {fatal: true, ignoreBOM: true}).decode(bytes);
      if (!validInputText(csv)) {
        notice = ["请选择非空的 UTF-8 CSV 文件。", "Choose a non-empty UTF-8 CSV file."];
        return;
      }
      if (!csvJSON(csvKey() ?? "csv", csv)) { notice = tooLarge; return; }
      importedCSV = csv;
      field("copy-path").value = file.name;
      field("csv").value = csv;
      notice = ["已在本机读取，未上传。请核对两个列名。", "Loaded locally, not uploaded. Check both column names."];
    } catch {
      if (current()) notice = ["无法读取，请检查文件及 UTF-8 编码。", "Cannot read file. Check UTF-8 encoding."];
    } finally {
      if (current()) {
        activeRead = null;
        if (importedCSV === null) picker.value = "";
        busy = false;
        update();
      }
    }
  }

  async function selectGroupRun(record, submission, epoch) {
    const {group, value} = submission.args;
    const digest = source => contentDigest(new TextEncoder().encode(canonicalAssetPlan(source)));
    // A library update can change the quick graph while this page is open.
    let matched = false;
    try {
      let source = structuredClone(submission.template);
      source.nodes.find(node => tableOperator(node.operator, "table.group")).params = {group, value};
      if (await digest(source) !== record.revision) {
        if (epoch !== state.sessionEpoch) return;
        const saved = await request("show", {revision: record.revision});
        if (epoch !== state.sessionEpoch) return;
        source = saved.graph;
        const params = source.nodes.find(node => tableOperator(node.operator, "table.group"))?.params;
        if (saved.revision !== record.revision || regionNode(source) || params?.group !== group ||
            params.value !== value || await digest(source) !== record.revision) throw new Error("Invalid revision");
      }
      if (epoch !== state.sessionEpoch) return;
      openGraph(source, record.revision);
      matched = true;
    } catch (error) {
      if (epoch !== state.sessionEpoch) return;
      if (error.status === 401 || ["not_logged_in", "unauthorized", "invalid_token"].includes(error.code)) {
        signOutLocal();
        return;
      }
      revision = baseRevision = "";
    }
    selectCapsule(record.capsule_id);
    field("run-id").value = record.run_id;
    return matched;
  }

  function renderOutput() {
    const name = value("output-names");
    const selected = namedOutputs && Object.hasOwn(namedOutputs, name) ? namedOutputs[name] : "";
    renderOutputValue("output", selected, true);
  }

  async function showResult(capsule, run, epoch, executed = null) {
    if (executed) {
      if (executed.status !== "succeeded" || executed.capsule_id !== capsule || !run) {
        throw new Error("Invalid run identity");
      }
      // Keep the ID available for lookup even if the export request fails.
      field("run-id").value = run;
    }
    let record, display, named = false;
    try {
      record = await request("export", {capsule, run});
    } catch (error) {
      if (epoch !== state.sessionEpoch) return;
      if (error.code !== "unsupported_export") throw error;
      named = true;
      record = await request("export", {capsule, run, format: "json"});
    }
    if (epoch !== state.sessionEpoch) return;
    try {
      display = await displayExport(capsule, run, epoch, executed, record, named);
    } catch {
      if (epoch !== state.sessionEpoch) return;
      clearResult();
      syncResultStatus(capsule, run, "unverified");
      notice = ["下载文件核验失败。请用保留的运行号再次查询结果。",
        "Download verification failed. Use Look up result with the saved run ID."];
      return;
    }
    if (epoch === state.sessionEpoch && capsule === value("capsule") && run === value("run-id")) {
      const {log, ...details} = display;
      resetSteps({capsule, run, ...details, revision: record.revision, result_sha256: record.result_sha256});
      if (log) showSteps(log, stepTarget);
      syncResultStatus(capsule, run, "succeeded");
    }
  }

  async function displayExport(capsule, run, epoch, executed, record, named) {
    const selected = capsules.find(item => item.capsule_id === capsule);
    const match = field("matches").selectedOptions[0];
    if (record?.status !== "succeeded" || record.capsule_id !== capsule || record.run_id !== run ||
        !/^[0-9a-f]{64}$/.test(record.revision) || !/^[0-9a-f]{64}$/.test(record.result_sha256) ||
        (selected && selected.revision !== record.revision) ||
        (match?.value === run && match.dataset.capsule === capsule && match.dataset.revision !== record.revision) ||
        (executed && (record.result_sha256 !== executed.result_sha256 || record.revision !== executed.revision))) {
      throw new Error(L("未收到匹配的完整成功记录。", "No matching complete success record."));
    }
    const matches = match?.value === run && match.dataset.capsule === capsule && match.dataset.status === "succeeded"
      ? match.dataset.steps?.split(", ") : undefined;
    if (named) {
      const file = record.files?.["outputs.json"];
      const content = await verifiedContent(file, "application/json");
      if (epoch !== state.sessionEpoch) return;
      const outputs = parseAnalysisResult(content);
      if (Object.keys(record.files).length !== 1 || file.sha256 !== record.result_sha256 ||
          !outputs || typeof outputs !== "object" ||
          Array.isArray(outputs) || Object.keys(outputs).some(key =>
            !/^[A-Za-z0-9_][A-Za-z0-9_-]*(?:\.[A-Za-z0-9_][A-Za-z0-9_-]*)?$/.test(key))) {
        throw new Error(L("输出与运行记录不符。", "Outputs do not match the run record."));
      }
      if (!Object.keys(outputs).length) {
        const log = await request("result", {capsule, run});
        if (epoch !== state.sessionEpoch) return;
        if (!matchingSteps(log, {capsule, run, matches, outputs, revision:record.revision, result_sha256:file.sha256}) ||
            !await validFileDigests(log, {})) throw new Error("Mismatched computation log");
        if (epoch !== state.sessionEpoch) return;
        notice = ["没有写出器。已读取本次运行的计算日志。", "No writer. Loaded the computation log for this run."];
        return {outputs, matches, log};
      }
      namedOutputs = outputs;
      const picker = field("output-names");
      picker.replaceChildren(...Object.keys(outputs).map(key => new Option(key, key)));
      // A matching group alone cannot identify which final output the user wants.
      if (matches && picker.length > 1) offerChoice(picker);
      renderOutput();
      field("download-outputs").href = URL.createObjectURL(new Blob([content], {type: "application/json;charset=utf-8"}));
      field("named").hidden = false;
      notice = ["已读取图的全部最终输出。", "Loaded all final graph outputs."];
      return {outputs, matches};
    }
    const log = record.files?.["groups.json"] ? undefined : await request("result", {capsule, run});
    if (epoch !== state.sessionEpoch) return;
    const display = await showGroupedFiles(record, field, () => epoch === state.sessionEpoch, log);
    if (log && matches && !matchingSteps(log, {capsule, run, matches, outputs:display.outputs,
        revision:record.revision, result_sha256:record.result_sha256})) throw new Error("Mismatched log steps");
    if (epoch !== state.sessionEpoch) return;
    field("run-id").value = record.run_id;
    notice = ["已读取成功运行的结果。", "Loaded the successful run result."];
    return {...display, matches, grouped:true};
  }

  async function request(action, args = {}) {
    const outcome = await executeCommand(`analysis.${action}`, args);
    if (outcome?.ok !== true) throw (outcome?.ok === false && outcome.error) || new Error("Incomplete analysis response");
    return outcome.result;
  }

  async function changeTemplate(action, epoch) {
    const regional = value("mode") === "m49";
    const source = regional ? (await request("discover", regionBinding)).example : example;
    if (epoch !== state.sessionEpoch) return;
    if (!source || Boolean(regionNode(source.graph)) !== regional) {
      throw new Error(L("当前算子库无法提供这张图。", "This graph is unavailable in the installed library."));
    }
    openGraph(source.graph, "", {group: column("group"), value: column("value")});
    notice = ["已切换分组方式，CSV 和列名保持不变。", "Grouping method changed. CSV and column names are unchanged."];
    field("saved").value = "";
  }

  async function inspectFiles(action, epoch) {
    const link = action === "link";
    const prior = checkedFiles;
    const capsule = link ? prior?.capsule_id : action === "capsule-files" ? value("capsule") : null;
    const args = capsule ? {capsule} : {};
    if (link) {
      if (!canLinkFiles() || !prior || field("link").disabled || (capsule && capsule !== value("capsule"))) {
        throw new Error(L("请先重新核验文件。", "Check the files again first."));
      }
      const sources = {};
      for (const input of field("sources").querySelectorAll("input[data-digest]")) sources[input.dataset.digest] = input.value;
      const receipt = await request("link", {...args, sources: JSON.stringify(sources)});
      if (epoch !== state.sessionEpoch) return;
      if (receipt.capsule_id !== capsule || prior.files.some(file =>
          !receipt.files?.some(item => item.requirement_id === file.id && item.sha256 === file.selector.sha256))) {
        throw new Error(L("链接回执与核验清单不一致。", "The link receipt does not match the checked files."));
      }
    }
    setFiles(null);
    let data;
    try {
      data = await request("assets", args);
    } catch (error) {
      if (!link || error.status === 401) throw error;
      if (epoch === state.sessionEpoch) {
        notice = ["已收到硬链接回执，但复核失败。请在运行前重新检查文件。",
          "Files were linked, but verification failed. Check the files again before running."];
      }
      return;
    }
    if (epoch !== state.sessionEpoch) return;
    if (data.capsule_id !== capsule || !Array.isArray(data.files) || data.files.some(item =>
        typeof item.verified !== "boolean" || !/^[a-f0-9]{64}$/.test(item.selector?.sha256))) {
      throw new Error(L("文件核验结果与所选范围不一致。", "File check does not match the selected scope."));
    }
    setFiles(data);
    notice = null;
    if (link) {
      const verified = prior.files.every(expected => data.files.some(item =>
        item.id === expected.id && item.selector.sha256 === expected.selector.sha256 && item.verified));
      notice = verified ? ["文件已链接并核验，尚未运行。", "Files linked and verified. No run started."] :
        ["文件已链接，但未全部通过复核。请重新检查文件。", "Files were linked. Check the unverified files again."];
    }
  }

  async function perform(action) {
    if (busy || !state.token || (action === "group" && (regionNode(graph) || fromStorage()))) return;
    if (action === "collect" && polling && watch?.row) return;
    const source = action === "resume" && checkpoint;
    if (action === "resume") {
      renderCheckpoint();
      if (!source || field("resume").disabled) return;
      action = source.remote ? "review" : "submit";
    }
    if (action === "build" && field("build").disabled) return;
    if (action === "save-plan" && (!canSaveCapsulePlan() || savedPlanId)) return;
    if (["run", "submit", "review"].includes(action) && cannotRun(value("capsule"))) return;
    const reviewing = action === "review" && selectedLocation();
    const access = reviewing && reviewing[locationCheck];
    if (action === "review" && !reviewing) return refreshTargets();
    const inputAction = ["import-csv", "files", "inspect", "up"].includes(action);
    if (inputAction && (action === "import-csv" ? field(action).disabled : !fromStorage())) return;
    if (action === "keep" && !conflict?.graph) return;
    if (pending && ["run", "group", "submit"].includes(action)) return;
    const retry = action === "retry";
    const retainForms = retry ? pending?.args.retain_forms === true : field("retain-forms").checked;
    if (retry) {
      if (!canRetry()) return;
      action = pending.action;
    }
    // Opening another revision can change the JSON size even when the file is unchanged.
    let inputs;
    if (action === "group" || (action === "build" && !fromStorage())) {
      inputs = csvJSON(action === "group" ? "csv" : csvKey(), csvText());
      if (!inputs) { notice = tooLarge; update(); return; }
    }
    const expected = action === "keep" ? conflict.revision : baseRevision || null;
    if (action === "keep") action = "save";
    const epoch = state.sessionEpoch;
    busy = true;
    if (["preview", "review", "load"].includes(action)) preview = null;
    if (action === "load") setFiles(null);
    const fileAction = ["library-files", "capsule-files", "link", "save-plan"].includes(action);
    const jobAction = action.startsWith("job-");
    if (!jobAction && !fileAction && !["result", "preview", "review", "search", "match"].includes(action)) clearMatches();
    if (!jobAction) notice = ["处理中…", "Working…"];
    update();
    const capsule = value("capsule"), run = value("run-id");
    let refreshing = false, submission, confirmed = false, restoreRequest;
    try {
      if (inputAction) {
        notice = null;
        await prepareInput(action, epoch);
        return;
      }
      if (action === "request-assets") {
        notice = null;
        await requestAssets();
        return;
      }
      if (["delegate", "collect", "cancel-remote"].includes(action)) {
        notice = null;
        await remoteRun(action, epoch);
        return;
      }
      if (jobAction) {
        await queueAction(action, epoch);
        return;
      }
      if (action === "load") {
        await loadRootTargets();
        if (epoch !== state.sessionEpoch) return;
      }
      if (action === "mode") {
        await changeTemplate(action, epoch);
      } else if (action === "search") {
        setOperators(null);
        const args = {};
        for (const key of ["query", "library_id", "library_version", "operator_id"]) if (value(key)) args[key] = value(key);
        const data = await request("discover", args);
        if (epoch !== state.sessionEpoch) return;
        setOperators(data);
        notice = null;
      } else if (action === "save-plan") {
        await saveCapsulePlan(epoch);
      } else if (fileAction) {
        await inspectFiles(action, epoch);
      } else if (action === "load") {
        const data = await request("discover");
        if (epoch !== state.sessionEpoch) return;
        example = data.example;
        libraryInfo = data.table_library;
        setOperators(data);
        const region = data.operators?.find(op => tableOperator(op, regionOperator) &&
          op.library_version === libraryInfo?.library_version && !operatorUnsupported(data, op));
        regionBinding = region && operatorBinding(region);
        inputLimit = data.max_inputs_json_bytes;
        if (example && !graph && !capsule && !run) {
          openGraph(example.graph, "", {group: value("group"), value: value("value")});
        }
      } else if (action === "find") {
        selectCapsule("");
        const group = value("group"), measure = value("value");
        const data = await request("list", {group, value: measure});
        if (epoch !== state.sessionEpoch) return;
        if (group !== value("group") || measure !== value("value")) return;
        const validSteps = ids => Array.isArray(ids) && ids.length > 0 && ids.length <= MAX_ANALYSIS_NODES &&
          new Set(ids).size === ids.length && ids.every(id => typeof id === "string" && id !== "input" &&
            /^[A-Za-z0-9_][A-Za-z0-9_-]*$/.test(id));
        if (data.group !== group || data.value !== measure || !Array.isArray(data.matches) ||
            data.matches.some(row => !/^cap_[a-f0-9]{64}$/.test(row?.capsule_id) || !/^run_[a-f0-9]{32}$/.test(row?.run_id) ||
              (row.matched_steps !== undefined && !validSteps(row.matched_steps)) ||
              !/^[a-f0-9]{64}$/.test(row?.revision) || !["succeeded", "failed"].includes(row.status))) {
          throw new Error(L("历史记录不匹配。", "Unexpected history response."));
        }
        unavailableMatches = unavailableHistory(data);
        const count = data.matches.length;
        if (count) {
          field("matches").replaceChildren(new Option("", ""), ...data.matches.map(row => {
            const option = new Option("", row.run_id);
            option.dataset.capsule = row.capsule_id;
            option.dataset.status = row.status;
            option.dataset.revision = row.revision;
            if (row.matched_steps) option.dataset.steps = row.matched_steps.join(", ");
            return option;
          }));
          field("history").hidden = false;
        }
        notice = count ? [`找到 ${count} 条记录。请选择一条，再点“查询结果”。`,
          `Found ${count} matching runs. Choose one, then select Look up result.`] :
          unavailableMatches ? ["已核验的记录中没有匹配项。可用胶囊号和运行号直接查询。",
            "No matches among verified runs. You can look up a capsule and run by ID."] :
          ["未找到匹配的运行。请核对两个列名。", "No matching runs. Check both column names."];
      } else if (action === "compare") {
        const saved = await request("show", {revision: conflict.revision});
        if (epoch !== state.sessionEpoch) return;
        if (saved.revision !== conflict.revision || saved.graph?.graph_id !== graph.graph_id) {
          throw new Error("Invalid revision");
        }
        conflict = saved;
        notice = null;
      } else if (action === "adopt") {
        openGraph(conflict.graph, conflict.revision);
        notice = ["已打开对照的修订，CSV 未改变。", "Opened the reviewed revision. Your CSV is unchanged."];
      } else if (action === "save" || action === "show" || action === "match") {
        const saved = action === "match" ? field("matches").selectedOptions[0]?.dataset.revision : value("saved");
        const data = action === "save" ? await request("save", {
          graph: JSON.stringify(graph), ...(expected ? {base_revision: expected} : {create_only:true})
        }) :
          await request("show", {revision: saved});
        if (epoch !== state.sessionEpoch) return;
        if (!data.revision || (action !== "save" && data.revision !== saved)) throw new Error("Invalid revision");
        openGraph(data.graph, data.revision);
        if (action === "match") {
          field("saved").value = saved;
          selectCapsule(capsule);
          field("run-id").value = run;
        }
        notice = action === "save" ? ["已保存图，未上传 CSV。", "Graph saved without the CSV."] :
          ["已打开图，CSV 未改变。打包前请核对数据。", "Graph opened. Check the unchanged CSV before building."];
      } else if (action === "group" || action === "run" || action === "submit") {
        if (action === "group") selectCapsule("");
        else {
          clearResult();
          field("run-id").value = "";
        }
        if (retry) {
          submission = pending;
        } else {
          const args = action === "group" ? {csv: csvText(), group: value("group"), value: value("value")} : {capsule};
          if (retainForms) args.retain_forms = true;
          if (source) args.resume_from = source.run;
          args.request_id = newRequestId();
          submission = {action, args, template: action === "group" ? example.graph : null};
        }
        field("retain-forms").checked = false;
        const record = await request(action, submission.args);
        if (epoch !== state.sessionEpoch) return;
        if (action === "submit") {
          if (!validJob(record) || record.capsule_id !== capsule || !retentionMatches(record, retainForms))
            throw new Error("Invalid job");
          pending = notice = null;
          acceptJob(record);
          field("queue-panel").open = true;
          return;
        }
        if (record?.status !== "succeeded" || !retentionMatches(record, retainForms) || !/^[0-9a-f]{64}$/.test(record.revision) ||
            !/^run_[0-9a-f]{32}$/.test(record.run_id) || !/^cap_[0-9a-f]{64}$/.test(record.capsule_id) ||
            (action === "run" && record.capsule_id !== capsule)) throw new Error("Invalid run identity");
        pending = null;
        confirmed = true;
        if (action === "group") {
          const matched = await selectGroupRun(record, submission, epoch);
          if (epoch !== state.sessionEpoch) return;
          if (!matched) {
            notice = ["运行已完成，无法核对本次运行的图。请用保留的运行号查询结果。",
              "Run completed. Could not verify the graph. Use Look up result with the saved run ID."];
            return;
          }
        }
        await showResult(record.capsule_id, record.run_id, epoch, record);
      } else if (action === "build") {
        selectCapsule("");
        const data = fromStorage() ? await request("build-files", {revision, files: {[csvKey()]: selectedCSV}}) :
          await request("build", {revision, inputs});
        if (epoch !== state.sessionEpoch) return;
        if (data?.revision !== revision || !/^cap_[a-f0-9]{64}$/.test(data.capsule_id)) throw new Error("Invalid capsule revision");
        inputMessage = null;
        selectCapsule(data.capsule_id);
        notice = ["已打包，尚未运行。", "Capsule built. No run started."];
      } else if (action === "preview" || action === "review") {
        const args = {capsule};
        const identity = field("target").selectedOptions[0]?.dataset.identity;
        if (action === "review") {
          if (!identity) throw new Error("Select a remote account");
          [args.target, args.expected_root_id, args.expected_account] = JSON.parse(identity);
          if (retainForms) args.retain_forms = true;
          if (source) args.resume_from = source.run;
        }
        const data = await request(action, args);
        if (epoch !== state.sessionEpoch || capsule !== value("capsule")) return;
        if (action === "review" && (reviewing !== selectedLocation() || access !== reviewing[locationCheck])) {
          notice = ["位置已变更，请重新选择。", "Location changed. Select again."];
          return;
        }
        if (source && (checkpoint !== source || source.run !== value("run-id"))) return;
        const matches = reviewing ? validReview(data, reviewing, capsule, source, retainForms) :
          data?.target === null && data.capsule_id === capsule && data.sent === false && data.cost === null &&
          Array.isArray(data.inputs) && Array.isArray(data.operators) && validPreview(data);
        if (!matches) {
          throw new Error(L("预览与所选计划不匹配。", "Preview does not match the selected plan."));
        }
        if (reviewing) {
          setLocationCheck(reviewing, accessSnapshot(data));
          reviewed = {row:reviewing, identity, check:reviewing[locationCheck]};
          if (!freeCompute(data) || (!data.analysis_submission && data.pending_runs?.length) ||
              retryRemote?.source !== data.resume_from || !retentionMatches(retryRemote, retainForms)) retryRemote = null;
          if (data.pending_runs?.length && !data.pending_runs.includes(value("run-id"))) {
            clearResult();
            field("run-id").value = data.pending_runs.length === 1 ? data.pending_runs[0] : "";
          }
        }
        preview = data;
        notice = null;
      } else if (action === "result") {
        checkpoint = null;
        clearResult();
        restoreRequest = historyAssetRequest(capsule, run);
        await showResult(capsule, run, epoch);
      }
      if (epoch !== state.sessionEpoch) return;
      if (action === "load") {
        notice = example ? null : ["本根缺少分组算子，仍可查询已打包的运行记录。",
          "Grouping operators unavailable. Existing capsule results can still be queried."];
      }
      if (["load", "save", "build", "run", "group", "adopt"].includes(action)) {
        refreshing = true;
        const history = await request("list");
        if (epoch !== state.sessionEpoch) return;
        unavailableSaves = unavailableHistory(history);
        capsules = history.capsules;
        graphNames.clear();
        for (const item of history.graphs) graphNames.set(item.revision, item.name || item.graph_id);
        const selected = value("saved");
        field("saved").replaceChildren(new Option("—", ""), ...history.graphs.map(item => {
          const option = new Option(`${item.name || item.graph_id} · ${item.revision}`, item.revision);
          if (item.current) option.dataset.current = "true";
          return option;
        }));
        const choice = (action === "load" || action === "run") && selected ? selected : revision;
        if (choice && !graphNames.has(choice)) {
          const missing = new Option(choice, choice);
          missing.disabled = true;
          field("saved").add(missing);
        }
        field("saved").value = choice;
        field("capsules").replaceChildren(...capsules.map(item => new Option(item.revision, item.capsule_id)));
        updateRuns();
      }
    } catch (error) {
      if (epoch !== state.sessionEpoch) return;
      if (error.status === 401 || ["not_logged_in", "unauthorized", "invalid_token"].includes(error.code)) return signOutLocal();
      if (error.status === 403 || ["forbidden", "permission_denied"].includes(error.code)) pending = null;
      if (error.code === "resume_unavailable" && retainForms) {
        notice = ["断点无法支持完整审计。请勾选“保留每步 Form”并从头复算。",
          "This checkpoint cannot provide a full audit. Choose to keep every step’s Forms and run from the start."];
        return;
      }
      if (jobAction) {
        if (action === "job-cancel" && watch?.progress && !watch.row && watching(watch) && interrupted(error)) {
          // Ignore any status read started before the cancellation request.
          clearTimeout(watch.timer);
          watch = {...watch, timer:null, cancelPending:true, misses:watch.misses + 1};
          jobNotice = ["尚未确认取消。正在查询原运行号。", "Cancellation unconfirmed. Checking the same run ID."];
          return;
        }
        if (action === "job-refresh" && watch && !watch.row && interrupted(error)) {
          watch.misses++;
          return;
        }
        jobNotice = action === "job-cancel"
          ? ["尚未确认取消。请刷新运行状态。", "Cancellation unconfirmed. Refresh runs."]
          : ["无法核验后台运行，请刷新重试。", "Cannot verify background runs. Refresh to retry."];
        setJobs([], "");
        return;
      }
      if (refreshing) {
        notice = [`${notice?.[0] || ""} 历史记录刷新失败。`, `${notice?.[1] || ""} History refresh failed.`];
        return;
      }
      if (inputAction || (action === "build" && fromStorage())) {
        if (inputAction || ["input_changed", "input_unavailable", "not_found", "invalid_inputs"].includes(error.code)) {
          selectedCSV = null;
        }
        inputMessage = inputFailure(action, error.code);
        notice = action === "build" ? inputMessage : null;
        return;
      }
      const failedStep = error.code === "step_failed" && ["run", "group", "result"].includes(action);
      if (failedStep) {
        if (confirmed) {
          notice = ["已完成运行，但无法核验导出内容。请用保留的运行号查询结果。",
            "Run completed, but the export could not be verified. Select Look up result with the saved run ID."];
          return;
        }
        if (submission) pending = null;
        if (value("capsule") !== (action === "group" ? "" : capsule) ||
            value("run-id") !== (action === "result" ? run : "")) return;
        const d = error.detail;
        const wrongRevision = item => item.capsule_id === d.capsule_id && item.revision !== d.revision;
        const match = field("matches").selectedOptions[0];
        if (d?.status !== "failed" || !validJob({...d, state:"failed"}) ||
            (action !== "group" && d.capsule_id !== capsule) || (action === "result" && d.run_id !== run) ||
            typeof d.revision !== "string" || !/^[0-9a-f]{64}$/.test(d.revision) ||
            capsules.some(wrongRevision) || state.capsules.some(wrongRevision) ||
            (match?.value === d.run_id && match.dataset.capsule === d.capsule_id && match.dataset.revision !== d.revision) ||
            typeof d.failed_step !== "string" || d.failed_step === "input" || !/^[A-Za-z0-9_][A-Za-z0-9_-]*$/.test(d.failed_step)) {
          notice = ["无法核验失败步骤，请核对胶囊号和运行号后再查询。",
            "Could not verify the failed step. Check the capsule and run IDs before looking it up again."];
          return;
        }
        const {failed_step:node, revision:rev} = d;
        const reason = error.message || error.code;
        notice = [`失败节点 · ${node}\n${reason}\n本次运行的图修订 · ${rev}\n修改数据或连线后，请重新打包胶囊。`,
          `Failed node · ${node}\n${reason}\nRun revision · ${rev}\nBuild a new capsule after changing the data or connections.`];
      }
      if (confirmed || action === "result") {
        clearResult();
        const id = value("run-id"), plan = value("capsule");
        if (confirmed && receipt) receipt.assetRequest = null;
        restoreRequest?.(error);
        if (error.detail?.status === "failed" && error.detail.run_id === id && error.detail.capsule_id === plan) {
          syncResultStatus(plan, id, error.code === "cancelled" ? "cancelled" : "failed");
        } else if (["integrity_error", "invalid_plan", "not_found"].includes(error.code)) {
          if (error.code === "not_found" && jobs.some(item => item.run_id === id && item.capsule_id === plan &&
              ["queued", "started", "cancel_requested"].includes(item.state))) {
            notice = ["暂未找到结果。请刷新后台运行，待任务结束后再查询结果。",
              "No result yet. Refresh background runs and select Look up result when the run finishes."];
            return;
          }
          syncResultStatus(plan, id, "unverified");
          notice = error.code === "not_found"
            ? ["当前账户找不到这条记录。请核对胶囊号和运行号，再点“查询结果”。",
              "No such analysis record in this account. Check both IDs and select Look up result."]
            : ["无法核验运行记录或打包计划。请在记录恢复后用原运行号查询结果。",
              "Cannot verify the run record or plan. Once restored, use Look up result with the original run ID."];
          return;
        } else if (error instanceof TypeError) {
          notice = ["连接中断。请在恢复连接后用原运行号查询结果。",
            "Check the connection and select Look up result with the original run ID."];
          return;
        } else if (confirmed) {
          notice = ["未能读取完整的导出内容。请用保留的运行号查询结果。",
            "The export could not be loaded. Use Look up result with the saved run ID."];
          return;
        }
      }
      if (submission) {
        pending = null;
        if (error.code === "request_conflict") {
          notice = ["请求号已用于不同的输入。请先检查历史记录。",
            "This request ID was used for different inputs. Check history first."];
          return;
        }
        if (!error.detail?.run_id && (!error.code || error.status >= 500 || error.status === 408 ||
            ["request_in_progress", "analysis_io_error", "storage_error", "cleanup_failed", "command_failed", "internal_error"].includes(error.code))) {
          pending = {...submission, active: error.code === "request_in_progress"};
          notice = null;
          return;
        }
      }
      if (action === "save" && error.code === "revision_conflict" &&
          error.detail?.base_revision === expected && error.detail.graph_id === graph.graph_id &&
          /^[0-9a-f]{64}$/.test(error.detail.current_revision)) {
        conflict = {revision: error.detail.current_revision};
        notice = null;
        field("conflict").hidden = false;
        field("conflict").scrollIntoView({block: "nearest"});
        return;
      }
      if (action === "review" && (error.code?.startsWith("remote_") || error.code === "root_identity_mismatch")) {
        const check = locationFailure(error.code);
        if (reviewing !== selectedLocation() || access !== reviewing[locationCheck]) return;
        setLocationCheck(reviewing, check);
        notice = check.invalid ? check.message
          : ["无法核实授权，请到计算位置检查登录及连接。", "Access not verified. Check sign-in and connection at Compute locations."];
        return;
      }
      if (action === "run" && error.detail?.capsule_id === capsule && error.detail.run_id) {
        field("run-id").value = error.detail.run_id;
      }
      if (action === "group" && submission && error.detail?.status === "failed" &&
          /^[0-9a-f]{64}$/.test(error.detail.revision) && /^cap_[0-9a-f]{64}$/.test(error.detail.capsule_id) &&
          /^run_[0-9a-f]{32}$/.test(error.detail.run_id)) {
        const matched = await selectGroupRun(error.detail, submission, epoch);
        if (epoch !== state.sessionEpoch) return;
        if (!matched && failedStep) {
          notice[0] += "\n无法核对本次运行的图，请用保留的运行号查询结果。";
          notice[1] += "\nCould not verify the graph. Use Look up result with the saved run ID.";
        }
      }
      const point = error.detail?.checkpoint;
      if (["run", "group", "result"].includes(action) && error.detail?.status === "failed" && checkpointErrors.has(error.code) &&
          error.detail.run_id === value("run-id") && error.detail.capsule_id === value("capsule") &&
          /^run_[0-9a-f]{32}$/.test(error.detail.run_id) && /^cap_[0-9a-f]{64}$/.test(error.detail.capsule_id) &&
          Number.isSafeInteger(point?.completed) && Number.isSafeInteger(point.total) &&
          point.completed > 0 && (failedStep ? point.completed < point.total : point.completed <= point.total) &&
          typeof point.remote === "boolean") {
        checkpoint = {...point, capsule:error.detail.capsule_id, run:error.detail.run_id};
        if (point.remote) field("transfer").open = true;
        if (failedStep) {
          notice[0] += "\n可从头运行或从已核验的断点继续。续算仍使用原图和原数据。";
          notice[1] += "\nStart over or resume from the verified checkpoint. Resuming uses the original graph and inputs.";
          return;
        }
        const reason = error.message || error.code;
        const interruptedRun = error.code === "worker_interrupted";
        notice = [(interruptedRun ? "运行中断。" : "运行未完成。") + "可从头运行或从已核验的断点继续。\n" + reason,
          (interruptedRun ? "Run interrupted. " : "Run incomplete. ") + "Start over or resume from the verified checkpoint.\n" + reason];
        return;
      }
      if (failedStep) return;
      if (error.code === "worker_interrupted" && error.detail?.status === "failed" &&
          error.detail.run_id === value("run-id") && error.detail.capsule_id === value("capsule")) {
        clearResult();
        notice = ["run", "group"].includes(action) ?
          ["运行中断，未自动重跑。请用原运行号查询结果，核对是否可以从断点继续。也可从头重新运行。",
            "Run interrupted. No automatic retry occurred. Use Look up result with the original run ID to check for a checkpoint, or start over."] :
          ["运行中断，无法确认已完成哪些步骤。未自动重跑，也没有可下载的结果。如需重新计算，请发起新的运行。",
          "Run interrupted. We couldn't confirm which steps finished. No automatic retry occurred. No results are available. Start a new run to compute again."];
        return;
      }
      if (error.code === "environment_failed" && error.detail?.status === "failed" &&
          error.detail.capsule_id === value("capsule") && error.detail.run_id === value("run-id")) {
        setFiles(null);
        if (error.detail.remote === true) {
          const {root_id, account} = error.detail;
          const where = typeof root_id === "string" && typeof account === "string"
            ? "\n" + root_id + " · " + account : "";
          notice = error.detail.reason === "asset_not_found" && assetDigest(error.detail.asset_plan_sha256)
            ? receipt?.assetRequest
              ? ["运行时执行根缺少所需资产。补齐后请手动发起新运行。",
                "The executing root lacked required assets at run time. Start a new run manually once they are available."]
              : ["运行时执行根缺少所需资产。可联系其管理员，或选回原执行根和账户后再点“查询结果”以申请补齐。",
                "The executing root lacked required assets at run time. Contact its administrator or select the original location and account and click Look up result again to request assets."]
            : ["执行根未能准备运行环境。请联系执行根管理员。",
              "The executing root could not prepare the environment. Contact its administrator."];
          notice = notice.map(message => message + where);
          return;
        }
        const reason = error.message || error.code;
        notice = [`环境准备失败。请先点“检查胶囊所需文件”，如有缺失可保存资产计划。\n${reason}`,
          `Environment setup failed. Select Check capsule files. If files are missing, save an asset plan.\n${reason}`];
        return;
      }
      if (action === "save-plan") {
        notice = ["未能确认保存，请在资产页核对本人计划后重试。",
          "Save not confirmed. Check your plans on the Assets page before retrying."];
        return;
      }
      if (action === "link" && error.code) {
        if (error.status === 403 || error.code === "forbidden") setFiles(null);
        notice = error.code === "asset_mismatch" ?
          ["文件的 SHA-256 与要求不符。请核对源文件。 · asset_mismatch",
            "The file does not match the required SHA-256. Check the source file. · asset_mismatch"] :
          ["无法链接文件，请核对权限和工作区相对路径。 · " + error.code,
            "Could not link the files. Check access and relative workspace paths. · " + error.code];
        return;
      }
      const why = error.message || error.code || String(error);
      notice = [`操作出错：${why}`, `Operation error: ${why}`];
    } finally {
      if (epoch === state.sessionEpoch) {
        field("mode").value = regionNode(graph) ? "m49" : "standard";
        busy = false;
        update();
        if (submission && pending) field("recovery").scrollIntoView({block: "nearest"});
      }
    }
  }

  function bind() {
    addLocalFile($('label[for="analysis-file"]'), 'id="analysis-file" accept=".csv,text/csv" aria-describedby="analysis-file-hint"');
    field("runs").insertAdjacentHTML("afterend", retentionControl("analysis"));
    field("retain-forms").onchange = () => {
      preview = notice = null;
      update();
    };
    field("download-groups").closest(".section-heading").insertAdjacentHTML("afterend",
      '<code id="analysis-groups-log" data-no-i18n hidden></code>');
    field("step-digests").insertAdjacentHTML("beforebegin", '<code id="analysis-step-port-digest" data-no-i18n></code>');
    field("step-detail").insertAdjacentHTML("beforeend", `<details><summary></summary>
      <pre id="analysis-log-json" tabindex="0" data-no-i18n></pre></details>`);
    reset();
    field("source").onchange = () => {
      clearInput();
      clearMatches();
      selectCapsule("");
      notice = null;
      update();
      if (fromStorage()) perform("files");
    };
    field("copy-path").oninput = () => { inputMessage = null; renderInput(); };
    field("input").onchange = () => {
      selectedCSV = inputMessage = notice = null;
      selectCapsule("");
      update();
    };
    for (const name of ["import-csv", "files", "up", "inspect"]) field(name).onclick = () => perform(name);
    field("file").onchange = () => importCSV();
    const drop = field("drop");
    drop.ondragover = event => {
      event.preventDefault();
      const ready = canImportCSV();
      event.dataTransfer.dropEffect = ready ? "copy" : "none";
      drop.classList.toggle("dragging", ready);
    };
    drop.ondragleave = event => {
      if (!drop.contains(event.relatedTarget)) drop.classList.remove("dragging");
    };
    drop.ondrop = event => {
      event.preventDefault();
      drop.classList.remove("dragging");
      if (event.dataTransfer) importCSV(event.dataTransfer);
    };
    field("mode").onchange = () => perform("mode");
    field("output-names").onchange = renderOutput;
    field("load-steps").onclick = toggleSteps;
    field("step").onchange = renderStep;
    field("step-output").onchange = renderStepOutput;
    field("operator").onchange = renderOperator;
    for (const key of ["query", "library_id", "library_version", "operator_id"]) {
      field(key).onkeydown = event => {
        if (event.key === "Enter" && !event.isComposing) { event.preventDefault(); perform("search"); }
      };
    }
    field("find").onclick = () => perform("find");
    field("queue-panel").ontoggle = () => {
      if (field("queue-panel").open) perform("job-refresh");
    };
    field("jobs").onchange = () => {
      jobNotice = null;
      renderJobs();
      follow(jobs.find(job => job.run_id === value("jobs")));
    };
    field("queue").onclick = () => perform("submit");
    field("resume").onclick = () => perform("resume");
    for (const id of ["job-refresh", "job-cancel", "job-open"]) field(id).onclick = () => perform(id);
    field("retry").onclick = () => perform("retry");
    field("dismiss").onclick = () => {
      if (busy || !pending) return;
      pending = null;
      field("retain-forms").checked = false;
      notice = ["已放弃重试。再次运行会使用新请求号。", "Retry dismissed. Another run will use a new request ID."];
      update();
    };
    field("matches").onchange = () => {
      const option = field("matches").selectedOptions[0];
      selectCapsule(option.dataset.capsule || "");
      field("run-id").value = option.value;
      const steps = option.dataset.steps;
      notice = steps ? [
        `图中匹配的分组节点为 ${steps}。点“查询结果”查看记录，在画布中核对原修订。`,
        `The graph matches at ${steps}. Select Look up result to view the record or check the original revision on the canvas.`
      ] : null;
      update();
    };
    field("saved").onchange = update;
    field("target").onchange = () => { leaveAssetRequest(); preview = notice = null; update(); };
    for (const [button, action] of Object.entries({refresh: "load", open: "show", save: "save",
      compare: "compare", keep: "keep", adopt: "adopt",
      search: "search", "open-match": "match", "library-files": "library-files",
      "capsule-files": "capsule-files", "save-plan": "save-plan", link: "link",
      delegate: "delegate", collect: "collect", "cancel-remote": "cancel-remote", "request-assets": "request-assets",
      quick: "group", build: "build", preview: "preview", review: "review", run: "run", lookup: "result"})) field(button).onclick = () => perform(action);
    const readCSVEdit = textEditReader(field("csv"));
    for (const name of ["csv", "group", "value", "capsule", "run-id"]) {
      field(name).oninput = event => {
        leaveAssetRequest();
        notice = null;
        clearMatches();
        if (name === "csv") {
          inputMessage = null;
          importedCSV = readCSVEdit(importedCSV, event);
          field("file").value = "";
        }
        if ((name === "group" || name === "value") && graph) syncColumns({[name]: trimColumn(field(name).value)});
        if (name === "run-id") {
          checkpoint = null;
          stopWatch();
          clearResult();
        }
        else selectCapsule(name === "capsule" ? field(name).value : "");
        update();
      };
    }
  }
  function useCapsule(id, start = false, destination = null) {
    if (!id || busy || pending) return false;
    if (destination) {
      refreshTargets();
      field("target").value = destination.name;
      if (selectedLocation() !== destination || !canRunAt(destination)) return false;
      field("transfer").open = true;
      capsules = state.capsules;
      field("capsules").replaceChildren(...capsules.map(item => new Option(item.revision, item.capsule_id)));
    }
    clearMatches();
    selectCapsule(id);
    notice = null;
    update();
    if (start && !cannotRun(id)) {
      history.pushState(null, "", "#/analysis");
      route(() => perform(destination ? "review" : "run"));
      if (destination) field("transfer").scrollIntoView({block:"start"});
    } else location.hash = "#/analysis";
    return true;
  }
  return {bind, reset, renderStatus, refreshTargets, checkRunTargets, useCapsule, leaveAssetRequest,
    validReview, fitsQuota, validPreview, validProgress, validStepOutputs, matchingSteps, locationIdentity, interrupted,
    load: () => perform("load")};
})();

function route(onAnalysis) {
  if (!state.token || $("#app-view").hidden) {
    applyPageTitle("login");
    return;
  }
  const page = (location.hash || "#/canvas").slice(2) || "canvas";
  const names = ["overview", "analysis", "canvas", "commands", "modules", "plans", "operators", "libraries", "profile", "accounts", "root", "capsules", "remotes", "assets", "receipts"];
  let name = names.includes(page) ? page : "overview";
  if (page === "tokens") {
    // The old standalone token page is gone; keep old bookmarks working by
    // landing on the unified profile page's MCP section.
    name = "profile";
    try { history.replaceState(null, "", "#/profile"); } catch (_) { location.hash = "#/profile"; }
  }
  if (page === "plans") {
    // 旧版“计划”页已并入资产工作台；保留旧链接可用的重定向，不再渲染旧页面。
    name = "assets";
    try { history.replaceState(null, "", "#/assets"); } catch (_) { location.hash = "#/assets"; }
  }
  document.body.classList.toggle("canvas-mode", name === "canvas" && !$("#app-view").hidden);
  if (name === "accounts" && !state.account) {
    name = "overview";
    if ((location.hash || "") === "#/accounts") location.hash = "#/overview";
  }
  if (["libraries", "root"].includes(name) && !canAccessAdminPages()) {
    name = "overview";
    location.hash = "#/overview";
  }
  if (name !== "analysis" && !$("#page-analysis").hidden) analysisPage.leaveAssetRequest();
  if (name !== "canvas") {
    $("#canvas-inspector dialog[open]")?.close();
    canvasRuns.close();
  }
  if (name !== "assets" && !$("#page-assets").hidden) {
    assetRequests.reset();
    resetAssetPlan();
  }
  applyPageTitle(name);
  for (const candidate of names) {
    $(`#page-${candidate}`).hidden = candidate !== name;
  }
  for (const link of document.querySelectorAll("#nav a")) {
    link.classList.toggle("active", link.getAttribute("href") === `#/${name}`);
  }
  if (name !== "receipts" && b80ReceiptId) b80ClearReceiptDetail();
  if (name === "overview") { refreshStatus(); loadRootTargets(); }
  if (name === "analysis" && state.token) {
    if (typeof onAnalysis === "function") onAnalysis();
    else analysisPage.load();
  }
  if (name === "canvas") initCanvas().catch((error) => canvasResult(`${b80ErrorBrief(error)}`));
  if (name === "receipts") refreshReceipts();
  if (name === "modules") loadModules().catch((error) => {
    $("#modules-status").hidden = false;
    $("#modules-status").textContent = `${b80ErrorBrief(error)}`;
  });
  if (name === "libraries") {
    loadLibrariesPage().catch((error) => {
      $("#library-status").hidden = false;
      $("#library-status").textContent = `${b80ErrorBrief(error)}`;
    });
  }
  if (name === "plans") loadPlans().catch((error) => {
    $("#plan-status").hidden = false;
    $("#plan-status").textContent = `${b80ErrorBrief(error)}`;
  });
  if (name === "capsules") {
    loadCapsulesPage().catch((error) => {
      $("#capsule-detail").hidden = false;
      $("#capsule-detail").textContent = `${b80ErrorBrief(error)}`;
    });
  }
  if (name === "operators") loadOperators();
  if (name !== "profile" && (state.tokenDetail?.ephemeral || state.tokenDetail?.key === "token.issuing" || !$("#token-client-config").hidden)) {
    state.tokenGeneration += 1;
    state.tokenDetail = null;
    renderTokenDetail();
    hideMcpClientConfig();
  }
  if (name === "profile") {
    syncTokenOwnerGate();
    loadProfile().catch(() => {});
    if (canManageAccounts()) loadTokens().catch(() => {});
  }
  if (name === "accounts") {
    loadAccounts().catch(() => {});
  } else if (state.accountDetail?.ephemeral ||
             ["account.creating", "account.resetting"].includes(state.accountDetail?.key)) {
    // A one-time password, including a pending reply, belongs to this visit.
    state.accountOpSeq += 1;
    state.accountDetail = null;
    renderAccountDetail();
    renderAccountForms();
  }
  if (name === "root") refreshRoot();
  if (name === "remotes") {
    loadRemotes().catch((error) => setRemoteNotice(errorNotice(error)));
  }
  if (name === "assets") {
    const epoch = state.sessionEpoch;
    loadAssets().catch((error) => {
      if (epoch === state.sessionEpoch) assetStatus(assetFailure(error, "未能读取资产", "Could not load assets"), true);
    });
  }
}

function signOutLocal() {
  state.token = "";
  state.account = null;
  sessionStorage.removeItem("operon.token");
  showLogin();
}

async function logout() {
  // Start the server request first so api() still sees the authorization
  // header, then erase the local session synchronously. Waiting for the
  // logout round trip would leave an issued plaintext token/config on screen
  // and let an in-flight response arrive during that await.
  const request = api("/api/auth/logout", { method: "POST" });
  signOutLocal();
  try { await request; } catch (_) { /* local sign-out is authoritative */ }
}

// Re-render all cached server-derived rows from their raw snapshots in the
// newly selected language. Never await here: the language change must replace
// every localized label in the same turn as the chrome, without clearing rows
// that are already valid. Async callers refresh the snapshots afterwards.
function renderLocalizedSnapshots() {
  syncAccountNav();
  renderDeployment();
  analysisPage.renderStatus();
  syncLocalFile($("#asset-upload-file"));
  // Keep the live file inputs and any unsaved path edits intact.
  if (!$("#page-assets").hidden || state.editingAssetPlan || state.assetMessages.size) {
    for (const [element, words] of state.assetMessages) element.textContent = L(...words);
    renderFetchFiles();
    localizeAssetChoices();
    renderSavedAssetPlanRows();
    renderAssetPlanLabels();
    renderAssetCheck();
    renderAssetDependencies();
    if (state.assetDepEditing >= 0) openAssetDepEditor(state.assetDepEditing);
  }
  for (const panel of document.querySelectorAll(".reference-picker")) panel.refreshLabels();
  showHistoryWarning($("#asset-history-warning"), state.assetHistoryUnavailable);
  renderOperatorList();
  setRemoteNotice(state.remoteNotice);
  // A language refresh invalidates any in-flight issue whose post-load work
  // would otherwise re-show the one-time secret/client config after the
  // language handler hid and cleared it. Text already on screen is localized
  // or cleared before any async snapshot refresh starts.
  state.tokenGeneration += 1;
  if (state.tokenDetail && state.tokenDetail.ephemeral) state.tokenDetail = null;
  hideMcpClientConfig();
  renderProfileRows();
  renderProfileNotice();
  renderAccounts();
  renderComputeUsage();
  renderAccountDetail();
  if (canManageAccounts()) {
    renderTokenRows();
    renderMcpServiceState();
    renderTokenDetail();
  } else {
    syncTokenOwnerGate();
  }
}

function bind() {
  analysisPage.bind();
  $("#login-form").addEventListener("submit", login);
  $("#login-lang").addEventListener("change", (event) => {
    try { localStorage.setItem(LANGUAGE_KEY, event.target.value); } catch (_) { /* ignore */ }
    applyLanguage();
    syncLocalFile($("#analysis-file"));
    syncLocalFile($("#asset-upload-file"));
  });
  $("#logout").addEventListener("click", logout);
  const profileLogout = $("#profile-logout");
  if (profileLogout) profileLogout.addEventListener("click", logout);
  const navigation = $("#workspace-navigation");
  document.addEventListener("click", event => {
    if (navigation.open && (!navigation.contains(event.target) || event.target.closest("#nav a"))) {
      navigation.open = false;
    }
  }, true);
  document.addEventListener("keydown", event => {
    if (event.key === "Escape" && navigation.open) {
      navigation.open = false;
      navigation.querySelector("summary").focus();
    }
  });
  const profileMenuToggle = $("#profile-menu-toggle");
  if (profileMenuToggle) {
    profileMenuToggle.addEventListener("click", (event) => {
      event.stopPropagation();
      toggleProfileMenu();
    });
    document.addEventListener("click", (event) => {
      if (!event.target.closest || !event.target.closest(".profile-menu-wrap")) toggleProfileMenu(false);
    });
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") toggleProfileMenu(false);
    });
    for (const link of document.querySelectorAll("#profile-menu a")) {
      link.addEventListener("click", () => toggleProfileMenu(false));
    }
  }
  $("#theme").addEventListener("change", (event) => {
    try { localStorage.setItem(THEME_KEY, event.target.value); } catch (_) { /* ignore */ }
    applyTheme();
  });
  window.addEventListener("hashchange", route);
  $("#command-filter").addEventListener("input", renderCatalog);
  $("#command-list").addEventListener("click", (event) => {
    const row = event.target.closest("li[data-id]");
    if (!row) return;
    const command = state.catalog.find((item) => item.id === row.dataset.id);
    if (command) openCommand(command);
  });
  $("#command-form").addEventListener("submit", runCommand);
  setInterval(() => {
    const page = document.getElementById("page-receipts");
    // A receipts response can be slow (the API reads up to 500 receipts and
    // joins tasks). Do not start overlapping refreshes: each one bumps seq and
    // makes the previous in-flight response stale, leaving the list loading
    // forever. Wait for the current request to finish first.
    if (state.token && page && !page.hidden && !b80ReceiptView.loading) refreshReceipts().catch(() => {});
  }, 3000);
  $("#refresh-capsules").addEventListener("click", () => loadCapsulesPage().catch((error) => {
    const output = $("#capsule-detail");
    output.hidden = false;
    output.textContent = `${b80ErrorBrief(error)}`;
  }));
  $("#asset-plan-capsule").addEventListener("change", resetAssetPlan);
  $("#asset-plan-library").addEventListener("change", () => {
    resetAssetPlan();
    loadAssetPlanOperators().catch((error) => assetStatus(`${b80ErrorBrief(error)}`, true));
  });
  $("#asset-operator-filter").addEventListener("input", filterAssetOperators);
  $("#asset-select-visible").addEventListener("click", () => {
    for (const label of document.querySelectorAll("#asset-operators label[data-operator-entry]")) {
      if (!label.hidden) {
        const box = label.querySelector("input[data-asset-operator]");
        if (box) box.checked = true;
      }
    }
    renderAssetOperatorCount();
  });
  $("#asset-clear-operators").addEventListener("click", () => {
    for (const box of document.querySelectorAll("#asset-operators input[data-asset-operator]")) box.checked = false;
    renderAssetOperatorCount();
  });
  $("#asset-resolve-library").addEventListener("click", () => resolveLibraryAssetPlan());
  $("#asset-resolve-capsule").addEventListener("click", () => resolveCapsuleAssetPlan());
  $("#asset-operators").addEventListener("change", (event) => {
    if (event.target && event.target.matches && event.target.matches("input[data-asset-operator]")) {
      resetAssetPlan();
      renderAssetOperatorCount();
    }
  });
  $("#remote-add").addEventListener("click", () => addRemote());
  $("#refresh-remotes").addEventListener("click", () => loadRemotes().catch((error) => setRemoteNotice(errorNotice(error))));
  $("#remote-rows").addEventListener("click", (event) => {
    const target = event.target.closest ? event.target.closest("button") : null;
    if (!target) return;
    if (target.dataset.remoteLogout || target.dataset.remoteForget) {
      signOutRemote(target, !!target.dataset.remoteForget);
      return;
    }
    if (target.dataset.remoteCheck) {
      const row = state.rootTargets.find(item => !item.local && item.name === target.dataset.remoteCheck);
      if (row && currentRemoteSession(row) && !target.disabled) checkLocation(row);
      return;
    }
    for (const action of ["connect", "login", "use", "remove"]) {
      const name = target.getAttribute(`data-remote-${action}`);
      if (name) {
        if (action === "connect") target.disabled = true;
        remoteAction(action, name, target.getAttribute("data-remote-account") || "")
          .finally(() => { if (action === "connect") target.disabled = false; });
        return;
      }
    }
  });
  $("#fetch-status-btn").addEventListener("click", () => readFetchedAssets("fetch-status"));
  $("#verify-assets-btn").addEventListener("click", () => readFetchedAssets("verify-assets"));
  $("#fetch-library").addEventListener("change", clearFetchReport);
  $("#fetch-dest").addEventListener("input", clearFetchReport);
  $("#fetch-files").addEventListener("toggle", renderFetchFiles);
  $("#fetch-filter").addEventListener("input", filterFetchFiles);
  $("#fetch-problems").addEventListener("change", filterFetchFiles);
  $("#fetch-more").addEventListener("click", () => {
    if (state.fetchFiles) state.fetchFiles.limit += 50;
    renderFetchFiles();
  });
  $("#capsule-rows").addEventListener("click", (event) => {
    const target = event.target && event.target.closest ? event.target.closest("button") : null;
    if (!target) return;
    if (target.dataset.capsuleOpen) return openCapsuleAnalysis(target.dataset.capsuleOpen);
    const id = target.getAttribute("data-capsule");
    if (id) verifyCapsule(id);
  });
  $("#refresh-accounts").addEventListener("click", () => {
    loadAccounts().catch(() => {});
  });
  $("#profile-password-form").addEventListener("submit", changePassword);
  $("#account-role").addEventListener("change", renderAccountForms);
  $("#account-create-form").addEventListener("submit", event => {
    event.preventDefault();
    createAccount();
  });
  $("#account-unlock-form").addEventListener("submit", event => {
    event.preventDefault();
    const name = $("#account-unlock-name").value.trim();
    if (name && !$("#account-unlock").disabled && canUnlockByName()) accountAction("unlock", name);
  });
  $("#compute-limits").addEventListener("submit", setLimits);
  $("#limits-cancel").addEventListener("click", closeLimits);
  $("#profile-usage").addEventListener("click", checkComputeUsage);
  $("#account-rows").addEventListener("click", (event) => {
    if (!event.target || !event.target.getAttribute) return;
    const target = event.target.getAttribute("data-limits-for");
    if (target) { editLimits(target); return; }
    const action = event.target.getAttribute("data-account-action");
    const actionName = event.target.getAttribute("data-account-name");
    if (action && actionName) {
      accountAction(action, actionName);
      return;
    }
    const name = event.target.getAttribute("data-reset-password");
    if (name) resetAccount(name);
  });
  $("#refresh-tokens").addEventListener("click", () => {
    if (!canManageAccounts()) { syncTokenOwnerGate(); return; }
    loadTokens().catch(() => {});
  });
  $("#token-preset").addEventListener("change", syncTokenPreset);
  $("#token-issue-form").addEventListener("submit", (event) => { event.preventDefault(); issueToken(); });
  $("#token-issue").addEventListener("click", () => { if (canManageAccounts()) issueToken(); });
  $("#token-activate").addEventListener("click", (event) => {
    const keyId = event.currentTarget.dataset.keyId;
    if (keyId) configureMcpService(keyId);
  });
  const copyConfig = $("#token-copy-config");
  if (copyConfig) copyConfig.addEventListener("click", copyMcpClientConfig);
  $("#token-show-revoked").addEventListener("change", () => {
    if (canManageAccounts()) loadTokens().catch(() => {});
    else syncTokenOwnerGate();
  });
  if ($("#lang")) {
    $("#lang").addEventListener("change", () => {
      try { localStorage.setItem(LANGUAGE_KEY, $("#lang").value); } catch (_) { /* ignore */ }
      applyLanguage();
      renderLocalizedSnapshots();
      libraryStore.render();
      canvasRuns.localize();
      if (typeof refreshCanvasStatus === "function") refreshCanvasStatus();
      renderCapsulePool();
      renderVerifiedCapsule();
      for (const item of capsulePage.inputs.values()) renderCapsuleInput(item);
      setCapsuleBinding(capsulePage.binding);
      // Dynamic canvas labels built with L() need a re-render to switch back too.
      if (typeof renderCanvasSavedGraphs === "function") renderCanvasSavedGraphs();
      if (typeof renderCanvasPalette === "function") renderCanvasPalette();
      renderCanvas();
      renderCanvasInspector();
      renderCatalog();
      // Re-render server-derived labels (status overview and root-selector
      // notes) in the newly selected language; applyLanguage only rewrites
      // static/chrome dictionary text.
      if (typeof refreshRootSelectors === "function") refreshRootSelectors();
      // Status text is cached as an outcome (never as translated strings), so
      // repaint it immediately with the new language before refreshing.
      paintStatus(state.statusOutcome);
      refreshStatus().catch(() => {});
      // Re-render records that are already in memory immediately in the new
      // language. Do not start a network refresh here: the receipts/tasks API
      // can be slow and an extra call would race with the current request.
      if (typeof b80RenderTaskLists === "function") b80RenderTaskLists();
      if (typeof b80ReceiptsRender === "function") b80ReceiptsRender();
      if (state.selected) openCommand(state.selected);
      if (!$("#page-modules").hidden) loadModules().catch(() => {});
      if (!$("#page-profile").hidden) {
        loadProfile(true).catch(() => {});
        if (canManageAccounts()) loadTokens().catch(() => {});
        else syncTokenOwnerGate();
      }
      if (!$("#page-accounts").hidden) loadAccounts(true).catch(() => {});
    });
  }
  $("#refresh-libraries").addEventListener("click", () => {
    loadLibrariesPage().catch((error) => {
      $("#library-status").hidden = false;
      $("#library-status").textContent = `${b80ErrorBrief(error)}`;
    });
  });
  libraryStore.bind();
  $("#library-browse").addEventListener("click", () => browsePackage("library"));
  $("#library-picker").addEventListener("change", () => {
    const picker = $("#library-picker");
    const file = picker.files && picker.files[0];
    picker.value = "";
    handlePickedPackage("library", file);
  });
  $("#library-install").addEventListener("click", () => installExternalPackage("library"));
  $("#library-file").addEventListener("keydown", (event) => {
    if (event.key === "Enter") installExternalPackage("library");
  });
  $("#library-rows").addEventListener("click", (event) => {
    const button = event.target.closest && event.target.closest("button[data-uninstall]");
    if (button) uninstallLibrary(button.getAttribute("data-uninstall"), button.getAttribute("data-version"), button.getAttribute("data-target") || "local");
  });
  applyLanguage();
  watchLanguageChanges();


  $("#run-target").addEventListener("change", refreshRunComputeNodes);
  if ($("#run-capsule")) $("#run-capsule").addEventListener("change", analysisPage.checkRunTargets);
  if ($("#run-capsule-start")) $("#run-capsule-start").addEventListener("click", () => runCapsule());
  if ($("#refresh-runs")) $("#refresh-runs").addEventListener("click", () => {
    loadCapsulesPage().catch((error) => {
      $("#run-status").hidden = false;
      $("#run-status").textContent = `${b80ErrorBrief(error)}`;
    });
  });

  $("#token-rows").addEventListener("click", (event) => {
    if (!canManageAccounts()) { syncTokenOwnerGate(); return; }
    if (!event.target || !event.target.closest) return;
    const revoke = event.target.closest("button[data-revoke]");
    if (revoke) { revokeToken(revoke.getAttribute("data-revoke")); return; }
    const use = event.target.closest("button[data-use-mcp]");
    if (use) configureMcpService(use.getAttribute("data-use-mcp"));
  });
  if ($("#mcp-service-disable")) $("#mcp-service-disable").addEventListener("click", disableMcpService);
  $("#refresh-root").addEventListener("click", refreshRoot);
  $("#root-audit").addEventListener("click", loadRootAudit);
  if (window.chrome && window.chrome.webview && typeof window.chrome.webview.addEventListener === "function") {
    window.chrome.webview.addEventListener("message", (event) => {
      let data = event.data;
      if (typeof data === "string") {
        try { data = JSON.parse(data); } catch (_) { return; }
      }
      if (data?.action === "picked-package" && data.kind === "library" && packagePickerEpoch === state.sessionEpoch) {
        packagePickerEpoch = null;
        applyPickedPackage(data.kind, data.path);
      }
    });
  }
  $("#refresh-plans").addEventListener("click", () => {
    loadPlans().catch((error) => {
      $("#plan-status").hidden = false;
      $("#plan-status").textContent = `${b80ErrorBrief(error)}`;
    });
  });
  $("#plan-rows").addEventListener("click", (event) => {
    const view = event.target && event.target.getAttribute && event.target.getAttribute("data-plan");
    const remove = event.target && event.target.getAttribute && event.target.getAttribute("data-delete");
    if (view) showPlan(view);
    if (remove) deletePlan(remove);
  });
  $("#refresh-operators").addEventListener("click", () => loadOperators());
  $("#operator-version").addEventListener("change", event => {
    operatorView.version = event.target.value;
    operatorView.page = 0;
    renderOperatorList();
  });
  $("#operator-search").addEventListener("input", () => { operatorView.page = 0; renderOperatorList(); });
  $("#operator-prev").addEventListener("click", () => { operatorView.page--; renderOperatorList(); });
  $("#operator-next").addEventListener("click", () => { operatorView.page++; renderOperatorList(); });
  $("#operator-list").addEventListener("keydown", event => {
    if ((event.key === "Enter" || event.key === " ") && event.target.matches("li[data-operator]")) {
      event.preventDefault();
      event.target.click();
    }
  });
  $("#operator-list").addEventListener("click", (event) => {
    const row = event.target.closest("li[data-operator]");
    if (row) showOperator(elementBinding(row));
  });
  $("#build-capsule").addEventListener("click", buildCapsule);
  $("#canvas-search").addEventListener("input", () => {
    canvasState.palette.page = 0;
    renderCanvasPalette();
  });
  $("#canvas").addEventListener("dragover", (event) => {
    event.preventDefault();
    event.dataTransfer.dropEffect = "copy";
  });
  $("#canvas").addEventListener("drop", (event) => {
    event.preventDefault();
    const files = event.dataTransfer.files;
    if (files?.length === 1 && /\.opgraph$/i.test(files[0].name)) return importCanvasGraph(files[0]);
    if (files?.length) return canvasRuns.dropCapsule(event);
    const operator = {
      operator_id: event.dataTransfer.getData("text/operator"),
      library_id: event.dataTransfer.getData("text/library"),
      library_version: event.dataTransfer.getData("text/library-version"),
    };
    if (!validBinding(operator)) return;
    const metrics = canvasViewportMetrics();
    if (!metrics) return;
    const view = canvasState.view;
    const x = ((event.clientX - metrics.left) / metrics.scaleX - view.x) / view.zoom - 116;
    const y = ((event.clientY - metrics.top) / metrics.scaleY - view.y) / view.zoom - 64;
    canvasAddNode(operator, { x: Math.max(0, x), y: Math.max(0, y) })
      .catch((error) => canvasStatus(`${b80ErrorBrief(error)}`));
  });
  $("#canvas-undo").addEventListener("click", canvasUndo);
  $("#canvas-redo").addEventListener("click", canvasRedo);
  $("#canvas-autolayout").addEventListener("click", canvasAutoLayout);
  $("#canvas-zoom-in").addEventListener("click", () => canvasZoomAround(1.15));
  $("#canvas-zoom-out").addEventListener("click", () => canvasZoomAround(1 / 1.15));
  $("#canvas-zoom-fit").addEventListener("click", canvasFitView);
  $("#canvas-empty-add").addEventListener("click", () => {
    if (canvasState.palette.source !== "installed") {
      Object.assign(canvasState.palette, {source:"installed", category:"", page:0});
      renderCanvasPalette();
    }
    $("#canvas-search").focus();
    canvasStatus("从左侧选择算子并拖入画布", "Choose an operator from the left palette and drag it onto the canvas.");
  });
  $("#canvas").addEventListener("wheel", (event) => {
    event.preventDefault();
    canvasZoomAround(event.deltaY < 0 ? 1.1 : 1 / 1.1, event.clientX, event.clientY);
  }, { passive: false });
  $("#canvas").addEventListener("mousedown", (event) => {
    if (event.button !== 0) return;
    if (event.target.closest(".workflow-node, button, input, select, textarea, .canvas-empty, .zoom-controls")) return;
    event.preventDefault();
    const metrics = canvasViewportMetrics();
    canvasState.pan = {
      sx: event.clientX, sy: event.clientY, x: canvasState.view.x, y: canvasState.view.y,
      scaleX: metrics ? metrics.scaleX : 1, scaleY: metrics ? metrics.scaleY : 1,
    };
    $("#canvas").classList.add("is-panning");
  });
  $("#canvas").addEventListener("dblclick", (event) => {
    if (event.target.closest(".workflow-node, button, input, select, textarea")) return;
    canvasFitView();
  });
  document.addEventListener("keydown", (event) => {
    if ($("#page-canvas").hidden || canvasState.busy || event.target.closest?.("dialog, input, select, textarea")) return;
    if (!(event.ctrlKey || event.metaKey)) return;
    if (event.key === "z" || event.key === "Z") {
      event.preventDefault();
      if (event.shiftKey) canvasRedo(); else canvasUndo();
    } else if (event.key === "y" || event.key === "Y") {
      event.preventDefault();
      canvasRedo();
    }
  });
  $("#canvas-save").addEventListener("click", () => saveCanvas());
  $("#canvas-export-graph").addEventListener("click", event => {
    event.currentTarget.closest("details").open = false;
    exportCanvasGraph();
  });
  $("#canvas-import-graph").addEventListener("click", event => {
    event.currentTarget.closest("details").open = false;
    $("#canvas-graph-file").click();
  });
  $("#canvas-graph-file").addEventListener("change", event => {
    const file = event.target.files[0];
    event.target.value = "";
    importCanvasGraph(file);
  });
  $("#canvas-check").addEventListener("click", checkCanvas);
  $("#canvas-submit").addEventListener("click", () => canvasRuns.review());
  $("#canvas-compare").addEventListener("click", compareCanvas);
  $("#canvas-keep").addEventListener("click", () => saveCanvas(true));
  $("#canvas-build").addEventListener("click", buildCanvas);
  $("#canvas-use").addEventListener("click", () => {
    if (!analysisPage.useCapsule(canvasState.capsule)) {
      canvasStatus("请先在分析页处理待确认的请求。", "Resolve the pending request in analysis first.");
    }
  });
  $("#canvas-graph-id").addEventListener("input", () => {
    canvasState.conflict = null;
    canvasResult("");
    canvasSyncActions();
  });
  $("#canvas-name").addEventListener("input", () => {
    canvasState.originalName = null;
    canvasSyncActions();
  });
  $("#canvas-open").addEventListener("click", () => openCanvas().catch((error) => canvasResult(`${b80ErrorBrief(error)}`)));
  $("#canvas-open-capsule").addEventListener("click", canvasRuns.browse);
  for (const type of ["dragover", "dragleave", "drop"])
    $("#canvas-review-dialog").addEventListener(type, canvasRuns.dropCapsule);
  $("#canvas-review-dialog").addEventListener("close", event => {
    if (!event.currentTarget.open) canvasRuns.close();
  });
  $("#canvas-clear").addEventListener("click", canvasClear);
  document.addEventListener("mousemove", (event) => {
    const pan = canvasState.pan;
    if (pan) {
      canvasState.view.x = pan.x + (event.clientX - pan.sx) / (pan.scaleX || 1);
      canvasState.view.y = pan.y + (event.clientY - pan.sy) / (pan.scaleY || 1);
      const viewport = $("#canvas-viewport");
      if (viewport) viewport.style.transform = `translate(${canvasState.view.x}px, ${canvasState.view.y}px) scale(${canvasState.view.zoom})`;
      return;
    }
    const drag = canvasState.drag;
    if (!drag) return;
    const node = canvasState.nodes.find((row) => row.key === drag.key);
    if (!node) return;
    if (!drag.moved) canvasPushHistory();
    node.x = Math.max(0, drag.ox + (event.clientX - drag.sx) / (canvasState.view.zoom * (drag.scaleX || 1)));
    node.y = Math.max(0, drag.oy + (event.clientY - drag.sy) / (canvasState.view.zoom * (drag.scaleY || 1)));
    drag.moved = true;
    const holder = document.querySelector(`#canvas-nodes .workflow-node[data-node="${drag.key}"]`);
    if (holder) {
      holder.style.left = `${node.x}px`;
      holder.style.top = `${node.y}px`;
    }
    renderCanvas();
  });
  document.addEventListener("mouseup", () => {
    if (canvasState.pan) {
      canvasState.pan = null;
      const canvas = $("#canvas");
      if (canvas) canvas.classList.remove("is-panning");
    }
    canvasState.drag = null;
    canvasState.link = null;
  });
}




async function main() {
  applyTheme();
  bind();
  if (state.token) {
    const epoch = state.sessionEpoch;
    let profile = null;
    try {
      profile = await runQuery("auth.profile");
    } catch (_) { /* enterApp surfaces expired sessions */ }
    // The boot profile lookup is session-scoped as well: a logout/login that
    // lands while it is in flight must not let the old account claim the new UI.
    if (epoch !== state.sessionEpoch) return;
    if (profile && profile.username) {
      state.account = { username: profile.username, role: profile.role || "" };
      syncAccountOwnerGate();
      syncTokenOwnerGate();
    }
    await enterApp();
    return;
  }
  showLogin();
  const epoch = state.sessionEpoch;
  const setup = await api("/api/bootstrap").catch(() => null);
  if (epoch === state.sessionEpoch && !state.token && setup?.bootstrap_required === true) {
    $("#bootstrap-hint").hidden = false;
  }
}

// -- fetched asset files (fetch-status / verify-assets, read only) ----------
function syncFetchButtons() {
  const ready = Boolean(state.token && $("#fetch-library").value);
  $("#fetch-status-btn").disabled = !ready || state.fetchRead?.action === "fetch-status";
  $("#verify-assets-btn").disabled = !ready || state.fetchRead?.action === "verify-assets";
  $("#fetch-summary").setAttribute("aria-busy", String(Boolean(state.fetchRead)));
}

function clearFetchFiles() {
  state.fetchFiles = null;
  $("#fetch-files").open = false;
  $("#fetch-files").hidden = true;
  $("#fetch-filter").value = "";
  $("#fetch-problems").checked = false;
  $("#fetch-tally").textContent = "";
  $("#fetch-rows").replaceChildren();
  $("#fetch-more").hidden = true;
}

function renderFetchFiles() {
  const view = state.fetchFiles;
  if (!view || !$("#fetch-files").open) return;
  const query = $("#fetch-filter").value.toLowerCase().trim();
  const problems = $("#fetch-problems").checked;
  const filtered = view.rows.filter(({file, reason}) =>
    (!problems || reason) && (!query || file.toLowerCase().includes(query)));
  const shown = filtered.slice(0, view.limit);
  $("#fetch-tally").textContent = L(`显示 ${shown.length} / ${filtered.length} 项`,
    `Showing ${shown.length} of ${filtered.length}`);
  $("#fetch-more").hidden = filtered.length <= shown.length;
  const list = $("#fetch-rows");
  list.replaceChildren();
  for (const {file, reason, row} of shown) {
    const li = document.createElement("li");
    const title = document.createElement("strong");
    title.textContent = file + " · " + (reason ? L(...reason) : L("已核实", "Verified"));
    title.classList.toggle("error", Boolean(reason));
    li.appendChild(title);
    if (row.status !== "no_source") {
      const declared = row.expected_bytes != null ? row.expected_bytes + " B · "
        : row.min_bytes != null && row.max_bytes != null ? row.min_bytes + "–" + row.max_bytes + " B · "
        : row.min_bytes != null ? "≥ " + row.min_bytes + " B · "
        : row.max_bytes != null ? "≤ " + row.max_bytes + " B · " : "";
      const actual = row.bytes == null ? "" : row.bytes + " B · ";
      const digest = document.createElement("code");
      digest.textContent = L("声明 ", "Expected ") + declared + (row.sha256 || L("未声明摘要", "No declared digest")) +
        "\n" + L("实测 ", "Observed ") + actual + (row.observed_sha256 || L("未核对摘要", "Digest not checked"));
      li.appendChild(digest);
    }
    list.appendChild(li);
  }
}

function filterFetchFiles() {
  if (state.fetchFiles) state.fetchFiles.limit = 50;
  renderFetchFiles();
}

function clearFetchReport() {
  state.fetchRead = null;
  clearFetchFiles();
  const note = $("#fetch-summary");
  assetMessage(note, "");
  note.hidden = true;
  note.classList.remove("error", "success");
  $("#fetch-raw").open = false;
  $("#fetch-raw").hidden = true;
  $("#fetch-result").hidden = true;
  $("#fetch-result").textContent = "";
  syncFetchButtons();
}

function setFetchLibraries(libraries, failed = false) {
  const select = $("#fetch-library");
  const prior = select.value;
  const hint = $("#fetch-hint");
  const rows = libraries.filter(row => row.name && row.version);
  for (const option of select.children) state.assetMessages.delete(option);
  select.replaceChildren();
  if (rows.length > 1) {
    const choice = new Option("", "");
    choice.disabled = true;
    select.add(choice);
    assetMessage(choice, ["请选择算子库与版本", "Choose a library and version"]);
  }
  for (const row of rows) {
    const option = new Option(row.name + " · " + row.version, JSON.stringify([row.name, row.version, row.digest]));
    select.add(option);
  }
  select.value = rows.length === 1 ? select.children[0].value : prior;
  if (rows.length > 1 && !select.value) select.value = "";
  $("#fetch-controls").hidden = !rows.length;
  hint.hidden = Boolean(rows.length);
  assetMessage(hint, rows.length ? "" : failed
    ? ["无法读取算子库列表。请刷新后再试。", "Could not load the library list. Refresh and try again."]
    : ["本根没有可查询下载记录的算子库。要核验本地链接文件，请打开上方已保存的计划。",
      "No installed library here supports download history. Open a saved plan above to verify linked files."]);
  if (prior !== select.value || !rows.length) clearFetchReport();
  else syncFetchButtons();
}

function resetFetchView() {
  $("#fetch-dest").value = "";
  $(".asset-fetched").open = false;
  setFetchLibraries([]);
  assetMessage($("#fetch-hint"), "");
  $("#fetch-hint").hidden = true;
}

function fetchCount(value) {
  return Number.isSafeInteger(value) && value >= 0;
}

function downloadScope(words, links) {
  if (links > 0) {
    words[0] += ` 另有 ${links} 个本地文件需要链接，不计入下载数。`;
    words[1] += ` ${links} local file${links === 1 ? " requires" : "s require"} linking and ${links === 1 ? "is" : "are"} excluded from the download count.`;
  }
  words[0] += " 这里只检查下载目录。请在已保存的计划中核验已安装的资产。";
  words[1] += " This check covers only the download folder. Verify installed assets in the saved plan.";
  return words;
}

function downloadHistory(report) {
  const {files_done: done, files_expected: total, files_verified: verified, files_partial: partial,
    files_failed: failed, bytes_done: bytes, failures} = report;
  if (report.action !== "library_assets_status" ||
      ![done, total, verified, partial, failed, bytes, report.link_files].every(fetchCount) ||
      verified > done || done + Math.max(partial, failed) > total ||
      !Array.isArray(failures) || failures.length !== failed) return null;
  return {error: failed > 0, words: downloadScope([
    `下载记录中完成 ${done} / ${total} 个文件，${verified} 个已核对声明摘要，${partial} 个未下载完，${failed} 个失败。已下载 ${bytes} 字节。`,
    `Download history shows ${done} / ${total} files complete, ${verified} with matching declared digests, ${partial} partial and ${failed} failed. Downloaded ${bytes} bytes.`
  ], report.link_files)};
}

function downloadVerification(report) {
  const {files, counts, results, failures, digest_expected, digest_checked, verified} = report;
  if (report.action !== "library_assets_verify" || !fetchCount(files) || files !== report.files_total ||
      !counts || !Array.isArray(results) || !Array.isArray(failures) ||
      !fetchCount(report.link_files) || !fetchCount(counts.no_source) || results.length !== files + counts.no_source) return null;

  // See docs/protocol/asset-library.md. A structural match alone cannot confirm a file.
  const tally = {ok: 0, missing: 0, size_mismatch: 0, digest_mismatch: 0, no_source: 0};
  const reasons = {
    missing: ["文件缺失", "Missing file"], no_source: ["缺少下载来源", "No download source"],
    size_mismatch: ["大小不符", "Size mismatch"], digest_mismatch: ["摘要不符", "Digest mismatch"],
    unpinned: ["未声明摘要", "No declared digest"], unchecked: ["未核对摘要", "Digest not checked"]
  };
  let expected = 0, checked = 0, bytes = 0;
  let sized = 0, sizesChecked = 0, expectedBytes = 0;
  const rows = [];
  const targets = new Set();
  for (const row of results) {
    if (!row || !Object.hasOwn(tally, row.status) || typeof row.id !== "string" || !row.id) return null;
    tally[row.status]++;
    let reason = row.status;
    if (row.status !== "no_source") {
      if (!row.path || typeof row.path !== "string" || !row.target || typeof row.target !== "string" ||
          targets.has(row.target) || (row.expected_bytes !== null && !fetchCount(row.expected_bytes)) ||
          (row.sha256 !== null && !assetDigest(row.sha256)) ||
          (row.observed_sha256 !== null && !assetDigest(row.observed_sha256))) return null;
      const {expected_bytes: exact, min_bytes: low, max_bytes: high} = row;
      const outside = size => (low !== undefined && size < low) || (high !== undefined && size > high);
      if ((low !== undefined && !fetchCount(low)) || (high !== undefined && !fetchCount(high)) ||
          (low !== undefined && high !== undefined && low > high) ||
          (exact !== null && outside(exact))) return null;
      if (exact !== null || low !== undefined || high !== undefined) {
        sized++;
        expectedBytes += exact ?? 0;
        if (row.status !== "missing") sizesChecked++;
      }
      targets.add(row.target);
      if (row.sha256) expected++;
      if (row.observed_sha256) checked++;
      if (row.status === "missing") {
        if (row.bytes !== null || row.observed_sha256 !== null) return null;
      } else {
        if (!fetchCount(row.bytes) || (!row.sha256 && row.observed_sha256)) return null;
        bytes += row.bytes;
        const wrongSize = row.mirror_size_mismatch || outside(row.bytes) || (exact !== null && row.bytes !== exact);
        const wrongDigest = row.observed_sha256 && row.observed_sha256 !== row.sha256;
        if (row.status !== (wrongDigest ? "digest_mismatch" : wrongSize ? "size_mismatch" : "ok")) return null;
        if (row.status === "ok") reason = !row.sha256 ? "unpinned" : !row.observed_sha256 ? "unchecked" : "";
      }
    }
    rows.push({row, file: [row.id, row.path].filter(Boolean).join(" · "), reason: reasons[reason]});
  }
  const issues = rows.filter(item => item.reason);
  const complete = files > 0 && !issues.length;
  if (Object.keys(tally).some(key => tally[key] !== counts[key]) || failures.length !== results.length - tally.ok ||
      expected !== digest_expected || checked !== digest_checked || report.digest_unchecked !== expected - checked ||
      report.length_expected !== sized || report.length_checked !== sizesChecked ||
      report.bytes_expected !== expectedBytes || report.bytes_seen !== bytes || verified !== complete) return null;
  const matched = rows.filter(({row}) => row.sha256 && row.sha256 === row.observed_sha256).length;
  const words = complete
    ? [`摘要核验通过 ${checked} / ${files} 个文件。`, `Verified digests for ${checked} / ${files} files.`]
    : !results.length ? ["没有可核验的下载文件。", "No downloaded files to verify."]
    : [`未能核实全部文件。摘要相符 ${matched} / ${files}，已核对摘要 ${checked} / ${files}，其中 ${expected} 个声明了摘要。`,
      `Verification incomplete. Matching digests for ${matched} / ${files} files. Checked digests for ${checked} / ${files} files. Declared digests for ${expected}.`];
  downloadScope(words, report.link_files);
  for (const {file, reason} of issues.slice(0, 5)) {
    words[0] += "\n" + file + " · " + reason[0];
    words[1] += "\n" + file + " · " + reason[1];
  }
  if (issues.length > 5) {
    words[0] += `\n另有 ${issues.length - 5} 项，请查看原始报告。`;
    words[1] += `\nSee the original report for ${issues.length - 5} more issues.`;
  }
  return {words, rows, error: !complete};
}

function fetchProblem(code) {
  if (code === "asset_plan_conflict") return ["此版本的来源与文件声明不符。请检查算子库中的文件清单和下载来源。",
    "The sources conflict with this version’s file declarations. Check the files and sources in the library."];
  if (code === "asset_plan_missing") return ["此版本未附下载计划。请选择其他版本或打开已保存的计划。",
    "This version has no download plan. Choose another version or open a saved plan."];
  if (code === "library_not_installed") return ["该版本已卸载。请刷新算子库列表。", "This version has been removed. Refresh the library list."];
  if (["permission_denied", "unauthorized", "forbidden", "not_logged_in"].includes(code)) {
    return ["请重新登录并核对访问权限。", "Sign in again and check your access."];
  }
  if (code === "asset_source_missing") return ["计划缺少下载来源。请查看已保存的计划。", "A download source is missing. Review the saved plan."];
  return ["无法确认下载文件的检查结果。请核对目录和连接后重试。",
    "No file check result was confirmed. Check the folder and connection, then try again."];
}

async function readFetchedAssets(action) {
  const verify = action === "verify-assets";
  const choice = $("#fetch-library").value;
  if (!state.token || !choice || state.fetchRead?.action === action) return;
  const [library, version] = JSON.parse(choice);
  const dest = $("#fetch-dest").value.trim();
  const args = dest ? {library, version, dest} : {library, version};
  clearFetchReport();
  const request = state.fetchRead = {action, epoch: state.sessionEpoch};
  const current = () => state.fetchRead === request && request.epoch === state.sessionEpoch;
  const note = $("#fetch-summary");
  syncFetchButtons();
  note.hidden = false;
  assetMessage(note, verify ? ["正在核对全部下载文件的摘要…", "Checking digests for all downloaded files…"]
    : ["正在读取下载记录…", "Reading download history…"]);
  try {
    // Incomplete verification returns the per-file report with a nonzero exit code.
    const reply = await api("/api/execute", {
      method: "POST", body: JSON.stringify({command: "library-installer." + action, args})
    });
    if (!current()) return;
    const report = reply.result;
    const matches = report?.library === library && report.library_version === version && report.dest &&
      typeof report.dest === "string" && assetDigest(report.plan_id);
    const incomplete = verify && report?.verified === false;
    const validExit = incomplete ? reply.ok === false && reply.exit_code === 4
      : reply.ok === true && reply.exit_code === 0 && !reply.error;
    const summary = matches && validExit && (verify ? downloadVerification(report) : downloadHistory(report));
    if (!summary) throw reply.error || new Error();
    if (summary.rows?.length) {
      state.fetchFiles = {rows: summary.rows, limit: 50};
      $("#fetch-files").hidden = false;
    }
    assetMessage(note, summary.words);
    note.classList.toggle("error", summary.error);
    note.classList.toggle("success", verify && !summary.error);
    $("#fetch-result").textContent = pretty(report);
    $("#fetch-result").hidden = false;
    $("#fetch-raw").hidden = false;
  } catch (error) {
    if (!current()) return;
    assetMessage(note, fetchProblem(error?.code));
    note.classList.add("error");
  } finally {
    if (current()) {
      state.fetchRead = null;
      if (choice !== $("#fetch-library").value || dest !== $("#fetch-dest").value.trim()) clearFetchReport();
      else syncFetchButtons();
    }
  }
}


// -- build80: assets page — full dependency list, editable resources, target-aware file manager --
const ASSET_SOURCE_LABELS = { https: "HTTPS 下载", http: "HTTP 下载", rsync: "rsync 下载", scp: "SCP 下载", git: "Git 仓库", local: "本地路径" };
const ASSET_KIND_LABELS = { resource: "资源", file: "文件", directory: "文件夹", "dependency-set": "依赖集" };
const ASSET_LOCAL_MODE_LABELS = { link: "链接（直接使用目标根已有文件）", hardlink: "硬链接", copy: "复制到工作区" };

function assetEsc(value) { return esc(value == null ? "" : String(value)); }
function assetTargetLabel(target) {
  if (!target || target === "local") return L("本根", "This root");
  const row = (state.rootTargets || []).find((item) => String(item.target || "") === String(target));
  return row ? (row.label || row.target || String(target)) : String(target);
}
function targetRootRow(target) {
  const wanted = String(target || "local");
  return (state.rootTargets || []).find((row) => String(row.target || (row.local ? "local" : "")) === wanted) || null;
}
function targetRootCanAdmin(target) {
  if (!state.token) return false;
  if (!target || target === "local") return ["owner", "admin"].includes(state.account?.role);
  return targetRootRow(target)?.admin === true;
}
function targetAdminDenialText(target) {
  const label = assetTargetLabel(target || "local");
  return L(`只有${label}的所有者或管理员可以部署资产。管理权限仅适用于授予该权限的根。`,
    `Only an owner or administrator can deploy assets here (${label}). Each root grants its own permissions.`);
}
function assetPlanOwnerName(plan) {
  if (!plan || typeof plan !== "object") return "";
  if (typeof plan.owner === "string" && plan.owner) return plan.owner;
  const createdBy = plan.created_by;
  if (createdBy && typeof createdBy === "object") return String(createdBy.username || createdBy.account || createdBy.name || "");
  if (typeof createdBy === "string") return createdBy;
  return "";
}
function historicalAssetPlan(plan) {
  return plan?.schema === "asset-plan/1" || (typeof plan?.plan_id === "string" && /^asp1_[a-f0-9]{32}$/.test(plan.plan_id));
}
function assetPlanRowCanManage(plan, target) {
  if (historicalAssetPlan(plan)) return false;
  if (!plan || typeof plan !== "object") return false;
  if (typeof plan.can_manage === "boolean") return plan.can_manage;
  if (typeof plan.can_edit === "boolean") return plan.can_edit;
  // Defensive fallback only when the server omitted the capability field.
  const owner = assetPlanOwnerName(plan);
  const row = targetRootRow(target || "local");
  if (!row || row.local) {
    if (state.account && ["owner", "admin"].includes(state.account.role)) return true;
    return Boolean(owner && state.account && owner === state.account.username);
  }
  if (row.admin === true) return true;
  return Boolean(owner && row.account && owner === String(row.account));
}
function assetCount(n, zh, singular, plural = singular + "s") {
  return n + " " + L(zh, n === 1 ? singular : plural);
}
function assetPlanCompletenessBits(plan) {
  if (!plan || typeof plan.complete !== "boolean") return null;
  const count = typeof plan.entry_count === "number" ? " · " + assetCount(plan.entry_count, "条", "entry", "entries") : "";
  const unresolved = plan.unresolved_count ?? "?";
  return {
    ok: plan.complete,
    text: (plan.complete ? L("清单完整", "All entries listed") : L(`清单未完整 · 未解析 ${unresolved} 项`, `${unresolved} unresolved`)) + count,
  };
}
function assetFailure(error, zh, en) {
  const code = String(error?.code || "");
  const known = {
    cancelled: ["已取消操作", "Operation cancelled"],
    forbidden: ["当前账户没有此操作的权限", "This account does not have permission"],
    unauthorized: ["登录已失效，请重新登录", "Sign in again"],
    ticket_required: ["需要管理员确认", "Administrator confirmation required"],
    ticket_consumed: ["此次批准已使用", "Approval already used"],
    plan_not_found: ["未找到资产计划", "Plan not found"],
    asset_plan_invalid: ["资产计划校验未通过", "Invalid asset plan"],
    asset_plan_read_only: ["历史记录只供查看，请从冻结胶囊或已安装的算子库重新提取计划", "Read-only history. Extract a new plan from a frozen capsule or installed library."],
    asset_plan_id_mismatch: ["计划编号或内容摘要与文件不符", "The plan ID or digest differs from the file"],
    asset_plan_changed: ["计划已更改，请重新载入", "The plan changed. Reopen it to continue"],
    operator_selection_changed: ["算子库或版本已变更，请刷新后重新选择", "Library or version changed. Refresh and select again"],
    asset_plan_exists: ["已有此计划，可从列表中打开", "This plan already exists. Open it from the saved list"],
    asset_schema_invalid: ["请检查资产来源和获取方式，计划不能设置运行环境或存放位置", "Check asset sources and acquisition methods. Omit environment and storage settings."],
    invalid_request: ["请求参数不完整", "Check the request fields"],
    invalid_json: ["请选择有效的 JSON 文件", "Choose a valid JSON file"],
    invalid_plan_file: ["计划文件必须包含一个 JSON 对象", "Choose a file containing one JSON object"],
    not_found: ["未找到目标资源", "Resource not found"],
  };
  const aliases = {permission_denied:"forbidden", unauthorised:"unauthorized", not_logged_in:"unauthorized",
                   asset_plan_not_found:"plan_not_found", invalid_plan:"asset_plan_invalid"};
  const name = Object.hasOwn(aliases, code) ? aliases[code] : code;
  const reason = Object.hasOwn(known, name) ? known[name] : ["请核对输入、权限和连接", "Check the inputs, permissions and connection"];
  const suffix = /^[a-z0-9_]{1,72}$/.test(code) ? " · " + code : "";
  return [(zh ? zh + "。" : "") + reason[0] + suffix, (en ? en + ". " : "") + reason[1] + suffix];
}

function assetErrorText(error) {
  return L(...assetFailure(error));
}
function assetBytes(value) {
  const n = Number(value);
  if (!isFinite(n) || n < 0) return "—";
  if (n < 1024) return `${n} B`;
  const units = ["KB", "MB", "GB", "TB"];
  let v = n / 1024;
  let i = 0;
  while (v >= 1024 && i < units.length - 1) { v /= 1024; i += 1; }
  return `${v.toFixed(v >= 10 ? 1 : 2)} ${units[i]}`;
}
function assetKindLabel(kind) {
  const key = String(kind || "");
  return ASSET_KIND_LABELS[key] || (key || "资源");
}
function assetShortSha(value) {
  const text = String(value || "");
  return text.length > 16 ? `${text.slice(0, 16)}…` : text;
}

function finishAssetExtraction() {
  state.assetMessages.delete(state.assetResolving.button);
  state.assetResolving = false;
  setExtractLabels();
  syncAssetActions();
}

function resetAssetPlan() {
  if (state.assetPlan?.plan.capsule_id || state.assetResolving?.capsule) assetStatus("");
  if (state.assetResolving?.capsule) finishAssetExtraction();
  state.assetPlan = null;
  const link = $("#asset-original-download");
  if (link.hasAttribute("href")) URL.revokeObjectURL(link.href);
  link.removeAttribute("href");
  link.onclick = null;
  link.hidden = $("#asset-original").hidden = true;
  assetMessage(link, "");
  assetMessage($("#asset-copy-note"), "");
}

function relativeAssetPath(path) {
  return typeof path === "string" && !/[\\:\x00-\x1f\x7f-\x9f]/.test(path) &&
    path.split("/").every(part => part && part.trim() === part && part !== "." && part !== "..");
}

function canonicalAssetPlan(body) {
  return JSON.stringify(body, (_, value) => value && typeof value === "object" && !Array.isArray(value)
    ? Object.fromEntries(Object.keys(value).sort().map(key => [key, value[key]])) : value);
}

function validAssetBindings({source, operators}) {
  const refs = source?.implementations;
  if (!refs || typeof refs !== "object" || Array.isArray(refs) ||
      !operators || typeof operators !== "object" || Array.isArray(operators) ||
      !Object.keys(refs).length || Object.keys(refs).length !== Object.keys(operators).length) return false;
  return Object.entries(refs).every(([key, binding]) =>
    validBinding(binding) && Object.keys(binding).length === 3 &&
    bindingKey(binding) === key && Array.isArray(operators[key]));
}

// Compare the saved copy with the frozen document, allowing only edited hard-link paths.
// Always hash and download the original UTF-8 bytes, never the editor's serialization.
async function checkedCapsuleAssetPlan(result, capsule, requestId = null) {
  const plan = result?.plan, frozen = result?.frozen_asset_plan;
  if ((requestId ? plan?.asset_request_id !== requestId : !result?.plan_path || plan?.asset_request_id !== undefined) ||
      !verificationRef(plan) || result.plan_id !== plan.plan_id ||
      (requestId && (!plan.created_by?.root_id || !plan.created_by.account_created_at ||
        (localRootRow()?.root_id && plan.created_by.root_id !== localRootRow().root_id) ||
        (state.account?.created_at && plan.created_by.account_created_at !== state.account.created_at))) ||
      plan.capsule_id !== capsule || plan.source?.type !== "capsule" || plan.schema !== "asset-plan" || !validAssetBindings(plan) ||
      plan.created_by?.username !== state.account?.username || !Array.isArray(plan.source.files) ||
      !Array.isArray(plan.entries) || plan.entries.length !== plan.source.files.length ||
      typeof result.local_edits !== "boolean" || !assetDigest(frozen?.sha256) ||
      typeof frozen.content !== "string") return null;
  try {
    const original = JSON.parse(frozen.content);
    let edited = false;
    const entries = plan.entries.map((entry, i) => {
      const prior = original.entries[i].sources;
      const links = entry.sources.filter(source => source.kind === "local");
      if (links.length > 1 || links.some(source => source.mode !== "hardlink" ||
          !relativeAssetPath(source.path) || Object.keys(source).length !== 3)) throw new Error();
      const downloads = list => list.filter(source => source.kind !== "local");
      if (!entry.sources.length || canonicalAssetPlan(downloads(entry.sources)) !== canonicalAssetPlan(downloads(prior)))
        throw new Error();
      if (canonicalAssetPlan(entry.sources) !== canonicalAssetPlan(prior)) edited = true;
      const sources = prior;
      return {...entry, sources};
    });
    const {schema, source, operators, bytes_total} = plan;
    const expected = canonicalAssetPlan({schema, source, operators, entries, bytes_total});
    if (edited !== result.local_edits || expected !== frozen.content) return null;
    if (!crypto.subtle) return {bytes:null};
    const bytes = new TextEncoder().encode(frozen.content);
    return await contentDigest(bytes) === frozen.sha256 ? {bytes} : null;
  } catch (_) {
    return null;
  }
}

function showOriginalPlan(verified, edited) {
  const selection = state.assetPlan, epoch = state.sessionEpoch;
  const {capsule_id, plan_id} = selection.plan;
  const link = $("#asset-original-download");
  $("#asset-original").hidden = false;
  const note = edited ? ["已保留本地修改，当前显示的是副本。", "Local edits were kept. You are viewing the copy."]
    : ["当前编辑的是本地副本。", "You are editing the local copy."];
  if (verified.bytes) {
    link.href = URL.createObjectURL(new Blob([verified.bytes], {type:"application/json;charset=utf-8"}));
    link.onclick = event => {
      if (epoch !== state.sessionEpoch || selection !== state.assetPlan || $("#page-assets").hidden ||
          $("#asset-plan-capsule").value !== capsule_id || state.editingAssetPlan?.capsule_id !== capsule_id ||
          state.editingAssetPlan.plan_id !== plan_id) {
        event.preventDefault();
        resetAssetPlan();
      }
    };
    link.hidden = false;
    assetMessage(link, ["下载计划原件（JSON）", "Download original plan (JSON)"]);
  } else {
    note[0] += "此页面无法核验原件摘要，下载已停用。";
    note[1] += " This page cannot verify the original digest. Download is disabled.";
  }
  assetMessage($("#asset-copy-note"), note);
}

// A request references the executing root's verified original. It is never the
// administrator's personal capsule, and opening it cannot create a saved copy.
async function checkedRequestOriginal(frozen, row) {
  if (!crypto.subtle || frozen?.sha256 !== row.asset_plan_sha256 || typeof frozen.content !== "string") return null;
  const bytes = new TextEncoder().encode(frozen.content);
  if (await contentDigest(bytes) !== row.asset_plan_sha256) return null;
  const {schema, source, entries, operators, bytes_total} = JSON.parse(frozen.content);
  const only = (obj, fields) => obj && typeof obj === "object" && !Array.isArray(obj) &&
    Object.keys(obj).every(key => fields.includes(key));
  if (schema !== "asset-plan" || source?.type !== "capsule" || !only(source, ["type", "files", "implementations"]) ||
      !Array.isArray(entries) || !entries.length || !Array.isArray(source.files) || entries.length !== source.files.length ||
      canonicalAssetPlan({schema, source, operators, entries, bytes_total}) !== frozen.content) return null;
  const refs = new Set();
  let total = 0;
  for (const [i, entry] of entries.entries()) {
    const file = source.files[i], digest = entry?.sha256;
    if (!assetDigest(digest) || file?.selector?.sha256 !== digest || file.id !== entry.id ||
        !only(file, ["kind","id","mount","required","selector"]) || file.kind !== "file" || file.required !== true ||
        !only(file.selector, ["sha256","min_bytes","max_bytes","media_type"]) || !relativeAssetPath(file.mount) ||
        file.mount.includes("/") || typeof entry.id !== "string" || !/^[a-z][a-z0-9_]{1,31}$/.test(entry.id) ||
        !only(entry, ["id","kind","version","sha256","placement","platform","unpack","sources","size"]) ||
        entry.kind !== "resource" || entry.version !== digest ||
        (Object.hasOwn(entry, "placement") !== Object.hasOwn(entries[0], "placement")) ||
        ("placement" in entry && entry.placement !== "assets/blobs/" + digest) ||
        entry.platform !== "any" || entry.unpack !== "none" || !Array.isArray(entry.sources) || !entry.sources.length ||
        ("size" in entry && (!Number.isSafeInteger(entry.size) || entry.size < 0))) return null;
    let local = false;
    for (const src of entry.sources) {
      if (src.kind === "local") {
        if (local || !only(src, ["kind","mode","path"]) || src.mode !== "hardlink" || !relativeAssetPath(src.path)) return null;
        local = true;
      } else {
        if (src.kind !== "https" || !only(src, ["kind","url"]) || typeof src.url !== "string" ||
            !/^https:\/\/[^\s\\?#]+$/.test(src.url)) return null;
        const url = new URL(src.url);
        if (url.username || url.password || !url.hostname) return null;
      }
    }
    refs.add(entry.id + "@any@" + digest);
    total += entry.size ?? 0;
  }
  if (!validAssetBindings({source, operators})) return null;
  const names = Object.keys(source.implementations);
  if (total !== bytes_total || refs.size !== entries.length || !only(operators, names) ||
      !names.every(key => operators[key].every(ref => refs.has(ref))) || new Set(Object.values(operators).flat()).size !== refs.size) return null;
  return {bytes, body:{schema, source, operators, entries, bytes_total}};
}

const assetRequests = (() => {
  const panel = $("#asset-requests"), list = $("#asset-requests-list"), preview = $("#asset-requests-preview");
  const download = $("#asset-requests-download"), copy = $("#asset-requests-copy");
  const status = words => assetMessage($("#asset-requests-status"), words);
  const identity = () => JSON.stringify([state.sessionEpoch, state.account?.username, state.account?.role,
    state.account?.created_at, localRootRow()?.root_id]);
  const allowed = () => !$("#page-assets").hidden && targetRootCanAdmin("local");
  const current = view => view === selection && allowed() && panel.open && view.identity === identity() &&
    list.value === (view.row?.request_id || "");
  let rows = [], selection;

  function clear() {
    selection = null;
    if (download.hasAttribute("href")) URL.revokeObjectURL(download.href);
    download.removeAttribute("href");
    download.hidden = preview.hidden = copy.disabled = copy.hidden = true;
    preview.textContent = "";
    status("");
  }

  function reset() {
    clear();
    rows = [];
    list.replaceChildren();
    list.disabled = $("#asset-requests-warning").hidden = true;
    panel.open = false;
    panel.hidden = true;
  }

  function sync() {
    if (!allowed() || (selection && selection.identity !== identity())) reset();
    panel.hidden = !allowed();
    copy.disabled = copy.hidden || selection?.saving || assetEditorDirty() || Boolean(state.assetResolving ||
      state.assetPlanRunBusy || state.assetSaveBusy || state.assetUploadBusy);
  }

  function sameRequest(row, reply) {
    return ["request_id","account","run_id","capsule_id","asset_plan_sha256"].every(key => reply?.[key] === row[key]);
  }

  async function read(row = null) {
    clear();
    if (!allowed() || !panel.open) return;
    if (!row) {
      rows = [];
      list.replaceChildren();
      list.disabled = $("#asset-requests-warning").hidden = true;
    }
    const view = selection = {row, identity:identity()};
    status(["正在核对缺件请求…", "Checking asset requests…"]);
    try {
      const outcome = await executeCommand("analysis.asset-requests", row ? {asset_request:row.request_id} : {});
      if (!current(view)) return;
      if (outcome?.ok !== true) throw outcome?.error || new Error();
      const result = outcome.result;
      if (!row) {
        const items = result.requests;
        if (typeof result.incomplete !== "boolean" || !Array.isArray(items) ||
            !items.every(item => assetDigest(item?.request_id) && assetDigest(item.asset_plan_sha256) &&
              validJob({...item, state:"failed"}) && typeof item.account === "string" &&
              /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/.test(item.account)) ||
            new Set(items.map(item => item.request_id)).size !== items.length) throw new Error();
        rows = items;
        list.replaceChildren(new Option("—", ""), ...items.map(item =>
          new Option(item.account + " · " + item.run_id, item.request_id)));
        list.disabled = !items.length;
        $("#asset-requests-warning").hidden = !result.incomplete;
        status(items.length ? ["选择请求以只读查看计划原件。", "Select a request to view the read-only original."]
          : ["暂无可核验的请求。", "No verified requests to show."]);
        return;
      }
      if (!sameRequest(row, result.request)) throw new Error();
      const frozen = result.frozen_asset_plan;
      const checked = await checkedRequestOriginal(frozen, row);
      if (!current(view)) return;
      if (!checked) throw new Error();
      download.href = URL.createObjectURL(new Blob([checked.bytes], {type:"application/json;charset=utf-8"}));
      preview.textContent = [row.account, row.run_id, row.capsule_id, "SHA-256 " + row.asset_plan_sha256,
        pretty(checked.body)].join("\n");
      view.frozen = frozen;
      download.hidden = preview.hidden = copy.hidden = false;
      status(["已核验计划原件。查看不会触发部署。", "Original plan verified. Viewing it does not deploy assets."]);
      sync();
    } catch (error) {
      if (!current(view)) return;
      if (error?.status === 401) return signOutLocal();
      if (error?.status === 403 || ["permission_denied","forbidden"].includes(error?.code)) return reset();
      clear();
      status(["无法核验请求或计划原件。请刷新请求。", "Could not verify the request or original plan. Refresh requests."]);
    }
  }

  async function save() {
    const view = selection, editor = state.editingAssetPlan;
    if (!view?.frozen || !current(view) || copy.disabled || assetEditorDirty()) return;
    const {row, frozen} = view;
    view.saving = copy.disabled = true;
    status(["正在核对本根副本…", "Checking the local copy…"]);
    try {
      const outcome = await executeCommand("analysis.save-asset-request",
        {asset_request:row.request_id, asset_plan_sha256:row.asset_plan_sha256});
      if (!current(view)) return;
      if (outcome?.ok !== true) throw outcome?.error || new Error();
      const result = outcome.result;
      if (!sameRequest(row, result.request) ||
          !(await checkedCapsuleAssetPlan({...result, frozen_asset_plan:frozen}, row.capsule_id, row.request_id))?.bytes) {
        throw new Error();
      }
      if (!current(view)) return;
      const plans = await loadSavedAssetPlans();
      if (!current(view)) return;
      const matches = plans?.filter(plan => plan.plan_id === result.plan_id);
      if (matches?.length !== 1 || matches[0].can_manage !== true ||
          canonicalAssetPlan(assetPlanOutboundPayload(matches[0])) !== canonicalAssetPlan(result.plan)) throw new Error();
      if (editor !== state.editingAssetPlan || assetEditorDirty() || state.assetSaveBusy || state.assetPlanRunBusy ||
          state.assetResolving || state.assetUploadBusy) {
        status(["已保存副本。请在本根计划列表中打开。", "Copy saved. Open it in the list of saved plans."]);
        return;
      }
      await openAssetPlanEditor(result.plan);
      if (current(view)) status(result.local_edits
        ? ["已保留本地路径修改。部署须另行确认。", "Local path edits kept. Deployment requires separate approval."]
        : ["已打开本根副本。部署须另行确认。", "Local copy opened. Deployment requires separate approval."]);
    } catch (error) {
      if (!current(view)) return;
      if (error?.status === 401) return signOutLocal();
      if (error?.status === 403 || ["permission_denied","forbidden"].includes(error?.code)) return reset();
      status(["无法确认本根副本。请刷新并核对已保存的计划。", "Local copy unconfirmed. Refresh and check saved plans."]);
    } finally {
      if (current(view)) { view.saving = false; sync(); }
    }
  }

  function bind() {
    panel.ontoggle = () => { if (panel.open) read(); else { reset(); sync(); } };
    $("#asset-requests-refresh").onclick = () => read();
    list.onchange = () => {
      const row = rows.find(item => item.request_id === list.value);
      if (row) read(row);
      else clear();
    };
    download.onclick = event => {
      if (!selection?.frozen || !current(selection)) { event.preventDefault(); clear(); }
    };
    copy.onclick = save;
  }
  return {bind, reset, sync};
})();

function selectedAssetOperators() {
  return Array.from(document.querySelectorAll("#asset-operators input[data-asset-operator]:checked")).map((box) => box.value);
}

function renderAssetOperatorCount() {
  const boxes = Array.from(document.querySelectorAll("#asset-operators input[data-asset-operator]"));
  const picked = boxes.filter((box) => box.checked).length;
  const visible = boxes.filter((box) => {
    const label = box.closest("label[data-operator-entry]");
    return label && !label.hidden;
  }).length;
  const count = $("#asset-operator-count");
  if (count) {
    count.textContent = boxes.length
      ? L(`已选择 ${picked} / ${boxes.length} 个算子${visible < boxes.length ? ` · 筛选显示 ${visible} 个` : ""}`, `${picked} / ${boxes.length} operators selected${visible < boxes.length ? ` · ${visible} match the filter` : ""}`)
      : L("没有可选的算子。", "No operators available.");
  }
  const toggle = $("#asset-operators-toggle");
  if (toggle) {
    toggle.textContent = state.assetOperatorsCollapsed ? "展开清单" : "折叠清单";
    toggle.setAttribute("aria-expanded", state.assetOperatorsCollapsed ? "false" : "true");
    toggle.disabled = boxes.length === 0;
  }
  const host = $("#asset-operators");
  if (host) host.hidden = Boolean(state.assetOperatorsCollapsed);
}

const assetLabels = {
  "本根收到的缺件请求": "Asset requests on this root",
  "资产补齐后仍保留请求记录。查看原件或建立副本不会自动部署或重跑。": "Requests remain visible after assets are supplied. Viewing the original or creating a copy does not deploy assets or rerun the capsule.",
  "请求账户与运行号": "Requesting account and run ID",
  "刷新请求": "Refresh requests",
  "部分请求无法核验，列表可能不完整。": "Some requests could not be verified. The list may be incomplete.",
  "下载计划原件（JSON）": "Download original plan (JSON)",
  "建立或打开本根副本": "Create or open local copy",
  "请先选择本根胶囊。": "Choose a capsule on this root.",
  "无法读取本根胶囊": "Could not read local capsules",
  "本根已安装": "Installed on this root",
  "没有可用的本根胶囊": "No local capsules available",
  "尚未安装算子库": "No operator library installed yet",
  "无法读取本根已安装依赖": "Could not read libraries installed on this root",
  "展开清单": "Expand list",
  "正在读取该算子库的算子清单…": "Loading operators for this library…",
  "该算子库没有可选算子。": "This operator library has no available operators.",
  "没有可选的算子。": "No operators available.",
  "本根还没有安装算子库。请先到“算子库”页安装，再回来提取。": "No operator library is installed on this root yet. Install one on the Libraries page, then come back to extract.",
  "应用": "Apply",
  "未设置来源": "No source",
  "硬链接": "Hard link",
  "部署已保存的计划": "Deploy saved plan"
};
Object.assign(I18N_EN, assetLabels);
for (const [zh, en] of Object.entries(assetLabels)) I18N_ZH[en] = zh;

function localizeAssetChoices() {
  for (const [index, label] of [...document.querySelectorAll("#asset-operators label[data-operator-entry]")].entries()) {
    const op = state.assetOperators[index], title = label.querySelector(".asset-operator-title");
    if (!op?.descriptions || !title || op.operator_id !== label.querySelector("input")?.value) continue;
    const text = libraryLabel(op) + " · " + (op.descriptions[currentLanguage()] || op.operator_id);
    title.textContent = text;
    label.dataset.operatorEntry = (op.operator_id + " " + text).toLowerCase();
  }
  filterAssetOperators();
  if (!state.assetResolving) setExtractLabels();
  for (const option of document.querySelectorAll("#asset-plan-capsule option[data-steps]")) {
    option.textContent = option.value + " · " + assetCount(Number(option.dataset.steps), "步", "step");
  }
  for (const tag of document.querySelectorAll("#asset-resources-list .asset-download-sources .asset-tag")) {
    tag.textContent = tag.closest(".asset-resource-source").querySelector(".asset-tag-link")
      ? L("已停用下载", "Downloads disabled") : L("下载来源", "Download sources");
  }
  for (const tag of document.querySelectorAll("#asset-resources-list .asset-tag-link")) {
    if (tag.parentElement.querySelector(".asset-download-sources")) tag.textContent = L("自选链接", "Local override");
  }
  const field = $("#asset-rs-path");
  if (field && hasDeclaredFiles(state.editingAssetPlan)) {
    const editor = field.closest(".asset-resource-edit");
    editor.querySelector("[data-link-label]").textContent = workspacePathLabel();
    editor.querySelector(".asset-edit-hint").textContent = workspaceLinkHint();
    editor.querySelector("[data-asset-resource-apply]").textContent = L("应用", "Apply");
    editor.querySelector("[data-asset-resource-cancel]").textContent = L("取消", "Cancel");
  }
  for (const item of document.querySelectorAll("#asset-resources-list [data-asset-resource-edit]")) {
    const entry = state.editingAssetPlan?.entries?.[Number(item.dataset.assetResourceEdit)];
    item.textContent = L("编辑", "Edit");
    item.setAttribute("aria-label", L("编辑资源 ", "Edit resource ") + (entry?.id || entry?.requirement_id || ""));
  }
}

function setExtractLabels() {
  $("#asset-resolve-library").textContent = L("从算子库提取资产计划", "Extract asset plan from library");
  $("#asset-resolve-capsule").textContent = L("从胶囊提取资产计划", "Extract asset plan from capsule");
}

function workspacePathLabel() {
  return L("管理员工作区内的相对路径", "Relative path in the administrator's workspace");
}
function workspaceLinkHint() {
  return L("部署时核对 SHA-256，再将文件硬链接到本根资产库。",
    "Deployment verifies SHA-256 before linking the file to the local asset library.");
}

function filterAssetOperators() {
  const input = $("#asset-operator-filter");
  const term = String((input && input.value) || "").trim().toLowerCase();
  for (const label of document.querySelectorAll("#asset-operators label[data-operator-entry]")) {
    label.hidden = Boolean(term) && !String(label.dataset.operatorEntry || "").includes(term);
  }
  renderAssetOperatorCount();
}

function planLibraryChoice(row) {
  return row.standalone ? row.name : JSON.stringify([row.name, row.version, row.digest]);
}

async function loadAssetPlanOperators() {
  const epoch = state.sessionEpoch;
  const select = $("#asset-plan-library");
  const host = $("#asset-operators");
  if (!select || !host) return;
  const selection = select.value;
  const row = state.assetLibraries.find(item => planLibraryChoice(item) === selection);
  const library = row?.name;
  const request = state.assetOperatorRead = {};
  const current = () => state.assetOperatorRead === request && epoch === state.sessionEpoch && select.value === selection;
  state.assetOperators = [];
  if (!library) {
    host.innerHTML = `<p class="asset-empty small">${esc(L("本根还没有已安装的算子库。请先到“算子库”页安装，再回来提取。", "No operator library is installed on this root yet. Install one on the Libraries page, then come back to extract."))}</p>`;
    host.hidden = false;
    renderAssetOperatorCount();
    return;
  }
  host.hidden = false;
  host.innerHTML = `<p class="asset-empty small">${esc(L("正在读取该算子库的算子清单…", "Loading operators for this library…"))}</p>`;
  renderAssetOperatorCount();
  try {
    let operators;
    const selectedLibrary = op => validBinding(op) && op.library_id === library && op.library_version === row.version;
    if (row.standalone) {
      const catalog = await runQuery("analysis.discover");
      operators = catalog.operators.filter(op => validOperator(op) && selectedLibrary(op)).map(op => ({
        ...operatorBinding(op), descriptions: operatorDescription(catalog, op),
        title: libraryLabel(op) + " · " + (operatorDescription(catalog, op)?.[currentLanguage()] || op.operator_id),
      }));
    } else {
      const result = await runQuery("operator.list", {library, library_version: row.version});
      operators = (result.operators || []).filter(selectedLibrary)
        .map(op => ({...op, title: [libraryLabel(op), op.title].filter(Boolean).join(" · ")}));
    }
    if (!current()) return;
    state.assetOperators = operators;
    if (!operators.length) {
      host.innerHTML = `<p class="asset-empty small">${esc(L("该算子库没有可选算子。", "This operator library has no available operators."))}</p>`;
      renderAssetOperatorCount();
      return;
    }
    host.innerHTML = operators.map((op) => {
      const id = op.operator_id;
      const title = op.title || "";
      const haystack = `${id} ${title} ${op.category || ""}`.toLowerCase();
      return `<label class="asset-operator-row" data-operator-entry="${esc(haystack)}"><input type="checkbox" data-asset-operator value="${esc(id)}"><span class="asset-operator-id">${esc(id)}</span>${title ? `<span class="asset-operator-title">${esc(title)}</span>` : ""}</label>`;
    }).join("");
    state.assetOperatorsCollapsed = false;
    const toggle = $("#asset-operators-toggle");
    if (toggle) toggle.disabled = false;
    filterAssetOperators();
  } catch (error) {
    if (!current()) return;
    state.assetOperators = [];
    host.innerHTML = `<p class="asset-empty small error">无法读取算子清单：${esc(assetErrorText(error))}</p>`;
    renderAssetOperatorCount();
  }
}

async function loadAssets() {
  assetRequests.sync();
  const epoch = state.sessionEpoch;
  const request = state.assetLibraryRead = {};
  const current = () => state.assetLibraryRead === request && epoch === state.sessionEpoch;
  renderDeployment();
  const pending = state.deployment;
  if (pending && ["queued", "running"].includes(pending.status) && !pending.timer) readDeployment(pending);
  // Refresh the list even if the user opens a plan while this page loads.
  const notice = ++state.assetSavedNoticeSeq;
  assetStatus("");
  let libraries = [], installedLibraries = [];
  let libraryError = null;
  try {
    const document = await runQuery("library-installer.list");
    installedLibraries = document.libraries || [];
    libraries = installedLibraries.filter(row => row.name && row.version);
    const tables = document.table_library;
    if (tables?.library_id === "tables" && tables.library_version && tables.operators?.length &&
        !libraries.some(row => row.name === tables.library_id && row.version === tables.library_version)) {
      libraries.unshift({name: tables.library_id, version: tables.library_version, standalone:true});
    }
    if (tables?.state === "invalid" || tables?.state === "incomplete") {
      libraryError = new Error(L("表格算子库不完整，仅可选择已验证的算子", "Only verified table operators are available"));
    }
  } catch (error) { libraryError = error; }
  if (!current()) return;
  setFetchLibraries(installedLibraries, Boolean(libraryError));
  state.assetLibraries = libraries;
  const librarySelect = $("#asset-plan-library");
  const previousLibrary = librarySelect ? librarySelect.value : "";
  if (librarySelect) {
    librarySelect.replaceChildren();
    if (!libraries.length) {
      librarySelect.add(new Option(L("没有已安装的算子库", "No library installed"), ""));
    } else {
      for (const row of libraries) {
        const title = row.version ? row.name + " · " + row.version : row.name;
        librarySelect.add(new Option(title, planLibraryChoice(row)));
      }
      if (libraries.some(row => planLibraryChoice(row) === previousLibrary)) librarySelect.value = previousLibrary;
    }
  }
  const installed = $("#asset-dependencies");
  if (installed) {
    if (libraryError) {
      installed.innerHTML = `<span class="asset-installed-error">${esc(L("无法读取本根已安装依赖", "Could not read libraries installed on this root"))}：${esc(assetErrorText(libraryError))}</span>`;
    } else if (libraries.length) {
      installed.innerHTML = `<span class="asset-installed-label">${esc(L("本根已安装", "Installed on this root"))}</span>${libraries.map((row) => `<span class="asset-installed-chip"><strong>${esc(row.name || "")}</strong><span>${esc(row.version || "")}</span></span>`).join("")}`;
    } else {
      installed.innerHTML = `<span class="asset-installed-label">${esc(L("本根已安装", "Installed on this root"))}</span><span class="muted small">${esc(L("尚未安装算子库", "No operator library installed yet"))}</span>`;
    }
  }
  const capsuleSelect = $("#asset-plan-capsule");
  let capsules = [];
  let capsuleError = null, unavailable = 0;
  try {
    const listing = await runQuery("analysis.list");
    unavailable = unavailableHistory(listing);
    const steps = new Map(listing.graphs.map(row => [row.revision, row.node_count]));
    capsules = listing.capsules.map(row => ({...row, step_count: steps.get(row.revision)}));
  } catch (error) { capsuleError = error; }
  if (!current()) return;
  state.assetHistoryUnavailable = unavailable;
  showHistoryWarning($("#asset-history-warning"), unavailable);
  if (capsuleSelect) {
    if (capsuleError) capsuleSelect.innerHTML = `<option value="">${esc(L("无法读取本根胶囊", "Could not read local capsules"))}</option>`;
    else if (!capsules.length) capsuleSelect.innerHTML = `<option value="">${esc(L("没有可用的本根胶囊", "No local capsules available"))}</option>`;
    else capsuleSelect.innerHTML = capsules.map((row) => {
      const id = row.capsule_id || row.id || "";
      const counted = Number.isInteger(row.step_count);
      const steps = counted ? " · " + assetCount(row.step_count, "步", "step") : "";
      return `<option value="${esc(id)}"${counted ? ' data-steps="' + row.step_count + '"' : ""}>${esc(id + steps)}</option>`;
    }).join("");
  }
  resetAssetPlan();
  if (libraryError) assetStatus(assetFailure(libraryError, "读取本根算子库失败", "Could not load installed libraries"), true);
  else if (capsuleError) assetStatus(assetFailure(capsuleError, "读取胶囊失败", "Could not load capsules"), true);
  if (libraries.length) {
    await loadAssetPlanOperators();
    if (!current()) return;
  } else {
    state.assetOperators = [];
    const host = $("#asset-operators");
    if (host) { host.hidden = false; host.innerHTML = `<p class="asset-empty small">${esc(L("本根还没有安装算子库。请先到“算子库”页安装，再回来提取。", "No operator library is installed on this root yet. Install one on the Libraries page, then come back to extract."))}</p>`; }
    renderAssetOperatorCount();
  }
  await loadSavedAssetPlans(notice);
}

async function resolveLibraryAssetPlan() {
  const choice = $("#asset-plan-library").value;
  const row = state.assetLibraries.find(item => planLibraryChoice(item) === choice);
  const library = row?.name;
  const selected = selectedAssetOperators();
  if (!library) { assetStatus(["请先选择已安装的算子库。", "Select an installed library."], true); return; }
  if (!selected.length) { assetStatus(["请至少勾选一个算子。", "Select at least one operator."], true); return; }
  const args = {library, version: row.version, operators: selected.join(","), save: true};
  await extractAssetPlan($("#asset-resolve-library"), args,
    [`正在从 ${library} 提取 ${selected.length} 个算子的资产计划…`,
     `Extracting a plan for ${selected.length} ${selected.length === 1 ? "operator" : "operators"} from ${library}…`]);
}

async function resolveCapsuleAssetPlan() {
  const capsule = $("#asset-plan-capsule").value;
  if (!capsule) { assetStatus(["请先选择本根胶囊。", "Choose a capsule on this root."], true); return; }
  await extractAssetPlan($("#asset-resolve-capsule"), { capsule, save: true },
    [`正在从本根胶囊 ${capsule} 提取资产计划…`, `Extracting an asset plan from capsule ${capsule}…`]);
}

async function extractAssetPlan(button, args, progress) {
  const epoch = state.sessionEpoch;
  const output = $("#asset-result");
  resetAssetPlan();
  if (output) { output.hidden = true; output.textContent = ""; }
  assetStatus(progress);
  const request = state.assetResolving = {button, capsule:args.capsule};
  const current = () => epoch === state.sessionEpoch && request === state.assetResolving &&
    (!args.capsule || (!$("#page-assets").hidden && $("#asset-plan-capsule").value === args.capsule));
  syncAssetActions();
  assetMessage(button, ["正在提取…", "Extracting…"]);
  try {
    const outcome = await executeCommand("asset.resolve", args);
    if (!current()) return;
    const result = outcome?.result;
    if (!args.capsule && output) { output.hidden = false; output.textContent = pretty(outcome); }
    if (!outcome?.ok || !result?.plan_path || !result.plan?.plan_id) {
      throw outcome?.error || {code: "asset_resolve_failed"};
    }
    const plan = result.plan;
    if (args.library) {
      const expected = Object.fromEntries(args.operators.split(",").map(operator_id => {
        const binding = {library_id: args.library, library_version: args.version, operator_id};
        return [bindingKey(binding), binding];
      }));
      if (plan.source?.type !== "library" || plan.source.library_id !== args.library ||
          plan.source.library_version !== args.version || !validAssetBindings(plan) ||
          canonicalAssetPlan(plan.source.implementations) !== canonicalAssetPlan(expected)) {
        throw {code: "operator_selection_changed"};
      }
    }
    const verified = args.capsule && await checkedCapsuleAssetPlan(result, args.capsule);
    if (!current()) return;
    if (args.capsule && !verified) {
      assetStatus(["无法核对胶囊号、资产计划原件或摘要，请重新提取。", "Could not verify the capsule ID, original asset plan or digest. Extract again."], true);
      return;
    }
    await loadSavedAssetPlans();
    if (!current()) return;
    state.assetPlan = { path: result.plan_path, plan };
    const total = plan.entries?.length || 0;
    const where = args.library ? ["算子库", "library"] : ["胶囊", "capsule"];
    const next = !total ? ["", ""] : targetRootCanAdmin("local")
      ? ["请核验已安装资产，需要部署时再确认。", "Check installed assets, then confirm deployment if needed."]
      : ["可核验已安装资产。如有缺失，请本根管理员部署。", "Check installed assets. Ask an administrator to deploy missing items."];
    assetStatus(verified && result.local_edits
      ? [`已保留本地副本 ${plan.plan_id} 的修改。${next[0]}`, `Kept local edits to the copy ${plan.plan_id}. ${next[1]}`]
      : [`已从${where[0]}提取并保存计划 ${plan.plan_id}（${total} 项）。${next[0]}`,
        `Saved ${where[1]} plan ${plan.plan_id} with ${total} ${total === 1 ? "item" : "items"}. ${next[1]}`]);
    await openAssetPlanEditor(plan);
    if (verified && current() && state.editingAssetPlan?.plan_id === plan.plan_id) showOriginalPlan(verified, result.local_edits);
  } catch (error) {
    if (!current()) return;
    assetStatus(assetFailure(error, "提取失败", "Could not extract the plan"), true);
  } finally {
    if (state.assetResolving === request) finishAssetExtraction();
  }
}

function recordedDeploymentRef(plan) {
  if (historicalAssetPlan(plan) && assetDigest(plan.content_sha256)) {
    return {plan_id: plan.plan_id, content_sha256: plan.content_sha256};
  }
  return verificationRef(plan);
}

function deploymentReview(plan, fetchedDir) {
  const ref = verificationRef(plan);
  const lines = [
    L("部署到本根共享资产库", "Deploy to this root's shared asset library"),
    L("计划编号 ", "Plan ID ") + ref.plan_id,
    L("内容摘要 ", "Content SHA-256 ") + ref.content_sha256,
  ];
  if (fetchedDir) {
    lines.push(L("离线部署 · 下载目录 ", "Offline deployment · Download folder ") + fetchedDir,
      L("仅核验本计划所需文件，复用已核验的资产，其他文件通过硬链接安装。缺失或不匹配时停止，不会下载。修改源文件会影响共享副本。",
        "Recheck only the selected files. Reuse verified assets and hardlink the rest. Missing or mismatched files stop deployment. No downloads. Editing a source changes its shared copy."));
  } else if (hasDeclaredFiles(plan)) {
    if (hasDeclaredDownloads(plan)) {
      lines.push(L("从以下 HTTPS 来源下载文件，复用已核验的文件。未单独指定下载预算。",
                   "Download files from the HTTPS sources below and reuse verified files. No custom download budget was set."));
    }
    if (plan.entries?.some(entry => entry.sources?.some(source => source.kind === "local"))) {
      lines.push(L("从你的工作区硬链接以下本地文件，复用已核验的文件。修改源文件也会影响共享副本。",
                   "Hardlink the local files from your workspace and reuse verified files. Changes to a source affect its shared copy."));
    }
  } else {
    lines.push(L("本根会尝试链接、复制或下载计划所列文件。未单独指定下载预算。", "This root will try to link, copy or download the listed files. No custom download budget was set."));
  }
  for (const entry of plan.entries || []) {
    const info = assetEntrySourceInfo(entry);
    const size = Number.isSafeInteger(entry.size) ? L(entry.size + " 字节", entry.size + " bytes") : L("大小未知", "Unknown size");
    const digest = assetDigest(entry.sha256) ? "SHA-256 " + entry.sha256 : L("未提供预期摘要", "No expected digest");
    lines.push([entry.id || entry.requirement_id, entry.platform, size].filter(Boolean).join(" · "));
    const sources = entry.sources?.length ? entry.sources : [
      ...(info.path ? [{kind: "local", path: info.path}] : []), ...info.urls.map(url => ({url})),
    ];
    const workspaceLink = hasDeclaredFiles(plan) && sources.find(source => source.kind === "local");
    const staged = fetchedDir && !workspaceLink && sources.some(source => source.kind === "https");
    if (staged) lines.push(L("下载目录中的子目录 ", "Subfolder in download folder ") + entry.id);
    for (const source of staged ? [] : workspaceLink ? [workspaceLink] : sources) {
      const kind = source.kind || source.type;
      if (kind === "local") {
        lines.push(L("本地文件 ", "Local file ") + source.path);
      } else if (["rsync", "scp", "git"].includes(kind)) {
        lines.push(kind + L(" 传输不可用", " transfer unavailable"));
      } else {
        try {
          const remote = new URL(source.url);
          if (!["http:", "https:"].includes(remote.protocol)) throw new Error();
          lines.push(L("远程来源 ", "Remote source ") + (hasDeclaredFiles(plan) ? source.url : remote.origin));
        } catch (_) {
          lines.push(L("无法确认远程来源", "Unconfirmed remote source"));
        }
      }
    }
    lines.push(digest);
  }
  return lines.join("\n");
}

function matchesDeployment(view, task) {
  const ref = task?.plan_ref;
  return !!(task?.schema === "command-task/1" && task.correlation === view.request && task.command === "library-installer.deploy-assets" &&
    task.kind === "asset-plan" && task.target === "local" && task.account === state.account?.username &&
    typeof task.account_created_at === "string" && task.account_created_at && assetDigest(task.request_sha256) &&
    (!view.signature || view.signature === task.request_sha256) &&
    typeof task.task_id === "string" && /^task1_[a-f0-9]{16}$/.test(task.task_id) && (!view.task || view.task.task_id === task.task_id) &&
    ["queued", "running", "succeeded", "failed", "interrupted", "cancelled"].includes(task.state) &&
    (["succeeded", "failed"].includes(task.state) || !task.receipt_id) &&
    recordedDeploymentRef(ref) && assetDigest(ref.content_sha256) &&
    (!view.ref || (ref.plan_id === view.ref.plan_id && ref.content_sha256 === view.ref.content_sha256)));
}

function matchingSeal(task, receipt) {
  if (!receipt || receipt.live || receipt.schema !== "receipt/1" || !assetDigest(receipt.sha256) ||
      receipt.task_id !== task.task_id || receipt.task?.task_id !== task.task_id ||
      receipt.receipt_id !== task.receipt_id || receipt.request_id !== task.correlation ||
      receipt.executor?.account !== task.account || receipt.account_created_at !== task.account_created_at ||
      receipt.plan_id !== task.plan_ref.plan_id || receipt.plan_sha256 !== task.plan_ref.content_sha256 ||
      receipt.command !== task.command || receipt.target !== "local" || receipt.state !== task.state ||
      receipt.task.state !== task.state || receipt.task.command !== task.command ||
      receipt.task.kind !== task.kind || receipt.task.target !== task.target ||
      !Array.isArray(receipt.artifacts)) return false;
  if (task.state === "failed") {
    return !receipt.artifacts.length && !!receipt.error?.code && task.error?.code === receipt.error.code;
  }
  if (task.state !== "succeeded" || receipt.error || task.error) return false;
  const rows = receipt.artifacts;
  if (!rows.every(validDeploymentRow)) return false;
  // On recovery only the original sealed receipt survives. A normal completion
  // also has a command result on both the task and the receipt projection.
  if (task.recovered === true) return task.result == null && receipt.task.result == null;
  return [task.result, receipt.task.result].every(result => {
    if (!result || result.plan_id !== receipt.plan_id || result.content_sha256 !== receipt.plan_sha256 ||
        !Array.isArray(result.installed) || !Array.isArray(result.skipped) || result.dry_run) return false;
    const expected = [...result.installed, ...result.skipped];
    return expected.length === rows.length && rows.every((row, i) =>
      row.outcome === (i < result.installed.length ? "installed" : "skipped") &&
      ["id", "platform", "version", "mode", "sha256", "size", "code"].every(key => row[key] === expected[i]?.[key]));
  });
}

function validDeploymentRow(row) {
  if (typeof row?.id !== "string" || !row.id || typeof row.mode !== "string" ||
      (row.size !== undefined && (!Number.isSafeInteger(row.size) || row.size < 0))) return false;
  if (row.outcome === "installed") {
    return assetDigest(row.sha256) && (row.mode === "materialize" || row.mode === "download" ||
      row.mode.split(",").every(mode => ["hardlink", "symlink", "copy", "link"].includes(mode)));
  }
  if (row.outcome !== "skipped") return false;
  return row.mode === "existing" ? assetDigest(row.sha256) :
    row.mode === "skipped" && typeof row.code === "string" && !!row.code;
}

function deploymentCurrent(view) {
  return view === state.deployment && view.epoch === state.sessionEpoch && !!state.token;
}

function resetDeployment() {
  clearTimeout(state.deployment?.timer);
  state.deployment = null;
  const panel = $("#asset-deployment");
  if (!panel) return;
  panel.hidden = true;
  panel.open = false;
  $("#asset-request-id").value = "";
  $("#asset-request-report").replaceChildren();
  $("#asset-request-report").hidden = true;
}

function selectDeployment(request, ref = null, signature = null) {
  clearTimeout(state.deployment?.timer);
  const view = {epoch: state.sessionEpoch, request, ref, signature, busy: false, status: "checking"};
  state.deployment = view;
  $("#asset-request-id").value = request;
  $("#asset-deployment").open = true;
  renderDeployment();
  return view;
}

async function readDeployment(view) {
  if (!deploymentCurrent(view) || view.busy) return;
  clearTimeout(view.timer);
  view.timer = null;
  view.busy = true;
  view.receipt = null;
  renderDeployment();
  try {
    const reply = await api("/api/tasks?request_id=" + view.request);
    if (!deploymentCurrent(view)) return;
    if (reply?.schema !== "tasks/1" || reply.ok !== true || !Array.isArray(reply.tasks) || reply.tasks.length !== 1 ||
        !matchesDeployment(view, reply.tasks[0])) throw new Error("Unconfirmed deployment");
    const task = reply.tasks[0];
    view.task = task;
    view.ref = task.plan_ref;
    view.signature = task.request_sha256;
    if (["queued","running"].includes(task.state)) {
      view.status = task.state;
      view.timer = setTimeout(() => {
        view.timer = null;
        if (deploymentCurrent(view) && !$("#page-assets").hidden) readDeployment(view);
      }, 1500);
      return;
    }
    if (["interrupted","cancelled"].includes(task.state)) {
      view.status = task.state;
      return;
    }
    if (!/^rcp1_[a-f0-9]{32}$/.test(task.receipt_id)) throw new Error("Missing receipt");
    const receipt = await api("/api/receipts/" + task.receipt_id);
    if (!deploymentCurrent(view)) return;
    if (!matchingSeal(task, receipt)) throw new Error("Unconfirmed receipt");
    view.receipt = receipt;
    view.status = task.state;
  } catch (_) {
    if (deploymentCurrent(view)) view.status = "unknown";
  } finally {
    if (deploymentCurrent(view)) {
      view.busy = false;
      renderDeployment();
    }
  }
}

function deploymentArtifact(row) {
  let label = L("已安装", "Installed"), state = "installed";
  if (row.mode === "existing") {
    label = L("已复用", "Reused");
    state = "reused";
  } else if (row.outcome === "skipped") {
    label = L("已跳过", "Skipped");
    state = "skipped";
  } else if (row.mode === "download") {
    label = L("已下载并安装", "Downloaded and installed");
  } else if (["link", "hardlink", "symlink"].includes(row.mode)) {
    label = L("已链接", "Linked");
  }
  const name = [row.id, row.platform, row.version === row.sha256 ? null : row.version].filter(Boolean).join(" · ");
  const bytes = Number.isSafeInteger(row.size) ? " · " + L(row.size + " 字节", row.size + " bytes") : "";
  return '<li data-deployed="' + state + '"><strong>' + esc(label) + '</strong> · ' + esc(name + bytes) +
    (row.sha256 ? '<br><code>SHA-256 ' + esc(row.sha256) + '</code>' : '') +
    (row.code ? '<br><code>' + esc(row.code) + '</code>' : '') + '</li>';
}

function renderDeployment() {
  const panel = $("#asset-deployment");
  if (!panel) return;
  const view = state.deployment;
  panel.hidden = !state.token || !targetRootCanAdmin("local");
  const jump = $("#asset-request-jump");
  jump.hidden = panel.hidden || !view?.ref || view.ref.plan_id !== state.editingAssetPlanPlanId;
  jump.textContent = L("查看本次部署请求", "View deployment request");
  if (panel.hidden) return;
  $("#asset-request-title").textContent = L("查看我的部署请求", "My deployment requests");
  $("#asset-request-note").textContent = L(
    "断线后，用本次请求编号查找任务和回执。查询不会重新部署。",
    "After a disconnect, look up the task and receipt by request ID. Checking never submits another deployment.");
  $("#asset-request-label").textContent = L("请求编号", "Request ID");
  const input = $("#asset-request-id"), check = $("#asset-request-check");
  input.placeholder = L("32 位小写十六进制编号", "32 lowercase hexadecimal characters");
  input.disabled = !!state.assetPlanRunBusy;
  check.textContent = view?.busy ? L("正在查询…", "Checking…") : L("查询部署结果", "Check deployment");
  check.disabled = input.disabled || !!view?.busy || !/^[a-f0-9]{32}$/.test(input.value.trim());
  const info = $("#asset-request-report");
  info.hidden = !view;
  info.setAttribute("aria-busy", String(!!view?.busy));
  info.dataset.state = view?.status || "";
  if (!view) { info.replaceChildren(); return; }
  const {status, task, ref, receipt} = view;
  const labels = {
    submitting: L("正在提交，请保留请求编号。", "Submitting. Keep this request ID."),
    checking: L("正在查找本次部署…", "Looking up the deployment…"),
    queued: L("已受理，正在排队。", "Accepted and queued."),
    running: L("正在部署，稍后自动刷新。", "Deployment in progress. This view will refresh."),
    unknown: L("暂时无法确认结果。请核对编号和连接，再次查询。", "Outcome unconfirmed. Check the ID and connection, then look up this request again."),
    interrupted: L("部署中断，部分文件可能已写入。请核验已安装资产。", "Deployment interrupted. Some files may have been written. Check installed assets."),
    cancelled: L("任务已取消。请核验已安装资产。", "Task cancelled. Check installed assets."),
    failed: L("部署失败。请检查来源与权限，并核验已安装资产。", "Deployment failed. Review sources and permissions, then check installed assets."),
    succeeded: L("部署命令已完成。请核对下列回执条目。", "Deployment command completed. Review the receipt below."),
  };
  info.classList.toggle("error", ["unknown", "interrupted", "failed"].includes(status));
  const line = (title, value) => '<p>' + esc(title) + ' <code>' + esc(value) + '</code></p>';
  let html = '<strong>' + esc(labels[status]) + '</strong>';
  if (task) html += line(L("任务", "Task"), task.task_id);
  if (ref) html += line(L("计划", "Plan"), ref.plan_id) + line(L("内容摘要", "Content SHA-256"), ref.content_sha256);
  if (receipt) {
    html += line(L("封存回执", "Sealed receipt"), receipt.receipt_id);
    if (receipt.error?.code) html += line(L("错误", "Error"), receipt.error.code);
    if (receipt.artifacts.length) {
      html += "<ul>" + receipt.artifacts.map(deploymentArtifact).join("") + "</ul>";
      html += '<p class="muted">' + esc(L("以上是部署时的记录。如需确认当前文件，请重新核验已安装资产。",
        "These entries record the deployment. Check installed assets to verify the files now.")) + "</p>";
    } else if (status === "succeeded") {
      html += "<p>" + esc(L("回执未列出已安装文件。", "No installed files were listed.")) + "</p>";
    }
  }
  if (task) html += '<button class="ghost" type="button" data-open-task="' + esc(task.task_id) + '">' +
    esc(L("查看任务与回执", "View task and receipt")) + "</button>";
  info.innerHTML = html;
}

function bindDeployment() {
  const input = $("#asset-request-id"), check = $("#asset-request-check");
  if (!input || !check) return;
  $("#asset-request-jump").addEventListener("click", () => {
    const panel = $("#asset-deployment");
    panel.open = true;
    panel.scrollIntoView({block:"start"});
    input.focus({preventScroll:true});
    input.select();
  });
  input.addEventListener("input", () => {
    clearTimeout(state.deployment?.timer);
    state.deployment = null;
    renderDeployment();
  });
  input.addEventListener("keydown", event => {
    if (event.key === "Enter") { event.preventDefault(); check.click(); }
  });
  check.addEventListener("click", () => {
    const id = input.value.trim();
    if (check.disabled || !targetRootCanAdmin("local") || !/^[a-f0-9]{32}$/.test(id)) return;
    const view = state.deployment?.request === id ? state.deployment : selectDeployment(id);
    view.status = "checking";
    readDeployment(view);
  });
}

async function submitAssetDeploy(planPath, feedback, selection, fetchedDir) {
  const epoch = state.sessionEpoch;
  if (!targetRootCanAdmin("local")) { feedback(targetAdminDenialText("local"), true); return null; }
  const ref = verificationRef(selection);
  if (!ref) {
    feedback(["计划缺少可核对的内容摘要，未提交。", "No verifiable plan digest. Nothing was submitted."], true);
    return null;
  }
  const request = {request_id: newRequestId(), plan_ref: ref};
  let view, signature;
  const send = async (command, args, ticket) => {
    if (ticket) {
      view = selectDeployment(request.request_id, ref, signature);
      view.status = "submitting";
      renderDeployment();
    }
    const outcome = await submitTask(command, args, ticket, request);
    if (!ticket) {
      if (outcome?.schema !== "tasks/1" || outcome.ok !== false || outcome.task || outcome.receipt_id ||
          outcome.error?.code !== "ticket_required" || !assetDigest(outcome.deployment_sha256)) {
        throw new Error("Missing deployment challenge");
      }
      signature = outcome.deployment_sha256;
    }
    return outcome;
  };
  try {
    feedback(["正在提交本根部署任务…", "Submitting the deployment on this root…"]);
    const args = {plan: planPath};
    if (fetchedDir !== undefined) args["fetched-dir"] = fetchedDir;
    await withTicket("library-installer.deploy-assets", args, send, selection);
  } catch (error) {
    if (epoch !== state.sessionEpoch) return;
    if (!view) {
      if (error.code === "cancelled") feedback(["已取消部署，未提交任务。", "Deployment cancelled. No task submitted."]);
      else feedback(assetFailure(error, "未提交部署", "Deployment was not submitted"), true);
      return null;
    }
  }
  // A lost or truncated write response never authorizes another POST.
  if (!view || !deploymentCurrent(view)) return;
  view.status = "checking";
  await readDeployment(view);
  if (!deploymentCurrent(view)) return;
  const id = view.task?.task_id;
  feedback(id ? ["已提交本根部署任务 " + id + "。请查看部署请求或回执。",
                 "Submitted task " + id + " on this root. See My deployment requests or Receipts."] :
    ["尚未确认受理，请用请求编号 " + view.request + " 再次查询。",
     "Acceptance unconfirmed. Check request " + view.request + " again."], !id);
  refreshReceipts().catch(() => {});
  return view.task;
}

/* build80 — API rows are the persisted plan plus non-persistent decorations
 * (owner / can_manage / manifest completeness). The plan digest covers every
 * other top-level key, so strip those decorations before saving or deploying;
 * never write them back into the plan document itself. */
function assetPlanOutboundPayload(plan) {
  const copy = JSON.parse(JSON.stringify(plan));
  for (const key of ["owner", "can_manage", "complete", "entry_count", "unresolved_count", "can_edit", "can_deploy", "can_delete", "editable"]) delete copy[key];
  return copy;
}

async function deployPlanDocument(plan, feedback, fetchedDir) {
  const epoch = state.sessionEpoch;
  if (!targetRootCanAdmin("local")) { feedback(targetAdminDenialText("local"), true); return null; }
  feedback(["正在准备部署材料…", "Preparing the deployment file…"]);
  try {
    const material = await api("/api/plans", { method: "POST", body: JSON.stringify({ document: assetPlanOutboundPayload(plan) }) });
    if (epoch !== state.sessionEpoch) return;
    if (material && material.ok === false) {
      const error = material.error || { code: "plan_upload_failed", message: "服务未返回部署材料路径" };
      throw Object.assign(new Error(error.message || String(error)), { code: error.code || "plan_upload_failed" });
    }
    if (!material || !material.path) throw Object.assign(new Error("服务未返回部署材料路径"), { code: "plan_upload_failed" });
    return await submitAssetDeploy(material.path, feedback, plan, fetchedDir);
  } catch (error) {
    if (epoch !== state.sessionEpoch) return;
    feedback(assetFailure(error, "未能准备部署文件", "Could not prepare the deployment file"), true);
    return null;
  }
}

function assetSavedTarget() {
  return "local";
}
function assetSavedStatus(text, error, notice = ++state.assetSavedNoticeSeq) {
  if (notice !== state.assetSavedNoticeSeq) return;
  const el = $("#asset-saved-status");
  if (!el) return;
  assetMessage(el, text);
  el.classList.toggle("error", Boolean(error));
  el.classList.toggle("success", Boolean(text) && !error);
}
function assetPlanStatus(text, error) {
  const el = $("#asset-plan-edit-status");
  if (!el) return;
  el.hidden = !text;
  el.classList.toggle("error", Boolean(error));
  assetMessage(el, text);
}
function hasDeclaredFiles(plan) {
  return Array.isArray(plan?.source?.files);
}

function editableFileSource(entry) {
  const sources = entry?.sources;
  return !!sources?.length && sources.every(source => source.kind === "https" ||
    (source.kind === "local" && source.mode === "hardlink"));
}

function hasDeclaredDownloads(plan) {
  return hasDeclaredFiles(plan) && plan.entries?.some(entry =>
    entry.sources?.some(source => source.kind === "https") && !entry.sources.some(source => source.kind === "local"));
}

function assetPlanIsLibrary(plan) {
  return Boolean(plan && (plan.operators || plan.source) && !plan.requirements_sha256 && !plan.capsule_id);
}
function assetDepsSummary(plan) {
  if (!plan) return "";
  if (assetPlanIsLibrary(plan)) return `${Object.keys(plan.operators || {}).length} 条算子依赖`;
  if (plan.capsule_id) return "个人胶囊解析计划";
  return "资产计划";
}

function prepareAssetDepRows() {
  const plan = state.editingAssetPlan;
  if (!plan || (!state.editingAssetPlanIsLibrary && !hasDeclaredFiles(plan))) { state.assetDepRows = []; return; }
  const operators = plan.operators || {};
  const keys = Object.keys(operators).sort((a,b) => a.localeCompare(b));
  state.assetDepRows = keys.map((key, index) => {
    const declared = plan.source?.type === "library" && !hasDeclaredFiles(plan);
    const binding = declared
      ? {library_id: plan.source.library_id, library_version: plan.source.library_version, operator_id: key}
      : plan.source?.implementations?.[key];
    const known = validBinding(binding) && (declared || bindingKey(binding) === key);
    return {
      index, key,
      fullName: known ? binding.operator_id : key,
      versionKey: known ? libraryLabel(binding) : L("未标注版本", "Unspecified version"),
      selector: Array.isArray(operators[key]) ? operators[key] : [],
    };
  });
}

function renderAssetDependencies() {
  const plan = state.editingAssetPlan;
  if (!plan) return;
  const count = $("#asset-deps-count");
  const meta = $("#asset-deps-meta");
  const filter = $("#asset-dep-filter");
  const versionFilter = $("#asset-dep-version-filter");
  const toggle = $("#asset-deps-toggle");
  const list = $("#asset-deps-list");
  const empty = $("#asset-deps-empty");
  const foot = $("#asset-deps-foot");
  const editor = $("#asset-dep-editor");
  if (!count || !meta || !filter || !versionFilter || !toggle || !list || !empty || !foot) return;
  if (!state.editingAssetPlanIsLibrary && !hasDeclaredFiles(plan)) {
    count.textContent = "0 条";
    meta.textContent = "胶囊个人计划不记录算子依赖";
    filter.disabled = true;
    filter.value = "";
    versionFilter.disabled = true;
    versionFilter.innerHTML = '<option value="">全部版本</option>';
    toggle.disabled = true;
    toggle.textContent = "没有依赖条目";
    toggle.setAttribute("aria-expanded", "false");
    list.innerHTML = "";
    list.hidden = true;
    empty.hidden = false;
    empty.textContent = "该胶囊解析计划只保存实体资源条目，没有算子依赖记录；依赖由目标根在执行时解析。";
    foot.textContent = "";
    if (editor) editor.hidden = true;
    return;
  }
  const rows = state.assetDepRows || [];
  filter.disabled = false;
  versionFilter.disabled = false;
  toggle.disabled = rows.length === 0;
  const versions = Array.from(new Set(rows.map((row) => row.versionKey))).sort();
  versionFilter.innerHTML = '<option value="">全部版本</option>' + versions.map((value) => `<option value="${esc(value)}">${esc(value)}</option>`).join("");
  if (versions.includes(state.assetDepVersion)) versionFilter.value = state.assetDepVersion;
  else { state.assetDepVersion = ""; versionFilter.value = ""; }
  if (document.activeElement !== filter) filter.value = state.assetDepQuery || "";
  const query = String(state.assetDepQuery || "").trim().toLowerCase();
  const filtered = rows.filter((row) => {
    if (state.assetDepVersion && row.versionKey !== state.assetDepVersion) return false;
    if (!query) return true;
    return `${row.key} ${row.fullName} ${row.versionKey}`.toLowerCase().includes(query);
  });
  if (state.assetDepsCollapsed || !filtered.some(row => row.index === state.assetDepEditing)) {
    closeAssetDepEditor();
  }
  count.textContent = L(`${filtered.length} 条`, String(filtered.length));
  meta.textContent = (query || state.assetDepVersion)
    ? L(`筛选后显示 ${filtered.length} 条，共 ${rows.length} 条`, `Showing ${filtered.length} of ${rows.length}`)
    : L(`共 ${rows.length} 条 · ${versions.length} 个版本`, `${rows.length} total · ${assetCount(versions.length, "个版本", "version")}`);
  toggle.textContent = state.assetDepsCollapsed ? L(`展开依赖（${filtered.length}）`, `Show dependencies (${filtered.length})`) : L("折叠依赖", "Hide dependencies");
  toggle.setAttribute("aria-expanded", state.assetDepsCollapsed ? "false" : "true");
  if (state.assetDepsCollapsed) {
    list.hidden = true;
    list.innerHTML = "";
    empty.hidden = true;
    foot.textContent = L(`依赖清单已折叠，共 ${filtered.length} 条。`, `Hidden · ${filtered.length} total`);
    return;
  }
  list.hidden = false;
  if (!rows.length) {
    list.innerHTML = "";
    empty.hidden = false;
    empty.textContent = "该算子库计划没有声明算子依赖。";
    foot.textContent = "";
    return;
  }
  if (!filtered.length) {
    list.innerHTML = "";
    empty.hidden = false;
    empty.textContent = "没有符合筛选条件的依赖。";
    foot.textContent = "";
    return;
  }
  empty.hidden = true;
  const shown = Math.min(Math.max(Number(state.assetDepShown) || 160, 160), filtered.length);
  state.assetDepShown = shown;
  list.innerHTML = filtered.slice(0, shown).map((row) => {
    const active = state.assetDepEditing === row.index;
    return `<div class="asset-dep-row${active ? " is-editing" : ""}" data-dep-index="${row.index}"><div class="asset-dep-main"><code class="asset-dep-id">${esc(row.fullName)}</code><span class="asset-dep-version" data-no-i18n>${esc(row.versionKey)}</span></div><div class="asset-dep-side"><span class="asset-dep-req-count">${assetCount(row.selector.length, "项资产", "asset")}</span><button class="ghost asset-mini" type="button" data-asset-dep-view="${row.index}" aria-expanded="${active}">${L("查看", "View")}</button></div></div>`;
  }).join("");
  if (filtered.length > shown) {
    const more = Math.min(240, filtered.length - shown);
    foot.innerHTML = `<span>${L(`已显示前 ${shown} 条，共 ${filtered.length} 条。`, `Showing ${shown} of ${filtered.length}.`)}</span>
      <button id="asset-deps-more" class="ghost asset-mini" type="button">${L(`再显示 ${more} 条`, `Show ${more} more`)}</button>`;
  } else {
    foot.textContent = L(`已显示全部 ${filtered.length} 条依赖。`, `Showing ${assetCount(filtered.length, "条依赖", "dependency", "dependencies")}.`);
  }
}

function openAssetDepEditor(index) {
  const row = (state.assetDepRows || [])[index];
  const editor = $("#asset-dep-editor");
  if (!state.editingAssetPlan || !row || !editor) return;
  state.assetDepEditing = index;
  $("#asset-dep-editor-title").textContent = `${row.fullName} · ${row.versionKey}`;
  $("#asset-dep-editor-meta").textContent = L("所需资产（只读）", "Required assets (read-only)");
  const items = row.selector.map(key => {
    const item = document.createElement("li");
    item.textContent = key;
    return item;
  });
  const list = $("#asset-dep-editor-selector");
  list.replaceChildren(...items);
  if (!items.length) list.textContent = L("该算子无需外部资产。", "No external assets required.");
  editor.hidden = false;
  renderAssetDependencies();
  $("#asset-dep-editor-cancel").focus();
}

function closeAssetDepEditor() {
  state.assetDepEditing = -1;
  const editor = $("#asset-dep-editor");
  if (editor) editor.hidden = true;
  for (const id of ["title", "meta", "selector"]) {
    const node = $("#asset-dep-editor-" + id);
    if (node) node.textContent = "";
  }
}

function assetEntrySourceInfo(entry) {
  const sources = Array.isArray(entry && entry.sources) ? entry.sources.filter((item) => item && typeof item === "object") : [];
  const urls = Array.isArray(entry && entry.urls) ? entry.urls.map(item => typeof item === "string" ? item : item?.url).filter(Boolean) : [];
  if (sources.length) {
    const first = sources[0];
    const kind = String(first.kind || first.type || "");
    const isLink = kind === "local";
    const remoteUrls = sources.filter((item) => String(item.kind || item.type || "") !== "local").map((item) => item.url || item.path || "").filter(Boolean);
    const localSource = sources.find((item) => String(item.kind || item.type || "") === "local");
    return { mode: isLink ? "link" : "source", kind: isLink ? "local" : kind, first, urls: remoteUrls, urlsText: remoteUrls.join("\n"), path: isLink ? String(first.path || "") : String((localSource && localSource.path) || ""), localMode: String((isLink ? first.mode : "") || "link"), count: sources.length, implicit: false };
  }
  if (urls.length) {
    return { mode: "source", kind: "https", first: { url: urls[0] }, urls, urlsText: urls.join("\n"), path: "", localMode: "link", count: urls.length, implicit: false };
  }
  if (entry && entry.path && (entry.requirement_id || entry.kind === "file" || entry.kind === "directory")) {
    return { mode: "link", kind: "local", first: null, urls: [], urlsText: "", path: String(entry.path), localMode: "link", count: 0, implicit: true };
  }
  return { mode: "none", kind: "", first: null, urls: [], urlsText: "", path: "", localMode: "link", count: 0, implicit: false };
}

function renderAssetResources() {
  const plan = state.editingAssetPlan;
  const host = $("#asset-resources-list");
  if (!plan || !host) return;
  const entries = plan.entries || [];
  $("#asset-res-count").textContent = L(`${entries.length} 条`, String(entries.length));
  const empty = $("#asset-res-empty");
  if (empty) {
    empty.hidden = entries.length > 0;
    empty.textContent = historicalAssetPlan(plan) ? L("暂无资源记录。", "No recorded assets.") : hasDeclaredFiles(plan) ? L("所选算子无需外部文件。", "No external files required.") :
      "当前计划没有资源条目。点击下方“添加资源条目”创建，或从上方按算子库 / 胶囊重新提取。";
  }
  host.innerHTML = entries.map((entry, index) => {
    const label = entry.id || entry.requirement_id || L("未命名资源", "Unnamed resource");
    if (state.assetEditingResource === index && state.assetResourceDraft) {
      const draft = state.assetResourceDraft;
      if (hasDeclaredFiles(plan)) {
        return `<div class="asset-resource-row is-editing" data-resource-index="${index}"><div class="asset-resource-edit">
          <label class="asset-control"><strong>${esc(label)}</strong> · <span data-link-label>${esc(workspacePathLabel())}</span>
          <input id="asset-rs-path" value="${esc(draft.path)}" spellcheck="false"></label>
          <p class="asset-edit-hint muted small">${esc(workspaceLinkHint())}</p>
          <div class="asset-inline-actions"><button type="button" data-asset-resource-apply="${index}">${esc(L("应用", "Apply"))}</button>
          <button type="button" class="ghost" data-asset-resource-cancel="${index}">${esc(L("取消", "Cancel"))}</button></div></div></div>`;
      }
      const kindOptions = ["https", "http", "rsync", "scp", "git"].map((kind) => `<option value="${kind}"${draft.kind === kind ? " selected" : ""}>${esc(ASSET_SOURCE_LABELS[kind] || kind)}</option>`).join("");
      const localOptions = ["link", "hardlink", "copy"].map((mode) => `<option value="${mode}"${(draft.localMode || "link") === mode ? " selected" : ""}>${esc(ASSET_LOCAL_MODE_LABELS[mode] || mode)}</option>`).join("");
      return `<div class="asset-resource-row is-editing" data-resource-index="${index}"><div class="asset-resource-edit"><div class="asset-resource-edit-head"><strong>编辑资源：${esc(label)}</strong><span class="asset-chip">${esc(assetKindLabel(entry.kind))}</span></div><div class="asset-modebar" role="radiogroup" aria-label="来源方式"><label class="asset-mode-option"><input type="radio" name="asset-resource-mode" value="source"${draft.mode === "source" ? " checked" : ""}> 下载源</label><label class="asset-mode-option"><input type="radio" name="asset-resource-mode" value="link"${draft.mode === "link" ? " checked" : ""}> 链接到本根已有资源</label></div><div class="asset-edit-source-fields"${draft.mode === "source" ? "" : " hidden"}><div class="asset-edit-grid"><label class="asset-control">下载方式 <select id="asset-rs-kind">${kindOptions}</select></label><label class="asset-control asset-grow">下载地址（每行一个）<textarea id="asset-rs-urls" rows="2" spellcheck="false" placeholder="https://example.org/resource.tar.gz">${esc(draft.urlsText || "")}</textarea></label></div></div><div class="asset-edit-link-fields"${draft.mode === "link" ? "" : " hidden"}><div class="asset-edit-grid"><label class="asset-control asset-grow">已有资源的绝对路径 <input id="asset-rs-path" value="${esc(draft.path || "")}" placeholder="/本根上的绝对路径" spellcheck="false"></label><label class="asset-control">链接方式 <select id="asset-rs-local-mode">${localOptions}</select></label></div></div><p class="asset-edit-hint muted small">${state.editingAssetPlanIsLibrary ? "保存后会按新来源校验并部署；下载源地址不会自动抓取。" : "胶囊个人计划的资源只能链接到本根工作区内的已有文件或文件夹。"}</p><div class="asset-inline-actions"><button type="button" data-asset-resource-apply="${index}">应用</button><button type="button" class="ghost" data-asset-resource-cancel="${index}">取消</button></div></div><div class="asset-resource-actions"><span class="asset-editing-tag">编辑中</span></div></div>`;
    }
    const info = assetEntrySourceInfo(entry);
    let sourceHtml;
    if (hasDeclaredFiles(plan) && info.urls.length) {
      const link = info.path ? `<span class="asset-tag asset-tag-link">${esc(L("自选链接", "Local override"))}</span><code class="asset-source-value">${esc(info.path)}</code>` : "";
      const list = info.urls.map(url => `<code class="asset-source-value">${esc(url)}</code>`).join("");
      sourceHtml = link + `<div class="asset-download-sources"><span class="asset-tag asset-tag-source">${esc(info.path ?
        L("已停用下载", "Downloads disabled") : L("下载来源", "Download sources"))}</span>${list}</div>`;
    } else if (info.mode === "link") {
      sourceHtml = `<span class="asset-tag asset-tag-link">链接</span><code class="asset-source-value">${esc(info.path || "（未填写路径）")}</code>${info.count > 1 ? `<span class="muted small"> · 等 ${info.count} 个来源</span>` : ""}`;
    } else if (info.mode === "source") {
      const url = info.first ? (info.first.url || info.first.path || "") : "";
      sourceHtml = `<span class="asset-tag asset-tag-source">下载源</span><span class="asset-source-kind">${esc(ASSET_SOURCE_LABELS[info.kind] || info.kind || "下载")}</span><code class="asset-source-value">${esc(url || "（未填写下载地址）")}</code>${info.count > 1 ? `<span class="muted small"> · 等 ${info.count} 个地址</span>` : ""}`;
    } else {
      sourceHtml = '<span class="asset-tag asset-tag-missing">未设置来源</span><span class="muted small">点击右侧“编辑”设置下载源或链接路径。</span>';
    }
    const facts = [];
    if (entry.version && !hasDeclaredFiles(plan)) facts.push(`<span class="asset-chip">版本 ${esc(entry.version)}</span>`);
    if (entry.mount) facts.push(`<span class="asset-chip">挂载 ${esc(entry.mount)}</span>`);
    if (entry.platform && entry.platform !== "any") facts.push(`<span class="asset-chip">平台 ${esc(entry.platform)}</span>`);
    if (entry.unpack && entry.unpack !== "none") facts.push(`<span class="asset-chip">解包 ${esc(entry.unpack)}</span>`);
    if (entry.size != null) facts.push(`<span class="asset-chip">${esc(assetBytes(entry.size))}</span>`);
    if (entry.sha256) facts.push(`<span class="asset-chip" title="${esc(entry.sha256)}">SHA-256 ${esc(assetShortSha(entry.sha256))}</span>`);
    if (entry.media_type) facts.push(`<span class="asset-chip">${esc(entry.media_type)}</span>`);
    if (entry.security_state) facts.push(`<span class="asset-chip">${esc(entry.security_state)}</span>`);
    return `<div class="asset-resource-row" data-resource-index="${index}"><div class="asset-resource-main"><div class="asset-resource-title"><span class="asset-kind-badge">${esc(assetKindLabel(entry.kind))}</span><code class="asset-resource-id">${esc(label)}</code>${facts.join("")}</div><div class="asset-resource-source">${sourceHtml}</div>${entry.path ? `<div class="asset-resource-path"><span class="asset-resource-path-label">本根路径</span><code>${esc(entry.path)}</code></div>` : ""}${entry.requirement_id && entry.requirement_id !== label ? `<div class="asset-resource-meta muted small">需求标识 ${esc(entry.requirement_id)}</div>` : ""}</div>${state.editingAssetPlanCanManage && (!hasDeclaredFiles(plan) || editableFileSource(entry)) ? `<div class="asset-resource-actions"><button class="ghost asset-edit-btn" type="button" data-asset-resource-edit="${index}" aria-label="${esc(L("编辑资源 ", "Edit resource ") + label)}">${esc(L("编辑", "Edit"))}</button></div>` : ""}</div>`;
  }).join("");
  syncAssetActions();
  if (!hasDeclaredFiles(plan) || !state.editingAssetPlanCanManage ||
      state.editingAssetPlanTarget !== "local" || !targetRootCanAdmin("local")) return;
  for (const [index, entry] of entries.entries()) {
    const item = plan.source.files.find(file => file.id === entry.id && file.selector?.sha256 === entry.sha256);
    const location = entry.sources?.find(source => source.kind === "local");
    if (location?.kind !== "local" || location.mode !== "hardlink") continue;
    addReferencePicker(host.querySelector('[data-resource-index="' + index + '"] .asset-resource-main'), item, {
      plan: true,
      path: () => location.path,
      current: () => state.editingAssetPlan === plan && state.editingAssetPlanCanManage && targetRootCanAdmin("local"),
      saved: () => {},
      sync: syncAssetActions,
    });
  }
}

function renderAssetPlanLabels() {
  const plan = state.editingAssetPlan;
  if (!plan) return;
  const target = state.editingAssetPlanTarget || "local";
  const declared = hasDeclaredFiles(plan);
  const entries = plan.entries || [];
  const owner = assetPlanOwnerName(plan) || state.editingAssetPlanOwner;
  const canEdit = Boolean(state.editingAssetPlanCanManage);
  const canDeploy = canEdit && targetRootCanAdmin(target);
  const library = state.editingAssetPlanIsLibrary;
  const kind = historicalAssetPlan(plan) ? L("历史记录", "Historical record") : library ? L("算子库计划", "Library plan") : L("胶囊解析计划", "Capsule plan");
  $("#asset-editor-title").textContent = L("计划 ", "Plan ") + (plan.plan_id || L("（无编号）", "(no ID)"));
  $("#asset-editor-kind").textContent = kind;
  const bits = [assetTargetLabel(target)];
  if (plan.capsule_id) bits.push(plan.capsule_id);
  if (plan.source?.type === "library" && plan.source.library_id && plan.source.library_version) {
    bits.push(plan.source.library_id + " · " + plan.source.library_version);
  }
  if (library || declared) bits.push(assetCount(state.assetDepRows.length, "条依赖", "dependency", "dependencies"));
  bits.push(assetCount(entries.length, "条资源", "resource"));
  if (plan.created_at) bits.push(L("创建于 ", "Created ") + plan.created_at);
  bits.push(L("作者/归属 ", "Owner ") + (owner || L("未记录", "unknown")));
  const completeness = assetPlanCompletenessBits(plan);
  if (completeness) bits.push(completeness.text);
  $("#asset-plan-edit-summary").textContent = bits.join(" · ");

  const access = $("#asset-editor-access");
  const user = targetRootRow(target)?.account || (target === "local" && state.account?.username);
  const rights = canDeploy
    ? L("你可以编辑和保存计划，部署需要另行确认。", "You can edit and save this plan. Confirm deployment separately.")
    : canEdit ? L("你可以编辑和保存计划，请本根管理员部署。", "You can edit and save this plan. Ask an administrator on this root to deploy it.")
    : L("你只能查看这份计划。", "You have read-only access to this plan.");
  access.textContent = rights + (canEdit && owner && user && owner !== user
    ? L(` 保存后作者仍是 ${owner}，计划编号不变。`, ` Saving keeps the original owner (${owner}) and plan ID.`) : "");
  access.classList.toggle("error", !canEdit);
  access.hidden = false;
  $("#asset-editor-note").textContent = historicalAssetPlan(plan)
    ? L("如需部署，请从冻结胶囊或已安装的算子库重新提取计划。", "To deploy, extract a new plan from a frozen capsule or installed library.")
    : declared
    ? L("算子所需文件和摘要已固定。部署时可复用本根已核验的文件。", "Required files and digests are fixed. Deployment can reuse files verified on this root.")
    : library ? L("上方依赖列出算子名称和库版本。可在下方修改下载源或链接。", "Review operator names and library versions above. Edit the download sources or links below.")
    : L("保存时，本根会重新核对胶囊所需的资源路径。", "This root checks the paths for capsule resources when you save.");
  $("#asset-res-count").textContent = L(`${entries.length} 条`, String(entries.length));
  $("#asset-source-guidance").hidden = declared || historicalAssetPlan(plan);
  const guidance = $("#asset-file-guidance");
  const hints = [];
  if (hasDeclaredDownloads(plan)) hints.push(L(
    "HTTPS 下载来源由计划指定。批准部署前，请核对来源和文件摘要。",
    "The plan specifies the HTTPS download sources. Check the sources and digests before approving deployment."));
  if (declared && entries.some(editableFileSource)) hints.push(L(
    "如需改用本地文件，请编辑并填写管理员工作区内的相对路径。清空路径可恢复计划中的下载来源。修改硬链接源文件会影响所有使用者。",
    "Enter a path relative to the administrator’s workspace to link an existing file. Clear it to restore available downloads. Editing a hard-linked file changes it for everyone."));
  guidance.hidden = !hints.length;
  guidance.textContent = hints.join(" ");
}

function renderAssetPlanEditor() {
  const plan = state.editingAssetPlan;
  const editor = $("#asset-plan-editor");
  if (!plan || !editor) return;
  editor.hidden = false;
  renderAssetPlanLabels();
  const depsEditor = $("#asset-dep-editor");
  if (depsEditor && state.assetDepEditing < 0) depsEditor.hidden = true;
  renderAssetDependencies();
  renderAssetResources();
  syncAssetActions();
}

function closeAssetPlanEditor() {
  resetAssetPlan();
  resetOfflineChoice();
  resetAssetCheck();
  state.editingAssetPlan = null;
  state.editingAssetPlanCanManage = false;
  state.editingAssetPlanOwner = "";
  state.editingAssetPlanTarget = null;
  state.editingAssetPlanIsLibrary = false;
  state.editingAssetPlanPlanId = null;
  state.assetDepRows = [];
  state.assetDepQuery = "";
  state.assetDepVersion = "";
  state.assetEditingResource = -1;
  state.assetResourceDraft = null;
  state.assetDepEditing = -1;
  const editor = $("#asset-plan-editor");
  if (editor) editor.hidden = true;
  const depsEditor = $("#asset-dep-editor");
  if (depsEditor) depsEditor.hidden = true;
  $("#asset-resources-list")?.replaceChildren();
  syncAssetActions();
  assetPlanStatus("");
}

async function openAssetPlanEditor(plan) {
  if (plan !== state.assetPlan?.plan) resetAssetPlan();
  if (!plan || typeof plan !== "object") { assetSavedStatus(["没有可编辑的资产计划。", "No asset plan to edit."], true); return; }
  const listed = (state.savedAssetPlans || []).find((row) => String(row.plan_id) === String(plan.plan_id || ""));
  const isRootAdmin = targetRootCanAdmin("local");
  const canManage = typeof plan.can_manage === "boolean"
    ? plan.can_manage
    : (listed && typeof listed.can_manage === "boolean" ? listed.can_manage : (isRootAdmin || assetPlanRowCanManage(plan, "local")));
  const owner = assetPlanOwnerName(plan) || (listed ? assetPlanOwnerName(listed) : "");
  const historical = historicalAssetPlan(plan) && Boolean(listed);
  if (!canManage && !historical) {
    assetSavedStatus(["只有作者或本根管理员可以编辑此计划。", "Only the author or a root administrator can edit this plan."], true);
    return;
  }
  resetOfflineChoice();
  resetAssetCheck();
  state.editingAssetPlan = JSON.parse(JSON.stringify(plan));
  state.editingAssetPlanCanManage = canManage && !historical;
  state.editingAssetPlanOwner = owner;
  state.editingAssetPlanTarget = "local";
  state.editingAssetPlanPlanId = plan.plan_id || null;
  state.editingAssetPlanIsLibrary = assetPlanIsLibrary(state.editingAssetPlan);
  state.assetEditingResource = -1;
  state.assetResourceDraft = null;
  state.assetDepEditing = -1;
  state.assetDepQuery = "";
  state.assetDepVersion = "";
  state.assetDepsCollapsed = false;
  state.assetDepShown = 160;
  const depsEditor = $("#asset-dep-editor");
  if (depsEditor) depsEditor.hidden = true;
  const selected = state.editingAssetPlan;
  prepareAssetDepRows();
  if (selected !== state.editingAssetPlan) return;
  const editor = $("#asset-plan-editor");
  if (editor) editor.hidden = false;
  assetPlanStatus("");
  renderAssetPlanEditor();
  if (editor && editor.scrollIntoView) editor.scrollIntoView({ behavior: "smooth", block: "start" });
}

function renderPlanListWarning() {
  const warning = $("#asset-saved-warning");
  if (!warning) return;
  warning.hidden = !state.assetPlansIncomplete;
  warning.textContent = warning.hidden ? "" : L(
    "计划列表不完整。部分记录无法读取或区分。请核对计划编号，修复后刷新列表。",
    "The plan list is incomplete. Some records could not be read or distinguished. Check the plan ID and refresh after repair.");
}

function savedLibrarySelection(label) {
  const ids = label.operators.map(id => esc(id));
  const title = esc(label.library + " · " + label.library_version);
  const summary = L("算子", "Operators") + " · " + ids.slice(0, 3).join(" · ");
  const operators = ids.length <= 3 ? summary :
    `<details><summary>${summary} · ${L("另 " + (ids.length - 3) + " 项", (ids.length - 3) + " more")}</summary>
      ${ids.slice(3).join(" · ")}</details>`;
  return `<div class="asset-plan-meta" data-no-i18n><strong>${title}</strong>
    <div class="small">${operators}</div></div>`;
}

function renderSavedAssetPlanRows() {
  renderPlanListWarning();
  const host = $("#asset-saved-rows");
  if (!host) return;
  const target = state.savedAssetTarget || assetSavedTarget();
  const label = assetTargetLabel(target);
  const plans = state.savedAssetPlans || [];
  const rootIsAdmin = targetRootCanAdmin(target);
  const accessNote = $("#asset-saved-access-note");
  if (!state.token) {
    accessNote.textContent = "";
    host.replaceChildren();
    syncAssetActions();
    return;
  }
  accessNote.textContent = rootIsAdmin
    ? L("你可以管理和部署本根所有账户的普通计划。编辑后保留原作者与计划编号。缺件请求副本仅限创建它的管理员管理和部署。",
      "You can manage and deploy ordinary plans for all accounts on this root. Edits keep the original author and plan ID. Only the administrator who created a copy from an asset request can manage or deploy that copy.")
    : L("你可以编辑、保存和核验自己的计划。部署请联系本根所有者或管理员。",
      "You can edit, save and verify your own plans. Ask the root owner or an administrator to deploy them.");
  if (!plans.length) {
    syncAssetActions();
    if (state.assetPlansIncomplete || state.assetListFailed) {
      host.replaceChildren();
      return;
    }
    host.innerHTML = `<p class="asset-empty small">${esc(rootIsAdmin ? L(`${label}下还没有可查看的资产计划。可用上方 01 / 02 步骤生成计划，或把已有计划上传到本根。`, "There are no asset plans to show on this root yet. Use steps 01 / 02 above to create one, or upload an existing plan to this root.") : L(`${label}下还没有你自己的资产计划。可用上方 01 / 02 步骤生成计划，或把已有计划上传到本根。`, "You do not have any asset plans on this root yet. Use steps 01 / 02 above to create one, or upload an existing plan to this root."))}</p>`;
    return;
  }
  host.innerHTML = plans.map((plan) => {
    const id = String(plan.plan_id || "");
    const selection = state.savedAssetLabels.get(id);
    const entries = typeof plan.entry_count === "number" ? plan.entry_count : (plan.entries || []).length;
    const isLibrary = assetPlanIsLibrary(plan);
    const depsCount = isLibrary ? Object.keys(plan.operators || {}).length : 0;
    const historical = historicalAssetPlan(plan);
    const badge = historical ? L("历史记录", "Historical record") : isLibrary ? L("算子库计划", "Library plan") : L("胶囊解析计划", "Capsule plan");
    const owner = assetPlanOwnerName(plan) || L("未记录", "unknown");
    const canManage = assetPlanRowCanManage(plan, target);
    const canDeploy = canManage && rootIsAdmin && (!hasDeclaredFiles(plan) || entries > 0);
    const completeness = assetPlanCompletenessBits(plan);
    const meta = [];
    meta.push(L("作者/归属 ", "Owner ") + owner);
    meta.push(assetCount(entries, "条资源", "resource"));
    if (isLibrary) meta.push(assetCount(depsCount, "条依赖", "dependency", "dependencies"));
    if (plan.capsule_id) meta.push(L("胶囊 ", "Capsule ") + String(plan.capsule_id).slice(0, 16) + "…");
    if (plan.created_at) meta.push(String(plan.created_at));
    if (!selection && hasDeclaredFiles(plan) && plan.source.library_version) {
      meta.push(L("无法核对算子库，请按计划编号确认。", "Library unconfirmed. Check the plan ID."));
    } else if (!selection && plan.origin?.name) {
      meta.push(L("来源 ", "From ") + [plan.origin.name, plan.origin.library_version].filter(Boolean).join(" "));
    }
    const accessBadge = `<span class="asset-badge ${canManage ? "is-editable" : "is-readonly"}">${canManage ? L("可编辑", "Editable") : L("只读", "Read only")}</span>`;
    const completeBadge = completeness ? `<span class="asset-badge ${completeness.ok ? "is-complete" : "is-gap"}">${esc(completeness.text)}</span>` : "";
    const editTitle = historical ? L("查看历史记录", "View historical record") : canManage ? L("打开计划并编辑", "Open plan to edit or verify") :
      L("只有计划作者或本根管理员可以编辑", "Only the author or a root administrator can edit this plan");
    const runTitle = historical ? L("请重新提取计划", "Extract a new plan") : !canManage ? editTitle : !rootIsAdmin ? targetAdminDenialText(target)
      : canDeploy ? L("部署已保存的计划", "Deploy the saved plan") : L("无需部署外部文件。", "No external files to deploy.");
    return `<div class="asset-plan-row" data-plan-id="${esc(id)}"><div class="asset-plan-main">${selection ? savedLibrarySelection(selection) : ""}<div class="asset-plan-title"><span class="asset-badge${isLibrary ? " is-library" : " is-capsule"}">${badge}</span><code class="asset-plan-id">${esc(id)}</code>${accessBadge}${completeBadge}</div><div class="asset-plan-meta muted small">${esc(meta.join(" · "))}</div></div><div class="asset-plan-actions"><button class="ghost" type="button" data-asset-plan-action="edit" data-plan-id="${esc(id)}"${canManage || historical ? "" : " disabled data-restricted"} title="${esc(editTitle)}">${historical ? L("查看", "View") : L("编辑", "Edit")}</button><button type="button" data-asset-plan-action="run" data-plan-id="${esc(id)}"${rootIsAdmin ? "" : " hidden"}${canDeploy ? "" : " disabled data-restricted"} title="${esc(runTitle)}">${L("部署已保存的计划", "Deploy saved plan")}</button><button class="ghost asset-danger" type="button" data-asset-plan-action="delete" data-plan-id="${esc(id)}"${canManage ? "" : " disabled data-restricted"} title="${esc(editTitle)}">${L("删除", "Delete")}</button></div></div>`;
  }).join("");
  syncAssetActions();
}

async function loadSavedAssetPlans(notice = ++state.assetSavedNoticeSeq) {
  const target = assetSavedTarget();
  state.savedAssetTarget = target;
  const requestSeq = (state.assetSavedPlansRequestSeq = (state.assetSavedPlansRequestSeq || 0) + 1);
  const count = $("#asset-saved-count");
  assetSavedStatus(["正在读取已保存的资产计划…", "Loading saved asset plans…"], false, notice);
  try {
    const document = await api("/api/asset-plans");
    if (requestSeq !== state.assetSavedPlansRequestSeq) return;
    if (document && document.ok === false) {
      const error = document.error || { code: "plan_list_failed", message: "无法读取资产计划" };
      throw Object.assign(new Error(error.message || String(error)), { code: error.code || "plan_list_failed" });
    }
    if (!Array.isArray(document?.plans) ||
        ("plans_incomplete" in document && typeof document.plans_incomplete !== "boolean")) {
      throw new Error("Cannot confirm the saved plan list");
    }
    state.assetListFailed = false;
    state.assetPlansIncomplete = document.plans_incomplete === true;
    state.savedAssetPlans = document.plans;
    state.savedAssetLabels = new Map((document.library_plans || []).map(item => [item.plan_id, item]));
    checkListedSelection();
    const total = state.savedAssetPlans.length;
    const plans = total + (total === 1 ? " plan" : " plans");
    if (count) assetMessage(count, [`本根 · ${total} 条计划`, "This root · " + plans]);
    renderSavedAssetPlanRows();
    assetSavedStatus([`已读取 ${total} 条计划。`, `Loaded ${plans}.`], false, notice);
    return document.plans;
  } catch (error) {
    if (requestSeq !== state.assetSavedPlansRequestSeq) return;
    state.savedAssetPlans = [];
    state.savedAssetLabels.clear();
    state.assetListFailed = true;
    state.assetPlansIncomplete = false;
    state.assetCheck = null;
    renderSavedAssetPlanRows();
    if (count) assetMessage(count, ["本根 · 读取失败", "This root · load failed"]);
    assetSavedStatus(assetFailure(error, "读取计划失败", "Could not load plans"), true, notice);
  }
}

async function loadSavedAssetPlanById() {
  const epoch = state.sessionEpoch;
  const input = $("#asset-saved-id");
  const id = String((input && input.value) || "").trim();
  if (!id) { assetSavedStatus(["请输入要载入的计划编号。", "Enter a plan ID."], true); return; }
  let plan = (state.savedAssetPlans || []).find((row) => String(row.plan_id) === id);
  if (!plan) {
    await loadSavedAssetPlans();
    if (epoch !== state.sessionEpoch) return;
    plan = (state.savedAssetPlans || []).find((row) => String(row.plan_id) === id);
  }
  if (!plan && (state.assetPlansIncomplete || state.assetListFailed)) {
    assetSavedStatus(["无法从当前列表确认此编号。请检查记录并刷新。", "This ID cannot be confirmed from the current list. Check the records and refresh."], true);
    return;
  }
  if (!plan) { assetSavedStatus([`本根没有编号为 ${id} 的可见计划。`, `No plan with ID ${id} is visible on this root.`], true); return; }
  await openAssetPlanEditor(plan);
  if (epoch !== state.sessionEpoch) return;
  assetSavedStatus([`已载入计划 ${id}。`, `Opened plan ${id}.`]);
}

function copyPlanForDeploy(plan) {
  return assetPlanOutboundPayload(plan);
}

async function runSavedPlanRow(planId, target) {
  const plan = (state.savedAssetPlans || []).find((row) => String(row.plan_id) === String(planId));
  if (!plan) { assetSavedStatus(["未找到该计划，请刷新列表后重试。", "Plan not found. Refresh the list and try again."], true); return; }
  if (!assetPlanRowCanManage(plan, target)) { assetSavedStatus(["当前账户不能编辑或部署这份计划：只有计划所有者本人或本根的所有者/管理员可以操作。", "This account cannot edit or deploy this plan."], true); return; }
  if (!targetRootCanAdmin(target)) { assetSavedStatus(targetAdminDenialText(target), true); return; }
  if (state.assetPlanRunBusy) { assetSavedStatus(["已有部署任务正在提交，请稍候再试。", "A deployment is being submitted. Please wait."]); return; }
  const epoch = state.sessionEpoch;
  state.assetCheck = null;
  state.assetPlanRunBusy = true;
  syncAssetActions();
  try {
    await deployPlanDocument(copyPlanForDeploy(plan), (text, error) => assetSavedStatus(text, Boolean(error)));
  } finally {
    if (epoch === state.sessionEpoch) { state.assetPlanRunBusy = false; syncAssetActions(); }
  }
}

async function deleteSavedPlanRow(planId, target) {
  const epoch = state.sessionEpoch;
  const label = assetTargetLabel(target);
  const planRow = (state.savedAssetPlans || []).find((row) => String(row.plan_id) === String(planId));
  if (planRow && !assetPlanRowCanManage(planRow, target)) { assetSavedStatus(["当前账户没有删除这份计划的权限。", "This account cannot delete this plan."], true); return; }
  if (!window.confirm(L(`确定删除${label}的资产计划 ${planId} 吗？此操作不可恢复。`, `Delete plan ${planId} on ${label}? This cannot be undone.`))) return;
  assetSavedStatus([`正在删除资产计划 ${planId}…`, `Deleting plan ${planId}…`]);
  try {
    const document = await api("/api/asset-plans/delete", { method: "POST", body: JSON.stringify({ plan_id: planId }) });
    if (epoch !== state.sessionEpoch) return;
    if (document && document.ok === false) {
      const error = document.error || { code: "plan_delete_failed", message: "删除失败" };
      throw Object.assign(new Error(error.message || String(error)), { code: error.code || "plan_delete_failed" });
    }
    if (state.editingAssetPlan && state.editingAssetPlanPlanId === planId && (state.editingAssetPlanTarget || "local") === target) closeAssetPlanEditor();
    await loadSavedAssetPlans();
    if (epoch !== state.sessionEpoch) return;
    assetSavedStatus([`已删除资产计划 ${planId}。`, `Deleted plan ${planId}.`]);
  } catch (error) {
    if (epoch !== state.sessionEpoch) return;
    assetSavedStatus(assetFailure(error, "删除失败", "Could not delete the plan"), true);
  }
}

function assetDigest(value) {
  return typeof value === "string" && /^[a-f0-9]{64}$/.test(value);
}

function verificationRef(plan) {
  if (historicalAssetPlan(plan) || !assetDigest(plan?.plan_id)) return null;
  const digest = plan.content_sha256 ?? plan.plan_id;
  return assetDigest(digest) ? {plan_id: plan.plan_id, content_sha256: digest} : null;
}

function assetEditorDirty() {
  return state.assetEditingResource >= 0 || state.assetPlanModified;
}

function resetAssetCheck() {
  state.assetCheck = null;
  state.assetPlanModified = false;
  state.assetPlanStale = false;
}

function checkListedSelection() {
  const ref = verificationRef(state.editingAssetPlan);
  if (!ref) return;
  const matches = state.savedAssetPlans.filter(plan => plan.plan_id === ref.plan_id);
  if (matches.length !== 1 || verificationRef(matches[0])?.content_sha256 !== ref.content_sha256) {
    state.assetCheck = null;
    state.assetPlanStale = true;
  }
}

function verificationMatches(plan, report) {
  const ref = verificationRef(plan);
  if (!ref || !report || report.plan_id !== ref.plan_id || report.content_sha256 !== ref.content_sha256 ||
      !Array.isArray(report.entries) || report.entry_count !== plan.entries.length ||
      report.entries.length !== report.entry_count ||
      report.verified_count !== report.entries.filter(row => row?.state === "verified").length) return false;
  return report.entries.every((row, i) => {
    const entry = plan.entries[i];
    if (!row || !["id", "kind", "platform", "version"].every(key => row[key] === entry[key])) return false;
    const source = row.recorded_source_sha256, size = row.recorded_source_bytes;
    if (["missing", "mismatch", "changed", "unavailable"].includes(row.state)) {
      return [row.sha256, row.bytes, row.artifact_type, source, size].every(v => v === undefined);
    }
    if (!["verified", "unconfirmed"].includes(row.state) || !["file", "tree"].includes(row.artifact_type) ||
        !Number.isSafeInteger(row.bytes) || row.bytes < 0 || !assetDigest(row.sha256)) return false;
    if (source !== undefined || size !== undefined) {
      if (row.artifact_type !== "tree" || !assetDigest(source) || !Number.isSafeInteger(size) || size < 0) return false;
    }
    if (hasDeclaredFiles(plan) && row.artifact_type !== "file") return false;
    if (entry.unpack && entry.unpack !== "none" && !source) return false;
    if (entry.sha256 && (row.state !== "verified" || entry.sha256 !== (source ?? row.sha256))) return false;
    return !entry.size || entry.size === (size ?? row.bytes);
  });
}

function measuredAssetRow(row, selectedFiles) {
  const labels = {
    verified: L("已核实", "Verified"),
    missing: L("缺失", "Missing"),
    mismatch: L("与计划不符", "Does not match"),
    changed: L("登记内容已变化", "Stored content changed"),
    unavailable: L("无法核验", "Unavailable"),
    unconfirmed: L("缺少预期摘要", "No expected digest"),
  };
  const hints = {
    missing: L("请本根管理员按计划部署后重新核验。", "Ask a root administrator to deploy this item, then check again."),
    mismatch: L("请核对所选版本、平台和来源。", "Check the version, platform and source."),
    changed: L("请管理员检查已安装的内容和链接源，修复后重新核验。", "Ask an administrator to check the installed files and link source, then verify again."),
    unavailable: L("请重试。若仍不可读，请管理员检查资产库和索引。", "Try again. If the issue persists, ask an administrator to check the library and index."),
    unconfirmed: L("只能与本根登记的信息对照。请补齐来源摘要。", "Only the local index matched. Obtain the expected source digest."),
  };
  const ok = row.state === "verified";
  const id = [row.id];
  if (!selectedFiles) id.push(row.version, row.platform);
  let details = "";
  if (ok || row.state === "unconfirmed") {
    const type = row.artifact_type === "tree" ? L("已安装目录", "Installed tree") : L("已安装文件", "Installed file");
    const bytes = n => assetCount(n, "字节", "byte");
    details = `<p>${type} · ${bytes(row.bytes)}</p><code>SHA-256 ${esc(row.sha256)}</code>`;
    if (row.recorded_source_sha256) {
      details += `<p>${L("安装时记录的原包", "Source recorded at installation")} · ${bytes(row.recorded_source_bytes)}</p>
        <code>SHA-256 ${esc(row.recorded_source_sha256)}</code>`;
    }
  }
  return `<li data-asset-check="${row.state}">
    <div><strong>${esc(id.join(" · "))}</strong>
    <span class="asset-badge ${ok ? "is-complete" : "is-gap"}">${labels[row.state]}</span></div>
    ${details}${ok ? "" : "<p>" + hints[row.state] + "</p>"}</li>`;
}

function renderAssetCheck() {
  const button = $("#asset-plan-verify"), host = $("#asset-verification");
  if (!button || !host) return;
  const plan = state.editingAssetPlan;
  const ref = verificationRef(plan);
  const eligible = Boolean(plan && state.editingAssetPlanTarget === "local" && plan.entries?.length);
  const dirty = assetEditorDirty();
  const check = state.assetCheck;
  if (check && (check.plan !== plan || dirty)) state.assetCheck = null;
  const current = state.assetCheck;
  const busy = Boolean(current?.pending);
  button.hidden = !eligible || !ref;
  button.disabled = Boolean(button.hidden || dirty || busy || state.assetPlanStale || state.assetPlanRunBusy || state.assetSaveBusy);
  button.textContent = busy ? L("正在核验…", "Verifying…") : L("核验本根已安装资产", "Verify installed assets");
  button.title = state.assetPlanStale ? assetCheckError("asset_plan_changed") : dirty ? L("先保存或取消编辑。", "Save or cancel your edits first.") :
    L("只读取本根资产库。不会下载、部署或运行。", "Read this root’s asset library without downloading, deploying or running.");
  host.hidden = !eligible;
  host.classList.remove("error");
  host.setAttribute("aria-busy", String(busy));
  if (!eligible) { host.replaceChildren(); return; }
  if (state.assetPlanStale) {
    host.classList.add("error");
    host.textContent = assetCheckError("asset_plan_changed");
    return;
  }
  if (!ref || dirty || !current || busy) {
    host.textContent = !ref ? L("这份计划不支持逐件核验。", "Per-item checks are unavailable for this plan.")
      : dirty ? L("保存更改或取消编辑后，可核验已保存的计划。", "Save or cancel your edits before checking the saved plan.")
      : busy ? L("正在逐件读取本根已安装的内容…", "Reading installed artifacts on this root…")
      : L("核验只读取本根资产库。工作区内的源文件仍需另行部署。", "Checks read the installed library. Workspace files require separate deployment.");
    return;
  }
  if (current.error) {
    host.classList.add("error");
    host.textContent = assetCheckError(current.error);
    return;
  }
  const report = current.report;
  host.innerHTML = `<div class="asset-check-tally"><strong>${L(
    "已核实 " + report.verified_count + " / " + report.entry_count + " 项",
    report.verified_count + " of " + report.entry_count + " verified")}</strong>
    <time datetime="${current.when.toISOString()}">${esc(current.when.toLocaleString(currentLanguage() === "zh" ? "zh-CN" : "en-US"))}</time></div>
    <ul>${report.entries.map(row => measuredAssetRow(row, hasDeclaredFiles(plan))).join("")}</ul>`;
}

function assetCheckError(code) {
  if (["asset_plan_changed", "asset_plan_not_found", "asset_plan_invalid"].includes(code)) {
    return L("无法确认这份已保存的计划。请刷新列表，重新打开当前计划后核验。",
      "Could not confirm this saved plan. Refresh the list and reopen the current plan before checking again.");
  }
  if (["permission_denied", "unauthorized", "forbidden", "not_logged_in"].includes(code)) {
    return L("无法继续核验，请重新登录并核对访问权限。", "Sign in again and check access to this plan.");
  }
  return L("未能确认核验结果，请检查连接后重试。", "No verification result was confirmed. Check the connection and try again.");
}

async function checkInstalledAssets() {
  const plan = state.editingAssetPlan;
  const args = verificationRef(plan);
  if (!args || state.editingAssetPlanTarget !== "local" || $("#asset-plan-verify").disabled) return;
  const epoch = state.sessionEpoch;
  const check = state.assetCheck = {plan, pending: true};
  renderAssetCheck();
  try {
    const report = await runQuery("analysis.verify-assets", args);
    if (!verificationMatches(plan, report)) throw new Error("Invalid asset check");
    check.report = report;
    check.when = new Date();
  } catch (error) {
    check.error = error?.code || "unavailable";
  } finally {
    check.pending = false;
    if (epoch === state.sessionEpoch && state.assetCheck === check && state.editingAssetPlan === plan) {
      if (["asset_plan_changed", "asset_plan_not_found", "asset_plan_invalid"].includes(check.error)) {
        state.assetPlanStale = true;
      }
      syncAssetActions();
    }
  }
}


function cancelFolderLookup() {
  state.assetFolderRead = null;
  $("#asset-offline-error").hidden = true;
  assetMessage($("#asset-offline-error"), "");
}

function resetOfflineChoice() {
  cancelFolderLookup();
  $("#asset-offline-use").checked = false;
  $("#asset-offline-path").value = "";
}

function supportsOfflineSelection(plan) {
  return state.editingAssetPlanTarget === "local" && assetPlanIsLibrary(plan) &&
    plan.source?.packaged === true && plan.source.library_version && hasDeclaredDownloads(plan);
}

function syncOfflineChoice(available, busy) {
  const use = $("#asset-offline-use");
  const input = $("#asset-offline-path");
  const button = $("#asset-offline-default");
  const selected = available && use.checked;
  $("#asset-offline").hidden = !available;
  $("#asset-offline-fields").hidden = !selected;
  use.disabled = busy || !available;
  input.disabled = busy || !selected;
  button.disabled = input.disabled || !!state.assetFolderRead;
  $("#asset-offline-label").textContent = L("离线部署，不下载文件", "Deploy offline without downloading");
  $("#asset-offline-path-label").textContent = L("下载目录的绝对路径", "Absolute path to download folder");
  button.textContent = state.assetFolderRead ? L("正在查找…", "Checking…") :
    L("填入此版本的默认目录", "Use this version’s default folder");
  $("#asset-offline-hint").textContent = L(
    "选择你在本根工作区内的目录。只核验本计划所需文件，缺失时停止。目录不会写入计划。修改硬链接的源文件会影响共享副本。",
    "Use a folder in your workspace on this root. Only the selected files are checked. Missing files stop deployment. The folder stays out of the plan. Editing a hard-linked source changes its shared copy.");
}

async function fillDownloadFolder() {
  const plan = state.editingAssetPlan;
  if ($("#asset-offline-default").disabled || !supportsOfflineSelection(plan)) return;
  const args = {library: plan.source.library_id, version: plan.source.library_version};
  cancelFolderLookup();
  $("#asset-offline-path").value = "";
  const request = state.assetFolderRead = {plan};
  syncAssetActions();
  try {
    const reply = await executeCommand("library-installer.fetch-status", args);
    if (state.assetFolderRead !== request || plan !== state.editingAssetPlan) return;
    const report = reply.result;
    if (!reply.ok || reply.exit_code !== 0 || reply.error || report?.library !== args.library ||
        report.library_version !== args.version || !assetDigest(report.plan_id) || !downloadHistory(report) ||
        typeof report.dest !== "string" || !report.dest.trim()) throw new Error("Unknown download folder");
    $("#asset-offline-path").value = report.dest;
  } catch (_) {
    if (state.assetFolderRead !== request || plan !== state.editingAssetPlan) return;
    const note = $("#asset-offline-error");
    assetMessage(note, ["无法读取此版本的默认目录，请输入绝对路径。", "Could not find this version’s default folder. Enter the absolute path."]);
    note.hidden = false;
  } finally {
    if (state.assetFolderRead === request) {
      state.assetFolderRead = null;
      syncAssetActions();
    }
  }
}

function syncAssetActions() {
  assetRequests.sync();
  renderDeployment();
  renderAssetCheck();
  const busy = Boolean(state.assetSaveBusy || state.assetPlanRunBusy || state.assetUploadBusy || state.assetResolving);
  const panels = [...document.querySelectorAll("#asset-resources-list .reference-picker")];
  const sending = panels.some(panel => panel.dataset.sending === "true");
  const preparing = panels.some(panel => panel.dataset.blocking === "true");
  for (const panel of panels) panel.disabled = busy || state.assetPlanStale;
  for (const control of document.querySelectorAll(
    "#asset-editor-close, #asset-saved-load, #asset-resolve-library, #asset-resolve-capsule, " +
    "#asset-plan-library, #asset-upload-submit, #asset-resources-list [data-asset-resource-edit]")) {
    control.disabled = busy || sending;
  }
  for (const button of document.querySelectorAll("#asset-saved-rows [data-asset-plan-action]")) {
    button.disabled = button.hasAttribute("data-restricted") || busy || sending ||
      (button.dataset.assetPlanAction === "run" && (preparing ||
        (button.dataset.planId === state.editingAssetPlanPlanId &&
          (assetEditorDirty() || state.assetPlanStale || $("#asset-offline-use").checked))));
  }
  const plan = state.editingAssetPlan;
  const fixed = hasDeclaredFiles(plan);
  const editable = Boolean(plan && state.editingAssetPlanCanManage && !state.assetPlanStale);
  const target = state.editingAssetPlanTarget || "local";
  const run = $("#asset-plan-run");
  run.hidden = !plan || historicalAssetPlan(plan) || !targetRootCanAdmin(target);
  const deploy = editable && !run.hidden;
  const available = deploy && supportsOfflineSelection(plan);
  syncOfflineChoice(available, busy);
  const offline = $("#asset-offline-use").checked;
  const needFolder = offline && (!available || !$("#asset-offline-path").value.trim() || state.assetFolderRead);
  run.textContent = offline ? L("保存并离线部署", "Save and deploy offline") : L("保存并部署", "Save and deploy");
  $("#asset-plan-save").disabled = busy || preparing || !editable;
  $("#asset-plan-add-entry").disabled = busy || !editable || fixed;
  run.disabled = busy || preparing || !deploy || needFolder || (fixed && !plan.entries.length);
  run.title = state.assetPlanStale ? assetCheckError("asset_plan_changed") :
    !deploy ? targetAdminDenialText(target) : preparing ?
    L("先保存文件或清除选择。", "Save the file or clear the selection first.") :
    fixed && !plan.entries.length ? L("无需部署外部文件。", "No external files to deploy.") :
    needFolder ? L("请确认下载目录。", "Confirm the download folder first.") :
    offline ? L("仅使用本地文件", "Use local files only") : L("保存并部署到本根", "Save and deploy on this root");
}

function captureAssetResourceDraft(index) {
  const draft = state.assetResourceDraft;
  if (!draft || state.assetEditingResource !== index) return;
  const row = document.querySelector(`.asset-resource-row[data-resource-index="${index}"]`);
  if (!row) return;
  const checked = row.querySelector('input[name="asset-resource-mode"]:checked');
  if (checked) draft.mode = checked.value;
  const kind = row.querySelector("#asset-rs-kind");
  if (kind) draft.kind = kind.value;
  const urls = row.querySelector("#asset-rs-urls");
  if (urls) draft.urlsText = urls.value;
  const path = row.querySelector("#asset-rs-path");
  if (path) draft.path = path.value;
  const localMode = row.querySelector("#asset-rs-local-mode");
  if (localMode) draft.localMode = localMode.value;
}

function openAssetResourceEditor(index) {
  const plan = state.editingAssetPlan;
  if (!plan) return;
  const entry = (plan.entries || [])[index];
  if (!entry || (hasDeclaredFiles(plan) && !editableFileSource(entry))) return;
  const info = assetEntrySourceInfo(entry);
  const defaultMode = hasDeclaredFiles(plan) ? "link" : info.mode !== "none" ? info.mode : (state.editingAssetPlanIsLibrary ? "source" : "link");
  state.assetEditingResource = index;
  state.assetResourceDraft = {
    index,
    mode: defaultMode,
    kind: info.kind && info.kind !== "local" ? info.kind : "https",
    urlsText: info.urlsText || "",
    path: info.path || (info.mode === "link" ? (entry.path || "") : ""),
    localMode: info.localMode || "link",
  };
  assetPlanStatus("");
  renderAssetResources();
  const input = document.querySelector("#asset-rs-path, #asset-rs-urls");
  if (input && input.focus) { try { input.focus(); } catch (_) {} }
}

function cancelAssetResourceEditor() {
  state.assetEditingResource = -1;
  state.assetResourceDraft = null;
  renderAssetResources();
}

function applyAssetResourceEditor(index) {
  const plan = state.editingAssetPlan;
  if (!plan) return;
  if (state.assetEditingResource !== index) return;
  if (!state.assetResourceDraft) return;
  captureAssetResourceDraft(index);
  const entry = (plan.entries || [])[index];
  const draft = state.assetResourceDraft;
  if (!entry || !draft || (hasDeclaredFiles(plan) && !editableFileSource(entry))) return;
  const label = entry.id || entry.requirement_id || "未命名资源";
  if (draft.mode === "link") {
    const path = String(draft.path || "").trim();
    if (hasDeclaredFiles(plan)) {
      const urls = entry.sources.filter(source => source.kind === "https");
      if (path ? !relativeAssetPath(path) : !urls.length) {
        assetPlanStatus(["请填写管理员工作区内的相对路径。", "Enter a relative workspace path."], true);
        return;
      }
      state.assetPlanModified = true;
      entry.sources = path ? [{kind: "local", path, mode: "hardlink"}, ...urls] : urls;
      cancelAssetResourceEditor();
      assetPlanStatus(path ? ["已更新文件路径，请保存计划。", "File path updated. Save the plan to keep it."] :
        ["已恢复下载来源，请保存计划。", "Download sources restored. Save the plan to keep it."]);
      return;
    }
    if (!path) {
      assetPlanStatus(["请填写已有资源的绝对路径。", "Enter the absolute path to an existing asset."], true);
      return;
    }
    if (!/^(\/|[A-Za-z]:[\\/])/.test(path)) {
      assetPlanStatus(["链接路径必须是本根上的绝对路径（以 / 开头）。", "Enter an absolute path on this root."], true);
      return;
    }
    state.assetPlanModified = true;
    entry.sources = [{ kind: "local", path, mode: draft.localMode || "link" }];
    delete entry.urls;
    state.assetEditingResource = -1;
    state.assetResourceDraft = null;
    renderAssetResources();
    assetPlanStatus([`已更新 ${label} 的链接，请保存计划。`, `Link for ${label} updated. Save the plan to keep it.`]);
    return;
  }
  const urls = String(draft.urlsText || "").split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
  if (!urls.length) {
    assetPlanStatus(["请至少填写一个下载地址，或改选“链接到本根已有资源”。", "Enter a download address or link an existing asset."], true);
    return;
  }
  const chosenKind = draft.kind || "https";
  if (chosenKind === "http" || chosenKind === "https") {
    for (const url of urls) {
      if (!/^https?:\/\//i.test(url)) {
        assetPlanStatus(["HTTP(S) 下载源必须以 http:// 或 https:// 开头。", "Start the address with http:// or https://."], true);
        return;
      }
    }
  }
  if (!state.editingAssetPlanIsLibrary) {
    assetPlanStatus(["胶囊个人计划仅支持链接到本根工作区内的已有资源，请改选“链接到本根已有资源”。", "Link an existing workspace file for this capsule."], true);
    return;
  }
  const existing = Array.isArray(entry.sources) ? entry.sources : [];
  state.assetPlanModified = true;
  entry.sources = urls.map((url, i) => {
    const prev = Object.assign({}, existing[i] || {});
    delete prev.kind;
    delete prev.type;
    const perKind = (chosenKind === "http" || chosenKind === "https") ? (/^https:\/\//i.test(url) ? "https" : "http") : chosenKind;
    return Object.assign(prev, { kind: perKind, url });
  });
  delete entry.urls;
  state.assetEditingResource = -1;
  state.assetResourceDraft = null;
  renderAssetResources();
  assetPlanStatus([`已更新 ${label} 的下载源，请保存计划。`, `Sources for ${label} updated. Save the plan to keep them.`]);
}

function addAssetPlanEntry() {
  const plan = state.editingAssetPlan;
  if (!plan) return;
  if (!state.editingAssetPlanCanManage) { assetPlanStatus(["只读：当前账户不能修改或保存这份计划。", "Read only. You cannot edit or save this plan."], true); return; }
  if (!Array.isArray(plan.entries)) plan.entries = [];
  const stamp = Date.now().toString(36) + Math.floor(Math.random() * 1000).toString(36);
  let entry;
  if (state.editingAssetPlanIsLibrary) {
    entry = { id: `new-resource-${stamp}`, kind: "resource", version: "1.0.0", platform: "any", unpack: "none", sources: [] };
  } else {
    entry = { requirement_id: `manual-${stamp}`, kind: "file", mount: `new-resource-${stamp}`, path: "", sources: [] };
  }
  state.assetPlanModified = true;
  plan.entries.push(entry);
  const index = plan.entries.length - 1;
  state.assetEditingResource = index;
  state.assetResourceDraft = { index, mode: "source", kind: "https", urlsText: "", path: "", localMode: "link" };
  if (plan.entries.length > 0) {
    const count = $("#asset-res-count");
    if (count) count.textContent = `${plan.entries.length} 条`;
  }
  renderAssetResources();
  assetPlanStatus(["已添加一个资源条目，请填写来源后点击“应用”，再保存计划。", "Enter a source for the added item, select Apply, then save the plan."]);
  const input = document.querySelector("#asset-rs-urls, #asset-rs-path");
  if (input && input.focus) { try { input.focus(); } catch (_) {} }
}

async function saveAssetPlanEditor() {
  const plan = state.editingAssetPlan;
  if (!plan) return false;
  if (!state.editingAssetPlanCanManage) { assetPlanStatus(["只读：当前账户不能修改或保存这份计划。", "Read only. You cannot edit or save this plan."], true); return false; }
  if (state.assetEditingResource >= 0) {
    applyAssetResourceEditor(state.assetEditingResource);
    if (state.assetEditingResource >= 0) return false;
  }
  if (state.assetSaveBusy) return false;
  const epoch = state.sessionEpoch;
  let selected = plan;
  const current = () => epoch === state.sessionEpoch && selected === state.editingAssetPlan;
  const target = state.editingAssetPlanTarget || "local";
  state.assetSaveBusy = true;
  syncAssetActions();
  assetPlanStatus(["正在校验并保存计划…", "Checking and saving the plan…"]);
  try {
    const document = await api("/api/asset-plans/save", { method: "POST", body: JSON.stringify({ plan: assetPlanOutboundPayload(plan), target }) });
    if (!current()) return false;
    if (document && document.ok === false) {
      const error = document.error || { code: "save_failed", message: "保存失败" };
      throw Object.assign(new Error(error.message || String(error)), { code: error.code || "save_failed" });
    }
    const saved = document && document.plan;
    if (!saved) throw Object.assign(new Error("服务未返回已保存的计划"), { code: "save_failed" });
    resetAssetCheck();
    selected = state.editingAssetPlan = JSON.parse(JSON.stringify(saved));
    state.editingAssetPlanCanManage = typeof saved.can_manage === "boolean" ? saved.can_manage : true;
    state.editingAssetPlanTarget = target;
    state.editingAssetPlanPlanId = saved.plan_id || plan.plan_id;
    state.editingAssetPlanIsLibrary = assetPlanIsLibrary(state.editingAssetPlan);
    state.assetEditingResource = -1;
    state.assetResourceDraft = null;
    state.assetDepEditing = -1;
    prepareAssetDepRows();
    if (!current()) return false;
    renderAssetPlanEditor();
    const count = saved.entries?.length || 0;
    assetPlanStatus([`计划已保存 · ${saved.plan_id} · ${count} 项`,
      `Plan saved · ${saved.plan_id} · ${count} ${count === 1 ? "item" : "items"}`]);
    await loadSavedAssetPlans().catch(() => {});
    return current();
  } catch (error) {
    if (!current()) return false;
    assetPlanStatus(assetFailure(error, "保存失败", "Could not save the plan"), true);
    return false;
  } finally {
    if (epoch === state.sessionEpoch) {
      state.assetSaveBusy = false;
      syncAssetActions();
    }
  }
}

async function runSavedAssetPlan() {
  if (!state.editingAssetPlan || $("#asset-plan-run").disabled) return;
  if (!state.editingAssetPlanCanManage) { assetPlanStatus(["只读：当前账户不能修改或保存这份计划。", "Read only. You cannot edit or save this plan."], true); return; }
  if (!targetRootCanAdmin("local")) { assetPlanStatus(targetAdminDenialText("local"), true); return; }
  // A directory belongs to this approval, never to the shared plan.
  const folder = $("#asset-offline-use").checked ? $("#asset-offline-path").value : undefined;
  if (folder !== undefined && (!folder.trim() || !supportsOfflineSelection(state.editingAssetPlan))) return;
  if (!(await saveAssetPlanEditor())) return;
  if (folder !== undefined && !supportsOfflineSelection(state.editingAssetPlan)) {
    assetPlanStatus(["计划已更改，请重新打开后确认。", "The plan changed. Reopen it before approving."], true);
    return;
  }
  if (state.assetPlanRunBusy) { assetPlanStatus(["已有部署任务正在提交，请稍候再试。", "A deployment is being submitted. Please wait."]); return; }
  const epoch = state.sessionEpoch;
  state.assetCheck = null;
  state.assetPlanRunBusy = true;
  syncAssetActions();
  const plan = state.editingAssetPlan;
  try {
    await deployPlanDocument(plan, (text, error) => assetPlanStatus(text, Boolean(error)), folder);
  } finally {
    if (epoch === state.sessionEpoch) {
      state.assetPlanRunBusy = false;
      syncAssetActions();
    }
  }
}

function bindAssetPage80Events() {
  assetRequests.bind();
  bindDeployment();
  const on = (selector, event, handler) => {
    const el = document.querySelector(selector);
    if (el) el.addEventListener(event, handler);
  };
  on("#asset-operators-toggle", "click", () => {
    state.assetOperatorsCollapsed = !state.assetOperatorsCollapsed;
    renderAssetOperatorCount();
  });
  on("#asset-saved-refresh", "click", () => { loadSavedAssetPlans().catch(() => {}); });
  on("#asset-saved-load", "click", () => { loadSavedAssetPlanById().catch(() => {}); });
  on("#asset-saved-id", "keydown", (event) => {
    if (event.key === "Enter") { event.preventDefault(); $("#asset-saved-load").click(); }
  });
  on("#asset-editor-close", "click", closeAssetPlanEditor);
  on("#asset-plan-verify", "click", checkInstalledAssets);
  on("#asset-offline-use", "change", () => {
    if (!$("#asset-offline-use").checked) resetOfflineChoice();
    syncAssetActions();
  });
  on("#asset-offline-path", "input", () => { cancelFolderLookup(); syncAssetActions(); });
  on("#asset-offline-default", "click", fillDownloadFolder);
  on("#asset-plan-add-entry", "click", addAssetPlanEntry);
  on("#asset-plan-save", "click", () => { saveAssetPlanEditor().catch(() => {}); });
  on("#asset-plan-run", "click", () => { runSavedAssetPlan().catch(() => {}); });
  on("#asset-dep-filter", "input", () => {
    const input = $("#asset-dep-filter");
    state.assetDepQuery = String((input && input.value) || "");
    state.assetDepShown = 160;
    renderAssetDependencies();
  });
  on("#asset-dep-version-filter", "change", () => {
    const select = $("#asset-dep-version-filter");
    state.assetDepVersion = String((select && select.value) || "");
    state.assetDepShown = 160;
    renderAssetDependencies();
  });
  on("#asset-deps-toggle", "click", () => {
    state.assetDepsCollapsed = !state.assetDepsCollapsed;
    renderAssetDependencies();
  });
  on("#asset-deps-foot", "click", (event) => {
    if (event.target && event.target.closest && event.target.closest("#asset-deps-more")) {
      state.assetDepShown = (Number(state.assetDepShown) || 160) + 240;
      renderAssetDependencies();
    }
  });
  on("#asset-deps-list", "click", (event) => {
    const button = event.target && event.target.closest ? event.target.closest("[data-asset-dep-view]") : null;
    if (button) openAssetDepEditor(Number(button.dataset.assetDepView));
  });
  on("#asset-dep-editor-cancel", "click", () => {
    const index = state.assetDepEditing;
    closeAssetDepEditor();
    renderAssetDependencies();
    $(`[data-asset-dep-view="${index}"]`)?.focus();
  });
  on("#asset-resources-list", "click", (event) => {
    const button = event.target && event.target.closest ? event.target.closest("button") : null;
    if (!button) return;
    if (button.dataset.assetResourceEdit !== undefined) openAssetResourceEditor(Number(button.dataset.assetResourceEdit));
    else if (button.dataset.assetResourceApply !== undefined) applyAssetResourceEditor(Number(button.dataset.assetResourceApply));
    else if (button.dataset.assetResourceCancel !== undefined) cancelAssetResourceEditor();
  });
  on("#asset-resources-list", "change", (event) => {
    const target = event.target;
    if (!target || !target.matches || !target.matches('input[name="asset-resource-mode"]')) return;
    const row = target.closest ? target.closest(".asset-resource-row") : null;
    if (!row) return;
    if (state.assetResourceDraft) state.assetResourceDraft.mode = target.value;
    const sourceFields = row.querySelector(".asset-edit-source-fields");
    const linkFields = row.querySelector(".asset-edit-link-fields");
    if (sourceFields) sourceFields.hidden = target.value !== "source";
    if (linkFields) linkFields.hidden = target.value !== "link";
  });
  on("#asset-saved-rows", "click", (event) => {
    const button = event.target && event.target.closest ? event.target.closest("button[data-asset-plan-action]") : null;
    if (!button) return;
    const id = button.dataset.planId;
    const action = button.dataset.assetPlanAction;
    const target = assetSavedTarget();
    const plan = (state.savedAssetPlans || []).find((row) => String(row.plan_id) === String(id));
    if (!plan) { assetSavedStatus(["未找到该计划，请刷新列表后重试。", "Plan not found. Refresh the list and try again."], true); return; }
    if (action === "edit") openAssetPlanEditor(plan).catch(() => {});
    else if (action === "run") runSavedPlanRow(id, target).catch(() => {});
    else if (action === "delete") deleteSavedPlanRow(id, target).catch(() => {});
  });
  addLocalFile($('label[for="asset-upload-file"]'), 'id="asset-upload-file" accept=".json,application/json"');
  on("#asset-upload-submit", "click", () => { uploadAssetPlanFromFile().catch(() => {}); });
  on("#asset-upload-file", "change", () => {
    const status = $("#asset-upload-status");
    if (status) { assetMessage(status, ""); status.hidden = true; }
  });
}
bindAssetPage80Events();

/* Upload a plan JSON file to this root through the local API. The server stamps
 * the authenticated creator and enforces can_manage / IDOR rules. */
async function uploadAssetPlanFromFile() {
  const epoch = state.sessionEpoch;
  const status = $("#asset-upload-status");
  const fileInput = $("#asset-upload-file");
  const show = (text, error) => {
    if (!status) return;
    status.hidden = false;
    status.classList.toggle("error", Boolean(error));
    status.classList.toggle("success", !error);
    assetMessage(status, text);
  };
  if (!fileInput) return;
  const file = fileInput.files && fileInput.files[0];
  if (!file) { show(["请先选择一个 .json 资产计划文件。", "Choose a JSON asset plan."], true); return; }
  if (state.assetUploadBusy) { show(["正在上传，请稍候。", "Upload in progress."], false); return; }
  state.assetUploadBusy = true;
  syncAssetActions();
  show([`正在上传 ${file.name}…`, `Uploading ${file.name} to this root…`], false);
  try {
    let parsed;
    try {
      const text = await file.text();
      if (epoch !== state.sessionEpoch) return;
      parsed = JSON.parse(text);
    } catch (parseError) {
      if (epoch !== state.sessionEpoch) return;
      throw Object.assign(new Error(`文件不是有效的 JSON（${(parseError && parseError.message) || parseError}）`), { code: "invalid_json" });
    }
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      throw Object.assign(new Error("资产计划文件必须是一个 JSON 对象。"), { code: "invalid_plan_file" });
    }
    const document = await api("/api/asset-plans/save", { method: "POST", body: JSON.stringify({ upload: true, plan: assetPlanOutboundPayload(parsed) }) });
    if (epoch !== state.sessionEpoch) return;
    const saved = document.plan || null;
    const savedId = (saved && (saved.plan_id || saved.id)) || parsed.plan_id || "";
    await loadSavedAssetPlans().catch(() => {});
    if (epoch !== state.sessionEpoch) return;
    const owner = assetPlanOwnerName(saved);
    show([`已保存计划 ${savedId}，归属账户为 ${owner || "未记录"}。`,
      `Saved plan ${savedId} for ${owner || "an unknown account"}.`], false);
    fileInput.value = "";
    syncLocalFile(fileInput);
    const savedRow = (state.savedAssetPlans || []).find((row) => (row.plan_id || row.id) === savedId) || saved;
    if (savedRow && assetPlanRowCanManage(savedRow, "local")) await openAssetPlanEditor(savedRow);
  } catch (error) {
    if (epoch !== state.sessionEpoch) return;
    show(assetFailure(error, "上传资产计划失败", "Could not upload the asset plan"), true);
  } finally {
    if (epoch === state.sessionEpoch) {
      state.assetUploadBusy = false;
      syncAssetActions();
    }
  }
}

/* build80 — neutral cross-root delegation metadata.
 * Every root keeps its own first-class capsule/run/receipt record. When a
 * build or run is delegated, both records are originals linked by the same
 * delegation_id/correlation_id; provenance names the initiator (the record
 * owner) and the executor root/account. Render only fields the server
 * returned; never infer verification or links, and never call either side a
 * copy. */
function b80RecordOwnerName(owner) {
  if (!owner) return "";
  if (typeof owner === "string") return owner;
  if (typeof owner === "object") return String(owner.username || owner.account || owner.name || owner.id || "");
  return "";
}
/* Receipt summaries and detail may carry the logical owner (the requester or
 * initiator) separately from the executor account. Legacy rows only have
 * account, and old sealed documents may have no owner: fall back to the
 * server-reported executor account only in that case. Never guess an owner. */
function b80ReceiptOwnerName(receipt) {
  if (!receipt || typeof receipt !== "object") return "";
  return b80RecordOwnerName(receipt.owner) || b80RecordOwnerName(receipt.requester)
    || b80RecordOwnerName(receipt.initiator) || "";
}
function b80ReceiptExecutorName(receipt) {
  if (!receipt || typeof receipt !== "object") return "";
  const task = receipt.task && typeof receipt.task === "object" ? receipt.task : null;
  return b80RecordOwnerName(receipt.executor) || (task && b80RecordOwnerName(task.account))
    || b80RecordOwnerName(receipt.account) || "";
}
function b80ReceiptPartyLine(receipt) {
  const owner = b80ReceiptOwnerName(receipt);
  const executor = b80ReceiptExecutorName(receipt);
  if (owner && executor && owner !== executor) return `归属 ${owner} · 执行 ${executor}`;
  return owner || executor || "未记录账户";
}
function b80SyncValue(source, keys) {
  if (!source || typeof source !== "object") return "";
  for (const key of keys) {
    const value = source[key];
    if ((typeof value === "string" || typeof value === "number") && String(value).trim() !== "") return String(value);
  }
  return "";
}
function b80DelegationParty(value) {
  if (!value) return "";
  if (typeof value === "string") return value;
  if (typeof value !== "object" || Array.isArray(value)) return "";
  const account = b80SyncValue(value, ["account", "username", "name"]);
  const root = b80SyncValue(value, ["root_id", "rootId", "root"]);
  if (account && root) return `${account}（根 ${root}）`;
  return account || (root ? `根 ${root}` : "");
}
function b80DelegationRecordHtml(label, sync, result, recordKind) {
  if (sync === undefined || sync === null) return "";
  if (typeof sync !== "object" || Array.isArray(sync)) {
    return `<div class="b80-sync-record"><strong>${esc(label)}</strong><div class="b80-notice warn">服务端返回的关联数据格式无法识别，暂不能确认本根的记录状态。</div></div>`;
  }
  const provenance = sync.provenance && typeof sync.provenance === "object" && !Array.isArray(sync.provenance) ? sync.provenance : {};
  const delegationId = b80SyncValue(sync, ["delegation_id", "delegationId", "correlation_id", "correlationId"]) || b80SyncValue(provenance, ["delegation_id", "correlation_id", "correlationId"]);
  const initiator = b80DelegationParty(provenance.initiator || provenance.delegated_from);
  const executor = b80DelegationParty(provenance.executor);
  if (sync.synced !== true) {
    const syncedKnown = sync.synced === false;
    const errorText = typeof sync.error === "string" ? sync.error : ((sync.error && (sync.error.message || sync.error.code)) || "服务端未返回失败原因");
    const verdict = syncedKnown ? `本次${label}未在本根建立（synced=false）。` : `服务端未返回明确的 synced 状态，暂不能确认本根是否已建立${label}。`;
    return `<div class="b80-sync-record"><strong>${esc(label)}</strong><div class="b80-notice warn">${esc(verdict)}${syncedKnown ? `原因：${esc(String(errorText))}` : ""}</div></div>`;
  }
  const localId = recordKind === "run"
    ? (b80SyncValue(sync, ["local_run_id", "localRunId", "run_id"]) || b80SyncValue(result, ["local_run_id", "localRunId"]))
    : (b80SyncValue(sync, ["local_capsule_id", "localCapsuleId", "capsule_id"]) || b80SyncValue(result, ["local_capsule_id", "localCapsuleId"]));
  const taskKeys = ["linked_task_id", "linkedTaskId", "local_task_id", "localTaskId", "synced_task_id", "initiator_task_id"];
  const receiptKeys = ["linked_receipt_id", "linkedReceiptId", "local_receipt_id", "localReceiptId", "synced_receipt_id", "initiator_receipt_id"];
  const linkedTaskId = b80SyncValue(sync, taskKeys) || b80SyncValue(result, taskKeys)
    || b80SyncValue(sync.linked_task, ["task_id", "id"]) || b80SyncValue(sync.local_task, ["task_id", "id"])
    || b80SyncValue(result.linked_task, ["task_id", "id"]) || b80SyncValue(result.local_task, ["task_id", "id"]);
  const linkedReceiptId = b80SyncValue(sync, receiptKeys) || b80SyncValue(result, receiptKeys)
    || b80SyncValue(sync.linked_receipt, ["receipt_id", "id"]) || b80SyncValue(sync.local_receipt, ["receipt_id", "id"])
    || b80SyncValue(result.linked_receipt, ["receipt_id", "id"]) || b80SyncValue(result.local_receipt, ["receipt_id", "id"]);
  const remoteName = b80SyncValue(sync, ["remote", "remote_name", "executor_root"]) || b80SyncValue(result, ["remote", "name"]);
  const executorReceipt = b80SyncValue(provenance, ["receipt", "receipt_id"]);
  const verification = sync.verification && typeof sync.verification === "object" ? sync.verification : null;
  const verified = sync.verified === true || Boolean(verification && verification.ok === true);
  const verifyFailed = sync.verified === false || Boolean(verification && verification.ok === false);
  let verifyText = "";
  if (verified) verifyText = "服务端报告内容校验通过。";
  else if (verifyFailed) verifyText = "服务端报告内容校验未通过。";
  const parts = [];
  const idLabel = recordKind === "run" ? "本根运行记录" : "本根胶囊记录";
  if (localId && recordKind !== "run") parts.push(`<div><dt>${esc(idLabel)}</dt><dd><button class="b80-link" type="button" data-open-capsule="${esc(localId)}"><code>${esc(localId)}</code></button></dd></div>`);
  else if (localId) parts.push(`<div><dt>${esc(idLabel)}</dt><dd><code>${esc(localId)}</code></dd></div>`);
  else parts.push(`<div><dt>${esc(idLabel)}</dt><dd>服务端未返回编号</dd></div>`);
  if (delegationId) parts.push(`<div><dt>关联编号（delegation_id）</dt><dd><code>${esc(delegationId)}</code></dd></div>`);
  if (initiator) parts.push(`<div><dt>发起账户（所有者）</dt><dd>${esc(initiator)}</dd></div>`);
  if (executor) parts.push(`<div><dt>执行端</dt><dd>${esc(executor)}</dd></div>`);
  if (remoteName) parts.push(`<div><dt>执行端连接名</dt><dd>${esc(remoteName)}</dd></div>`);
  if (executorReceipt) parts.push(`<div><dt>执行端回执编号</dt><dd><code>${esc(executorReceipt)}</code></dd></div>`);
  if (linkedTaskId) parts.push(`<div><dt>关联任务</dt><dd><button class="b80-link" type="button" data-open-task="${esc(linkedTaskId)}"><code>${esc(linkedTaskId)}</code></button></dd></div>`);
  if (linkedReceiptId) parts.push(`<div><dt>关联回执</dt><dd><button class="b80-link" type="button" data-open-receipt="${esc(linkedReceiptId)}"><code>${esc(linkedReceiptId)}</code></button></dd></div>`);
  const missingLinks = !linkedTaskId && !linkedReceiptId
    ? `<p class="b80-muted small">服务端暂未返回关联任务或回执编号；这里不推断不存在的记录。可稍后刷新，在任务或回执列表中核对。</p>`
    : "";
  return `<div class="b80-sync-record"><strong>${esc(label)}</strong><div class="b80-notice ${verifyFailed ? "warn" : "good"}">服务端报告已在本根建立${esc(label)}（synced=true）${verifyText ? "；" + esc(verifyText) : "。"}</div><dl class="b80-result-grid b80-sync-grid">${parts.join("")}</dl>${missingLinks}</div>`;
}
function b80LocalSyncHtml(result) {
  if (!result || typeof result !== "object") return "";
  const hasCapsule = Object.prototype.hasOwnProperty.call(result, "local_sync");
  const hasRun = Object.prototype.hasOwnProperty.call(result, "local_run_sync");
  const direct = result.delegation && typeof result.delegation === "object" && !Array.isArray(result.delegation) ? result.delegation : null;
  if (!hasCapsule && !hasRun && !direct) return "";
  let records = "";
  if (hasCapsule) records += b80DelegationRecordHtml("胶囊记录", result.local_sync, result, "capsule");
  if (hasRun) records += b80DelegationRecordHtml("运行记录", result.local_run_sync, result, "run");
  if (!hasCapsule && !hasRun && direct) {
    const bits = [];
    const delegationId = b80SyncValue(direct, ["delegation_id", "delegationId", "correlation_id"]);
    if (delegationId) bits.push(`<div><dt>关联编号（delegation_id）</dt><dd><code>${esc(delegationId)}</code></dd></div>`);
    const initiator = b80DelegationParty(direct.initiator || direct.delegated_from);
    const executor = b80DelegationParty(direct.executor);
    const sourceId = b80SyncValue(direct, ["source_id", "item_id"]);
    const receipt = b80SyncValue(direct, ["receipt", "receipt_id"]);
    if (initiator) bits.push(`<div><dt>发起账户（所有者）</dt><dd>${esc(initiator)}</dd></div>`);
    if (executor) bits.push(`<div><dt>执行端</dt><dd>${esc(executor)}</dd></div>`);
    if (sourceId) bits.push(`<div><dt>关联记录编号（source_id）</dt><dd><code>${esc(sourceId)}</code></dd></div>`);
    if (receipt) bits.push(`<div><dt>执行端回执编号</dt><dd><code>${esc(receipt)}</code></dd></div>`);
    if (bits.length) records += `<div class="b80-sync-record"><dl class="b80-result-grid b80-sync-grid">${bits.join("")}</dl></div>`;
  }
  if (!records) return "";
  return `<section class="b80-subsection b80-sync"><h4>跨根执行关联（delegation）</h4><p class="b80-muted small">跨根构建或运行时，发起根与执行根各自保存正式的原生记录；两侧都是原件，通过同一个 delegation_id 关联。发起账户（initiator）是记录所有者，执行端根与账户见 provenance.executor。</p>${records}</section>`;
}

/* build 80 · 中文工作台、实时任务步骤与回执详情。
 *
 * These functions intentionally replace the early build-78/79 display helpers.
 * A task and its receipt are two views of the same durable command record;
 * neither view creates its own progress list.  Every timestamp, state, step
 * and log line below comes from the current root's API.
 */
const b80StateLabels = {
  queued: "排队中", running: "运行中", succeeded: "已完成", failed: "失败",
  cancelled: "已取消", interrupted: "已中断", succeeded_with_errors: "部分失败",
  passed: "通过", active: "运行中", sealed: "已签存", live: "执行中",
  installed: "已就绪", skipped: "已跳过", unknown: "状态未知"
};
const b80KindLabels = {
  "capsule-build": "构建胶囊", "capsule-run": "执行胶囊", "asset-plan": "部署资产",
  "library-install": "安装算子库", "slot-install": "安装槽位"
};
const b80KindLabelsEn = {
  "capsule-build": "Build capsule", "capsule-run": "Run capsule", "asset-plan": "Deploy asset plan",
  "library-install": "Install operator library", "slot-install": "Install slot"
};
function b80KindLabel(kind, fallbackEn) {
  return L(b80KindLabels[kind] || "本地操作", b80KindLabelsEn[kind] || fallbackEn || "Local operation");
}
const b80PageLabels = { overview: "总览", receipts: "回执中心", runs: "运行中心" };
const b80Warnings = {
  host_not_running: "本地宿主当前未运行", build_unknown: "产品构建信息尚不可读"
};
let b80TaskId = null;
let b80ReceiptId = null;
let b80Tasks = [];
let b80ReceiptItems = [];
let b80TaskBusy = false;
let runCapsuleInFlight = false;
let b80DetailSeq = 0;
let b80TaskDetailSeq = 0;
let b80ReceiptRead = 0;
let b80LastTasksAt = null;
let b80LastReceiptsAt = null;
let b80RenderedDetail = "";
let b80RenderedReceipt = "";

/* build80 v2 — receipts list window: family tabs + client paging over the bounded API window. */
const b80ReceiptView = { family: "all", page: 1, pageSize: 25, families: [], familyCounts: {}, seq: 0, loading: false };

function b80ReceiptFamilyOf(item) {
  if (item && typeof item.family === "string" && item.family.trim()) return item.family.trim();
  const command = String((item && item.command) || "");
  const dot = command.indexOf(".");
  return dot > 0 ? command.slice(0, dot) : (command || "other");
}

const b80ReceiptFamilyZh = {
  all: "全部", asset: "资产", capsule: "胶囊", graph: "图", run: "运行", remote: "远端",
  "library-installer": "算子库", "slot-installer": "槽位", account: "账户", token: "令牌",
  profile: "个人", audit: "审计", module: "模块", root: "根", system: "系统",
  "capsule.list": "胶囊列表", "capsule-query": "查询胶囊", "capsule-verify": "校验胶囊",
  "capsule-build": "构建胶囊", "capsule.remove": "删除胶囊", "graph-list": "图列表", "graph-show": "查看图",
  "graph.save": "保存图", "asset-resolve": "解析资产", "asset-list": "资产列表",
  "run.run": "运行胶囊", "remote.login": "远端登录", "remote.logout": "退出远端", "remote.connect": "远端连接", "remote.check": "检查连接",
  "remote.add": "添加远端", "remote.run": "远端运行",
      "account.create": "创建账户",
  "account.grant-compute": "授予委托计算权限", "account.revoke-compute": "撤销委托计算权限",
  "account.delete": "删除账户", "account.disable": "禁用账户", "account.enable": "启用账户",
  "account.reset": "重置账户", "account.unlock": "解锁账户",
  "library-installer.install": "安装算子库", "library-installer.uninstall": "卸载算子库",
  "library-installer.deploy-assets": "部署算子库资产", "library-build.build": "构建算子库",

  "mcp-token.issue": "签发 MCP 令牌", "mcp-token.revoke": "撤销 MCP 令牌"
};

const b80ReceiptFamilyEn = {
  all: "All", asset: "Assets", capsule: "Capsules", graph: "Graphs", run: "Runs", remote: "Remote",
  "library-installer": "Operator libraries", "slot-installer": "Slots", account: "Accounts", token: "Tokens",
  profile: "Profile", audit: "Audit", module: "Modules", root: "Root", system: "System",
  "capsule.list": "Capsule list", "capsule-query": "Query capsules", "capsule-verify": "Verify capsules",
  "capsule-build": "Build capsule", "capsule.remove": "Remove capsule", "graph-list": "List graphs", "graph-show": "View graph",
  "graph.save": "Save graph", "asset-resolve": "Resolve assets", "asset-list": "List asset plans",
  "run.run": "Run capsule", "remote.login": "Sign in to remote", "remote.logout": "Sign out of remote", "remote.connect": "Connect remote", "remote.check": "Check connection",
  "remote.add": "Add remote", "remote.run": "Run on remote",
      "account.create": "Create account",
  "account.grant-compute": "Grant compute access", "account.revoke-compute": "Revoke compute access",
  "account.delete": "Delete account", "account.disable": "Disable account", "account.enable": "Enable account",
  "account.reset": "Reset account", "account.unlock": "Unlock account",
  "library-installer.install": "Install operator library", "library-installer.uninstall": "Uninstall operator library",
  "library-installer.deploy-assets": "Deploy operator-library assets", "library-build.build": "Build operator library",

  "mcp-token.issue": "Issue MCP token", "mcp-token.revoke": "Revoke MCP token"
};

function b80ReceiptFamilyLabel(family) {
  if (currentLanguage() === "en") return b80ReceiptFamilyEn[family] || b80CommandLabel(family, family);
  if (family === "all") return "全部";
  const zh = b80ReceiptFamilyZh[family];
  return zh || L("其他", "Other");
}

function b80ReceiptFamilyCounts(items) {
  const counts = {};
  for (const item of (items || [])) {
    const family = b80ReceiptFamilyOf(item);
    counts[family] = (counts[family] || 0) + 1;
  }
  return counts;
}

function b80ReceiptsRender() {
  const view = b80ReceiptView;
  const all = Array.isArray(b80ReceiptItems) ? b80ReceiptItems : [];
  const total = all.length;
  const pages = Math.max(1, Math.ceil(total / view.pageSize));
  view.page = Math.min(Math.max(1, Number(view.page) || 1), pages);
  const start = (view.page - 1) * view.pageSize;
  const pageItems = all.slice(start, start + view.pageSize);
  const tbody = $("#receipt-rows");
  if (tbody) {
    tbody.innerHTML = pageItems.length ? pageItems.map(b80ReceiptRow).join("") : `<tr class="b80-empty-row"><td colspan="4">${b80Empty(
      view.family === "all"
        ? L("当前账户可见范围内还没有回执。普通账户只显示自己的回执；本根所有者/管理员可见全部账户的记录。提交任务后，这里会先出现实时回执，完成后存入本根并标明封存状态。",
            "No receipts are visible within the current account scope. Ordinary accounts see only their own receipts; root owners and admins can see records for all accounts. After you submit a task, a live receipt appears here first; once finished it is stored in this root and marked sealed.")
        : L(`类型「${b80ReceiptFamilyLabel(view.family)}」下没有已封存的回执。按类型筛选由服务端只返回已封存回执（不含实时任务）；切回“全部”可查看进行中的任务。`,
            `No sealed receipts of type “${b80ReceiptFamilyLabel(view.family)}”. Filtering by type asks the server for sealed receipts only (no live tasks); switch back to “All” to view tasks in progress.`)
    )}</td></tr>`;
  }
  const tabs = $("#receipt-family-tabs");
  if (tabs) {
    const families = Array.isArray(view.families) && view.families.length ? view.families.slice() : Array.from(new Set(all.map(b80ReceiptFamilyOf))).sort((a, b) => a.localeCompare(b));
    if (view.family !== "all" && !families.includes(view.family)) families.push(view.family);
    const counts = view.familyCounts || {};
    const tabsData = [["all", typeof counts.all === "number" ? counts.all : (view.family === "all" ? total : null)], ...families.map((family) => [family, typeof counts[family] === "number" ? counts[family] : null])];
    tabs.innerHTML = tabsData.map(([family, count]) => `<button type="button" role="tab" class="receipt-tab${view.family === family ? " is-active" : ""}" aria-selected="${view.family === family ? "true" : "false"}" data-receipt-family="${esc(family)}">${esc(b80ReceiptFamilyLabel(family))}${typeof count === "number" ? ` <span class="receipt-tab-count">${count}</span>` : ""}</button>`).join("");
  }
  const info = $("#receipt-page-info");
  if (info) info.textContent = total
    ? L(`第 ${view.page} / ${pages} 页 · 共 ${total} 条已载入`, `Page ${view.page} / ${pages} · ${total} loaded`)
    : L("第 1 / 1 页 · 已载入 0 条", "Page 1 / 1 · 0 loaded");
  const note = $("#receipt-page-note");
  const scopeNoteZh = view.family === "all" ? "本列表含已封存回执和实时任务回执。" : "按类型筛选时不包含实时任务回执。";
  const scopeNoteEn = view.family === "all" ? "This list includes sealed receipts and live task receipts." : "Filtering by type excludes live task receipts.";
  if (note) note.textContent = total >= 500
    ? L(`已载入 ${total} 条（接口单次读取上限为 500 条）；可能还有更早的回执未载入。类型标签计数仅针对已载入窗口。${scopeNoteZh}`,
        `Loaded ${total} receipts (the API returns at most 500 per request); earlier receipts may not be loaded. Family tab counts cover only the loaded window. ${scopeNoteEn}`)
    : L(`已载入全部 ${total} 条匹配回执（按当前可见范围与类型）。${view.family === "all" ? "本列表包含已封存回执和实时任务回执。" : "按类型筛选时由服务端仅返回已封存回执，不含实时任务。"}`,
        `Loaded all ${total} matching receipts (within the current visible scope and type). ${scopeNoteEn}`);
  const prev = $("#receipt-page-prev");
  const next = $("#receipt-page-next");
  if (prev) prev.disabled = view.page <= 1;
  if (next) next.disabled = view.page >= pages;
  const sizeSelect = $("#receipt-page-size");
  if (sizeSelect) sizeSelect.value = String(view.pageSize);
  b80UpdateUpdatedTime("#receipts-updated", b80LastReceiptsAt);
}

const b80StateLabelsEn = {
  queued: "Queued", running: "Running", succeeded: "Succeeded", failed: "Failed",
  cancelled: "Cancelled", interrupted: "Interrupted", succeeded_with_errors: "Completed with errors",
  passed: "Passed", active: "Active", sealed: "Sealed", live: "Live",
  installed: "Ready", skipped: "Skipped", unknown: "Unknown"
};
function b80StateLabel(value) {
  const key = String(value || "");
  return L(b80StateLabels[key] || "状态未知", b80StateLabelsEn[key] || "Unknown");
}
function b80When(value) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return date.toLocaleString(currentLanguage() === "zh" ? "zh-CN" : "en-US", { hour12: false });
}
function b80Elapsed(step) {
  if (typeof step.duration_ms === "number") return b80Duration(step.duration_ms);
  if (step.status === "running" && step.started_at) {
    const ms = Date.now() - new Date(step.started_at).getTime();
    if (Number.isFinite(ms) && ms >= 0) return b80Duration(ms);
  }
  return "—";
}
function b80Duration(ms) {
  if (ms < 1000) return L(`${Math.max(0, Math.round(ms))} 毫秒`, `${Math.max(0, Math.round(ms))} ms`);
  if (ms < 60000) return L(`${(ms / 1000).toFixed(1)} 秒`, `${(ms / 1000).toFixed(1)} s`);
  return L(`${Math.floor(ms / 60000)} 分 ${Math.round((ms % 60000) / 1000)} 秒`, `${Math.floor(ms / 60000)} min ${Math.round((ms % 60000) / 1000)} s`);
}
function b80Pill(value, extraClass) {
  const state = String(value || "unknown");
  return `<span class="b80-pill s-${esc(state)} ${extraClass || ""}">${esc(b80StateLabel(state))}</span>`;
}
function b80FailureText(error) {
  const fallback = () => L("操作没有成功完成，请稍后重试。", "The operation did not complete. Please try again.");
  if (!error) return L("操作未完成，请稍后重试。", "The operation did not complete. Please try again.");
  const code = typeof error === "object" ? String(error.code || "") : "";
  const known = {
    invalid_credentials: ["账户名或密码不正确。", "Incorrect account name or password."],
    invalid_request: ["请求内容不完整或格式不正确。", "The request is incomplete or malformed."],
    forbidden: ["当前账户没有执行此操作的权限。", "The current account is not allowed to perform this operation."],
    permission_denied: ["当前账户没有执行此操作的权限。", "The current account is not allowed to perform this operation."],
    unauthorized: ["登录已失效，请重新登录。", "Your session has expired. Sign in again."],
    task_unknown: ["找不到这条任务，或当前账户无权查看。", "This task could not be found or is not visible to the current account."],
    receipt_unknown: ["找不到这条回执，或当前账户无权查看。", "This receipt could not be found or is not visible to the current account."],
    receipt_unconfirmed: ["无法确认此回执与部署任务相符。请核对任务与已安装资产。", "This receipt could not be matched to the deployment. Check the task and installed assets."],
    task_interrupted: ["任务已中断，未能确认封存回执。请核对已安装资产。", "The task was interrupted without a confirmed receipt. Check installed assets."],
    receipt_not_sealed: ["这条回执还没有封存，请稍后刷新。", "This receipt is not sealed yet. Refresh again shortly."],
    network_error: ["暂时无法连接本地服务，请检查应用是否在运行。", "Cannot reach the local service. Check that the application is running."],
    command_failed: ["操作没有成功完成，请展开技术详情排查。", "The operation did not complete. Expand Technical details to investigate."],
    invalid_argument: ["输入内容不符合要求，请检查后重试。", "The entered value is not valid. Check it and try again."],
    operator_unavailable: ["所需算子当前不可用，请检查安装状态后重试。", "A required operator is unavailable. Check the installed operators and try again."]
  };
  if (known[code]) return L(known[code][0], known[code][1]);
  if (typeof error === "object" && error.message && /[\u3400-\u9fff]/u.test(String(error.message))) {
    if (currentLanguage() === "zh") return String(error.message);
    return fallback();
  }
  if (code) return L(`操作没有成功完成（错误代码：${code}）。`, `The operation did not complete (error code: ${code}).`);
  return fallback();
}
function b80ErrorBrief(error) {
  if (currentLanguage() === "zh") return b80FailureText(error);
  if (!error) return "";
  return `${error.code || "error"}: ${error.message || ""}`;
}
function b80StepDetail(text) {
  const raw = String(text || "");
  if (!raw || currentLanguage() !== "zh" || /[\u3400-\u9fff]/u.test(raw)) return raw;
  const missing = raw.match(/^(\d+)\s*·\s*operator (.+) is not installed$/);
  if (missing) return `第 ${missing[1]} 步 · 所需算子 ${missing[2]} 尚未安装。`;
  return "步骤详情暂未提供中文说明，请展开技术数据查看。";
}
function b80CheckDetail(text, skipped = false) {
  const raw = String(text || "");
  if (!raw || currentLanguage() !== "zh") return raw;
  const messages = {
    "no root resource ceilings are available": "未提供本根的资源上限，已跳过此项校验。",
    "no installed operator parameter schemas are available": "尚未安装可用的算子参数定义，已跳过此项校验。",
    "parameter validation needs installed operator schemas": "参数校验需要已安装的算子参数定义。",
    "no installed operator declarations are available": "尚未安装可用的算子声明。",
    "no installed slot protocols are available": "尚未安装可用的槽位协议。",
    "no installed slot/library context": "缺少已安装的槽位或算子库上下文。",
    "no lock bytes supplied": "未提供环境锁内容，已跳过此项校验。",
    "preflight at run time (see model §6.4)": "将在运行时预检（参见模型 §6.4）。",
    "no installed operator declaration matches the capsule steps": "没有与胶囊步骤匹配的已安装算子声明。"
  };
  if (messages[raw]) return messages[raw];
  if (/[\u3400-\u9fff]/u.test(raw)) return raw;
  return skipped ? "校验条件不足，已跳过此项。" : "此项校验未通过，请展开技术数据查看。";
}
function b80ErrorNote(error) {
  return `<div class="b80-notice error" role="alert">${esc(b80FailureText(error))}<details class="b80-technical"><summary>${esc(L("技术详情", "Technical details"))}</summary><code>${esc((error && error.code) || "error")}</code></details></div>`;
}
function b80Technical(value) {
  return `<details class="b80-technical"><summary>${esc(L("查看技术数据", "View technical data"))}</summary><pre>${esc(JSON.stringify(value, null, 2))}</pre></details>`;
}

function b80CommandLabel(name, fallback) {
  if (currentLanguage() === "en") {
    const labelsEn = {
      plan: "Plan execution", apply: "Apply plan", status: "Check status", list: "List",
      "mcp-token.issue": "Issue MCP token", "mcp-token.revoke": "Revoke MCP token", "mcp-token.list": "View MCP tokens",
      "task.progress": "Read task progress", "capsule.build": "Build capsule", "run.start": "Run capsule",
      "asset.deploy_plan": "Deploy assets", "library.install": "Install operator library", "slot.install": "Install slot",
      "graph-list": "List graphs", "graph.list": "List graphs", "graph-save": "Save graph version",
      "capsule-query": "Query capsules", "capsule.list": "List capsules", "run.run": "Run capsule",
      "root.status": "View root status", "root.audit": "Audit root operations", "library.list": "List operator libraries",
      "slot.list": "List slots", "asset.list": "List asset plans", "asset.deploy-plan": "Deploy asset plan",
      "asset.resolve": "Resolve assets", "asset.add": "Add asset", "asset.remove": "Remove asset",
      "asset.status": "View asset status", "asset.requirements": "View asset requirements",
      "library-installer.install": "Install operator library", "library-installer.uninstall": "Uninstall operator library",
      "library-installer.list": "List operator libraries", "library-installer.search": "Search operator libraries",
      "library-installer.deploy-assets": "Deploy operator-library assets", "library-installer.fetch-assets": "Fetch operator-library assets",
      "library-installer.fetch-status": "View operator-library download progress", "library-installer.verify-assets": "Verify operator-library assets",
      "library-build.build": "Build operator library",

      "remote.add": "Add remote", "remote.connect": "Connect remote", "remote.check": "Check connection", "remote.list": "List remotes",
      "remote.login": "Sign in to remote", "remote.logout": "Sign out of remote", "remote.remove": "Remove remote", "remote.run": "Run on remote", "remote.use": "Select remote"
    };
    if (labelsEn[name]) return labelsEn[name];
    if (typeof name === "string" && name) {
      const text = name.replace(/[-._]+/g, " ").trim();
      if (text) return text.charAt(0).toUpperCase() + text.slice(1);
    }
    if (fallback && !/[\u3400-\u9fff]/u.test(String(fallback))) return fallback;
    return "Local operation";
  }
  const labels = {
    plan: "生成执行计划", apply: "执行计划", status: "查询状态", list: "查看列表",
    "mcp-token.issue": "签发 MCP 令牌", "mcp-token.revoke": "撤销 MCP 令牌",
    "mcp-token.list": "查看 MCP 令牌",
    "task.progress": "读取任务进度", "capsule.build": "构建胶囊", "run.start": "运行胶囊",
    "asset.deploy_plan": "部署资产", "library.install": "安装算子库", "slot.install": "安装槽位",
    "graph-list": "查看图列表", "graph.list": "查看图列表", "graph-save": "保存图版本",
    "capsule-query": "查询胶囊", "capsule.list": "查看胶囊列表", "capsule.build": "构建胶囊",
    "run.run": "执行胶囊", "run.start": "运行胶囊", "root.status": "查看根状态",
    "root.audit": "审计根操作", "library.list": "查看算子库", "slot.list": "查看槽位",
    "asset.list": "查看资产计划", "asset.deploy-plan": "部署资产计划",
    "asset.resolve": "解析资产", "asset.add": "添加资产", "asset.remove": "移除资产",
    "asset.status": "查看资产状态", "asset.requirements": "查看资产依赖",
    "library-installer.install": "安装算子库", "library-installer.uninstall": "卸载算子库",
    "library-installer.list": "查看算子库", "library-installer.search": "搜索算子库",
    "library-installer.deploy-assets": "部署算子库资产", "library-installer.fetch-assets": "下载算子库资产",
    "library-installer.fetch-status": "查看算子库下载进度", "library-installer.verify-assets": "校验算子库资产",
    "library-build.build": "构建算子库",


    "remote.add": "添加远端", "remote.connect": "连接远端", "remote.check": "检查连接", "remote.list": "查看远端",
    "remote.login": "远端登录", "remote.logout": "退出远端", "remote.remove": "移除远端", "remote.run": "在远端运行", "remote.use": "选用远端"
  };
  if (labels[name]) return labels[name];
  if (/^remote[.-]/.test(String(name))) {
    const retired = {
      "build-capsule": "远端：构建胶囊（旧版）",
      "deploy-plan": "远端：部署计划（旧版）",
      "uninstall-library": "远端：卸载算子库（旧版）",
      "uninstall-slot": "远端：卸载槽位（旧版）",
      "remove-capsule": "远端：移除胶囊（旧版）",
      "install": "远端：旧版安装操作（已停用）"
    };
    const action = String(name).replace(/^remote[.-]/, "");
    if (retired[action]) return retired[action];
  }
  if (typeof name === "string" && name) {
    const words = {
      graph:"图", graphs:"图", capsule:"胶囊", capsules:"胶囊", list:"列表", query:"查询",
      get:"查看", show:"查看", save:"保存", delete:"删除", remove:"移除", build:"构建",
      run:"运行", plan:"计划", plans:"计划", asset:"资产", assets:"资产", deploy:"部署",
      install:"安装", uninstall:"卸载", library:"算子库", libraries:"算子库", slot:"槽位",
      slots:"槽位", root:"根", roots:"根", status:"状态", audit:"审计", account:"账户",
      accounts:"账户", token:"令牌", tokens:"令牌", login:"登录", logout:"退出",
      fetch:"获取", verify:"校验", download:"下载", read:"读取", save:"保存", journal:"日志",
      cancel:"取消", create:"创建", update:"更新", enable:"启用", disable:"禁用",
      password:"密码", reset:"重置", backup:"备份", restore:"恢复", profile:"个人资料",
      installer:"安装器", build:"构建", resolve:"解析", inventory:"清点", add:"添加",
      issue:"签发", revoke:"撤销"
    };
    const parts = String(name).split(/[-._\s]+/).filter(Boolean).map(part => words[part] || part);
    if (parts.some(part => /[\u3400-\u9fff]/u.test(part))) return parts.join("");
  }
  return fallback || "本地操作";
}
function b80Empty(text) {
  return `<div class="b80-empty"><span aria-hidden="true">○</span><p>${esc(text)}</p></div>`;
}
function b80Steps(steps, emptyText) {
  if (!Array.isArray(steps) || !steps.length) return b80Empty(emptyText || L("还没有可展示的实际步骤", "No recorded steps to display yet"));
  return `<ol class="b80-steps">${steps.map((step, i) => {
    const state = String(step.status || "unknown");
    return `<li class="b80-step s-${esc(state)}">
      <span class="b80-step-node" aria-hidden="true">${state === "succeeded" ? "✓" : state === "failed" ? "×" : state === "running" ? "●" : "○"}</span>
      <div class="b80-step-body">
        <div class="b80-step-head"><strong>${esc(step.label || L(`步骤 ${i + 1}`, `Step ${i + 1}`))}</strong>${b80Pill(state)}</div>
        ${step.detail ? `<p class="b80-step-detail">${esc(b80StepDetail(step.detail))}</p>` : ""}
        <div class="b80-step-times"><span>${esc(L("开始 ", "Started "))}${esc(b80When(step.started_at))}</span><span>${step.finished_at ? esc(L("结束 ", "Finished ")) + esc(b80When(step.finished_at)) : (state === "running" ? esc(L("正在进行", "In progress")) : esc(L("尚未开始", "Not started")))}</span><span>${esc(L("用时 ", "Duration "))}${esc(b80Elapsed(step))}</span></div>
      </div>
    </li>`;
  }).join("")}</ol>`;
}
function b80ProgressDetail(progress, steps, overallState) {
  progress = progress && typeof progress === "object" ? progress : {};
  const list = Array.isArray(steps) ? steps : [];
  const terminalStates = ["succeeded", "failed", "skipped", "cancelled"];
  const done = list.filter((step) => terminalStates.includes(step.status)).length;
  const active = list.find((step) => step.status === "running");
  let percent = typeof progress.percent === "number"
    ? Math.max(0, Math.min(100, Math.round(progress.percent))) : null;
  // The local scheduler exposes actual timeline steps rather than a made-up
  // percentage. Derive the bar only from those recorded states.
  if (percent === null && list.length) percent = Math.round(100 * done / list.length);
  else if (percent === null && overallState === "succeeded") percent = 100;
  const stage = progress.label || (active && active.label) || b80StateLabel(overallState || progress.state || "running");
  const total = typeof progress.total === "number" ? progress.total : list.length;
  const failedCount = list.filter((step) => step.status === "failed").length;
  const passedCount = list.filter((step) => step.status === "succeeded").length;
  const unsuccessful = ["failed", "cancelled", "interrupted"].includes(overallState);
  const shownPercent = unsuccessful ? null : percent;
  const outcomeText = failedCount
    ? L(`已成功 ${passedCount}/${list.length} 个实际步骤，${failedCount} 个失败`, `${passedCount} of ${list.length} actual steps succeeded; ${failedCount} failed`)
    : L(`已完成 ${done}/${list.length} 个实际步骤`, `${done} of ${list.length} actual steps completed`);
  return `<div class="b80-progress-panel" aria-label="${esc(L("任务进度", "Task progress"))}">
    <div class="b80-progress-meta">
      <strong>${esc(L("当前阶段：", "Current stage: "))}${esc(stage)}</strong>
      <span>${shownPercent === null ? esc(unsuccessful ? L("本次执行未成功", "This execution did not succeed") : L("尚未记录可量化的步骤", "No quantifiable progress recorded yet")) : esc(L(`完成 ${shownPercent}%`, `${shownPercent}% complete`))}</span>
      <span>${list.length ? esc(outcomeText) : esc(L("尚无实际步骤记录", "No actual steps recorded yet"))}</span>
      ${typeof progress.total === "number" ? `<span>${esc(L(`共 ${progress.total} 项`, `${progress.total} items total`))}</span>` : ""}
    </div>
    <progress max="100" value="${shownPercent === null ? 0 : shownPercent}" aria-label="${esc(stage)}">${shownPercent === null ? 0 : shownPercent}%</progress>
  </div>`;
}
function b80TaskHeader(task, compact) {
  const title = b80CommandLabel(task.command, b80KindLabel(task.kind));
  const live = !task.receipt_id && ["queued", "running"].includes(task.state);
  return `<div class="b80-item-head"><div><span class="b80-eyebrow">${compact ? esc(L("任务", "Task")) : esc(L("任务详情", "Task details"))}</span><strong>${esc(title)}</strong></div>${b80Pill(task.state)}</div>`;
}
function b80TaskMeta(task) {
  return `<dl class="b80-meta">
    <div><dt>${esc(L("任务类型", "Task type"))}</dt><dd>${esc(b80KindLabel(task.kind))}</dd></div>
    <div><dt>${esc(L("执行位置", "Target"))}</dt><dd>${esc(!task.target || task.target === "local" ? L("本根", "This root") : L(`远端根「${task.target}」`, `Remote root “${task.target}”`))}</dd></div>
    <div><dt>${esc(L("提交账户", "Submitted by"))}</dt><dd>${esc(task.account || "—")}</dd></div>
    <div><dt>${esc(L("创建时间", "Created"))}</dt><dd>${esc(b80When(task.created_at))}</dd></div>
    <div><dt>${esc(L("开始时间", "Started"))}</dt><dd>${esc(b80When(task.started_at))}</dd></div>
    <div><dt>${esc(L("结束时间", "Finished"))}</dt><dd>${esc(b80When(task.finished_at))}</dd></div>
    <div class="wide"><dt>${esc(L("任务编号", "Task ID"))}</dt><dd><code>${esc(task.task_id || "—")}</code></dd></div>
    ${task.command === "library-installer.deploy-assets" && assetDigest(task.request_sha256) && /^[a-f0-9]{32}$/.test(task.correlation)
      ? `<div class="wide"><dt>${esc(L("部署请求编号", "Deployment request ID"))}</dt><dd><code>${esc(task.correlation)}</code></dd></div>` : ""}
  </dl>`;
}
function b80RenderTask(task) {
  const localSteps = b80Steps(task.steps, L("本根还没有记录到步骤", "No steps recorded in this root yet"));
  const remote = task.progress && typeof task.progress === "object" ? task.progress : null;
  const remoteSteps = remote ? b80Steps(remote.steps, L("远端尚未报告实际步骤", "The remote has not reported actual steps yet")) : "";
  const link = task.receipt_id
    ? `<button class="btn small primary" data-open-receipt="${esc(task.receipt_id)}">${esc(L("打开已封存回执", "Open sealed receipt"))}</button>`
    : (["queued", "running"].includes(task.state) ? `<button class="btn small" data-open-live-receipt="${esc("live:" + task.task_id)}">${esc(L("查看实时回执", "View live receipt"))}</button>` : `<span class="b80-muted">${esc(L("此任务没有关联的封存回执。", "No sealed receipt is linked to this task."))}</span>`);
  return `<div class="b80-detail-inner">
    ${b80TaskHeader(task)}
    ${b80TaskMeta(task)}
    ${task.error ? b80ErrorNote(task.error) : ""}
    ${b80LocalSyncHtml(task.result)}
    <section class="b80-subsection"><h4>${esc(L("实际进度", "Actual progress"))}</h4>${b80ProgressDetail(task.progress, task.steps, task.state)}</section>
    <section class="b80-subsection"><h4>${esc(L("本根调度步骤", "Local scheduling steps"))}</h4>${localSteps}</section>
    ${remote ? `<section class="b80-subsection"><h4>${esc(L("远端实际进度", "Remote actual progress"))}</h4>${b80ProgressDetail(remote, remote.steps, remote.state)}${remoteSteps}</section>` : ""}
    ${task.progress_error ? `<div class="b80-notice warn">${esc(L("暂时无法读取远端进度：", "Could not read remote progress: "))}${esc(b80FailureText(task.progress_error))}<details class="b80-technical"><summary>${esc(L("技术详情", "Technical details"))}</summary><code>${esc((task.progress_error && task.progress_error.message) || "")}</code></details></div>` : ""}
    <div class="b80-detail-actions">${link}</div>
    ${b80Technical(task)}
  </div>`;
}

function paintStatusProduct(status) {
  const brandVersion = document.querySelector(".brand strong .muted");
  const badge = $("#connection-state");
  if (status) {
    const version = status.product?.version || "1.0.2";
    if (brandVersion) brandVersion.textContent = version;
    if (badge) badge.title = L(`产品 ${version}`, `Product ${version}`);
    return;
  }
  if (brandVersion) brandVersion.textContent = "1.0.2";
  if (badge) badge.title = "";
}

function paintStatus(outcome) {
  const result = outcome || { kind: "idle" };
  const overviewLive = $("#overview-live");
  const overviewWarnings = $("#overview-warnings");
  const overviewCards = $("#overview-cards");
  if (result.kind === "success") {
    const status = result.status || {};
    const host = status.host || {};
    const counts = status.counts || {};
    if (overviewLive) overviewLive.textContent = host.state === "running"
      ? L(`本根正在运行 · 进程 ${host.pid ?? "—"} · 自 ${b80When(host.since)}`,
          `Root running · PID ${host.pid ?? "—"} · since ${b80When(host.since)}`)
      : L("本根宿主当前未运行；账户与数据仍保留在本机。", "The root host is not running; accounts and data remain on this machine.");
    const warnings = Array.isArray(status.warnings) ? status.warnings : [];
    if (overviewWarnings) {
      overviewWarnings.hidden = false;
      overviewWarnings.innerHTML = warnings.length
        ? warnings.map((warning) => {
            const warningLabels = {
              host_not_running: ["本地宿主当前未运行", "The local root host is not running"],
              build_unknown: ["产品构建信息尚不可读", "Build information is not readable yet"]
            };
            const pair = warningLabels[warning];
            return `<p>${esc(pair ? L(pair[0], pair[1]) : L("当前环境有需要留意的情况，请查看运行状态。", "Please check the root status for details."))}</p>`;
          }).join("")
        : "";
    }
    const cards = [
      ["accounts", "账户", "可在本根登录的账户", "Accounts", "Accounts that can sign in to this root"],
      ["libraries", "算子库", "已安装的算子库", "Operator libraries", "Installed operator libraries"],
      ["receipts", "回执", "已签存的操作凭据", "Receipts", "Signed operation receipts"],
      ["runs", "运行记录", "已登记的执行记录", "Runs", "Recorded executions"]
    ];
    if (overviewCards) overviewCards.innerHTML = cards.map(([key, label, hint, labelEn, hintEn]) =>
      `<div class="b80-card"><span>${esc(L(label, labelEn))}</span><strong>${esc(String(counts[key] ?? "—"))}</strong><small>${esc(L(hint, hintEn))}</small></div>`
    ).join("");
    setConnection(true, L("连接正常", "Connected"));
    paintStatusProduct(status);
    return;
  }
  if (result.kind === "error") {
    setConnection(false, L("连接中断", "Connection lost"));
    if (overviewLive) overviewLive.textContent = L("暂时无法读取本根状态。", "Could not read the root status right now.");
    if (overviewWarnings) {
      overviewWarnings.hidden = false;
      overviewWarnings.innerHTML = `<p>${esc(L("本地服务没有回应，请确认界面服务仍在运行。", "The local service did not respond; make sure the UI service is still running."))}</p>`;
    }
    if (overviewCards) overviewCards.innerHTML = "";
    paintStatusProduct(state.status);
    return;
  }
  const pill = $("#connection");
  if (pill) {
    pill.className = "pill";
    pill.textContent = L("正在连接…", "Connecting…");
  }
  if (overviewLive) overviewLive.textContent = L("正在读取本根状态…", "Reading root status…");
  if (overviewWarnings) {
    overviewWarnings.hidden = true;
    overviewWarnings.innerHTML = "";
  }
  if (overviewCards) overviewCards.innerHTML = "";
  paintStatusProduct(null);
}

async function refreshStatus() {
  const seq = ++state.statusSeq;
  try {
    const status = await api("/api/status");
    if (seq !== state.statusSeq) return;
    state.status = status;
    state.statusOutcome = { kind: "success", status };
    paintStatus(state.statusOutcome);
  } catch (error) {
    if (seq !== state.statusSeq) return;
    // A transient failure keeps the last successful product identity; the
    // outcome, not state.status, carries whether the last read succeeded.
    state.statusOutcome = { kind: "error", error };
    paintStatus(state.statusOutcome);
  }
}
function b80UpdateUpdatedTime(target, stamp) {
  const node = $(target);
  if (!node) return;
  const time = stamp ? stamp.toLocaleTimeString(currentLanguage() === "zh" ? "zh-CN" : "en-US", { hour12: false }) : "";
  node.textContent = stamp ? L(`更新于 ${time}`, `Updated ${time}`) : L("等待刷新", "Waiting for refresh");
}
function b80TaskRow(task) {
  const title = b80CommandLabel(task.command, b80KindLabel(task.kind));
  return `<tr data-task-id="${esc(task.task_id)}" tabindex="0" role="button" aria-label="${esc(L("查看任务：", "View task: "))}${esc(title)}">
    <td><strong>${esc(title)}</strong><span class="b80-row-target">${esc(task.account || L("未记录账户", "No account recorded"))}</span></td>
    <td>${b80Pill(task.state)}</td><td>${esc(b80When(task.created_at))}</td><td class="b80-chevron">›</td>
  </tr>`;
}
function resetHistoryView() {
  b80ReceiptView.seq += 1;
  b80ReceiptView.family = "all";
  b80ReceiptView.page = 1;
  b80ReceiptView.families = [];
  b80ReceiptView.familyCounts = {};
  b80ReceiptView.loading = false;
  b80TaskId = null;
  b80ReceiptId = null;
  b80Tasks = [];
  b80ReceiptItems = [];
  b80TaskBusy = false;
  b80TaskDetailSeq += 1;
  b80ReceiptRead = 0;
  b80DetailSeq += 1;
  b80LastTasksAt = null;
  b80LastReceiptsAt = null;
  b80RenderedDetail = "";
  b80RenderedReceipt = "";
  for (const selector of ["#task-rows", "#receipt-rows", "#overview-task-rows", "#overview-task-note",
      "#receipt-family-tabs", "#receipt-page-info", "#receipt-page-note", "#receipts-updated", "#tasks-updated"]) {
    const node = $(selector);
    if (node) { node.innerHTML = ""; node.textContent = ""; }
  }
  for (const selector of ["#task-detail", "#receipt-detail"]) {
    const detail = $(selector);
    if (detail) { detail.hidden = true; detail.innerHTML = ""; detail.textContent = ""; }
  }
  $("#receipt-page-prev").disabled = true;
  $("#receipt-page-next").disabled = true;
}

async function refreshTasks() {
  if (b80TaskBusy || !state.token) return;
  const epoch = state.sessionEpoch;
  b80TaskBusy = true;
  try {
    const document = await api("/api/tasks?limit=50");
    if (epoch !== state.sessionEpoch) return;
    b80Tasks = Array.isArray(document.tasks) ? document.tasks : [];
    b80LastTasksAt = new Date();
    b80RenderTaskLists();
  } catch (error) {
    if (epoch !== state.sessionEpoch) return;
    const tbody = $("#task-rows");
    if (tbody) tbody.innerHTML = `<tr class="b80-empty-row"><td colspan="4">${b80ErrorNote(error)}</td></tr>`;
  } finally {
    if (epoch === state.sessionEpoch) b80TaskBusy = false;
  }
}
function b80RenderTaskLists() {
    const tbody = $("#task-rows");
    if (tbody) tbody.innerHTML = b80Tasks.length
      ? b80Tasks.map(b80TaskRow).join("")
      : `<tr class="b80-empty-row"><td colspan="4">${b80Empty(L("当前账户可见范围内还没有任务。普通账户只显示自己的任务；本根所有者/管理员可见全部账户的记录。提交构建、资产部署或运行后，这里会出现真实进度。", "No tasks in the current account-visible scope. Ordinary accounts see only their own tasks; root owners/admins see records for all accounts. Real progress will appear here after you submit a build, asset deployment, or run."))}</td></tr>`;
    const recent = $("#overview-task-rows");
    if (recent) recent.innerHTML = b80Tasks.length
      ? b80Tasks.slice(0, 5).map(b80TaskRow).join("")
      : `<tr class="b80-empty-row"><td colspan="4">${b80Empty(L("还没有任务记录", "No task records yet"))}</td></tr>`;
    const summary = $("#overview-task-note");
    const recentCount = Math.min(5, b80Tasks.length);
    if (summary) summary.textContent = b80Tasks.length ? L(`最近 ${recentCount} 条任务（当前账户可见范围：本人任务；本根所有者/管理员为全部账户）。`, `Latest ${recentCount} task${recentCount === 1 ? "" : "s"} (visible scope: your own tasks; root owners/admins see all accounts).`) : "";
    b80UpdateUpdatedTime("#tasks-updated", b80LastTasksAt);
    if (b80TaskId) {
      const current = b80Tasks.find((task) => task.task_id === b80TaskId);
      if (current) {
        const output = b80RenderTask(current);
        b80SetTaskDetail(output);
      }
    }
}
function b80SetTaskDetail(html) {
  if (html === b80RenderedDetail) return;
  b80RenderedDetail = html;
  $("#task-detail").innerHTML = html;
}
async function showTask(taskId) {
  b80TaskId = taskId;
  b80RenderedDetail = "";
  const seq = ++b80TaskDetailSeq;
  $("#task-detail").hidden = false;
  $("#task-detail").innerHTML = `<div class="b80-loading"><span class="b80-spinner" aria-hidden="true"></span>${esc(L("正在读取任务与最新步骤…", "Loading the task and latest steps…"))}</div>`;
  try {
    const document = await api(`/api/tasks/${encodeURIComponent(taskId)}`);
    if (seq !== b80TaskDetailSeq) return;
    const task = document.task;
    if (!task) throw Object.assign(new Error("task missing"), { code: "task_unknown" });
    const index = b80Tasks.findIndex((item) => item.task_id === task.task_id);
    if (index >= 0) b80Tasks[index] = task;
    b80SetTaskDetail(b80RenderTask(task));
  } catch (error) {
    if (seq !== b80TaskDetailSeq) return;
    $("#task-detail").innerHTML = b80ErrorNote(error);
  }
}
function b80ReceiptRow(item) {
  const isLive = item.live && ["queued", "running"].includes(item.state);
  const title = b80CommandLabel(item.command, L("回执", "Receipt"));
  return `<tr data-receipt-id="${esc(item.receipt_id)}" tabindex="0" role="button" aria-label="${esc(L("查看回执：", "View receipt: "))}${esc(title)}">
    <td><strong>${esc(title)}</strong><span class="b80-row-target">${esc(b80ReceiptPartyLine(item))}</span></td>
    <td>${b80Pill(item.state || "unknown")}${isLive ? `<span class="b80-live-mark">${esc(L("实时", "Live"))}</span>` : ""}</td>
    <td>${esc(b80When(item.started_at || item.created_at))}</td><td class="b80-chevron">›</td>
  </tr>`;
}
async function refreshReceipts() {
  if (!state.token) return;
  const view = b80ReceiptView;
  const seq = ++view.seq;
  const detail = b80DetailSeq;
  view.loading = true;
  // Task rows are the live progress surface. Refresh them before the slower
  // receipt-list join, then reconcile again after the join completes.
  await refreshTasks().catch(() => {});
  if (seq !== view.seq) return;
  try {
    const suffix = view.family === "all" ? "" : `&family=${encodeURIComponent(view.family)}`;
    const document = await api(`/api/receipts?limit=500${suffix}`);
    if (seq !== view.seq) return;
    b80ReceiptItems = Array.isArray(document.items) ? document.items : [];
    b80LastReceiptsAt = new Date();
    if (view.family === "all") {
      view.familyCounts = b80ReceiptFamilyCounts(b80ReceiptItems);
      view.families = Object.keys(view.familyCounts).sort((a, b) => a.localeCompare(b));
    } else {
      view.familyCounts = view.familyCounts || {};
      view.familyCounts[view.family] = b80ReceiptItems.length;
      if (!view.families.includes(view.family)) view.families.push(view.family);
    }
    b80ReceiptsRender();
    b80UpdateUpdatedTime("#receipts-updated", b80LastReceiptsAt);
    await refreshTasks();
    if (seq !== view.seq) return;
    // A click during list loading has already started its own detail read.
    if (detail !== b80DetailSeq || b80ReceiptRead) return;
    if (b80ReceiptId) await b80RefreshOpenReceipt();
  } catch (error) {
    if (seq !== view.seq) return;
    const tbody = $("#receipt-rows");
    if (tbody) tbody.innerHTML = `<tr class="b80-empty-row"><td colspan="4">${b80ErrorNote(error)}</td></tr>`;
    const info = $("#receipt-page-info");
    if (info) info.textContent = L("读取失败", "Failed to load");
    const note = $("#receipt-page-note");
    if (note) note.textContent = L("回执列表读取失败；请稍后点击“刷新记录”重试。", "Could not load the receipt list. Use Refresh records to retry.");
  } finally {
    if (seq === view.seq) view.loading = false;
  }
}
function b80RenderReceipt(receipt) {
  const isLive = Boolean(receipt.live) || String(receipt.receipt_id || "").startsWith("live:");
  const task = receipt.task && typeof receipt.task === "object" ? receipt.task : null;
  const taskProgress = task && task.progress && typeof task.progress === "object" ? task.progress : null;
  const progress = receipt.progress || taskProgress || null;
  const steps = task && Array.isArray(task.steps) ? task.steps : (Array.isArray(receipt.steps) ? receipt.steps : (progress && Array.isArray(progress.steps) ? progress.steps : []));
  const remoteSteps = taskProgress ? b80Steps(taskProgress.steps, L("远端尚未报告实际步骤", "The remote has not reported actual steps yet")) : "";
  const title = b80CommandLabel(receipt.command, task ? b80KindLabel(task.kind, "Receipt") : L("回执", "Receipt"));
  const executorAccount = b80ReceiptExecutorName(receipt);
  const logicalOwner = b80ReceiptOwnerName(receipt) || (task && b80ReceiptOwnerName(task)) || "";
  // A remote command's local transport receipt is sealed against the local
  // shell, while the submitter's task knows the actual remote root it drove.
  const rawTarget = (task && task.target) || receipt.target || "local";
  const target = rawTarget === "local" ? L("本根", "This root") : L(`远端根「${rawTarget}」`, `Remote root “${rawTarget}”`);
  const state = task?.state || receipt.state || "unknown";
  const active = isLive && ["queued", "running"].includes(state);
  const caption = active ? L("实时回执", "Live receipt") : isLive ? L("任务记录", "Task record") : L("已封存回执", "Sealed receipt");
  let note;
  if (!isLive) note = L("这条回执已在本根封存，以下为已保存的执行记录。", "This receipt is sealed in this root. The saved execution record is shown below.");
  else if (state === "queued") note = L("任务已受理，正在排队。", "Accepted and queued.");
  else if (state === "running") note = L("任务正在执行，进度会自动刷新。", "The task is running. Progress will refresh automatically.");
  else note = L("尚无可确认的封存回执。下方是任务记录。", "No sealed receipt is confirmed. The task record is shown below.");
  const error = receipt.error || (task && task.error);
  const result = receipt.result || (task && task.result);
  return `<div class="b80-detail-inner">
    <div class="b80-item-head"><div><span class="b80-eyebrow">${esc(caption)}</span><strong>${esc(title)}</strong></div>${b80Pill(state)}</div>
    <div class="b80-notice ${active ? "live" : isLive ? "warn" : "good"}">${active ? '<span class="b80-live-dot" aria-hidden="true"></span>' : ""}${esc(note)}</div>
    <dl class="b80-meta">
      <div><dt>${esc(L("归属账户（发起者）", "Logical owner (initiator)"))}</dt><dd>${esc(logicalOwner || executorAccount || "—")}</dd></div>
      ${logicalOwner && executorAccount && logicalOwner !== executorAccount ? `<div><dt>${esc(L("执行账户", "Executor account"))}</dt><dd>${esc(executorAccount)}</dd></div>` : ""}
      <div><dt>${esc(L("执行目标", "Target"))}</dt><dd>${esc(target)}</dd></div>
      <div><dt>${esc(L("开始时间", "Started"))}</dt><dd>${esc(b80When(receipt.started_at || (task && task.started_at)))}</dd></div>
      <div><dt>${esc(isLive ? L("最近更新", "Last updated") : L("封存时间", "Sealed at"))}</dt><dd>${esc(b80When(receipt.finished_at || receipt.created_at || (task && task.finished_at)))}</dd></div>
      <div class="wide"><dt>${esc(L("回执编号", "Receipt ID"))}</dt><dd><code>${esc(receipt.receipt_id || "—")}</code></dd></div>
      ${receipt.task_id ? `<div class="wide"><dt>${esc(L("对应任务", "Related task"))}</dt><dd><code>${esc(receipt.task_id)}</code></dd></div>` : ""}
    </dl>
    ${error ? b80ErrorNote(error) : ""}
    ${b80ProgressDetail(progress, steps, state)}
    <section class="b80-subsection"><h4>${esc(L("实际执行步骤", "Actual execution steps"))}</h4>${b80Steps(steps, active ? L("正在等待第一条真实步骤记录", "Waiting for the first real step record") : L("这条回执没有记录可展示的步骤", "This receipt has no recorded steps to display"))}</section>
    ${taskProgress ? `<section class="b80-subsection"><h4>${esc(L("远端实际进度", "Remote actual progress"))}</h4>${b80ProgressDetail(taskProgress, taskProgress.steps, taskProgress.state)}${remoteSteps}</section>` : ""}
    ${task && task.progress_error ? `<div class="b80-notice warn">${esc(L("暂时无法读取远端进度：", "Could not read remote progress: "))}${esc(b80FailureText(task.progress_error))}<details class="b80-technical"><summary>${esc(L("技术详情", "Technical details"))}</summary><code>${esc((task.progress_error && task.progress_error.message) || "")}</code></details></div>` : ""}
    ${result && typeof result === "object" ? `<section class="b80-subsection"><h4>${esc(L("执行结果摘要", "Execution result summary"))}</h4><div class="b80-result">${b80ResultSummary(result)}</div></section>` : ""}
    ${b80LocalSyncHtml(result)}
    <section class="b80-subsection"><h4>${esc(L("命令日志", "Command log"))}</h4><div id="b80-receipt-console">${b80Empty(L("正在读取命令日志…", "Loading command log…"))}</div></section>
    ${receipt.task && receipt.task_id ? `<a class="b80-link" href="#/receipts" data-open-task="${esc(receipt.task_id)}">${esc(L("从任务视角查看这条记录 →", "View this record as a task →"))}</a>` : ""}
    ${b80Technical(receipt)}
  </div>`;
}
const b80ResultKeyZh = {
  bytes: "字节数", capsule_id: "胶囊标识", console_path: "命令日志路径", type: "类型", kind: "类型",
  module: "模块", path: "路径", status: "状态", state: "状态", step_count: "步骤数",
  run_id: "运行记录编号", receipt_id: "回执编号", task_id: "任务编号", account: "账户",
  action: "操作", schema: "数据结构", exit_code: "退出码", expires_at: "到期时间",
  key_id: "密钥编号", target: "执行目标", library: "算子库", version: "版本", digest: "摘要",
  uploaded: "已上传", added: "已添加", removed: "已移除", count: "数量", id: "编号"
};
const b80ResultValueZh = {
  build: "构建", capsule: "胶囊", run: "运行", asset: "资产", local: "本根", remote: "远端",
  succeeded: "已完成", success: "成功", failed: "失败", cancelled: "已取消",
  mcp_key_issued: "已签发 MCP 令牌", mcp_key_revoked: "已撤销 MCP 令牌",
  queued: "排队中", running: "运行中", pending: "待处理", passed: "通过", skipped: "已跳过",
  completed: "已完成", interrupted: "已中断", unknown: "未知"
};
function b80ResultSummary(result) {
  const entries = Object.entries(result).filter(([, value]) => value === null || ["string", "number", "boolean"].includes(typeof value));
  if (!entries.length) return `<p class="b80-muted">${esc(L("执行已完成；此操作没有可直接展示的结果字段，技术数据中保留了完整结果。", "Execution completed; this operation has no directly displayable result fields. The full result is retained in Technical data."))}</p>`;
  const zh = currentLanguage() === "zh";
  return `<dl class="b80-result-grid">${entries.slice(0, 10).map(([key, value]) => {
    const label = zh ? (b80ResultKeyZh[key] || "结果字段") : key;
    const raw = String(value);
    // Translate known execution states/actions, but never erase real identifiers
    // or user data merely because they happen to look like snake_case words.
    const shown = zh ? (Object.prototype.hasOwnProperty.call(b80ResultValueZh, raw) ? b80ResultValueZh[raw] : raw) : raw;
    return `<div><dt>${esc(label)}</dt><dd>${esc(shown)}</dd></div>`;
  }).join("")}</dl>`;
}
async function b80RefreshOpenReceipt() {
  if (!b80ReceiptId) return;
  const wanted = b80ReceiptId;
  const seq = ++b80DetailSeq;
  b80ReceiptRead = seq;
  try {
    const document = await api(`/api/receipts/${encodeURIComponent(wanted)}`);
    if (seq !== b80DetailSeq || b80ReceiptId !== wanted) return;
    $("#receipt-read-error")?.remove();
    b80SetReceiptDetail(b80RenderReceipt(document));
    const consoleNode = $("#b80-receipt-console");
    if (!consoleNode) return;
    const running = document.live && document.state === "running";
    const queued = document.live && document.state === "queued";
    try {
      const log = await api(`/api/receipts/${encodeURIComponent(wanted)}/console`);
      if (seq !== b80DetailSeq || b80ReceiptId !== wanted) return;
      const text = String(log.text || "");
      consoleNode.innerHTML = text ? `<pre class="b80-console">${esc(text)}</pre>${log.truncated ? `<p class="b80-muted">${esc(L("日志较长，仅显示已保存的部分。", "The log is long; only the saved portion is shown."))}</p>` : ""}` : b80Empty(queued
        ? L("任务正在排队，暂无命令输出。", "The task is queued. No command output yet.")
        : running
        ? (document.task && document.task.progress_error ? L("远端进度暂时无法读取，稍后会自动重试。", "Remote progress is temporarily unavailable; this will retry automatically.") : L("任务仍在执行，目前尚未收到命令输出；日志会自动刷新。", "The task is still running and no command output has been received yet; the log refreshes automatically."))
        : L("这条回执没有保存命令输出。", "This receipt has no saved command output."));
    } catch (logError) {
      if (seq !== b80DetailSeq || b80ReceiptId !== wanted) return;
      consoleNode.innerHTML = logError.status === 404 ? b80Empty(L("这条回执没有保存命令输出。", "This receipt has no saved command output.")) : b80ErrorNote(logError);
    }
  } catch (error) {
    if (seq !== b80DetailSeq || b80ReceiptId !== wanted) return;
    if (error.status === 404) b80ReceiptId = null;
    const panel = $("#receipt-detail");
    if (!b80ReceiptId || !b80RenderedReceipt) {
      panel.innerHTML = b80ErrorNote(error);
    } else {
      $("#receipt-read-error")?.remove();
      panel.insertAdjacentHTML("afterbegin", `<div id="receipt-read-error">${b80ErrorNote(error)}</div>`);
    }
  } finally {
    if (b80ReceiptRead === seq) b80ReceiptRead = 0;
  }
}
function b80ClearReceiptDetail() {
  b80ReceiptRead = 0;
  b80ReceiptId = null;
  b80RenderedReceipt = "";
  // Invalidate a slow receipt or console read that started for the old row.
  b80DetailSeq += 1;
  const detail = $("#receipt-detail");
  if (detail) { detail.hidden = true; detail.innerHTML = ""; }
}
function b80InvalidateReceiptListForPaging() {
  // A list response started before the user changed page must not restore the
  // old slice or its counts. The stale request's finally block is ignored too;
  // clearing loading allows a later automatic or manual refresh to proceed.
  b80ReceiptView.seq += 1;
  b80ReceiptView.loading = false;
  b80ClearReceiptDetail();
}
function b80SetReceiptDetail(html) {
  if (html === b80RenderedReceipt) return;
  b80RenderedReceipt = html;
  $("#receipt-detail").innerHTML = html;
}
async function showReceipt(receiptId) {
  if (b80ReceiptRead && b80ReceiptId === receiptId) return;
  b80ReceiptId = receiptId;
  b80RenderedReceipt = "";
  $("#receipt-detail").hidden = false;
  $("#receipt-detail").innerHTML = `<div class="b80-loading"><span class="b80-spinner" aria-hidden="true"></span>${esc(L("正在读取回执、步骤和日志…", "Loading the receipt, steps and log…"))}</div>`;
  await b80RefreshOpenReceipt();
  if (b80ReceiptId !== receiptId) return;
  // Loading and rendering happen inside the receipt panel; bring the actual
  // rendered panel into view rather than the button that opened it.
  const detail = $("#receipt-detail");
  if (detail && !detail.hidden) detail.scrollIntoView({ behavior: "smooth", block: "start" });
}
function b80OpenTaskFromElement(element) {
  const id = element.dataset && (element.dataset.taskId || element.dataset.openTask);
  if (!id) return;
  if (location.hash !== "#/receipts") location.hash = "#/receipts";
  showTask(id);
  $("#task-detail").scrollIntoView({ behavior: "smooth", block: "nearest" });
}
document.addEventListener("click", (event) => {
  const target = event.target.closest ? event.target.closest("button, a") : null;
  if (!target) return;
  if (target.dataset.openReceipt) { showReceipt(target.dataset.openReceipt); }
  else if (target.dataset.openLiveReceipt) { showReceipt(target.dataset.openLiveReceipt); }
  else if (target.dataset.openTask) { event.preventDefault(); b80OpenTaskFromElement(target); }
  else if (target.dataset.openCapsule) { const capsuleId = target.dataset.openCapsule; if (location.hash !== "#/capsules") location.hash = "#/capsules"; verifyCapsule(capsuleId); }
});
document.addEventListener("keydown", (event) => {
  if (event.key !== "Enter" && event.key !== " ") return;
  const row = event.target.closest ? event.target.closest("tr[data-task-id],tr[data-receipt-id]") : null;
  if (!row) return;
  if (event.target !== row) return;
  event.preventDefault();
  if (row.dataset.taskId) b80OpenTaskFromElement(row);
  else if (row.dataset.receiptId) showReceipt(row.dataset.receiptId);
});
function b80BindEvents() {
  const refresh = $("#receipts-refresh");
  if (refresh && !refresh.dataset.b80Bound) { refresh.dataset.b80Bound = "1"; refresh.addEventListener("click", () => refreshReceipts()); }
  const taskRows = $("#task-rows");
  if (taskRows && !taskRows.dataset.b80Bound) { taskRows.dataset.b80Bound = "1"; taskRows.addEventListener("click", (event) => { const row = event.target.closest("tr[data-task-id]"); if (row) b80OpenTaskFromElement(row); }); }
  const receiptRows = $("#receipt-rows");
  if (receiptRows && !receiptRows.dataset.b80Bound) { receiptRows.dataset.b80Bound = "1"; receiptRows.addEventListener("click", (event) => { const row = event.target.closest("tr[data-receipt-id]"); if (row) showReceipt(row.dataset.receiptId); }); }
  const overviewRows = $("#overview-task-rows");
  if (overviewRows && !overviewRows.dataset.b80Bound) { overviewRows.dataset.b80Bound = "1"; overviewRows.addEventListener("click", (event) => { const row = event.target.closest("tr[data-task-id]"); if (row) b80OpenTaskFromElement(row); }); }
  const title = document.querySelector("#advanced .receipts-command-card h2, #advanced h2 + .receipts-tools");
  document.querySelectorAll(".receipts-command-card h2").forEach((h) => { if (/已签发的回执|Issued receipts/i.test(h.textContent)) h.textContent = "回执记录"; });
  document.querySelectorAll(".tasks-command-card h2").forEach((h) => { if (/任务|Tasks/i.test(h.textContent)) h.textContent = "任务与实时步骤"; });
  document.querySelectorAll("[data-page-title]").forEach((n) => {});
}
b80BindEvents();

/* build80 — visible operator-facing copy.  Keep identifiers in <code>, never in sentences. */
Object.assign(I18N_ZH, {"1. Extract from this root's operator libraries and deploy here": "1. 从本根已安装的算子库提取资产计划", "Only operator libraries installed in this root are listed. Extracting saves the plan and deploys it to this root immediately.": "这里只列出本根已安装的算子库。任何已登录账户都可以提取并保存资产计划；提取不会自动部署。", "Operator library": "算子库", "Extract and deploy to this root": "从算子库提取资产计划", "2. Extract from this root's capsules and deploy here": "2. 从本根的胶囊提取资产计划", "Capsule": "胶囊", "3. Saved asset plans by root": "3. 按根查看已保存的资产计划", "Plan": "计划", "No saved plan": "没有已保存的计划", "No capsule available": "没有可用的胶囊", "No graph": "没有可用的图", "No library": "没有可用的算子库", "Load / edit": "载入 / 编辑", "Delete plan": "删除计划", "Fetched files and resource status": "已获取文件与资源状态", "No operator library installed.": "尚未安装算子库。", "No saved graphs yet.": "还没有保存的图。", "No capsules installed yet.": "还没有胶囊。", "No active tokens yet.": "还没有有效的令牌。", "No MCP tokens yet.": "还没有 MCP 令牌。", "No matching operators.": "没有匹配的算子。", "Select an operator to inspect its inputs, outputs and parameters.": "选择一个算子查看其输入、输出与参数。", "No audit records yet.": "还没有审计记录。", "No pending module actions.": "没有待处理的模块操作。", "No modules discovered.": "未发现模块。", "No remote profiles.": "还没有远端配置。", "No installed operator libraries.": "还没有已安装的算子库。", "No saved graph.": "没有已保存的图。", "No revision available.": "没有可用的修订。", "No tasks yet.": "还没有任务。", "No receipts yet.": "还没有回执。", "No records.": "没有记录。", "Refresh": "刷新", "Refresh status": "刷新状态", "Refresh catalog": "刷新目录", "Refresh records": "刷新记录", "Refresh plans": "刷新计划", "Refresh tokens": "刷新令牌", "Refresh libraries": "刷新算子库", "Refresh remotes": "刷新远端", "Refresh capsules": "刷新胶囊", "Refresh accounts": "刷新账户", "Graph": "图", "None": "无", "Uninstall": "卸载", "Install": "安装", "Loading…": "加载中…", "Loading...": "加载中…", "Save plan": "保存计划", "Search": "搜索", "Search…": "搜索…", "Actions": "操作", "Arguments": "参数", "Parameters": "参数", "Inputs": "输入", "Outputs": "输出", "Details": "详情", "Description": "说明", "Name": "名称", "Version": "版本", "Protocol": "协议", "State": "状态", "Status": "状态", "Type": "类型", "Owner": "账户", "Account": "账户", "Role": "角色", "Created": "创建时间", "Updated": "更新时间", "Expires": "到期时间", "Operations": "操作", "Resource": "资源", "Resources": "资源", "Dependencies": "依赖", "Source": "来源", "Target": "目标", "Path": "路径", "Link": "链接", "Download": "下载", "Edit": "编辑", "Save": "保存", "Close": "关闭", "Cancel": "取消", "Submit": "提交", "Confirm": "确认", "Delete": "删除", "Revoke": "撤销", "Enabled": "已启用", "Disabled": "已禁用", "Active": "有效", "Revoked": "已撤销", "Expired": "已过期", "Permanent": "永久有效", "Unknown": "未知", "Admin": "管理员", "Administrator": "管理员", "Agent": "操作员", "Owner admin": "根所有者（管理员）", "Member": "普通账户", "Graphs": "图", "Assets": "资产", "Receipts": "回执", "Remotes": "远端", "Libraries": "算子库", "Operators": "算子", "Modules": "模块", "Commands": "命令", "Root": "根", "Overview": "总览", "Canvas": "画布", "Capsules": "胶囊", "MCP tokens": "MCP 令牌", "MCP Token": "MCP 令牌", "Personal data": "个人资料", "Preferences": "偏好设置", "Theme": "主题", "Language": "语言", "Light": "浅色", "Dark": "深色", "System": "跟随系统", "Sign out": "退出登录", "Profile": "我的", "GRAPH": "图", "CAPSULE": "胶囊", "LIBRARY-INSTALLER": "算子库安装器", "READER": "读取器", "ui": "界面", "installer": "安装器"});
Object.assign(COMMAND_VERB_ZH, {
  login: "登录", logout: "退出登录", profile: "查看个人资料",
  audit: "查看审计", gc: "回收空间", mode: "查看运行模式",
  "shared-mount": "查看共享挂载", targets: "查看目标", tls: "查看安全连接",
  add: "添加", "build-capsule": "构建胶囊", "deploy-assets": "部署资产",
  "deploy-plan": "部署计划", inventory: "清点", remove: "移除", use: "选用",
  show: "查看", wait: "等待", put: "暂存", ls: "列出", readers: "列出读取器",
  pages: "查看页面", describe: "查看说明", version: "查看版本",
  resolve: "解析", verify: "校验", status: "查看状态", save: "保存",
  open: "打开", search: "搜索", journal: "查看日志", resume: "继续",
  cancel: "取消", export: "导出", import: "导入", build: "构建",
  "fetch-status": "查看下载进度", "verify-assets": "校验资产",
  "fetch-assets": "下载资产", install: "安装", uninstall: "卸载",
  list: "列出", create: "创建", delete: "删除", disable: "禁用", enable: "启用",
  reset: "重置密码", unlock: "解锁", password: "修改密码", recover: "恢复",
  bootstrap: "引导", issue: "签发", revoke: "撤销", run: "运行", serve: "启动服务",
  backup: "备份", restore: "恢复", update: "更新", stop: "停止", start: "启动",
  service: "服务", connect: "连接"
});
Object.assign(I18N_ZH, {"Saved graphs visible to this account on this root": "本根当前账户可见的已保存图", "Reader": "读取器", "Reader.": "读取器。", "No capsule": "没有可用的胶囊", "No capsule available": "没有可用的胶囊", "No saved plan": "没有已保存的计划", "No graph": "没有可用的图", "No library installed": "尚未安装算子库", "No library": "没有可用的算子库"});
/* Structured root summary: never present the root status as an undifferentiated JSON blob. */
function renderRootStatus(data) {
  const labels = {
    version:["版本", "Version"], build:["构建", "Build"], mode:["运行模式", "Run mode"], root:["根目录", "Root directory"],
    data_root:["数据目录", "Data directory"], secrets_root:["密钥目录", "Secrets directory"],
    account_count:["可登录账户", "Sign-in accounts"], accounts:["账户", "Accounts"], hosts:["宿主", "Hosts"],
    module_count:["模块数量", "Module count"], modules:["模块", "Modules"], module_source:["模块来源", "Module source"],
    pending_modules:["待安装模块", "Pending modules"], mailbox_backlog:["待处理信箱", "Mailbox backlog"],
    mailbox_pending:["待领取任务", "Mailbox claims"], host_running:["本地宿主运行中", "Local host running"],
    protocol:["协议", "Protocol"], schema:["数据格式", "Schema"], identity:["根标识", "Root identity"],
    public:["公开访问", "Public access"], remote:["远端执行", "Remote execution"]
  };
  const values = {
    loopback:["本机回环（仅本机访问）", "Loopback (this machine only)"], public:["公开访问", "Public access"],
    local:["本根", "This root"], running:["正在运行", "Running"], stopped:["未运行", "Stopped"]
  };
  const rows = Object.entries(data && typeof data === "object" && !Array.isArray(data) ? data : {}).map(([key, value]) => {
    const pair = labels[key];
    const label = pair ? L(pair[0], pair[1]) : key;
    const raw = value !== null && typeof value === "object" ? JSON.stringify(value) : String(value);
    const v = values[raw];
    const readable = typeof value === "boolean" ? (value ? L("是", "Yes") : L("否", "No")) : (v ? L(v[0], v[1]) : raw);
    return `<div><dt>${esc(label)}</dt><dd>${esc(readable)}</dd></div>`;
  });
  $("#root-status").innerHTML = rows.length ? `<dl class="b80-root-summary">${rows.join("")}</dl>` : `<p class="b80-muted">${esc(L("根没有返回可展示的状态字段。", "The root returned no status fields to display."))}</p>`;
}

/* Dynamic API fragments bypass the first-pass translator.  Finish only known
 * UI labels after rendering; never rewrite command ids or technical details. */
(function polishDynamicChineseLabels(){
  const exact = {
    "Reader":"读取器", "Reader.":"读取器。", "No capsule":"没有可用的胶囊",
    "No capsule available":"没有可用的胶囊", "No saved plan":"没有已保存的计划",
    "No graph":"没有可用的图", "No library installed":"尚未安装算子库", "No library":"没有可用的算子库"
  };
  const tags = { graph:"图", capsule:"胶囊", "slot-installer":"槽位", "library-installer":"算子库" };
  function polish(root) {
    if (currentLanguage() !== "zh") return false;
    if (!root || !document.createTreeWalker) return;
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    let node, changed = false;
    while ((node = walker.nextNode())) {
      const value = node.nodeValue, key = value.trim();
      if (Object.prototype.hasOwnProperty.call(exact, key) && !node.parentElement?.closest("[data-no-i18n]")) {
        node.nodeValue = value.replace(key, exact[key]); changed = true;
      }
    }
    if (root.querySelectorAll) root.querySelectorAll(".module-tag").forEach(tag => {
      const key = (tag.textContent || "").trim();
      if (tags[key]) { tag.textContent = tags[key]; changed = true; }
    });
    return changed;
  }
  polish(document.body);
  new MutationObserver(() => polish(document.body)).observe(document.body, { childList:true, subtree:true });
})();
Object.assign(I18N_ZH, {"Manage accounts": "账户管理", "Current identity": "当前身份", "Manage your account, preferences, and MCP access in one place.": "在一个页面管理个人资料、偏好设置和 MCP 访问。", "Saved in this browser only.": "仅保存在此浏览器中。", "Issue a scoped token for an MCP client. Choose permanent access only when the client should keep working without re-issuing a key.": "为 MCP 客户端签发限定范围的令牌。仅在客户端需要长期免重签时选择永久有效。", "Expiry": "有效期", "7 days": "7 天", "30 days": "30 天", "90 days": "90 天", "1 year": "1 年", "Permanent (never)": "永久有效（永不过期）", "MCP service": "MCP 服务", "Use for MCP": "设为 MCP 服务令牌", "Select an active token in the list with": "在列表中选择有效令牌并点击", ". The built-in MCP endpoint then accepts that token (Bearer).": "。内置 MCP 端点随后接受该令牌（Bearer 认证）。", "Endpoint:": "端点：", "Disable MCP service": "停用 MCP 服务", "0 nodes": "0 个节点", "0 edges": "0 条连接"});
/* build91 local-only Studio — Chinese labels for the rewritten English-source copy. */
Object.assign(I18N_ZH, {"Install an operator library package (.whl) from a file path, or uninstall an installed version. Operator libraries are managed on this root only.": "从文件路径安装算子库包（.whl），或卸载已安装的版本。算子库只在本根管理。", "Pick a visible graph": "选择可见的图", "Build capsule on this root": "在本根构建胶囊", "Local capsules": "本根胶囊", "Run a capsule using the execution root and compute node you choose. The capsule is read from this root; the execution target is used only to run it.": "从本根读取胶囊，并运行在所选执行根与计算节点上；执行目标仅用于运行。", "Add and connect to another Operon root over a remote profile.": "通过远端配置添加并连接另一个 Operon 根。", "Add remote profile": "添加远端配置", "Add remote": "添加远端", "Remote root": "远端根路径", "Owner / executor": "所有者 / 执行端", "Owner / Executor": "所有者 / 执行端", "Steps": "步骤"});
/* build80 v3 — reuse existing English keys for service-provided labels. Curated
 * entries in I18N_EN win; filling only gaps keeps technical names stable. */
for (const [en, zh] of Object.entries(I18N_ZH)) {
  if (!Object.prototype.hasOwnProperty.call(I18N_EN, zh)) I18N_EN[zh] = en;
}
(function applyDeferredTranslations(){
  if (typeof applyLanguage === 'function') applyLanguage();
  if (typeof renderCatalog === 'function') renderCatalog();
})();

/* build88 — V2-49/V2-50 capsule controls (bound once at script end). */
(function bindCapsulePoolControls() {
  const search = $("#capsule-graph-search");
  const clearSearch = $("#capsule-graph-clear");
  if (search) search.addEventListener("input", () => { renderCapsuleGraphPicker(); });
  if (clearSearch) clearSearch.addEventListener("click", () => {
    if (search) { search.value = ""; search.focus(); }
    renderCapsuleGraphPicker();
  });
  const graphCandidates = $("#capsule-graph-candidates");
  if (graphCandidates) graphCandidates.addEventListener("click", (event) => {
    const button = event.target && event.target.closest ? event.target.closest("button[data-capsule-graph-choice]") : null;
    if (!button || !graphCandidates.contains(button)) return;
    chooseCapsuleGraph(button.dataset.capsuleGraphChoice);
  });
})();

/* build80 v2 — receipt family tabs and pager controls (one-time binding at script end). */
(function bindReceiptFamilyPager() {
  const tabs = $("#receipt-family-tabs");
  if (tabs) tabs.addEventListener("click", (event) => {
    const button = event.target && event.target.closest ? event.target.closest("button[data-receipt-family]") : null;
    if (!button) return;
    const family = button.dataset.receiptFamily || "all";
    if (family !== b80ReceiptView.family) b80ClearReceiptDetail();
    b80ReceiptView.family = family;
    b80ReceiptView.page = 1;
    refreshReceipts();
  });
  const prev = $("#receipt-page-prev");
  if (prev) prev.addEventListener("click", () => {
    if (b80ReceiptView.page > 1) { b80ReceiptView.page -= 1; b80InvalidateReceiptListForPaging(); b80ReceiptsRender(); }
  });
  const next = $("#receipt-page-next");
  if (next) next.addEventListener("click", () => {
    const pages = Math.max(1, Math.ceil((b80ReceiptItems || []).length / b80ReceiptView.pageSize));
    if (b80ReceiptView.page < pages) { b80ReceiptView.page += 1; b80InvalidateReceiptListForPaging(); b80ReceiptsRender(); }
  });
  const size = $("#receipt-page-size");
  if (size) size.addEventListener("change", () => {
    const value = Number(size.value) || 25;
    b80InvalidateReceiptListForPaging();
    b80ReceiptView.pageSize = value;
    b80ReceiptView.page = 1;
    b80ReceiptsRender();
  });
})();

(function bindCanvasGraphPoolControls() {
  const search = $("#canvas-saved-search");
  if (search) search.addEventListener("input", () => {
    canvasGraphPool.search = search.value || "";
    renderCanvasSavedGraphs();
  });
  const refresh = $("#canvas-saved-refresh");
  if (refresh) refresh.addEventListener("click", () => {
    refreshCanvasGraphPool().catch((error) => {
      const summary = $("#canvas-saved-summary");
      if (summary) summary.textContent = L(`读取已保存的图失败：${assetErrorText(error) || String((error && error.message) || "读取失败")}`, `Could not read saved graphs: ${assetErrorText(error) || String((error && error.message) || "read failed")}`);
    });
  });
  $("#canvas-revision-review").addEventListener("click", event => {
    if (!event.target.closest("[data-review-clear]")) return;
    resetRevisionReview();
    renderCanvasSavedGraphs();
  });
  $("#canvas-saved-pool").addEventListener("beforetoggle", event => {
    if (event.newState === "closed" && revisionReview.base) {
      resetRevisionReview();
      renderCanvasSavedGraphs();
    }
  });
  const body = $("#canvas-saved-rows");
  if (body) body.addEventListener("click", (event) => {
    if (!event.target || !event.target.closest) return;
    const base = event.target.closest("[data-canvas-graph-base]")?.dataset.canvasGraphBase;
    if (base) {
      resetRevisionReview(revisionReview.base === base ? "" : base);
      renderCanvasSavedGraphs();
      return;
    }
    const selected = event.target.closest("[data-canvas-graph-compare]")?.dataset.canvasGraphCompare;
    if (selected) return compareSavedRevisions(selected);
    const button = event.target.closest("button[data-canvas-graph-load]");
    if (!button) return;
    const loadId = button.getAttribute("data-canvas-graph-load");
    if (loadId) loadCanvasSavedGraph(loadId);
  });
})();

main().catch((error) => {
  $("#fatal").hidden = false;
  $("#fatal").textContent = `界面脚本出错：${error.message}`;
});
