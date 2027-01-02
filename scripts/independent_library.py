"""Publication receipts for docs/protocol/operator-library.md. No runtime authority."""

from hashlib import sha256
import json

from operonsi.capsules import validation
from operonsi.libraries.package import file_sha256, wheel_filename
from scripts import build_competing_risks_library as competing_risks
from scripts import build_concordance_library as concordance
from scripts import build_event_history_library as events
from scripts import build_factorability_library as factorability
from scripts import build_item_analysis_library as items
from scripts import build_linearity_library as linearity
from scripts import build_newick_library as newick
from scripts import build_manova_library as manova
from scripts import build_vector_autoregression_library as vector_autoregression
from scripts import build_granger_library as granger
from scripts import build_group_means_library as group_means
from scripts import build_local_level_library as local_level
from scripts import build_multivariate_library as multi
from scripts import build_ordered_proportions_library as ordered
from scripts import build_ranked_library as ranked
from scripts import build_ratings_library as ratings
from scripts import build_restricted_mean_library as restricted_mean
from scripts import build_stratified_library as strata
from scripts import build_structural_breaks_library as structural_breaks
from scripts import build_tabular_library as tabular
from scripts import build_tabular_roundtrip_library as tabular_roundtrip
from scripts import build_variance_stability_library as variance_stability
from scripts import build_variance_comparison_library as variance_comparison

NEWICK = wheel_filename("operonsi-newick", "1.0.0")
MANOVA = wheel_filename("operonsi-manova", "1.0.0")
VECTOR_AUTOREGRESSION = wheel_filename("operonsi-vector-autoregression", "1.0.0")
GRANGER = wheel_filename("operonsi-granger", "1.0.0")
GROUP_MEANS = wheel_filename("operonsi-group-means", "1.0.0")
LOCAL_LEVEL = wheel_filename("operonsi-local-level", "1.0.0")
COMPETING_RISKS = wheel_filename("operonsi-competing-risks", "1.0.0")
RESTRICTED_MEAN = wheel_filename("operonsi-restricted-mean", "1.0.0")
CONCORDANCE = wheel_filename("operonsi-concordance", "1.0.0")
TABULAR_ROUNDTRIP = wheel_filename("operonsi-tabular", "1.1.0")
VARIANCE_COMPARISON = wheel_filename("operonsi-variance-comparison", "1.0.0")
VARIANCE_STABILITY = wheel_filename("operonsi-variance-stability", "1.0.0")
STRUCTURAL_BREAKS = wheel_filename("operonsi-structural-breaks", "1.0.0")
LINEARITY = wheel_filename("operonsi-linearity", "1.0.0")
RANKED = wheel_filename("operonsi-ranked", "1.0.0")
ORDERED = wheel_filename("operonsi-ordered-proportions", "1.0.0")
STRATIFIED = wheel_filename("operonsi-stratified", "1.0.0")
MULTIVARIATE = wheel_filename("operonsi-multivariate", "1.0.0")
EVENT_HISTORY = wheel_filename("operonsi-event-history", "1.0.0")
FACTORABILITY = wheel_filename("operonsi-factorability", "1.0.0")
TABULAR = wheel_filename("operonsi-tabular", "1.0.0")

ITEMS = wheel_filename("operonsi-item-analysis", "1.0.0")

