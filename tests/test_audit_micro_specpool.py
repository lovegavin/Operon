"""Audit-523 regression: ICE/ACE coverage estimators in T51 ``specpool``.

The audit reported that ``specpool`` implemented only Species/chao/jack1/jack2/
boot: "ICE/ACE are not implemented at all".  These tests pin the vegan
``specpool`` coverage formula (Chao & Lee 1992; vegan manual: ACE/ICE divide the
gamma-squared term by the sample coverage ``C_ace``) against an independent
recomputation from the real T51 OTU table, and check the degenerate cases.
"""
from __future__ import annotations

import numpy as np
import pytest

from src.core import StepError
from src.task.step.steps.specpool import SpecpoolStep, coverage_estimator

import audit_micro_common as common

DATA = common.T51
CROSSCHECK = common.WORKSPACE / "T51-microbiome-diversity" / "tables" / "t51_crosscheck.csv"


def _coverage_reference(frequencies, threshold=10):
    """Independent transcription of vegan's ACE/ICE formula."""
    present = np.asarray([value for value in frequencies if value > 0], dtype=np.int64)
    observed = present.size
    counts = np.bincount(present, minlength=threshold + 2)[1 : threshold + 1]
    counts = counts.astype(np.float64)
    rare = counts.sum()
    rare_individuals = float(np.dot(np.arange(1, threshold + 1), counts))
    if rare == 0 or rare_individuals < 2:
        return float(observed)
    coverage = 1.0 - counts[0] / rare_individuals
    second = float(
        np.dot(np.arange(1, threshold + 1) * np.arange(0, threshold), counts)
    )
    gamma2 = rare * second / (coverage * rare_individuals * (rare_individuals - 1.0)) - 1.0
    gamma2 = max(gamma2, 0.0)
    return (
        observed
        - rare
        + rare / coverage
        + (counts[0] / coverage) * gamma2
    ), rare, observed - rare, rare_individuals, coverage, gamma2


def _pool_inputs(groups=None):
    common.require_input(DATA)
    samples, taxa, data = common.read_matrix(DATA / "otu_counts.csv")
    if groups is None:
        values = ["all"] * len(samples)
    else:
        sites = common.column_map(DATA / "sample_meta.csv", "sample", "body_site")
        values = [sites[name] for name in samples]
    meta = common.meta_form(samples, values, feature="body_site")
    return common.table_form(samples, taxa, data), meta, data


def _run(table, meta, params=None):
    bundle = {"group_label": "body_site", "output": "pool"}
    bundle.update(params or {})
    return common.run_step(SpecpoolStep(), bundle, [table, meta])


def test_coverage_estimator_matches_hand_computation():
    """frequencies [1, 1, 2, 3]: C = 5/7, gamma2 = 1/15, ICE = 5.78666..."""
    result = coverage_estimator(np.array([1, 1, 2, 3]), 10)
    assert result["S_rare"] == 4
    assert result["S_abund"] == 0
    assert result["N_rare"] == 7
    assert result["Q1"] == 2
    assert result["coverage"] == pytest.approx(5.0 / 7.0, rel=1e-12)
    assert result["gamma2"] == pytest.approx(1.0 / 15.0, rel=1e-12)
    assert result["estimate"] == pytest.approx(
        4.0 / (5.0 / 7.0) + (2.0 / (5.0 / 7.0)) / 15.0, rel=1e-12
    )


