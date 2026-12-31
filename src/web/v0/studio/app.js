/* OperonSI 1.1.1 shell: one authenticated command surface (v0 HTTP API). */
"use strict";

const state = {
  token: sessionStorage.getItem("operonsi.token") || "",
  account: null,
  preferences: null,
  mcpService: null,
  catalog: [],
  selected: null,
  graphs: [],
  capsules: [],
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
  assetMessages: new Map(),
  assetLibraryRead: null,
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
  routeEpoch: 0,
  accountOpSeq: 0,
  tokenOpSeq: 0,
  tokenGeneration: 0,
  // Structured, non-secret transient notices. They are rendered from the
  // current language instead of caching a translated string that goes stale.
  profileNotice: null,
  remoteNotice: null,
  listeners: null,
  remoteExpiryTimer: null,
  accountDetail: null,
  accountListError: null,
  tokenDetail: null,
  tokenListError: null,
  // The last root-status outcome is language-neutral render state. Keep it
  // separate from the last successful snapshot so a language switch can
  // repaint immediately without waiting for another /api/status round trip.
  status: null,
  statusOutcome: { kind: "idle" },
  statusSeq: 0,
  refreshingStatus: false,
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
  if (command.startsWith("canvas.")) return parseCanvasReply;
  if (["analysis.draft", "analysis.save", "analysis.show", "analysis.trace", "analysis.import-graph", "analysis.inspect-capsule"].includes(command) ||
      (command === "analysis.preview" && args.expanded)) return parseCanvasReply;
  return ["analysis.run", "analysis.result"].includes(command) ? parseAnalysisResult : undefined;
}

function studioPrefix() {
  // Studio may be served behind a reverse proxy at a path on the same origin.
  return new URL(".", location.href).pathname.replace(/\/$/, "");
}

async function api(path, options = {}, parse) {
  const headers = { "content-type": "application/json", ...(options.headers || {}) };
  if (state.token) headers.authorization = `Bearer ${state.token}`;
  const prefix = studioPrefix();
  if (!path.startsWith("/api/") || prefix.startsWith("//")) throw new Error("Invalid service path");
  const response = await fetch(prefix + path, { ...options, headers, redirect: "error" });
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
  return Boolean(state.token && state.account?.role === "admin");
}

function canManageTokens() {
  return Boolean(state.token && state.account?.username && hasCommand("mcp-token.list"));
}

function canAccessAdminPages() {
  return Boolean(state.account);
}

function hasCommand(id) {
  return Boolean(state.token && state.catalog.some(item => item.id === id));
}

function syncAccountNav() {
  $("#root-audit-panel").hidden = !hasCommand("root.audit");
  if (!canManageAccounts() || !hasCommand("library.apply")) sharedPackage.reset();
  else sharedPackage.render();
  $("#library-actions").hidden = !hasCommand("library-installer.uninstall");
  const owner = canManageAccounts();
  $("#menu-workspace").textContent = L("工作区", "Workspace");
  const menu = $("#menu-accounts");
  menu.hidden = !owner;
  $("#menu-update").hidden = !owner;
  menu.textContent = owner ? L("管理账户", "Manage accounts") : "";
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
  sharedPackage.reset();
  managedAssets.reset();
  if ($("#credential-dialog").open) $("#credential-cancel").click();
  resetAccountAuthorityView();
  state.tokenOpSeq += 1;
  state.tokenGeneration += 1;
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
  state.accounts = [];
  state.keys = [];
  state.profile = null;
  resetStudioRelease();
  state.profileNotice = null;
  state.remoteNotice = null;
  state.listeners = null;
  renderComputeService();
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
  state.targetsError = null;
  state.assetPlan = null;
  state.assetFiles = null;
  $("#page-assets").hidden = true;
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
  state.status = null;
  state.statusOutcome = { kind: "idle" };
  state.statusSeq += 1;
  state.refreshingStatus = false;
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
    "#root-status", "#library-status", "#asset-saved-status", "#asset-send-status",
    "#asset-upload-status", "#asset-file-status",
    "#asset-saved-count", "#asset-operator-count", "#asset-deps-count",
    "#asset-deps-meta", "#asset-deps-foot", "#asset-deps-empty",
    "#asset-res-count", "#asset-res-empty", "#asset-file-summary",
    "#asset-editor-title", "#asset-plan-edit-summary", "#asset-editor-kind",
    "#asset-editor-note", "#asset-editor-access", "#asset-dep-editor-title",
    "#asset-dep-editor-meta", "#asset-dep-editor-selector",
    "#asset-saved-summary", "#asset-saved-access-note",
    "#token-status",
  ]) {
    const node = $(selector);
    if (node) node.textContent = "";
  }
  for (const selector of [
    "#profile-current-password", "#profile-new-password",
    "#profile-new-password-repeat", "#login-password",
    "#token-name", "#library-file",
    "#asset-saved-id", "#asset-operator-filter", "#asset-dep-filter",
    "#asset-file-path",
    "#canvas-saved-search", "#capsule-graph-search", "#asset-upload-file",
    "#token-account", "#token-scope", "#token-expires",
  ]) {
    const node = $(selector);
    if (node) node.value = "";
  }
  $("#token-kind").value = "mcp";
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
  // Clear token controls until the new session has its own catalog.
  for (const selector of ["#token-issue-form", "#token-issue"]) {
    const node = $(selector);
    if (node) node.hidden = true;
  }
  const refreshTokens = $("#refresh-tokens");
  if (refreshTokens) refreshTokens.disabled = true;
  hideMcpClientConfig();
  refreshRootSelectors();
  toggleProfileMenu(false);
  $("#workspace-navigation").open = false;
  paintStatus(state.statusOutcome);
}

function showLogin() {
  workspaceView.reset();
  state.preferences = null;
  state.mcpService = null;
  resetSessionView();
  applyTheme();
  applyLanguage();
  $("#preferences-status").textContent = "";
  $("#start-page").replaceChildren();
  $("#personal-mcp-status").textContent = "";
  document.body.classList.remove("canvas-mode");
  $("#login-view").hidden = false;
  $("#app-view").hidden = true;
  $("#workspace-navigation").hidden = true;
  $("#whoami").title = $("#whoami").textContent = "";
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
  $("#workspace-navigation").hidden = false;
  $("#logout").hidden = false;
  const showProfileToggle = $("#profile-menu-toggle");
  if (showProfileToggle) showProfileToggle.hidden = false;
  $("#whoami").title = $("#whoami").textContent = state.account ? state.account.username : "";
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
    managedAssets.reset();
    resetHistoryView();
    state.tokenOpSeq += 1;
    state.tokenGeneration += 1;
    state.tokensLoadSeq += 1;
    state.profileLoadSeq += 1;
    resetAccountAuthorityView();
    state.catalog = [];
    state.token = session.token;
    state.account = session.account;
    sessionStorage.setItem("operonsi.token", session.token);
    await enterApp();
  } catch (error) {
    $("#login-error").textContent = `${b80ErrorBrief(error)}`;
  }
}