RATINGS = wheel_filename("operonsi-ratings", "1.0.0")
# Hashes of the separate Windows and Linux replays of the formal wheel.
RECEIPTS = {
    NEWICK: dict(
        commit="b96855e6f99fb53e0372eaf051cee1e01769836f",
        branch="library/newick-official",
        wheel_sha256="1d3a65ef43ebc658287b178997cc8dd5040ed52867d446d7a1ddb2522cfb6bf5",
        runs=dict(linux="6992f70823bbb2aa65f781b6c7e6944c77a8fc71ba270bcb1fabc997c805d94f",
                  win32="6c246424b03bba50f6341009aaadb75722a245aef2f87b9dee049fd95f4df44a"),
        verification=dict(
            physical_machines=1, systems=["Windows x86_64", "WSL Ubuntu 24.04 x86_64"],
            independent_reference="DendroPy 5.1.3 for all trees. Bio.Phylo 1.88 Linux and 1.84 Windows "
                                  "on six original scikit-bio 0.7.4 files. Reconstruct node order, labels, "
                                  "lengths and comment offsets from the Form and summary.",
            studio="1.1.1", installation=True, capsule_build=True, capsule_execution=False,
            reason="invalid_plan / unapproved operator", complete_SEED_equivalence=False,
            primary_per_method=102, distinct_inputs_per_method=102, original_examples_included_per_method=6,
            rejected_cases_per_method=124, connected_readbacks_per_method=204, transposed_twice=102,
            nodes=3223, leaves=1950, generated_names=1042, missing_lengths=471, negative_lengths=470,
            comments=72, reconstructed_tokens=12181, parent_codes=1273, changed_axes=48,
            additional_trees=32, stress_cases=12, largest_tree_rows=65538, deepest_tree=20000,
            legacy_compared_per_method=38, legacy_truncated=32, new_only_per_method=64, old_only_per_method=49,
            legacy_parameters_not_comparable=22, both_rejected=53, tolerance=0,
        ),
    ),
    MANOVA: dict(
        commit="42b2029aa585fca373a95bc5925036fbdbebafa0",
        branch="library/manova-official",
        wheel_sha256="48dfbdaa7491123861c9d0704274e49f5dce9f5189bbb411b424a4f800524f6c",
        runs=dict(linux="4905a410fa29ae094e5ac42eeccab2afc81402701688d0f2b64c537757ba6827",
                  win32="d54d9037e89edf0fb8b87dab618ccf6455067640f7aaae5e9eb55dcc93842935"),
        verification=dict(
            physical_machines=1, systems=["Windows x86_64", "WSL Ubuntu 24.04 x86_64"],
            independent_reference="Linux R stats 4.3.3 summary.manova and anova. SciPy 1.18.1 generalized "
                                  "eigenvalues on both systems. Separate 80-digit Jacobi and F tail quadrature checks.",
            studio="1.1.1", installation=True, capsule_build=True, capsule_execution=False,
            reason="invalid_plan / unapproved operator", complete_SEED_equivalence=False,
            primary_per_method=202, distinct_inputs_per_method=101, original_examples_included_per_method=5,
            rejected_cases_per_method=267, connected_readbacks_per_method=58,
            observations_per_method=3890, transposed_per_method=41, single_response=17, annotated=15,
            exhaustive_per_method=1024, rescaled_per_method=96, large_rows=65537,
            legacy_compared_per_method=29, new_only_per_method=72, old_only_per_method=83,
            legacy_label_order=29, max_legacy_change=8.690324932643904,
            max_abs_reference=3.552713678800501e-14, max_abs_independent=2.842170943040401e-14,
            max_probability_error=1.874889132835733e-14, tolerance=1e-8, probability_tolerance=5e-11,
        ),
    ),
    VECTOR_AUTOREGRESSION: dict(
        commit="27028ae57aa5db63d0354cfe4061e429556b3709",
        branch="library/vector-autoregression-official",
        wheel_sha256="371d3cc9b05c99fd75e358334a923a8647f23417f77c93f635cabd12879b30c3",
        runs=dict(linux="90aa1496f1089bce5100be28eff6e2ff56f12e390cd0489f28098f82b7804031",
                  win32="6d4f167c6132cd679f4f3e4b58f0db9c06465754ad7a6ab967cc017f0b8250a5"),
        verification=dict(
            physical_machines=1, systems=["Windows x86_64", "WSL Ubuntu 24.04 x86_64"],
            independent_reference="Linux R stats 4.3.3 multivariate lm and pnorm, statsmodels 0.15.0 VAR.fit "
                                  "on both systems. Separate 75-digit QR and erfc calculations on both systems.",
            studio="1.1.1", installation=True, capsule_build=True, capsule_execution=False,
            reason="invalid_plan / unapproved operator", complete_SEED_equivalence=False,
            primary_per_method=202, distinct_inputs_per_method=101, original_examples_included_per_method=5,
            rejected_cases_per_method=174, connected_readbacks_per_method=58, coefficients=2728,
            observations_per_method=6194, fitted_rows=5944, timed=29, transposed_per_method=43, default_lag=12,
            exhaustive_per_method=1024, rescaled_per_method=36, large_rows=65537,
            legacy_compared_per_method=72, new_only_per_method=29, old_only_per_method=35,
            missing_series=24, internal_gaps=20, max_missing_coefficient_change=9.641330309582697,
            max_abs_reference=4.547473508864641e-13, max_abs_independent=4.547473508864641e-13,
            max_probability_error=1.3100631690576847e-14, tolerance=2e-8, probability_tolerance=5e-11,
        ),
    ),
    GRANGER: dict(
        commit="1db9dcdf648ab41d2a7a9b6fc4ea148ce6c4db73",
        branch="library/granger-official",
        wheel_sha256="136ee5d5d1ad1b7ee667ebb272e67c57f5d923b9c31c1816ce15d8a57d96c96a",
        runs=dict(linux="65e8d0777b46e062c9efbe9c5ca112ef0d19cdf7a7458889111ac2026c70a075",
                  win32="f8d7929b85597bd3f1103302b58a9cb122bebc21231028fed076765baff8bd4b"),
        verification=dict(
            physical_machines=1, systems=["Windows x86_64", "WSL Ubuntu 24.04 x86_64"],
            independent_reference="R 4.3.3 lmtest 0.9.40 grangertest on Linux and statsmodels 0.15.0 ssr_ftest "
                                  "on both systems. Independent exact projections and beta recurrences on both systems.",
            studio="1.1.1", installation=True, capsule_build=True, capsule_execution=False,
            reason="invalid_plan / unapproved operator", complete_SEED_equivalence=False,
            primary_per_method=202, distinct_inputs_per_method=101, original_examples_included_per_method=5,
            rejected_cases_per_method=172, connected_readbacks_per_method=58, orders=351,
            observations_per_method=5549, timed=23, transposed_per_method=50, default_lag=8,
            exhaustive_per_method=1024, rescaled_per_method=35, large_rows=65537,
            legacy_compared_per_method=78, new_only_per_method=23, old_only_per_method=34,
            missing_series=24, internal_gaps=20, max_missing_f_change=4.421499363467803,
            max_abs_reference=1.0658141036401503e-14, max_abs_independent=9.914291609902648e-14,
            max_probability_error=9.914291609902648e-14, tolerance=1e-8, probability_tolerance=5e-11,
        ),
    ),
    GROUP_MEANS: dict(
        commit="0b9372e0b2e1336bea343727855dd4b14e8fad82",
        branch="library/group-means-official",
        wheel_sha256="1375c0e8fd3b54c8217d2e094b8942cb990799844533404854f461585c046951",
        runs=dict(linux="7f3bde9034f245160425875285aec0f00d09a613fb86d20d86d9bf704e976ccc",
                  win32="8e71b28f763680c5a8328af1ffedf710b0167d974a195970bb0538fde6b8c017"),
        verification=dict(
            physical_machines=1, systems=["Windows x86_64", "WSL Ubuntu 24.04 x86_64"],
            independent_reference="R stats 4.3.3 manova and pooled t.test on Linux, statsmodels 0.15.0 "
                                  "test_mvmean_2indep, SciPy ttest_ind, exact determinants and beta recurrences on both systems.",
            studio="1.1.1", installation=True, capsule_build=True, capsule_execution=False,
            reason="invalid_plan / unapproved operator", complete_SEED_equivalence=False,
            primary_per_method=202, distinct_inputs_per_method=101, original_examples_included_per_method=5,
            rejected_cases_per_method=273, connected_readbacks_per_method=58, univariate=17,
            observations_per_method=2452, excluded=130, transposed_per_method=50, annotated_groups=21,
            exhaustive_per_method=625, rescaled_per_method=48, large_rows=65537, extreme_inputs_per_method=23,
            legacy_compared_per_method=55, new_only_per_method=46, old_only_per_method=89,
            legacy_rejected_spelling=15, legacy_merged_groups=1,
            max_abs_reference=2.2737367544323206e-13, max_abs_independent=1.1368683772161603e-13,
            max_probability_error=6.661338147750939e-16, tolerance=5e-10, probability_tolerance=5e-12,
        ),
    ),
    LOCAL_LEVEL: dict(
        commit="e7dee099d722409b1301404c45663b12fc078b87",
        branch="library/local-level-official",
        wheel_sha256="b29c90ab1d88b25237a66221a80279a0249293e9f0731cb6b0e7dc5fafcb6ce7",
        runs=dict(linux="8d607d5bb0530036ff835b8ba0ec397c1d8072578de6661ae2dd0ffe4325e147",
                  win32="29192a4ce47c1b7ceab7d6e5ae271dfce6d0c3f8517c675d9dfe8420ee14fe9f"),
        verification=dict(
            physical_machines=1, systems=["Windows x86_64", "WSL Ubuntu 24.04 x86_64"],
            independent_reference="R stats 4.3.3 KalmanRun and KalmanSmooth on Linux, statsmodels 0.15.0 "
                                  "UnobservedComponents and exact forward and backward calculations on both systems.",
            studio="1.1.1", installation=True, capsule_build=True, capsule_execution=False,
            reason="invalid_plan / unapproved operator", complete_SEED_equivalence=False,
            primary_per_method=202, distinct_inputs_per_method=101, original_examples_included_per_method=5,
            rejected_cases_per_method=113, connected_readbacks_per_method=58, lost_annotations_per_method=20,
            observations_per_method=2117, missing_per_method=268, transposed_per_method=45, annotated_per_method=42,
            explicit_prior_per_method=24, explicit_first_gap_per_method=11,
            exhaustive_per_method=648, rescaled_per_method=26, large_rows=65537, extreme_inputs_per_method=40,
            legacy_compared_per_method=62, new_only_per_method=39, recovered_smoother_cells=993,
            smoother_cases_with_recovered_cells=33, smoother_changed_labels=62,
            max_abs_reference=1.1368683772161603e-13, max_abs_independent=1.1368683772161603e-13,
            tolerance=5e-10, state_tolerance=2e-11, extreme_relative_tolerance=3e-14,
        ),
    ),
    COMPETING_RISKS: dict(
        commit="77ee5ed9e431505eb0b17b3795e6ffb64dde6281",
        branch="library/competing-risks-official",
        wheel_sha256="1787783e8a9b0b5637297fbd9c3dc485cbb603392965c966ad551fbc4e8e1404",
        runs=dict(linux="967fb82fea37b483d42d3104a54cde40f27f4eacc12c33fdb37ed15491a4244e",
                  win32="2f9cb3aee622bc47548e08f7dbfed88e856cd99691e7f5d0f353af63ea8f5483"),
        verification=dict(
            physical_machines=1, systems=["Windows x86_64", "WSL Ubuntu 24.04 x86_64"],
            independent_reference="R 4.3.3 survival 3.8.3 multistate survfit on Linux, using the Kaplan–Meier "
                                  "complement for five groups without events. statsmodels 0.15.0 CumIncidenceRight "
                                  "with unit weights and exact rational inverse censoring weights on both systems.",
            studio="1.1.1", installation=True, capsule_build=True, capsule_execution=False,
            reason="invalid_plan / unapproved operator", complete_SEED_equivalence=False,
            primary_per_method=192, distinct_primary_inputs=96, additional_examples_per_method=5, rejected_cases=173,
            connected_examples=72, writer_readbacks_per_method=72, positional_ids=1140, omitted_records=356,
            transposed=36, groups=180, direct_multistate=175, no_events=5, lost_group=4, lost_encoding=2,
            changed_labels=32, after_followup_cases=8, after_followup_cells=44, lost_time_precision=388,
            exhaustive=1296, rescaled=40, large_rows=65537,
            legacy_binary32_differences=73, old_only=72, new_only=5,
            max_abs_reference=3.3306690738754696e-16, max_abs_independent=3.3306690738754696e-16, tolerance=5e-14,
        ),
    ),
    RESTRICTED_MEAN: dict(
        commit="55733297d5001d69f38c9b7be657ffff97755f47",
        branch="library/restricted-mean-official",
        wheel_sha256="a73b7343c5bfd0aa1e2a1134c0125c0330dac2d5a5c70903763d4dfc4521419b",
        runs=dict(linux="a7e001106c8002f73725e8fca5caa9d30e04904aa3f0513b89e2b3acf9592973",
                  win32="0b93c7aae7e82f2de879aaa7ea56f868f75ab1dc3f4454463b602cc3631412f8"),
        verification=dict(
            physical_machines=1, systems=["Windows x86_64", "WSL Ubuntu 24.04 x86_64"],
            independent_reference="R 4.3.3 survival 3.8.3 survfit and summary on Linux with a separate initial "
                                  "segment calculation before the first time. lifelines 0.30.3, exact rational "
                                  "Greenwood covariance and SciPy 1.18.1 quantiles on both systems.",
            studio="1.1.1", installation=True, capsule_build=True, capsule_execution=False,
            reason="invalid_plan / unapproved operator", complete_SEED_equivalence=False,
            primary_per_method=176, distinct_primary_inputs=88, additional_examples_per_method=5, rejected_cases=144,
            connected_examples=68, writer_readbacks_per_method=68, positional_ids=1064, omitted_records=356,
            transposed=36, groups=173, direct_summary=153, before_first=20, lost_group=4, lost_encoding=2,
            changed_cut=10, changed_se=80, changed_ci=80, changed_labels=51, changed_area=10,
            exhaustive=1296, exhaustive_defined=1280, zero_followup=16, large_rows=65537,
            boundary=63, boundary_returned=41, boundary_rejected=22, rescaled_success=12,
            boundary_limit=5e-13, legacy_binary32_differences=71, old_only=80, new_only=0,
            max_abs_reference=1.1368683772161603e-13, max_abs_independent=3.410605131648481e-13, tolerance=2e-11,
        ),
    ),
    CONCORDANCE: dict(
        commit="2a6d1be28d04dd6bd952342b4a040c6189ba0cb3",
        branch="library/concordance-official",
        wheel_sha256="4a9e654bbdb58c1ac814aaaa8474df3b431dd4eb78ea734985d9e6557f7b5112",
        runs=dict(linux="23607633b9c1fba7a9a0dd99715931f87a13e4b2c2967734ea8cfb85275d7060",
                  win32="d720e36930bf723542a27237524002938267919c16ca49eecffb20f0de01ee71"),
        verification=dict(
            physical_machines=1, systems=["Windows x86_64", "WSL Ubuntu 24.04 x86_64"],
            independent_reference="R 4.3.3 survival 3.8.3 concordancefit with exact times on Linux. "
                                  "lifelines 0.30.3 with negated scores and explicit pair counts on both systems.",
            studio="1.1.1", installation=True, capsule_build=True, capsule_execution=False,
            reason="invalid_plan / unapproved operator", complete_SEED_equivalence=False,
            primary_per_method=164, distinct_primary_inputs=82, additional_examples_per_method=5, rejected_cases=123,
            connected_examples=68, writer_readbacks_per_method=68, positional_ids=1164, omitted_records=581,
            transposed=35, comparable_pairs=23106, concordant=11038, discordant=9328, tied_risk=2740,
            tied_time=1241, tied_both=102, formula_differences=["exact_integers", "fractional", "near_time"],
            exhaustive=4096, exhaustive_defined=3584, no_comparable_pairs=512, large_rows=65537, large_pairs=2147516416,
            legacy_binary32_differences=75, old_only=65, legacy_invalid_filtered=7, new_only=0,
            max_abs_reference=1.1102230246251565e-16, max_abs_lifelines=0.0, tolerance=2e-15,
        ),
    ),
    TABULAR_ROUNDTRIP: dict(
        commit="d7a6483cad13caec5c62f93534b1c046ab5d6d97",
        branch="library/tabular-roundtrip-official",
        wheel_sha256="2ed85dc538664706ffa617df7b9022e91c5f66aaa054bd3d9fd207ccf232ad39",
        runs=dict(linux="02fbe7af02b224d39a248ff00f060b131514aee7a3a4ae3ad1df4acf1cbef9e9",
                  win32="11bea501bfd115edb6b706d364be06531c1205facd5ae7f5353343a3495f98ad"),
        verification=dict(
            physical_machines=1, systems=["Windows x86_64", "WSL Ubuntu 24.04 x86_64"],
            independent_reference="pandas 2.3.3 C parser and a separate literal field encoder on both systems. "
                                  "Additional numeric, identifier and missing value checks using SEED 2.7.1.",
            studio="1.1.1", installation=True, capsule_build=True, capsule_execution=False,
            reason="invalid_plan / unapproved operator", complete_SEED_equivalence=False,
            primary_per_method=192, prior_unchanged=76, empty_fields=96, selected_id=40, rejected_cases=72,
            numeric_cells=1208, missing_cells=232, upstream_computations=12, upstream_files=96,
            seed_roundtrips=2, seed_implicit_ok=136, seed_explicit_ok=156, seed_rejected_nan=36,
            seed_requires_columns=20, connected_files=178, connected_ids=2670, connected_missing=12,
            connected_recovered=8, connected_second_axis_renamed=104,
        ),
    ),
    VARIANCE_COMPARISON: dict(
        commit="7883412b6551c25995d1a6b9f72e3d36e8dce8a4",
        branch="library/variance-comparison-official",
        wheel_sha256="f38a598c62e301ffd5b375b50cede274e3ec279fa4688812d1f52ab67c54038c",
        runs=dict(linux="afdd29c6be7ddf8ee86e75c03b9594a58d9696652ea37e87e550b3f5e0da1767",
                  win32="2b39fe20300f0c31fb0bf75f91980b02b263b2ce4787892b4c526763a7b64501"),
        verification=dict(
            physical_machines=1, systems=["Windows x86_64", "WSL Ubuntu 24.04 x86_64"],
            independent_reference="R stats 4.3.3 var.test on Linux, NumPy and SciPy 1.18.1 on both systems. "
                                  "Check endpoint probabilities with 110 decimal digits, small tails with "
                                  "425 digits and exact rational F(2,2) and F(4,4) formulas.",
            studio="1.1.1", installation=True, capsule_build=True, capsule_execution=False,
            reason="invalid_plan / unapproved operator", complete_SEED_equivalence=False,
            primary_per_method=156, distinct_primary_inputs=78, additional_examples_per_method=7, rejected_cases=119,
            connected_examples=68, writer_readbacks_per_method=68, unbounded_upper_exports=12,
            precision_boundaries=378, regular_endpoints=124, boundary_endpoints=504, exact_probabilities=186,
            exact_endpoints=148, underflow=18, subnormal=18, midpoint_corrections=2,
            r_stress_match=249, r_stress_finite_differences=78, r_stress_nonfinite=51,
            r_adjusted_matches=89, r_adjusted_new_differences=6, r_adjusted_differences=46,
            unequal_lengths=71, incomplete_inputs=23, omitted_rows=39, transposed=29,
            legacy_platform_differences=6, old_only=35, new_only=0,
            max_abs_reference=4.263256414560601e-13, max_abs_scipy=9.85878045867139e-14, tolerance=2e-8,
            max_relative=2.3886790776633804e-14, relative_limit=1e-9,
            max_inverted_tail_relative=7.870908906978896e-16, boundary_relative_limit=2e-11,
        ),
    ),
    VARIANCE_STABILITY: dict(
        commit="6201d8fce56bd3dc82b64b95d0fdfd49bdfa7706",
        branch="library/variance-stability-official",
        wheel_sha256="b5eba52eb1265d67b5167f705f04130de2c1cfb53ee0822d9a4128059a252916",
        runs=dict(linux="b610d8c3567a54cdc56c23c9f9224e9fb8cac7cfac184322f59b6a3bfaffd5d5",
                  win32="5419ad4af5fd488af13a17624eca6a4d18ac44fc34a0f8f26faa53f5bb940286"),
        verification=dict(
            physical_machines=1, systems=["Windows x86_64", "WSL Ubuntu 24.04 x86_64"],
            independent_reference="R 4.3.3 lmtest 0.9-40 gqtest, lm and pf on Linux. Statsmodels OLS, SciPy, "
                                  "raw het_goldfeldquandt, 390-digit mpmath QR and incomplete beta plus "
                                  "exact rational F(4,4) comparisons on both systems.",
            studio="1.1.1", installation=True, capsule_build=True, capsule_execution=False,
            reason="invalid_plan / unapproved operator", complete_SEED_equivalence=False,
            primary_per_method=76, additional_examples_per_method=7, rejected_cases=80,
            connected_examples=70, writer_readbacks_per_method=70, binary_tables=256,
            binary_directions=768, zero_denominator_rejections=96, zero_numerator=84,
            precision_boundaries=144, tail_underflow=14, subnormal_fixed=4, remaining_subnormal_differences=0,
            exact_f44=48, exact_improved=20, exact_rounded_zero=11, qr_zero_pivots=253, qr_original_checks=51,
            unequal_lengths=60, reversed_one_sided=42, statsmodels_outside_absolute=41,
            max_unmatched_statsmodels=0.07048392900941669, incomplete_inputs=16, omitted_rows=18, ties=32,
            transposed=23, legacy_platform_differences=65, old_only=25, new_only=0,
            legacy_binary32_differences=83, max_abs_reference=2.1827872842550278e-11, tolerance=2e-9,
            max_relative_tail=1.1925896134509837e-13, relative_tail_limit=1e-9,
            max_boundary_relative_tail=4.440892098500626e-16,
        ),
    ),
    STRUCTURAL_BREAKS: dict(
        commit="0c27b2c16df87ac939c86796df84c6d480c755bd",
        branch="library/structural-breaks-official",
        wheel_sha256="7c6b86a8130a4780e477cf0ccb0d10ce8a202d22ecafcbe858afcb67c4cbc30c",
        runs=dict(linux="2ec854cb42d2d1492a404232e486b97466a242cb6f38baebee4fd6b034389973",
                  win32="47491050d2557b52c896de8f3be174d2d8e742f53731755998f21271e53bf0ed"),
        verification=dict(
            physical_machines=1, systems=["Windows x86_64", "WSL Ubuntu 24.04 x86_64"],
            independent_reference="R 4.3.3 strucchange 1.6-0 sctest, stats lm, anova and pf on Linux. "
                                  "Statsmodels OLS with segment interaction and SciPy tails plus "
                                  "390-digit mpmath projections and incomplete beta on both systems.",
            studio="1.1.1", installation=True, capsule_build=True, capsule_execution=False,
            reason="invalid_plan / unapproved operator", complete_SEED_equivalence=False,
            primary_per_method=76, additional_examples_per_method=7, rejected_cases=84,
            connected_examples=70, writer_readbacks_per_method=70, binary_tables=256, zero_residual_rejections=4,
            precision_boundaries=52, upper_tail_underflow=2, quantized_predictor_cases=4,
            multiple_predictors=43, incomplete_inputs=20, omitted_rows=41, rounding_ties=18, transposed=28,
            legacy_platform_differences=78, old_only=12, new_only=0, old_only_interface=2,
            old_only_numeric_conversion=2, old_only_metadata=8, direct_r_p_zero=1, missing_nested_f=1,
            max_abs_reference=1.1641532182693481e-10, tolerance=2e-8,
            max_relative_tail=3.9560499371364425e-13, relative_tail_limit=1e-9,
            max_boundary_relative_tail=1.1102230246251565e-15,
        ),
    ),
    LINEARITY: dict(
        commit="28e1aded48de43bd94b35fd159fed0cceadfcd2c",
        branch="library/linearity-official",
        wheel_sha256="cc6e5497637b99842bcda912f49b44cbc983348826de289abc6169317d6e5f29",
        runs=dict(linux="2545547ac977c8be930f44d9df69cbe0b6c4ace21dfb852b9208283cddd53994",
                  win32="3deb13e93fc4852aecdfae0acdbebb63cd6ebf2534a6dfe4885b9d2ffbb82b44"),
        verification=dict(
            physical_machines=1, systems=["Windows x86_64", "WSL Ubuntu 24.04 x86_64"],
            independent_reference="R 4.3.3 lmtest 0.9-40 raintest and stats lm on Linux. Statsmodels OLS "
                                  "and SciPy F tails with matching rows on both platforms. "
                                  "390-digit mpmath QR and incomplete beta on both platforms.",
            studio="1.1.1", installation=True, capsule_build=True, capsule_execution=False,
            reason="invalid_plan / unapproved operator", complete_SEED_equivalence=False,
            primary_per_method=68, additional_examples_per_method=7, rejected_cases=76,
            connected_examples=52, writer_readbacks_per_method=62, binary_tables=256, zero_residual_rejections=32,
            precision_boundaries=36, upper_tail_underflow=2, reference_zero_pivot=1,
            statsmodels_default_center=39, differing_intervals=7, tied_order=29, transposed=27,
            legacy_binary32_differences=74, legacy_platform_differences=51, old_only=27, new_only=0,
            old_nonfinite_returned=1, max_abs_reference=2.9913849175500218e-12, tolerance=2e-9,
            max_relative_tail=3.1742317752646126e-13, relative_tail_limit=1e-9,
            max_boundary_relative_tail=1.2771228519170563e-11,
        ),
    ),
    RANKED: dict(
        commit="8b6aab4327c275d55e78c6f79c5feda474be6899",
        branch="library/ranked-official",
        wheel_sha256="57e640cf94c011be6e5a4acb7b22f8d9500f5dea5a72577d6e10de528d88aae6",
        runs=dict(linux="e8f0e0aac26c5227956e159e32e513075a7da3588ad5fed2d4233e7d8cc4d7ab",
                  win32="9dbe5833fcf65f5485fc959d5845d66b739c64b23aac42186f995c9f9b009582"),
        verification=dict(
            physical_machines=1, systems=["Windows x86_64", "WSL Ubuntu 24.04 x86_64"],
            independent_reference="GSEApy 1.3.2 Prerank.load_ranking with ascending=None, original RNK files, "
                                  "the format description and pandas 2.3.3 CSV and TSV readbacks on both systems.",
            studio="1.1.1", installation=True, capsule_build=True, capsule_execution=False,
            reason="invalid_plan / unapproved operator", complete_SEED_equivalence=False,
            primary_per_method=76, additional_examples_per_method=3, original_rows=44636, original_ties=1158,
            additional_parameter_examples=10, rejected_cases=69, invalid_original_missing=328,
            invalid_original_nonfinite=43, transposes=66, writer_readbacks_per_method=66, connected_examples=33,
            legacy_binary32_differences=5, rounded_cells=43557, nonfinite_cells=1,
            old_only=25, old_only_with_unmapped_options=3, new_only=0,
            max_abs_reference=1.7763568394002505e-15, tolerance=2e-12, exact_primary=True,
        ),
    ),
    ORDERED: dict(
        commit="be39a51737d81f5a90566515cbcc9c0a8cce0ee2",
        branch="library/ordered-proportions-official",
        wheel_sha256="a1a03ad6e59426e783d4fc00ddbf8bc83d3018926ecc84d6b6846bbc78f4149d",
        runs=dict(linux="930dad9530332e21e18165b986c249798af900ae0164959d06410a11cbd3155f",
                  win32="c7932dbc65033fac93578fb88ea477610fab5aab222493761900eeb342e3987e"),
        verification=dict(
            physical_machines=1, systems=["Windows x86_64", "WSL Ubuntu 24.04 x86_64"],
            independent_reference="R 4.3.3 stats prop.trend.test and weighted lm on Linux. SciPy, NumPy, "
                                  "statsmodels and 370-digit mpmath on Windows and Linux. Adjust fixed-margin "
                                  "z by sqrt(N/(N-1)) to compare against the pooled binomial variance.",
            studio="1.1.1", installation=True, capsule_build=True, capsule_execution=False,
            reason="invalid_plan / unapproved operator", complete_SEED_equivalence=False,
            primary_per_method=68, additional_examples_per_method=7, writer_readbacks_per_method=62,
            connected_readbacks_per_method=44, high_precision_per_method=36, small_tables=729,
            small_tables_rejected=54, rejected_cases=74, old_only=36, new_only=0, perfect_fit_warnings=3,
            converted_scores=40, legacy_binary32_differences=73, legacy_positive_tails_rounded_to_zero=6,
            max_abs_reference=9.094947017729282e-13, tolerance=2e-10,
            max_abs_adjusted_z=1.0977885267493548e-12, max_relative_tail=3.905607024373825e-12,
            relative_tail_limit=1e-9, max_boundary_relative=4.440892098500626e-16, boundary_relative_limit=2e-10,
            underflow_count_on_boundary=1,
        ),
    ),
    STRATIFIED: dict(
        commit="ff3275cc55152a0ed62f1ee72bf3bfa248e68c79",
        branch="library/stratified-official",
        wheel_sha256="d9f0ccd3a9c684b2c54f32dd591ee8a1337c0215b888c8a47db8341f05c6ce81",
        runs=dict(linux="7ef2fa96246cc29d396c5444338b983073841720629b776e5394f358afe24571",
                  win32="5b551a340e3cba5003d857663e58e90a4b56e5a141a25a7f9309acd9c663407f"),
        verification=dict(
            physical_machines=1, systems=["Windows x86_64", "WSL Ubuntu 24.04 x86_64"],
            independent_reference="R 4.3.3 stats and vcd 1.4-14 on Linux. SciPy, statsmodels and 130-digit "
                                  "mpmath on Windows and Linux. Direct upper tails supplement vcd.",
            studio="1.1.1", installation=True, capsule_build=True, capsule_execution=False,
            reason="invalid_plan / unapproved operator", complete_SEED_equivalence=False,
            primary_per_method=68, additional_examples_per_method=5, writer_readbacks_per_method=54,
            connected_readbacks_per_method=28, high_precision_per_method=28, binary_tables_per_method=256,
            rejected_cases=dict(woolf_test=52, mantel_haenszel=60),
            binary_rejected=dict(woolf_test=207, mantel_haenszel=225),
            old_only=dict(woolf_test=23, mantel_haenszel=41), new_only=dict(woolf_test=0, mantel_haenszel=1),
            legacy_binary32_differences_per_method=72, legacy_positive_tails_rounded_to_zero=1,
            vcd_zero_with_nonzero_upper=5, raw_total_differences=20,
            legacy_overflow_rejection=1, legacy_overflow_returned=1, legacy_nonfinite=2,
            max_abs_reference=dict(woolf_test=3.410605131648481e-13, mantel_haenszel=4.547473508864641e-13),
            tolerance=dict(woolf_test=2e-10, mantel_haenszel=2e-9),
            max_relative_tail=1.2056465968078044e-13, relative_tail_limit=1e-9,
            max_boundary_relative=6.772360450213455e-15, boundary_relative_limit=2e-10,
        ),
    ),
    MULTIVARIATE: dict(
        commit="c482783b1c89b52872e880538626f34a7da3b336",
        branch="library/multivariate-official",
        wheel_sha256="e47d8aa9c0e78bfb31ac05e6a3c1000db803cfa6b955f20c51efe28148fc84ef",
        runs=dict(linux="dd5962a38b29c5924917d592fb68353a0c8ebe7e29db6ac9bc319bc400a7480f",
                  win32="37aafa20db616e81929bf71062b46716e87e498ccdd8aadee7900cfe1fd1f7a6"),
        verification=dict(
            physical_machines=1, systems=["Windows x86_64", "WSL Ubuntu 24.04 x86_64"],
            independent_reference="stats 4.3.3 and psych 2.6.9 on R 4.3.3 (Linux), SVD and SciPy, "
                                  "mpmath with 190 digits on Windows and Linux",
            studio="1.1.1", installation=True, capsule_build=True, capsule_execution=False,
            reason="invalid_plan / unapproved operator", complete_SEED_equivalence=False,
            primary_per_method=64, additional_examples_per_method=5, connected_readbacks_per_method=50,
            high_precision_per_method=24, rejected_cases_per_method=48,
            old_only=dict(mauchly_test=28, mardia_test=12), new_only_per_method=0,
            legacy_binary32_differences=67, legacy_positive_tails_rounded_to_zero=2,
            max_abs_reference=dict(mauchly_test=1.5916157281026244e-12, mardia_test=2.4158453015843406e-13),
            tolerance=dict(mauchly_test=2e-9, mardia_test=2e-10),
            max_relative_tail=1.8121271300960609e-12, relative_tail_limit=1e-8,
            max_boundary_relative=3.930189507173054e-14, boundary_relative_limit=1e-10,
        ),
    ),
    EVENT_HISTORY: dict(
        commit="7648b06aa2f96e65885becd8637b9ef9d67e6249",
        branch="library/event-history-official",
        wheel_sha256="9589c87657d3fe3913ff0551eb6f8a9daf067c3e5983470d73d07112b15b2c3a",
        runs=dict(linux="afb8e96e27634d5c69e06da96b007c6234919e018da739221c9bad9e64172da6",
                  win32="4dfee314baae06bde15b3fa18275b54b1da9adfc06c8904be2b17567a20b83f1"),
        verification=dict(
            physical_machines=1, systems=["Windows x86_64", "WSL Ubuntu 24.04 x86_64"],
            independent_reference="survival 3.8.3 on R 4.3.3 (Linux), lifelines 0.30.3, rational sums, "
                                  "event subsets and hypergeometric moments on Windows and Linux",
            studio="1.1.1", installation=True, capsule_build=True, capsule_execution=False,
            reason="invalid_plan / unapproved operator", complete_SEED_equivalence=False,
            primary_per_method=64, additional_examples_per_method=4, connected_readbacks_per_method=56,
            grid_per_method=256, grid_undefined=dict(nelson_aalen=16, logrank_test=36),
            rejected_cases=dict(nelson_aalen=44, logrank_test=68),
            old_only=dict(nelson_aalen=36, logrank_test=45), new_only=dict(nelson_aalen=0, logrank_test=24),
            legacy_binary32_differences_per_method=64, time_label_differences=12,
            max_abs_survival=dict(nelson_aalen=8.881784197001252e-16, logrank_test=1.1368683772161603e-13),
            tolerance=dict(nelson_aalen=1e-12, logrank_test=2e-10),
            max_relative_tail=5.760922716344245e-14, relative_tail_limit=1e-9,
        ),
    ),
    FACTORABILITY: dict(
        commit="d557faf36e0c3a5ed0485b64965a43be95c3b7fc",
        branch="library/factorability-official",
        wheel_sha256="ddd4ee02fdfa6675d46645d99e754c774b8ddcc9fbf2a89f3bc8b125aa353c2d",
        runs=dict(linux="3b9cf3057fc0525992cebdedc0cef8be33e3097a0b3cc6f3831b663c3be6fef7",
                  win32="a4a0965af1e7ea349db4973c1f6f5a1fffbd685d9c79769c78077343362a5e71"),
        verification=dict(
            physical_machines=1, systems=["Windows x86_64", "WSL Ubuntu 24.04 x86_64"],
            independent_reference="psych 2.6.9 on R 4.3.3 (Linux), residual correlations and eigenvalues "
                                  "on Windows and Linux, mpmath 1.3.0 boundary checks on both",
            studio="1.1.1", installation=True, capsule_build=True, capsule_execution=False,
            reason="invalid_plan / unapproved operator", complete_SEED_equivalence=False,
            primary_per_method=61, additional_author_examples_per_method=5, connected_readbacks_per_method=36,
            precision_checks_per_method=16, rejected_cases=dict(kmo_test=41, bartlett_sphericity=39),
            old_only_per_method=11, new_only_per_method=0, legacy_binary32_differences=59,
            max_abs_psych=dict(kmo_test=1.942890293094024e-15, bartlett_sphericity=4.547473508864641e-13),
            tolerance=dict(kmo_test=1e-12, bartlett_sphericity=2e-10),
            max_relative_tail_psych=2.2737367544323206e-13, relative_tail_limit=1e-9,
        ),
    ),
    TABULAR: dict(
        commit="0823657633d44ded294110e806b0f97a3126f8dc",
        branch="library/tabular-official",
        wheel_sha256="cc3dfed538bb480b243b4b5db8d105f9541b5be4547c0eed897e411ba8e70ca0",
        runs=dict(linux="01f7def6d1ecd3c96256eaceb4dd5883e217db0945f03a93e7d6af2a1b69a59f",
                  win32="5558da1b96228c65a07e1ee1e4fe199c17d64cbf02b83ed6fc959bfe2e071e75"),
        verification=dict(
            physical_machines=1, systems=["Windows x86_64", "WSL Ubuntu 24.04 x86_64"],
            independent_reference="pandas 2.3.3 C parser on both systems and separate field encoder",
            studio="1.1.1", installation=True, capsule_build=True, capsule_execution=False,
            reason="invalid_plan / unapproved operator", complete_SEED_equivalence=False,
            primary_per_method=76, rejected_cases_per_method=32, numeric_cells=444, missing_cells=28,
            upstream_computations=12, connected_readbacks=48, legacy_float64_conversion_differences=16,
            legacy_spelling_only=56, legacy_same_bytes=4, exact_file_and_log=True, tolerance=0,
        ),
    ),
    ITEMS: dict(
        commit="837817ba51236d76e29217891a3d3bf1390dccf8",
        branch="library/item-analysis-official",
        wheel_sha256="edb479a7156ddb1be8ab8fc3f68b59ce3747d9b11187352e8f7a72981da6410d",
        runs=dict(linux="ff8fec0f9cfc488f1cd54109cbec9116746ed462c89a7af38c55338cf2a5d212",
                  win32="fc3bb75c7c9450c06934f5ab6507409c18d74beb44f7cfd0a79ab74ddabf8cbe"),
        verification=dict(
            physical_machines=1, systems=["Windows x86_64", "WSL Ubuntu 24.04 x86_64"],
            independent_reference="psych 2.6.9 on R 4.3.3 (Linux) and pairwise correlation and variance checks",
            studio="1.1.1", installation=True, capsule_build=True, capsule_execution=False,
            reason="invalid_plan / unapproved operator", complete_SEED_equivalence=False,
            primary_per_method=51, additional_author_examples_per_method=3,
            old_only_per_method=11, new_only_per_method=3, legacy_binary32_differences=109,
            rejected_cases_per_method=31, max_abs_reference=4.440892098500626e-16, tolerance=1e-12,
        ),
    ),
    RATINGS: dict(
        commit="ebc589be04a5cb7e515c175f33328118d726fc02",
        measurement_commit="6160a85c8e36c07ded0de691e0af99708f924081",
        branch="library/ratings-official",
        wheel_sha256="3520785c103be0e1bb11de518e03c592894811b3b2ee4f6cc3fa92ba8b878b82",
        runs=dict(linux="4e173b0b95e9d23a780c0f977db47a58c77efdd99814febb9e47a4b350df02b3",
                  win32="9e414dc894bc4deba664f568b01fb9ffcc7ba42c679407d27a389691653df042"),
        verification=dict(
            physical_machines=1, systems=["Windows x86_64", "WSL Ubuntu 24.04 x86_64"],
            independent_reference="irrCAC 1.4 on R 4.3.3 (Linux) and exact pair enumeration",
            studio="1.1.1", installation=True, capsule_build=True, capsule_execution=False,
            reason="invalid_plan / unapproved operator", complete_SEED_equivalence=False,
            primary_per_method=66, additional_author_examples_per_method=3,
            old_only_per_method=12, new_only_per_method=1,
        ),
    ),
}