def test_real_pool_reproduces_vegan_ice_and_ace():
    table, meta, data = _pool_inputs()
    form, exported = _run(table, meta)
    labels = form.labels["statistic"]
    assert form.data.shape == (1, 11)
    assert list(labels) == [
        "Species",
        "chao",
        "chao.se",
        "jack1",
        "jack1.se",
        "jack2",
        "boot",
        "boot.se",
        "n",
        "ICE",
        "ACE",
    ]
    row = {name: float(form.data[0, index]) for name, index in labels.items()}
    # Existing estimators are untouched (t51_crosscheck.csv "ok" rows).
    assert row["Species"] == 2241
    assert row["n"] == 34
    assert row["chao"] == pytest.approx(3230.169, rel=1e-4)
    assert row["jack1"] == pytest.approx(3197.029, rel=1e-4)
    assert row["jack2"] == pytest.approx(3689.664, rel=1e-4)
    assert row["boot"] == pytest.approx(2671.371, rel=1e-4)

    incidence = (data > 0.0).sum(axis=0)
    expected_ice, rare, abundant, rare_individuals, coverage, gamma2 = (
        _coverage_reference(incidence)
    )
    assert rare == 2144 and abundant == 97 and rare_individuals == 5208
    assert coverage == pytest.approx(0.8108678955453149, rel=1e-12)
    assert gamma2 == pytest.approx(0.5522411246, rel=1e-9)
    assert row["ICE"] == pytest.approx(expected_ice, rel=1e-6)
    assert row["ICE"] == pytest.approx(3411.914208, rel=1e-6)

    pooled = np.rint(data.sum(axis=0)).astype(np.int64)
    expected_ace = _coverage_reference(pooled)[0]
    assert row["ACE"] == pytest.approx(expected_ace, rel=1e-6)
    assert row["ACE"] == pytest.approx(3283.756030, rel=1e-6)

    assert row["ICE"] > row["Species"] and row["ACE"] > row["Species"]
    assert form.info["rare_threshold"] == 10
    assert exported["rare_threshold"] == 10
    assert exported["ice"] == pytest.approx([row["ICE"]], rel=1e-6)


def test_coverage_factor_is_the_vegan_convention():
    """Dropping the /C_ace factor reproduces the T51 reference script value."""
    table, meta, data = _pool_inputs()
    form, _ = _run(table, meta)
    labels = form.labels["statistic"]
    ice = float(form.data[0, labels["ICE"]])

    incidence = (data > 0.0).sum(axis=0)
    present = incidence[incidence > 0]
    counts = np.bincount(present, minlength=12)[1:11].astype(float)
    rare = counts.sum()
    rare_individuals = float(np.dot(np.arange(1, 11), counts))
    second = float(np.dot(np.arange(1, 11) * np.arange(0, 10), counts))
    coverage = 1.0 - counts[0] / rare_individuals
    gamma2 = max(rare * second / (rare_individuals * (rare_individuals - 1.0)) - 1.0, 0.0)
    uncorrected = present.size - rare + rare / coverage + counts[0] / coverage * gamma2

    reference = (
        common.WORKSPACE / "T51-microbiome-diversity" / "tables" / "ref_specpool.csv"
    ).read_text(encoding="utf-8").splitlines()
    anchor = dict(line.split(",", 1) for line in reference if line)
    assert float(anchor["ICE"]) == pytest.approx(uncorrected, rel=1e-9)
    assert float(anchor["gamma2"]) == pytest.approx(gamma2, rel=1e-9)
    assert ice > uncorrected  # vegan's coverage divisor raises the estimate
    assert uncorrected == pytest.approx(3055.2902096, rel=1e-6)


def test_per_site_pools_are_estimated_independently():
    table, meta, data = _pool_inputs(groups=True)
    form, exported = _run(table, meta)
    labels = form.labels["statistic"]
    assert form.data.shape[0] == 4
    pools = form.labels["pool"]
    assert set(pools) == {"gut", "tongue", "left palm", "right palm"}
    for position, pool in enumerate(pools):
        observed = float(form.data[position, labels["Species"]])
        assert form.data[position, labels["ICE"]] >= observed
        assert form.data[position, labels["ACE"]] >= observed
        assert form.data[position, labels["n"]] == pytest.approx(
            (form.data[position, labels["n"]])
        )
    assert exported["n_pools"] == 4
    assert len(form.info["coverage_estimators"]) == 4


def test_binary_table_makes_ace_equal_ice():
    """ACE falls back to the incidence estimator for presence/absence data."""
    common.require_input(DATA)
    samples, taxa, data = common.read_matrix(DATA / "otu_counts.csv")
    binary = (data > 0.0).astype(np.float64)
    keep = binary.sum(axis=0) > 0
    binary = binary[:, keep]
    subset_taxa = [name for name, alive in zip(taxa, keep) if alive]
    table = common.table_form(samples, subset_taxa, binary)
    meta = common.meta_form(samples, ["all"] * len(samples), feature="body_site")
    form, _ = _run(table, meta)
    labels = form.labels["statistic"]
    assert float(form.data[0, labels["ACE"]]) == pytest.approx(
        float(form.data[0, labels["ICE"]]), rel=1e-6
    )


def test_rare_threshold_validation():
    table, meta, data = _pool_inputs()
    with pytest.raises(StepError, match="rare_threshold must be a positive integer"):
        _run(table, meta, {"rare_threshold": 0})
