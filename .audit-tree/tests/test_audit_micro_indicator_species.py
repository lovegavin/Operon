"""Audit-523 regression: IndVal permutation p-values (T51 ``indicator_species``).

The audit found that A (specificity), B (fidelity) and IndVal matched
``labdsv::indval`` but that no permutation test existed, so the T51 acceptance
criterion C10 ("each group has species with IndVal > 0.5 and p < 0.05") could
not be evaluated.  These tests use the real T51 OTU table (34 samples,
2241 OTUs, four body sites) and an independent recomputation of the
Dufrene-Legendre permutation test.
"""
from __future__ import annotations

import numpy as np
import pytest

from src.core import StepError
from src.task.step.steps.indicator_species import IndicatorSpeciesStep

import audit_micro_common as common

DATA = common.T51


def _real_inputs():
    common.require_input(DATA)
    samples, taxa, data = common.read_matrix(DATA / "otu_counts.csv")
    sites = common.column_map(DATA / "sample_meta.csv", "sample", "body_site")
    meta = common.meta_form(samples, [sites[name] for name in samples], feature="body_site")
    return common.table_form(samples, taxa, data), meta, samples, taxa, data


def _run(table, meta, n_perm=199, seed=7):
    form, exported = common.run_step(
        IndicatorSpeciesStep(),
        {
            "group_label": "body_site",
            "n_perm": n_perm,
            "seed": seed,
            "output": "indval",
        },
        [table, meta],
    )
    return form, exported


def _indval_from_definition(data, codes, groups):
    """IndVal computed straight from the Dufrene-Legendre definition."""
    present = data > 0.0
    means = np.column_stack(
        [data[codes == group].mean(axis=0) for group in groups]
    )
    fidelity = np.column_stack(
        [present[codes == group].mean(axis=0) for group in groups]
    )
    specificity = means / means.sum(axis=1, keepdims=True)
    return specificity * fidelity


def test_pvalue_columns_and_reproducibility():
    table, meta, samples, taxa, data = _real_inputs()
    form, exported = _run(table, meta, n_perm=19, seed=11)
    labels = form.labels["statistic"]
    assert "p_value" in labels and "n_perm" in labels
    assert form.data.shape[0] == data.shape[1]
    p_values = form.data[:, labels["p_value"]]
    assert np.all(p_values > 0.0) and np.all(p_values <= 1.0)
    assert np.all(form.data[:, labels["n_perm"]] == 19.0)
    assert form.info["p_value"] == "permutation"
    assert form.info["n_perm"] == 19 and form.info["seed"] == 11
    assert exported["n_perm"] == 19 and exported["seed"] == 11

    again, _ = _run(table, meta, n_perm=19, seed=11)
    np.testing.assert_array_equal(p_values, again.data[:, labels["p_value"]])

    other, _ = _run(table, meta, n_perm=19, seed=12)
    assert not np.array_equal(p_values, other.data[:, labels["p_value"]])


def test_permutation_pvalue_matches_independent_recomputation():
    """Recompute p = (1 + #{perm IndVal >= obs}) / (1 + n_perm) independently."""
    table, meta, samples, taxa, data = _real_inputs()
    n_perm, seed = 19, 3
    form, _ = _run(table, meta, n_perm=n_perm, seed=seed)
    labels = form.labels["statistic"]

    sites = common.column_map(DATA / "sample_meta.csv", "sample", "body_site")
    codes = np.asarray([sites[name] for name in samples], dtype=object)
    groups = sorted(set(codes.tolist()))
    observed = _indval_from_definition(data, codes, groups)
    best = observed.max(axis=1)
    np.testing.assert_allclose(
        form.data[:, labels["indval_max"]], best.astype(np.float32), rtol=1e-6, atol=1e-6
    )

    rng = np.random.default_rng(seed)
    exceed = np.zeros(len(taxa), dtype=np.int64)
    for _ in range(n_perm):
        shuffled = rng.permutation(codes)
        exceed += _indval_from_definition(data, shuffled, groups).max(axis=1) >= best - 1e-12
    expected = (1.0 + exceed) / (1.0 + n_perm)
    np.testing.assert_allclose(
        form.data[:, labels["p_value"]], expected.astype(np.float32), rtol=1e-6, atol=1e-6
    )
    # p is always one of the n_perm + 1 attainable values.
    scaled = form.data[:, labels["p_value"]] * (n_perm + 1)
    np.testing.assert_allclose(scaled, np.rint(scaled), atol=1e-4)


