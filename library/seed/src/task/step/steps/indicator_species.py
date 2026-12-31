"""Indicator species analysis (Dufrene-Legendre IndVal).

For each taxon and group the operator reports the fidelity
(proportion of group samples where the taxon is present), the
specificity (group mean abundance divided by the sum of group means)
and their product, matching ``labdsv::indval``.  The maximum IndVal of a
taxon over the groups is compared with a permutation null distribution
obtained by shuffling the group labels of the samples:

    p = (1 + #{permuted max IndVal >= observed max IndVal}) / (1 + n_perm)

as in Dufrene & Legendre (1997) and ``labdsv::indval(..., numitr = n_perm)``.
The seed is a parameter with a fixed default so results are reproducible.
"""
from __future__ import annotations

import numpy as np

from src.core import Form, StepError
from src.task.context import Context
from src.task.step.base import Step

from ._ecology_common import abundance, group_codes


def indval_components(data, codes, groups):
    """IndVal components for every taxon (row) and group (column).

    ``data`` is ``samples x taxa``, ``codes`` holds one label per sample and
    ``groups`` the sorted unique labels.  Specificity is the group mean divided
    by the sum of the group means, fidelity the fraction of group samples where
    the taxon is present; their product is the IndVal of Dufrene & Legendre.
    Returns ``(fidelity, specificity, indval)`` so the permutation test can
    reuse the two components instead of recomputing them for every shuffle.
    """
    labels = np.asarray(groups)
    mask = (np.asarray(codes)[:, None] == labels[None, :]).astype(np.float64)
    sizes = mask.sum(axis=0)
    means = (mask.T @ data) / sizes[:, None]
    present = (data > 0.0).astype(np.float64)
    fidelity = (mask.T @ present) / sizes[:, None]
    totals = means.sum(axis=0)
    with np.errstate(divide="ignore", invalid="ignore"):
        specificity = np.where(totals[None, :] > 0.0, means / totals[None, :], 0.0)
    # group-major while computing, taxon-major (taxa x groups) on return
    return fidelity.T, specificity.T, (specificity * fidelity).T


def indval_matrix(data, codes, groups) -> np.ndarray:
    """IndVal (specificity x fidelity) for every taxon and group."""
    return indval_components(data, codes, groups)[2]


class IndicatorSpeciesStep(Step):
    """Per-taxon IndVal scores for every group in a metadata column."""

    provider = 'operonsi-microbiome'
    parameters_file = 'indicator_species.IndicatorSpeciesStep.parameters.json'
    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}},
                    {'logical_type': 'form', 'representations': ['form'], 'metadata': {}}],
         'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]},
        'protocol_version': 1,
     'id': 'indicator_species',
     'version': '1.0.0',
     'kind': 'operator',
     'title': 'Indicator species',
     'category': 'Omics',
     'contracts': {'version': 1,
                   'inputs': [{'version': 1,
                               'numeric': True,
                               'info': {},
                               'dims': [{'param': 'sample_dim', 'default': 'sample'},
                                        {'param': 'taxon_dim', 'default': 'taxon'}],
                               'labels': [],
                               'parallel': [],
                               'ndim': 2},
                              {'version': 1,
                               'numeric': True,
                               'info': {},
                               'dims': [{'param': 'sample_dim', 'default': 'sample'},
                                        'feature'],
                               'labels': [],
                               'parallel': [],
                               'ndim': 2}],
                   'output': {'mode': 'declare',
                              'schema': {'ndim': 2,
                                         'numeric': True,
                                         'info_open': True,
                                         'axis_info_open': True}}},
     'resources': {'memory_modes': ['full'], 'supports_cuda': False, 'estimate': 'estimate_memory'},
     'dependencies': ['numpy>=1.26'],
     'dependency_imports': ['numpy'],
     'inputs_arity': 2,
     'outputs': [],
     'output_parameter': 'output',
     'description': 'Indicator species (IndVal) fidelity, specificity, product per group '
                    'and permutation p-values.'}

    def run(self, ctx: Context, inputs) -> None:
        table_form, meta_form = inputs
        sample_dim = ctx.step_params.get("sample_dim", "sample")
        taxon_dim = ctx.step_params.get("taxon_dim", "taxon")
        group_label = ctx.step_params["group_label"]
        n_perm = int(ctx.step_params.get("n_perm", 999))
        seed = int(ctx.step_params.get("seed", 0))
        if n_perm < 1:
            raise StepError("indicator_species: n_perm must be a positive integer")

        data, samples, taxa = abundance(table_form, sample_dim, taxon_dim, "indicator_species")
        codes = group_codes(meta_form, sample_dim, group_label, samples, "indicator_species")
        groups = sorted(set(codes.tolist()))
        if len(groups) < 2:
            raise StepError("indicator_species: need at least two groups")
        if (data.sum(axis=0) <= 0.0).any():
            raise StepError(
                "indicator_species: every taxon must occur in at least one sample"
            )

        fidelity, specificity, indval = indval_components(data, codes, groups)
        best = indval.argmax(axis=1)
        best_values = indval[np.arange(indval.shape[0]), best]

        rng = np.random.default_rng(seed)
        exceed = np.zeros(indval.shape[0], dtype=np.int64)
        for _ in range(n_perm):
            permuted = indval_matrix(data, rng.permutation(codes), groups)
            exceed += permuted.max(axis=1) >= best_values - 1e-12
        p_values = (1.0 + exceed) / (1.0 + n_perm)
        n_perm_column = np.full(indval.shape[0], float(n_perm))

        columns = []
        names = []
        for index, group in enumerate(groups):
            columns.extend([fidelity[:, index], specificity[:, index], indval[:, index]])
            names.extend(
                [f"fidelity:{group}", f"specificity:{group}", f"indval:{group}"]
            )
        columns.extend([best_values, best.astype(np.float64), p_values,
                        n_perm_column])
        names.extend(["indval_max", "group_max", "p_value", "n_perm"])
        values = np.column_stack(columns)

        out = Form(
            data=np.asarray(values, dtype=np.float32),
            dims=["taxon", "statistic"],
            labels={
                "taxon": {name: position for position, name in enumerate(taxa)},
                "statistic": {name: position for position, name in enumerate(names)},
            },
            info={
                "missing_code": np.nan,
                "method": "indval",
                "groups": list(groups),
                "n_groups": len(groups),
                "p_value": "permutation",
                "n_perm": n_perm,
                "seed": seed,
                "n_significant": int(np.count_nonzero(
                    (p_values < 0.05) & (best_values >= 0.5))),
            },
        )
        out.validate()
        ctx[ctx.step_params.get("output", self.name)] = out
        self._export = {
            "groups": list(groups),
            "n_taxa": len(taxa),
            "max_indval": float(best_values.max()) if best_values.size else 0.0,
            "n_perm": n_perm,
            "seed": seed,
            "p_value_min": float(p_values.min()) if p_values.size else 1.0,
            "n_significant": int(np.count_nonzero(
                (p_values < 0.05) & (best_values >= 0.5))),
        }

    def export(self, ctx: Context) -> dict:
        return getattr(self, "_export", {})
