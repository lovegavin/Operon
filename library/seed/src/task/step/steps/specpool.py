"""Species-pool richness estimators (vegan::specpool semantics)."""
from __future__ import annotations

import numpy as np

from src.core import StepError
from src.task.context import Context
from src.task.step.base import Step
from ._ecology_common import abundance, group_codes
from ._ext_common import make_form


_STATISTICS = ["Species", "chao", "chao.se", "jack1", "jack1.se",
               "jack2", "boot", "boot.se", "n", "ICE", "ACE"]


def coverage_estimator(frequencies, threshold: int = 10) -> dict:
    """Chao & Lee (1992) coverage-based richness estimator (ACE and ICE).

    ``frequencies`` stores, for every observed species, the number of samples
    that contain it (incidence form, ICE) or the number of individuals counted
    (abundance form, ACE).  Species with ``frequency <= threshold`` are rare
    and are corrected with the estimated coverage ``C = 1 - Q1 / N_rare``::

        gamma2 = max(S_rare * sum_i i*(i-1)*Q_i / (C*N_rare*(N_rare-1)) - 1, 0)
        S      = S_abund + S_rare/C + (Q1/C) * gamma2

    which is the estimator documented by vegan (``estimateR``/``specpool``) and
    EstimateS, including the ``C`` divisor of the gamma2 correction.
    """
    present = np.asarray(frequencies, dtype=np.int64)
    present = present[present > 0]
    observed = int(present.size)
    empty = {"estimate": float(observed), "S_rare": 0, "S_abund": observed,
             "N_rare": 0, "coverage": 1.0, "gamma2": 0.0, "Q1": 0}
    if observed == 0:
        return empty
    counts = np.bincount(present, minlength=threshold + 2)
    q = counts[1:threshold + 1].astype(np.float64)
    s_rare = int(q.sum())
    n_rare = int(np.dot(np.arange(1, threshold + 1, dtype=np.float64), q))
    if s_rare == 0 or n_rare < 2:
        return {"estimate": float(observed), "S_rare": s_rare,
                "S_abund": observed - s_rare, "N_rare": n_rare,
                "coverage": 1.0, "gamma2": 0.0, "Q1": int(q[0])}
    coverage = 1.0 - q[0] / n_rare
    if coverage <= 0.0:
        return {"estimate": float("nan"), "S_rare": s_rare,
                "S_abund": observed - s_rare, "N_rare": n_rare,
                "coverage": coverage, "gamma2": float("nan"), "Q1": int(q[0])}
    weights = np.arange(1, threshold + 1, dtype=np.float64)
    corrected = float(np.dot(weights * (weights - 1.0), q))
    gamma2 = max(s_rare * corrected / (coverage * n_rare * (n_rare - 1)) - 1.0, 0.0)
    estimate = ((observed - s_rare) + s_rare / coverage
                + (q[0] / coverage) * gamma2)
    return {"estimate": float(estimate), "S_rare": s_rare,
            "S_abund": observed - s_rare, "N_rare": n_rare,
            "coverage": float(coverage), "gamma2": float(gamma2), "Q1": int(q[0])}


