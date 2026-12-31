# src/task/step/steps/aggregate.py
"""Aggregate positions along one axis by group.

Two inputs share an axis (the "row" axis). The first input carries
values; the second carries a group label for each position. For
each group, the operator collapses all positions in that group
into a single row by applying a reduction (sum, mean, median, ...).

This is the natural companion of ``join``: where ``join`` attaches
metadata columns to a form, ``aggregate`` reduces a form by a
metadata column. Typical uses:

    - collapse species to genus before plotting composition
    - collapse cells to clusters before profiling
    - collapse genes to pathways before scoring
    - collapse any [row, other] matrix by a [row, group] table

Layout
------
    data    dims: [row_dim, other_dim]   (any two axes)
    groups  dims: [row_dim, group_dim]   (same row_dim first)
    output  dims: [group_dim, other_dim]

Both inputs must be 2D with ``dim`` as their first axis. To use a
form whose shared axis is second, transpose it first.

Reductions
----------
    sum       sum of values in the group
    mean      mean of values in the group
    median    median of values in the group
    min       minimum
    max       maximum
    count     number of non-missing values in the group

Missing cells are excluded before the reduction, except for
``count`` where they are dropped from the count.

Group labels
------------
The group column can be a numeric column (each value is used as a
group key) or an encoded string column (the encoder's inverse map
is used to recover group names). The output group labels are the
recovered names, sorted by first appearance in the input order.

Params:
    dim        : shared dim name (required)
    group_col  : column label on the groups form (required)
    method     : reduction name (default "sum")
    output     : context key for the result (default: step name)
"""

from __future__ import annotations

import numpy as np

from src.core import Form, StepError
from src.task.context import Context
from src.task.step.base import Step
from ._observed_values import missing_mask
from src.task.step.steps._microbiome import estimate, metadata


_METHODS = ("sum", "mean", "median", "min", "max", "count")