def _materials(name):
    if name == NEWICK:
        return {(newick.LIBRARY["name"], newick.LIBRARY["version"], "newick." + k):
                (newick.metadata(k), newick.source(k), newick.MEASUREMENTS[k])
                for k in newick.METHODS}
    if name == MANOVA:
        return {(manova.LIBRARY["name"], manova.LIBRARY["version"], "manova." + k):
                (manova.metadata(k), manova.source(k), manova.MEASUREMENTS[k])
                for k in manova.METHODS}
    if name == VECTOR_AUTOREGRESSION:
        return {(vector_autoregression.LIBRARY["name"], vector_autoregression.LIBRARY["version"], "vector_autoregression." + k):
                (vector_autoregression.metadata(k), vector_autoregression.source(k), vector_autoregression.MEASUREMENTS[k])
                for k in vector_autoregression.METHODS}
    if name == GRANGER:
        return {(granger.LIBRARY["name"], granger.LIBRARY["version"], "granger." + k):
                (granger.metadata(k), granger.source(k), granger.MEASUREMENTS[k])
                for k in granger.METHODS}
    if name == GROUP_MEANS:
        return {(group_means.LIBRARY["name"], group_means.LIBRARY["version"], "group_means." + k):
                (group_means.metadata(k), group_means.source(k), group_means.MEASUREMENTS[k])
                for k in group_means.METHODS}
    if name == LOCAL_LEVEL:
        return {(local_level.LIBRARY["name"], local_level.LIBRARY["version"], "local_level." + k):
                (local_level.metadata(k), local_level.source(k), local_level.MEASUREMENTS[k])
                for k in local_level.METHODS}
    if name == COMPETING_RISKS:
        return {(competing_risks.LIBRARY["name"], competing_risks.LIBRARY["version"], "competing_risks." + k):
                (competing_risks.metadata(k), competing_risks.source(k), competing_risks.MEASUREMENTS[k])
                for k in competing_risks.METHODS}
    if name == RESTRICTED_MEAN:
        return {(restricted_mean.LIBRARY["name"], restricted_mean.LIBRARY["version"], "restricted_mean." + k):
                (restricted_mean.metadata(k), restricted_mean.source(k), restricted_mean.MEASUREMENTS[k])
                for k in restricted_mean.METHODS}
    if name == CONCORDANCE:
        return {(concordance.LIBRARY["name"], concordance.LIBRARY["version"], "concordance." + k):
                (concordance.metadata(k), concordance.source(k), concordance.MEASUREMENTS[k])
                for k in concordance.METHODS}
    if name == TABULAR_ROUNDTRIP:
        lib = tabular_roundtrip
        return {lib.KEY: (lib.metadata(), lib.source(), lib.MEASUREMENT)}
    if name == VARIANCE_COMPARISON:
        return {(variance_comparison.LIBRARY["name"], variance_comparison.LIBRARY["version"], "variance_comparison." + k):
                (variance_comparison.metadata(k), variance_comparison.source(k), variance_comparison.MEASUREMENTS[k])
                for k in variance_comparison.METHODS}
    if name == VARIANCE_STABILITY:
        return {(variance_stability.LIBRARY["name"], variance_stability.LIBRARY["version"], "variance_stability." + k):
                (variance_stability.metadata(k), variance_stability.source(k), variance_stability.MEASUREMENTS[k])
                for k in variance_stability.METHODS}
    if name == STRUCTURAL_BREAKS:
        return {(structural_breaks.LIBRARY["name"], structural_breaks.LIBRARY["version"], "structural_breaks." + k):
                (structural_breaks.metadata(k), structural_breaks.source(k), structural_breaks.MEASUREMENTS[k])
                for k in structural_breaks.METHODS}
    if name == LINEARITY:
        return {(linearity.LIBRARY["name"], linearity.LIBRARY["version"], "linearity." + k):
                (linearity.metadata(k), linearity.source(k), linearity.MEASUREMENTS[k])
                for k in linearity.METHODS}
    if name == RANKED:
        return {ranked.KEY: (ranked.metadata(), ranked.source(), ranked.MEASUREMENT)}
    if name == ORDERED:
        return {(ordered.LIBRARY["name"], ordered.LIBRARY["version"], "ordered_proportions." + k):
                (ordered.metadata(k), ordered.source(k), ordered.MEASUREMENTS[k])
                for k in ordered.METHODS}
    if name == STRATIFIED:
        return {(strata.LIBRARY["name"], strata.LIBRARY["version"], "stratified." + k):
                (strata.metadata(k), strata.source(k), strata.MEASUREMENTS[k])
                for k in strata.METHODS}
    if name == MULTIVARIATE:
        return {(multi.LIBRARY["name"], multi.LIBRARY["version"], "multivariate." + k):
                (multi.metadata(k), multi.source(k), multi.MEASUREMENTS[k])
                for k in multi.METHODS}
    if name == EVENT_HISTORY:
        return {(events.LIBRARY["name"], events.LIBRARY["version"], "event_history." + k):
                (events.metadata(k), events.source(k), events.MEASUREMENTS[k])
                for k in events.METHODS}
    if name == FACTORABILITY:
        return {(factorability.LIBRARY["name"], factorability.LIBRARY["version"], "factorability." + k):
                (factorability.metadata(k), factorability.source(k), factorability.MEASUREMENTS[k])
                for k in factorability.METHODS}
    if name == TABULAR:
        return {tabular.KEY: (tabular.metadata(), tabular.source(), tabular.MEASUREMENT)}
    if name == ITEMS:
        return {items.KEY: (items.metadata(), items.source(), items.MEASUREMENT)}
    if name == RATINGS:
        return {(ratings.LIBRARY["name"], ratings.LIBRARY["version"], "ratings." + k):
                (ratings.metadata(k), ratings.source(k), ratings.MEASUREMENTS[k]) for k in ratings.METHODS}
    raise ValueError("Unrecognized independent release")


