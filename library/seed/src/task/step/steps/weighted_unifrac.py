"""Weighted UniFrac distance between samples."""

from __future__ import annotations

import numpy as np

from src.core import Form, StepError
from src.task.context import Context
from src.task.step.base import Step
from src.task.step.steps._microbiome import estimate, metadata
from src.task.step.steps._phylo_common import (
    abundance_matrix,
    load_tree,
    node_counts,
    unifrac_matrix,
)


class WeightedUnifracStep(Step):
    """Weighted UniFrac: branch-length distance weighted by abundance proportions."""

    provider = 'operonsi-microbiome'
    parameters_file = 'weighted_unifrac.WeightedUnifracStep.parameters.json'
    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}},
                    {'logical_type': 'form', 'representations': ['form'], 'metadata': {}}],
         'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]},
        'protocol_version': 1,
        'id': 'weighted_unifrac',
        'version': '1.0.0',
        'kind': 'operator',
        'title': 'Weighted UniFrac',
        'category': 'Omics',
        'icon': 'TreeStructure',
        'contracts': {
            'version': 1,
            'inputs': [
                {'version': 1, 'numeric': True, 'info': {},
                 'dims': [{'param': 'sample_dim', 'default': 'sample'},
                          {'param': 'taxon_dim', 'default': 'taxon'}],
                 'labels': [], 'parallel': [], 'ndim': 2},
                {'version': 1, 'numeric': True, 'info': {},
                 'dims': [{'param': 'node_dim', 'default': 'node'},
                          {'param': 'field_dim', 'default': 'field'}],
                 'labels': [], 'parallel': [], 'ndim': 2},
            ],
            'output': {'mode': 'declare',
                       'schema': {'ndim': 2,
                                  'numeric': True,
                                  'info_open': True,
                                  'axis_info_open': True}},
        },
        'resources': {'memory_modes': ['full'], 'supports_cuda': False,
                      'estimate': 'estimate_memory'},
        'inputs_arity': 2,
        'outputs': [],
        'output_parameter': 'output',
        'description': 'Weighted UniFrac：接收 2 个输入，输出距离矩阵；主要参数：样本维度、类群维度、节点维度、字段维度。',
    }

    @classmethod
    def estimate_memory(cls, inputs, params, profiles):
        return estimate(cls.name, inputs, params, profiles)

    def run(self, ctx: Context, inputs) -> None:
        counts_form, tree_form = inputs
        sample_dim = ctx.step_params.get("sample_dim", "sample")
        taxon_dim = ctx.step_params.get("taxon_dim", "taxon")
        node_dim = ctx.step_params.get("node_dim", "node")
        field_dim = ctx.step_params.get("field_dim", "field")
        out_name = ctx.step_params.get("output", self.name)
        normalization = str(ctx.step_params.get("normalization", "total_branch"))
        if normalization not in {"total_branch", "none"}:
            raise StepError(
                "weighted_unifrac: normalization must be 'total_branch' or 'none'"
            )
        raw_output = str(ctx.step_params.get("raw_output", "") or "")

        counts, samples, taxa = abundance_matrix(
            counts_form, sample_dim, taxon_dim, label="weighted_unifrac"
        )
        if counts.shape[0] < 2:
            raise StepError("weighted_unifrac: need at least two samples")
        tree = load_tree(tree_form, node_dim, field_dim, label="weighted_unifrac")
        by_node = node_counts(counts, taxa, tree, label="weighted_unifrac")
        totals = counts.sum(axis=1)
        normalized = normalization == "total_branch"
        matrix = unifrac_matrix(
            by_node, tree.length, weighted=True, totals=totals, normalized=normalized
        )

        out_dim_b = f"{sample_dim}_b"
        labels = {
            sample_dim: {name: index for index, name in enumerate(samples)},
            out_dim_b: {name: index for index, name in enumerate(samples)},
        }
        info, axes = metadata(counts_form, [sample_dim], "weighted_unifrac")
        info.update(
            n_taxa=int(counts.shape[1]),
            n_tips=int(len(tree.tips)),
            normalization=normalization,
            normalized=normalized,
        )
        ctx[out_name] = Form(
            data=matrix.astype(np.float32),
            dims=[sample_dim, out_dim_b],
            labels=labels,
            info=info,
            axis_info=axes,
        )
        raw_matrix = unifrac_matrix(
            by_node, tree.length, weighted=True, totals=totals, normalized=False
        )
        if raw_output:
            # Unnormalised branch fraction kept under an explicitly named output so
            # the value can be compared with the legacy (unbounded) definition.
            raw_info = dict(info)
            raw_info.update(normalization="none", normalized=False)
            ctx[raw_output] = Form(
                data=raw_matrix.astype(np.float32),
                dims=[sample_dim, out_dim_b],
                labels=labels,
                info=raw_info,
                axis_info=axes,
            )
        finite = matrix[np.isfinite(matrix)]
        raw_finite = raw_matrix[np.isfinite(raw_matrix)]
        info["max_unnormalized"] = float(raw_finite.max()) if raw_finite.size else None
        info["max"] = float(finite.max()) if finite.size else None
        self._export_data = {
            "n_samples": int(counts.shape[0]),
            "n_taxa": int(counts.shape[1]),
            "n_tips": int(len(tree.tips)),
            "normalization": normalization,
            "mean": float(finite.mean()) if finite.size else None,
            "max": float(finite.max()) if finite.size else None,
            "max_unnormalized": float(raw_finite.max()) if raw_finite.size else None,
        }
        if raw_output:
            self._export_data["raw_output"] = raw_output
        ctx.metadata.setdefault(self.name, {})[out_name] = {
            "n_samples": int(counts.shape[0]),
            "n_tips": int(len(tree.tips)),
        }

    def export(self, ctx: Context) -> dict:
        return dict(self._export_data)