class AggregateStep(Step):
    """Aggregate positions along one axis by group."""
    provider = 'operonsi-microbiome'
    parameters_file = 'aggregate.parameters.json'
    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}},
                    {'logical_type': 'form', 'representations': ['form'], 'metadata': {}}],
         'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]},
        'protocol_version': 1,
     'id': 'aggregate',
     'version': '1.0.0',
     'kind': 'operator',
     'title': 'Aggregate',
     'description': 'Aggregate positions along one axis by group.',
     'category': '数据整理',
     'icon': 'Stack',
     'contracts': {'version': 1,
                   'inputs': [{'version': 1,
                               'numeric': True,
                               'info': {},
                               'dims': [{'param': 'dim', 'default': None}],
                               'labels': [],
                               'parallel': [],
                               'ndim': 2},
                              {'version': 1,
                               'numeric': True,
                               'info': {},
                               'dims': [{'param': 'dim', 'default': None}],
                               'labels': [],
                               'parallel': [],
                               'ndim': 2,
                               'labels_axis': [{'axis': 1,
                                                'values': [{'param': 'group_col', 'default': None}]}]}],
                   'output': {'mode': 'declare',
                              'schema': {'ndim': 2,
                                         'numeric': True,
                                         'info': {'missing_code': {'type': ['number', 'null']},
                                                  'representation': {'type': 'string', 'const': 'aggregate'}},
                                         'labels': {}}}},
     'resources': {'memory_modes': ['full'], 'supports_cuda': False, 'estimate': 'estimate_memory'},
     'inputs_arity': 2,
     'outputs': [],
     'output_parameter': 'output'}



    @classmethod
    def estimate_memory(cls, inputs, params, profiles):
        return estimate(cls.name, inputs, params, profiles)

    def run(self, ctx: Context, inputs) -> None:
        data_form, groups_form = inputs
        data_form.validate()
        groups_form.validate()
        dim = ctx.step_params.get("dim")
        group_col = ctx.step_params.get("group_col")
        method = ctx.step_params.get("method", "sum")
        out_name = ctx.step_params.get("output", self.name)

        if not dim:
            raise StepError("aggregate: 'dim' is required")
        if not group_col:
            raise StepError("aggregate: 'group_col' is required")
        if method not in _METHODS:
            raise StepError(
                f"aggregate: method must be one of {list(_METHODS)}, "
                f"got {method!r}"
            )
        if data_form.data.ndim != 2:
            raise StepError(
                f"aggregate: data form must be 2D, "
                f"got ndim={data_form.data.ndim}"
            )
        if groups_form.data.ndim != 2:
            raise StepError(
                f"aggregate: groups form must be 2D, "
                f"got ndim={groups_form.data.ndim}"
            )
        if data_form.dims[0] != dim:
            raise StepError(
                f"aggregate: data's first dim must be '{dim}', "
                f"got '{data_form.dims[0]}'. Use transpose if needed."
            )
        if groups_form.dims[0] != dim:
            raise StepError(
                f"aggregate: groups' first dim must be '{dim}', "
                f"got '{groups_form.dims[0]}'. Use transpose if needed."
            )

        other_dim = data_form.dims[1]
        group_dim = groups_form.dims[1]
        # When the group table shares its column dimension with the data
        # table (for example both are [residue, field]), the group column
        # must be promoted to its own dimension.  Otherwise the output
        # would carry two dimensions with the same name and Form would
        # reject it.
        promoted_group_dim = None
        if group_dim == other_dim:
            promoted_group_dim = group_col if group_col != other_dim else f"{group_dim}_group"

        if group_col not in groups_form.labels[group_dim]:
            raise StepError(
                f"aggregate: group_col '{group_col}' not in dim "
                f"'{group_dim}'. Available: "
                f"{sorted(groups_form.labels[group_dim])}"
            )

        data_row_labels = data_form.labels[dim]
        groups_row_labels = groups_form.labels[dim]
        common = [
            label for label in sorted(data_row_labels, key=data_row_labels.get)
            if label in groups_row_labels
        ]
        if not common:
            raise StepError(
                f"aggregate: no common row labels on '{dim}'"
            )

        data_idx = [data_row_labels[l] for l in common]
        group_idx = [groups_row_labels[l] for l in common]

        # Extract the group code for each shared row.
        col_pos = groups_form.labels[group_dim][group_col]
        group_codes_raw = groups_form.data[group_idx, col_pos]
        group_missing = missing_mask(group_codes_raw, groups_form.info)

        # Recover the human-readable group label.
        encoders = groups_form.info.get("encoders", {})
        encoder = None
        if group_dim in encoders and group_col in encoders[group_dim]:
            encoder = encoders[group_dim][group_col]

        # Preserve integer keys, including codes larger than the exact float64 range.
        members = {}
        for pos, code, absent in zip(data_idx, group_codes_raw, group_missing, strict=True):
            if not absent:
                members.setdefault(_decode(code, encoder), []).append(pos)
        if not members:
            raise StepError("aggregate: no rows with a valid group value")

        ordered_groups = list(members)
        n_groups = len(members)
        excluded = data_form.labels[other_dim].get(group_col) if promoted_group_dim else None
        keep_cols = [i for i in range(data_form.data.shape[1]) if i != excluded]
        if not keep_cols:
            raise StepError("aggregate: no measurement columns remain after grouping")
        out_data = np.full((n_groups, len(keep_cols)), np.nan, dtype=np.float64)
        missing = missing_mask(data_form.data, data_form.info)
        reducers = {"sum": np.nansum, "mean": np.nanmean, "median": np.nanmedian,
                    "min": np.nanmin, "max": np.nanmax}
        for gi, rows in enumerate(members.values()):
            ix = np.ix_(rows, keep_cols)
            mask = missing[ix]
            if method == "count":
                out_data[gi] = (~mask).sum(axis=0)
                continue
            values = np.where(mask, np.nan, data_form.data[ix].astype(np.float64))
            valid = ~mask.all(axis=0) if method != "sum" else np.ones(len(keep_cols), dtype=bool)
            if valid.any():
                out_data[gi, valid] = reducers[method](values[:, valid], axis=0)
        if np.any(np.abs(out_data) > np.finfo(np.float32).max):
            raise StepError("aggregate: result exceeds finite float32 range")

        out_group_dim = promoted_group_dim or group_dim
        positions = {pos: i for i, pos in enumerate(keep_cols)}
        data_col_labels = {label: positions[pos] for label, pos in data_form.labels[other_dim].items()
                           if pos in positions}
        out_labels = {
            out_group_dim: {g: i for i, g in enumerate(ordered_groups)},
            other_dim: data_col_labels,
        }

        out_info, out_axes = metadata(data_form, [other_dim], "aggregate", {other_dim: keep_cols})
        ctx[out_name] = Form(
            data=out_data.astype(np.float32),
            dims=[out_group_dim, other_dim],
            labels=out_labels,
            info=out_info,
            axis_info=out_axes,
        )

        group_sizes = {group: len(rows) for group, rows in members.items()}

        self._export_data = {
            "dim": dim,
            "group_dim": out_group_dim,
            "other_dim": other_dim,
            "method": method,
            "group_col": group_col,
            "n_input_rows": len(common),
            "n_groups": n_groups,
            "n_other_features": len(keep_cols),
            "groups": ordered_groups,
            "group_sizes": group_sizes,
            "promoted_group_dim": promoted_group_dim,
        }

        ctx.metadata.setdefault(self.name, {})[out_name] = {
            "dim": dim,
            "group_dim": out_group_dim,
            "method": method,
            "n_groups": n_groups,
            "n_other_features": len(keep_cols),
        }

        print(
            f"[aggregate] dim='{dim}' group_col='{group_col}' "
            f"method='{method}' {len(common)} rows -> "
            f"{n_groups} groups x {len(keep_cols)} features"
        )

    def export(self, ctx: Context) -> dict:
        return self._export_data


def _decode(code, encoder):
    key = int(code)
    if encoder is None:
        return str(key) if key == code else str(float(code))
    if key != code:
        raise StepError("aggregate: non-integer encoded group code")
    try:
        return str(encoder.inverse[key])
    except (AttributeError, KeyError, IndexError, TypeError) as exc:
        raise StepError(f"aggregate: unknown group code {key}") from exc