async function enterApp() {
  const epoch = state.sessionEpoch;
  const reply = await api("/api/preferences", {cache:"no-store"}).catch(() => null);
  if (epoch !== state.sessionEpoch) return;
  state.preferences = reply?.preferences || {theme:"auto", language:"zh", start_page:"canvas"};
  if (!location.hash || location.hash === "#/") {
    history.replaceState(null, "", "#/" + state.preferences.start_page);
  }
  applyTheme();
  applyLanguage();
  renderPreferenceOptions();
  $("#preferences-status").textContent = reply?.preferences ? "" :
    L("未能读取账户配置，暂用默认值。", "Account preferences could not be loaded. Using defaults.");
  // Navigation depends on this account's commands. Background reads must
  // never start a second visit after the user has opened a page or picker.
  const status = refreshStatus();
  await refreshCatalog();
  if (epoch !== state.sessionEpoch) return;
  showApp();
  paintStatus(state.statusOutcome);
  route();
  await Promise.all([status, $("#page-receipts").hidden && refreshReceipts()]);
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
  "analysis.files": ["列出本账户保存的 CSV 文件和目录", "List CSV files and folders saved by this account"],
  "analysis.inspect": ["核对已保存 CSV 的大小和摘要", "Check the size and digest of a saved CSV file"],
  "analysis.draft": ["新建待审阅计算图（不覆盖已有图）", "Draft a new graph for review without replacing an existing graph"],
  "analysis.save": ["校验并保存分析图修订", "Validate and save an analysis graph revision"],
  "analysis.export-graph": ["导出计算图，不含本地文件名和输入数据", "Export graph without local filenames or input data"],
  "analysis.import-graph": ["校验计算图，所有输入留待本地绑定", "Validate graph and leave inputs unbound"],
  "analysis.show": ["查看指定的分析图修订", "View a saved analysis graph revision"],
  "analysis.trace": ["对比两次运行的图、输入和结果变化", "Compare graphs, inputs and outputs across two runs"],
  "analysis.check": ["检查已保存的图、算子及资产声明，不读取原始输入", "Check the saved graph, operators and asset declarations without reading raw inputs"],
  "analysis.build-files": ["用图修订和已保存的文件构建胶囊", "Build a capsule from a graph revision and saved files"],
  "analysis.preview": ["在本地预览胶囊的输入和算子，不连接远端", "Preview capsule inputs and operators offline"],
  "analysis.run": ["在本根立即运行胶囊", "Run a capsule now on this root"],
  "analysis.submit": ["将胶囊加入本根的后台队列", "Queue a capsule for background execution on this root"],
  "analysis.jobs": ["查看本根任务队列和进度", "List jobs and progress on this root"],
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
};
const ARG_ZH = {
  expanded: "展开详情", local_only: "仅本机任务",
  user: "用户名", username: "用户名", name: "名称", role: "角色", account: "账户", version: "版本",
  file: "文件", path: "路径", scope: "权限范围", expires: "有效期", json: "JSON 输出", token: "令牌",
  ticket: "一次性票据", source: "来源", out: "输出目录", library: "算子库", graph: "图", capsule: "胶囊",
  mode: "模式", force: "强制", yes: "确认", silent: "静默", host: "主机", port: "端口", week: "周",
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
    .filter(command => !command.input_schema)
    .filter(({ id }) => !["analysis.inspect-capsule",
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

function serverCommandFile(id, name) {
  return name === "source_path" ? ({"analysis.import-graph":"graph", "analysis.inspect-capsule":"capsule",
    "analysis.import-capsule":"capsule", "analysis.compare":"record"})[id] : undefined;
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
    if (serverCommandFile(command.id, field.name)) {
      const kind = serverCommandFile(command.id, field.name);
      return `<span>${esc(field.name)} · ${serverImportFormats[kind].join(" / ")}</span>` + serverFileControl("arg-source-file");
    }
    if (field.type === "boolean") {
      return `${label}<input id="arg-${esc(field.name)}" type="checkbox"></label>`;
    }
    if (field.enum) {
      const options = field.enum.map((value) => `<option value="${esc(value)}">${esc(value)}</option>`).join("");
      return `${label}<select id="arg-${esc(field.name)}"><option value=""></option>${options}</select></label>`;
    }
    const jsonText = (["analysis.draft", "analysis.save", "analysis.export-graph"].includes(command.id) &&
      field.name === "graph");
    if (field.type === "object" || jsonText) {
      return `${label} · JSON<textarea id="arg-${esc(field.name)}" spellcheck="false"${jsonText ? " data-json-text" : ""}></textarea></label>`;
    }
    return `${label}<input id="arg-${esc(field.name)}"></label>`;
  }).join("") || `<p class="muted">${esc(L("该命令没有参数。", "This command takes no arguments."))}</p>`;
  const picker = $("#arg-source-file");
  if (picker) {
    const kind = command.args.map(field => serverCommandFile(command.id, field.name)).find(Boolean);
    picker.onclick = () => chooseServerImport(picker, kind, file => {
      picker.value = file.path;
      syncServerFile(picker);
    }, picker.value);
  }
}

async function runCommand(event) {
  event.preventDefault();
  const command = state.selected;
  if (!command) return;
  const output = $("#command-result");
  const epoch = state.sessionEpoch;
  const picker = $("#arg-source-file");
  const sourcePath = picker?.value;
  if (picker?.dataset.busy) return;
  const current = () => epoch === state.sessionEpoch && command === state.selected &&
    picker === $("#arg-source-file") && sourcePath === picker?.value;
  const args = {};
  if (picker) picker.dataset.busy = "true";
  output.textContent = "running…";
  try {
    if (picker && !sourcePath) throw new Error(L("请选择服务器文件。","Choose a server file."));
    for (const field of command.args) {
      if (serverCommandFile(command.id, field.name)) continue;
      const value = fieldValue(field);
      if (value !== undefined && value !== "") args[field.name] = value;
    }
    if (!current()) return;
    const document = await commandWithTicket(command.id, args, sourcePath);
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

async function runQuery(command, args = {}, sourcePath) {
  const document = await api("/api/execute", {
    method: "POST",
    body: JSON.stringify({ command, args, source_path:sourcePath }),
  }, resultParser(command, args));
  if (!document.ok) {
    const error = new Error((document.error && document.error.message) || "command failed");
    error.code = (document.error && document.error.code) || "command_failed";
    if (document.error?.detail) error.detail = document.error.detail;
    throw error;
  }
  return document.result || {};
}

// Selectable implementations come from the same catalog as the canvas.
// See docs/protocol/operator-library.md and docs/protocol/operator.md.
const OPERATOR_PAGE_SIZE = 40;
const catalogDefaults = () => ({source: "installed", page: 0});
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

function catalogPage(view, rows, size) {
  const pages = Math.max(1, Math.ceil(rows.length / size));
  const page = view.page = Math.max(0, Math.min(view.page, pages - 1));
  return {pages, page, visible: rows.slice(page * size, (page + 1) * size)};
}

function catalogSearch(value) {
  const words = value.trim().toLowerCase().split(/\s+/).filter(Boolean);
  return text => words.every(word => text.includes(word));
}

function elementBinding({dataset}) {
  return {library_id: dataset.library, library_version: dataset.version, operator_id: dataset.operator};
}

const TABLE_RELEASE = "1.4.2";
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
  if (role !== "invalid" && operatorUnsupported(catalog, op)) return "build";
  // The CSV summaries still have the declared reader role for graph validation.
  return role === "reader" && groupingOperator(op) ? null : role;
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

function catalogSource(prefix, catalog, view, redraw) {
  const box = $("#" + prefix + "-sources"), search = $("#" + prefix + "-search");
  const counts = {reader:0, compute:0, writer:0, build:0, invalid:0, historical:0};
  for (const op of catalog?.operators || []) {
    if (view.version && libraryLabel(op) !== view.version) continue;
    const group = installedGroup(catalog, op);
    if (group) counts[group]++;
  }
  if (!catalog || (["build","invalid","historical"].includes(view.source) && !counts[view.source])) {
    Object.assign(view, catalogDefaults());
  }
  box.hidden = !catalog;
  const name = view.source === "reader" ? L("搜索读取器","Search readers") :
    view.source === "writer" ? L("搜索写出器","Search writers") : L("搜索算子","Search operators");
  if (prefix === "operator") $("#operator-search-label").textContent = name;
  search.setAttribute("aria-label", name);
  search.placeholder = prefix === "canvas" ? name :
    L("名称、说明、端口或参数", "Name, description, port or parameter");
  if (!catalog) {
    box.onclick = null;
    box.replaceChildren();
    return;
  }
  const choices = [["reader", L("读取器","Readers")], ["compute", L("算子","Operators")],
    ["writer", L("写出器","Writers")]];
  const action = (key, label) => `<button type="button" class="ghost" data-source="${key}"
    aria-pressed="${view.source === key}">${label}</button>`;
  const notices = [
    ["build", L(`仅打包 ${counts.build} · 当前根不可运行`, `Build only · ${counts.build} cannot run here`)],
    ["historical", L(`缺少验证证据 ${counts.historical} · 仅供查阅`, `No evidence · ${counts.historical} view only`)],
    ["invalid", L(`端口不兼容 ${counts.invalid} · 仅供查看`, `Incompatible ports · ${counts.invalid} view only`)],
  ];
  box.innerHTML = `<div class="catalog-choices">${choices.map(([id, label]) =>
    action(id, `${label} <strong>${counts[id]}</strong>`)).join("")}</div>` +
    notices.filter(([id]) => counts[id]).map(([id, label]) =>
      `<div class="catalog-actions">${action(id, label)}</div>`).join("");
  box.onclick = event => {
    const key = event.target.closest("button[data-source]")?.dataset.source;
    if (!key) return;
    view.source = key === view.source ? "installed" : key;
    view.page = 0;
    redraw();
    box.querySelector(`button[data-source="${key}"]`)?.focus({preventScroll:true});
  };
}

function renderOperatorList() {
  const {catalog, notice, version, selected} = operatorView;
  const list = $("#operator-list"), status = $("#operator-status"), picker = $("#operator-version");
  catalogSource("operator", catalog, operatorView, renderOperatorList);
  const all = catalog?.operators || [];
  const versions = [...new Set(all.map(libraryLabel))];
  picker.replaceChildren(new Option(L("全部库版本", "All library versions"), ""), ...versions.map(v => new Option(v, v)));
  picker.value = version;
  picker.disabled = !all.length;
  const matches = operatorSearch($("#operator-search").value, all);
  const matched = all.filter(op => inCatalogGroup(catalog, operatorView, op) &&
    (!version || libraryLabel(op) === version) &&
    matches(op, operatorDescription(catalog, op)));
  const {page, pages, visible} = catalogPage(operatorView, matched, OPERATOR_PAGE_SIZE);
  if (selected && !visible.includes(selected.row)) operatorView.selected = null;
  renderOperatorDetail();
  list.innerHTML = visible.map(op => `
    <li data-operator="${esc(op.operator_id)}" data-library="${esc(op.library_id)}" data-version="${esc(op.library_version)}" title="${esc(bindingLabel(op))}" role="button" tabindex="0">
      ${operatorIconHtml({id: op.operator_id})}
      <span class="id" data-no-i18n>${esc(op.operator_id)}</span>
      <span class="muted">${esc(operatorDescription(catalog, op)?.[currentLanguage()])}
        <small class="form-counts">${formLabel(op)}</small></span>
      <span class="badge">${esc([libraryLabel(op), operatorScope(catalog, op)].filter(Boolean).join(" · "))}</span>
    </li>`).join("");
  if (all.length && !matched.length) {
    list.innerHTML = `<li class="muted">${L("没有匹配的算子，请调整搜索词或版本。",
      "No matching operators. Try another search or version.")}</li>`;
  }
  status.hidden = !notice && !catalog;
  status.textContent = notice ? L(...notice) : !catalog ? "" :
    L(`共 ${all.length} 个算子，匹配 ${matched.length} 个`, `${matched.length} of ${all.length} operators`);
  if (catalog?.ambiguous_operators?.length) status.textContent += " · " + operatorConflict(catalog);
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

function runTargetLabel() {
  return [location.origin + studioPrefix(), state.account?.username].filter(Boolean).join(" · ");
}

function localInputLabel() {
  return L("不打包原始数据。仅当前账户能在本根运行，其他账户收到后只能查看。","Omit raw data. Only this account on this root can run the capsule. Other recipients can inspect it.");
}

function localInputNotice() {
  return L("仅限原根和原账户运行。请保留图修订和原文件，内容变化后需重新打包。", "Requires the original root and account. Keep the graph revision and original files. Rebuild after any change.");
}

function localBindingUnavailable() {
  return L("此胶囊未打包原始数据，当前仅可查看。请向发送者索取带数据的胶囊，或导入图后绑定自己的文件并重新打包。", "Read only here. Ask for a capsule with embedded data, or import the graph, bind your own files and rebuild.");
}

function archiveLevel() {
  return `<label class="compression-level">${L("胶囊压缩等级","Capsule compression")}
    <select id="canvas-compression" autocomplete="off">${Array.from({length:10}, (_,level) =>
      `<option value="${level}" ${level === 6 ? "selected" : ""}>${level}${level === 0 ? L(" · 不压缩"," · Store") :
        level === 6 ? L(" · 默认"," · Default") : level === 9 ? L(" · 最高"," · Maximum") : ""}</option>`).join("")}
    </select></label>`;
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
  const selected = state.capsules.find(row => row.capsule_id === $("#run-capsule").value);
  const available = hasCommand("analysis.submit");
  $("#run-capsule-start").disabled = runCapsuleInFlight || capsulePage.building || state.capsuleGraphLoading ||
    !available || !selected || selected.run_supported === false;
  $("#run-personal-capsule").disabled = !available || canvasState.busy;
  $("#run-personal-capsule").textContent = L("从个人工作区打开 .opcapsule", "Open .opcapsule from my workspace");
  const note = $("#run-hint");
  note.hidden = false;
  note.textContent = !available ? L("当前账户没有提交权限。","Submission is unavailable for this account.")
    : !selected ? L("可选择已打包的胶囊，或从个人工作区打开 .opcapsule 文件。", "Choose a saved capsule or open an .opcapsule file in your workspace.")
    : selected.run_supported === false ? (selected.local_only ? localBindingUnavailable() : executionUnavailable())
    : selected.local_only ? localInputNotice()
    : L("任务在当前根运行。断开连接后可凭回执查看进度和结果。", "Runs continue on this root after disconnect. Reopen the receipt to check progress and results.");
}

function refreshRootSelectors() {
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
    state.rootTargets = Array.isArray(document.targets) ? document.targets.filter(row => row.local) : [];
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
  let outcome;
  try {
    outcome = await run(command, args);
  } catch (error) {
    if (error.code !== "ticket_required") throw error;
    outcome = {ok:false, error};
  }
  if (!outcome.ok && outcome.error && outcome.error.code === "ticket_required") {
    if (epoch !== state.sessionEpoch) throw new Error("Session changed");
    const who = state.account ? `${state.account.username} (${accountRoleLabel(String(state.account.role || "").toLowerCase())})` : "";
    const purpose = command;
    let detail = L(`请输入 ${who} 的密码以确认执行 ${command}。`,
      `Enter the password for ${who} to confirm ${command}.`);
    if (command.startsWith("account.") && args.name) {
      detail = [args.name, args.role, args.created_at, detail].filter(Boolean).join(" · ");
    }
    if (command === "account.set-storage") detail = args.name + " · " +
      (args.storage_bytes || L("不限","Unlimited")) + " B · " +
      (args.upload_bytes_per_second || L("不限","Unlimited")) + " ↑ B/s · " +
      (args.download_bytes_per_second || L("不限","Unlimited")) + " ↓ B/s\n" +
      L("每月 ","Monthly ") + (args.monthly_upload_bytes || L("不限","Unlimited")) + " ↑ B · " +
      (args.monthly_download_bytes || L("不限","Unlimited")) + " ↓ B\n" + detail;
    const ticket = await requestTicket(purpose, detail);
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

async function commandWithTicket(command, args, sourcePath) {
  return withTicket(command, args, (id, fields, ticket) => executeCommand(id, fields, ticket, undefined, sourcePath));
}

function renderComputeService() {
  const row = state.listeners?.studio;
  $("#compute-service").hidden = !state.token;
  for (const id of ["studio", "mcp"]) {
    const host = row?.host.includes(":") ? "[" + row.host + "]" : row?.host;
    const address = id === "mcp" ? studioMcpUrl() : row ? studioUrl(row) : location.origin + studioPrefix();
    $(`#${id}-listener`).hidden = !state.token;
    $(`#${id}-bind`).textContent = row && state.token
      ? `${L("监听", "Listening")} · ${row.scheme.toUpperCase()} ${host}:${row.port}` : "";
    $(`#${id}-url`).textContent = state.token ? address : "";
    $(`#${id}-copy`).textContent = L("复制地址", "Copy address");
  }
}

function renderLocations() {
  renderComputeService();
  const local = localRootRow();
  for (const selector of ["#workspace-identity", "#remote-workspace"]) {
    const el = $(selector);
    el.hidden = !local && !state.targetsError;
    el.textContent = local ? [L("当前工作区", "Current workspace"), local.root_id || "—", local.account].join(" · ")
      : state.targetsError ? L("无法读取当前工作区。", "Could not read the current workspace.") : "";
  }
  $("#remote-rows").textContent = L("Studio、CLI 和 HTTP API 共用一个服务地址。请在个人资料中为程序或智能体签发密钥。",
    "Studio, CLI and HTTP API use the same service URL. Issue personal keys in Profile for programs and agents.");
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

// Server paths stay in the current account. See docs/protocol/{graph,capsule}.md.
function serverInputControl(port) {
  return `<div class="reader-port" data-reader-port="${esc(port)}" data-no-i18n>
    <label class="field">
      <span>${port && port !== "text" ? esc(port) + " · " : ""}${L("文件路径","File path")}</span>
      <strong data-reader-format></strong>
      <input type="text" data-server-path spellcheck="false" autocomplete="off">
    </label>
    <button type="button" data-server-input aria-haspopup="dialog">${L("选择文件","Choose file")}</button>
    <small class="error-text" data-path-error role="alert" hidden></small>
  </div>`;
}

const serverAbsolute = path => typeof path === "string" && (path.startsWith("~/") || path.startsWith("@root/"));
const inputAddress = path => serverAbsolute(path) ? path : "~/data/" + path;
function personalMail() {
  const epoch = state.sessionEpoch, dialog = document.createElement("dialog");
  dialog.className = "canvas-review-dialog personal-mail";
  dialog.setAttribute("data-no-i18n","");
  dialog.setAttribute("aria-labelledby","personal-mail-title");
  dialog.innerHTML = '<header><h2 id="personal-mail-title"></h2><button data-close class="ghost"></button></header>' +
    '<div class="mail-layout"><nav class="mail-menu"></nav><aside class="mail-index"></aside>' +
    '<section class="mail-detail"></section></div><p role="status" aria-live="polite"></p>';
  const q = sel=>dialog.querySelector(sel), main=q("section"), status=q("[role=status]"), index=q(".mail-index");
  index.setAttribute("aria-label",L("邮件列表","Messages"));
  q(".mail-menu").setAttribute("aria-label",L("邮件夹","Mailboxes"));
  let offset = 0, selected = null, dirty = false;
  const canLeave = () => !dirty || confirm(L("放弃还没有保存的邮件？","Discard the unsaved message?"));
  function view(mode) {
    dirty = false;
    dialog.dataset.view = mode;
    main.replaceChildren();
    main.scrollTop = 0;
    for (const b of q(".mail-menu").children) b.setAttribute("aria-pressed",String(b.dataset.mailAction === main.dataset.folder));
  }
  const icons = {
    compose:"M13 5H5a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8M10 14l1-4 8-8 3 3-8 8-4 1Z",
    inbox:"M3 12l3-8h12l3 8v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-6Zm0 0h5l2 3h4l2-3h5",
    sent:"M3 10 21 3l-7 18-3-8-8-3Zm8 3L21 3",
    drafts:"M5 4a1 1 0 0 1 1-1h9l4 4v13a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1Zm4 6h6m-6 4h6m-6 4h4",
    notifications:"M4 17h16l-2-4V9A6 6 0 0 0 6 9v4l-2 4Zm6 3a2.5 2.5 0 0 0 4 0",
    trash:"M3 6h18M9 3h6M6 6l1 15h10l1-15M10 10v7m4-7v7",
    settings:"M3 7h5m4 0h9M3 17h10m4 0h4M8 7a2 2 0 1 1 4 0 2 2 0 0 1-4 0m5 10a2 2 0 1 1 4 0 2 2 0 0 1-4 0",
  };
  const folders = {inbox:L("收件箱","Inbox"),sent:L("已发送","Sent"),drafts:L("草稿","Drafts"),
    notifications:L("通知","Notifications"),trash:L("回收站","Trash")};
  const valid = ()=>epoch === state.sessionEpoch && dialog.open;
  let loading = false;
  async function run(action) {
    if (loading || !valid()) return;
    status.textContent = "";
    loading = true;
    dialog.setAttribute("aria-busy","true");
    try { await action(); }
    catch (err) {
      if (valid() && err.status === 401) return signOutLocal();
      if (valid()) status.textContent = b80ErrorBrief(err);
    }
    finally { loading = false; dialog.removeAttribute("aria-busy"); }
  }
  function el(parent,tag,text="",cls="") {
    const node = document.createElement(tag);
    node.textContent = text;
    node.className = cls;
    parent.append(node);
    return node;
  }
  function btn(parent,key,text,fn,primary=false) {
    const button = el(parent,"button",text,primary ? "" : "ghost");
    button.type = "button";
    button.dataset.mailAction = key;
    if (parent === q(".mail-menu")) {
      const svg = document.createElementNS("http://www.w3.org/2000/svg","svg");
      svg.setAttribute("viewBox","0 0 24 24");
      svg.setAttribute("aria-hidden","true");
      const path = document.createElementNS(svg.namespaceURI,"path");
      path.setAttribute("d",icons[key]);
      svg.append(path);
      button.prepend(svg);
    }
    button.onclick = ()=>run(async()=>{
      if (parent === q(".mail-menu") && !canLeave()) return;
      await fn();
    });
    return button;
  }
  function field(parent,tag,key,label) {
    const node = el(el(parent,"label",label),tag);
    node.name = key;
    node.autocomplete = "off";
    return node;
  }
  const warn = a=>!a.some(name=>name.toLowerCase().endsWith(".opcapsule")) ||
    confirm(L("胶囊可能含有私人数据和算子源码。仅引用本地数据的胶囊无法在其他账户运行。确认发送？",
              "Capsules may contain private data and operator source code. Other accounts cannot run capsules with local references. Send?"));
  function showList() {
    view("list");
    el(main,"div",index.querySelector(".mail-row") ? L("选择一封邮件","Select a message") :
      L("这里还没有邮件","No messages here"),"mail-placeholder");
    if (selected?.isConnected) selected.focus({preventScroll:true});
  }
  async function list(folder,start=0) {
    const result = await runQuery("mail.list",{folder,offset:start});
    if (!valid()) return;
    if (start && !result.messages.length) return list(folder,Math.max(0,start-50));
    offset = start;
    selected = null;
    index.replaceChildren();
    index.scrollTop = 0;
    main.dataset.folder = folder;
    const heading = el(index,"h3",folders[folder]);
    el(heading,"span",String(result.total));
    if (!result.total) el(index,"p",L("暂无邮件","No messages"));
    for (const msg of result.messages) {
      const row = el(index,"div","","mail-row");
      const peer = ["drafts","sent"].includes(folder) ? "→ " + msg.to : msg.sender;
      el(row,"strong",peer);
      const timestamp = new Date(msg.date);
      const time = el(row,"time",timestamp.toLocaleDateString(undefined,{month:"numeric",day:"numeric"}) +
        " " + timestamp.toLocaleTimeString(undefined,{hour:"2-digit",minute:"2-digit"}));
      time.title = timestamp.toLocaleString();
      const subject = msg.subject || L("无主题","No subject");
      const open = btn(row,"open",subject,()=>read(folder,msg.message,open));
      open.setAttribute("aria-label",peer + " · " + subject);
      open.title = subject;
      if (msg.attachments.length) el(row,"small",L(msg.attachments.length + " 个附件",msg.attachments.length + " attached"));
    }
    const pager = el(index,"div","","row");
    if (offset) btn(pager,"prev",L("上一页","Previous"),()=>list(folder,offset-50));
    if (offset + result.messages.length < result.total) btn(pager,"next",L("下一页","Next"),()=>list(folder,offset+50));
    showList();
  }
  index.onkeydown = event => {
    const direction = {ArrowDown:1,ArrowUp:-1}[event.key];
    if (!direction || loading || event.target.dataset.mailAction !== "open") return;
    event.preventDefault();
    const buttons = Array.from(index.querySelectorAll("[data-mail-action=open]"));
    const next = buttons[buttons.indexOf(event.target)+direction];
    if (next) { next.focus(); next.click(); }
  };
  async function compose() {
    const {contacts} = await runQuery("mail.contacts");
    if (!valid()) return;
    main.dataset.folder = "compose";
    view("compose");
    el(main,"h3",L("新邮件","New message"));
    const to = field(main,"select","recipient",L("收件人","Recipient"));
    el(to,"option",L("选择站内账户","Select an account")).value = "";
    contacts.forEach((c,i)=>el(to,"option",c.username + (c.role === "admin" ? L(" · 管理员"," · Admin") : "")).value=String(i));
    const subject = field(main,"input","subject",L("主题","Subject"));
    const body = field(main,"textarea","body",L("正文","Message"));
    body.rows = 7;
    for (const control of [to,subject,body]) control.oninput = ()=>{ dirty = true; };
    to.focus();
    const parts = [], files = el(main,"div","","mail-files"), actions = el(main,"div","","row");
    function show() {
      dirty = true;
      files.replaceChildren();
      parts.forEach((name,i)=>btn(files,"remove",name + " ×",()=>{parts.splice(i,1); show();}));
    }
    btn(actions,"attach",L("添加附件","Attach"),async()=>{
      const path = await choosePersonalDestination("~/","",true);
      if (valid() && path && !parts.includes(path)) { parts.push(path); show(); }
    });
    for (const action of ["draft","send"]) {
      const send = action === "send";
      btn(actions,action,send ? L("发送","Send") : L("存为草稿","Save draft"),async()=>{
        if (!to.value) return to.focus();
        const recipient = contacts[Number(to.value)];
        if (send && !warn(parts)) return;
        await runQuery("mail."+action,{to:recipient.username,created_at:recipient.created_at,subject:subject.value,
          body:body.value,attachments:parts,...(send ? {confirm_private:true} : {})});
        if (valid()) {
          dirty = false;
          await list(send ? "sent" : "drafts");
          if (valid()) status.textContent = send ? L("邮件已发送","Message sent") : L("已存为草稿","Draft saved");
        }
      },send);
    }
  }
  async function read(folder,message,button) {
    const msg = await runQuery("mail.read",{folder,message});
    if (!valid()) return;
    if (selected) selected.removeAttribute("aria-current");
    selected = button;
    selected.setAttribute("aria-current","true");
    view("read");
    const back = btn(main,"back","‹ " + folders[folder],showList);
    if (matchMedia("(max-width: 760px)").matches) back.focus();
    el(main,"h3",msg.subject || L("无主题","No subject"));
    const source = {session:L("站内账户","Account"),api:"API",mcp:"MCP",cli:"CLI"};
    el(main,"small",msg.sender + " → " + msg.to + " · " + new Date(msg.date).toLocaleString() + " · " +
      (Object.hasOwn(source,msg.credential) ? source[msg.credential] : msg.credential));
    el(main,"pre",msg.body);
    msg.attachments.forEach((part,index)=>{
      const row = el(main,"div","","mail-part"), args = {message,index,sha256:part.sha256};
      el(row,"strong",part.name + " · " + assetBytes(part.bytes));
      const details = el(row,"details");
      el(details,"summary",L("校验值","Checksum"));
      el(details,"code","SHA-256  " + part.sha256);
      const actions = el(row,"div","","row");
      btn(actions,"save",L("存入个人工作区","Save in my workspace"),async()=>{
        const destination = /\.opcapsule$/i.test(part.name) ? "~/capsules/" :
          /\.opgraph$/i.test(part.name) ? "~/graphs/" : "~/data/";
        const path = await choosePersonalDestination(destination,part.name);
        if (!valid() || !path) return;
        const saved = await runQuery("mail.save",{...args,folder,path});
        if (valid()) status.textContent = saved.path;
      });
      if (folder === "inbox" && canManageAccounts() && /\.(whl|opcapsule)$/i.test(part.name)) {
        for (const decision of ["reject","accept"]) {
          const accept = decision === "accept";
          btn(actions,decision,accept ? L("采纳至共享区","Accept into shared workspace") : L("拒绝投稿","Reject submission"),async()=>{
            if (!confirm((accept ? L("已审核，确认仅将此快照放入共享区，安装需另行确认。","After review, copy this snapshot to shared storage. Installation is a separate step.") :
              L("确认拒绝这一投稿？","Reject this submission?")) + "\n" + part.name + "\n" + part.sha256)) return;
            const result = await runQuery("mail.review",{...args,decision});
            if (valid()) status.textContent = result.path || L("已拒绝，记录见通知。","Rejected. See notifications.");
          });
        }
      }
    });
    const actions = el(main,"div","","row");
    if (folder === "drafts") btn(actions,"submit",L("发送草稿","Send draft"),async()=>{
      if (!warn(msg.attachments.map(a=>a.name))) return;
      await runQuery("mail.submit",{message,confirm_private:true});
      if (valid()) await list("sent");
    },true);
    if (folder !== "trash") btn(actions,"discard",L("移入回收站","Move to trash"),async()=>{
      await runQuery("mail.trash",{folder,message});
      if (valid()) await list(folder,offset);
    });
    else btn(actions,"delete",L("永久删除","Delete permanently"),async()=>{
      if (!confirm(L("永久删除这封邮件及其附件？","Permanently delete this message and its attachments?"))) return;
      await runQuery("mail.delete",{message});
      if (valid()) await list(folder,offset);
    });
  }
  async function settings() {
    const s = await runQuery("mail.settings");
    if (!valid()) return;
    main.dataset.folder = "settings";
    view("settings");
    el(main,"h3",L("外部邮箱提醒","External notifications"));
    el(main,"p",L("外部提醒只显示发信人。邮件正文、主题和附件留在站内。","Only the sender is announced. Subjects, text and attachments stay here."));
    const statusLabel = code => ({
      available:L("可用","Available"), unavailable:L("不可用","Unavailable"),
      unconfigured:L("未配置","Not configured"), unverified:L("未验证","Unverified"),
      accepted:L("中继已接受","Accepted by relay"), rejected:L("中继拒绝","Rejected by relay"),
      deferred:L("暂缓","Deferred"), failed:L("发送失败","Delivery failed"),
      blocked:L("域名未获准","Domain blocked"), bounced:L("已退信","Bounced"),
    })[code] || "—";
    const fmt = stamp=>new Date(stamp*1000).toLocaleString(currentLanguage()==="zh" ? "zh-CN" : "en-US");
    const metrics = el(main,"dl","","mail-health");
    function metric(label,value,caption) {
      const group = el(metrics,"div");
      el(group,"dt",label);
      el(group,"dd",value);
      el(group,"small",caption || "—");
    }
    metric(L("发信服务","Mail service"),statusLabel(s.relay),
      s.checked ? L("检查于 ","Checked ") + fmt(s.checked) : L("暂无检查记录","No check yet"));
    metric(L("服务响应时间","Service response"),Number.isFinite(s.relay_ms) ? s.relay_ms+" ms" : "—",
      L("根与发信服务之间的往返时间","Round trip from root to relay"));
    metric(L("最近一次发送","Last send attempt"),statusLabel(s.delivery),s.attempted ? fmt(s.attempted) : "");
    if (s.relay==="unconfigured") el(main,"small",L(
      "此根尚未配置发信服务，暂时无法发送验证码和站外提醒。站内邮件仍可正常使用。",
      "This root has no mail service configured. Codes and external notifications are unavailable. Internal mail still works."));
    const details = el(main,"details","","mail-domains");
    el(details,"summary",L("支持的邮箱域名","Supported email domains")+" ("+s.domains.length+")");
    el(details,"small",L("内置名单按 @ 后的完整域名匹配。中继接受只说明发信服务接受了请求，无法确认到达或已读。",
      "The built-in list matches the full domain after @. Relay acceptance does not confirm delivery or reading."));
    const list = el(details,"ul");
    for (const domain of s.domains) {
      const item = el(list,"li",domain);
      el(item,"small",statusLabel(s.routes[domain]));
    }
    const supported = value=>s.domains.includes(value.slice(value.lastIndexOf("@")+1).toLowerCase());
    if (s.address) {
      el(main,"strong",s.address);
      if (!supported(s.address)) el(main,"small",L("此域名已不在名单内，请更换邮箱或取消绑定。",
        "This domain is no longer supported. Change or unlink the address."));
    }
    const address = field(main,"input","address",L("本人邮箱","My email"));
    address.type = "email";
    address.required = true;
    address.disabled = s.relay==="unconfigured";
    const bind = btn(main,"bind",L("发送验证码","Send verification code"),async()=>{
      if (!address.reportValidity()) return;
      if (!supported(address.value)) {
        details.open = true;
        status.textContent = L("请选择名单内的邮箱域名。","Choose an email domain from the list.");
        return;
      }
      await runQuery("mail.bind",{address:address.value});
      if (valid()) await settings();
    });
    bind.disabled = address.disabled;
    if (s.pending) {
      const code = field(main,"input","code",L("验证码 · ","Verification code · ") + s.pending);
      btn(main,"verify",L("验证并绑定","Verify and bind"),async()=>{
        await runQuery("mail.verify",{code:code.value});
        if (valid()) await settings();
      });
    }
    if (s.address || s.pending) btn(main,"unbind",L("取消绑定","Unbind"),async()=>{
      await runQuery("mail.unbind");
      if (valid()) await settings();
    });
  }
  q("h2").textContent = L("站内邮件","Mail");
  q("[data-close]").textContent = L("关闭","Close");
  q("[data-close]").onclick = ()=>{ if (canLeave()) dialog.close(); };
  dialog.oncancel = event=>{
    if (dialog.dataset.view === "read" && !loading) {
      event.preventDefault();
      status.textContent = "";
      showList();
    } else if (!canLeave()) event.preventDefault();
  };
  dialog.onclose = ()=>dialog.remove();
  const menu = q(".mail-menu");
  btn(menu,"compose",L("写信","Compose"),compose,true);
  for (const [key,label] of Object.entries(folders)) btn(menu,key,label,()=>list(key));
  btn(menu,"settings",L("提醒设置","Notifications settings"),settings);
  document.body.append(dialog);
  dialog.showModal();
  run(()=>list("inbox"));
}

function choosePersonalDestination(folder="~/data/", name="", source=false) {
  const epoch = state.sessionEpoch;
  const dialog = document.createElement("dialog");
  dialog.className = "canvas-review-dialog personal-picker";
  dialog.setAttribute("data-no-i18n","");
  dialog.innerHTML = '<header><h2></h2><button class="ghost" data-cancel></button></header>' +
    '<div class="canvas-review-content"><div class="row"><button class="ghost" data-up>↑</button><code></code></div>' +
    '<div class="asset-file-rows"></div><div class="row"><button class="ghost" data-prev>←</button>' +
    '<button class="ghost" data-next>→</button><input data-name autocomplete="off"><button data-accept></button></div><p role="status"></p></div>';
  const q = sel=>dialog.querySelector(sel);
  q("h2").textContent = source ? L("从个人工作区添加附件","Attach a personal file") :
    name ? L("保存到个人工作区","Save in my workspace") : L("选择个人目录","Choose a personal folder");
  q("[data-cancel]").textContent = L("取消","Cancel");
  q("[data-accept]").textContent = name ? L("保存","Save") : L("选择此目录","Use this folder");
  q("[data-accept]").hidden = source;
  q("input").value = name;
  q("input").hidden = !name;
  q("input").setAttribute("aria-label",L("文件名","File name"));
  let selection = null, version = 0, path = "";
  const done = value=>{ selection = value; dialog.close(); };
  const result = new Promise(resolve=>dialog.onclose=()=>{
    dialog.remove();
    resolve(epoch === state.sessionEpoch ? selection : null);
  });
  q("[data-cancel]").onclick = ()=>done(null);
  async function show(dir,offset=0) {
    const request = ++version;
    q("[data-accept]").disabled = true;
    q("p").textContent = "";
    q(".asset-file-rows").replaceChildren();
    try {
      const view = await api("/api/files?" + new URLSearchParams({personal:true,path:dir,offset}));
      if (!dialog.open || epoch !== state.sessionEpoch || request !== version) return;
      path = workspaceChild(view.path,"");
      q("code").textContent = path;
      q("[data-up]").disabled = !view.parent;
      q("[data-up]").onclick = ()=>show(view.parent);
      q("[data-prev]").hidden = !view.offset;
      q("[data-prev]").onclick = ()=>show(view.path, Math.max(0,offset-500));
      q("[data-next]").hidden = !view.truncated;
      q("[data-next]").onclick = ()=>show(view.path,offset + view.entries.length);
      for (const item of view.entries) {
        if (!item.is_dir && !source) continue;
        const btn = document.createElement("button");
        btn.className = "ghost";
        btn.textContent = item.name + (item.is_dir ? "/" : "");
        btn.onclick = ()=>item.is_dir ? show(item.path) : done(item.path);
        q(".asset-file-rows").append(btn);
      }
      q("[data-accept]").disabled = false;
    } catch (err) { q("p").textContent = b80ErrorBrief(err); }
  }
  q("[data-accept]").onclick = ()=>{
    const value = q("input").value.trim();
    if (name && (!value || /[\\\/]/.test(value) || [".",".."].includes(value))) {
      q("p").textContent = L("请输入文件名","Enter a file name");
      return;
    }
    done(path + (name ? value : ""));
  };
  document.body.append(dialog);
  dialog.showModal();
  show(folder);
  return result;
}

const workspaceChild = (path, name) => path.endsWith("/") ? path + name : path + "/" + name;

function fileTime(ms) {
  const el = document.createElement("time");
  const date = new Date(ms);
  if (!Number.isSafeInteger(ms) || Number.isNaN(date.valueOf())) {
    el.textContent = "—";
    return el;
  }
  const two = n => String(n).padStart(2,"0");
  el.dateTime = date.toISOString();
  el.textContent = [date.getFullYear(),two(date.getMonth()+1),two(date.getDate())].join("-") + " " +
    [date.getHours(),date.getMinutes(),date.getSeconds()].map(two).join(":");
  el.title = L("修改时间","Modified") + " · " + date.toString();
  return el;
}

function readerSelection(node, port) {
  const rule = canvasSpec(node)?.description?.reader_files?.[port];
  if (!rule) {
    // Legacy CSV consumers can still be opened from an existing graph.
    if (port === "csv" && groupingOperator(node.operator)) return {extensions:[".csv"]};
    return null;
  }
  const format = node.params?.format;
  const ext = rule.formats?.[String(format).toLowerCase()];
  return {rule, extensions:ext ? [ext] : rule.extensions, reader:{operator:operatorBinding(node.operator), port, format}};
}

function inputReaders(raw) {
  return canvasState.edges.filter(edge => edge.from === raw.key).map(edge => {
    const node = canvasState.nodes.find(row => row.key === edge.to);
    return node && readerSelection(node, edge.to_input);
  }).filter(Boolean);
}

function readerExtensions(selections) {
  return selections[0]?.extensions.filter(ext => selections.every(item => item.extensions.includes(ext))) || [];
}

function acceptsReaderFile(path, selections) {
  return !selections.length || readerExtensions(selections).some(ext => path.toLowerCase().endsWith(ext));
}

function readerFormatHint(selections) {
  const names = readerExtensions(selections).join(" / ");
  if (names) return L("仅限 " + names, "Only " + names);
  return selections.length ? L("端口没有共同的扩展名", "No common extension") :
    L("未声明允许的扩展名", "No allowed extensions declared");
}

async function inspectReaderPath(path, selections, expectedSize) {
  const readers = selections.map(item => item.reader).filter(Boolean);
  const file = readers.length ? await api("/api/files/inspect", {
    method:"POST", body:JSON.stringify({path, readers})
  }) : await runQuery("analysis.inspect", {path, graph_inputs:true});
  if (file.path !== path || !Number.isSafeInteger(file.bytes) || file.bytes <= 0 ||
      (expectedSize !== undefined && file.bytes !== expectedSize) ||
      typeof file.sha256 !== "string" || !/^[0-9a-f]{64}$/.test(file.sha256)) throw new Error("Invalid file metadata");
  return {path, bytes:file.bytes, sha256:file.sha256};
}

function readerPathError(error, selections) {
  return error?.code === "reader_format" ?
    L("文件与读取器不匹配。", "File does not match the reader. ") + readerFormatHint(selections) :
    L("无法读取文件，请检查路径和权限。", "Cannot read the file. Check its path and permissions.");
}

// Drafts never enter graph documents, file bindings or undo snapshots.
const pathDrafts = new WeakMap();
function bindReaderPath(host, node) {
  const port = host.dataset.readerPort;
  const raw = node.raw ? node : canvasPortInput(node, port);
  const file = raw?.inputRef.server;
  const rules = () => node.raw ? inputReaders(node) : [readerSelection(node, port)].filter(Boolean);
  const field = host.querySelector("[data-server-path]"), button = host.querySelector("[data-server-input]");
  const hint = host.querySelector("[data-reader-format]"), error = host.querySelector("[data-path-error]");
  const drafts = pathDrafts.get(node) || new Map();
  pathDrafts.set(node, drafts);
  const epoch = state.sessionEpoch;
  const active = () => epoch === state.sessionEpoch && canvasState.nodes.includes(node) && !canvasState.busy;
  const invalid = text => {
    error.textContent = text;
    error.hidden = !text;
    field.setCustomValidity(text);
    field.setAttribute("aria-invalid", String(!!text));
  };
  const update = () => {
    const selections = rules();
    hint.textContent = readerFormatHint(selections);
    button.disabled = field.disabled = !readerExtensions(selections).length;
    field.title = !drafts.has(port) && file ? "SHA-256 " + file.sha256 : "";
    const mismatch = field.value && !acceptsReaderFile(field.value, selections);
    invalid(mismatch ? hint.textContent : drafts.get(port)?.error || "");
  };
  const apply = selected => {
    if (!active()) return;
    drafts.delete(port);
    if (!node.raw) canvasReaderInput(node, port, selected);
    else {
      canvasPushHistory();
      canvasBindFile(node, selected);
      renderCanvas();
      renderCanvasInspector();
    }
  };
  const edit = () => {
    if (field.value === (file?.path || "")) drafts.delete(port);
    else drafts.set(port, {path:field.value});
    update();
    canvasSyncActions();
  };
  async function commit() {
    if (!active() || field.disabled) return;
    if (field.value !== (drafts.get(port)?.path ?? file?.path ?? "")) edit();
    const draft = drafts.get(port);
    if (!draft || draft.checking) return;
    if (!draft.path) return apply(null);
    const selections = rules();
    if (!acceptsReaderFile(draft.path, selections)) return update();
    const current = () => active() && drafts.get(port) === draft && JSON.stringify(rules()) === JSON.stringify(selections);
    draft.checking = true;
    try {
      const selected = await inspectReaderPath(draft.path, selections);
      if (current()) apply(selected);
    } catch (reason) {
      if (!current()) return;
      draft.error = readerPathError(reason, selections);
      if (host.isConnected) update();
      else if (canvasState.selected === node.key) renderCanvasInspector();
    } finally {
      draft.checking = false;
    }
  }
  field.value = drafts.get(port)?.path ?? file?.path ?? "";
  field.oninput = edit;
  field.onchange = commit;
  field.onkeydown = event => {
    if (event.isComposing) return;
    if (event.key === "Enter") {
      event.preventDefault();
      commit();
    } else if (event.key === "Escape") {
      field.value = file?.path || "";
      edit();
    }
  };
  field.ondrop = event => { event.preventDefault(); event.stopPropagation(); };
  field.onpaste = event => {
    const text = event.clipboardData?.getData("text/plain") || "";
    const path = field.value.slice(0,field.selectionStart) + text + field.value.slice(field.selectionEnd);
    if (event.clipboardData?.types.includes("Files") || /[\x00-\x1f\x7f]/.test(text) ||
        !acceptsReaderFile(path, rules())) {
      event.preventDefault();
      invalid(L("只能粘贴文件路径。", "Paste a file path only. ") + hint.textContent);
    }
  };
  button.onclick = () => {
    const draft = drafts.get(port);
    if (draft) drafts.set(port, {path: draft.path, error:draft.error});
    chooseServerInput(button, file, apply, rules());
  };
  update();
}

const serverImportFormats = {
  shared_capsule:[".opcapsule"], graph:[".opgraph"], capsule:[".opcapsule"], record:[".json"],
  library:[".whl"], studio:[".zip", ".tar.gz"], csv:[".csv"]
};

// Browse exchange files without importing them. See docs/protocol/graph.md and capsule.md.
function personalFiles(host, kind, select) {
  const graph = kind === "graph", root = graph ? "~/graphs" : "~/capsules";
  const extension = serverImportFormats[kind][0], epoch = state.sessionEpoch;
  host.inert = false;
  host.innerHTML = `<div class="file-heading"><strong></strong><code></code>
    <button type="button" class="ghost" data-parent hidden></button>
    <button type="button" class="ghost" data-order></button>
    <button type="button" class="ghost" data-refresh></button></div>
    <div class="personal-file-list"></div>
    <div class="file-note"><span class="small muted" role="status"></span>
      <button type="button" class="ghost" data-prev hidden></button>
      <button type="button" class="ghost" data-next hidden></button></div>`;
  const get = selector => host.querySelector(selector);
  const status = get("[role=status]"), list = get(".personal-file-list");
  const up = get("[data-parent]"), order = get("[data-order]");
  const back = get("[data-prev]"), next = get("[data-next]");
  const active = () => epoch === state.sessionEpoch && state.token && list.isConnected;
  get("strong").textContent = graph ? L("我的图文件","My graph files") : L("我的胶囊文件","My capsule files");
  up.textContent = L("上一级","Up");
  back.textContent = L("上一页","Previous");
  next.textContent = L("下一页","Next");
  get("[data-refresh]").textContent = L("刷新","Refresh");
  let folder = root, start = 0, count = 0, descending = true;
  async function perform(work) {
    if (!active() || host.inert) return;
    host.inert = true;
    status.classList.remove("error");
    try {
      await work();
    } catch (error) {
      if (!active()) return;
      if (error.status === 401) return signOutLocal();
      status.classList.add("error");
      status.textContent = error.code === "path_not_found" ? L("文件或文件夹已移动，请刷新。","This item moved. Refresh the folder.") :
        canvasGraphError(error);
    } finally {
      if (active()) host.inert = false;
    }
  }
  function load(path, offset = 0) {
    return perform(async () => {
      folder = path;
      start = offset;
      list.replaceChildren();
      get("code").textContent = folder + "/";
      up.hidden = folder === root;
      order.textContent = L("修改时间","Modified") + (descending ? " ↓" : " ↑");
      next.hidden = true;
      back.hidden = !offset;
      status.textContent = L("正在读取…","Loading…");
      const params = new URLSearchParams({kind, path, offset, sort:"modified", descending});
      const page = await api("/api/files?" + params, {cache:"no-store"});
      if (!active()) return;
      if (page.path !== path || !Array.isArray(page.entries)) throw new Error("Invalid directory");
      for (const item of page.entries) {
        if (item.managed || item.path !== workspaceChild(path,item.name) ||
            !item.name || /[\\/]/.test(item.name) || [".",".."].includes(item.name) ||
            (!item.is_dir && !item.name.toLowerCase().endsWith(extension))) continue;
        const button = document.createElement("button"), label = document.createElement("span");
        const action = document.createElement("small");
        button.type = "button";
        button.className = "ghost";
        button.dataset.personalPath = button.title = item.path;
        label.textContent = item.name + (item.is_dir ? "/" : "");
        action.textContent = item.is_dir ? L("进入","Browse") : graph ? L("打开草稿","Open draft") : L("核验","Verify");
        button.append(label,fileTime(item.modified_ms),action);
        button.onclick = () => item.is_dir ? load(item.path) : perform(() => select(item, active));
        list.append(button);
      }
      count = page.entries.length;
      next.hidden = !page.truncated || !count;
      status.textContent = !list.childElementCount ? L("此目录没有 ","No matching ") + extension + L(" 文件。"," files.") :
        graph ? L("打开后请绑定输入并保存修订。","Bind inputs and save a revision before building.") :
        L("核验后再确认导入，运行需另行提交。","Verify before import. Running requires a separate submission.");
    });
  }
  up.onclick = () => { if (folder !== root) load(folder.slice(0,folder.lastIndexOf("/"))); };
  order.onclick = () => { descending = !descending; load(folder); };
  get("[data-refresh]").onclick = () => load(folder);
  back.onclick = () => load(folder, Math.max(0,start - 500));
  next.onclick = () => load(folder,start + count);
  return load(root);
}

function showCapsuleFiles() {
  personalFiles($("#capsule-graph-files"), "graph", openPersonalGraph);
  personalFiles($("#capsule-files"), "capsule", file => openPersonalCapsule(file.path));
}

// Returning to the same page does not revive a request from an earlier visit.
async function enterCanvas() {
  const epoch = state.sessionEpoch;
  history.pushState(null, "", "#/canvas");
  route();
  const visit = state.routeEpoch;
  await canvasState.ready;
  return () => epoch === state.sessionEpoch && visit === state.routeEpoch && !$("#page-canvas").hidden;
}

async function openPersonalCapsule(path) {
  if (!state.token || canvasState.busy) return;
  const current = await enterCanvas();
  if (!current()) return;
  canvasRuns.browse(path);
  if (!path) $("#canvas-transfer-file")?.click();
}

async function openPersonalGraph(file, active) {
  const tab = canvasTabs.id(), page = $("#page-canvas").hidden ? $("#page-capsules") : $("#page-canvas");
  const visit = state.routeEpoch;
  const doc = await readPersonalGraph(file.path);
  if (!active() || visit !== state.routeEpoch || page.hidden || canvasTabs.id() !== tab) return;
  if ($("#page-canvas").hidden) {
    const current = await enterCanvas();
    if (!current()) return;
  }
  if (!active() || $("#page-canvas").hidden) return;
  const pool = $("#canvas-saved-pool");
  if (pool.matches(":popover-open")) pool.hidePopover();
  await canvasTabs.openFile(doc);
}

function chooseServerImport(origin, kind, select, path = "") {
  chooseServerInput(origin, path && serverAbsolute(path) ? {path} : null, select, [], kind);
}

function chooseServerInput(origin, current, select, selections = [], kind = "") {
  const extensions = kind ? serverImportFormats[kind] : readerExtensions(selections);
  const accepts = name => !kind || extensions.some(ext =>
    (kind === "library" ? name : name.toLowerCase()).endsWith(ext));
  if (selections.length && !extensions.length) {
    canvasStatus("各读取器格式不兼容，请从对应端口分别选择文件。", "These readers require different file formats. Choose a file at each port.");
    return;
  }
  const epoch = state.sessionEpoch;
  const dialog = document.createElement("dialog");
  dialog.id = "server-input-picker";
  if (kind) dialog.dataset.importKind = kind;
  dialog.className = "canvas-review-dialog";
  dialog.setAttribute("aria-labelledby", "server-input-title");
  dialog.setAttribute("data-no-i18n", "");
  dialog.innerHTML = `<header><h2 id="server-input-title">${kind ? L("选择文件","Choose file") + " · " + esc(location.host) : L("选择服务器输入文件","Select a server input")}</h2>
    <button type="button" class="ghost" data-dismiss>${L("取消","Cancel")}</button></header>
    <div class="canvas-review-content">
      <div class="ws-switch" data-workspaces hidden>
        <button type="button" class="ghost" data-own>${L("我的工作区","My workspace")}</button>
        <button type="button" class="ghost" data-shared>${L("根工作区","Root workspace")}</button>
      </div>
      <form class="asset-file-toolbar" data-navigate>
        <button type="button" class="ghost" data-parent>${L("上一级","Up")}</button>
        <input data-address aria-label="${L("服务器目录或文件路径","Server folder or file path")}" autocomplete="off" spellcheck="false">
        <button type="submit" class="ghost">${L("前往","Go")}</button>
        <button type="button" class="ghost" data-refresh>${L("刷新","Refresh")}</button>
      </form>
      <code data-folder></code>
      <p class="small muted">${kind ? esc(L("仅限 ", "Only ") + extensions.join(" / ") +
        L(" · 可输入完整文件路径", " · Enter a full file path or browse")) :
        esc(readerFormatHint(selections))}</p>
      <div class="asset-file-rows"></div>
      <div class="asset-file-toolbar">
        <button type="button" class="ghost" data-sort-time>${L("修改时间", "Modified")}</button>
        <button type="button" class="ghost" data-back hidden>${L("上一页","Previous")}</button>
        <button type="button" class="ghost" data-next hidden>${L("下一页","Next")}</button>
      </div>
    </div><footer><span role="status"></span></footer>`;
  const get = selector => dialog.querySelector(selector);
  const rows = get(".asset-file-rows"), note = get("[role=status]"), up = get("[data-parent]");
  const refresh = get("[data-refresh]"), address = get("[data-address]");
  const previous = get("[data-back]"), next = get("[data-next]");
  const timeSort = get("[data-sort-time]");
  let newest = null;
  const parent = path => path.slice(0, path.lastIndexOf("/") + 1).replace(/\/$/, "");
  const nativeParent = path => {
    const index = path.lastIndexOf("/");
    return path.slice(0, index === path.indexOf("/") ? index + 1 : index);
  };
  let upPath = "", offset = 0, count = 0, base = "", locked = false;
  const active = () => dialog.open && origin.isConnected && epoch === state.sessionEpoch;
  const close = () => dialog.close();
  get("[data-dismiss]").onclick = close;
  window.addEventListener("hashchange", close);
  dialog.onclose = () => {
    window.removeEventListener("hashchange", close);
    dialog.remove();
  };
  let folder = current ? (serverAbsolute(current.path) ? nativeParent(current.path) : parent(current.path)) : "";
  function busy(locked) {
    rows.inert = refresh.disabled = previous.disabled = next.disabled = timeSort.disabled = locked;
    get("[data-navigate]").inert = locked;
    up.disabled = locked || !upPath;
  }
  async function inspect(path, size) {
    if (!active() || locked) return;
    locked = true;
    busy(true);
    note.textContent = L("正在核验文件…", "Checking file…");
    try {
      const file = kind ? await api("/api/files/inspect", {
        method:"POST", body:JSON.stringify({kind, path})
      }) : await inspectReaderPath(path, selections, size);
      if (!active()) return;
      if (kind && (!serverAbsolute(file.path) || !accepts(file.path) || !Number.isSafeInteger(file.bytes) ||
          file.bytes <= 0 || (size !== undefined && size !== file.bytes))) throw new Error("File changed");
      close();
      select(file);
    } catch (error) {
      if (active()) note.textContent = kind && error.status === 413
        ? L("文件超过此格式的大小限制。", "File exceeds the limit for this format.") : readerPathError(error, selections);
    } finally {
      locked = false;
      if (active()) busy(false);
    }
  }
  async function browse(path, start = 0, direction = newest) {
    if (!active() || locked) return;
    locked = true;
    busy(true);
    note.textContent = L("正在读取目录…", "Reading directory…");
    try {
      const relative = !kind && !serverAbsolute(path) && (path || (current && !serverAbsolute(current.path)));
      if (relative && !base) base = (await api("/api/files", {cache:"no-store"})).input_dir;
      if (!active()) return;
      const absolute = relative ? (path ? workspaceChild(base, path) : base) : path;
      const params = new URLSearchParams({path: absolute, offset:String(start)});
      if (direction !== null) {
        params.set("sort", "modified");
        params.set("descending", String(direction));
      }
      if (!kind) params.set("personal","true");
      if (kind) params.set("kind", kind);
      else if (extensions.length) params.set("extensions", extensions.join(","));
      const data = await api("/api/files?" + params, {cache:"no-store"});
      if (!active()) return;
      if (!Array.isArray(data.entries) || typeof data.input_dir !== "string" || typeof data.path !== "string")
        throw new Error("Invalid directory");
      base = data.input_dir;
      get("[data-workspaces]").hidden = true;
      const prefix = workspaceChild(base, "");
      const local = !kind && (data.path === base || data.path.startsWith(prefix));
      const display = path => local ? path.slice(prefix.length).replaceAll("\\", "/") : path;
      const entries = document.createDocumentFragment();
      for (const item of data.entries) {
        const {path, bytes, is_dir:directory, name} = item;
        if (!directory && (!accepts(name) || !acceptsReaderFile(name, selections))) continue;
        if (!serverAbsolute(path) || !name || !Number.isSafeInteger(bytes) || bytes < 0) throw new Error("Invalid entry");
        const row = document.createElement("div");
        row.className = "asset-file-row";
        const button = document.createElement("button");
        button.type = "button";
        button.className = "asset-file-name ghost";
        button.textContent = name + (directory ? "/" : "");
        button.onclick = () => directory ? browse(path) : inspect(display(path), bytes);
        const meta = document.createElement("span");
        meta.className = "asset-file-meta";
        meta.textContent = directory ? L("文件夹", "Folder") : assetBytes(bytes);
        if (!directory) meta.title = bytes + " B";
        row.append(button, fileTime(item.modified_ms), meta);
        entries.append(row);
      }
      folder = data.path;
      newest = direction;
      timeSort.textContent = L("修改时间", "Modified") + (newest === null ? "" : newest ? " ↓" : " ↑");
      timeSort.title = newest ? L("最早的在前", "Oldest first") : L("最新的在前", "Newest first");
      upPath = data.parent;
      address.value = folder;
      get("[data-folder]").textContent = local ? "~/data/" + (display(folder) ? display(folder) + "/" : "") : "";
      get("[data-folder]").title = folder;
      offset = start;
      count = data.entries.length;
      previous.hidden = !offset;
      next.hidden = !data.truncated;
      rows.replaceChildren(entries);
      rows.scrollTop = 0;
      note.textContent = count ? L("点击文件名选用。", "Select a filename to use it.") :
        L("此目录没有符合条件的文件。", "No matching files in this folder.");
    } catch {
      if (active()) note.textContent = L("无法访问目录，请检查路径和权限。", "Cannot open this folder. Check its path and permissions.");
    } finally {
      locked = false;
      if (active()) busy(false);
    }
  }
  get("[data-navigate]").onsubmit = event => {
    event.preventDefault();
    const path = address.value;
    if (kind && serverAbsolute(path) && accepts(path)) inspect(path);
    else browse(path);
  };
  address.addEventListener("paste", event => {
    const value = event.clipboardData?.getData("text/plain") || "";
    if (!value || /[\r\n\t\0]/.test(value)) event.preventDefault();
  });
  address.addEventListener("drop", event => event.preventDefault());
  up.onclick = () => browse(upPath);
  previous.onclick = () => browse(folder, Math.max(0,offset - 500));
  timeSort.onclick = () => browse(folder, 0, !newest);
  next.onclick = () => browse(folder,offset + count);
  refresh.onclick = () => browse(folder,offset);
  document.body.append(dialog);
  dialog.showModal();
  browse(folder);
}

const isServerInput = value => !!value && typeof value === "object" && typeof value.path === "string";

function localInputMode(entries) {
  if (entries.length && entries.every(([, value]) => isServerInput(value))) return "selected";
  return "incomplete";
}

function localInputHint(entries) {
  switch (localInputMode(entries)) {
    case "selected": return L("按选中的服务器路径引用文件，打包时重新核验。", "Use the selected server paths and recheck the files at build time.");
    default: return L("请先为每个输入绑定文件。", "Bind a file for each input first.");
  }
}

const capsulePage = {
  unavailable: 0, load: 0, detail: 0, choice: 0, building: false, revision: "", inputDigest:null, inputs: new Map(), verified: null, binding: null,
};

function resetCapsulePage() {
  for (const box of document.querySelectorAll(".personal-files")) box.replaceChildren();
  $("#server-input-picker")?.close();
  $("#capsule-local-inputs").checked = false;
  capsulePage.load++;
  capsulePage.detail++;
  capsulePage.choice++;
  capsulePage.unavailable = 0;
  capsulePage.building = runCapsuleInFlight = false;
  capsulePage.inputs.clear();
  capsulePage.revision = "";
  capsulePage.inputDigest = null;
  setCapsuleBinding(null);
  capsulePage.verified = null;
  for (const id of ["capsule-graph", "capsule-graph-candidates", "capsule-graph-count", "capsule-inputs",
    "run-capsule", "capsule-scope-note", "run-hint"]) $("#" + id).textContent = "";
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

function capsuleInputEntries() {
  return Array.from(capsulePage.inputs, ([key, item]) => [key, item.server]);
}

function refreshBuildButton() {
  const {revision, inputs, building, inputDigest} = capsulePage;
  const local = $("#capsule-local-inputs");
  const complete = !!revision && !!inputs.size && assetDigest(inputDigest) &&
    [...inputs.values()].every(item => isServerInput(item.server));
  local.nextElementSibling.textContent = localInputLabel();
  local.disabled = building || !complete || !inputs.size;
  $("#capsule-inputs").disabled = building;
  $("#capsule-graph-source-note").textContent = !revision ?
    L("选择图修订，自动核验图中已绑定的文件。", "Select a revision to verify its file bindings.") :
    !complete ? L("有输入未绑定或文件已变化。请在计算图中重新绑定并保存后再打包。",
      "Some inputs are unbound or have changed. Bind them on the canvas and save before building.") :
    local.checked ? L("引用图中绑定的文件。胶囊仅能在当前根和账户执行。",
      "Reference the bound files. Only this root and account can run the capsule.") :
    L("将图中已绑定的文件复制到胶囊中。", "Copy the bound files into the capsule.");
  $("#build-capsule").disabled = building || state.capsuleGraphLoading || capsulePage.binding?.blocked ||
    !complete || revision !== $("#capsule-graph").value;
}

function renderCapsuleInput(item) {
  const file = item.server;
  item.wrap.textContent = item.key + " · " + (file ? inputAddress(file.path) + " · " + file.bytes + " B" :
    L("未绑定或文件不可用", "Unbound or unavailable"));
  item.wrap.title = file ? "SHA-256 " + file.sha256 : "";
  item.wrap.classList.toggle("error-text", !file);
}

function clearCapsuleChoice() {
  capsulePage.choice++;
  $("#capsule-local-inputs").checked = false;
  capsulePage.inputs.clear();
  capsulePage.revision = "";
  capsulePage.inputDigest = null;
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
  if (keepInputs) {
    // Recheck both the library and the exact saved inputs on every return.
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
    const selected = await runQuery("analysis.show", {revision, graph_inputs:true});
    if (choice !== capsulePage.choice) return;
    const graph = selected.graph;
    if (selected.revision !== revision || graph.graph_id !== row.graph_id ||
        Object.keys(graph.inputs).length !== row.input_count) throw new Error("Invalid revision");
    const catalog = await runQuery("analysis.discover");
    if (choice !== capsulePage.choice) return;
    const issue = operatorBindingIssue(catalog, graph.nodes.map(node => node.operator));
    setCapsuleBinding(issue);
    const host = $("#capsule-inputs");
    host.replaceChildren();
    capsulePage.inputs.clear();
    capsulePage.inputDigest = selected.binding_sha256;
    for (const key of Object.keys(graph.inputs)) {
      const wrap = document.createElement("code");
      wrap.className = "field";
      wrap.setAttribute("data-no-i18n", "");
      const item = {key, wrap, server:selected.files?.[key]};
      renderCapsuleInput(item);
      capsulePage.inputs.set(key, item);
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
  const {revision} = capsulePage;
  if ($("#build-capsule").disabled || capsulePage.building || !revision) return;
  const output = $("#capsule-result");
  const epoch = state.sessionEpoch;
  const active = () => epoch === state.sessionEpoch;
  const lock = value => {
    capsulePage.building = $("#capsule-inputs").disabled = $("#capsule-graph-picker").inert = value;
    refreshRunComputeNodes();
    refreshBuildButton();
  };
  lock(true);
  output.hidden = false;
  output.textContent = L("正在打包…", "Building…");
  try {
    const capsule = await freezeStudioGraph(revision, capsuleInputEntries(), undefined,
      $("#capsule-local-inputs").checked, capsulePage.inputDigest);
    if (!active()) return;
    output.textContent = L("已打包，尚未运行。", "Capsule built. No run started.") + " " + capsule;
    await loadCapsules();
    if (!active()) return;
    if (state.capsules.some(row => row.capsule_id === capsule)) {
      $("#run-capsule").value = capsule;
      refreshRunComputeNodes();
    }
  } catch (error) {
    if (active()) {
      if (["invalid_inputs", "input_changed", "input_unavailable", "not_found"].includes(error?.code))
        capsulePage.inputDigest = null;
      output.textContent = b80ErrorBrief(error);
    }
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
  showHistoryWarning($("#capsule-graph-context"), capsulePage.unavailable);
  input.placeholder = L("按图标识、名称或修订筛选…", "Filter by graph id, name or revision…");
  const title = L("从已保存的图修订打包", "Build from a saved revision");
  $("#capsule-graph-search-label").textContent = title;
  $("#capsule-graph-candidates").setAttribute("aria-label", title);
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
      L("暂无修订。可打开上方的图文件，绑定输入后保存。", "No revisions yet. Open a graph above, bind inputs and save it.");
  }
  refreshBuildButton();
}

function renderCapsulePool() {
  const graphs = new Map(state.graphs.map(row => [row.revision, row]));
  $("#capsule-local-heading").textContent = L("已打包或已导入的胶囊", "Built and imported capsules");
  $("#capsule-scope-note").textContent = L("仅显示你自己的胶囊和运行记录。刚上传的文件可在上方核验。",
    "Only your capsules and runs appear here. Verify newly uploaded files above.");
  if (capsulePage.unavailable) $("#capsule-scope-note").textContent += " " + historyWarning(capsulePage.unavailable);
  const body = $("#capsule-rows");
  body.innerHTML = state.capsules.map(({capsule_id:id, revision, runs}) => {
    const graph = graphs.get(revision);
    return `<tr><td><code>${esc(id)}</code></td><td>${esc(graph?.name ?? "—")}</td>
      <td>${graph?.node_count ?? "—"}</td><td><code title="${esc(revision)}">${esc(revision.slice(0,12))}</code></td>
      <td>${runs.length}</td><td>
      <button type="button" class="ghost" data-capsule="${esc(id)}">${L("校验", "Verify")}</button>
      <button type="button" class="ghost" data-capsule-open="${esc(id)}">${L("在画布核对", "Review on canvas")}</button>
      </td></tr>`;
  }).join("") || `<tr><td colspan="6" class="muted">${esc(state.capsuleGraphError ||
    (state.capsuleGraphLoading ? L("正在读取…", "Loading…") : capsulePage.unavailable ?
      L("未找到可核验的胶囊。", "No verified capsules found.") : L("还没有打包或导入记录。", "No built or imported capsules yet.")))}</td></tr>`;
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
    <h4>${data.local_only ? localInputNotice() : L("原始输入", "Raw inputs")}</h4>
    ${inputs.map(input => `<p><code data-no-i18n>${esc(input.id)}</code> · ${input.bytes} B</p>`).join("")}
    <h4>${L("冻结算子", "Frozen operators")}</h4>
    ${operators.map(op => `<div class="frozen-operator"><code data-no-i18n>${esc(bindingLabel(op))}</code>
      <small class="form-counts">${formLabel(op.metadata)}</small>
      ${frozenDocumentation(op)}
      ${frozenValidation(op)}</div>`).join("")}
    <p class="muted">${data.unsupported_operators?.length ? executionUnavailable() :
      L("可在画布查看胶囊和运行结果。",
      "Open the capsule in the canvas to review it.")}</p>`;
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
        !capsuleChecks.validPreview(data)) throw new Error("Invalid capsule preview");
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
      refreshRunComputeNodes();
    }
  }
}

async function loadCapsulesPage() {
  const epoch = state.sessionEpoch;
  const {revision, choice} = capsulePage;
  showCapsuleFiles();
  await loadCapsules();
  if (revision && epoch === state.sessionEpoch && choice === capsulePage.choice && !$("#page-capsules").hidden) {
    await chooseCapsuleGraph(revision, true);
  }
}

async function openCapsuleReview(id) {
  const capsule = state.capsules.find(item => item.capsule_id === id);
  if (!capsule || canvasState.busy) return;
  const visible = await enterCanvas();
  if (!visible()) return;
  await canvasOperation(current => canvasRuns.open(() => visible() && current(), id, capsule.revision, null, true));
}

async function runCapsule() {
  const button = $("#run-capsule-start");
  if (runCapsuleInFlight || button.disabled) return;
  runCapsuleInFlight = true;
  button.disabled = true;
  const epoch = state.sessionEpoch;
  const id = $("#run-capsule").value;
  try {
    if (!id || !hasCommand("analysis.submit") || state.capsuleGraphLoading || $("#page-capsules").hidden ||
        state.capsules.find(row => row.capsule_id === id)?.run_supported === false) return;
    await openCapsuleReview(id);
  } finally {
    if (state.sessionEpoch === epoch) {
      runCapsuleInFlight = false;
      refreshRunComputeNodes();
    }
  }
}

async function executeCommand(command, args, ticket, stdin, sourcePath) {
  const body = { command, args, source_path:sourcePath };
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

async function requestTicket(purpose, detail) {
  const epoch = state.sessionEpoch;
  const password = await askCredential(detail || `请输入执行「${b80CommandLabel(purpose, purpose)}」所需的管理员密码：`);
  if (!password) return null;
  if (epoch !== state.sessionEpoch) return null;
  const body = { password, purpose };
  const issued = await api("/api/elevated", { method: "POST", body: JSON.stringify(body) });
  if (issued?.schema !== "ticket/1" || issued.purpose !== purpose ||
      issued.target !== "local" || typeof issued.ticket !== "string" || !issued.ticket.trim()) {
    throw new Error(L("确认票据无效。", "The approval is invalid."));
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
    delete: L("删除", "Delete"),
  }[action] || String(action || "");
}
function noticeText(spec) {
  if (!spec) return "";
  const p = spec.params || {};
  switch (spec.key) {
    case "error": return `${b80ErrorBrief(spec.error || {})}`;
    case "remote.httpsRequired": return L("请填写名称和 IP 地址或域名，端口默认 8443。", "Enter a name and an IP address or hostname. The port defaults to 8443.");
    case "remote.verifying": return L("正在验证目标根身份…", "Verifying the destination…");
    case "remote.cancelled": return L("已取消验证，未发送密码。", "Verification cancelled. No password was sent.");
    case "remote.identityChanged": return L("服务器身份已变化，连接已停止。请与服务器核对。", "Server identity changed. Connection stopped.");
    case "remote.certificateFailed": return L("委托证书无法验证。请核对地址、证书有效期和服务器 CA。", "Check the compute address, certificate validity and server CA.");
    case "remote.verifyFailed": return L("无法验证执行位置，请核对 HTTPS 地址和证书。未发送密码。", "Could not verify the destination. Check the address and try again. No password was sent.");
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
  $("#storage-controls").replaceChildren();
  $("#storage-controls").hidden = true;
  state.accounts = [];
  state.accountsLoaded = false;
  state.accountListError = null;
  state.accountDetail = null;
  renderAccountDetail();
  const rows = $("#account-rows");
  if (rows) rows.innerHTML = "";
  const status = $("#account-status");
  if (status) { status.hidden = true; status.textContent = ""; }
  const actionHead = $("#page-accounts thead th:last-child");
  if (actionHead) actionHead.hidden = true;
}

function syncAccountOwnerGate() {
  if (canManageAccounts()) return;
  resetAccountAuthorityView();
  renderAccounts();
}

function accountOperationCurrent(op, epoch, action) {
  return op === state.accountOpSeq && epoch === state.sessionEpoch &&
    canManageAccounts();
}

let studioRelease = null, releaseTimer, releaseRequest = 0;
const updateBusy = ["checking", "uploading", "downloading", "verifying", "switching"];

function resetStudioRelease() {
  releaseRequest++;
  clearTimeout(releaseTimer);
  studioRelease = null;
  $("#studio-checksum").value = "";
  renderStudioRelease();
}

function renderStudioRelease() {
  const info = studioRelease || {state:"idle"};
  const check = $("#studio-check"), install = $("#studio-install"), upload = $("#studio-import");
  const progress = $("#studio-release-progress"), details = $("#studio-package-details");
  const ready = info.state === "available" && info.latest !== info.installed;
  const busy = updateBusy.includes(info.state);
  $("#studio-release-title").textContent = ["OperonSI Studio",info.installed].filter(Boolean).join(" ");
  check.textContent = L("刷新状态","Refresh status");
  check.disabled = upload.disabled = $("#studio-checksum").disabled = busy || info.state === "disabled";
  upload.textContent = L("选择共享便携包","Choose shared package");
  $("#studio-checksum-label").textContent = L("SHA-256（可选）","SHA-256 (optional)");
  $("#studio-offline-note").textContent = L("仅支持共享区内与服务器匹配的 .zip 或 .tar.gz 便携包。请核验发布者和独立获取的摘要。",
    "Select a matching .zip or .tar.gz from the shared root folder. Check the publisher and an independently obtained digest.");
  $("#studio-checksum").placeholder = L("64 位十六进制校验值","64 hexadecimal characters");
  install.hidden = !ready || !info.in_place;
  install.textContent = L("确认热更新","Confirm live update");
  progress.hidden = !busy;
  const transferring = ["downloading","uploading"].includes(info.state) && info.bytes > 0;
  if (transferring) {
    progress.max = info.bytes;
    progress.value = info.received || 0;
  } else progress.removeAttribute("value");
  const received = transferring ? " " + Math.floor(100 * (info.received || 0) / info.bytes) + "%" : "…";
  const messages = {
    idle: L("选择共享便携包进行校验。确认后才切换版本。","Choose a shared package to verify it. Confirm before switching versions."),
    current: info.latest && info.latest !== info.installed ?
      L("版本 " + info.latest + " 低于当前版本，无法安装。","Version " + info.latest + " is older and cannot be installed.") :
      L("已是当前版本","Already up to date"),
    available: L("便携包已检查，请核对文件来源与摘要。","Package inspected. Verify its source and digest."),
    uploading: L("正在导入便携包","Importing package") + received,
    verifying: L("正在校验文件和系统兼容性…","Verifying integrity and compatibility…"),
    switching: L("正在启动并检查新版，当前服务继续运行…","Starting and checking the new version while Studio remains available…"),
    updated: L("已热更新至 ", "Live update complete · ") + info.installed +
      L("。保存当前编辑后，可刷新页面载入新版界面。",". Save any edits before refreshing to load the new interface."),
    rolled_back: L("新版未通过启动检查，原版本继续运行。","Startup checks failed. The previous version is still running."),
    disabled: L("此服务已禁用更新。","Updates are disabled on this server."),
    another_account: L("另一个账户已准备更新。请自行检查或导入后再确认。","Another account has prepared a package. Check or import your own before confirming."),
    jobs_running: L("另一个更新正在进行。","Another update is in progress."),
    unsupported_platform: L("没有匹配服务器操作系统和架构的便携包。","No package matches the server system and architecture."),
    unverified_release: L("无法核实文件名、包内容或兼容性，未切换版本。","Package name, content or compatibility check failed. No switch was made."),
    digest_mismatch: L("SHA-256 或文件大小不符，未切换版本。","Digest or file size mismatch. No switch was made."),
    installation_error: L("无法准备安装，请检查磁盘空间和目录权限。","Could not prepare the installation. Check disk space and directory permissions."),
    request_too_large: L("便携包超过 1 GiB。","The portable package exceeds 1 GiB."),
    unavailable: L("暂时无法读取更新状态，请重试。","Update status is unavailable. Please try again.")
  };
  const note = $("#studio-release-status");
  note.dataset.state = info.state;
  note.textContent = messages[info.state] || messages.unavailable;
  details.hidden = !ready;
  details.textContent = ready ? [info.tag + " · " + (info.bytes / 1048576).toFixed(1) + " MiB",
    info.origin, "SHA-256  " + info.sha256, info.source === "shared" ?
      (info.checksum_supplied ? L("与输入的校验值一致。","Matches the supplied checksum.") :
        L("未提供独立校验值，无法确认发布者身份。","No independent checksum supplied. Publisher identity is unverified.")) : ""
  ].filter(Boolean).join("\n") : "";
  const mode = $("#studio-update-mode");
  mode.hidden = !info.installed || info.in_place || info.state === "disabled" || info.state === "another_account";
  mode.textContent = L("当前服务支持核验文件。原地热更新需要由便携版启动服务。",
    "This service supports verification. Live updates require a portable installation.");
}

async function requestStudioUpdate(action = "", file = null) {
  if (!canManageAccounts()) return;
  const epoch = state.sessionEpoch, request = ++releaseRequest;
  const current = () => request === releaseRequest && epoch === state.sessionEpoch && state.token;
  const prior = studioRelease;
  clearTimeout(releaseTimer);
  const args = {action:action || "status"};
  if (action === "install") {
    if (prior?.state !== "available" || !prior.in_place || prior.latest === prior.installed ||
        !assetDigest(prior.sha256) || !prior.origin?.startsWith("@root/root-packages/")) return;
    if (!window.confirm([L("热更新至 ", "Switch live to ") + prior.tag + "?", prior.origin,
        "SHA-256  " + prior.sha256, L("确认后会运行包内程序，请核对来源。",
          "Confirming runs the package code. Check the source first.")].join("\n\n"))) return;
    args.confirmation = {tag:prior.tag, sha256:prior.sha256};
  } else if (action === "import") {
    if (!file?.path.startsWith("@root/root-packages/")) return;
    args.path = file.path;
    const digest = $("#studio-checksum").value.trim().toLowerCase();
    if (digest && !assetDigest(digest)) {
      studioRelease = {...prior, state:"digest_mismatch"};
      return renderStudioRelease();
    }
    if (digest) args.sha256 = digest;
  }
  if (action) {
    studioRelease = {...prior, state:action === "install" ? "switching" : action === "import" ? "uploading" : "checking",
                     bytes:file?.bytes,received:0};
    renderStudioRelease();
  }
  try {
    const result = await runQuery("studio.package", args);
    if (!current()) return;
    studioRelease = result;
    if (updateBusy.includes(result.state)) releaseTimer = setTimeout(() => requestStudioUpdate(), 600);
  } catch (error) {
    if (!current()) return;
    if (error.status === 401) return signOutLocal();
    studioRelease = {...prior, state:error.status === 413 ? "request_too_large" : "unavailable"};
  }
  renderStudioRelease();
}

function renderProfileRows() {
  renderStudioRelease();
  const data = state.profile;
  const table = $("#profile-rows");
  if (!table) return;
  if (!data) {
    table.innerHTML = "";
    return;
  }
  const rows = [
    [L("用户名", "Username"), data.username || "", true],
    [L("角色", "Role"), accountRoleLabel(data.role, data.is_owner), false],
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

async function loadProfile() {
  const seq = ++state.profileLoadSeq;
  const epoch = state.sessionEpoch;
  let data;
  try {
    data = await runQuery("auth.profile");
  } catch (error) {
    if (seq !== state.profileLoadSeq || epoch !== state.sessionEpoch) return;
    setProfileNotice(Object.assign(errorNotice(error), { scope: "load" }));
    return;
  }
  if (seq !== state.profileLoadSeq || epoch !== state.sessionEpoch) return;
  state.profile = data;
  const hadOwner = canManageAccounts();
  if (data && (data.username || data.role)) {
    state.account = Object.assign({}, state.account || {}, {
      username: data.username || (state.account && state.account.username) || "",
      role: data.role || (state.account && state.account.role) || "",
      is_owner: data.is_owner === true,
      created_at: data.created_at,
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
    sessionStorage.removeItem("operonsi.token");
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
  if (document.result?.password) return document.result.password;
  const stderr = (document && document.console && document.console.stderr) || "";
  const match = stderr.match(/(?:new one-time password|one-time password) for '[^']+': ([^\r\n]+)/);
  if (match) return match[1].trim();
  const stdout = (document && document.console && document.console.stdout) || "";
  const line = stdout.match(/One-time password: ([^\r\n]+)/);
  return line ? line[1].trim() : "";
}

function accountRoleLabel(role, owner=false) {
  if (role === "admin" && owner) return L("管理员（所有者）", "Admin (owner)");
  return { admin: L("管理员", "Admin"), user: L("普通用户", "User"), agent: L("普通用户", "User") }[role] || L("未知", "Unknown");
}
function accountStatusLabel(status) {
  return { active: L("正常", "Active"), disabled: L("已禁用", "Disabled"), locked: L("已锁定", "Locked") }[status] || L("未知", "Unknown");
}

function renderAccounts() {
  const manager = canManageAccounts();
  $("#create-account").hidden = !manager || !hasCommand("account.create");
  const status = $("#account-status");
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
    if (manager && !row.is_owner && (role === "user" || state.account?.is_owner)) {
      const action = (verb, label) => buttons.push(`<button class="ghost" type="button" data-account-action="${verb}" data-account-name="${name}">${esc(label)}</button>`);
      if (row.locked) action("unlock", L("解锁", "Unlock"));
      if (stateName === "active") action("disable", L("禁用", "Disable"));
      else action("enable", L("启用", "Enable"));
      if (state.account?.is_owner && stateName === "active" && !row.locked) {
        action("set-role", role === "user" ? L("提升为管理员", "Promote") : L("降为普通用户", "Demote"));
        if (role === "admin") action("transfer-owner", L("移交所有者权限", "Transfer ownership"));
      }
      buttons.push(`<button class="ghost" type="button" data-reset-password="${name}">${L("重置密码", "Reset password")}</button>`);
      action("delete", L("删除账户", "Delete account"));
    }
    return `
    <tr>
      <td data-no-i18n>${esc(row.username || "")}</td>
      <td>${esc(accountRoleLabel(role, row.is_owner))}</td>
      <td>${esc(accountStatusLabel(displayState))}</td>
      <td data-no-i18n>${esc(row.created_at || "")}</td>
      ${manager ? `<td><div class="row-actions">${buttons.join(" ")}</div></td>` : ""}
    </tr>`;
  }).join("");
}

async function loadAccounts() {
  const seq = ++state.accountsLoadSeq;
  const epoch = state.sessionEpoch;
  let result;
  try {
    result = await runQuery("account.list");
  } catch (error) {
    if (seq !== state.accountsLoadSeq || epoch !== state.sessionEpoch) return;
    state.accountListError = noticeError(error);
    renderAccounts();
    return;
  }
  if (seq !== state.accountsLoadSeq || epoch !== state.sessionEpoch) return;
  const rows = result.accounts || [];
  const me = rows.find(row => row.username === state.account?.username);
  if (me) {
    const changed = state.account.role !== me.role || Boolean(state.account.is_owner) !== Boolean(me.is_owner);
    Object.assign(state.account, {role:me.role, is_owner:me.is_owner === true});
    if (changed) {
      state.profileLoadSeq += 1;
      state.catalog = [];
      renderCatalog();
      resetAccountAuthorityView();
      refreshCatalog();
    }
    syncAccountNav();
  }
  if (canManageAccounts()) loadStorageControls(epoch,state.accountsLoadSeq);
  state.accounts = canManageAccounts() ? rows : rows.filter(row => row.username === state.account?.username);
  state.accountsLoaded = true;
  state.accountListError = null;
  renderAccounts();
}

// WebCrypto takes a single BufferSource. Read large files in bounded, cancellable slices.
async function workspaceDigest(file, check) {
  const chunk = 2 ** 21;
  if (file.size <= chunk) return contentDigest(await file.arrayBuffer());
  const constants = new Uint32Array([
    0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,
    0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,
    0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,
    0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,
    0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,
    0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,
    0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,
    0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2
  ]);
  const hash = new Uint32Array([0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,
                                0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19]);
  const words = new Uint32Array(64), rotate = (n,k)=>(n>>>k)|(n<<(32-k));
  for (let start=0; start<file.size; start+=chunk) {
    check();
    const end = Math.min(start + chunk,file.size);
    let slice = await file.slice(start, end).arrayBuffer();
    if (end === file.size) {
      const tail = new Uint8Array(Math.ceil((slice.byteLength + 9)/64)*64);
      tail.set(new Uint8Array(slice));
      tail[slice.byteLength] = 128;
      slice = tail.buffer;
      new DataView(slice).setBigUint64(tail.length-8, BigInt(file.size)*8n);
    }
    const view = new DataView(slice);
    for (let offset=0; offset<slice.byteLength; offset+=64) {
      for (let i=0; i<16; i++) words[i] = view.getUint32(offset + i*4);
      for (let i=16; i<64; i++) {
        const x = words[i-15], y = words[i-2];
        words[i] = words[i-16] + (rotate(x,7)^rotate(x,18)^(x>>>3))
          + words[i-7] + (rotate(y,17)^rotate(y,19)^(y>>>10));
      }
      let a=hash[0], b=hash[1], c=hash[2], d=hash[3], e=hash[4], f=hash[5], g=hash[6], h=hash[7];
      for (let i=0; i<64; i++) {
        const first = h + (rotate(e,6)^rotate(e,11)^rotate(e,25)) + ((e&f)^(~e&g)) + constants[i] + words[i];
        const second = (rotate(a,2)^rotate(a,13)^rotate(a,22)) + ((a&b)^(b&c)^(a&c));
        h=g; g=f; f=e; e=(d+first)|0; d=c; c=b; b=a; a=(first+second)|0;
      }
      hash[0]+=a; hash[1]+=b; hash[2]+=c; hash[3]+=d;
      hash[4]+=e; hash[5]+=f; hash[6]+=g; hash[7]+=h;
    }
  }
  return Array.from(hash,n=>n.toString(16).padStart(8,"0")).join("");
}

const workspaceView = (() => {
  let session = null;
  const pane = () => $("#page-workspace");
  const t = L;
  function reset() {
    session?.controller.abort();
    session = null;
    pane().replaceChildren();
    pane().removeAttribute("aria-busy");
    pane().ondrop = pane().ondragover = null;
  }
  function open() {
    if (session && session.epoch === state.sessionEpoch && session.lang === currentLanguage()) {
      session.refresh();
      return;
    }
    reset();
    const host = pane(), controller = new AbortController();
    const active = () => session?.controller === controller && session.epoch === state.sessionEpoch;
    const q = selector => host.querySelector(selector);
    const request = async (path, options={}) => {
      const signal = controller.signal;
      if (!active() || signal.aborted) throw new Error("Session changed");
      const reply = await api(path,{...options,cache:"no-store",signal});
      if (!active() || signal.aborted) throw new Error("Session changed");
      return reply;
    };
    let view, busy = false, terminal = false, sequence = 0, history = [], index = 0, edit = null, scope;
    const marked = new Set();
    let clipboard = null;
    session = {controller, epoch:state.sessionEpoch, lang:currentLanguage(), refresh:()=>run(()=>browse(view?.path))};
    host.innerHTML = `<header class="ws-head"><h2>${t("工作区","Workspace")}</h2>
      <div class="ws-switch"><button class="ghost" data-ui>${t("文件","Files")}</button>
      <button class="ghost" data-mail>${t("站内邮件","Mail")}</button>
      <button class="ghost" data-cli>${t("命令行","Command line")}</button></div></header>
      <div class="ws-switch" data-scopes hidden>
        <button class="ghost" data-mine>${t("我的工作区","My workspace")}</button>
        <button class="ghost" data-root>${t("根工作区","Root workspace")}</button></div>
      <div class="ws-head ws-actions"><button class="ghost" data-up>↑ ${t("上一级","Up")}</button>
        <code data-cwd></code><button class="ghost" data-reload>${t("刷新","Refresh")}</button></div>
      <div class="ws-head" data-transfer hidden>
        <span class="muted" data-transfer-title></span><progress data-progress aria-label="${t("传输进度","Transfer progress")}"></progress>
        <div class="row"><button data-retry-transfer hidden>${t("继续传输","Resume transfer")}</button>
        <button class="ghost" data-stop-transfer>${t("取消传输","Cancel transfer")}</button></div>
      </div>
      <div data-browser>
        <div class="ws-head"><div class="row">
          <button data-upload>${t("上传文件","Upload files")}</button>
          <button class="ghost" data-mkdir disabled>${t("新建文件夹","New folder")}</button>
          <button class="ghost" data-new disabled>${t("新建文件","New file")}</button>
        </div><span class="muted">${t("可拖入文件上传","Drop files here to upload")}</span></div>
        <form class="row ws-tools" data-search-form>
          <input data-search type="search" placeholder="${t("查找文件","Find files")}" aria-label="${t("查找","Search")}">
          <button type="submit" class="ghost">${t("查找","Search")}</button>
          <select data-sort aria-label="${t("排序","Sort")}"><option value="name">${t("名称","Name")}</option>
            <option value="bytes">${t("大小","Size")}</option><option value="type">${t("类型","Type")}</option>
            <option value="modified">${t("修改时间","Modified")}</option></select>
          <button type="button" data-order aria-pressed="false" class="ghost">↑</button>
          <button type="button" data-copy class="ghost" disabled>${t("复制","Copy")}</button>
          <button type="button" data-cut class="ghost" disabled>${t("剪切","Cut")}</button>
          <button type="button" data-paste class="ghost" disabled>${t("粘贴","Paste")}</button>
          <span data-marked class="muted"></span>
        </form>
        <div class="ws-list"><table><thead><tr><th>${t("名称","Name")}</th><th>${t("大小","Size")}</th>
          <th aria-sort="none"><button type="button" class="ghost" data-sort-time></button></th>
          <th>${t("操作","Actions")}</th></tr></thead><tbody></tbody></table></div>
        <div class="row"><button class="ghost" data-prev hidden>${t("上一页","Previous")}</button>
          <button class="ghost" data-next-page hidden>${t("下一页","Next")}</button></div>
      </div>
      <div data-console hidden><pre data-log aria-live="polite"></pre>
        <form data-prompt><span data-prefix></span><input data-cmd autocomplete="off" autocapitalize="off" spellcheck="false"
          aria-label="${t("工作区命令","Workspace command")}"><button>${t("执行","Run")}</button></form>
        <form data-editor hidden><label data-editname></label><textarea spellcheck="false" wrap="off"></textarea>
          <div class="row"><button>${t("保存","Save")}</button>
          <button class="ghost" type="button" data-cancel>${t("取消","Cancel")}</button></div></form>
      </div><p data-note role="status"></p>
      <footer data-usage class="muted"></footer>
      <dialog class="credential-dialog ws-name-dialog" aria-labelledby="ws-name-title">
        <form data-name-form>
          <h2 id="ws-name-title"></h2>
          <code data-name-location dir="auto"></code>
          <label><span data-name-label></span>
            <input data-name-input required autocomplete="off" spellcheck="false" aria-describedby="ws-name-error">
          </label>
          <p class="error" id="ws-name-error" role="alert"></p>
          <div class="credential-actions">
            <button type="button" class="ghost" data-name-cancel>${t("取消","Cancel")}</button>
            <button type="submit" data-name-confirm></button>
          </div>
        </form>
      </dialog>`;
    const note = q("[data-note]"), log = q("[data-log]"), input = q("[data-cmd]");
    const sep = () => "/";
    const child = name => workspaceChild(view.path, name);
    const target = value => serverAbsolute(value) ? value : child(value);
    const url = (end,params) => "/api/workspace/" + end + "?" + new URLSearchParams(params);
    const echo = line => {
      log.textContent = (log.textContent + line + "\n").slice(-2400000);
      log.scrollTop = log.scrollHeight;
    };
    function errorText(err) {
      const errors = {
        permission_denied:["无权访问该路径。","Access denied."],
        shared_create:["根工作区只允许上传备料，不能新建文件或文件夹。","Upload material here. Create files and folders in your personal workspace."],
        storage_quota_exceeded:["存储空间不足。","Storage limit exceeded."],
        already_exists:["同名文件或目录已存在。","Name already exists."],
        file_changed:["文件已变更，请重新打开。","The file changed. Reopen it."],
        workspace_busy:["目录非空或文件正被占用。","Folder not empty or file in use."],
        upload_busy:["该账户已有文件正在上传。","Another upload is in progress."],
        disconnected:["传输中断。恢复连接后可继续。","Transfer interrupted. Resume after reconnecting."],
        transfer_busy:["请先继续或取消待处理的传输。","Resume or cancel the pending transfer first."],
        transfer_quota_exceeded:["本月传输额度不足。","Insufficient monthly transfer allowance."],
        integrity_error:["文件校验未通过。","File verification failed."],
        path_not_found:["找不到文件或目录。","File or folder not found."],
        not_text:["仅支持 UTF-8 文本。","Expected UTF-8 text."],
        text_too_large:["编辑限 2 MiB。请用首尾行命令查看大文件。","Use head or tail for files over 2 MiB."],
        invalid_argument:["文件名或参数无效。","Invalid name or argument."],
        syntax:["不支持该命令或参数，请输入 help。","Unsupported command or arguments. Type help."],
      };
      return t(...(errors[err?.code] || ["操作失败，请刷新后重试。","Operation failed. Refresh and retry."]));
    }
    async function run(fn) {
      if (!active() || busy) return;
      busy = true;
      note.textContent = "";
      note.classList.remove("error");
      host.setAttribute("aria-busy","true");
      try { await fn(); }
      catch (e) {
        if (active()) {
          if (e.status === 401) return signOutLocal();
          note.classList.add("error");
          note.textContent = errorText(e);
          if (terminal) echo(note.textContent);
        }
      } finally {
        busy = false;
        if (active()) {
          host.removeAttribute("aria-busy");
          if (terminal && !edit) input.focus();
        }
      }
    }
    function mode(on) {
      if (edit) return;
      terminal = on;
      q("[data-console]").hidden = !on;
      q("[data-browser]").hidden = on;
      q("[data-ui]").setAttribute("aria-pressed",String(!on));
      q("[data-cli]").setAttribute("aria-pressed",String(on));
      if (on) {
        if (!log.textContent && view) help();
        input.focus();
      }
    }
    function editMode(item) {
      if (!active()) return;
      edit = item;
      q("[data-editor]").hidden = !item;
      q("[data-prompt]").hidden = !!item;
      q("[data-editname]").textContent = item?.path || "";
      q("textarea").value = item?.text || "";
      for (const btn of host.querySelectorAll("[data-ui], [data-mine], [data-root], [data-reload]")) btn.disabled = !!item;
      q("[data-up]").disabled = !!item || !view?.parent;
      if (item) q("textarea").focus();
      else input.focus();
    }
    function button(text,fn,extra="") {
      const el = document.createElement("button");
      el.className = "ghost " + extra;
      el.textContent = text;
      el.onclick = () => run(fn);
      return el;
    }
    function syncClipboard() {
      q("[data-copy]").disabled = q("[data-cut]").disabled = scope !== "personal" || !marked.size;
      q("[data-paste]").disabled = scope !== "personal" || !clipboard;
      q("[data-marked]").textContent = [marked.size ? t("已选 ","Selected ") + marked.size : "",
        clipboard ? (clipboard.move ? t("待移动 ","Moving ") : t("待复制 ","Copying ")) + clipboard.sources.length : ""].filter(Boolean).join(" · ");
    }
    function render() {
      syncClipboard();
      q("[data-scopes]").hidden = !view.root_workspace;
      q("[data-root]").hidden = !view.root_workspace;
      q("[data-root]").setAttribute("aria-pressed",String(scope === "root"));
      q("[data-mine]").setAttribute("aria-pressed",String(scope !== "root"));
      q("[data-up]").disabled = !!edit || !view.parent;
      q("[data-cwd]").textContent = view.path;
      const byTime = q("[data-sort]").value === "modified";
      const desc = q("[data-order]").getAttribute("aria-pressed") === "true";
      const header = q("[data-sort-time]");
      header.parentElement.setAttribute("aria-sort",byTime ? (desc ? "descending" : "ascending") : "none");
      header.textContent = t("修改时间","Modified") + (byTime ? (desc ? " ↓" : " ↑") : "");
      header.title = byTime && desc ? t("最早的在前","Oldest first") : t("最新的在前","Newest first");
      const personal = scope === "personal";
      q("[data-mkdir]").disabled = q("[data-new]").disabled = !personal;
      for (const key of ["mkdir", "new", "copy", "cut", "paste"]) q("[data-" + key + "]").hidden = !personal;
      q("[data-prefix]").textContent = view.os === "nt" ? "PS >" : "$";
      q("[data-prev]").hidden = !view.offset;
      q("[data-next-page]").hidden = !view.truncated;
      const list = q("tbody");
      list.replaceChildren();
      for (const item of view.entries) {
        const row = list.insertRow(), cell = row.insertCell();
        if (personal && !item.protected && !item.managed) {
          const check = document.createElement("input");
          check.type = "checkbox";
          check.dataset.selectPath = item.path;
          check.checked = marked.has(item.path);
          check.setAttribute("aria-label",item.name);
          check.onchange = ()=>{
            if (check.checked) marked.add(item.path);
            else marked.delete(item.path);
            syncClipboard();
          };
          cell.append(check);
        }
        if (item.is_dir && !item.managed) cell.append(button(item.name + sep(),()=>browse(item.path),"ws-dir"));
        else if (item.path.replace(/\/$/,"") === "~/mailbox") cell.append(button(item.name + "/",()=>personalMail(),"ws-dir"));
        else cell.append(document.createTextNode(item.name + (item.is_dir ? "/" : "")));
        row.insertCell().textContent = item.is_dir ? "—" : assetBytes(item.bytes);
        row.insertCell().append(fileTime(item.modified_ms));
        const actions = row.insertCell();
        if (!item.is_dir && !item.managed) actions.append(button(t("下载","Download"),()=>download(item.path)));
        if (!item.protected && !item.managed) {
          actions.append(button(t("重命名","Rename"),()=>nameDialog("rename", item)));
          actions.append(button(t("删除","Delete"),()=>change("delete",item.path),"danger"));
        }
      }
      if (!view.entries.length) {
        const cell = list.insertRow().insertCell();
        cell.colSpan = 4;
        cell.className = "muted";
        cell.textContent = t("此文件夹为空","This folder is empty");
      }
    }
    async function browse(path="",offset=0) {
      const ticket = ++sequence;
      const leaving = view && view.path !== path;
      const data = await request("/api/files?" + new URLSearchParams({path,offset,
        search:leaving ? "" : q("[data-search]").value, sort:q("[data-sort]").value,
        descending:q("[data-order]").getAttribute("aria-pressed")}));
      if (!active() || ticket !== sequence) return;
      const shared = data.root_workspace;
      const next = shared && data.path.startsWith(shared) ? "root" : "personal";
      if (leaving) {
        q("[data-search]").value = "";
        marked.clear();
      }
      if (scope !== next) {
        clipboard = null;
        marked.clear();
        log.textContent = input.value = "";
        history = [];
        index = 0;
      }
      view = data;
      scope = next;
      render();
      if (terminal && !log.textContent) help();
      const usage = q("[data-usage]");
      // Keep the current account's row in place while refreshing a directory.
      runQuery("account.storage").then(({accounts})=>{
        if (active() && ticket === sequence && accounts?.length)
          usage.textContent = t("个人空间 · ","Personal · ") + workspaceUsage(accounts[0]);
      }).catch(()=>{
        if (active() && ticket === sequence) usage.textContent = t("暂时无法读取用量","Usage unavailable");
      });
    }
    async function nameDialog(action, item=null) {
      if (!view || host.hidden || (scope !== "personal" && action !== "rename")) return;
      const modal = q(".ws-name-dialog"), form = q("[data-name-form]");
      const field = q("[data-name-input]"), error = q("#ws-name-error");
      const submit = q("[data-name-confirm]"), cancel = q("[data-name-cancel]");
      const folder = view.path, locationLabel = q("[data-name-location]");
      const rename = action === "rename", directory = action === "mkdir";
      q("#ws-name-title").textContent = rename ? t("重命名","Rename") :
        directory ? t("新建文件夹","New folder") : t("新建文件","New file");
      q("[data-name-label]").textContent = rename ? t("新名称","New name") :
        directory ? t("文件夹名称","Folder name") : t("文件名","File name");
      locationLabel.textContent = item?.path || folder;
      submit.textContent = rename ? t("重命名","Rename") : t("创建","Create");
      field.value = item?.name || "";
      error.textContent = "";
      const dismiss = () => modal.close();
      const valid = () => active() && !host.hidden && view.path === folder && modal.open;
      let changed = false;
      try {
        await new Promise((resolve, reject)=>{
          modal.onclose = () => resolve();
          cancel.onclick = dismiss;
          controller.signal.addEventListener("abort", dismiss, {once:true});
          field.oninput = () => { error.textContent = ""; };
          form.onsubmit = async event=>{
            event.preventDefault();
            if (!valid() || submit.disabled) return;
            const value = field.value;
            if (!value || value !== value.trim() || value.endsWith(".") ||
                /[<>:"/\\|?*\x00-\x1f\x7f]/.test(value) || new TextEncoder().encode(value).length > 255) {
              error.textContent = t("请输入单个有效名称，不要填写路径。","Enter one valid name without a path.");
              field.focus();
              return;
            }
            if (rename && value === item.name) return dismiss();
            submit.disabled = cancel.disabled = field.disabled = true;
            try {
              const path = rename ? item.path : workspaceChild(folder,value);
              await request(url("files",{action,path,name:rename ? value : ""}),{method:"POST"});
              changed = true;
              dismiss();
            } catch (err) {
              if (!valid() || err.status === 401) return reject(err);
              error.textContent = errorText(err);
            } finally {
              submit.disabled = cancel.disabled = field.disabled = false;
              if (valid()) field.focus();
            }
          };
          modal.oncancel = event=>{ if (submit.disabled) event.preventDefault(); };
          modal.showModal();
          field.focus();
          field.select();
        });
      } finally {
        controller.signal.removeEventListener("abort",dismiss);
        modal.onclose = modal.oncancel = form.onsubmit = field.oninput = cancel.onclick = null;
        if (modal.open) dismiss();
        field.value = error.textContent = locationLabel.textContent = "";
      }
      if (changed && active() && !host.hidden && view.path === folder) {
        q("[data-search]").value = "";
        marked.clear();
        await browse(folder);
        note.textContent = t("已完成","Done");
      }
    }
    async function change(action,path,name="") {
      if ((action === "mkdir" || action === "touch") && path.startsWith("@root/")) throw {code:"shared_create"};
      if (action === "delete" && !window.confirm(t("确定删除以下项目？\n","Delete this item?\n") + path)) return;
      await request(url("files",{action,path,name}),{method:"POST"});
      await browse(view.path);
      note.textContent = t("已完成","Done");
    }
    const transferPanel = q("[data-transfer]"), meter = q("[data-progress]"),
      cancelTransfer = q("[data-stop-transfer]"), retryTransfer = q("[data-retry-transfer]");
    let paused;
    const failure = code => Object.assign(new Error(code), {code});
    const transferRequest = async (action, args, signal) => {
      if (!active()) throw failure("cancelled");
      const reply = await api("/api/execute", {method:"POST", cache:"no-store", signal,
        body:JSON.stringify({command:"transfer." + action, args})});
      if (!active() || signal.aborted) throw failure("cancelled");
      if (!reply.ok) throw reply.error || failure("disconnected");
      return reply.result;
    };
    async function discard(work) {
      if (work.id && active()) {
        await transferRequest("cancel", {transfer_id:work.id}, controller.signal).catch(()=>{});
      }
      work.blocks.clear();
      work.id = null;
    }
    function clearTransfer() {
      paused = null;
      transferPanel.hidden = true;
      retryTransfer.hidden = true;
      retryTransfer.onclick = cancelTransfer.onclick = null;
    }
    function encodeBlock(bytes) {
      let binary = "";
      for (let i=0; i<bytes.length; i+=32768)
        binary += String.fromCharCode(...bytes.subarray(i, i+32768));
      return btoa(binary);
    }
    async function transfer(work, resume) {
      if (paused && paused !== work) throw failure("transfer_busy");
      const {file, path, blocks} = work, direction = file ? "upload" : "download";
      const transferController = new AbortController(), signal = transferController.signal;
      const stop = () => transferController.abort();
      controller.signal.addEventListener("abort", stop, {once:true});
      const requestBlock = (action, args={}) => transferRequest(action, {transfer_id:work.id, ...args}, signal);
      const ensureActive = () => {
        if (!active() || signal.aborted) throw failure("cancelled");
      };
      const name = path.split("/").pop();
      transferPanel.hidden = false;
      cancelTransfer.disabled = false;
      retryTransfer.hidden = true;
      meter.removeAttribute("value");
      cancelTransfer.onclick = stop;
      q("[data-transfer-title]").textContent = t("校验中 ","Verifying ") + name;
      let failed;
      try {
        const args = {direction, path};
        if (file) {
          args.bytes = file.size;
          args.sha256 = await workspaceDigest(file, ensureActive);
        }
        ensureActive();
        const task = await transferRequest("start", args, signal);
        if (task.path !== path || task.direction !== direction || !assetDigest(task.transfer_id) ||
            !assetDigest(task.sha256) || !Number.isSafeInteger(task.bytes) || task.bytes < 0 ||
            !Number.isInteger(task.block_size) || task.block_size <= 0 || task.block_size > 2097152 ||
            task.blocks !== Math.ceil(task.bytes / task.block_size) ||
            (file && (file.size !== task.bytes || args.sha256 !== task.sha256)))
          throw failure("integrity_error");
        if (work.id && work.id !== task.transfer_id) {
          await transferRequest("cancel", {transfer_id:task.transfer_id}, signal).catch(()=>{});
          throw failure("file_changed");
        }
        work.id = task.transfer_id;
        let next = 0, done = 0;
        const report = () => {
          meter.max = task.bytes || 1;
          meter.value = task.bytes ? done : 1;
          q("[data-transfer-title]").textContent = (file ? t("上传 ","Uploading ") : t("下载 ","Downloading ")) +
            name + " · " + assetBytes(done) + " / " + assetBytes(task.bytes);
        };
        report();
        async function worker() {
          while (next < task.blocks) {
            ensureActive();
            const index = next++, offset = task.block_size * index;
            const size = Math.min(task.block_size, task.bytes - offset);
            const expected = task.verified[String(index)];
            let bytes, digest, response;
            if (file) {
              bytes = new Uint8Array(await file.slice(offset, offset + size).arrayBuffer());
              digest = await contentDigest(bytes);
              ensureActive();
              if (bytes.length !== size) throw failure("file_changed");
              if (digest !== expected)
                response = await requestBlock("put", {index, sha256:digest, data:encodeBlock(bytes)});
            } else {
              const prior = blocks.get(index);
              if (!prior || prior.size !== size || !expected || await contentDigest(await prior.arrayBuffer()) !== expected) {
                response = await requestBlock("get", {index});
                bytes = Uint8Array.from(atob(response.data), ch => ch.charCodeAt(0));
                if (bytes.length !== size) throw failure("integrity_error");
                digest = await contentDigest(bytes);
                blocks.set(index, new Blob([bytes]));
              }
            }
            ensureActive();
            if (response && (response.index !== index || response.bytes !== size || response.sha256 !== digest))
              throw failure("integrity_error");
            done += size;
            report();
          }
        }
        const pool = Array.from({length:Math.min(4,task.blocks)}, () => worker().catch(error=>{
          if (!failed) failed = error;
          stop();
        }));
        await Promise.all(pool);
        if (failed) throw failed;
        ensureActive();
        const blob = !file && new Blob(Array.from({length:task.blocks}, (_,i)=>blocks.get(i)),
                                        {type:"application/octet-stream"});
        if (blob && (blob.size !== task.bytes || await workspaceDigest(blob, ensureActive) !== task.sha256))
          throw failure("integrity_error");
        ensureActive();
        cancelTransfer.disabled = true;
        const final = await requestBlock("finish");
        if (final.sha256 !== task.sha256 || final.bytes !== task.bytes) throw failure("integrity_error");
        if (blob) {
          const link = document.createElement("a");
          link.href = URL.createObjectURL(blob);
          link.download = name;
          link.click();
          setTimeout(()=>URL.revokeObjectURL(link.href),30000);
        }
        blocks.clear();
        clearTransfer();
      } catch (error) {
        if (!active()) return false;
        if (error?.name === "TypeError" || error?.code === "disconnected" ||
            [408,429,502,503,504].includes(error?.status)) {
          paused = work;
          retryTransfer.hidden = false;
          cancelTransfer.disabled = false;
          retryTransfer.onclick = () => run(resume);
          cancelTransfer.onclick = () => run(async()=>{
            await discard(work);
            clearTransfer();
            note.textContent = t("已取消传输","Transfer cancelled");
          });
          throw failure("disconnected");
        }
        await discard(work);
        clearTransfer();
        if (error?.name === "AbortError" || error?.code === "cancelled") {
          note.textContent = t("已取消传输","Transfer cancelled");
          return false;
        }
        throw error;
      } finally {
        controller.signal.removeEventListener("abort", stop);
      }
      return true;
    }
    async function download(path, work={path, blocks:new Map()}) {
      if (await transfer(work, ()=>download(path,work)) && active()) {
        note.textContent = t("文件已校验并交给浏览器保存。","File verified and sent to your browser for saving.");
        await browse(view.path);
      }
    }
    async function upload(files,folder,index=0,work=null) {
      for (; index < files.length; index++) {
        const file = files[index];
        const current = work || {file, path:workspaceChild(folder,file.name), blocks:new Map()};
        note.textContent = (index+1) + "/" + files.length;
        if (!await transfer(current, ()=>upload(files,folder,index,current))) return;
        work = null;
      }
      await browse(folder);
      note.textContent = t("已上传 ","Uploaded ") + files.length + t(" 个文件"," file(s)");
    }
    function pick() {
      if (!view || !active()) return;
      const folder = view.path, picker = document.createElement("input");
      picker.type = "file";
      picker.multiple = true;
      picker.onchange = () => run(()=>upload([...picker.files],folder));
      picker.click();
    }
    function help() {
      echo((view.os === "nt" ? "Windows · PowerShell" : "Linux") + t(" · 工作区文件命令"," · Workspace file commands"));
      const windows = view.os === "nt";
      echo(windows ? "Get-ChildItem  Set-Location  Get-Location  Get-Content [-TotalCount N | -Tail N] FILE" :
        "ls [DIR]  cd DIR  pwd  cat FILE  head [-n N] FILE  tail [-n N] FILE");
      if (scope === "personal") echo(windows ? "New-Item -ItemType File|Directory NAME" : "mkdir DIR  touch FILE");
      echo(windows ? "Rename-Item FILE NAME  Remove-Item NAME" : "mv FILE NAME  rm FILE  rmdir DIR");
      echo("edit FILE  upload  download FILE  clear  help");
    }
    function syntax() { throw {code:"syntax"}; }
    async function command(line) {
      const words = line.match(/"[^"]*"|'[^']*'|[^\s"']+/g)?.map(v=>/^["']/.test(v) ? v.slice(1,-1) : v);
      if (!words?.length || /[\x00-\x1f]/.test(line)) syntax();
      const windows = view.os === "nt";
      const verb = words.shift();
      const aliases = {"get-childitem":"ls","dir":"ls","get-content":"cat","type":"cat","set-location":"cd",
        "get-location":"pwd","rename-item":"mv","ren":"mv","remove-item":"rm","del":"rm","cls":"clear"};
      const cmd = windows ? (Object.hasOwn(aliases,verb.toLowerCase()) ? aliases[verb.toLowerCase()] : verb.toLowerCase()) : verb;
      const [arg,second,third] = words, n = words.length;
      if (cmd === "help" && !n) return help();
      if (cmd === "clear" && !n) { log.textContent = ""; return; }
      if (cmd === "pwd" && !n) return echo(view.path);
      if (cmd === "upload" && !n) return pick();
      const locationFor = arg => arg === ".." ? (view.parent || view.path) : arg === "." ? view.path : target(arg);
      if (cmd === "cd" && n <= 1) return browse(arg ? locationFor(arg) : scope === "root" ? view.root_workspace : view.workspace);
      if (cmd === "ls" && n <= 1) {
        const path = arg ? locationFor(arg) : view.path;
        let page, offset = 0;
        do {
          page = await request("/api/files?" + new URLSearchParams({path,offset}));
          echo(page.entries.map(item => (item.is_dir ? "DIR" : assetBytes(item.bytes)) + "\t" + item.name).join("\n"));
          offset += page.entries.length;
        } while (page.truncated && page.entries.length);
        return;
      }
      if (cmd === "download" && n === 1) return download(target(arg));
      if ((cmd === "mkdir" || cmd === "touch") && n === 1) return change(cmd,target(arg));
      if (cmd === "new-item" && windows && n === 3 && arg.toLowerCase() === "-itemtype" && /^(file|directory)$/i.test(second))
        return change(second.toLowerCase()==="file"?"touch":"mkdir",target(third));
      if (["rm","rmdir"].includes(cmd) && n === 1) return change("delete",target(arg));
      if (cmd === "mv" && n === 2) return change("rename",target(arg),second);
      if (["cat","head","tail","edit"].includes(cmd)) {
        let mode = cmd === "head" || cmd === "tail" ? cmd : "read", file = arg, lines = 10;
        if (n === 3 && !windows && mode !== "read" && arg === "-n") { lines=Number(second); file=third; }
        else if (n === 3 && windows && cmd === "cat") {
          const at = /^-(tail|totalcount)$/i.test(arg) ? 0 : 1;
          if (!/^-(tail|totalcount)$/i.test(words[at])) syntax();
          mode = words[at].toLowerCase() === "-tail" ? "tail" : "head";
          lines = Number(words[at+1]); file = at ? arg : third;
        } else if (n !== 1) syntax();
        if (!Number.isInteger(lines) || lines < 1 || lines > 10000) syntax();
        const path = target(file);
        const body = await request(url("text",{path,mode,lines}));
        if (cmd === "edit") return editMode({...body,path});
        return echo(body.text);
      }
      syntax();
    }
    q("[data-prompt]").onsubmit = event=>{
      event.preventDefault();
      const line = input.value.trim();
      if (!line || busy || !view) return;
      input.value = "";
      history = [...history.slice(-49),line];
      index = history.length;
      echo((view.os === "nt" ? "PS > " : "$ ") + line);
      run(()=>command(line));
    };
    input.onkeydown = event=>{
      if (["ArrowUp","ArrowDown"].includes(event.key)) {
        event.preventDefault();
        index = Math.min(history.length,Math.max(0,index+(event.key==="ArrowUp"?-1:1)));
        input.value = history[index] || "";
      }
    };
    q("[data-editor]").onsubmit = event=>{
      event.preventDefault();
      run(async()=>{
        const {path,sha256,text} = edit;
        let content = q("textarea").value;
        if (text.includes("\r\n") && !text.replaceAll("\r\n","").includes("\n")) content=content.replaceAll("\n","\r\n");
        await request(url("text",{path,sha256}),{method:"PUT",headers:{"content-type":"text/plain;charset=utf-8"},body:content});
        editMode(null);
        echo(t("已保存 ","Saved ")+path);
        await browse(view.path);
      });
    };
    q("[data-cancel]").onclick = ()=>{ if(!busy) editMode(null); };
    q("[data-mail]").onclick = ()=>{ if (!busy) personalMail(); };
    q("[data-search-form]").onsubmit = event=>{
      event.preventDefault();
      run(()=>browse(view.path));
    };
    function order(descending) {
      const btn = q("[data-order]");
      btn.setAttribute("aria-pressed",String(descending));
      btn.textContent = descending ? "↓" : "↑";
      btn.setAttribute("aria-label", descending ? t("切换为升序","Sort ascending") : t("切换为降序","Sort descending"));
      run(()=>browse(view.path));
    }
    q("[data-sort]").onchange = event=>order(event.currentTarget.value === "modified" ||
      q("[data-order]").getAttribute("aria-pressed") === "true");
    q("[data-order]").onclick = event=>order(event.currentTarget.getAttribute("aria-pressed") !== "true");
    q("[data-sort-time]").onclick = ()=>{
      const sort = q("[data-sort]");
      const desc = sort.value !== "modified" || q("[data-order]").getAttribute("aria-pressed") !== "true";
      sort.value = "modified";
      order(desc);
    };
    for (const action of ["copy","cut"]) q("[data-" + action + "]").onclick = ()=>{
      if (busy || scope !== "personal" || !marked.size) return;
      clipboard = {sources:Array.from(marked), move:action === "cut"};
      marked.clear();
      render();
    };
    q("[data-paste]").onclick = ()=>run(async()=>{
      if (scope !== "personal" || !clipboard) return;
      const result = await runQuery("workspace.paste",{...clipboard,destination:view.path});
      if (!active()) return;
      if (clipboard.move) clipboard = null;
      marked.clear();
      await browse(view.path);
      note.textContent = t("已粘贴 ","Pasted ") + result.paths.length;
    });
    q("[data-ui]").onclick = ()=>mode(false);
    q("[data-cli]").onclick = ()=>mode(true);
    q("[data-up]").onclick = ()=>run(()=>browse(view.parent));
    q("[data-mine]").onclick = ()=>run(()=>browse(view.workspace));
    q("[data-root]").onclick = ()=>run(()=>browse(view.root_workspace));
    q("[data-reload]").onclick = ()=>run(()=>browse(view?.path,view?.offset));
    q("[data-prev]").onclick = ()=>run(()=>browse(view.path,Math.max(0,view.offset-500)));
    q("[data-next-page]").onclick = ()=>run(()=>browse(view.path,view.offset + view.entries.length));
    q("[data-upload]").onclick = ()=>{ if (!busy) pick(); };
    q("[data-mkdir]").onclick = ()=>run(()=>nameDialog("mkdir"));
    q("[data-new]").onclick = ()=>run(()=>nameDialog("touch"));
    host.ondragover = event=>{
      if (terminal || busy || !view || !event.dataTransfer?.types.includes("Files")) return;
      event.preventDefault();
      event.stopPropagation();
      event.dataTransfer.dropEffect = "copy";
    };
    host.ondrop = event=>{
      event.preventDefault();
      if (terminal || busy || !view || !event.dataTransfer?.files.length) return;
      event.stopPropagation();
      run(()=>upload([...event.dataTransfer.files],view.path));
    };
    mode(false);
    session.refresh();
  }
  return {open,reset};
})();

function workspaceUsage(row) {
  const unlimited = L("不限","Unlimited");
  const limit = row.storage_bytes ? assetBytes(row.storage_bytes) : unlimited;
  const bytes = n => n ? assetBytes(n) : unlimited;
  return L("已用 ", "Used ") + assetBytes(row.used_bytes) + " / " + limit + " · " + row.month +
    " · ↑ " + assetBytes(row.uploaded_bytes) + " / " + bytes(row.monthly_upload_bytes) + " (" + bytes(row.upload_bytes_per_second) + "/s)" +
    " · ↓ " + assetBytes(row.downloaded_bytes) + " / " + bytes(row.monthly_download_bytes) + " (" + bytes(row.download_bytes_per_second) + "/s)";
}

async function loadStorageControls(epoch, seq) {
  const host = $("#storage-controls");
  const current = () => canManageAccounts() && epoch === state.sessionEpoch && seq === state.accountsLoadSeq;
  host.hidden = false;
  host.textContent = L("正在读取工作区用量…","Checking storage…");
  try {
    const {accounts} = await runQuery("account.storage", {everyone:true});
    if (!current()) return;
    host.innerHTML = `<h3>${L("存储与传输配额","Storage and transfer quotas")}</h3>
      <form class="ws-limits">
      <label>${L("账户","Account")}<select id="limits-user"></select></label>
      <label>${L("存储上限","Storage limit")} (GiB)<input id="limits-size" type="number" min="0" step="any"></label>
      <label>${L("上传限速","Upload rate")} (MiB/s)<input id="limits-rate" type="number" min="0" step="any"></label>
      <label>${L("下载限速","Download rate")} (MiB/s)<input id="limits-down" type="number" min="0" step="any"></label>
      <label>${L("每月上传","Monthly uploads")} (GiB)<input id="limits-month-up" type="number" min="0" step="any"></label>
      <label>${L("每月下载","Monthly downloads")} (GiB)<input id="limits-month-down" type="number" min="0" step="any"></label>
      <button type="submit">${L("保存","Save")}</button></form>
      <p class="muted" id="limits-status" role="status"></p>`;
    const select = $("#limits-user"), size = $("#limits-size"), rate = $("#limits-rate"), note = $("#limits-status");
    const down = $("#limits-down"), upMonth = $("#limits-month-up"), downMonth = $("#limits-month-down");
    const editable = accounts.filter(row => state.account.is_owner || row.username !== state.account.username);
    select.replaceChildren(...editable.map(row => new Option(row.username,row.username)));
    if (!editable.length) {
      host.textContent = L("暂无可调整配额的账户。","No accounts available to manage.");
      return;
    }
    size.placeholder = rate.placeholder = L("不限","Unlimited");
    const selected = () => accounts.find(row=>row.username === select.value);
    function render() {
      const row = selected();
      if (!row) return;
      size.value = row.storage_bytes / 2**30 || "";
      rate.value = row.upload_bytes_per_second / 2**20 || "";
      down.value = row.download_bytes_per_second / 2**20 || "";
      upMonth.value = row.monthly_upload_bytes / 2**30 || "";
      downMonth.value = row.monthly_download_bytes / 2**30 || "";
      note.textContent = workspaceUsage(row) + L("　留空或填 0 表示不限。","　Leave blank or enter 0 for unlimited.");
    }
    select.onchange = render;
    render();
    host.querySelector("form").onsubmit = async event => {
      event.preventDefault();
      if (!current()) return;
      const row = selected(), btn = event.target.querySelector("button");
      const bytes = (input, unit) => Math.round(Number(input.value) * unit);
      const storage_bytes = bytes(size,2**30), upload_bytes_per_second = bytes(rate,2**20);
      const more = {download_bytes_per_second:bytes(down,2**20),
        monthly_upload_bytes:bytes(upMonth,2**30),monthly_download_bytes:bytes(downMonth,2**30)};
      if (![storage_bytes,upload_bytes_per_second,...Object.values(more)].every(Number.isSafeInteger) ||
          [down, upMonth, downMonth].some((field,i) => Number(field.value) && !Object.values(more)[i]) ||
          (Number(size.value) && !storage_bytes) || (Number(rate.value) && !upload_bytes_per_second)) {
        note.textContent = L("数值超出允许范围。","Value is outside the allowed range.");
        return;
      }
      btn.disabled = select.disabled = size.disabled = rate.disabled = true;
      try {
        const reply = await commandWithTicket("account.set-storage", {name:row.username,created_at:row.created_at,
          storage_bytes,upload_bytes_per_second,...more});
        if (!current()) return;
        if (!reply.ok) throw reply.error;
        Object.assign(row,reply.result);
        render();
        note.textContent = L("已保存　","Saved　") + note.textContent;
      } catch (e) {
        if (current() && e.code !== "cancelled") note.textContent = L("未保存，请刷新后重试。","Not saved. Refresh and try again.");
      } finally { btn.disabled = select.disabled = size.disabled = rate.disabled = false; }
    };
  } catch {
    if (current()) host.textContent = L("无法读取工作区用量。","Cannot read workspace usage.");
  }
}

async function accountAction(action, name) {
  if (!canManageAccounts()) return;
  const target = state.accounts.find(row => row.username === name);
  if (action !== "create" && (!target || target.is_owner || (target.role === "admin" && !state.account?.is_owner))) return;
  if (action === "delete" && !window.confirm(L(`确定删除账户 ${name} 吗？`, `Delete account ${name}?`))) return;
  if (action === "transfer-owner" && !window.confirm(L(`将唯一的所有者权限移交给 ${name}？`, `Transfer ownership to ${name}?`))) return;
  const args = action === "create" ? {name} : {name,created_at:target.created_at};
  if (action === "set-role") args.role = target.role === "admin" ? "user" : "admin";
  const op = ++state.accountOpSeq;
  const epoch = state.sessionEpoch;
  state.accountDetail = { key: "account.actionLoading", params: { action, name } };
  renderAccountDetail();
  try {
    const outcome = await commandWithTicket("account." + action, args);
    if (!accountOperationCurrent(op, epoch, action)) return;
    if (!outcome.ok) {
      state.accountDetail = errorNotice(outcome.error || { code: "error", message: "account action failed" });
      renderAccountDetail();
      return;
    }
    if (action === "create") {
      state.accountDetail = {ephemeral:true};
      const detail = $("#account-detail");
      detail.hidden = false;
      detail.textContent = L(`已创建普通用户 ${name}。请保存一次性显示的密码 ${generatedPassword(outcome)}`,
        `Created user ${name}. Save this password now. ${generatedPassword(outcome)}`);
      await loadAccounts();
      return;
    }
    if (action === "transfer-owner") {
      state.account.is_owner = false;
      await refreshCatalog();
      if (!accountOperationCurrent(op, epoch)) return;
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
    else state.accountDetail = errorNotice(error);
    renderAccountDetail();
  }
}

async function resetAccount(name) {
  const target = state.accounts.find(row => row.username === name);
  if (!target || target.is_owner || (target.role === "admin" && !state.account?.is_owner)) return;
  if (!canManageAccounts()) { syncAccountOwnerGate(); return; }
  if (!window.confirm(L(`确定重置账户 ${name} 的密码吗？`, `Reset password for ${name}?`))) return;
  const op = ++state.accountOpSeq;
  const epoch = state.sessionEpoch;
  state.accountDetail = { key: "account.resetting" };
  renderAccountDetail();
  try {
    const document = await commandWithTicket("account.reset", {name, created_at:target.created_at});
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
  $("#token-all-note").hidden = preset !== "all";
}

function renderTokenRows() {
  if (!Array.isArray(state.keys)) return;
  const status = $("#token-status");
  const rows = $("#token-rows");
  const listError = state.tokenListError;
  const service = $("#personal-mcp-status");
  const capability = state.mcpService?.capability;
  const endpoint = $("#personal-mcp-endpoint");
  if (endpoint) {
    endpoint.hidden = !capability?.available;
    endpoint.textContent = capability?.available ? studioMcpUrl() : "";
    const hint = $("#mcp-mapping-hint");
    hint.hidden = !capability?.available;
    hint.textContent = L("使用端口转发或反向代理时，请核对 MCP 地址。", "Check the MCP address if you use port forwarding or a reverse proxy.");
  }
  if (service) {
    service.textContent = !state.tokensLoaded ? "" :
      !capability ? L("暂时无法读取 MCP 服务状态。", "MCP status is unavailable.") :
      !capability.available ? L("当前服务未启用 MCP。", "MCP is unavailable on this server.") :
      L("每个 MCP 密钥可独立连接。", "Each MCP key connects independently.");
  }
  if (!state.tokensLoaded) {
    if (status && status.dataset.ownerGate !== "1") {
      status.hidden = false;
      status.textContent = listError
        ? tokenListErrorText(listError)
        : L("正在读取个人密钥…", "Loading personal keys…");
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
      status.textContent = state.keys.length ? "" : L("尚未签发个人密钥。", "No personal keys issued.");
    }
  }
  if (!rows) return;
  rows.innerHTML = state.keys.map((row) => {
    const revoked = Boolean(row.revoked);
    const expired = tokenExpired(row);
    const usable = !revoked && !expired;
    const stateLabel = revoked ? L("已撤销", "revoked") : (expired ? L("已过期", "expired") : L("有效", "active"));
    const expires = row.expires_at
      ? `<td data-no-i18n>${esc(row.expires_at)}</td>`
      : `<td>${esc(L("永久", "never"))}</td>`;
    const actions = [];
    if (usable) {
      actions.push(`<button class="ghost" type="button" data-revoke="${esc(row.key_id)}">${esc(L("撤销", "Revoke"))}</button>`);
    }
    return `
    <tr>
      <td data-no-i18n>${esc(row.kind?.toUpperCase())} · ${esc(row.name)}<br><code>${esc(row.key_id || "")}</code></td>
      <td data-no-i18n>${esc(row.sub || "")}</td>
      <td class="token-scope" data-no-i18n>${esc(row.scope === "@all" ? L("当前账户全部权限", "All current account permissions") : row.scope || "*")}</td>
      <td data-no-i18n>${esc(row.created_at || "")}</td>
      ${expires}
      <td>${esc(stateLabel)}</td>
      <td>${actions.join(" ")}</td>
    </tr>`;
  }).join("");
}

function syncTokenOwnerGate() {
  const allowed = canManageTokens();
  $("#profile-mcp").hidden = !allowed;
  const issueForm = $("#token-issue-form");
  const issue = $("#token-issue");
  const refresh = $("#refresh-tokens");
  const revoked = $("#token-show-revoked");
  const detail = $("#token-detail");
  const status = $("#token-status");
  if (issueForm) issueForm.hidden = !allowed;
  if (issue) issue.hidden = !allowed;
  if (refresh) refresh.disabled = !allowed;
  if (revoked) revoked.disabled = !allowed;
  $("#token-account").value = allowed ? state.account.username : "";
  if (!allowed) {
    // Fail closed synchronously. Every token read/mutation and every cached
    // token/mcp detail of the previous role or session is now stale.
    state.tokensLoadSeq += 1;
    state.tokenOpSeq += 1;
    state.tokenGeneration += 1;
    state.keys = [];
    state.tokensLoaded = false;
    state.mcpService = null;
    $("#personal-mcp-status").textContent = "";
    state.tokenListError = null;
    state.tokenDetail = null;
    hideMcpClientConfig();
    if (detail) { detail.hidden = true; detail.textContent = ""; }
    const rows = $("#token-rows");
    if (rows) rows.innerHTML = "";
    if (status) {
      status.hidden = false;
      status.textContent = L(
        "登录后可管理自己的 MCP 令牌。",
        "Sign in to manage your own MCP tokens."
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
  if (!canManageTokens()) return;
  const seq = ++state.tokensLoadSeq;
  const epoch = state.sessionEpoch;
  state.tokenListError = null;
  renderTokenRows();
  let document, service, apiKeys;
  try {
    [document, service, apiKeys] = await Promise.all([
      runQuery("mcp-token.list", { all: $("#token-show-revoked").checked }),
      api("/api/mcp-service", {cache:"no-store"}).catch(() => null),
      runQuery("api-token.list", { all: $("#token-show-revoked").checked }),
    ]);
  } catch (error) {
    if (seq !== state.tokensLoadSeq || epoch !== state.sessionEpoch || !canManageTokens()) return;
    state.mcpService = null;
    state.tokenListError = noticeError(error);
    renderTokenRows();
    return;
  }
  if (seq !== state.tokensLoadSeq || epoch !== state.sessionEpoch || !canManageTokens()) return;
  state.keys = [...(document.keys || []), ...(apiKeys.keys || [])];
  state.mcpService = service;
  state.tokensLoaded = true;
  state.tokenListError = null;
  renderTokenRows();
}

function tokenOperationCurrent(op, epoch) {
  return op === state.tokenOpSeq && epoch === state.sessionEpoch && canManageTokens();
}

function hideMcpClientConfig() {
  const card = $("#token-client-config");
  const text = $("#token-client-config-text");
  const copy = $("#token-copy-config");
  if (card) card.hidden = true;
  if (text) text.textContent = "";
  if (copy) { copy.disabled = true; copy.textContent = L("复制配置", "Copy config"); }
}

function isLocalEndpoint(url) {
  const host = new URL(url).hostname;
  return host === "localhost" || host === "[::1]" || /^127\.\d+\.\d+\.\d+$/.test(host);
}

function studioUrl(row) {
  if (isLocalEndpoint(row.url) && location.protocol === "https:") {
    const path = studioPrefix() || new URL(row.url).pathname.replace(/\/$/, "");
    return location.origin + path;
  }
  return row.url;
}

function studioMcpUrl(issuedUrl) {
  if (state.listeners?.studio) return studioUrl(state.listeners.studio).replace(/\/$/, "") + "/mcp";
  const endpoint = issuedUrl || state.mcpService?.capability?.endpoint;
  if (endpoint?.startsWith("https://") && !isLocalEndpoint(endpoint)) return endpoint;
  return new URL("mcp", location.href).href;
}

function renderMcpClientConfig(token, issuedUrl, kind="mcp") {
  const card = $("#token-client-config");
  const text = $("#token-client-config-text");
  const copy = $("#token-copy-config");
  if (!card || !text || !token) { hideMcpClientConfig(); return; }
  const config = kind === "api" ? {
    url: studioMcpUrl().replace(/\/mcp$/, "/api/execute"), headers:{Authorization:`Bearer ${token}`}
  } : {mcpServers: {operonsi: {
    type: "http", url: studioMcpUrl(issuedUrl), headers: {Authorization: `Bearer ${token}`}
  }}};
  text.textContent = JSON.stringify(config, null, 2);
  card.hidden = false;
  if (copy) { copy.disabled = false; copy.textContent = L("复制配置", "Copy config"); }
}

async function copyMcpClientConfig() {
  const text = $("#token-client-config-text");
  const copy = $("#token-copy-config");
  const value = text ? text.textContent || "" : "";
  if (!value) return;
  const copied = await copyText(value);
  if (copy) copy.textContent = copied ? L("已复制", "Copied") : L("复制失败，请手动选择配置文本", "Copy failed; select the configuration text manually");
}

async function copyText(value) {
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
  return copied;
}

async function issueToken() {
  if (!canManageTokens()) { syncTokenOwnerGate(); return; }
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
    const kind = $("#token-kind").value;
    const document = await executeCommand(kind + "-token.issue", {account, scope, expires, name:$("#token-name").value.trim()});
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
    renderMcpClientConfig(issued.key, issued.mcp_config?.mcpServers?.operonsi?.url, issued.kind);
  } catch (error) {
    if (!tokenOperationCurrent(op, epoch)) return;
    hideMcpClientConfig();
    state.tokenDetail = errorNotice(error);
    renderTokenDetail();
  }
}

async function revokeToken(keyId) {
  if (!canManageTokens()) { syncTokenOwnerGate(); return; }
  const kind = state.keys.find(item => item.key_id === keyId)?.kind;
  if (!kind || !window.confirm(L(`确定撤销 ${kind.toUpperCase()} 密钥 ${keyId} 吗？`, `Revoke ${kind.toUpperCase()} key ${keyId}?`))) return;
  const op = ++state.tokenOpSeq;
  const epoch = state.sessionEpoch;
  state.tokenGeneration += 1;
  hideMcpClientConfig();
  state.tokenDetail = { key: "token.revoking" };
  renderTokenDetail();
  try {
    const document = await executeCommand(kind + "-token.revoke", { key_id: keyId });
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
  saved: null, conflict: null, capsule: null, busy: false, loading: false, ready: null, request: 0,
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

// docs/protocol/graph.md — each tab has one durable draft and independent local undo.
const canvasTabs = (() => {
  const rows = new Map(), cache = new Map(), numbers = new Map();
  let nextNumber = 1;
  function tabLabel(row) {
    if (!numbers.has(row.canvas_id)) numbers.set(row.canvas_id,nextNumber++);
    return row.name.trim() || L("未命名图 ","Untitled ") + numbers.get(row.canvas_id);
  }
  function titleChanged() {
    if (!active) return;
    const tab = $("#canvas-tab-list").querySelector('[aria-selected="true"]');
    if (!tab) return;
    const title = tabLabel({canvas_id:active, name:$("#canvas-name").value});
    tab.textContent = title;
    tab.nextElementSibling.setAttribute("aria-label", L("关闭画布 ","Close canvas ") + title);
    tab.title = title + " · " + $("#canvas-graph-id").value;
  }
  let active = "", timer, epoch, chain = Promise.resolve(), pending = null, conflict = false;
  const valid = e => e === epoch && e === state.sessionEpoch && state.token;
  const uid = () => Array.from(crypto.getRandomValues(new Uint8Array(16)), n => n.toString(16).padStart(2,"0")).join("");
  const snapshot = () => ({graph_id:$("#canvas-graph-id").value, name:canvasState.originalName ?? $("#canvas-name").value, ...canvasSnapshot()});
  const blocked = () => canvasState.busy || canvasState.drag || canvasState.pan || canvasState.link ||
    document.querySelector("#server-input-picker[open],#canvas-review-dialog[open]");
  const note = text => {
    const el = $("#canvas-tab-status");
    el.textContent = el.title = text;
    $("#canvas-tab-fork").hidden = $("#canvas-tab-fetch").hidden = !conflict;
  };
  function draw() {
    const list = $("#canvas-tab-list");
    const key = JSON.stringify([active,L("图","Graph"),Array.from(rows.values(), r=>[r.canvas_id,r.graph_id,r.name])]);
    if (list.dataset.key === key) return;
    list.dataset.key = key;
    list.replaceChildren();
    for (const row of rows.values()) {
      const id = row.canvas_id, wrap = document.createElement("div");
      const button = document.createElement("button"), close = document.createElement("button");
      button.type = close.type = "button";
      button.setAttribute("role","tab");
      button.dataset.canvasId = id;
      button.setAttribute("aria-selected",String(id === active));
      button.textContent = id === active ? tabLabel({...row,name:$("#canvas-name").value}) : tabLabel(row);
      button.title = button.textContent + " · " + row.graph_id;
      if (id === active) $("#canvas-name").placeholder = tabLabel({...row,name:""});
      close.textContent = "×";
      close.setAttribute("aria-label",L("关闭画布 ","Close canvas ") + button.textContent);
      button.onclick = () => enqueue(e=>switchTo(e,id));
      button.ondblclick = () => {
        if (id === active) $("#canvas-name").select();
      };
      close.onclick = () => enqueue(e=>closeTab(e,id));
      wrap.append(button,close);
      list.append(wrap);
    }
    const current = list.querySelector("[aria-selected=true]");
    if (current && current.offsetLeft + current.offsetWidth > list.scrollLeft + list.clientWidth) list.scrollLeft = current.offsetLeft;
    else if (current && current.offsetLeft < list.scrollLeft) list.scrollLeft = current.offsetLeft;
  }
  function remember() {
    if (!active) return;
    const prev = cache.get(active);
    prev.local = Object.fromEntries(["history","future","saved","selected","conflict","capsule","checked"].map(k=>[k,canvasState[k]]));
    prev.draft = snapshot();
  }
  function display(row, local = null) {
    const {draft:d,canvas_id:id} = row;
    canvasRuns.close();
    canvasRuns.clearSelection();
    pending = null;
    conflict = false;
    active = id;
    Object.assign(canvasState,{history:[],future:[],saved:null,conflict:null,capsule:null,checked:null,
      selected:null,pan:null,drag:null,link:null},local || {});
    canvasState.originalName = /[\r\n]/.test(d.name) ? d.name : null;
    $("#canvas-name").value = d.name.replace(/\r\n?|\n/g," ");
    $("#canvas-graph-id").value = d.graph_id.trim() ? d.graph_id : "graph_" + id.slice(3);
    $("#canvas-identity-panel").hidePopover();
    canvasResult("");
    canvasStatus("","");
    canvasRestore(d);
    if (local?.selected) {
      canvasState.selected = local.selected;
      renderCanvas();
      renderCanvasInspector();
    }
    canvasSyncHistoryButtons();
    canvasSyncActions();
    rows.set(id,row);
    cache.set(id,{...row,clean:JSON.stringify(snapshot())});
    note(L("已同步","Synced") + " · " + row.sequence);
    draw();
    // A poll may already have drawn this sequence while the editor still held the previous name.
    titleChanged();
  }
  function diverged() {
    conflict = true;
    note(L("草稿有新版本，已保留本地修改","New draft version. Edits retained."));
    return false;
  }
  async function flush(e) {
    if (conflict || blocked()) return false;
    if (!active) return true;
    const old = cache.get(active);
    const d = snapshot(), text = JSON.stringify(d);
    if (!pending && text === old.clean) return true;
    if (!pending) pending = {canvas_id:active,base:old.sequence,request_id:uid(),draft:d};
    const sending = pending;
    const encoded = JSON.stringify(sending.draft);
    try {
      const row = await runQuery("canvas.update",sending);
      if (!valid(e)) return false;
      pending = null;
      if (row.closed || row.accepted_sequence !== row.sequence) return diverged();
      rows.set(active,row);
      cache.set(active,{...row,clean:encoded});
      draw();
      note(L("已同步","Synced") + " · " + row.sequence);
      return !blocked() && encoded === JSON.stringify(snapshot());
    } catch (err) {
      if (!valid(e)) return false;
      if (["revision_conflict","not_found","request_conflict"].includes(err.code)) return diverged();
      if (err.status && err.status < 500 || err.code === "invalid_argument") pending = null;
      throw err;
    }
  }
  async function switchTo(e,id,force = false) {
    if (blocked() || (!force && active === id)) return;
    if (!force && !(await flush(e))) return;
    if (!valid(e)) return;
    const before = JSON.stringify(snapshot());
    const row = await runQuery("canvas.get",{canvas_id:id});
    if (!valid(e) || blocked() || before !== JSON.stringify(snapshot())) return;
    if (id !== active) remember();
    const prev = cache.get(id);
    if (!force && prev?.sequence === row.sequence) display({...row,draft:prev.draft},prev.local);
    else display(row);
  }
  async function create(e,fork=false,duplicate=false,visit=undefined) {
    const stale = () => visit !== undefined && visit !== state.routeEpoch;
    if (blocked() || (!fork && !await flush(e)) || !valid(e) || stale()) return;
    const d = snapshot();
    const body = {request_id:uid()};
    if (fork) body.draft = d;
    if (duplicate) body.draft = {...d,graph_id:"",name:d.name.trim() ? d.name + L(" 副本"," copy") : ""};
    const row = await runQuery("canvas.create",body);
    if (!valid(e)) return;
    rows.set(row.canvas_id,row);
    if (stale() || blocked() || JSON.stringify(snapshot()) !== JSON.stringify(d)) return draw();
    if (fork) cache.delete(active);
    else remember();
    display(row);
    return true;
  }
  function openFile(doc) {
    const tab = active, visit = state.routeEpoch;
    return enqueue(async e => {
      if (!tab || tab !== active || visit !== state.routeEpoch || blocked() || $("#page-canvas").hidden) return;
      if (canvasState.nodes.length || canvasState.history.length || canvasState.future.length ||
          canvasState.saved || $("#canvas-name").value.trim() ||
          !["canvas_graph", "graph_" + active.slice(3)].includes($("#canvas-graph-id").value)) {
        if (!await create(e,false,false,visit)) return;
      }
      if (valid(e) && visit === state.routeEpoch && !blocked() && !$("#page-canvas").hidden) openCanvasDocument(doc);
    });
  }
  async function closeTab(e,id) {
    if (blocked() || !await flush(e) || !valid(e)) return;
    const row = rows.get(id);
    if (!row) return;
    if (!confirm(L("关闭画布将放弃未保存为图的修改，已保存的图和运行会保留。","Close this draft and discard unsaved edits? Saved graphs and runs are retained."))) return;
    const pane = $("#page-canvas");
    pane.inert = true;
    try {
      await runQuery("canvas.close",{canvas_id:id,base:row.sequence,request_id:uid()});
      if (!valid(e)) return;
      cache.delete(id);
      rows.delete(id);
      numbers.delete(id);
      if (active === id) {
        active = "";
        if (rows.size) await switchTo(e,rows.keys().next().value);
        else await create(e);
      }
      draw();
    } finally { if (valid(e)) pane.inert = canvasState.busy || canvasState.loading; }
  }
  async function poll(e) {
    if (blocked() || !await flush(e) || !valid(e)) return;
    if ($("#page-canvas").hidden && active) return;
    const {canvases} = await runQuery("canvas.list");
    if (!valid(e) || blocked()) return;
    if (active && JSON.stringify(snapshot()) !== cache.get(active).clean) return;
    const live = new Set(canvases.map(row => row.canvas_id));
    for (const id of rows.keys()) if (!live.has(id)) {
      rows.delete(id);
      if (id !== active) numbers.delete(id);
    }
    for (const row of canvases) rows.set(row.canvas_id,row);
    for (const id of cache.keys()) if (id !== active && !rows.has(id)) cache.delete(id);
    if (active && !rows.has(active)) {
      rows.set(active,cache.get(active));
      draw();
      return diverged();
    }
    draw();
    if (!active) {
      if (rows.size) await switchTo(e,rows.keys().next().value);
      else await create(e);
    } else if (rows.get(active).sequence !== cache.get(active).sequence) await switchTo(e,active,true);
  }
  function enqueue(fn) {
    const e = epoch;
    chain = chain.then(()=>valid(e) && fn(e)).catch(err=>{
      if (!valid(e)) return;
      if (err.status === 401) return signOutLocal();
      note(L("未同步 · ","Unsynced · ") + b80ErrorBrief(err));
    });
    return chain;
  }
  function schedule(e) {
    if (valid(e)) timer = setTimeout(()=>enqueue(poll).finally(()=>schedule(e)),850);
  }
  function reset() {
    clearTimeout(timer);
    timer = null;
    epoch = undefined;
    active = "";
    conflict = false;
    pending = null;
    chain = Promise.resolve();
    rows.clear();
    cache.clear();
    numbers.clear();
    nextNumber = 1;
    note("");
    draw();
  }
  async function start() {
    if (epoch === state.sessionEpoch) {
      draw();
      return enqueue(poll);
    }
    reset();
    const e = epoch = state.sessionEpoch;
    const add = $("#canvas-tab-new"), fork = $("#canvas-tab-fork"), reload = $("#canvas-tab-fetch");
    add.title = L("新建画布","New canvas");
    add.onclick = () => enqueue(v=>create(v));
    $("#canvas-duplicate").onclick = () => enqueue(v=>create(v,false,true));
    fork.textContent = L("保留为新画布","Keep as new tab");
    fork.onclick = () => enqueue(v=>create(v,true));
    reload.textContent = L("重取","Reload");
    reload.onclick = () => {
      if (confirm(L("放弃本地修改并重新载入？","Discard pending edits and reload?"))) enqueue(async v=>{
        if (!(await runQuery("canvas.list")).canvases.some(r=>r.canvas_id===active)) {
          if (!valid(v)) return;
          active = "";
          pending = null;
          conflict = false;
          return poll(v);
        }
        if (valid(v)) return switchTo(v,active,true);
      });
    };
    await enqueue(poll);
    if (valid(e)) schedule(e);
  }
  return {start, reset, id:()=>active, flush:()=>enqueue(flush), openFile, titleChanged};
})();

function resetCanvasSession() {
  document.querySelectorAll("dialog.personal-picker,dialog.personal-mail").forEach(dialog=>dialog.close());
  canvasTabs.reset();
  $("#server-input-picker")?.close();
  canvasRuns.reset();
  canvasState.request++;
  canvasState.catalogRequest++;
  canvasState.loading = false;
  canvasState.ready = null;
  canvasState.catalog = null;
  canvasState.palette = catalogDefaults();
  for (const id of ["sources","pages"]) {
    const box = $("#canvas-" + id);
    box.onclick = box.onchange = null;
    box.replaceChildren();
    box.hidden = true;
  }
  canvasState.saved = canvasState.conflict = canvasState.capsule = canvasState.pan = null;
  canvasState.operators = [];
  canvasState.seq = 1;
  canvasState.view = {x: 0, y: 0, zoom: 1};
  canvasState.busy = false;
  $("#canvas-identity-panel").hidePopover();
  $("#canvas-graph-id").value = "";
  $("#canvas-name").placeholder = "";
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
  const page = $("#page-canvas");
  // Lock synchronously on navigation. The previous catalog still describes the draft
  // while the tab synchronizes, but its controls cannot accept a new edit.
  canvasState.loading = true;
  page.inert = true;
  $("#canvas-palette").textContent = L("正在加载算子…","Loading operators…");
  try {
    await canvasTabs.start();
    if (request !== canvasState.catalogRequest) return;
    canvasRuns.restore();
    await refreshCanvasGraphPool();
    if (request !== canvasState.catalogRequest) return;
    const catalog = await runQuery("analysis.discover");
    if (request !== canvasState.catalogRequest) return;
    if (!Array.isArray(catalog.operators) || !catalog.operators.every(validOperator)) throw new Error("Invalid operator catalog");
    canvasState.operators = catalog.operators.map(op => ({
      ...op, id: op.operator_id, description: operatorDescription(catalog, op),
    }));
    canvasState.catalog = catalog;
    canvasState.catalogFailed = false;
    canvasState.inputLimit = catalog.max_inputs_json_bytes;
  } catch (error) {
    if (request !== canvasState.catalogRequest) return;
    canvasState.operators = [];
    canvasState.catalog = null;
    canvasState.catalogFailed = true;
    canvasResult(b80ErrorBrief(error));
  } finally {
    if (request === canvasState.catalogRequest) {
      canvasState.loading = false;
      page.inert = canvasState.busy;
    }
  }
  renderCanvasPalette();
  renderCanvas();
  renderCanvasInspector();
  canvasSyncActions();
}

function renderCanvasPalette() {
  const host = $("#canvas-palette");
  const {palette, catalog} = canvasState;
  catalogSource("canvas", catalog, palette, renderCanvasPalette);
  const matches = operatorSearch($("#canvas-search").value, canvasState.operators);
  const rows = canvasState.operators.filter(op => inCatalogGroup(catalog, palette, op) &&
    matches(op, op.description));
  const {page, pages, visible} = catalogPage(palette, rows, 16);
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
  const empty = canvasState.catalogFailed ? L("算子目录加载失败。","Could not load the operator catalog.")
    : !canvasState.catalog ? L("正在加载算子…","Loading operators…")
    : canvasState.operators.length ? L("未找到匹配的算子。","No matching operators.")
    : L("暂无可选算子。可安装算子库开始编排，或打开已有胶囊复算。",
        "No operators available. Install a library to build graphs, or open a capsule to rerun it.");
  host.innerHTML = `${palette.source === "reader" ? `<p class="muted small">${L("先选择读取器，再从它的输入端口选择服务器文件。",
      "Choose a reader, then select a server file at its input port.")}</p>` : ""}
    ${canvasState.catalog?.ambiguous_operators?.length ? `<p class="error-text small">${esc(operatorConflict(canvasState.catalog))}</p>` : ""}
    ${visible.map(op => `<button type="button" class="palette-item" ${catalogRole(op) === "invalid" || !op.python_runtime || missingValidation(catalog, op) ? "disabled" : 'draggable="true"'} data-operator="${esc(op.operator_id)}"
      data-library="${esc(op.library_id)}" data-version="${esc(op.library_version)}"
      title="${esc([bindingLabel(op),op.description?.[currentLanguage()]].filter(Boolean).join(" · "))}">
      <span class="palette-head">${operatorIconHtml(op)}<span class="palette-name" data-no-i18n>${esc(catalogName(op.library_id, op.operator_id))}</span></span>
      <span class="palette-id">${esc([libraryLabel(op), operatorScope(canvasState.catalog, op)].filter(Boolean).join(" · "))}</span>
      <small class="form-counts">${formLabel(op)}</small></button>`).join("") ||
      `<p class="muted small">${empty}</p>`}`;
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

function canvasBindFile(raw, file) {
  if (!file) {
    raw.inputRef = {};
    raw.file = raw.title + ".txt";
    canvasDiscardBuild();
    canvasStatus("已解除文件绑定。", "File unbound.");
    return;
  }
  if (raw.autoFile) {
    const leaf = file.path.split(/[\\/]/).pop();
    if (leaf && leaf.trim() === leaf && !/[<>:"/\\|?*\x00-\x1f\x7f]/.test(leaf) &&
        !leaf.endsWith(".") && !/^(con|prn|aux|nul|conin\$|conout\$|(?:com|lpt)[0-9¹²³])$/i.test(leaf.split(".")[0].trim()) &&
        new TextEncoder().encode(leaf).length <= 255) raw.file = leaf;
  }
  raw.inputRef = {server:file};
  canvasDiscardBuild();
  canvasStatus("已选择服务器文件。打包时将再次核验路径和内容。", "Server file selected. Its path and content will be rechecked when building.");
}

function canvasPortInput(reader, port) {
  const source = canvasBindings(reader)[port];
  return canvasState.nodes.find(item => item.raw && item.key === source);
}

function canvasReaderInput(reader, port, file) {
  const spec = canvasSpec(reader);
  if (canvasState.busy || !canvasState.nodes.includes(reader) ||
      catalogRole(spec) !== "reader" || spec.inputs[port] !== "text") return;
  let raw = canvasPortInput(reader, port);
  if (!file && !raw) return;
  canvasPushHistory();
  // Selecting a new file for one port must leave other consumers of a shared input unchanged.
  const shared = raw && canvasState.edges.filter(edge => edge.from === raw.key).length > 1;
  if (!file && shared) {
    canvasState.edges = canvasState.edges.filter(edge => edge.to !== reader.key || edge.to_input !== port);
    renderCanvas();
    renderCanvasInspector();
    return;
  }
  if (!raw || shared) {
    let i = 1;
    // Logical IDs travel with exchanged graphs. Keep them independent of file names and formats.
    while (canvasState.nodes.some(node => node.key === "input.source" + i)) i++;
    const id = "source" + i;
    raw = {raw:true, inputRef:{}, key:"input." + id, title:id, file:id + ".txt", autoFile:true, ...canvasNextPoint()};
    canvasState.nodes.push(raw);
    canvasState.edges = canvasState.edges.filter(edge => edge.to !== reader.key || edge.to_input !== port);
    canvasState.edges.push({from:raw.key, output:"", to:reader.key, to_input:port});
  }
  canvasBindFile(raw, file);
  renderCanvas();
  renderCanvasInspector();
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
    const selection = readerSelection(node, input);
    if (other.raw && other.inputRef.server && selection &&
        !acceptsReaderFile(other.inputRef.server.path, [selection])) continue;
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
    const name = node.raw ? node.file || node.title : catalogName(node.operator.library_id, node.title);
    const paramCount = Object.keys(node.params || {}).length;
    const subtitle = node.raw ? node.title : [node.key, libraryLabel(node.operator),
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
  let selection, pasted;
  area.onpaste = event => { pasted = event.clipboardData?.getData("text/plain"); };
  area.onbeforeinput = event => {
    selection = {start:area.selectionStart, end:area.selectionEnd,
      pasted:event.inputType === "insertFromPaste" ? pasted : null};
    pasted = null;
  };
  return (previous, event) => {
    const bounds = selection;
    selection = null;
    const after = area.value;
    if ((!previous?.includes("\r") && !bounds?.pasted?.includes("\r")) || (!bounds && !event.inputType)) return after;
    previous ??= "";
    const before = previous.replace(/\r\n?/g, "\n");
    if (before === after && !bounds?.pasted) return previous;
    // Limit both matches to the unselected text, even among identical lines.
    let start = 0, end = before.length, next = after.length;
    const left = bounds ? Math.min(bounds.start, area.selectionStart) : before.length;
    while (start < left && start < next && before[start] === after[start]) start++;
    const right = Math.max(start, bounds?.end ?? 0);
    while (end > right && next > start && before[end - 1] === after[next - 1]) {
      end--;
      next--;
    }
    const changed = after.slice(start, next);
    const inserted = bounds?.pasted?.replace(/\r\n?/g, "\n") === changed ? bounds.pasted : changed;
    // Each CRLF occupies one more UTF-16 unit than its textarea representation.
    for (let i = previous.indexOf("\r\n"); i >= 0 && i < end; i = previous.indexOf("\r\n", i + 2)) {
      if (i < start) start++;
      end++;
    }
    return previous.slice(0, start) + inserted + previous.slice(end);
  };
}

function serverFileControl(id) {
  return `<span class="canvas-file-control" data-no-i18n>
    <button id="${id}" type="button" class="canvas-file-action ghost" aria-haspopup="dialog">${L("选择文件","Choose file")}</button>
    <span class="canvas-file-status" aria-live="polite">${L("未选择文件","No file selected")}</span></span>`;
}

function syncServerFile(field) {
  if (!field) return;
  field.textContent = L("选择文件", "Choose file");
  const label = field.nextElementSibling;
  label.textContent = label.title = field.value || L("未选择文件","No file selected");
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
    host.insertAdjacentHTML("beforeend", serverInputControl(""));
    bindReaderPath(host.querySelector("[data-reader-port]"), node);
    return;
  }
  const spec = canvasSpec(node);
  if (!spec) {
    const text = document.createElement("p");
    text.textContent = L("此实现不可用，请检查算子库。", "This implementation is unavailable. Check the library.");
    host.appendChild(text);
    return;
  }
  const tableReader = ["2.7.0", "2.7.1"].some(library_version => sameBinding(spec, {
    library_id:"operonsi-seed", library_version, operator_id:"operonsi-seed.read_table",
  })) && !!canvasState.catalog.form_info && !operatorBindingIssue(canvasState.catalog, [spec]);
  const columnTitles = tableReader ? {
    format:L("文件格式", "File format"), column_names:L("无表头列名", "Headerless column names"),
    columns:L("数值测量列", "Numeric columns"), info_columns:L("文本注释列", "Text annotations"),
    representation:L("数据表示", "Value type"),
  } : null;
  const bindings = canvasBindings(node);
  const inputs = Object.entries(spec.inputs).map(([name,type]) => {
    if (type === "text" && catalogRole(spec) === "reader") return serverInputControl(name);
    const bound = Object.hasOwn(bindings, name) ? bindings[name] : undefined;
    const choices = canvasSources(node, name);
    if (bound && !choices.has(bound)) choices.set(bound, null);
    return `<label class="field">${esc(name)} · ${esc(type)}
      <select data-connection="${esc(name)}"><option value="">${L("连接上游", "Connect upstream")}</option>
      ${Array.from(choices.keys(), key => `<option data-no-i18n value="${esc(key)}" ${bound === key ? "selected" : ""}>${esc(key)}</option>`).join("")}
      </select></label>`;
  });
  const parameters = Object.entries(spec.parameters);
  if (tableReader) parameters.sort(([a], [b]) => Number(b === "format") - Number(a === "format"));
  const fields = parameters.map(([name, field]) =>
    canvasFieldHtml(node, name, field, field.required, spec.description?.parameter_help?.[name], columnTitles?.[name]));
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
  for (const field of host.querySelectorAll("[data-reader-port]")) bindReaderPath(field, node);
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
      const isColumn = (tableReader && ["column_names", "columns", "info_columns"].includes(name)) ||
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
  const graph = graphOnly ? reply : reply.result?.graph ?? reply.result?.draft;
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

function syncTableColumns(host, node) {
  const names = host.querySelector('[data-param="column_names"]');
  if (names && canvasTableLayout(node, "format")) {
    names.closest(".canvas-parameter").hidden = !["csv_no_header", "tsv_no_header"].includes(node.params.format)
      && node.params.column_names === undefined;
  }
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
  const hint = canvasTableLayout(node, name) ? "" : help?.[currentLanguage()] || field.description;
  const annotation = annotationNameHelp(canvasState.catalog, canvasSpec(node), name);
  if (type === "boolean") {
    return `<div class="canvas-parameter boolean-parameter">
      <label class="boolean-field">${control}<span class="field-label" title="${label}">${label}</span></label>${reset}
      ${hint ? `<small class="muted">${esc(hint)}</small>` : ""}${annotation}</div>`;
  }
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
  if (name === "format") {
    for (const field of $("#canvas-inspector").querySelectorAll("[data-reader-port]")) bindReaderPath(field, node);
  }
}

function canvasRemove(nodeKey) {
  canvasPushHistory();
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
    ...(name.trim() ? {name} : {}),
    layout: Object.fromEntries(canvasState.nodes.map(n => [n.key, {x:n.x, y:n.y}])),
    inputs: Object.fromEntries(inputs.map(node => [node.title, {type: "text"}])),
    nodes: nodes.map(node => ({
      id: node.key, operator: operatorBinding(node.operator),
      inputs: canvasBindings(node), params: node.params,
    })),
    outputs: Object.fromEntries(outputs),
  };
}

function canvasSyncActions() {
  const {busy, saved, nodes, conflict} = canvasState;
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
  const mismatch = nodes.some(node => node.raw && node.inputRef.server &&
    !acceptsReaderFile(node.inputRef.server.path, inputReaders(node)));
  const editingPath = nodes.some(node => pathDrafts.get(node)?.size);
  const valid = !editingPath && !mismatch && nodes.some(node => !node.raw) &&
    nodes.every(node => node.idDraft === undefined && node.draft === undefined && !Object.keys(node.invalidFields || {}).length &&
      (node.raw || canvasSpec(node)));
  let pristine = false;
  if (saved && !editingPath) {
    try {
      pristine = saved.snapshot === JSON.stringify(canvasDocument()) &&
        saved.selections === JSON.stringify(canvasSelectedFiles());
    } catch { /* invalid draft */ }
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
  binding.hidden = !issue && !incompatible && !mismatch;
  binding.textContent = mismatch ? L("文件格式与读取器不一致。请更换文件或修改格式。", "File format mismatch. Change the file or the reader format.") :
    incompatible ? L("此修订包含旧端口、连线或输出，仅供查看。", "This revision has legacy ports, connections or outputs. View only.") :
    issue ? L(...issue.message) : "";
  $("#canvas-build").disabled = busy || !valid || incompatible || !pristine || Boolean(issue?.blocked) || Boolean(conflict) ||
    nodes.some(node => node.raw && !isServerInput(node.inputRef.server));
  $("#canvas-use").disabled = busy || !canvasState.capsule;
  $("#canvas-check").disabled = busy || !pristine || incompatible || Boolean(issue?.blocked) || Boolean(conflict);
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
  if (Array.isArray(d?.missing_operators) && d.missing_operators.length && d.missing_operators.every(validBinding)) {
    return L("缺少算子，无法导入。请安装以下算子库版本。","Missing operators. Install these library versions.") +
      "\n" + d.missing_operators.map(bindingLabel).join("\n");
  }
  const first = canvasBindingHint(d) ||
    L("图文件未通过校验，已保留当前画布。","Invalid graph file. Your draft was preserved.");
  if (!Array.isArray(d?.additional_errors)) return first;
  const hints = [first, ...d.additional_errors.map(canvasBindingHint).filter(Boolean)];
  const lines = hints.map((hint, i) => `${i + 1}. ${hint}`);
  if (d.truncated) lines.push(L("还有其他错误，请修正后再检查。", "More errors remain. Check again after editing."));
  return lines.join("\n");
}

async function canvasOperation(work) {
  if (canvasState.busy || !state.token) return;
  const epoch = state.sessionEpoch;
  const tab = canvasTabs.id();
  const current = () => epoch === state.sessionEpoch && tab === canvasTabs.id();
  const lock = value => {
    canvasState.busy = value;
    $("#page-canvas").inert = value || canvasState.loading;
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
    const other = await runQuery("analysis.show", {revision: conflict.revision, graph_inputs:true});
    if (!current()) return;
    if (other.graph?.graph_id !== conflict.id || other.revision !== conflict.revision) throw new Error("Invalid revision");
    canvasResult(pretty({graph:other.graph, current_bindings:other.files, pending_bindings:canvasSelectedFiles()}));
    conflict.binding = other.binding_sha256;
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

function canvasSelectedFiles() {
  return Object.fromEntries(canvasState.nodes.filter(n => n.raw && n.inputRef.server)
    .map(n => [n.title, n.inputRef.server]));
}

function saveCanvas(keep = false) {
  return canvasOperation(async current => {
    const doc = canvasDocument();
    const graph = JSON.stringify(doc);
    const id = doc.graph_id;
    const base = keep ? canvasState.conflict.revision :
      canvasState.saved?.id === id ? canvasState.saved.revision : null;
    const outcome = await executeCommand("analysis.save", {graph, files:canvasSelectedFiles(), ...(base ? {base_revision: base,base_binding:(keep ? canvasState.conflict.binding : canvasState.saved?.inputDigest) || undefined} : {create_only:true})});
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
    canvasState.saved = {id, revision, snapshot:graph, selections:JSON.stringify(canvasSelectedFiles()),
      inputDigest:outcome.result.binding_sha256};
    canvasState.checked = null;
    canvasState.conflict = canvasState.capsule = null;
    canvasResult("");
    canvasStatus("已保存图。文件绑定仅保留在当前账户。",
      "Graph saved. File bindings stay in this account.");
    await refreshCanvasGraphPool();
  });
}

function loadCanvasSavedGraph(revision) {
  return canvasOperation(async current => {
    const shown = await runQuery("analysis.show", {revision, graph_inputs:true});
    if (!current()) return;
    const doc = shown.graph;
    if (shown.revision !== revision || !Array.isArray(doc?.nodes) || !doc.nodes.length ||
        !canvasGraphPool.rows.some(row => row.revision === revision && row.graph_id === doc.graph_id)) {
      throw new Error("Invalid graph revision");
    }
    openCanvasDocument(doc, revision, shown.files, shown.binding_sha256);
  });
}

function openCanvasDocument(doc, revision = null, files = {}, inputDigest = null) {
  const nodes = Object.entries(doc.inputs).map(([title, input]) => {
    const server = revision && Object.hasOwn(files, title) ? files[title] : null;
    const file = server ? server.path.split(/[\\/]/).pop() : input.file || title + ".txt";
    return {raw:true, inputRef:server ? {server} : {}, title, key:"input." + title, file, autoFile:true};
  });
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
  Object.assign(canvasState, {nodes, edges, seq:1, history:[], future:[], selected:null, link:null, drag:null,
    capsule:null, conflict:null, saved:null, checked:null});
  const pool = $("#canvas-saved-pool");
  if (pool.matches(":popover-open")) pool.hidePopover();
  $("#canvas-graph-id").value = doc.graph_id;
  // A single-line input strips CR/LF. Keep the exact saved name until the user renames the graph.
  canvasState.originalName = /[\r\n]/.test(doc.name) ? doc.name : null;
  $("#canvas-name").value = (doc.name || "").replace(/\r\n?|\n/g, " ");
  canvasTabs.titleChanged();
  if (doc.layout && nodes.every(n => Object.hasOwn(doc.layout,n.key))) {
    for (const n of nodes) Object.assign(n, doc.layout[n.key]);
    renderCanvas();
    renderCanvasInspector();
    canvasFitView();
  } else canvasAutoLayout(false);
  if (revision) canvasState.saved = {id:doc.graph_id, revision, snapshot:JSON.stringify(canvasDocument()),
    selections:JSON.stringify(canvasSelectedFiles()), inputDigest};
  canvasSyncHistoryButtons();
  canvasResult("");
  if (!revision) {
    canvasStatus("已导入为草稿，请为每个输入重新选择个人工作区文件。", "Imported as a draft. Choose a personal workspace file for each input.");
  } else if (nodes.some(n => n.raw && !n.inputRef.server)) {
    canvasStatus("有输入未绑定或已失效，请在读取器处绑定并保存。",
      "Some inputs are missing or stale. Bind them at the reader and save.");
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
    const path = await choosePersonalDestination("~/graphs/",doc.graph_id + ".opgraph");
    if (!current() || !path) return;
    const file = await runQuery("workspace.save-graph", {graph:JSON.stringify(doc),path});
    if (!current()) return;
    if (file.path !== path || !/^[a-f0-9]{64}$/.test(file.sha256)) throw new Error("Invalid workspace receipt");
    canvasResult(file.path + "\nSHA-256  " + file.sha256);
    canvasStatus("已存入个人工作区，图中不含输入文件名和数据。","Saved to your workspace without input names or data.");
  });
}

async function readPersonalGraph(path) {
  const imported = await runQuery("analysis.import-graph", {}, path);
  if (!imported.graph?.nodes?.length || !imported.inputs || Object.keys(imported.inputs).length)
    throw new Error(L("图未通过验证。","The graph failed verification."));
  return imported.graph;
}

function importCanvasGraph(file) {
  return canvasOperation(async current => {
    const doc = await readPersonalGraph(file.path);
    if (!current() || $("#page-canvas").hidden) return;
    if (canvasState.nodes.length && !window.confirm(L(
      "导入会替换当前画布并清空本地输入。已保存的修订和运行记录会保留。继续吗？",
      "Replace this canvas and clear local inputs? Saved revisions and run records will be kept."))) return;
    if (current()) openCanvasDocument(doc);
  });
}

function canvasInputEntries() {
  return canvasState.nodes.filter(node => node.raw).map(node =>
    [node.title, node.inputRef.server, node.file]);
}

function embeddedSize(entries) {
  // Server-side quoting can increase the final JSON size. Never download a file just to estimate it.
  const text = Object.fromEntries(entries.map(([key]) => [key, ""]));
  return new TextEncoder().encode(JSON.stringify(text)).length +
    entries.reduce((total, [,value]) => total + (isServerInput(value) ? value.bytes : 0), 0);
}

async function freezeStudioGraph(revision, entries, limit = 1024 * 1024, local = false, digest = null) {
  const mode = localInputMode(entries);
  if ((local || entries.length) && mode === "incomplete") throw new Error(localInputHint(entries));
  if (!local && embeddedSize(entries) > limit) {
    throw new Error(L("所有输入合计超过 1 MiB，含 JSON。", "Total input exceeds 1 MiB including JSON."));
  }
  let plan;
  if (entries.length && mode === "selected") {
    if (!assetDigest(digest)) throw new Error(L("请先在图中保存文件绑定。", "Save the file bindings first."));
    plan = await runQuery("analysis.build-files", {revision, files:{}, binding_sha256:digest,
      ...(local ? {local_inputs:true} : {})});
  } else {
    plan = await runQuery("analysis.build-files", {revision, files:{}});
  }
  if (plan.revision !== revision || !/^cap_[a-f0-9]{64}$/.test(plan.capsule_id)) throw new Error("Invalid capsule");
  return plan.capsule_id;
}

function spatialOutput(step, source, value) {
  if (step.operator.library_id !== "operonsi-spatial" ||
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
  const {saved, nodes, inputLimit} = canvasState;
  const inputs = canvasInputEntries();
  const notes = inputs.filter(([,value]) => !isServerInput(value))
    .map(([name]) => L(`请为输入 ${name} 绑定文件。`, `Bind a file for ${name}.`));
  const filled = inputs.length - notes.length;
  const size = embeddedSize(inputs);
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
    const server = inputs.some(([,value]) => isServerInput(value));
    const mode = localInputMode(inputs);
    const selected = inputs.filter(([,value]) => isServerInput(value));
    const addresses = selected;
    canvasResult("");
    canvasReviewShell("check", notes.length ? L("输入待补全","Inputs needed") : L("检查通过","Checks passed"),
      `<p>${esc(canvasState.saved.id)} · <code>${esc(item.revision)}</code></p>
      <ul class="canvas-checks">
        <li>${L("已核对保存的修订、连接与算子参数","Verified saved revision, connections and parameters")}</li>
        <li>${item.node_count} ${L("个计算步骤","steps")} · ${item.asset_count} ${L("项资产需求","asset requirements")}</li>
        <li>${filled === inputs.length
          ? `${inputs.length} ${L("份原始输入","inputs")} · ${server ? "≥ " : ""}${size} B ${server ?
            L("（含 JSON，最终大小在服务器核验）", "including JSON, final size checked on server") :
            L("（含 JSON，仅在本机检查）","including JSON, checked locally")}`
          : L(`已填写 ${filled} / ${inputs.length} 份原始输入`, `${filled} / ${inputs.length} inputs provided`)}</li>
      </ul><div id="canvas-embedded-notes">${notes.map(note => `<p class="error-text">${esc(note)}</p>`).join("")}
      <p>${L("打包时会重新核验图中绑定的文件。",
        "Files bound to the graph are rechecked when building.")}</p></div>
      <div class="form-retention"><label><input type="checkbox" id="canvas-local-inputs" autocomplete="off">
        <span>${localInputLabel()}</span></label>
        <p>${localInputHint(inputs)}</p>
        <p>${addresses.map(([id,value,file]) =>
          `<code>${esc(id)} → ${esc(inputAddress(value?.path ?? file))}</code>`).join("<br>")}</p>
      </div>`,
      `<button id="canvas-confirm-build" type="button" ${notes.length ? "disabled" : ""}>${L("打包并预览","Build and preview")}</button>`);
    const local = $("#canvas-local-inputs");
    local.disabled = mode === "incomplete";
    local.onchange = () => {
      $("#canvas-embedded-notes").hidden = local.checked;
      $("#canvas-confirm-build").disabled = local.checked ? mode !== "selected" : !!notes.length;
      $("#canvas-review-title").textContent = local.checked ? L("按图引用本地输入","Use local graph inputs") :
        notes.length ? L("输入待补全","Inputs needed") : L("检查通过","Checks passed");
    };
    $("#canvas-confirm-build").onclick = () => buildCanvas(local.checked);
  });
}

function buildCanvas(local = false) {
  if (local ? $("#canvas-check").disabled : $("#canvas-build").disabled) return;
  return canvasOperation(async current => {
    const revision = canvasState.saved.revision;
    canvasRuns.close();
    if (!local && canvasState.checked !== revision) {
      const report = await inspectCanvas(current);
      if (!current()) return;
      if (report.notes.length) return canvasResult(report.notes.join(" "));
    }
    if ($("#page-canvas").hidden) return;
    const id = await freezeStudioGraph(revision, canvasInputEntries(), canvasState.inputLimit, local, canvasState.saved.inputDigest);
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
  let selected, plan, selection, replay, refreshToken, standalone, resumePlan;
  const downloads = new Set();
  const pending = (id = canvasState.capsule) => [...entries].some(item => item.capsule === id && !item.job && (item.busy || item.retry));
  const currentRun = item => (entries.has(item) || (item.historical && item === selected)) &&
    item.epoch === state.sessionEpoch && state.token;
  const runId = item => item?.job?.run_id ?? item?.record?.run_id;
  const recordState = record => record?.status === "failed" && record.error?.code === "cancelled" ? "cancelled" : record?.status;
  const terminal = job => ["succeeded","failed","cancelled"].includes(job?.state);
  const stepsDone = item => item.completed?.length ?? (item.job?.state === "succeeded" ? item.total :
    item.job?.completed ?? item.progress?.completed ?? 0);
  // A retry clears the error text before a new receipt arrives, not the missed-poll count.
  const stale = item => item.job && !terminal(item.job) && item.misses > 0;
  const signedOut = error => error.status === 401 || ["unauthorized","not_logged_in","invalid_token"].includes(error.code);
  const isVisible = () => $("#canvas-review-dialog").open && !$("#page-canvas").hidden;
  const jsonDetail = (label, data) => `<details><summary>${esc(label)}</summary><pre>${esc(pretty(data))}</pre></details>`;

  function close() {
    const dialog = $("#canvas-review-dialog");
    if (dialog.open) dialog.close();
    dialog.replaceChildren();
    for (const url of downloads) URL.revokeObjectURL(url);
    downloads.clear();
    plan = selection = replay = standalone = resumePlan = null;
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
    return validJob(job) && job.target === undefined &&
      (job.retain_forms === undefined || job.retain_forms === true) &&
      /^[a-f0-9]{64}$/.test(job.revision) && typeof job.graph_id === "string" && job.graph_id &&
      Number.isSafeInteger(job.total) && job.total > 0 &&
      ((job.resume_from === undefined && job.planned_reuse === undefined) ||
        (typeof job.resume_from === "string" && /^run_[0-9a-f]{32}$/.test(job.resume_from) &&
         job.resume_from !== job.run_id && Number.isSafeInteger(job.planned_reuse) &&
         job.planned_reuse > 0 && job.planned_reuse <= job.total)) &&
      (job.completed === null || (Number.isSafeInteger(job.completed) && job.completed >= 0 && job.completed <= job.total)) &&
      (job.progress === undefined || (capsuleChecks.validProgress(job.progress) &&
        job.progress.total === job.total && job.progress.completed === job.completed &&
        job.progress.reused === Math.min(job.completed, job.planned_reuse ?? 0)));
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
    syncQueue();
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
              old.source?.run !== job.resume_from || old.source?.completed !== job.planned_reuse) {
            throw new Error("Invalid job identity");
          }
          old.submitted = job.submitted_ms;
          if (!old.busy && !old.record && (terminal(job) || (!terminal(old.job) &&
              (job.completed ?? 0) >= (stepsDone(old) ?? 0)))) {
            old.job = job;
            old.progress = job.progress;
            if (terminal(job)) {
              clearTimeout(old.timer);
              old.error = "";
              if (selected === old) read(old);
            }
            if (selected === old) paint(old);
          }
          renderRow(old);
          continue;
        }
        const source = job.resume_from ? {run:job.resume_from, completed:job.planned_reuse, total:job.total} : null;
        const item = {job, source, epoch, capsule:job.capsule_id, submitted:job.submitted_ms, retainForms:job.retain_forms === true,
          progress:job.progress, misses:0};
        addEntry(item, job.graph_id, job.name, job.total, job.revision);
        renderRow(item);
        if (!terminal(job)) read(item);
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
    const archive = frozen.run_supported === false && !frozen.asset_requirements;
    if (frozen.capsule_id !== id || frozen.revision !== revision || !capsuleChecks.validPreview(frozen) ||
        !frozen.graph?.graph_id || (graphId !== null && frozen.graph.graph_id !== graphId) ||
        !Array.isArray(frozen.graph.nodes) || !frozen.graph.nodes.length ||
        !Array.isArray(frozen.files) || !frozen.files.length ||
        frozen.asset_plan !== undefined ||
        (!archive && (!Array.isArray(frozen.asset_requirements?.requirements) ||
          !frozen.files.some(file => file.path === "asset-requirements.json"))) ||
        !frozen.graph.nodes.every(node => frozen.operators.some(op => sameBinding(op, node.operator))) ||
        !frozen.operators.every(op => sameBinding(op, op.metadata) && op.source_files?.length &&
          (archive || op.metadata.assets.every(a => frozen.asset_requirements.requirements.some(b =>
            b.id === a.id && b.selector?.sha256 === a.selector?.sha256))) &&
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
    const checkpoint = prior?.record?.checkpoint;
    if (resume && (!checkpoint || !prior.finished || prior.capsule !== id ||
        checkpoint.total !== frozen.graph.nodes.length || checkpoint.remote !== false)) return;
    const source = resume ? {run:runId(prior), completed:checkpoint.completed, total:checkpoint.total} : null;
    plan = frozen;
    replay = prior;
    resumePlan = source;
    standalone = detached ? {id, revision, epoch:state.sessionEpoch} : null;
    renderPreview(frozen, id, revision);
    $("#canvas-retain-forms").onchange = selectTarget;
    $("#canvas-confirm-submit").onclick = submit;
    selectTarget();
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
      ${jsonDetail(L("资产需求","Asset requirements"), frozen.asset_requirements)}
      ${jsonDetail(L("文件与摘要","Files and digests"), frozen.files)}`;
  }

  function renderPreview(frozen, id, revision) {
    const next = resumePlan && frozen.graph.nodes[resumePlan.completed];
    const heading = resumePlan ? L("确认断点续算", "Review checkpoint resume") : L("胶囊预览", "Capsule preview");
    canvasReviewShell("preview", heading, `
      ${resumePlan ? `<div id="canvas-resume-plan"><b>${L("续算来源", "Source run")}</b> · <code>${esc(resumePlan.run)}</code>
        <p>${L(`重新组装全部环境，核验并复用前 ${resumePlan.completed} / ${resumePlan.total} 步。若断点失效，停止续算。`,
               `Rebuild all environments and verify the first ${resumePlan.completed} of ${resumePlan.total} steps for reuse. Stop if the checkpoint is invalid.`)}</p>
        ${next ? `<p>${L("下一步","Next step")} · <code>${esc(next.id)} · ${esc(next.operator.operator_id)}</code></p>` : ""}
        <p>${L("将创建新的运行记录，原记录和结果保持不变。","This creates a new run and preserves the original record and results.")}</p></div>` : ""}
      ${retentionControl("canvas")}
      ${frozenDetails(frozen)}
      <div class="canvas-transfer">${archiveLevel()}<button type="button" id="canvas-download-plan">${L("保存到个人工作区 .opcapsule","Save .opcapsule to workspace")}</button>
        <span>${frozen.local_only ? localInputNotice() : L("包含原始输入和算子源码，不含运行结果。","Includes raw inputs and operator source, without results.")}</span>
        <span>${L("参考数据等资产按计划单独获取。", "Reference data and other assets are acquired separately through the asset plan.")}</span></div>
      <div id="canvas-downloads" role="status"></div>
      <p id="canvas-target-summary"></p>`,
      `<button id="canvas-confirm-submit" type="button" disabled>${L("确认提交","Confirm submission")}</button>`);
    $("#canvas-download-plan").onclick = () => prepareExport(id);
  }

  // Bind asynchronous file and network work to this particular dialog and account.
  async function transfer(control, work, output = $("#canvas-review-note")) {
    const epoch = state.sessionEpoch;
    const current = () => epoch === state.sessionEpoch && state.token && isVisible() && output.isConnected;
    if (!current() || control.disabled || output.hasAttribute("aria-busy")) return;
    output.setAttribute("aria-busy","true");
    const list = $("#canvas-available-plans");
    const files = $("#canvas-capsule-files")?.parentElement;
    const field = $("#canvas-transfer-file");
    const fileAction = $("#canvas-read-file");
    const fileReady = fileAction && !fileAction.disabled;
    if (list) list.inert = true;
    if (files) files.inert = true;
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
        output_conflict:L("已有同名文件。请选择其他目录或名称。","A file already exists. Choose another folder or name."),
        storage_quota_exceeded:L("个人工作区剩余空间不足。","Not enough space in your workspace."),
      };
      output.textContent = messages[error.code] || b80ErrorBrief(error);
    } finally {
      if (current()) {
        output.removeAttribute("aria-busy");
        control.disabled = false;
        if (list) list.inert = false;
        if (files) files.inert = false;
        if (field) field.disabled = false;
        if (fileAction) fileAction.disabled = !fileReady;
      }
    }
  }

  function filePicker(kind, onRead) {
    const capsule = kind === "capsule";
    const field = $("#canvas-transfer-file"), button = $("#canvas-read-file");
    $("label[for=canvas-transfer-file]").textContent = capsule ?
      L("胶囊 · .opcapsule", "Capsule · .opcapsule") : L("参考记录 · .json ≤ 32 MiB","Reference record · .json ≤ 32 MiB");
    button.textContent = capsule ? L("核验并预览","Verify and preview") : L("逐步核对","Compare step by step");
    field.onclick = () => chooseServerImport(field, kind, file => {
      field.value = file.path;
      syncServerFile(field);
      $("#canvas-review-note").textContent = "";
      button.disabled = false;
    }, field.value);
    button.onclick = () => transfer(button, current => onRead(field.value, current));
  }

  const picker = () => '<label for="canvas-transfer-file"></label>' + serverFileControl("canvas-transfer-file");
  const readButton = '<button type="button" id="canvas-read-file" disabled></button>';

  function browse(path = "") {
    if (canvasState.busy || !state.token) return;
    close();
    canvasReviewShell("browse", L("打开胶囊","Open capsule"), `
      <div>${picker()}</div>
      <div><div id="canvas-capsule-files" class="personal-files" data-no-i18n></div></div>
      <h3>${L("已打包或已导入的胶囊","Built and imported capsules")}</h3>
      <div id="canvas-available-plans" role="status"></div>`, readButton);
    filePicker("capsule", async (path, current) => {
      const frozen = await runQuery("analysis.inspect-capsule", {}, path);
      if (!current()) return;
      const {capsule_id:id, revision} = frozen;
      await checkedPreview(frozen,id,revision,null);
      if (!current()) return;
      if (frozen.run_supported === false && !frozen.local_only) {
        canvasReviewShell("inspect", L("历史胶囊 · 只读","Historical capsule · Read only"), frozenDetails(frozen));
        $("#canvas-review-note").textContent = L("已核验旧版胶囊。仅供查看，无法导入或运行。",
          "Historical capsule verified. Read only. Import and execution are unavailable.");
        return;
      }
      canvasReviewShell("inspect", L("导入前核对","Review before import"), frozenDetails(frozen),
        `<button id="canvas-import-plan" type="button">${L("确认导入","Confirm import")}</button>`);
      $("#canvas-review-note").textContent = frozen.local_only ?
        (frozen.run_supported === false ? localBindingUnavailable() : localInputNotice()) :
        L("导入后需确认提交才会在当前根运行。","After import, confirm submission to run on this root.");
      $("#canvas-import-plan").onclick = event => transfer(event.currentTarget, async active => {
        const saved = await runQuery("analysis.import-capsule", {capsule:id}, path);
        if (!active()) return;
        if (saved.capsule_id !== id || saved.revision !== revision) throw new Error("Unexpected import");
        await open(active, id, revision, null, true);
      });
    });
    function preview(file) {
      const field = $("#canvas-transfer-file"), button = $("#canvas-read-file");
      field.value = file.path;
      syncServerFile(field);
      button.disabled = false;
      button.click();
    }
    personalFiles($("#canvas-capsule-files"), "capsule", preview);
    listCapsules($("#canvas-available-plans"));
    if (path) preview({path});
  }

  // A direct run has a personal receipt but no queue entry.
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
    const parent = job ? job.resume_from : record?.resume_from;
    const reused = job ? job.planned_reuse : record?.reused_steps;
    if (parent !== undefined && (typeof parent !== "string" || !/^run_[a-f0-9]{32}$/.test(parent) ||
        parent === run || !Number.isSafeInteger(reused) || reused < 0 || reused > total)) {
      throw new Error(L("无法核对续算来源。","Cannot verify the source run."));
    }
    const item = {historical:true, epoch:state.sessionEpoch, job, capsule, revision, plan:frozen, total,
      retainForms:(job || record)?.retain_forms === true,
      graphId:graph.graph_id, name:graph.name || graph.graph_id,
      source:parent ? {run:parent, completed:reused, total} : null};
    await verifyResult(item, run, record, current);
    if (!current()) return;
    if (row.run_id && (row.run_id !== run || row.state !== recordState(record) ||
        row.result_sha256 !== (record.result_sha256 ?? null) || row.total !== total ||
        row.completed !== item.completed.length)) throw new Error(L("回执与运行记录不符。","Receipt does not match the record."));
    item.finished = true;
    close();
    if ($("#canvas-queue-body").hidden) toggleQueue();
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
    const where = cp.remote ? L("历史记录","History only") : L("本根续算","Resume here");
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
        btn.disabled = row.run_supported === false && !row.local_only;
        if (row.local_only) btn.textContent += row.run_supported === false ? L(" · 只读"," · Read only") : L(" · 仅本地"," · Local only");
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
    canvasReviewShell("export", L("保存到个人工作区","Save in your workspace"), `
      <p>${L("胶囊保留构建时的原始输入或本根引用，以及算子源码。运行记录单独包含计算结果、校验值和保留的步骤输出。",
        "The capsule contains operator source and the original inputs or this root's references. A separate record contains the results, digests and retained step outputs.")}</p>
      ${archiveLevel()}
      ${item.retainForms ? `<p>${L("本次审计记录包含每步 Form 和其他全部输出。","This audit record contains every step’s Forms and all other outputs.")}</p>` : ""}
      <div id="canvas-downloads" role="status"></div>`,
      `<button type="button" id="canvas-download-plan">${L("保存胶囊","Save capsule")}</button>
       <button type="button" id="canvas-save-record">${L("保存运行记录","Save record")}</button>`);
    $("#canvas-download-plan").onclick = () => prepareExport(item.capsule, item);
    $("#canvas-save-record").onclick = () => prepareExport(item.capsule, item, true);
  }

  function prepareExport(capsule, item = null, record = false) {
    const control = $(record ? "#canvas-save-record" : "#canvas-download-plan");
    return transfer(control, async (current, box) => {
      const selector = $("#canvas-compression");
      const level = Number(selector.value);
      const run = item && runId(item);
      const path = record ? await choosePersonalDestination("~/data/",run + ".json") :
        await choosePersonalDestination("~/capsules/",capsule + ".opcapsule");
      if (!current() || !path || (item && (!currentRun(item) || item !== selected)) ||
          (!record && level !== Number(selector.value))) {
        box.textContent = "";
        return;
      }
      const file = record ? await runQuery("capsule.save-record", {path,capsule,run}) :
        await runQuery("workspace.save-capsule", {path,capsule,compression_level:level});
      if (!current()) return;
      if (file.path !== path || !assetDigest(file.sha256) || !Number.isSafeInteger(file.bytes) || file.bytes < 1)
        throw new Error("Invalid workspace receipt");
      box.textContent = file.path + " · " + file.bytes + " B\nSHA-256  " + file.sha256;
    }, $("#canvas-downloads"));
  }

  function extractResults(item, initial = null) {
    if (selected !== item || !currentRun(item) || item.legacy || item.record?.status !== "succeeded" ||
        !hasCommand("capsule.extract")) return;
    close();
    const capsule = item.capsule, run = runId(item);
    const names = Object.keys(item.sources);
    canvasReviewShell("extract", L("提取结果文件","Extract result files"), `
      <p><code>${esc(run)}</code></p>
      <fieldset id="canvas-extract-files">
        <legend>${L("选择写出文件","Choose writer files")}</legend>
        ${names.map(name => `<label><input type="checkbox" value="${esc(name)}" ${!initial || name === initial ? "checked" : ""}>
          <span>${esc(name)} · ${esc(item.sources[name])}</span>
          <code>SHA-256 ${esc(item.record.file_sha256[name])}</code></label>`).join("")}
      </fieldset>
      <p>${L("提取到个人工作区，保留原结果。同名文件不会被覆盖。","Extract into your workspace. Original results stay in place and existing files are never overwritten.")}</p>
      <div id="canvas-extracted" role="status"></div>`,
      `<button type="button" id="canvas-extract-save">${L("选择目录并提取","Choose folder and extract")}</button>`);
    const fields = $("#canvas-extract-files"), button = $("#canvas-extract-save");
    const selection = () => [...fields.querySelectorAll("input:checked")].map(field => field.value);
    fields.onchange = () => { button.disabled = !selection().length; };
    fields.onchange();
    button.onclick = () => transfer(button, async (current, note) => {
      const outputs = selection();
      const valid = () => current() && currentRun(item) && selected === item;
      if (!outputs.length || !valid()) return;
      fields.disabled = true;
      try {
        const destination = await choosePersonalDestination("~/data/");
        if (!valid()) return;
        if (!destination) {
          note.textContent = "";
          return;
        }
        const result = await runQuery("capsule.extract", {capsule,run,destination,outputs});
        if (!valid()) return;
        const files = Object.entries(result.files || {});
        if (result.capsule_id !== capsule || result.run_id !== run || files.length !== outputs.length ||
            new Set(files.map(([,file]) => file.output)).size !== outputs.length ||
            !files.every(([name,file]) => outputs.includes(file.output) && file.path === destination + name &&
              file.sha256 === item.record.file_sha256[file.output] &&
              file.bytes === new TextEncoder().encode(item.record.result[file.output]).length)) {
          throw new Error(L("提取回执与结果不符。","Extraction receipt does not match the result."));
        }
        $("#canvas-extracted").replaceChildren(...files.map(([,file]) => {
          const row = document.createElement("p");
          row.textContent = file.path + " · " + file.bytes + " B";
          return row;
        }));
        note.textContent = L("已提取到个人工作区。","Extracted into your workspace.");
      } finally {
        if (valid()) fields.disabled = false;
      }
    });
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

  // Scan the CRLF dialect of operonsi-seed.to_csv. Quoted line breaks belong to the cell.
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
      appendDownload(box, file, content, filename, L("再次保存 ", "Save again ") + format);
      box.querySelector("a[download]").click();
      button.hidden = true;
    }, $("#canvas-downloads"));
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
      <b>${esc(item.name)} · ${esc(runTargetLabel())}</b>
      <p><code>${esc(capsule)}</code><br><code>${esc(run)}</code></p>
      ${picker()}`, readButton);
    filePicker("record", async (path, current) => {
      const data = await runQuery("analysis.compare", {capsule,run}, path);
      if (!current() || selected !== item || !currentRun(item)) return;
      const other = data.reference_run_id;
      const compatible = item.plan.run_supported !== false && item.plan.accepts_legacy_records === true;
      const sources = compatible ? checkedFileOutputs(item.plan) : item.sources;
      const prior = data.reference_summary;
      if (!sources || prior?.run_id !== other || prior.capsule_id !== capsule || prior.revision !== item.revision ||
          !await matchesComparedResult(item.record, sources, data.result_sha256, data.stored_result_sha256, compatible) ||
          prior.result_sha256 !== (data.reference_stored_result_sha256 ?? data.reference_result_sha256) ||
          (data.reference_stored_result_sha256 !== undefined &&
            (!compatible || !assetDigest(data.reference_stored_result_sha256)))) throw new Error("Invalid result digests");
      if (!current() || selected !== item || !currentRun(item)) return;
      const digest = value => typeof value === "string" && /^[a-f0-9]{64}$/.test(value);
      const count = n => Number.isSafeInteger(n) && n >= 0 && n <= item.total;
      if (data.capsule_id !== capsule || data.run_id !== run || data.revision !== item.revision ||
          data.remote !== false || data.reference_authenticated !== false ||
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
      <b>${esc(item.name)} · ${esc(runTargetLabel())}</b><br><code>${esc(item.capsule)}</code>
      <p>${L("本次","Selected")} · <code>${esc(data.run_id)}</code> · ${reused(data.reused_steps)}<br>
        ${L("参考","Reference")} · <code>${esc(data.reference_run_id)}</code> · ${reused(data.reference_reused_steps)}</p>
      ${data.reused_steps || data.reference_reused_steps ?
        `<p>${L("有运行复用了断点，结果一致也不能证明两次都从头复算。","A run reused a checkpoint. Matching results do not establish two independent runs.")}</p>` : ""}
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
    return choice.epoch === state.sessionEpoch && choice.username === state.account?.username &&
      hasCommand("analysis.submit");
  }

  function selectTarget() {
    const note = $("#canvas-review-note"), button = $("#canvas-confirm-submit");
    button.disabled = true;
    button.textContent = resumePlan ? L("确认续算","Confirm resume") : L("确认提交","Confirm submission");
    selection = null;
    const retainForms = $("#canvas-retain-forms").checked;
    const choice = {epoch:state.sessionEpoch, username:state.account?.username, source:resumePlan, retainForms};
    $("#canvas-target-summary").textContent = runTargetLabel();
    if (plan.local_only && plan.run_supported === false) {
      note.textContent = localBindingUnavailable();
      return;
    }
    if (plan.run_supported === false || !checkedFileOutputs(plan)) {
      note.textContent = L("无法核对写出端口。旧版计划仅供查看。",
        "Cannot verify the writer ports. Legacy plans are available for viewing only.");
      return;
    }
    if (retainForms && resumePlan && replay.completed.slice(0, resumePlan.completed).some(step =>
        Object.keys(step.port_sha256 || {}).some(port => !Object.hasOwn(step.outputs, port)))) {
      note.textContent = L("断点缺少部分中间值。完整审计需关闭此窗口，选择“从头复算”并勾选“保留每步 Form”。",
        "Some checkpoint values were discarded. To audit all steps, close this dialog, run from the start and choose to keep every step’s Forms.");
      return;
    }
    if (plan.unsupported_operators?.length) {
      note.textContent = executionUnavailable();
      return;
    }
    if (!eligible(choice)) {
      note.textContent = L("当前账户没有提交权限。","Submission is unavailable for this account.");
      return;
    }
    if (pending(plan.capsule_id)) {
      note.textContent = L("上次提交未确认，请在队列中按原请求号重试。","Retry the unconfirmed submission in the queue with its original ID.");
      return;
    }
    note.textContent = L("提交后任务在当前根继续运行。关闭浏览器或断开连接不会取消任务。",
      "After submission, this root keeps running the task even if you close the browser or disconnect.");
    selection = choice;
    button.disabled = false;
  }

  function submit() {
    if (!selection || !isVisible() || pending(plan.capsule_id) || !eligible(selection) ||
        (replay ? replay !== selected || !currentRun(replay) :
          standalone ? standalone.epoch !== state.sessionEpoch || standalone.id !== plan.capsule_id ||
            standalone.revision !== plan.revision : plan.capsule_id !== canvasState.capsule)) return;
    const {source,retainForms} = selection;
    if (retainForms !== $("#canvas-retain-forms").checked || source !== resumePlan ||
        (source && source.run !== runId(replay)) || (replay && !replay.finished)) return;
    const continuation = {...retentionArgs(retainForms), ...(source ? {resume_from:source.run} : {})};
    const capsule = plan.capsule_id;
    const item = {capsule, plan, source, retainForms, choice:selection, epoch:state.sessionEpoch,
      args:{capsule,...continuation,request_id:newRequestId()}, misses:0};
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
        (p !== undefined && (!capsuleChecks.validProgress(p) || p.total !== item.total ||
          p.reused !== Math.min(p.completed, item.source?.completed ?? 0) ||
          p.completed < (item.progress?.completed || 0) || (p.current !== null &&
            (terminal || (item.plan && !sameBinding(p.operator, item.plan.graph.nodes[p.completed]?.operator)))))) ||
        reply.target !== undefined) {
      throw new Error(L("回执与本次运行不匹配。","Receipt does not match this run."));
    }
    // A manual queue refresh can recover the run before a lost submit reply is retried.
    const known = sending && [...entries].find(i => i !== item && i.job?.run_id === reply.run_id);
    if (known) {
      if (known.capsule !== item.capsule || known.revision !== item.revision ||
          known.retainForms !== item.retainForms ||
          known.source?.run !== item.source?.run || known.source?.completed !== item.source?.completed) {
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
    item.progress = p || (item.progress && {...item.progress, current:null, operator:null});
    item.misses = 0;
    if (sending && reply.submitted_ms == null) restore();
    return terminal;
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
        if (!capsuleChecks.validStepOutputs(step, item.retainForms, op.metadata.outputs) ||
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
          record.checkpoint.remote !== false) throw mismatch();
    }
    if (failed) {
      if (record.status !== "failed" || "result" in record || "result_sha256" in record || "file_sha256" in record ||
          typeof record.error?.code !== "string" || !record.error.code || typeof record.error.message !== "string") throw mismatch();
      item.record = record;
      item.completed = completed;
      return;
    }
    // Viewing a receipt must not trigger a chargeable file download.
    if (!record.result || Array.isArray(record.result) || typeof record.result !== "object") throw mismatch();
    const content = writerResultText(record.result);
    const digest = await contentDigest(new TextEncoder().encode(content));
    if (!current()) return;
    if (!capsuleChecks.matchingSteps(record, {capsule,run,revision:item.revision,result_sha256:digest,
        outputs:parseAnalysisResult(content)}) || completed.length !== nodes.length) throw mismatch();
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

  function admissionError(item, code) {
    if (item.source && code === "resume_unavailable") {
      return L("断点已失效，未开始续算。请重新查看该胶囊的运行记录。",
        "Checkpoint unavailable. Resume did not start. Reopen the run history for this capsule.");
    }
    if (!item.plan?.local_only) return;
    switch (code) {
      case "not_found":
        return L("找不到原始输入文件。请将原文件放回个人工作区的原位置后再提交。",
          "Original input missing. Restore the file to its original location in your workspace and submit again.");
      case "invalid_inputs":
      case "input_changed":
        return L("原始输入文件已变化。请恢复原文件，或用新文件重新打包胶囊。",
          "Input changed. Restore the original file or rebuild the capsule with the new file.");
      case "input_unavailable":
        return L("无法读取原始输入文件。请检查个人工作区中的文件后再提交。",
          "Cannot read the original input. Check the file in your workspace and submit again.");
      case "local_only":
        return localBindingUnavailable();
    }
  }

  async function read(item, sending = false, cancel = false) {
    if (!currentRun(item) || item.busy || item.finished) return;
    if (sending ? item.job : !item.job) return;
    if (cancel && (sending || item !== selected || !["queued","started"].includes(item.job.state) ||
        !window.confirm(L("取消这条任务？已开始的步骤会在结束后停止后续执行。","Cancel this run after the current step?") +
          "\n" + item.name + " · " + item.job.run_id))) return;
    if (sending && !eligible(item.choice)) {
      item.error = L("执行身份已变化，请刷新队列核对原任务。","Account changed. Refresh the queue to check the original request.");
      item.retry = false;
      paint(item);
      canvasSyncActions();
      return;
    }
    clearTimeout(item.timer);
    item.error = "";
    item.retry = false;
    item.busy = true;
    paint(item);
    try {
      if (!terminal(item.job)) {
        const command = cancel ? "analysis.cancel" : sending ? "analysis.submit" : "analysis.status";
        const reply = await runQuery(command, sending ? item.args : {run:item.job.run_id});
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
      item.retry = capsuleChecks.interrupted(error);
      const rejection = sending && !item.job && !item.retry && admissionError(item, error.code);
      if (rejection) {
        // Only a definite refusal before admission can retire a request without a receipt.
        entries.delete(item);
        item.button.remove();
        item.historical = item.rejected = true;
        item.retry = false;
        item.error = rejection;
        renderCount();
        canvasSyncActions();
      }
    } finally {
      item.busy = false;
      if (currentRun(item)) {
        paint(item);
        canvasSyncActions();
        const waiting = !terminal(item.job);
        if (!item.finished && item.job && (waiting || item.retry) && (!item.error || item.retry)) {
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
      image.onload = () => URL.revokeObjectURL(url);
      image.onerror = () => {
        URL.revokeObjectURL(url);
        if (!image.isConnected) return;
        const warning = document.createElement("span");
        warning.className = "canvas-chart-error";
        warning.setAttribute("role","status");
        warning.textContent = L("图表预览失败。仍可查看原始 SVG 或提取结果。",
          "Chart preview failed. You can still view the original SVG or extract the result.");
        image.replaceWith(warning);
      };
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
      `${file && !item.legacy ? `<button type="button" id="canvas-extract-one">${L("提取到个人工作区","Extract to workspace")}</button>` : ""}
       ${download ? `<button type="button" id="canvas-prepare-output">${L("下载到本机","Download to device")}</button>` : ""}`);
    if ($("#canvas-extract-one")) $("#canvas-extract-one").onclick = () => extractResults(item, name);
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
      const csv = file && step.operator.library_id === "operonsi-seed" && step.operator.operator_id === "operonsi-seed.to_csv" &&
        source === step.id + ".csv" && typeof data === "string";
      const report = file && tableOperator(step.operator, "report.summary") && source === step.id + ".report";
      const matrix = file && step.operator.library_id === "operonsi-matrix" && ["1.2.0","1.3.0","1.3.1","1.3.2"].includes(step.operator.library_version) &&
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

  function toggleQueue() {
    savePreference("run_queue", $("#canvas-queue-body").hidden ? "expanded" : "collapsed");
    syncQueue();
  }

  function syncQueue() {
    const collapsed = state.preferences?.run_queue === "collapsed";
    const toggle = $("#canvas-toggle-queue");
    toggle.onclick = toggleQueue;
    toggle.setAttribute("aria-expanded", String(!collapsed));
    toggle.title = collapsed ? L("展开运行队列","Expand run queue") : L("收起运行队列","Collapse run queue");
    $("#canvas-queue-body").hidden = collapsed;
    $("#canvas-reload-jobs").textContent = L("刷新","Refresh");
    $("#canvas-queue-title").textContent = L("运行队列","Run queue");
    renderCount();
  }

  function renderCount() {
    let active = 0, failed = 0;
    for (const item of entries) {
      if (item.rejected || item.job?.state === "failed") failed++;
      else if (!terminal(item.job)) active++;
    }
    const queue = $("#canvas-queue"), warning = !$("#canvas-queue-note").hidden;
    const empty = !entries.size && !warning;
    queue.hidden = empty && !selected;
    queue.classList.toggle("record-only", empty && !!selected);
    queue.classList.toggle("has-detail", !!selected);
    $("#canvas-job-count").textContent = !entries.size ? "" : active
      ? L(`${active} 待完成 · 共 ${entries.size} 条`, `${active} pending · ${entries.size} total`)
      : L(`共 ${entries.size} 条`, `${entries.size} total`);
    const issue = $("#canvas-job-failures");
    issue.hidden = !failed && !warning;
    issue.textContent = [failed && L(`${failed} 失败`, `${failed} failed`),
      warning && L("列表不完整", "Incomplete list")].filter(Boolean).join(" · ");
  }

  function jobLabel(item) {
    if (item.rejected) return L("未受理","Not accepted");
    if (item.record?.error?.code === "worker_interrupted") return L("已中断","Interrupted");
    if (stale(item)) return L("待更新","Last known");
    if (item.job || item.record) return L(...jobLabels[item.job?.state ?? recordState(item.record)]);
    return item.error ? L("提交未确认","Unconfirmed") : L("提交中","Submitting");
  }

  function renderRow(item) {
    if (item.historical) return;
    const {button,job} = item, run = job?.run_id || "";
    const id = run ? run.slice(4,12) : item.args.request_id.slice(0,8);
    const place = L("当前根","This root");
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
    const location = [runTargetLabel(),job?.compute_node || record?.compute_node].filter(Boolean).join(" · ");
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
      ${["queued","started"].includes(job?.state) ?
        `<button type="button" id="canvas-cancel-job" ${item.busy ? "disabled":""}>${L("取消运行","Cancel run")}</button>` : ""}
      ${runnable && record?.checkpoint ?
        `<button id="canvas-resume" type="button">${L("断点续算","Resume")}</button>` : ""}
      ${runnable ? `<button id="canvas-rerun" type="button">${record?.checkpoint ?
        L("从头复算","Run from start") : L("复算","Recompute")}</button>` :
        !item.finished && !item.rejected && (job || item.error) ? `<button class="ghost" id="canvas-refresh" type="button" ${item.busy ? "disabled":""}>
        ${job ? L("刷新回执","Refresh") : L("按原请求号重试","Retry with same ID")}</button>` : ""}
      ${success && files && !item.legacy && hasCommand("capsule.extract") ?
        `<button type="button" id="canvas-extract">${L("提取结果","Extract results")}</button>` : ""}
      ${success ? `<button type="button" id="canvas-export">${L("保存胶囊或计算日志","Save capsule or log")}</button>
        <button type="button" id="canvas-trace-run">${L("追溯运行差异","Trace run differences")}</button>
        <button type="button" id="canvas-compare-record">${L("核对原记录","Compare record")}</button>` : ""}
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
      ${item.requestNotice ? `<p id="canvas-request-status" role="status">${esc(item.requestNotice)}</p>` : ""}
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
      if ($("#canvas-extract")) $("#canvas-extract").onclick = () => extractResults(item);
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
    if (refresh) refresh.onclick = () => read(item,!job);
    if ($("#canvas-resume")) $("#canvas-resume").onclick = () =>
      canvasOperation(current => open(current, item.capsule, item.revision, item, false, true));
    const again = $("#canvas-rerun");
    if (again) again.onclick = () =>
      canvasOperation(current => open(current, item.capsule, item.revision, item));
  }

  function localize() {
    syncQueue();
    for (const hint of document.querySelectorAll("#canvas-receipt .canvas-output-hint")) hint.textContent = outputHint();
  }

  async function focusReceipt(receipt) {
    const visible = await enterCanvas();
    if (!visible()) return;
    await canvasOperation(async active => {
      const current = () => active() && visible();
      clearSelection();
      if (terminal(receipt)) return inspectRun(current, receipt, receipt.run_id);
      await restore();
      if (!current()) return;
      const entry = [...entries].find(row => runId(row) === receipt.run_id);
      if (!entry || entry.capsule !== receipt.capsule_id || entry.revision !== receipt.revision) {
        canvasStatus("运行仍在进行，请稍后刷新回执。","The run is in progress. Refresh the receipt shortly.");
        return;
      }
      if ($("#canvas-queue-body").hidden) toggleQueue();
      choose(entry);
    });
    if (visible() && runId(selected) === receipt.run_id) $("#canvas-close-job")?.focus();
  }

  return {open, close, reset, clearSelection, review, pending, restore, browse, localize, focusReceipt};
})();

async function openCanvas() {
  personalFiles($("#canvas-graph-files"), "graph", openPersonalGraph);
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
const I18N_ZH = { "Import asset plan": "导入资产计划", "Import plan": "导入计划", "Historical graphs": "历史图", "View revision": "查看修订", "Profile": "个人", "Personal data": "个人数据", "Manage your own account information and password.": "管理个人账户信息和密码。", "Change password": "修改密码", "Username": "用户名", "Current password": "当前密码（初始密码）", "New password": "新密码", "Confirm new password": "确认新密码", "Password changed. Please sign in again with the new password.": "密码已修改，请使用新密码重新登录。", "Sign out": "退出", "Sign in": "登录", "Account": "账号", "Password": "密码", "Overview": "总览", "Commands": "命令", "Modules": "模块", "Plans": "计划", "Operators": "算子", "Libraries": "库", "Accounts": "账户", "Tokens": "令牌", "Root": "根", "Canvas": "画布", "Graphs": "图", "Capsules": "胶囊", "Assets": "资产", "Receipts": "回执", "Run command": "运行命令", "Declarative": "声明式", "ui/1 pages installed with modules. Actions that need a ticket stay in the CLI until a ticket field is provisioned.": "随模块安装的 ui/1 页面。需要票据的动作目前只在 CLI 中使用，直到票据字段可用。", "Refresh": "刷新", "plan": "计划", "bytes": "字节", "actions": "动作", "size": "大小", "file": "文件", "kind": "类型", "digest": "摘要", "Library": "库", "No library": "无库", "Build": "构建", "name": "名称", "version": "版本", "protocol": "协议", "path": "路径", "capabilities": "能力", "Uninstall": "卸载", "account": "账号", "role": "角色", "status": "状态", "created": "创建时间", "agent": "普通用户", "admin": "管理员", "Create": "创建", "MCP tokens": "MCP 令牌", "show revoked": "显示已撤销", "key": "密钥", "expires": "过期时间", "state": "状态", "Issue": "签发", "Refresh status": "刷新状态", "verify chain": "校验链", "Audit": "审计", "seq": "序号", "action": "操作", "actor": "执行者", "Graph": "图", "Save revision": "保存版本", "Open saved": "打开已保存", "Undo": "撤销", "Redo": "重做", "Auto layout": "自动布局", "Clear": "清空", "Drag an operator from the palette, or click it.": "从左侧拖入算子，或单击添加。", "Select a node to edit its parameters.": "选中节点后可编辑参数。", "No graph": "无图", "Build capsule": "构建胶囊", "capsule": "胶囊", "graph": "图", "steps": "步骤", "Library assets": "库资产", "Deploy an installed library's asset plan into this root's store.": "把已安装库的资产计划部署到本根的资产仓库。", "Version": "版本", "Mode": "模式", "auto": "自动", "link": "链接", "copy": "复制", "Store": "仓库", "Budget bytes": "预算字节", "Max bytes/asset": "单项最大字节", "dry run": "试运行", "Deploy assets": "部署资产", "Fetched files": "已获取文件", "Read a fetch loop's durable state and check downloaded files offline.": "读取抓取循环的持久状态，并离线校验已下载文件。", "Fetch dir": "抓取目录", "Fetch status": "抓取状态", "Verify files": "校验文件", "id": "ID", "command": "命令", "Installed libraries": "已安装的库", "Install": "安装", "Choose file": "选择文件", "No operator library installed.": "尚未安装算子库。", "Language": "语言", "connected": "已连接", "disconnected": "未连接", "unreachable": "无法连接", "no rows": "暂无数据", "no data": "暂无数据", "this module ships no declarative page": "该模块没有声明式页面", "No declarative module pages are installed.": "尚未安装声明式模块页面。", "No operator matches.": "没有匹配的算子。", "This command takes no arguments.": "该命令没有参数。", "No plans yet. Upload one from Graphs (Save revision) or POST /api/plans.": "暂无计划。请在“图”页保存版本，或调用 POST /api/plans。", "No accounts.": "暂无账户。", "No MCP tokens issued.": "尚未签发 MCP 令牌。", "No library installed": "未安装算子库", "no library installed": "未安装算子库", "install a library first": "请先安装算子库", "This library has no operators.": "该库没有算子。", "no saved graph yet — save one first": "尚未保存图，请先保存。", "Revision": "修订", "Updated": "更新时间", "Capsule": "胶囊", "Steps": "步骤", "Protocol": "协议", "Digest": "摘要", "Verify": "校验", "Delete": "删除", "Delete this graph?": "确定删除该图吗？", "Delete this capsule?": "确定删除该胶囊吗？", "List": "列表", "list": "列表", "Declarative ui/1 pages installed with modules. Actions that need a ticket prompt for an administrator password.": "随模块安装的声明式 ui/1 页面；需要票据的动作会在执行时提示输入管理员密码。", "Install an operator library package (.whl) from a file path, or uninstall an installed version.": "从文件路径安装算子库包（.whl），或卸载已安装的版本。", "Install operator library package": "安装算子库包", "Drag or click": "拖拽或单击", "Fit": "适配", "Add operator": "添加算子", "Advanced: edit all parameters as JSON": "高级模式：以 JSON 编辑全部参数", "Copy config": "复制配置", "Copied": "已复制", "Copy failed; select the configuration text manually": "复制失败，请手动选择并复制配置文本", "MCP client configuration": "MCP 客户端配置", "Copy this configuration into your MCP client. The configuration contains the new token and is shown only this time.": "把下方配置复制到 MCP 客户端即可。配置包含新令牌，只显示这一次。", "Zoom in": "放大", "Zoom out": "缩小", "Fit view": "适配画布", "System": "跟随系统", "Light": "浅色", "Dark": "深色", "Theme": "主题", "Readers": "读取器", "No reader matches.": "没有匹配的读取器。", "Remotes": "远端", "Add remote": "添加远端", "SSH host": "SSH 主机", "SSH user": "SSH 用户", "Identity": "身份文件", "Target": "目标地址", "Exec (loopback)": "执行命令（loopback）", "Capsule asset plan": "胶囊提取资产计划", "Extract an asset plan from an installed capsule's declared requirements.": "从已安装胶囊声明的需求中提取资产计划。", "Extract asset plan": "提取资产计划", "Operator library asset plan": "算子库合并资产计划", "Choose an installed library and merge asset plans for selected operators.": "选择已安装的算子库并合并所选算子的资产计划。", "Operator filter": "算子筛选", "Select visible": "全选可见", "Clear selection": "清空选择", "Merge asset plan": "合并资产计划", "Deploy library asset plan": "部署算子库资产计划", "OperonSI 1.1.1": "OperonSI 1.1.1", "connecting…": "正在连接…", "package": "包", "This root": "本根", "sdk": "SDK", "Bundled operator library packages": "随安装包附带的算子库包", "Install an operator library package from file": "从文件安装算子库包", "Installed libraries on this root": "本根已安装的库", "Saved graph": "已保存的图", "Match roots": "匹配根", "Build capsules": "打包胶囊", "Build on": "打包目标", "Local capsules": "本地胶囊", "Run a capsule": "运行胶囊", "Pick capsule": "选择胶囊", "Choose root / node": "选择根 / 节点", "Run": "运行", "No capsule available": "没有可用胶囊", "Run on": "运行目标", "Best available root": "最佳可用根", "Compute node": "计算节点", "Auto — best node": "自动 — 最佳节点", "Run capsule": "运行胶囊", "Name": "名称", "Channel": "通道", "channel": "通道", "target": "目标", "root id": "根 ID", "last connected": "上次连接", "Pick operators": "选择算子", "Generate asset plan": "生成资产计划", "Deploy to root": "部署到根", "Choose a library and the operators you need, generate an asset plan, then deploy that plan to a root. No dry runs and no extra modes.": "选择算子库和需要的算子，生成资产计划，再将计划部署到根。不需要干运行或额外模式。", "Deploy the plan to a root": "将计划部署到根", "Deploy to": "部署目标", "Deploy plan": "部署计划"};
Object.assign(I18N_ZH, {"Follow asset plans, capsule builds and capsule runs submitted from this root. Administrators see every account; other accounts see their own submissions.": "跟踪本根提交的资产计划、胶囊打包和胶囊运行。管理员可查看全部账户，其他账户只看到自己的提交。", "All accounts": "全部账户", "submitted": "提交时间", "task": "任务", "finished": "完成时间", "Receipts ledger": "回执记录", "Command receipts": "命令回执", "No background tasks yet.": "暂无后台任务。"});
Object.assign(I18N_ZH, {"Manage accounts": "管理账户", "Endpoint: ·": "端点：·", "Undo (Ctrl+Z)": "撤销（Ctrl+Z）", "Redo (Ctrl+Shift+Z)": "重做（Ctrl+Shift+Z）", "Lay out nodes by dependency": "按依赖关系自动布局节点", "saved graph pool": "已保存的图库", "Remote connections and signed-in accounts": "远端连接与已登录账户", "Current identity": "当前身份", "Manage your account, preferences, and MCP access in one place.": "集中管理你的账户、偏好设置与 MCP 访问。", "Preferences": "偏好设置", "Saved in this browser only.": "仅保存在此浏览器中。", "Issue a scoped token for an MCP client. Choose permanent access only when the client should keep working without re-issuing a key.": "为 MCP 客户端签发限定范围的令牌。仅当客户端需要在不重新签发密钥的情况下持续工作时，才选择永久有效。", "Expiry": "有效期", "7 days": "7 天", "30 days": "30 天", "90 days": "90 天", "1 year": "1 年", "Permanent (never)": "永久（不过期）", "MCP service": "MCP 服务", "Select an active token in the list with": "在列表中选择一个有效令牌，点击", "Use for MCP": "用于 MCP", ". The built-in MCP endpoint then accepts that token (Bearer).": "。内置 MCP 端点随后即可接受该令牌（Bearer）。", "Endpoint:": "端点：", "Disable MCP service": "停用 MCP 服务", "0 nodes": "0 个节点", "0 edges": "0 条连接"});
Object.assign(I18N_ZH, {
  "Service URL":"服务地址","Studio, CLI, API and MCP":"Studio、CLI、API 和 MCP",
  "Personal credentials":"个人密钥", "Client":"客户端", "Create user":"新建普通用户",
  "Key name":"密钥名称","Client configuration":"客户端配置",
  "Copy the configuration now. The secret is shown only once.":"请立即复制配置，密钥仅显示一次。",
  "Use a separate key for each program or agent. Each key can be revoked independently.":"为每个程序或智能体单独签发密钥，支持独立撤销。"
});
const I18N_PLACEHOLDERS = {"remote root": "远端根目录", "Current password": "当前密码（初始密码）", "New password": "新密码", "Confirm new password": "确认新密码", "filter catalog": "筛选命令", "version (empty = all)": "版本（空 = 全部）", "one-shot ticket": "一次性票据", "account name": "账号名", "one-shot ticket for account.create": "account.create 的一次性票据", "scope (e.g. root.read)": "范围（如 root.read）", "expires (7d or ISO date)": "有效期（7d 或 ISO 日期）", "Search operators": "搜索算子", "Select a graph, or paste a graph/1 document here.": "选择图，或粘贴 graph/1 文档。", "latest": "最新", "default": "默认", "unlimited": "不限", "account": "账号", "name": "名称", "data/asset-files": "data/asset-files", "D:\\path\\to\\library.whl": "算子库包完整路径（.whl）", "Search readers and operators": "搜索读取器或算子", "filter operators": "筛选算子", "peer": "对端名称", "Environment lock file (optional)": "环境锁文件（可选）", "host": "主机", "user": "用户", "path": "路径", "local command": "本地命令"};
/* build80 v3 — English translations for the Chinese-primary Studio chrome. */
const I18N_EN = {
  "资源与管理": "Resources and management",
  "计算图": "Compute graphs",
  "资产库": "Asset library",
  "计算胶囊": "Compute capsules",
  "运行回执": "Run receipts",
  "执行位置": "Execution locations",
  "管理账户": "Manage accounts",
  "从算子库或胶囊提取资产计划，也可以上传已有计划。保存后可核验本根已安装的文件。": "Extract an asset plan from a library or capsule, or upload an existing plan. Once saved, check the files installed on this root.",
  "选择已安装的算子库，勾选需要的算子。提取时只保存计划。": "Choose an installed library and select its operators. Extraction saves the plan without deploying it.",
  "提取后可下载胶囊中的计划原件。编辑和部署使用本根的副本。": "Extract to download the original plan from the capsule. Edit and deploy the copy on this root.",
  "“清单完整”表示已列出全部资源。打开计划，核验本根已安装的资产。": "“All entries listed” means the plan names every resource. Open the plan to verify the assets installed on this root.",
  "上传 JSON 文件即可创建自己的计划。只有原作者可以编辑，计划编号保持不变。": "Upload a JSON file to create your own plan. Only the author can edit it. The plan ID stays the same.",
  "算子库与版本": "Library and version",
  "下载目录": "Download folder",
  "核验全部文件": "Verify all files",
  "查看原始报告（JSON）": "View original report (JSON)",
  "运行次数": "Runs", "步骤": "Steps",
  "计算位置": "Compute locations", "上一级": "Parent folder", "上一页": "Previous", "上段": "Dependencies", "下一页": "Next", "下段": "Resources", "从上方选择一个算子库查看算子；若列表为空，请先安装算子库。": "Choose an operator library above to view its operators. If the list is empty, install an operator library first.", "从算子库提取资产计划": "Extract asset plan from library", "从胶囊提取资产计划": "Extract asset plan from capsule", "从这里开始": "Start here", "任务与实时步骤": "Tasks and live steps", "使用此路径": "Use this path", "依赖": "Dependencies", "保存并部署": "Save and deploy", "保存计划": "Save plan", "修订": "Revision", "全部可见账户": "All visible accounts", "全部回执 →": "All receipts →", "全部版本": "All versions", "关闭": "Close", "关闭编辑": "Close editor", "创建时间": "Created", "刷新列表": "Refresh list", "刷新图列表": "Refresh graph list", "刷新记录": "Refresh records", "取消": "Cancel", "确认": "Confirm", "可见性": "Visibility", "名称 / 图 ID": "Name / Graph ID", "后台任务": "Background tasks", "命令": "Commands", "命令回执": "Command receipts", "回执": "Receipts", "图池 · 普通账户仅本人；本根所有者/管理员可见全部账户": "Graph pool · ordinary accounts see their own only; this root's owners/admins see all accounts", "在统一命令目录中查找操作": "Find operations in the unified command catalog", "可按名称搜索或按算子库版本筛选。点击查看按钮可核对该算子所需的资产，资源来源可在下方编辑。": "Search by name or filter by library version. Select View to inspect the assets for each operator. Edit sources in the resources section below.", "已保存的图": "Saved graphs", "已保存的资产计划": "Saved asset plans", "已签发的回执": "Issued receipts", "关闭详情": "Close details", "当前账户可见": "visible to this account", "总览": "Overview", "所有者": "Owner", "所有者 / 执行端": "Owner / executor", "所有者 / 权限": "Owner / permissions", "打包与运行胶囊": "Build and run capsules", "打开路径": "Open path", "执行记录": "Execution records", "把工作交给另一台机器": "Hand work to another machine", "折叠依赖": "Collapse dependencies", "折叠清单": "Collapse list", "按本根算子库提取": "Extract from this root's libraries", "按本根胶囊提取": "Extract from this root's capsules", "按编号载入": "Load by ID", "按计划编号载入": "Load by plan ID", "提交时间": "Submitted", "搜索依赖": "Search dependencies", "搜索算子": "Search operators", "操作": "Actions", "文件 / 文件夹条目": "File / folder entries", "时间": "Time", "最近任务": "Recent tasks", "最近运行": "Last run", "本根": "This root", "构建图": "Build a graph", "查看根": "View root", "根": "Root", "模块": "Modules", "正在读取…": "Loading…", "正在读取已保存的图…": "Loading saved graphs…", "正在读取已安装算子库…": "Loading installed libraries…", "正在读取本根胶囊…": "Loading this root's capsules…", "步骤 / 未解析资源": "Steps / unresolved resources", "每页": "Per page", "清空选择": "Clear selection", "点击一行查看结构化详情": "Click a row to view structured details", "版本": "Version", "状态": "Status", "画布": "Canvas", "第 0 / 0 页": "Page 0 / 0", "筛选算子": "Filter operators", "筛选结果全选": "Select all filtered", "简体中文": "Simplified Chinese", "算子": "Operators", "算子库": "Operator libraries", "类型": "Type", "继续工作": "Continue working", "胶囊": "Capsules", "节点 / 连接": "Nodes / edges", "计划文件（.json）": "Plan file (.json)", "计划编辑": "Plan editor", "让计算在正确的位置发生。这里是当前根的状态、入口和最近活动。": "Let computation happen in the right place. Here is the current root's status, entry points, and recent activity.", "账户": "Accounts", "资产": "Assets", "资产工作台": "Asset workbench", "资源": "Resources", "运行命令": "Run commands", "这里只显示你自己的任务与回执。打开任务可查看执行进度。": "Only your tasks and receipts appear here. Open a task to see its progress.", "远端": "Remotes", "连接算子，保存可复用的计算图": "Connect operators to save reusable computation graphs", "选择已有实体资源": "Choose an existing resource", "＋ 添加资源条目": "＋ Add resource entry", "回执类型": "Receipt type", "搜索已保存的图": "Search saved graphs", "胶囊列表筛选": "Capsule list filters", "按标识、名称或类别筛选": "Filter by ID, name, or category", "搜索依赖名称、库名或标题": "Search dependency names, library names, or titles", "搜索图名、图 ID、所有者": "Search graph name, graph ID, or owner", "筛选算子名称或标题": "Filter operator names or titles", "输入计划编号": "Enter plan ID", "查询与执行只表示命令类别（只读查询或会改变状态的执行），不是安全等级；危险操作仍需相应权限和一次性票据。": "Query and invoke only indicate whether a command reads or changes state; they are not security levels. Dangerous operations still require the appropriate permission and a one-time ticket.", "03 · 按本根查询计划": "03 · Query plans on this root", "连接远端根": "Connect remote root", "选择匹配的根，查看实时进度": "Choose a matching root and view live progress", "每条资源右侧的“编辑”可在下载源与本根已有路径之间切换；链接可手填本机绝对路径。保存仍以服务端的路径校验与权限检查为准。": "The “Edit” button beside each resource switches between a download source and a path already on this root; a link may be a manually entered absolute path on this machine. Saving remains subject to server-side path validation and permission checks.", "上传资产计划到本根": "Upload asset plan to this root", "上传计划到本根": "Upload plan to this root", "普通用户": "Standard user", "管理员": "Administrator"};
Object.assign(I18N_ZH, {
  "Access": "权限",
  "Scope": "权限范围",
  "Analysis history": "分析历史",
  "Discover operators and read your own analysis results and exports.": "发现算子，查看和导出自己的分析结果。",
  "Graph drafting assistant": "计算图起草助手",
  "Can discover operators, create new graphs, inspect revisions by ID and preview existing capsules. Cannot edit existing graphs, run jobs or read results.": "可检索算子、新建计算图、按修订号查看和检查图、预览已有胶囊。不能修改已有图、运行任务或读取结果。",
  "Read-only results assistant": "只读结果助手",
  "Can search this account’s entire analysis history, read results and export them. Cannot run analyses or use remote or admin tools.": "可查询此账户的全部分析历史，读取并导出结果。不能运行分析，也不能使用远程或管理工具。",
  "All current account permissions": "当前账户全部权限",
  "Includes all commands available to this account, including file exchange and running jobs. Role changes take effect on the next call. Required approvals still apply.": "可使用当前账户的全部可用命令，包括文件交换和运行任务。角色变动在下次调用时生效，需审批的操作仍须审批。",
  "Custom scope": "自定义权限",
  "Enable this token for MCP": "启用此令牌作为 MCP 服务令牌",
  "Execution locations": "执行位置",
  "Compute locations": "执行位置",
  "Create graphs, build capsules and view results in this workspace.": "在当前工作空间编图、构建胶囊和查看结果。",
  "Choose where to run and track progress": "选择计算位置并查看进度",
  "Manage HTTPS connections": "管理 HTTPS 连接",
  "Choose compute location": "选择计算位置",
  "Sign in with your account on the computing root. Choose where to run on the Capsules page.": "请使用计算根的账号登录。在胶囊页选择运行位置。",
  "Enter an HTTPS host and optional port. Studio verifies the destination before asking you to sign in.": "请填写 HTTPS 主机名和可选端口。验证目标根后，再登录该根的 OperonSI 账户。",
  "Refresh files": "刷新文件", "Folder": "文件夹",
  "Folders and CSV files": "文件夹与 CSV 文件", "Up one folder": "上一级", "Check CSV": "核验 CSV",
  "Add a private compute location": "添加个人计算位置",
  "To create the owner account for this root, run these commands on the machine hosting the workspace. The owner can also manage libraries and assets.": "请在运行此工作空间服务的机器上依次执行以下命令，创建本根的所有者账户。所有者也能管理算子库和资产。",
  "For a custom root, add --root and the same quoted path after the program name in both commands.": "如使用自定义根目录，请在两条命令的程序名后都加上 --root 和同一个用引号括起的路径。",
  "Store the recovery secret securely. Sign in as admin with the one-time password. Here admin is the owner’s default username.": "请妥善保存恢复密钥，用一次性初始密码登录。admin 是所有者的默认账户名。",
  "For the portable version, open another terminal in the OperonSI folder you started Studio from. In both commands, replace operonsi with .\\operonsi.cmd in PowerShell or ./operonsi on Linux, even if operonsi is on PATH.": "使用解压版时，请在启动 Studio 的 OperonSI 文件夹中另开终端。即使 PATH 中已有 operonsi，两条命令也都要把开头的 operonsi 换成 PowerShell 中的 .\\operonsi.cmd 或 Linux 中的 ./operonsi。",
  "Service address": "服务地址",
  "Add and connect": "添加并连接",
  "Run on": "计算位置",
});
const LANGUAGE_KEY = "operonsi.language";
function normalizeText(value) {
  return String(value || "").replace(/\s+/g, " ").trim();
}
function currentLanguage() {
  if (state.preferences) return state.preferences.language;
  let stored = null;
  try { stored = localStorage.getItem(LANGUAGE_KEY); } catch (_) { stored = null; }
  return stored === "en" ? "en" : "zh";
}
function L(zh, en) {
  return currentLanguage() === "zh" ? zh : en;
}
function currentTheme() {
  return state.preferences?.theme || "auto";
}

function renderPreferenceOptions() {
  const picker = $("#start-page");
  const pages = ["canvas","operators","libraries","assets","capsules","receipts","remotes","profile","workspace","preferences"];
  if (canManageAccounts()) pages.push("accounts", "update");
  picker.replaceChildren(...pages.map(name => new Option(name === "canvas" ? L("计算图","Graph") :
    L(...PAGE_TITLES[name]), name)));
  picker.value = pages.includes(state.preferences?.start_page) ? state.preferences.start_page : "canvas";
}

let preferenceWrites = Promise.resolve();
function savePreference(key, value) {
  if (!state.preferences || !state.token) return;
  const epoch = state.sessionEpoch, note = $("#preferences-status");
  const current = () => epoch === state.sessionEpoch && state.token;
  state.preferences[key] = value;
  note.textContent = L("正在保存…", "Saving…");
  const pending = preferenceWrites = preferenceWrites.then(async () => {
    if (!current()) return;
    try {
      const saved = await api("/api/preferences", {method:"POST", body:JSON.stringify({[key]:value})});
      if (!current() || pending !== preferenceWrites) return;
      if (!saved.preferences) throw new Error("No account preferences");
      state.preferences = saved.preferences;
      if (key === "run_queue") return;
      applyTheme();
      applyLanguage();
      renderPreferenceOptions();
      note.textContent = L("已保存到账户。","Saved to your account.");
    } catch {
      if (current()) note.textContent = L("保存失败，请重新选择。","Could not save. Select again to retry.");
    }
  });
}
function applyTheme() {
  const theme = currentTheme();
  if (theme === "auto") delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = theme;
  const picker = $("#theme");
  if (picker) picker.value = theme;
}
Object.assign(I18N_ZH, {
  "Refresh history": "刷新历史记录",
  "Import a server file (.whl)": "导入服务器文件（.whl）",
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
  "Build with these inputs": "用当前输入打包", "Review on canvas": "在画布核对",
  "My saved revisions": "我的图修订", "Graph name, ID or revision": "图名、图 ID 或修订",
  "Graph ID": "图标识", "Graph name": "图名称", "Open capsule": "打开胶囊",
  "Graph details": "图详情", "Duplicate as a new graph": "复制为新图",
  "Generated automatically. Renaming the graph keeps its ID.": "标识由系统自动生成，修改图名称不会改变标识。",
  "Computation graph": "计算图", "Operator palette": "算子列表", "Choose reader": "选择读取器",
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
  "Location and account to check": "待核对的位置与账户", "Check plan and access": "核对计划和账户",
  "Check access without sending the plan. Only send a capsule after reviewing the inputs and destination.": "核对账户不会发送计划。请先核对输入与目的地，再确认是否发送胶囊。",
  "Collect remote run": "查收远端运行", "Cancel remote run": "取消远端运行",
  "Preview transfer": "预览外发内容", "Run locally": "在本根运行", "Look up result": "查询结果", "Group statistics": "分组统计",
  "Download table (JSON)": "下载表格（JSON）", "Group label": "组名", "Count": "有效值个数", "Sum": "合计",
  "Mean": "均值", "Group means": "各组均值", "Download SVG": "下载 SVG",
  "Summary report": "汇总报告", "Download report": "下载报告"
});
const PAGE_TITLES = {
  overview: ["总览", "Overview"], commands: ["命令", "Commands"], modules: ["模块", "Modules"],
  plans: ["计划", "Plans"], operators: ["算子", "Operators"],
  workspace: ["工作区", "Workspace"], libraries: ["算子库", "Libraries"], profile: ["我的", "Profile"], accounts: ["管理账户", "Manage accounts"],
  tokens: ["令牌", "Tokens"], root: ["根", "Root"], canvas: ["画布", "Canvas"],
  capsules: ["胶囊", "Capsules"], assets: ["资产", "Assets"], receipts: ["回执", "Receipts"],
  remotes: ["服务地址", "Service URL"],
  preferences: ["个性化", "Personalization"], update: ["更新", "Updates"],
};
function applyPageTitle(name) {
  let page = name;
  if (!page) {
    const appVisible = $("#app-view") && !$("#app-view").hidden;
    page = appVisible ? ((location.hash || "#/canvas").slice(2) || "canvas") : "login";
  }
  if (page === "login") {
    document.title = `${L("登录", "Sign in")} · OperonSI 1.1.1`;
    return;
  }
  if (!PAGE_TITLES[page]) page = "overview";
  const labels = PAGE_TITLES[page];
  const account = state.account?.username;
  document.title = [account, currentLanguage() === "zh" ? labels[0] : labels[1], "OperonSI 1.1.1"].filter(Boolean).join(" · ");
}
function applyLanguage() {
  const language = currentLanguage();
  const workspaceLabel = L("工作区", "Workspace");
  if ($("#menu-workspace").textContent !== workspaceLabel) $("#menu-workspace").textContent = workspaceLabel;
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
const sharedPackage = (() => {
  let generation = 0, reviewed = null, busy = false;
  const field = () => $("#library-adopt-name");
  const status = (message, error = false) => {
    const note = $("#library-status");
    note.hidden = !message;
    note.textContent = message;
    note.classList.toggle("error", error);
  };
  function render() {
    const permitted = canManageAccounts() && hasCommand("library.apply");
    $("#library-installer").hidden = !permitted;
    $("#library-install-title").textContent = L("安装算子库", "Install a library");
    $("#library-adopt-title").textContent = L("从共享胶囊提取算子", "Extract operators from a shared capsule");
    $("#library-browse").textContent = L("选择共享算子库包", "Choose shared wheel");
    $("#library-adopt-browse").textContent = L("选择共享胶囊", "Choose shared capsule");
    $("#library-name-label").textContent = L("集合名称", "Collection name");
    $("#library-adopt").textContent = L("确认提取", "Confirm extraction");
    $("#library-install").textContent = L("确认安装", "Confirm installation");
    $("#library-adopt-browse").disabled = $("#library-browse").disabled = busy || !permitted;
    const capsule = reviewed?.kind === "shared_capsule";
    $("#library-install").disabled = busy || !reviewed || !permitted || capsule;
    field().disabled = busy || !capsule || !permitted;
    $("#library-adopt").disabled = field().disabled || !field().value.trim();
    $("#library-review").hidden = !permitted || !reviewed;
    $("#library-file").value = reviewed && !capsule ? reviewed.origin : "";
    $("#library-origin").textContent = reviewed?.origin || "";
    $("#library-sha256").textContent = reviewed ? "SHA-256  " + reviewed.sha256 : "";
    $("#library-review-note").textContent = !reviewed ? "" : capsule
      ? L("提取只生成算子集合包。安装前需另行核对提交的代码及其来源。",
          "Extraction creates a package only. Review the code and its origin before installing it.")
      : reviewed.name + " · " + reviewed.version + (reviewed.subset
        ? L(" · 算子子集，来源胶囊 ", " · Operator subset from capsule ") + reviewed.capsule_id : "");
    $("#library-reviewed-count").textContent = !reviewed ? "" :
      L("原始算子标识", "Original operator identities") + " · " + reviewed.operators.length;
    $("#library-reviewed-operators").replaceChildren(...(reviewed?.operators || []).map(op => {
      const item = document.createElement("li");
      item.textContent = bindingLabel(op);
      return item;
    }));
  }
  function reset() {
    generation++;
    reviewed = null;
    busy = false;
    field().value = "";
    $("#library-detail").hidden = true;
    $("#library-detail").textContent = "";
    status("");
    render();
  }
  async function perform(kind, args, commit = false) {
    if (busy || !canManageAccounts()) return;
    const seq = ++generation, epoch = state.sessionEpoch;
    const current = () => epoch === state.sessionEpoch && seq === generation && canManageAccounts();
    const capsule = kind === "shared_capsule";
    const previous = reviewed;
    const invalid = () => Object.assign(new Error("Invalid package review"), {code:"review_changed"});
    function checkReview(row, file, expected) {
      if (row?.origin !== file || !assetDigest(row?.sha256) || !Array.isArray(row.operators) ||
          !row.operators.length || !row.operators.every(validBinding)) throw invalid();
      if (expected && (row.capsule_id !== expected.capsule_id || row.version !== expected.version ||
          row.operators.length !== expected.operators.length ||
          !row.operators.every((op, i) => sameBinding(op, expected.operators[i])))) throw invalid();
    }
    busy = true;
    if (!commit) { reviewed = null; field().value = ""; }
    render();
    $("#library-detail").hidden = true;
    status(L("正在复核共享文件…", "Checking shared material…"));
    try {
      const command = capsule ? "library.adopt" : commit ? "library.apply" : "library.review";
      const result = await runQuery(command, args);
      if (!current()) return;
      checkReview(result, args.file, commit && previous);
      if (commit && (args.sha256 !== result.sha256 || result.name !== (capsule ? args.name : previous.name))) throw invalid();
      if (!commit) {
        reviewed = {...result, kind};
        field().value = capsule ? result.name : "";
        status(L("请核对共享文件、摘要及算子列表。", "Check the shared file, digest and operator list."));
        return;
      }
      reviewed = null;
      field().value = "";
      const detail = $("#library-detail");
      if (capsule) {
        if (!/^@root\/operator-packages\/[^/]+\.whl$/.test(result.file) || !assetDigest(result.wheel_sha256)) throw invalid();
        detail.textContent = result.file + "\nSHA-256  " + result.wheel_sha256;
        detail.hidden = false;
        status(L("提取完成，正在复核新生成的包…", "Extracted. Checking the new package…"));
        const wheel = await runQuery("library.review", {file:result.file});
        if (!current()) return;
        checkReview(wheel, result.file, result);
        if (wheel.sha256 !== result.wheel_sha256 || wheel.name !== result.name || wheel.subset !== true) throw invalid();
        reviewed = {...wheel, kind:"library"};
        status(L("已选中提取的算子库包，尚未安装。核对来源、摘要和算子列表后，点击「确认安装」。",
          "The extracted wheel is selected. Review its origin, digest and operators, then choose Confirm installation."));
        return;
      }
      detail.textContent = result.name + " · " + result.version + "\nSHA-256  " + result.sha256;
      detail.hidden = false;
      status(L("算子库安装完成。可在资产库按原始算子库与版本生成计划。", "Installed. Use the original library and version to generate an asset plan."));
      await loadLibrariesPage();
    } catch (error) {
      if (!current()) return;
      if (!(capsule && commit && reviewed && ["library_name_invalid", "output_conflict"].includes(error.code))) {
        reviewed = null;
        field().value = "";
      }
      const messages = {
        library_name_invalid:L("请保留默认胶囊号，或使用小写字母开头、只含小写字母、数字和连字符的名称，最多 64 个字符。", "Keep the capsule ID or use up to 64 lowercase letters, digits and hyphens, starting with a letter."),
        output_conflict:L("已有同名包。请改名后重新提取，或点击「选择共享算子库包」核对已有文件。", "That wheel exists. Rename this collection or choose the existing shared wheel for review."),
        library_exists:L("该名称和版本已经安装。请核对下方的已安装列表。", "This name and version are already installed. Check the installed list."),
        library_identity_conflict:L("相同标识的算子内容不一致，无法安装。请核对来源和版本。", "The same operator identity has different contents. Check its origin and version."),
        review_changed:L("复核结果与所选文件不一致。请重新选择文件并核对。", "Review mismatch. Select and review the file again."),
        library_digest_mismatch:L("算子库包已变更。请重新选择并核对。", "The wheel changed. Select it again for review."),
        capsule_changed:L("胶囊已变更。请重新选择并核对。", "The capsule changed. Select it again for review.")
      };
      status(messages[error.code] || b80ErrorBrief(error), true);
    } finally {
      if (current()) { busy = false; render(); }
    }
  }
  function bind() {
    $("#library-browse").onclick = event => chooseServerImport(event.currentTarget, "library",
      file => perform("library", {file:file.path}));
    $("#library-adopt-browse").onclick = event => chooseServerImport(event.currentTarget, "shared_capsule",
      file => perform("shared_capsule", {file:file.path}));
    field().oninput = () => { $("#library-adopt").disabled = busy || !reviewed || !field().value.trim(); };
    $("#library-install").onclick = () => {
      if (reviewed?.kind === "library") perform("library", {file:reviewed.origin, sha256:reviewed.sha256}, true);
    };
    $("#library-adopt").onclick = () => {
      if (reviewed?.kind === "shared_capsule") perform("shared_capsule",
        {file:reviewed.origin, name:field().value.trim(), sha256:reviewed.sha256}, true);
    };
    render();
  }
  return {bind, render, reset};
})();

async function refreshInstalledLibraries() {
  sharedPackage.render();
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

const MAX_ANALYSIS_NODES = 64;

async function verifiedContent(file, type) {
  const invalid = () => new Error(L("下载文件核验失败。", "Download verification failed."));
  if (file?.media_type !== type || typeof file.content !== "string") throw invalid();
  if (file.encoding !== undefined) throw invalid();
  const bytes = new TextEncoder().encode(file.content);
  if (bytes.length !== file.bytes || !crypto.subtle || await contentDigest(bytes) !== file.sha256) throw invalid();
  return file.content;
}

function newRequestId() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, "0")).join("");
}

function writerResultText(files) {
  return "{" + Object.keys(files).sort().map(key => JSON.stringify(key) + ":" + JSON.stringify(files[key])).join(",") + "}";
}

const capsuleChecks = (() => {
  function validProgress(p) {
    return p && [p.completed, p.total, p.reused].every(Number.isSafeInteger) &&
      0 <= p.reused && p.reused <= p.completed && p.completed <= p.total && p.total > 0 &&
      (p.current === null ? p.completed > 0 && p.operator === null :
        p.completed < p.total && p.current === p.completed + 1 &&
        validBinding(p.operator));
  }

  function validPreview(data) {
    const count = n => Number.isSafeInteger(n) && n >= 0;
    if (data.pending_runs !== undefined || data.target != null) return false;
    return /^cap_[0-9a-f]{64}$/.test(data.capsule_id) && /^[0-9a-f]{64}$/.test(data.revision) &&
      count(data.plan_bytes) && data.plan_bytes > 0 && count(data.input_bytes) &&
      Array.isArray(data.inputs) && data.inputs.every(item => typeof item?.id === "string" && count(item.bytes)) &&
      data.inputs.reduce((sum, item) => sum + item.bytes, 0) === data.input_bytes &&
      Array.isArray(data.operators) && data.operators.length > 0 && data.operators.every(validBinding) &&
      new Set(data.operators.map(op => JSON.stringify(operatorBinding(op)))).size === data.operators.length;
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

  // Bind the result to its frozen plan and the output digests.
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

  function interrupted(error) {
    return error instanceof TypeError || error.status === 408 || error.status >= 500 ||
      ["remote_timeout", "remote_unreachable", "request_in_progress"].includes(error.code);
  }

  return {validPreview, validProgress, validStepOutputs, matchingSteps, interrupted};
})();

function route() {
  ++state.routeEpoch;
  if (!state.token || $("#app-view").hidden) {
    applyPageTitle("login");
    return;
  }
  const page = (location.hash || "#/canvas").slice(2) || "canvas";
  const names = ["overview", "canvas", "commands", "modules", "operators", "libraries", "profile", "workspace", "accounts", "root", "capsules", "remotes", "assets", "receipts", "preferences", "update"];
  let name = names.includes(page) ? page : "canvas";
  if (!names.includes(page)) history.replaceState(null, "", "#/canvas");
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
  if (["accounts","update"].includes(name) && !canManageAccounts()) {
    name = "profile";
    history.replaceState(null, "", "#/profile");
  }
  if (["libraries", "root"].includes(name) && !canAccessAdminPages()) {
    name = "overview";
    location.hash = "#/overview";
  }
  if (name !== "canvas") {
    $("#canvas-inspector dialog[open]")?.close();
    canvasRuns.close();
  }
  if (name !== "assets" && !$("#page-assets").hidden) managedAssets.reset();
  if (name !== "workspace") $("#page-workspace .ws-name-dialog[open]")?.close();
  if (name !== "libraries" && !$("#page-libraries").hidden) sharedPackage.reset();
  applyPageTitle(name);
  for (const candidate of names) {
    $(`#page-${candidate}`).hidden = candidate !== name;
  }
  for (const link of document.querySelectorAll("#nav a, #profile-menu a")) {
    const selected = link.getAttribute("href") === `#/${name}`;
    link.classList.toggle("active", selected);
    if (selected) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  if (name !== "receipts" && b80ReceiptId) b80ClearReceiptDetail();
  if (name === "overview") { refreshStatus(); loadRootTargets(); }
  if (name === "canvas") canvasState.ready = initCanvas().catch((error) => canvasResult(b80ErrorBrief(error)));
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
    if (canManageTokens()) loadTokens().catch(() => {});
  }
  if (name === "workspace") workspaceView.open();
  if (name === "accounts") {
    loadAccounts().catch(() => {});
  } else if (state.accountDetail?.ephemeral ||
             ["account.creating", "account.resetting"].includes(state.accountDetail?.key)) {
    // A one-time password, including a pending reply, belongs to this visit.
    state.accountOpSeq += 1;
    state.accountDetail = null;
    renderAccountDetail();
  }
  if (name === "preferences") renderPreferenceOptions();
  if (name === "update") {
    renderStudioRelease();
    requestStudioUpdate();
  }
  if (name === "root") refreshRoot();
  if (name === "remotes") {
    refreshStatus();
    loadRemotes().catch((error) => setRemoteNotice(errorNotice(error)));
  }
  // The login and hashchange routes can finish in either order. A second
  // route for this visit must not discard the request the user already chose.
  if (name === "assets" && !state.assetLibraryRead) {
    const epoch = state.sessionEpoch;
    managedAssets.load().catch((error) => {
      if (epoch === state.sessionEpoch) assetStatus(b80ErrorBrief(error), true);
    });
  }
}

function signOutLocal() {
  history.replaceState(null, "", location.pathname + location.search);
  state.token = "";
  state.account = null;
  sessionStorage.removeItem("operonsi.token");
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
  managedAssets.labels();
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
  renderAccountDetail();
  if (canManageTokens()) {
    renderTokenRows();
    renderTokenDetail();
  } else {
    syncTokenOwnerGate();
  }
}

function bind() {
  $("#login-form").addEventListener("submit", login);
  $("#login-lang").addEventListener("change", (event) => {
    try { localStorage.setItem(LANGUAGE_KEY, event.target.value); } catch (_) { /* ignore */ }
    applyLanguage();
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
  $("#start-page").addEventListener("change", event => savePreference("start_page", event.target.value));
  $("#theme").addEventListener("change", (event) => {
    savePreference("theme", event.target.value);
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
  function checkRootStatus() {
    if (state.token && !document.hidden && !state.refreshingStatus) refreshStatus();
  }
  document.addEventListener("visibilitychange", checkRootStatus);
  setInterval(checkRootStatus, 60000);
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
  managedAssets.bind();
  for (const [id, read] of [
    ["#studio-copy", () => $("#studio-url").textContent],
    ["#mcp-copy", () => $("#mcp-url").textContent],
  ]) {
    $(id).addEventListener("click", async () => {
      const value = read();
      if (!value) return;
      const copied = await copyText(value);
      if (read() === value) {
        $(id).textContent = copied ? L("已复制", "Copied") : L("复制失败", "Copy failed");
      }
    });
  }
  $("#refresh-remotes").addEventListener("click", () => {
    refreshStatus();
    loadRemotes().catch((error) => setRemoteNotice(errorNotice(error)));
  });
  $("#capsule-rows").addEventListener("click", (event) => {
    const target = event.target && event.target.closest ? event.target.closest("button") : null;
    if (!target) return;
    if (target.dataset.capsuleOpen) return openCapsuleReview(target.dataset.capsuleOpen);
    const id = target.getAttribute("data-capsule");
    if (id) verifyCapsule(id);
  });
  $("#create-account").addEventListener("click", async () => {
    if (!canManageAccounts()) return;
    const epoch = state.sessionEpoch;
    const name = await askCredential(L("新账户为普通用户。", "The new account starts as an ordinary user."),
      {secret:false, title:L("新建用户", "Create user")});
    if (name?.trim() && epoch === state.sessionEpoch) await accountAction("create", name.trim());
  });
  $("#refresh-accounts").addEventListener("click", () => {
    loadAccounts().catch(() => {});
  });
  $("#profile-password-form").addEventListener("submit", changePassword);
  $("#studio-check").addEventListener("click", () => requestStudioUpdate());
  $("#studio-install").addEventListener("click", () => requestStudioUpdate("install"));
  $("#studio-import").addEventListener("click", event =>
    chooseServerImport(event.currentTarget, "studio", file => requestStudioUpdate("import",file)));
  $("#account-rows").addEventListener("click", (event) => {
    if (!event.target || !event.target.getAttribute) return;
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
    if (!canManageTokens()) { syncTokenOwnerGate(); return; }
    loadTokens().catch(() => {});
  });
  $("#token-preset").addEventListener("change", syncTokenPreset);
  $("#token-issue-form").addEventListener("submit", (event) => { event.preventDefault(); issueToken(); });
  $("#token-issue").addEventListener("click", () => { if (canManageTokens()) issueToken(); });
  const copyConfig = $("#token-copy-config");
  if (copyConfig) copyConfig.addEventListener("click", copyMcpClientConfig);
  $("#token-show-revoked").addEventListener("change", () => {
    if (canManageTokens()) loadTokens().catch(() => {});
    else syncTokenOwnerGate();
  });
  if ($("#lang")) {
    $("#lang").addEventListener("change", () => {
      savePreference("language", $("#lang").value);
      renderPreferenceOptions();
      applyLanguage();
      renderLocalizedSnapshots();
      sharedPackage.render();
      canvasRuns.localize();
      if (typeof refreshCanvasStatus === "function") refreshCanvasStatus();
      renderCapsulePool();
      if (!$("#page-capsules").hidden) showCapsuleFiles();
      if ($("#canvas-saved-pool").matches(":popover-open")) personalFiles($("#canvas-graph-files"), "graph", openPersonalGraph);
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
        loadProfile().catch(() => {});
        if (canManageTokens()) loadTokens().catch(() => {});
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
  sharedPackage.bind();
  $("#library-rows").addEventListener("click", (event) => {
    const button = event.target.closest && event.target.closest("button[data-uninstall]");
    if (button) uninstallLibrary(button.getAttribute("data-uninstall"), button.getAttribute("data-version"), button.getAttribute("data-target") || "local");
  });
  applyLanguage();
  watchLanguageChanges();


  $("#run-capsule").addEventListener("change", refreshRunComputeNodes);
  $("#run-personal-capsule").addEventListener("click", () => openPersonalCapsule());
  if ($("#run-capsule-start")) $("#run-capsule-start").addEventListener("click", () => runCapsule());
  if ($("#refresh-runs")) $("#refresh-runs").addEventListener("click", () => {
    loadCapsulesPage().catch((error) => {
      $("#run-status").hidden = false;
      $("#run-status").textContent = `${b80ErrorBrief(error)}`;
    });
  });

  $("#token-rows").addEventListener("click", (event) => {
    if (!canManageTokens()) { syncTokenOwnerGate(); return; }
    if (!event.target || !event.target.closest) return;
    const revoke = event.target.closest("button[data-revoke]");
    if (revoke) { revokeToken(revoke.getAttribute("data-revoke")); return; }
  });
  $("#refresh-root").addEventListener("click", refreshRoot);
  $("#root-audit").addEventListener("click", loadRootAudit);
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
  $("#capsule-local-inputs").addEventListener("change", renderCapsuleGraphPicker);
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
    if (event.dataTransfer.types.includes("Files")) return;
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
    Object.assign(canvasState.palette, {source:"reader", page:0});
    $("#canvas-search").value = "";
    renderCanvasPalette();
    $("#canvas-search").focus();
    canvasStatus("选择读取器，再在输入端口选择服务器文件。", "Choose a reader, then select a server file at its input port.");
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
    chooseServerImport(event.currentTarget, "graph", importCanvasGraph);
  });
  $("#canvas-check").addEventListener("click", checkCanvas);
  $("#canvas-submit").addEventListener("click", () => canvasRuns.review());
  $("#canvas-compare").addEventListener("click", compareCanvas);
  $("#canvas-keep").addEventListener("click", () => saveCanvas(true));
  $("#canvas-build").addEventListener("click", () => buildCanvas());
  $("#canvas-use").addEventListener("click", () => canvasRuns.review());
  $("#canvas-graph-id").addEventListener("change", event => {
    const input = event.currentTarget;
    if (!input.value.trim() && canvasTabs.id()) input.value = "graph_" + canvasTabs.id().slice(3);
    canvasTabs.titleChanged();
    canvasSyncActions();
  });
  $("#canvas-graph-id").addEventListener("input", () => {
    canvasState.conflict = null;
    canvasResult("");
    canvasSyncActions();
  });
  $("#canvas-name").addEventListener("input", () => {
    canvasState.originalName = null;
    canvasTabs.titleChanged();
    canvasSyncActions();
  });
  $("#canvas-open").addEventListener("click", () => openCanvas().catch((error) => canvasResult(`${b80ErrorBrief(error)}`)));
  $("#canvas-open-capsule").addEventListener("click", () => canvasRuns.browse());
  for (const type of ["dragover", "drop"]) document.addEventListener(type, event => {
    if (event.dataTransfer?.types.includes("Files")) {
      event.preventDefault();
      event.dataTransfer.dropEffect = "none";
    }
  });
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
      state.account = { username: profile.username, role: profile.role || "",
                        is_owner: profile.is_owner === true, created_at: profile.created_at };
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
function assetDigest(value) {
  return typeof value === "string" && /^[a-f0-9]{64}$/.test(value);
}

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
    toggle.textContent = state.assetOperatorsCollapsed ? L("展开清单", "Expand list") : L("折叠清单", "Collapse list");
    toggle.setAttribute("aria-expanded", state.assetOperatorsCollapsed ? "false" : "true");
    toggle.disabled = boxes.length === 0;
  }
  const host = $("#asset-operators");
  if (host) host.hidden = Boolean(state.assetOperatorsCollapsed);
}

function filterAssetOperators() {
  const input = $("#asset-operator-filter");
  const term = String((input && input.value) || "").trim().toLowerCase();
  for (const label of document.querySelectorAll("#asset-operators label[data-operator-entry]")) {
    label.hidden = Boolean(term) && !String(label.dataset.operatorEntry || "").includes(term);
  }
  renderAssetOperatorCount();
}

const managedAssets = (() => {
  let current = null, selected = null, plans = [], libraries = new Map(), pending = false;
  const permitted = () => canManageAccounts() && hasCommand("asset.inventory");
  const active = request => request && current === request && request.epoch === state.sessionEpoch && permitted();
  const library = () => libraries.get($("#asset-plan-library").value);
  const fields = item => ({plan_id:item.plan_id, content_sha256:item.content_sha256});
  const info = item => [item.library, item.version, item.operators.length + L(" 个算子", " operators")].join(" · ");
  function labels() {
    const words = {
      title:["资产库","Asset library"], "library-label":["原始算子库与版本","Original library and version"],
      "filter-label":["筛选算子或安装集合","Find operators or installed collections"], "select-visible":["筛选结果全选","Select matches"],
      "clear-operators":["清空选择","Clear selection"], "resolve-library":["生成资产计划","Generate plan"],
      "saved-title":["共享资产计划","Shared asset plans"], "saved-refresh":["刷新","Refresh"],
      "plan-run":["确认部署","Confirm deployment"],
    };
    for (const [id, text] of Object.entries(words)) $("#asset-" + id).textContent = L(...text);
    $("#asset-guidance").textContent = permitted() ?
      L("计划按算子的原始库名和版本生成。安装集合是提供这些算子的包，从胶囊提取时可以另行命名。计划保存在 @root/asset-plans/，部署前请核对版本和摘要。",
        "Plans use the original library name and version. An installed collection is the package that provides the operators. You can rename it during capsule extraction. Check the version and digest of the plan in @root/asset-plans/ before deployment.") :
      L("管理员负责准备本根资产。缺少依赖时，请在站内信中提供算子名称和版本。",
        "Administrators prepare assets. For missing dependencies, send the operator name and version by internal mail.");
    $("#asset-authoring").hidden = $("#asset-inventory").hidden = !permitted();
    for (const [element, words] of state.assetMessages) element.textContent = L(...words);
    for (const [i, element] of [...document.querySelectorAll("#asset-operators .asset-operator-title")].entries()) {
      element.textContent = library()?.items[i]?.description?.[currentLanguage()] || "";
    }
    const placeholder = $("#asset-plan-library option[value='']");
    if (placeholder) placeholder.textContent = libraryPrompt();
    renderCollections();
    renderPlans();
  }
  function controls() {
    const busy = !active(current) || pending;
    $("#asset-saved-refresh").disabled = busy;
    $("#asset-resolve-library").disabled = busy || !selectedAssetOperators().length;
    $("#asset-plan-run").disabled = busy || !selected;
    $("#asset-authoring").inert = busy;
    $("#asset-saved-rows").inert = busy;
    renderAssetOperatorCount();
  }
  function renderPlans() {
    const list = $("#asset-saved-rows");
    $("#asset-saved-count").textContent = plans.length ? String(plans.length) : L("尚无计划", "No plans");
    list.replaceChildren(...plans.map((item, index) => {
      const row = document.createElement("div");
      row.className = "managed-plan";
      const label = document.createElement("div"), detail = document.createElement("small");
      label.textContent = info(item);
      detail.className = "muted";
      detail.textContent = [item.owner, assetBytes(item.bytes_total), item.content_sha256.slice(0,16) + "…"].join(" · ");
      label.append(detail);
      const button = document.createElement("button");
      button.type = "button";
      button.dataset.reviewPlan = String(index);
      button.textContent = L("核对部署", "Review deployment");
      button.onclick = () => perform("preview", item);
      row.append(label, button);
      return row;
    }));
    $("#asset-deployment").hidden = !selected;
    $("#asset-preview-title").textContent = selected ? info(selected) : "";
    $("#asset-preview-path").textContent = selected?.path || "";
    $("#asset-preview-digest").textContent = selected ? "SHA-256  " + selected.content_sha256 : "";
    $("#asset-preview-summary").textContent = selected ?
      [selected.operators.join(", "), assetBytes(selected.bytes_total),
       L("需下载 ", "Downloads ") + selected.preview.network_downloads,
       L("已具备 ", "Already installed ") + selected.preview.skipped.length].join(" · ") : "";
    $("#asset-preview-count").textContent = selected ? L("文件清单", "Files") + " · " + selected.entries.length : "";
    $("#asset-preview-items").replaceChildren(...(selected?.entries || []).map(item => {
      const li = document.createElement("li");
      li.textContent = [item.id, item.platform, assetBytes(item.size), item.sha256].join(" · ");
      return li;
    }));
    controls();
  }
  function libraryPrompt() {
    return libraries.size ? L("请选择原始算子库","Choose an original library") :
      L("没有已安装的算子库","No installed libraries");
  }
  function renderCollections() {
    const host = $("#asset-collections");
    host.replaceChildren();
    if (permitted() && library()) {
      for (const [name, source] of library().collections) {
        const details = document.createElement("details"), summary = document.createElement("summary");
        const count = source.operators.length;
        summary.textContent = [L("安装集合 ", "Installed collection ") + name,
          source.subset && L("胶囊子集", "Capsule subset"),
          L("本组 " + count + " 个算子", count + (count === 1 ? " operator" : " operators") + " in this group")
        ].filter(Boolean).join(" · ");
        details.append(summary, source.operators.join(", "));
        host.append(details);
      }
    }
    host.hidden = !host.childElementCount;
  }
  function renderCatalog(catalog, refresh) {
    const picker = $("#asset-plan-library");
    const previous = picker.value;
    const checked = refresh ? new Set(selectedAssetOperators()) : null;
    const origins = new Map((catalog.operator_collections || []).filter(validBinding)
      .map(row => [bindingKey(row), row.collections]));
    libraries.clear();
    for (const op of catalog.operators.filter(validBinding)) {
      const key = libraryLabel(op);
      if (!libraries.has(key)) libraries.set(key, {
        name:op.library_id, version:op.library_version, items:[], collections:new Map()
      });
      const group = libraries.get(key), installed = [];
      for (const source of origins.get(bindingKey(op)) || []) {
        if (!source?.name || !source.version || typeof source.subset !== "boolean") continue;
        const id = source.name + "@" + source.version;
        if (!group.collections.has(id)) group.collections.set(id, {subset:source.subset, operators:[]});
        group.collections.get(id).operators.push(op.operator_id);
        installed.push(id);
      }
      group.items.push({...operatorBinding(op), installed, description:operatorDescription(catalog, op)});
    }
    picker.replaceChildren(...[...libraries.keys()].sort().map(key => new Option(key,key)));
    if (!libraries.size || (refresh && !libraries.has(previous))) {
      picker.add(new Option(libraryPrompt(), ""), 0);
      picker.value = "";
    } else if (refresh) {
      picker.value = previous;
    }
    renderOperators(refresh && libraries.has(previous) ? checked : null);
  }
  function renderOperators(checked = null) {
    const host = $("#asset-operators");
    if (!checked) state.assetOperatorsCollapsed = false;
    renderCollections();
    host.replaceChildren(...(library()?.items || []).map(op => {
      const label = document.createElement("label");
      label.dataset.operatorEntry = [op.operator_id, op.description?.en, op.description?.zh,
        ...op.installed].join(" ").toLowerCase();
      label.className = "asset-operator-row";
      const box = document.createElement("input");
      box.type = "checkbox";
      box.dataset.assetOperator = "";
      box.value = op.operator_id;
      box.checked = Boolean(checked?.has(op.operator_id));
      const name = document.createElement("span");
      name.className = "asset-operator-id";
      name.textContent = op.operator_id;
      const title = document.createElement("span");
      title.className = "asset-operator-title";
      title.textContent = op.description?.[currentLanguage()] || "";
      label.append(box, name, title);
      return label;
    }));
    filterAssetOperators();
    controls();
  }
  function reset() {
    current = selected = null;
    plans = [];
    libraries.clear();
    pending = false;
    state.assetLibraryRead = null;
    $("#asset-plan-library").replaceChildren();
    $("#asset-operator-filter").value = "";
    $("#asset-operators").replaceChildren();
    renderCollections();
    $("#asset-saved-warning").hidden = true;
    $("#asset-saved-warning").textContent = "";
    assetStatus("");
    renderPlans();
  }
  async function perform(action, plan = null) {
    const request = current;
    if (!active(request) || pending) return;
    pending = true;
    selected = null;
    renderPlans();
    assetStatus(action === "confirm" ? ["正在下载并核验资产…","Downloading and verifying assets…"] :
      ["正在核对已安装算子及共享计划…","Checking installed operators and shared plans…"]);
    try {
      if (action === "preview" || action === "confirm") {
        const result = await runQuery("asset.deploy", {...fields(plan), confirm:action === "confirm"});
        if (!active(request)) return;
        if (result.content_sha256 !== plan.content_sha256 || result.plan_id !== plan.plan_id ||
            result.dry_run !== (action === "preview")) throw new Error("Plan changed");
        if (action === "preview") {
          selected = {...plan, preview:result};
          assetStatus(["请核对文件和计划摘要，再确认部署。", "Review the files and plan digest before confirming deployment."]);
        } else {
          assetStatus(["部署完成，新增 " + result.installed.length + " 项，已具备 " + result.skipped.length + " 项。",
            "Deployed " + result.installed.length + " new files. Already installed " + result.skipped.length + "."]);
        }
        return;
      }
      if (action === "generate") {
        const row = library();
        await runQuery("asset.generate", {library:row.name, version:row.version, operators:selectedAssetOperators()});
        if (!active(request)) return;
      }
      const [catalog, result] = await Promise.all([
        action === "load" || action === "refresh" ? runQuery("analysis.discover") : null,
        runQuery("asset.inventory")
      ]);
      if (!active(request)) return;
      if (catalog) renderCatalog(catalog, action === "refresh");
      plans = result.plans.filter(item => assetDigest(item.plan_id) && assetDigest(item.content_sha256));
      $("#asset-saved-warning").hidden = !result.plans_incomplete;
      $("#asset-saved-warning").textContent = result.plans_incomplete ?
        L("部分文件未通过核验，无法部署。","Some files failed verification and cannot be deployed.") : "";
      assetStatus(action === "generate" ? ["已生成共享资产计划。", "Shared asset plan generated."] : "");
    } catch (error) {
      if (!active(request)) return;
      if (error.status === 401) return signOutLocal();
      assetStatus(error.code === "asset_source_missing" ?
        ["本根缺少经审核的资产来源。", "An approved source is missing on this root."] : b80ErrorBrief(error), true);
    } finally {
      if (active(request)) { pending = false; renderPlans(); }
    }
  }
  function bind() {
    $("#asset-plan-library").onchange = () => {
      $("#asset-operator-filter").value = "";
      renderOperators();
    };
    $("#asset-operator-filter").oninput = filterAssetOperators;
    $("#asset-operators").onchange = controls;
    $("#asset-operators-toggle").onclick = () => {
      state.assetOperatorsCollapsed = !state.assetOperatorsCollapsed;
      controls();
    };
    $("#asset-select-visible").onclick = () => {
      for (const box of document.querySelectorAll("#asset-operators label:not([hidden]) input")) box.checked = true;
      controls();
    };
    $("#asset-clear-operators").onclick = () => {
      for (const box of document.querySelectorAll("#asset-operators input")) box.checked = false;
      controls();
    };
    $("#asset-resolve-library").onclick = () => perform("generate");
    $("#asset-saved-refresh").onclick = () => perform("refresh");
    $("#asset-plan-run").onclick = () => { if (selected) perform("confirm", selected); };
    labels();
  }
  function load() {
    current = state.assetLibraryRead = {epoch:state.sessionEpoch};
    labels();
    if (permitted()) return perform("load");
    return Promise.resolve();
  }
  return {load, bind, labels, reset};
})();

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
  "graph.save": "Save graph", "asset-resolve": "Resolve assets", "asset-list": "List stored assets",
  "run.run": "Run capsule", "remote.login": "Sign in to remote", "remote.logout": "Sign out of remote", "remote.connect": "Connect remote", "remote.check": "Check connection",
  "remote.add": "Add remote", "remote.run": "Run on remote",
      "account.create": "Create account",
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
        ? L("当前账户还没有运行回执。", "There are no run receipts for your account yet.")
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
  if (name === "analysis.build-files") return L("按图绑定打包胶囊", "Build capsule from bound files");
  if (name === "analysis.request-plan") return L("发送资产申请", "Send asset request");
  if (name === "analysis.save-asset-request") return L("保存资产申请副本", "Save asset request copy");
  if (typeof name === "string" && name.startsWith("analysis.") && Array.isArray(COMMAND_LABELS[name])) return L(...COMMAND_LABELS[name]);
  if (currentLanguage() === "en") {
    const labelsEn = {
      plan: "Plan execution", apply: "Apply plan", status: "Check status", list: "List",
      "mcp-token.issue": "Issue MCP token", "mcp-token.revoke": "Revoke MCP token", "mcp-token.list": "View MCP tokens",
      "task.progress": "Read task progress", "capsule.build": "Build capsule", "run.start": "Run capsule",
      "asset.deploy_plan": "Deploy assets", "library.install": "Install operator library", "slot.install": "Install slot",
      "graph-list": "List graphs", "graph.list": "List graphs", "graph-save": "Save graph version",
      "capsule-query": "Query capsules", "capsule.list": "List capsules", "run.run": "Run capsule",
      "root.status": "View root status", "root.audit": "Audit root operations", "library.list": "List operator libraries",
      "slot.list": "List slots", "asset.list": "List stored assets", "asset.deploy-plan": "Deploy asset plan",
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
    "asset.list": "查看已存储的资产", "asset.deploy-plan": "部署资产计划",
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
    const version = status.product?.version || "1.1.1";
    if (brandVersion) brandVersion.textContent = version;
    if (badge) badge.title = L(`产品 ${version}`, `Product ${version}`);
    return;
  }
  if (brandVersion) brandVersion.textContent = "1.1.1";
  if (badge) badge.title = "";
}

function paintRemovalNotice() {
  const notice = $("#removal-notice");
  if (!notice) return;
  const removal = state.token && state.status?.removal;
  const date = new Date(removal?.deadline * 1000);
  let message = "";
  if (Number.isSafeInteger(removal?.deadline) && Number.isFinite(date.getTime())) {
    const utc = date.toISOString().replace("T", " ").replace(".000Z", " UTC");
    const days = Math.ceil((date.getTime() - Date.now()) / 86400000);
    const remaining = days > 1 ? L(`约剩 ${days} 天。`, `About ${days} days left. `) : "";
    message = removal.due
      ? L(`已到卸载时间（${utc}）。本根停止接收新任务，已有任务结束后将永久删除本根及工作区数据。`,
          `The removal deadline has passed (${utc}). This root has stopped accepting new work. This root and its workspace data will be permanently deleted when existing jobs finish.`)
      : L(`本根计划于 ${utc} 卸载。${remaining}工作区数据将永久删除，请提前下载需要保留的文件。`,
          `This root is scheduled for removal on ${utc}. ${remaining}Workspace data will be permanently deleted. Download any files you need before then.`);
  }
  if (notice.textContent !== message) notice.textContent = message;
  notice.hidden = !message;
}

function paintStatus(outcome) {
  paintRemovalNotice();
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
  state.refreshingStatus = true;
  try {
    const {listeners, ...status} = await api("/api/status");
    if (seq !== state.statusSeq) return;
    state.listeners = listeners || null;
    renderComputeService();
    state.status = status;
    state.statusOutcome = { kind: "success", status };
    paintStatus(state.statusOutcome);
  } catch (error) {
    if (seq !== state.statusSeq) return;
    state.listeners = null;
    renderComputeService();
    if (error.status === 401) return signOutLocal();
    // A transient failure keeps the last successful product identity; the
    // outcome, not state.status, carries whether the last read succeeded.
    state.statusOutcome = { kind: "error", error };
    paintStatus(state.statusOutcome);
  } finally {
    if (seq === state.statusSeq) state.refreshingStatus = false;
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
const personalRuns = (() => {
  let offset = 0, version = 0, opening = false, snapshot = "";

  function reset() {
    version++;
    offset = 0;
    opening = false;
    $("#personal-run-rows").replaceChildren();
    snapshot = "";
    $("#personal-run-message").textContent = "";
    $("#personal-run-page").textContent = "";
    $("#personal-run-prev").disabled = $("#personal-run-next").disabled = true;
  }

  function valid(row) {
    return validJob(row) && assetDigest(row.revision) && Number.isSafeInteger(row.total) &&
      Number.isSafeInteger(row.completed) && row.total > 0 && row.completed >= 0 && row.completed <= row.total &&
      (row.state === "succeeded" ? assetDigest(row.result_sha256) && row.completed === row.total : row.result_sha256 === null) &&
      (row.operator === null || validBinding(row.operator));
  }

  async function open(row, button) {
    if (opening || !state.token) return;
    opening = true;
    const epoch = state.sessionEpoch, visit = state.routeEpoch;
    const current = () => epoch === state.sessionEpoch && visit === state.routeEpoch && !$("#page-receipts").hidden;
    button.disabled = true;
    try {
      const receipt = await runQuery("workspace.receipt", {run:row.run_id});
      if (!current()) return;
      if (!valid(receipt) || receipt.run_id !== row.run_id || receipt.revision !== row.revision ||
          receipt.capsule_id !== row.capsule_id || receipt.total !== row.total) throw new Error("Invalid receipt");
      if (["queued","started"].includes(receipt.state)) {
        $("#personal-run-message").textContent = receipt.run_id + " · " + L(...jobLabels[receipt.state]) +
          " · " + receipt.completed + " / " + receipt.total + (receipt.operator ? " · " + bindingLabel(receipt.operator) : "");
      }
      await canvasRuns.focusReceipt(receipt);
    } catch (error) {
      if (current()) $("#personal-run-message").textContent = b80ErrorBrief(error);
    } finally {
      if (epoch === state.sessionEpoch) {
        opening = false;
        button.disabled = false;
      }
    }
  }

  async function refresh(start = offset) {
    if (!state.token || $("#page-receipts").hidden || opening) return;
    const ticket = ++version;
    const epoch = state.sessionEpoch;
    const current = () => ticket === version && epoch === state.sessionEpoch && !$("#page-receipts").hidden;
    const body = $("#personal-run-rows"), info = $("#personal-run-message");
    const previous = $("#personal-run-prev"), next = $("#personal-run-next");
    previous.disabled = next.disabled = true;
    $("#personal-run-title").textContent = L("个人运行回执","My run receipts");
    const headings = body.closest("table").querySelectorAll("thead th");
    headings[0].textContent = L("运行 / 胶囊","Run / Capsule");
    headings[1].textContent = L("状态","Status");
    headings[2].textContent = L("步骤","Steps");
    previous.textContent = L("上一页","Previous");
    next.textContent = L("下一页","Next");
    try {
      const page = await runQuery("capsule.receipts", {offset:start});
      if (!current()) return;
      if (!Array.isArray(page.items) || !page.items.every(valid) || page.offset !== start ||
          !Number.isSafeInteger(page.total) || page.total < 0 ||
          page.items.length > 25 || new Set(page.items.map(row => row.run_id)).size !== page.items.length)
        throw new Error("Invalid receipt list");
      if (start && start >= page.total) return refresh(0);
      offset = start;
      const index = Math.floor(start / 25) + 1;
      $("#personal-run-page").textContent = (page.total ? index : 0) + " / " + Math.ceil(page.total / 25);
      previous.disabled = !start;
      next.disabled = start + 25 >= page.total;
      previous.onclick = () => refresh(start - 25);
      next.onclick = () => refresh(start + 25);
      const unavailable = unavailableHistory(page);
      info.textContent = unavailable ? historyWarning(unavailable) :
        !page.total ? L("还没有运行回执。","No runs yet.") : "";
      const currentSnapshot = JSON.stringify([L("中","en"), page]);
      if (snapshot === currentSnapshot) return;
      snapshot = currentSnapshot;
      body.replaceChildren();
      for (const row of page.items) {
        const tr = document.createElement("tr");
        tr.dataset.run = row.run_id;
        tr.dataset.state = row.state;
        tr.innerHTML = `<td><code title="${esc(row.run_id)}">${esc(row.run_id)}</code>
          <small title="${esc(row.capsule_id)}">${esc(row.capsule_id.slice(0,22))}…</small></td>
          <td>${esc(L(...jobLabels[row.state]))}<small>${esc(row.error || "")}</small></td>
          <td>${row.completed} / ${row.total}<small>${row.operator ? esc(bindingLabel(row.operator)) : ""}</small></td>
          <td><button type="button" class="ghost" data-view-run="${esc(row.run_id)}">${row.state === "succeeded" ?
            L("查看结果","View results") : L("查看运行","View run")}</button></td>`;
        const button = tr.querySelector("button");
        button.onclick = () => open(row, button);
        body.append(tr);
      }
    } catch (error) {
      if (current()) info.textContent = b80ErrorBrief(error);
    }
  }
  return {refresh, reset};
})();

function resetHistoryView() {
  personalRuns.reset();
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
      : `<tr class="b80-empty-row"><td colspan="4">${b80Empty(L("当前账户还没有任务。提交构建、资产部署或运行后，这里会显示进度。", "You have no tasks yet. Submit a build, deployment or run to see its progress here."))}</td></tr>`;
    const recent = $("#overview-task-rows");
    if (recent) recent.innerHTML = b80Tasks.length
      ? b80Tasks.slice(0, 5).map(b80TaskRow).join("")
      : `<tr class="b80-empty-row"><td colspan="4">${b80Empty(L("还没有任务记录", "No task records yet"))}</td></tr>`;
    const summary = $("#overview-task-note");
    const recentCount = Math.min(5, b80Tasks.length);
    if (summary) summary.textContent = b80Tasks.length ? L(`本人最近 ${recentCount} 条任务`, `Your latest ${recentCount} task${recentCount === 1 ? "" : "s"}`) : "";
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
  personalRuns.refresh();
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
Object.assign(I18N_ZH, {"1. Extract from this root's operator libraries and deploy here": "1. 从本根已安装的算子库提取资产计划", "Only operator libraries installed in this root are listed. Extracting saves the plan and deploys it to this root immediately.": "这里只列出本根已安装的算子库。任何已登录账户都可以提取并保存资产计划；提取不会自动部署。", "Operator library": "算子库", "Extract and deploy to this root": "从算子库提取资产计划", "2. Extract from this root's capsules and deploy here": "2. 从本根的胶囊提取资产计划", "Capsule": "胶囊", "3. Saved asset plans by root": "3. 按根查看已保存的资产计划", "Plan": "计划", "No saved plan": "没有已保存的计划", "No capsule available": "没有可用的胶囊", "No graph": "没有可用的图", "No library": "没有可用的算子库", "Load / edit": "载入 / 编辑", "Delete plan": "删除计划", "Fetched files and resource status": "已获取文件与资源状态", "No operator library installed.": "尚未安装算子库。", "No saved graphs yet.": "还没有保存的图。", "No capsules installed yet.": "还没有胶囊。", "No active tokens yet.": "还没有有效的令牌。", "No MCP tokens yet.": "还没有 MCP 令牌。", "No matching operators.": "没有匹配的算子。", "Select an operator to inspect its inputs, outputs and parameters.": "选择一个算子查看其输入、输出与参数。", "No audit records yet.": "还没有审计记录。", "No pending module actions.": "没有待处理的模块操作。", "No modules discovered.": "未发现模块。", "No remote profiles.": "还没有远端配置。", "No installed operator libraries.": "还没有已安装的算子库。", "No saved graph.": "没有已保存的图。", "No revision available.": "没有可用的修订。", "No tasks yet.": "还没有任务。", "No receipts yet.": "还没有回执。", "No records.": "没有记录。", "Refresh": "刷新", "Refresh status": "刷新状态", "Refresh catalog": "刷新目录", "Refresh records": "刷新记录", "Refresh plans": "刷新计划", "Refresh tokens": "刷新令牌", "Refresh libraries": "刷新算子库", "Refresh remotes": "刷新远端", "Refresh capsules": "刷新胶囊", "Refresh accounts": "刷新账户", "Graph": "图", "None": "无", "Uninstall": "卸载", "Install": "安装", "Loading…": "加载中…", "Loading...": "加载中…", "Save plan": "保存计划", "Search": "搜索", "Search…": "搜索…", "Actions": "操作", "Arguments": "参数", "Parameters": "参数", "Inputs": "输入", "Outputs": "输出", "Details": "详情", "Description": "说明", "Name": "名称", "Version": "版本", "Protocol": "协议", "State": "状态", "Status": "状态", "Type": "类型", "Owner": "账户", "Account": "账户", "Role": "角色", "Created": "创建时间", "Updated": "更新时间", "Expires": "到期时间", "Operations": "操作", "Resource": "资源", "Resources": "资源", "Dependencies": "依赖", "Source": "来源", "Target": "目标", "Path": "路径", "Link": "链接", "Download": "下载", "Edit": "编辑", "Save": "保存", "Close": "关闭", "Cancel": "取消", "Submit": "提交", "Confirm": "确认", "Delete": "删除", "Revoke": "撤销", "Enabled": "已启用", "Disabled": "已禁用", "Active": "有效", "Revoked": "已撤销", "Expired": "已过期", "Permanent": "永久有效", "Unknown": "未知", "Admin": "管理员", "Administrator": "管理员", "User": "普通用户", "Owner admin": "根所有者（管理员）", "Member": "普通账户", "Graphs": "图", "Assets": "资产", "Receipts": "回执", "Remotes": "远端", "Libraries": "算子库", "Operators": "算子", "Modules": "模块", "Commands": "命令", "Root": "根", "Overview": "总览", "Canvas": "画布", "Capsules": "胶囊", "MCP tokens": "MCP 令牌", "MCP Token": "MCP 令牌", "Personal data": "个人资料", "Preferences": "偏好设置", "Theme": "主题", "Language": "语言", "Light": "浅色", "Dark": "深色", "System": "跟随系统", "Sign out": "退出登录", "Profile": "我的", "GRAPH": "图", "CAPSULE": "胶囊", "LIBRARY-INSTALLER": "算子库安装器", "READER": "读取器", "ui": "界面", "installer": "安装器"});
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
Object.assign(I18N_ZH, {"Install an operator library package (.whl) from a file path, or uninstall an installed version. Operator libraries are managed on this root only.": "从文件路径安装算子库包（.whl），或卸载已安装的版本。算子库只在本根管理。", "Local capsules": "本根胶囊", "Run a capsule using the execution root and compute node you choose. The capsule is read from this root; the execution target is used only to run it.": "从本根读取胶囊，并运行在所选执行根与计算节点上；执行目标仅用于运行。", "Add and connect to another OperonSI root over a remote profile.": "通过远端配置添加并连接另一个 OperonSI 根。", "Add remote profile": "添加远端配置", "Add remote": "添加远端", "Remote root": "远端根路径", "Owner / executor": "所有者 / 执行端", "Owner / Executor": "所有者 / 执行端", "Steps": "步骤"});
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
    openCanvas().catch((error) => {
      const summary = $("#canvas-saved-summary");
      if (summary) summary.textContent = L(`读取已保存的图失败：${b80ErrorBrief(error) || String((error && error.message) || "读取失败")}`, `Could not read saved graphs: ${b80ErrorBrief(error) || String((error && error.message) || "read failed")}`);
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

Object.assign(I18N_ZH, {
  "Profile":"我的", "Manage accounts":"管理账户", "Personalization":"个性化", "Updates":"更新",
  "Appearance":"风格", "Start page":"初始界面", "Execution locations":"执行位置",
  "Saved to your account on this root.":"设置会保存到当前根上的个人账户。",
  "Manage your account and MCP access.":"管理个人账户和 MCP 访问权限。"
});

main().catch((error) => {
  $("#fatal").hidden = false;
  $("#fatal").textContent = `界面脚本出错：${error.message}`;
});
