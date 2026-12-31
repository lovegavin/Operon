# src/task/step/steps/bin.py
"""Discretize a continuous axis into bins.

For each position along ``dim``, computes a bin index by cutting the
values along the other axes into equal-width or equal-frequency
intervals. The output has one row per position along ``dim`` and a
single integer bin id per row.

This is the standard way to turn a continuous quantity (age,
expression, allele frequency, distance) into a categorical one that
can be used by grouping operators such as ``aggregate`` or
``compare_groups``.

Value per position
------------------
Two ways to decide the value used to bin each position:

1. ``value_label`` : if given, the operator reads that column from
   the "other" axis (the one that is not ``dim``) and uses its
   values directly. This is the right choice when the input is a
   table whose second axis is a "statistic" axis with a single
   named column.

2. ``stat`` : if ``value_label`` is not given, the operator
   summarizes each position's values along the other axes with one
   of the following statistics:

       mean      mean over the other axes (default)
       median    median over the other axes
       min       minimum
       max       maximum
       first     first non-missing value

Missing cells are excluded from the summary.

Methods
-------
    quantile  equal-frequency bins: each bin holds roughly the same
              number of positions (default)
    uniform   equal-width bins: the value range is split into N
              equal intervals

Layout
------
    input   dims: [..., dim, ...]  (any ndim >= 1)
    output  dims: [dim, "bin"]

NaNs and out-of-range values
----------------------------
See docs/protocol/form-info.md for missing cells. Unassigned rows
retain a missing cell so a downstream grouping skips them.

Params:
    dim          : dimension to bin along (required)
    bins         : number of bins (default 10)
    method       : "quantile" | "uniform" (default "quantile")
    value_label  : optional column label on the other axis; if
                   given, that column's values are used directly
    stat         : summary name (default "mean"), ignored when
                   ``value_label`` is given
    output       : context key for the result (default: step name)
"""

from __future__ import annotations

import numpy as np

from src.core import Form, StepError
from src.task.context import Context
from src.task.step.base import Step
from ._axis_contracts import estimate_axis
from ._observed_values import observed_data
from ._microbiome import metadata


_METHODS = ("quantile", "uniform")
_STATS = ("mean", "median", "min", "max", "first")


