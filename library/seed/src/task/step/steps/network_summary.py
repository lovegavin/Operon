"""Topology summary of an undirected biological network."""
from __future__ import annotations

import numpy as np

from src.task.step.base import Step, Form
from src.task.context import Context

from ._network_utils import adjacency, read_edges, summary_statistics

_ROWS = [
    "n_nodes",
    "n_edges",
    "density",
    "n_components",
    "largest_component",
    "diameter",
    "average_degree",
    "clustering_coefficient",
    "assortativity",
    "strength_mean",
    "weighted_clustering",
    "weighted_transitivity",
    "weighted_assortativity",
    "n_edges_raw",
    "n_edges_merged",
    "n_edges_self_loops",
    "n_edges_skipped_nonpositive",
]


class NetworkSummaryStep(Step):
    provider = "operonsi-core"
    parameters_file = "network_summary.parameters.json"
    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}],
         'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]},
        "protocol_version": 1,
        "id": "network_summary",
        "version": "1.0.0",
        "kind": "operator",
        "title": "Network topology summary",
        "description": "Summarise an undirected network: size, density, components, diameter and clustering.",
        "category": "Network",
        "icon": "Share2",
        "contracts": {
            "version": 1,
            "inputs": [
                {
                    "version": 1,
                    "numeric": True,
                    "dims": [
                        {"param": "edge_dim", "default": "edge"},
                        {"param": "field_dim", "default": "field"},
                    ],
                    "labels": [],
                    "parallel": [],
                    "ndim": 2,
                }
            ],
            "output": {
                "mode": "declare",
                "schema": {"ndim": 2, "numeric": True, "info_open": True, "axis_info_open": True},
            },
        },
        "resources": {"memory_modes": ["full"], "supports_cuda": False, "estimate": "estimate_memory"},
        "inputs_arity": 1,
        "outputs": [],
        "output_parameter": "output",
    }

    @classmethod
    def estimate_memory(cls, inputs, params, profiles):
        size = sum(int(getattr(item, "data", np.empty(0)).nbytes) for item in inputs) if inputs else 0
        return max(size * 4, 16 * 1024 * 1024), 4 * 1024 * 1024

    def run(self, ctx: Context, inputs):
        params = ctx.step_params
        nodes, edges, edge_stats = read_edges(
            inputs[0],
            str(params.get("edge_dim", "edge")),
            str(params.get("field_dim", "field")),
            str(params.get("node_a_field", "node_a")),
            str(params.get("node_b_field", "node_b")),
            str(params.get("weight_field", "")),
            "network_summary",
        )
        graph = adjacency(nodes, edges)
        statistics = summary_statistics(graph, edge_stats)
        out_name = str(params.get("output", "summary"))
        statistic_dim = str(params.get("statistic_dim", "statistic"))
        value_dim = str(params.get("value_dim", "value"))
        data = np.asarray([[statistics[row]] for row in _ROWS], dtype=float)
        ctx[out_name] = Form(
            data,
            dims=[statistic_dim, value_dim],
            labels={statistic_dim: {row: index for index, row in enumerate(_ROWS)},
                    value_dim: {"value": 0}},
            info={"n_nodes": len(nodes), "n_edges": int(statistics["n_edges"]),
                  "n_edges_raw": int(statistics["n_edges_raw"]),
                  "n_edges_merged": int(statistics["n_edges_merged"]),
                  "density": statistics["density"],
                  "n_components": statistics["n_components"],
                  "weighted": edge_stats["weighted"]},
        )

    def export(self, ctx):
        params = ctx.step_params
        out_name = str(params.get("output", "summary"))
        form = ctx[out_name]
        return {"n_nodes": int(form.info["n_nodes"]), "n_edges": int(form.info["n_edges"]),
                "density": float(form.info["density"])}
