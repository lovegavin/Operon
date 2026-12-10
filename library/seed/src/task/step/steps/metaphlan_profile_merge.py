import numpy as np
from src.core import Form, StepError
from src.task.step.base import Step
from src.task.step.steps._b58b_common import matrix_form, strings




class MetaphlanProfileMergeStep(Step):

    definition = {
        "protocol_version": 4,
        "protocol_revision": "4.0",
        'required_assets': [],
        "id": "metaphlan_profile_merge",
        "version": "1.0.3",
        "kind": "operator",
        "title": "Merge two MetaPhlAn profiles",
        "category": "Metagenomics",
        "icon": "Table",
        "description": "Union taxa from two profiles and concatenate their sample columns.",
        "inputs_arity": 2,
        "output_parameter": "output",
        "outputs": [],
        "contracts": {
            "version": 1,
            "inputs": [{
                    "version": 1,
                    "numeric": True,
                    "dims": [
                        {"param": "taxon_dim", "default": "taxon"},
                        {"param": "sample_dim", "default": "sample"}
                    ],
                    "labels": [],
                    "parallel": [],
                    "ndim": 2
                }, {
                    "version": 1,
                    "numeric": True,
                    "dims": [
                        {"param": "taxon_dim", "default": "taxon"},
                        {"param": "sample_dim", "default": "sample"}
                    ],
                    "labels": [],
                    "parallel": [],
                    "ndim": 2
                }],
            "output": {
                "mode": "declare",
                "schema": {"ndim": 2, "numeric": True, "info_open": True, "axis_info_open": True}
            }
        },
        "data_formats": {
            "inputs": [{"logical_type": "form", "representations": ["form"]}, {"logical_type": "form", "representations": ["form"]}],
            "outputs": [{"logical_type": "form", "representations": ["form"]}]
        },
        "resources": {
            "memory_modes": ["full"],
            "supports_cuda": False,
            "estimate": "estimate_memory"
        }
    }
    parameters_file = "metaphlan_profile_merge.MetaphlanProfileMergeStep.parameters.json"

    def run(self, ctx, inputs):
        mode = str(ctx.step_params.get("duplicate", "concat"))
        if mode not in ("concat", "sum", "mean", "first"):
            raise StepError(
                f"metaphlan_profile_merge: duplicate must be concat, sum, mean or first, got {mode!r}"
            )
        taxon_dim = str(ctx.step_params.get("taxon_dim", "taxon") or "taxon")
        sample_dim = str(ctx.step_params.get("sample_dim", "sample") or "sample")
        a_names = strings(inputs[0], taxon_dim)
        b_names = strings(inputs[1], taxon_dim)
        a_cols = [k for k, _ in sorted((inputs[0].labels.get(sample_dim, {}) or {}).items(), key=lambda kv: kv[1])]
        b_cols = [k for k, _ in sorted((inputs[1].labels.get(sample_dim, {}) or {}).items(), key=lambda kv: kv[1])]
        names = sorted(set(a_names) | set(b_names))
        if mode == "concat":
            cols = [f"A:{c}" for c in a_cols] + list(b_cols)
            data = np.zeros((len(names), len(cols)))
            index = {n: i for i, n in enumerate(names)}
            for j, _c in enumerate(a_cols):
                for i, n in enumerate(a_names):
                    data[index[n], j] = inputs[0].data[i, j]
            for j, _c in enumerate(b_cols):
                col = len(a_cols) + j
                for i, n in enumerate(b_names):
                    data[index[n], col] = inputs[1].data[i, j]
            out = matrix_form(names, cols, data, {
                "n_merged_taxa": len(names),
                "duplicate": mode,
                "n_columns": len(cols),
                "n_shared_columns": sum(1 for c in b_cols if c in a_cols),
                "taxon_dim": taxon_dim,
                "sample_dim": sample_dim,
            })
            ctx[str(ctx.step_params.get("output", "merged"))] = out
            return
        cols = list(a_cols)
        b_index = {}
        for name in b_cols:
            b_index[name] = cols.index(name) if name in cols else len(cols)
            if b_index[name] == len(cols):
                cols.append(name)
        index = {n: i for i, n in enumerate(names)}
        sums = np.zeros((len(names), len(cols)))
        counts = np.zeros((len(names), len(cols)))
        first = np.zeros((len(names), len(cols)))
        for j, _c in enumerate(a_cols):
            for i, n in enumerate(a_names):
                row = index[n]
                value = inputs[0].data[i, j]
                sums[row, j] += value
                counts[row, j] += 1
                first[row, j] = value
        for j, c in enumerate(b_cols):
            col = b_index[c]
            for i, n in enumerate(b_names):
                row = index[n]
                value = inputs[1].data[i, j]
                sums[row, col] += value
                counts[row, col] += 1
                if counts[row, col] == 1:
                    first[row, col] = value
        if mode == "sum":
            data = sums
        elif mode == "mean":
            data = sums / np.maximum(counts, 1.0)
        else:
            data = first
        shared = sum(1 for c in b_cols if c in a_cols)
        out = matrix_form(
            names,
            cols,
            data,
            {
                "n_merged_taxa": len(names),
                "duplicate": mode,
                "n_columns": len(cols),
                "n_shared_columns": shared,
                "taxon_dim": taxon_dim,
                "sample_dim": sample_dim,
            },
            taxon_dim=taxon_dim,
            sample_dim=sample_dim,
        )
        ctx[ctx.step_params["output"]] = out
        return None