def check_package(wheel):
    """Compare the entire archive to the byte-identical, independently replayed builds."""
    from scripts.verify_operator_assets import operators

    receipt = RECEIPTS[wheel.name]
    if file_sha256(wheel) != receipt["wheel_sha256"]:
        raise ValueError("Wheel differs from the independently measured release")
    expected = _materials(wheel.name)
    for meta, files in operators(wheel):
        key = meta["library_id"], meta["library_version"], meta["operator_id"]
        if key not in expected:
            raise ValueError("Unknown or duplicate operator identity")
        declaration, source, measurement = expected.pop(key)
        if (meta != declaration
                or set(files) != {"operator.py", *validation.REQUIRED}
                or files["operator.py"] != source
                or sha256(files["validation.json"]).hexdigest() != measurement):
            raise ValueError("Unreviewed independent operator material")
        validation.check_files(key, (meta, files["operator.py"].decode()), files)
        cases = json.loads(files["validation.json"])["cases"]
        if len(cases) != receipt["verification"]["primary_per_method"] or any(
                case["conclusion"] != "pass" for case in cases):
            raise ValueError("Missing or failed independent science checks")
    if expected:
        raise ValueError("Incomplete independent package")
    return receipt


def check_batch(report, name):
    receipt = RECEIPTS[name]
    if (report.get("independent_library") != receipt or report.get("runs") != receipt["runs"]
            or set(report["regrouped"]) != {name}):
        raise ValueError("Missing or changed independent release receipts")
    rows = report["regrouped"][name]
    expected = receipt["verification"]["primary_per_method"]
    identities = set(_materials(name))
    if len(rows) != len(identities) or {tuple(r.get("candidate", [])) for r in rows} != identities:
        raise ValueError("Missing or repeated measured operator")
    for row in rows:
        if (row.get("fresh_execution") is not True or
                row.get("systems") != {k: dict(calls=expected, comparisons=expected) for k in receipt["runs"]}):
            raise ValueError("Incomplete independent comparison counts")