class SpecpoolStep(Step):
    provider = 'operonsi-microbiome'
    parameters_file = 'specpool.SpecpoolStep.parameters.json'
    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}},
                    {'logical_type': 'form', 'representations': ['form'], 'metadata': {}}],
         'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]},
        'protocol_version': 1,
        'id': 'specpool',
        'version': '1.0.0',
        'kind': 'operator',
        'title': 'Species pool estimators',
        'category': 'Omics',
        'contracts': {
            'version': 1,
            'inputs': [
                {'version': 1, 'numeric': True, 'info': {},
                 'dims': [{'param': 'sample_dim', 'default': 'sample'},
                          {'param': 'taxon_dim', 'default': 'taxon'}],
                 'labels': [], 'parallel': [], 'ndim': 2},
                {'version': 1, 'numeric': True, 'info': {},
                 'dims': [{'param': 'sample_dim', 'default': 'sample'},
                          {'param': 'group_dim', 'default': 'feature'}],
                 'labels': [], 'parallel': [], 'ndim': 2},
            ],
            'output': {'mode': 'declare',
                       'schema': {'ndim': 2, 'numeric': True,
                                  'info_open': True, 'axis_info_open': True}},
        },
        'resources': {'memory_modes': ['full'], 'supports_cuda': False,
                      'estimate': 'estimate_memory'},
        'dependencies': ['numpy>=1.24'],
        'dependency_imports': ['numpy'],
        'inputs_arity': 2,
        'outputs': [],
        'output_parameter': 'output',
        'description': 'Chao, first- and second-order jackknife, bootstrap and '
                       'coverage-based richness estimators (ICE and ACE) with '
                       'standard errors.',
    }

    def run(self, ctx: Context, inputs) -> None:
        abundance_form, meta = inputs
        sample_dim = ctx.step_params.get("sample_dim", "sample")
        taxon_dim = ctx.step_params.get("taxon_dim", "taxon")
        group_label = ctx.step_params["group_label"]
        smallsample = bool(ctx.step_params.get("smallsample", True))
        rare_threshold = int(ctx.step_params.get("rare_threshold", 10))
        if rare_threshold < 1:
            raise StepError("specpool: rare_threshold must be a positive integer")
        out_name = ctx.step_params.get("output", self.name)
        data, samples, taxa = abundance(abundance_form, sample_dim, taxon_dim,
                                        "specpool")
        codes = group_codes(meta, sample_dim, group_label, samples, "specpool")
        pools = sorted(set(codes))
        if not pools:
            raise StepError("specpool: no pools found")
        rows = []
        coverage_rows = []
        for pool in pools:
            counts = data[codes == pool]
            n = counts.shape[0]
            if n < 1:
                raise StepError(f"specpool: pool {pool!r} has no samples")
            frequency = (counts > 0).sum(axis=0)
            observed = int(np.count_nonzero(frequency > 0))
            if observed == 0:
                raise StepError(f"specpool: pool {pool!r} has no observed species")
            ssc = (n - 1.0) / n if smallsample else 1.0
            a1 = int(np.count_nonzero(frequency == 1))
            a2 = int(np.count_nonzero(frequency == 2))
            chao = observed + (ssc * a1 * a1 / (2.0 * a2) if a2 > 0
                               else ssc * a1 * (a1 - 1) / 2.0)
            jack1 = observed + a1 * (n - 1.0) / n
            if n > 1:
                jack2 = (observed + a1 * (2.0 * n - 3.0) / n
                         - a2 * (n - 2.0) ** 2 / (n * (n - 1.0)))
            else:
                jack2 = float(observed)
            p = frequency[frequency > 0] / n
            boot = observed + float(np.sum((1.0 - p) ** n))
            if a2 > 0:
                ratio = a1 / a2
                var_chao = a1 * ssc * (0.5 + ssc * (1.0 + ratio / 4.0) * ratio) * ratio
            else:
                var_chao = ssc * (
                    ssc * (a1 * (2.0 * a1 - 1.0) ** 2 / 4.0
                           - a1 ** 4 / chao / 4.0)
                    + a1 * (a1 - 1.0) / 2.0)
            if a1 > 0:
                singletons = (counts[:, frequency == 1] > 0).sum(axis=1)
                counts_of = np.bincount(singletons)
                weighted = np.sum(np.arange(counts_of.size) ** 2 * counts_of)
                var_jack1 = (weighted - a1 / n) * (n - 1.0) / n
            else:
                var_jack1 = 0.0
            pn = (1.0 - p) ** n
            present = counts[:, frequency > 0]
            joint = (present == 0).T.astype(np.float64) @ (present == 0).astype(np.float64)
            zp = (joint / n) ** n - np.outer(pn, pn)
            lower = np.tril_indices(zp.shape[0], -1)
            var_boot = float(np.sum(pn * (1.0 - pn)) + 2.0 * np.sum(zp[lower]))
            ice = coverage_estimator(frequency, rare_threshold)
            pooled_abundance = np.rint(counts.sum(axis=0)).astype(np.int64)
            ace = coverage_estimator(pooled_abundance, rare_threshold)
            rows.append([observed, chao, np.sqrt(max(var_chao, 0.0)), jack1,
                         np.sqrt(max(var_jack1, 0.0)), jack2, boot,
                         np.sqrt(max(var_boot, 0.0)), n, ice["estimate"],
                         ace["estimate"]])
            coverage_rows.append({"pool": str(pool), "ice": ice, "ace": ace})
        pool_labels = {str(pool): i for i, pool in enumerate(pools)}
        statistics = {name: i for i, name in enumerate(_STATISTICS)}
        ctx[out_name] = make_form(
            np.asarray(rows, dtype=np.float64),
            ["pool", "statistic"],
            {"pool": pool_labels, "statistic": statistics},
            {"method": "specpool", "smallsample": smallsample,
             "rare_threshold": rare_threshold, "n_pools": len(pools),
             "n_taxa": len(taxa),
             "coverage_estimators": [{"pool": row["pool"],
                                      "ice": row["ice"]["estimate"],
                                      "ace": row["ace"]["estimate"]}
                                     for row in coverage_rows]},
        )
        self._export = {"pools": [str(p) for p in pools],
                        "n_pools": len(pools),
                        "species": [int(row[0]) for row in rows],
                        "rice": [row["ice"] for row in coverage_rows],
                        "race": [row["ace"] for row in coverage_rows],
                        "rare_threshold": rare_threshold,
                        "ice": [row[9] for row in rows],
                        "ace": [row[10] for row in rows]}
        print(f"[specpool] pools={len(pools)} taxa={len(taxa)}")

    def export(self, ctx: Context) -> dict:
        return self._export