class BinStep(Step):
    """Discretize a continuous axis into bins."""
    provider = 'operonsi-core'
    parameters_file = 'bin.parameters.json'
    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}],
         'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]},
        'protocol_version': 1,
     'id': 'bin',
     'version': '1.0.0',
     'kind': 'operator',
     'title': 'Bin',
     'description': 'Discretize a continuous axis into bins.',
     'category': '数据整理',
     'icon': 'Columns',
     'contracts': {'version': 1,
                   'inputs': [{'version': 1,
                               'numeric': True,
                               'info': {},
                               'dims': [{'param': 'dim', 'default': None}],
                               'labels': [],
                               'parallel': []}],
                   'output': {'mode': 'project',
                              'derived': True,
                              'info': {'missing_code': {'type': ['number', 'null']},
                                       'representation': {'type': 'string', 'const': 'bins'}},
                              'keep_dims': [{'param': 'dim', 'default': None}],
                              'append_dims': [{'name': 'bin', 'labels': ['bin']}]}},
     'resources': {'memory_modes': ['full'], 'supports_cuda': False, 'estimate': 'estimate_memory'},
     'inputs_arity': 1,
     'outputs': [],
     'output_parameter': 'output'}



    @classmethod
    def estimate_memory(cls, inputs, params, profiles):
        return estimate_axis(cls.name, inputs, params, profiles)

    def run(self, ctx: Context, inputs) -> None:
        form = inputs[0]
        dim = ctx.step_params.get("dim")
        bins = ctx.step_params.get("bins", 10)
        method = ctx.step_params.get("method", "quantile")
        value_label = ctx.step_params.get("value_label")
        stat = ctx.step_params.get("stat", "mean")
        out_name = ctx.step_params.get("output", self.name)

        if not dim:
            raise StepError("bin: 'dim' is required")
        if dim not in form.dims:
            raise StepError(
                f"bin: dim '{dim}' not present. "
                f"Available: {form.dims}"
            )
        if isinstance(bins, bool) or not isinstance(bins, (int, np.integer)) or bins < 1:
            raise StepError("bin: bins must be a positive integer")
        bins = int(bins)
        if dim == "bin":
            raise StepError("bin: dim conflicts with the output bin axis")
        if method not in _METHODS:
            raise StepError(
                f"bin: method must be one of {list(_METHODS)}, "
                f"got {method!r}"
            )
        if stat not in _STATS:
            raise StepError(
                f"bin: stat must be one of {list(_STATS)}, "
                f"got {stat!r}"
            )

        axis = form.dims.index(dim)
        n_positions = form.data.shape[axis]

        data = observed_data(form)
        if value_label is not None:
            if data.ndim != 2:
                raise StepError("bin: value_label requires exactly two dims")
            columns = form.labels[form.dims[1-axis]]
            if not isinstance(value_label, str) or value_label not in columns:
                raise StepError(f"bin: unknown value_label {value_label!r}")
            summaries = np.take(data, columns[value_label], axis=1-axis)
        else:
            if not data.size:
                raise StepError("bin: cannot bin an empty array")
            flat = np.moveaxis(data, axis, 0).reshape(n_positions, -1)
            selected = np.isfinite(flat).any(axis=1)
            summaries = np.full(n_positions, np.nan)
            if selected.any():
                summaries[selected] = _compute_summary(stat, flat[selected])
                if not np.isfinite(summaries[selected]).all():
                    raise StepError("bin: non-finite position summary")
        valid = np.isfinite(summaries)

        n_valid = int(valid.sum())
        if n_valid < 2:
            raise StepError(
                f"bin: fewer than 2 positions have a finite value"
            )

        values = summaries[valid]
        if method == "quantile":
            quantile_points = np.linspace(0, 1, bins + 1)
            edges = np.quantile(values, quantile_points)
            if np.unique(edges).size < 2:
                edges = np.linspace(
                    values.min(), values.max(), bins + 1
                )
        else:  # uniform
            lo, hi = float(values.min()), float(values.max())
            if lo == hi:
                hi = lo + 1e-9
            edges = np.linspace(lo, hi, bins + 1)

        if not np.isfinite(edges).all():
            raise StepError("bin: non-finite interval edges")
        bin_ids = np.full(n_positions, np.nan)
        raw = np.digitize(summaries, edges[1:-1], right=False)
        raw = np.clip(raw, 0, bins - 1)
        bin_ids[valid] = raw[valid]

        pos_to_label = {v: k for k, v in form.labels[dim].items()}
        ordered_labels = [
            pos_to_label.get(i, f"#{i}") for i in range(n_positions)
        ]

        out_data = bin_ids.astype(np.float32).reshape(-1, 1)
        info, axes = metadata(form, [dim], 'bins')
        ctx[out_name] = Form(
            data=out_data,
            dims=[dim, "bin"],
            labels={
                dim: dict(form.labels[dim]),
                "bin": {"bin": 0},
            },
            info=info, axis_info=axes,
        )

        bin_edges_list = [float(e) for e in edges]
        bin_of_label = {
            ordered_labels[i]: int(bin_ids[i]) if valid[i] else None
            for i in range(n_positions)
        }
        bin_counts = {}
        for b in range(bins):
            members = [
                ordered_labels[i]
                for i in range(n_positions)
                if bin_ids[i] == b
            ]
            lo = float(edges[b])
            hi = float(edges[b + 1])
            bin_counts[str(b)] = {
                "n": len(members),
                "lo": lo,
                "hi": hi,
                "members": members,
            }

        self._export_data = {
            "dim": dim,
            "method": method,
            "stat": stat if value_label is None else None,
            "value_label": value_label,
            "bins": bins,
            "n_positions": int(n_positions),
            "n_valid": n_valid,
            "n_unbinned": int(n_positions - n_valid),
            "edges": bin_edges_list,
            "bin_of_label": bin_of_label,
            "bin_counts": bin_counts,
        }

        ctx.metadata.setdefault(self.name, {})[out_name] = {
            "dim": dim,
            "method": method,
            "bins": bins,
            "n_valid": n_valid,
        }

        source = (
            f"value_label='{value_label}'"
            if value_label is not None else f"stat='{stat}'"
        )
        print(
            f"[bin] dim='{dim}' method='{method}' bins={bins} "
            f"{source} {n_positions} positions -> "
            f"{n_valid} binned"
            + (f" ({n_positions - n_valid} unbinned)"
               if n_positions - n_valid else "")
        )

    def export(self, ctx: Context) -> dict:
        return self._export_data


def _compute_summary(stat: str, masked: np.ndarray) -> np.ndarray:
    with np.errstate(invalid="ignore", divide="ignore"):
        if stat == "mean":
            return np.nanmean(masked, axis=1)
        if stat == "median":
            return np.nanmedian(masked, axis=1)
        if stat == "min":
            return np.nanmin(masked, axis=1)
        if stat == "max":
            return np.nanmax(masked, axis=1)
        if stat == "first":
            n_positions, _ = masked.shape
            out = np.full(n_positions, np.nan)
            for i in range(n_positions):
                row = masked[i]
                finite = row[np.isfinite(row)]
                if finite.size:
                    out[i] = finite[0]
            return out
    raise StepError(f"bin: no implementation for '{stat}'")