def test_pvalue_extremes_on_balanced_real_subset():
    """Balanced real subset: singleton OTUs can never be significant (p = 1)."""
    table, meta, samples, taxa, data = _real_inputs()
    sites = common.column_map(DATA / "sample_meta.csv", "sample", "body_site")
    gut = [index for index, name in enumerate(samples) if sites[name] == "gut"][:8]
    tongue = [index for index, name in enumerate(samples) if sites[name] == "tongue"][:8]
    chosen = gut + tongue
    subset_data = data[chosen]
    keep = subset_data.sum(axis=0) > 0.0
    subset_samples = [samples[index] for index in chosen]
    subset_taxa = [name for name, alive in zip(taxa, keep) if alive]
    subset = common.table_form(subset_samples, subset_taxa, subset_data[:, keep])
    subset_meta = common.meta_form(
        subset_samples, [sites[name] for name in subset_samples], feature="body_site"
    )
    form, _ = _run(subset, subset_meta, n_perm=99, seed=0)
    labels = form.labels["statistic"]
    p_values = form.data[:, labels["p_value"]]
    presence = (subset_data[:, keep] > 0.0).sum(axis=0)

    # Equal group sizes make every permutation of a singleton's label give the
    # same maximum IndVal as the observed one, so p is exactly 1.
    singletons = np.flatnonzero(presence == 1)
    assert singletons.size > 0
    np.testing.assert_array_equal(
        p_values[singletons], np.ones(singletons.size, dtype=np.float32)
    )
    # A taxon found in every sample is a perfect indicator in every shuffle.
    always = np.flatnonzero(presence == subset_data.shape[0])
    if always.size:
        np.testing.assert_array_equal(
            p_values[always], np.ones(always.size, dtype=np.float32)
        )
    # Every attainable p is a multiple of 1/(n_perm + 1) and never zero.
    scaled = p_values.astype(np.float64) * 100.0
    np.testing.assert_allclose(scaled, np.rint(scaled), atol=1e-4)
    assert p_values.min() == pytest.approx(1.0 / 100.0, rel=1e-6)


def test_c10_significant_indicators_reproduce():
    """C10: gut and tongue each hold IndVal > 0.5 taxa with p < 0.05."""
    table, meta, samples, taxa, data = _real_inputs()
    form, exported = _run(table, meta, n_perm=999, seed=0)
    labels = form.labels["statistic"]
    groups = ["gut", "tongue", "left palm", "right palm"]
    significant = {}
    for group in groups:
        indicator = form.data[:, labels[f"indval:{group}"]]
        p_value = form.data[:, labels["p_value"]]
        significant[group] = int(np.count_nonzero((indicator >= 0.5) & (p_value < 0.05)))
    assert significant["gut"] > 0 and significant["tongue"] > 0
    assert significant["gut"] == 62
    assert significant["tongue"] == 44
    assert sum(significant.values()) == 115
    assert form.info["n_significant"] == 115
    assert exported["n_significant"] == 115
    assert exported["p_value_min"] == pytest.approx(1.0 / 1000.0, rel=1e-6)

    # The A/B components stay aligned with the audit reference table.
    reference = common.read_rows(
        common.WORKSPACE / "T51-microbiome-diversity" / "tables" / "ref_indicator.csv"
    )
    by_taxon = {row[""]: row for row in reference}
    for accession in ("1066621", "708680"):
        position = form.labels["taxon"][accession]
        for group in groups:
            expected = float(by_taxon[accession][f"indval:{group}"])
            assert form.data[position, labels[f"indval:{group}"]] == pytest.approx(
                expected, rel=1e-5, abs=1e-6
            )
        assert form.data[position, labels["indval_max"]] == pytest.approx(
            float(by_taxon[accession]["indval_max"]), rel=1e-5, abs=1e-6
        )


def test_n_perm_must_be_positive():
    table, meta, samples, taxa, data = _real_inputs()
    with pytest.raises(StepError, match="n_perm must be a positive integer"):
        _run(table, meta, n_perm=0)
